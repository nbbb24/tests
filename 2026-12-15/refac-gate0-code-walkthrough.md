# 独立部署复用融合传输实现 · refac 代码串讲

**版本**　2026-12-15 · [设计方案](./standalone-provider-config-store-design.md) · [代码快照 ca06cac30](https://gitcode.com/nbbb24/memfabric_hybrid/tree/ca06cac30af7d859d78495419008555df020cb83) · 基线 `upstream/master@cc6b0cfc1`

**结论**　这三个提交修正了入组时的建链判断，并让融合 Device RDMA 具备按卡管理资源、同 IP 区分多条连接、等待零容量对端就绪的能力。当前仍处在设计第 5 节的 Gate 0。独立部署还在使用原 Provider 控制服务，A2 真机验收仍待完成。

| 设计目标 | 当前代码能证明什么 | 还缺什么 |
| --- | --- | --- |
| 两种部署只维护一套实现 | native 和 AICPU 已共用 RDMA 打开设备与准备资源的流程 | 独立部署的协议入口、选卡、内存池和数据操作仍需迁移 |
| 尽量少改融合部署 | 沿用 JOIN、ADD、ESTABLISH、REMOVE，未新增 ControlOp。未指定卡时仍取当前设备 | GM 剪枝、BM 监听时机、连接标识和流缓存均发生变化，需要回归 |
| 现有功能不受影响 | 9 个改动的生产源文件完成交叉编译，部分逻辑完成隔离验证 | 项目 UT、A2 同卡跨进程、A5 URMA、Host RDMA 和混合协议回归仍待完成 |

## 1. 先看入口，确认本次改动走在哪条路径

从 [MemEntityDefault::InitTransManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/entity/hybm_entity_default.cpp#L2047) 开始。下图只展开与本次重构有关的传输分支，省略纯本地和无需建立传输的场景。

```mermaid
flowchart TD
    E["InitTransManager"] --> T{"独立部署路径"}
    T -->|是| R{"角色"}
    R -->|Provider| S["InitProviderService"]
    S --> P["RdmaProviderControlServer / UrmaProviderControlServer / HostRdmaProviderService"]
    R -->|Proxy| X["Compose，isProxy = true"]
    X --> Y["RdmaProxyTransportManager / UrmaProxyTransportManager 等"]
    T -->|否，融合部署| C["Compose，isProxy = false"]
    C --> D{"Device RDMA 后端"}
    D --> H["HCOMM"]
    D --> N["native"]
    D --> A["AICPU"]
    N --> O["RdmaTransportManager::OpenDevice"]
    A --> O
    O --> Q["按后端创建 QP 管理器"]
```

- **Provider** 在 [InitProviderService](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/entity/hybm_entity_default.cpp#L2023) 创建原有服务。[ExportEntityExchangeInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/entity/hybm_entity_default.cpp#L566) 遇到 `providerServer_` 时依然把控制地址写进 `nic`。因此，看到 Config Store 交换了实体信息，不能据此认定 Provider 专用握手已经消失。
- **Proxy** 在 [Compose::OpenTransport](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L146) 先判断 `isProxy`，仍能选中原有的专用 Transport。[CanPrepareTransportPeer](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/entity/hybm_entity_default.cpp#L966) 仍会按物理设备 ID 过滤设备侧 Proxy 的对端。设计中的两端对称选卡还没有接入。
- **融合 Device RDMA** 在 Compose 中选择 HCOMM、AICPU 或 native。下面的 HCCP 串讲覆盖 BM 默认场景下的动态 rank 路径。HCOMM 和 AI Core 固定 rank 有各自的实现。

## 2. 按一次连接的实际顺序读代码

假设同一台 A2 上有两个融合 BM 进程，rank 0 和 rank 1 使用相同的 RoCE IP，只配置 `device_rdma`。rank 0 的初始端口 8000 已被占用，rank 1 不导出业务内存。这是用于解释代码的验收场景，端口和结果均为示例。

### 2.1 打开设备，先确定实际监听端口

[Compose::OpenDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L220) 保留完整的协议配置，向设备层传递的副本只保留设备协议位。由此，组合配置中的 `HOST_SHM` 不会再触发融合 RDMA 打开设备时的拒绝分支。

[RdmaTransportManager::OpenDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L172) 依次解析设备与 NIC、取得 RDMA 句柄、创建 QP 管理器、确定端口、生成 NIC，最后初始化设备信息和 notify 缓冲区。AICPU 通过 [InitJoinableQpManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L125) 创建自己的 QP 管理器并加载内核，复用其余流程。只有显式指定设备且选中 AICPU 的路径，初始化失败才会由 Compose 重试 native。默认融合路径没有新增这项回退。

| 时间点 | 改动前的问题 | 当前行为 |
| --- | --- | --- |
| 发布 NIC 前 | 先按 8000 生成 NIC，实际监听可能更晚才改成 8001 | [ReserveListenPort](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/wrapper/hccp/device_qp_manager.cpp#L61) 在需要承担服务端的 rank 上先尝试监听，成功后回填 8001，再生成 NIC |
| 生成白名单与发起连接 | BM 共用固定 `BM_TAG`，同 IP 的多条连接难以区分 | [FillHccpTag](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L967) 使用较小 rank、较大 rank 和较小 rank 一侧的实际端口，两端均得到 `BM_TAG_0_1_8001` |
| 后续启动和退出 | 已对外公布的端口需要保持一致 | [StartServerSide](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L334) 复用已创建的 socket，退出时停止监听并释放句柄 |

这里有两个不同的监听。HCCP 监听负责建立设备 QP，Provider Control Server 负责旧独立部署的专用握手。后续删除 Provider 服务时仍要保留 HCCP 的设备建链能力。

### 2.2 JOIN 时，GM 如何判断这对 rank 是否需要建链

HYBM 通过 [EntityExportInfo::AppendTo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/entity/hybm_entity_default.cpp#L516) 逐字段写出 `baseInfo`。下表给出从 0 开始的字节偏移，不能直接按 C++ 结构体对齐方式计算。

| 字节区间 | 内容 | 用途 |
| --- | --- | --- |
| 0–7 | `magic` | 标识实体信息 |
| 8–11 | `rankId` | rank 编号 |
| 12–13 | `phyDevId` | 物理设备标识 |
| 14–77 | `nic[64]` | 连接地址 |
| 78–81 | `layerCount` | 有效协议层数 |
| 82–113 | `layers[8]` | 固定长度协议数组 |
| 114–121 | `superPodId`、`serverId` | 判断是否同超节点、同机 |

[PackJoin](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L362) 将 `protocol` 和 `role` 放在 JOIN 外层数据末尾。旧 GM 又在 `rankId` 后读了两字节 `role`，把 `layerCount` 的起点从 78 错移到 80。以小端、单层 Device RDMA 为例，层数本应为 1，错位后会读成 262144，超过上限后触发兼容回退。

现在 [ParseRankLinkMetadata](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L57) 按真实布局读取，[CheckIn](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L164) 在第一次遍历存活对端之前写入角色与拓扑。[ShouldLink](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L384) 的判断可用下列组合验证。

| 两端条件 | GM 的决定 | 原因 |
| --- | --- | --- |
| Proxy ↔ Proxy | 跳过 | 角色剪枝先于拓扑回退 |
| 两端并非都是 Proxy，任一端缺少有效拓扑或未配置分层 | 保留 | 让后续导入和运行时可达性判断处理 |
| 同机，两端均只有 Device RDMA | 建链 | 两端没有本地层，有共同网络层 |
| 同机，一端 SHM + URMA，另一端只有 URMA | 跳过 | 任一端配置了本地层，双方就需要有共同本地层 |
| 同超节点、跨 server，仅有共同 SDMA 层 | 保留 | 允许同超节点内使用 SDMA 类协议 |
| 跨超节点，两端仅有 SHM | 跳过 | 没有共同网络层 |

本例会生成两个方向的 ADD 任务。GM 的判断只决定是否调度，实际 QP 状态还要由传输层确认。

### 2.3 ADD 和 ESTABLISH 分别负责什么

```mermaid
sequenceDiagram
    participant A as Rank 0
    participant G as Config Store / GM
    participant B as Rank 1
    A->>G: JOIN，实体和内存切片
    B->>G: JOIN，实体，无业务切片
    G->>G: CheckIn 更新拓扑，ShouldLink 判定
    G->>A: ADD，携带 rank 1 的信息
    G->>B: ADD，携带 rank 0 的信息
    A->>A: 导入实体，准备 QP，导入切片
    B->>B: 导入实体，准备 QP，导入切片
    A-->>G: ADD ACK
    B-->>G: ADD ACK
    G->>A: ESTABLISH
    G->>B: ESTABLISH
    A->>A: mmap，等待 rank 1 的 QP
    B->>B: mmap，等待 rank 0 的 QP
    A-->>G: ESTABLISH ACK
    B-->>G: ESTABLISH ACK
    B->>A: 通过 RDMA 访问 rank 0 已注册的内存
```

图中展示一次成功路径，省略批量下发、重试和异步调度。两个方向均需完成建链。业务读写还要求目标地址落在已注册的内存范围内。

1. [SmemBmEntry::Join](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L282) 将实体描述写入 `baseInfo`，将内存切片逐个写入 `externalInfo`，角色单独填写。[GM 下发 ADD](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L957) 时带上对端这两部分信息。
2. [OnAddToWhitelist](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L862) 先导入实体，再导入切片。[ImportForTransportManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/entity/hybm_entity_default.cpp#L1063) 从实体取出 NIC 和私有数据，首次调用 `Prepare`，后续调用 `UpdateRankOptions`。[ImportForTransport](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/entity/hybm_entity_default.cpp#L1854) 再将内存密钥按 rank 补入。两次导入之间可以已经有连接信息，但业务内存表仍为空。
3. [RDMA Prepare](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L347) 解析 NIC，设置远端信息并启动 QP 管理器。[OnEstablishConnection](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L975) 执行 `hybm_mmap`，随后通过 `hybm_transport_connect` 进入 [ConnectTransportRanks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/entity/hybm_entity_default.cpp#L943) 和 [Compose::ConnectRank](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L490)。
4. [RDMA ConnectRank](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L428) 只等待当前请求的 rank。原实现从非空 MR 表推导等待集合，会漏掉零容量对端，也可能等到与本次请求无关的 rank。现在超时会返回 `BM_TIMEOUT` 并输出连接状态。

**零容量对端的 notify 信息从哪里来？** 当本批次没有业务切片时，[ImportPeerSlices](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L915) 直接返回成功。 [InitStreamNotifyBuf](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1110) 单独准备 notify 所需的内存。默认 BM 下，[GetPrivateData](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1214) 可将类型、源地址和远端访问密钥写入实体私有数据。[OptionsToRankMRs](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1031) 在遍历业务 MR 之前读取它。这样即使 rank 1 没有业务切片，rank 0 也可以拿到 rank 1 的 notify 信息。切片仍可提供 notify 数据，同地址重复导入时会更新记录。

这个结论有适用范围。[Compose::GetPrivateData](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L869) 同时存在 Host 和 Device Transport 时优先返回 Host 私有数据。这里的 Host 指 Host RDMA、Host URMA 或 Host TCP，单独的 HOST_SHM 不会触发这个分支。纯 Device RDMA 的结果不能直接推广到双传输组合。该场景需单独验证零容量对端的 notify 来源。

## 3. 同一进程打开两张卡，哪些资源必须分开

[InitDeviceContext](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L121) 将未指定设备的默认值设为 `UINT32_MAX`，保留设备 0 作为合法选择。未指定时使用当前设备，显式指定时先切卡。代码分别记录用户设备 ID、逻辑设备 ID 和物理设备 ID。

| 资源 | 本版管理方式 | 评审时要确认的现象 |
| --- | --- | --- |
| TSD | [OpenTsd](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L741) 按用户设备 ID 缓存成功状态 | 同卡重复打开可复用，另一张卡会独立打开 |
| RA、RoCE IP、rdev | [PrepareOpenDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L678) 按物理设备隔离状态，同卡加锁，优先复用自有或借用的句柄 | 卡 1 不应借用卡 0 的 IP 或句柄。RA 初始化成功路径不再固定等待 3 秒，失败路径仍有 3 秒退避 |
| 主机内存映射 | [ConvertHccpMrInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1003) 优先使用调用者给出的 `deviceVa`，未给出时沿用全局 VA 转换 | 同一个主机地址在两张卡上可以对应不同 DVA。调用者仍负责逐卡建立映射 |
| native 流与 notify | [GetThreadHybmStream](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L30) 按线程和逻辑设备取流，线程内按逻辑设备缓存 notify | 同一线程切卡后不会继续使用上一张卡的流 |
| AICPU 资源 | [BuildBatchParam](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L594) 和 [StageBatchSegments](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L724) 按逻辑设备取缓冲区，notify、待完成批次、doorbell 流也分卡保存 | 在卡 1 上同步不能消费卡 0 的待完成批次 |
| URMA | [初始化完成上下文](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1011) 和 [内核提交流程](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3245) 显式传入逻辑设备 ID 获取 ACL 流 | 本次改动限定在取流位置，原有 URMA 建链角色和 Provider 握手仍保留 |

这里的线程本地缓存按逻辑卡区分，同一线程、同一张卡上的多个 Manager 仍可能共享状态。要验证同卡多实例独立关闭，需专门覆盖这一组合。

### 3.1 一次读写如何完成

**native**　[RemoteIO](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L889) 获取目标 rank 的 QP，取得本卡的线程流，按本地和远端 MR 计算地址和密钥，然后提交 WR 与 doorbell 任务。同步调用继续进入 [Synchronize](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1158) 等待 notify。QP 引用由作用域结束时自动归还，取流失败也会释放。

**AICPU**　[RemoteIoBatchAicpu](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L624) 按容量分批，[SubmitAicpuBatchChunk](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L663) 准备段描述、流和 notify，将数据操作与末尾的完成通知交给内核。批次结束时调用 [Synchronize](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L322) 等待本卡结果。当前仍保留批末同步行为。

### 3.2 重连和退出如何处理

- [GetConnectedProtocols](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L452) 在设备层取得 QP 引用，查询 `RaGetQpStatus` 后归还引用。状态为 1 才报告 Device RDMA 可用。[Compose 同名接口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L528) 返回缓存的协议集合，排查故障时要区分这两个层次。
- [RemoveRanks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L382) 清除对应 rank 的就绪缓存、MR 和 notify，再请求释放 QP。等待底层资源回收超时后仍只记 WARN。设计中等待 GM 的 REMOVE ACK 是后续独立工作。
- [CloseDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L221) 关闭 QP 管理器并清理注册内存。[ReleaseDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L709) 回收 notify 资源，最后一个使用者负责释放自建 rdev，借用的 HCCL 句柄不由该路径销毁。

## 4. 验证记录与下一步验收

| 检查项 | 结果与边界 |
| --- | --- |
| 提交与代码差异 | 基线到 `ca06cac30` 共 21 个文件，新增 609 行、删除 348 行，包含 6 个测试文件。`git diff --check` 通过 |
| 交叉编译 | Windows 上用 Zig/Clang 为 Linux x86_64 生成 9 个生产源文件的目标文件。使用了临时标准库兼容头，未完成整库链接 |
| 本地隔离验证 | 提取生产函数，配合简化类型和模拟监听接口运行。通过实体字段解析、截断输入、同机 RDMA、跨机 SHM、Proxy 剪枝、端口递增、BM 双端标识匹配和 TRANS 标识检查 |
| 仓库 UT | 未运行。当前 Windows 环境没有可用的 WSL 发行版。部分测试源码仅做了兼容性语法检查，未执行断言 |
| 真机验收 | 未运行。缺少 A2 同卡双进程、A2 单进程多卡和 A5 回归结果，Gate 0 尚未通过 |

### 建议优先运行的用例

在 Linux 仓库根目录初始化测试子模块后，按 [UT 脚本](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/script/run_ut.sh#L45) 分组执行。aarch64 环境可先设置 `export MF_UT_BUILD_TYPE=DEBUG`，避免 ASAN 与 mockcpp 的已知冲突。

```bash
git submodule update --recursive --init
bash script/run_ut.sh --fast GroupManagerTest
bash script/run_ut.sh --fast RanksQpManagerTest
bash script/run_ut.sh --fast RdmaTransportManagerTest
bash script/run_ut.sh --fast RdmaAicpuMockTest
bash script/run_ut.sh --fast DeviceUrmaTransportManagerTest
```

| 关注点 | 对应测试源码 |
| --- | --- |
| 导出字段与入组调度 | [真实 Entity 写入后检查双向链接状态](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/test/ut/testcase/smem/store/test_group_manager.cpp#L853) |
| 同 IP 与端口递增 | [同 IP 不同 rank 的标识](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/test/ut/testcase/hybm/transport/wrapper/hccp/joinable_ranks_qp_manager_test.cpp#L195) · [端口冲突与复用](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/test/ut/testcase/hybm/transport/wrapper/hccp/fixed_ranks_qp_manager_test.cpp#L340) |
| QP 与零容量对端 | [实时查询与归还引用](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L602) · [无业务 MR 仍等待指定 rank](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L642) |
| 多卡与资源回收 | [同一主机池的不同设备地址](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L626) · [最后一个使用者释放 rdev](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L810) · [跨卡批次隔离](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L645) |
| 重连与异常分支 | [同地址更新密钥](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1073) · [取流失败归还 QP](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1116) |

### A2 上如何判断可以继续迁移

1. **确认实际后端。** 使用融合 BM 动态 rank 和纯 Device RDMA，设置 `MF_HYBM_RDMA_USE_HCOMM=0`，分别用 `MF_HYBM_RDMA_USE_AICPU=0` 和 `1` 跑 native、AICPU。每轮独立启动进程并检查后端日志，避免将回退后的 native 结果计为 AICPU 通过。
2. **固定同卡同 IP，改变连接条件。** 两个进程互换 rank 分配，覆盖默认端口空闲与已占用。记录实际监听端口、导出的 NIC、两端 tag 和 QP 状态。服务端端口发生递增时，两端仍应使用相同的最终端口。
3. **分别验证连接和数据。** 零容量一端不提供业务切片，检查双向 QP 就绪以及对有容量端的读写完成。再让两端都注册内存，双向执行单笔和批量读写，逐字节比对数据，并核对 notify 完成顺序。
4. **验证重启和资源归属。** 同 rank 重启，复用原地址并更换密钥。再用一个进程打开两张卡，共用主机池、分别映射，交替提交与同步，先关闭其中一张卡并确认另一张卡仍然可用。

**升级注意事项**　BM 动态建链的 tag 格式已变化，旧版本固定使用 `BM_TAG`。在完成新旧版本互通验证前，验收时应让通信双方使用同一代码版本。TRANS 保持原有 tag 规则。

## 5. 评审范围和提交索引

| 提交 | 建议重点阅读 |
| --- | --- |
| [a7723d954](https://gitcode.com/nbbb24/memfabric_hybrid/commit/a7723d9543ec4a46a2ebbadcef4857610e5b5c41) | 实体序列化、GM 首次入组拓扑更新和分层判断 |
| [ffa0e8130](https://gitcode.com/nbbb24/memfabric_hybrid/commit/ffa0e8130ad2bea0206cda7e336f3a1a65cb5693) | 预留实际监听端口、区分同 IP 的 BM 连接、关闭监听 |
| [ca06cac30](https://gitcode.com/nbbb24/memfabric_hybrid/commit/ca06cac30af7d859d78495419008555df020cb83) | 共用设备初始化、按卡隔离运行资源、导入 notify、等待目标 QP 和异常回收 |

通过 Gate 0 后，按设计顺序先整合 Host RDMA，再扩展多卡交换、对称选卡和退组确认，之后切换 Device RDMA / URMA 的独立部署入口。当前 [CheckProviderCopy](https://gitcode.com/nbbb24/memfabric_hybrid/blob/ca06cac30af7d859d78495419008555df020cb83/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L483) 仍只接受同步 Device URMA G2G，A2 Provider 间迁移尚未启用。删除 Proxy Transport、Provider Control Server 和 `hybm_conn_based_provider.cpp` 的前提是替代路径完成对应回归。
