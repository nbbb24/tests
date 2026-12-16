# BM 独立部署如何复用融合传输 · PR !1949 代码串讲

2026-12-16 · [GitCode PR !1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · [Issue #868](https://gitcode.com/Ascend/memfabric_hybrid/issues/868) · [设计文档](./standalone-provider-config-store-design.md) · [A2/A5 实测报告](./PR1949-A2-A5-benchmark.md)

**Proxy 现在用普通 Transport 吗？** 底层已经共用。PR 已删除 `RdmaProxyTransportManager` 和 `UrmaProxyTransportManager`。当前提交 `b3e25b495` 的 Device Proxy 仍经一层 `MultiDeviceTransportManager`，里面只有一张本地卡。Host RDMA Proxy 直接使用 `HcomTransportManager`。

**为什么实测报告写着“Proxy 单卡直连”？** 12 月 16 日复测在上述提交上另加了本地补丁，把 Proxy 解包和选卡移到 Compose。下面的源码链接均指向 PR 已提交版本，补丁差异和测试结果单列在第 4 节。

## 1. 先看对象关系，再跟一次读写

| 串讲顺序 | 融合部署 IN_PROCESS | 独立部署 STANDALONE |
| --- | --- | --- |
| ① 谁供内存 | 业务进程可同时供池和读写 | Provider 供 DRAM 池，零容量 Proxy 发起读写 |
| ② 谁管设备 | Device 路径直接创建单卡管理器 | Provider 和 Proxy 都经多卡适配器，Host RDMA 单独走 HCOM |
| ③ 谁选卡 | 单卡端点直接交给 Transport | GM 按角色和拓扑筛选 peer，两端各自按同一规则选卡 |
| ④ 谁搬数据 | HostComposeDataOp 选取可达协议 | 复用相同入口，同机可映射共享池，跨机由选中卡传输 |
| ⑤ 退组等什么 | GM 直接回复 | 满足等待条件时，GM 等成功回执或 5 秒期限到达 |

### 从 Compose 看三种设备路径

`MemEntityDefault` 持有一个 `ComposeTransportManager`。看 [Entity 怎么填设备列表](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/entity/hybm_entity_default.cpp#L1790-L1812)，再看 [Compose 怎么创建管理器](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L93-L166)，就能分清各角色的路径。

```mermaid
flowchart TD
    C["ComposeTransportManager"] --> F["融合部署 · Device"]
    C --> X["独立部署 · Device Proxy"]
    C --> P["独立部署 · Device Provider"]
    C --> H["Host RDMA"]
    F --> S["OpenSingleDevice"]
    X --> M1["MultiDeviceTransportManager · 指定 1 张卡"]
    P --> MN["MultiDeviceTransportManager · 可见设备中可用的卡"]
    M1 --> S
    MN -->|"每张卡各一次"| S
    S --> R["RdmaTransportManager 或 RdmaAicpuTransportManager"]
    S --> HC["DeviceRdmaHcommTransportManager"]
    S --> U["DeviceUrmaTransportManager"]
    H --> HM["HcomTransportManager"]
```

**单卡 Proxy 为什么还需要选卡？** 它只管一张本地卡，但对端 Provider 可能给出多套 NIC、端点和内存密钥。假设 Proxy 在物理卡 3，Provider 提供卡 1 和 3，且都兼容。Proxy 要把对端卡 3 的 NIC、私有数据和每个切片的 key 一起交给本地单卡管理器。Provider 则要把这个 Proxy 的 rank 路由到本地卡 3。两侧复用同一套选卡逻辑。

### 一次跨机写入的时序

以节点 A 的 Proxy 向节点 B 的 Provider 写入为例。图中省略其他 rank 的批量通知。GM 是 Config Store 的组管理器，负责交换成员信息和推进建链。

```mermaid
sequenceDiagram
    participant X as A · Proxy
    participant G as Config Store / GM
    participant P as B · Provider
    X->>G: JOIN 单卡端点、零容量
    P->>G: JOIN 活跃端点、池切片和每卡密钥
    Note over G: 按角色、拓扑和协议判断是否建链
    G->>X: ADD Provider 实体和切片
    G->>P: ADD Proxy 实体
    X->>X: 解包、选远端卡、导入对应切片密钥
    P->>P: 选本地卡、记录 Proxy rank 路由
    X-->>G: ADD_ACK
    P-->>G: ADD_ACK
    G->>X: ESTABLISH
    G->>P: ESTABLISH
    Note over X,P: 双方执行 ConnectRank 并确认就绪
    X-->>G: ESTABLISH_ACK
    P-->>G: ESTABLISH_ACK
    X->>P: DataOperator 通过已选通道写入 DRAM
    X->>X: 等待完成
    P->>G: LEAVE
    G->>X: REMOVE
    X-->>G: REMOVE_ACK 携带清理结果
    G-->>P: 收齐成功回执或等待到期后回复
```

同机时还要看 `HOST_SHM`。Proxy 可以直接映射本地 Provider 的共享池。A5 的 `host_shm:device_urma` 仍需双方推进网络通道就绪。**是否执行建链和这笔数据走哪条路径，是两个独立判断。**

## 2. 按调用顺序串讲代码

### 2.1 创建角色、打开设备、注册内存

1. [BM 推导角色](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L147)。本地 DRAM 和 HBM 都为零时为 Proxy。独立部署的 Provider 提供 DRAM 池。[Entity 初始化](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/entity/hybm_entity_default.cpp#L94-L113) 依次准备内存段、Transport 和 DataOperator。删除 `providerServer_`、`providerPeerClient_` 后，Provider 也创建 [HostComposeDataOp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/entity/hybm_entity_default.cpp#L1821-L1847)。
2. [打开设备](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L109-L152)。Provider 枚举可见设备，Proxy 传入指定的 `deviceId`。适配器逐张调用 [OpenSingleDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L156-L212)，保存物理号、逻辑号、上下文和管理器，按物理号排序。原生 RDMA 在支持端口查询时过滤非 ACTIVE 端口，无可用卡则失败。
3. [建池与映射](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/common/hybm_host_shm_util.cpp#L128-L188)。`HostShmPool` 供两个内存段共用，负责 memfd、共享文件路径、打开对端和 NUMA 映射。`HybmConnBasedSegment` 保留池所有权、[对端重启后的 inode 校验](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1119-L1199)和远端地址窗口管理。
4. [分配本地切片](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/entity/hybm_entity_default.cpp#L227-L270)时向 Transport 注册内存。[多卡注册](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L178-L215)把同一主机地址 HVA 映射到各卡的设备地址 DVA，再分别注册内存区 MR。单卡已有映射时可复用，A5 Host RoCE 直接使用 HVA。这里的逐卡映射分支只覆盖 `REG_MR_FLAG_DRAM`，A2 swap 另见第 4 节。

**卡号容易混淆。** [OpenDevice 第 130–145 行](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L130-L145)用用户卡号 `id` 分别查询 `logic` 和 `phy`。`logic` 用于设备映射，`phy` 用于跨节点选卡。`aclrtGetPhyDevIdByLogicDevId` 的入参实际是用户卡号，见 [CANN 接口说明](https://www.hiascend.com/doc_center/source/zh/CANNCommunityEdition/920beta1/API/runtimeapi/aclcppdevg_03_2060.html)和 [RDMA 的同一调用](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L143-L168)。查物理号失败时当前代码回退到逻辑号。AICPU 内核接收哪个卡号是另一处问题。

### 2.2 JOIN 交换什么，GM 如何剪枝

[SmemBmEntry::Join](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L282-L327) 在已有 `protocol` 字段中标记 `SMEM_RANK_PROTOCOL_STANDALONE`，`role` 表示供池或零容量角色。[链路状态响应](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L483-L543)也带回独立部署标记。整个流程沿用现有 ControlOp，没有增加 Provider 私有握手。

| 信息 | 单卡 | 多卡 Provider |
| --- | --- | --- |
| [实体描述](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/entity/hybm_entity_default.cpp#L514-L552) | NIC、物理卡号、拓扑和协议私有数据 | [在变长私有数据中写入 CARD_LIST](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L247-L270)，按物理号排列每卡 NIC、IP 和私有数据 |
| [池切片](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/entity/hybm_entity_default.cpp#L581-L608) | 一份内存 key，零容量 Proxy 无池切片 | [按实体相同的卡序写入长度和 key](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L272-L291)，靠位置关联每张卡 |
| [原生 RDMA 完成通知](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1256-L1262) | BM 有有效通知地址时，实体携带 `RdmaNotifyKey` | 每卡独立携带通知信息，零容量对端也可参与建链 |

[GM 解析实体头](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L60-L88)时按 `magic → rankId → phyDevId → nic → layerCount` 读取，去掉误读的两字节 `role`。[CheckIn](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L207-L235) 在首次判断前更新拓扑。[ShouldLink](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L414-L447) 跳过 Proxy 与 Proxy，按可用拓扑和协议筛选其余组合。同机两端都只配 RDMA 时仍可建链。融合部署也经过这套判断。

### 2.3 ADD 先导入实体，再补齐切片

[OnAddToWhitelist](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L865-L886) 先调用 `ImportPeerEntities`，再调用 `ImportPeerSlices`。第一步拿到端点即可 [准备 Transport](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/entity/hybm_entity_default.cpp#L875-L909)。有切片时，先导入内存段，再把 key 按 rank 汇总，调用 [Prepare 或 UpdateRankOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/entity/hybm_entity_default.cpp#L1597-L1635)。这解释了为什么首次导入、后续更新和零切片对端都需要测。

[Compose](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L409-L463) 先按协议拆分 NIC 与 key。[DecodeCards](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L62-L105) 校验端点长度、物理号顺序和切片边界。[SelectMatchedCards 与 PrepareRanks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L324-L395) 对 URMA 先调用 [CanConnectPeer](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L854-L866) 过滤候选，然后选择一对卡。下表假定列出的卡均兼容。

| 本端与对端 | 规则 | 结果 |
| --- | --- | --- |
| rank 4 有卡 3，rank 1 有卡 1、3 | 优先相同物理号 | 双方用卡 3 |
| rank 4 有卡 0，rank 1 有卡 1、3 | 无共同卡，按单卡端 rank 取模 | `4 % 2 = 0`，配对 0 和 1 |
| rank 1 有卡 1、3、5，rank 4 有卡 3、5 | 共同卡按双方 rank 之和取模 | `(1 + 4) % 2 = 1`，双方用卡 5 |
| rank 1 有卡 2、4，rank 4 有卡 1、3 | 两边多卡且无共同卡，低 rank 取首张有候选的卡 | 低 rank 用卡 2，高 rank 按 `1 % 2` 用卡 3 |

选完后，`groups[本地卡下标]` 只接收选中远端卡的描述。单卡管理器准备成功才写入 `routes_[peerRank]`。后续 [Dispatch](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L420-L435) 查表并切换上下文，读写时无需再向 GM 询问选哪张卡。

### 2.4 ESTABLISH 和三个协议的差异

[BM 收到 ESTABLISH](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L978-L1010) 后先执行 `hybm_mmap`，再调用 `hybm_transport_connect`。[Entity](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/entity/hybm_entity_default.cpp#L846-L868) 逐 rank 建链，将成功连接的协议缓存给 DataOperator。具体行为由下层实现决定。

| 协议 | 打开和建链 | 读写、完成与状态 |
| --- | --- | --- |
| Device RDMA · native / AICPU | [按物理卡管理 RDMA 句柄和引用](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L700-L764)。需要新建服务时，融合走 OpenTsd 和 HDC 6，独立走 [OpenNetService 和 HDC 类型 18](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L786-L823)。[先预留监听端口再导出 NIC](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L207-L221)，[BM tag](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L967-L981) 包含双方 rank 和低 rank 的监听端口 | [ConnectRank](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L443-L491) 等指定 rank 的 QP，零容量对端也要等。状态查询检查端口和 QP。[线程流](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L119-L143)和 [AICPU 待完成批次](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L312-L353)按逻辑卡号隔离 |
| Device RDMA · HCOMM | [工厂](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L166-L210) 检查 `MF_HYBM_RDMA_USE_HCOMM` 和 ACL 版本。未选择 HCOMM 时，通常优先 AICPU，指定设备打开 AICPU 失败可回退 native | [注册地址](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L668-L688) 优先用本卡 DVA，Host RoCE 用 HVA。[初始化](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L81-L103) 仍校验非零 swap 配置 |
| Device URMA | [EID 查询](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/hybm_urma_eid_query.cpp#L292-L323) 跳过查询失败的索引，数量非法或没有有效 EID 仍报错。[通道角色](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2029-L2048) 由 `rankId_ > peerRank` 决定，高 rank 为客户端。当前端口取 `peer.listenPort` | [ConnectRank](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2091-L2113) 等待该实例已创建的通道。`passive_` 已删除，`standalone_` 仍控制 [在途请求跟踪](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2804-L2848)、注销和清理 |
| Host RDMA | [同一个 HcomTransportManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L151-L161) 在融合部署使用后台重连，在独立部署使用显式连接。[Provider 只监听，Proxy 主动连接](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L673-L696)，与 rank 大小无关 | `ioGate_` 保护拷贝与拆链，`brokenChannels_` 记录断链。[就绪查询](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L1786-L1805) 检查通道，Proxy 还检查对端池 MR |

### 2.5 同机、跨机和 Provider 迁移分别怎么走

[单笔 CopyData 与批量 BatchCopyData](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/entity/hybm_entity_default.cpp#L1198-L1270) 先定位地址和 rank，再交给 `HostComposeDataOp`。普通读写使用已建立的连接，不为每笔请求访问 Config Store。GM 的周期探测仍会产生控制消息。

- **同机 Proxy 访问共享池。** [地址分类](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L45-L61) 将 `LOCAL_PROVIDER_SHM` 归到本 rank。配置 `host_shm:device_rdma` 时，Proxy 跳过已映射本地 Provider 的 `ConnectRank`。A5 的 `host_shm:device_urma` 会继续建链。[批量分发](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L295-L313) 在满足条件时调用内存段的 [TryLocalUrmaBatch](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L993-L1043)，未命中时继续尝试常规拷贝。
- **跨机访问或同机纯 RDMA。** 对应 DataOp 调用设备适配器或 HCOM。设备路径按 peer 查 `routes_`。URMA [批量提交](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L501-L536) 先按本地卡分组，再合并已提交的 rank、需本地拷贝的下标和未注册分组。[DataOp 在每个切片末尾同步](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L743-L782)。
- **Provider 间迁移。** [CheckProviderCopy](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L480-L497) 放行 Device RDMA 或 Device URMA 的同步全局主机内存到全局主机内存拷贝，要求 `stream == nullptr` 且 `flags == 0`。单笔和批量都走公共 DataOperator。Host RDMA Provider 间迁移、外部流和异步请求仍受限。

### 2.6 链路故障与退组

[Entity 查询链路](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/entity/hybm_entity_default.cpp#L1882-L1913)时，设备路径检查底层连接，同机映射另查可达性。[GM 周期响应](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L493-L517)发现断链可将状态降为 IDLE，但该分支在更新 `rankBase_` 和 `rankExternal_` 之前返回。运行中掉卡后，**自动刷新健康卡列表、重新发布密钥和切换卡对仍待实现**。当前设备集合变化需要重新开卡、入组。

1. [Checkout](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L341-L391) 记录要通知的 peer 并发送 REMOVE。正常 LEAVE 请求有非零请求号、存在独立 Provider、退出者为 Provider 或 Proxy 且需要通知对端时，GM 创建 `pendingLeaves_`。融合部署直接回复。
2. 对端 [OnRemoveFromWhitelist](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L958-L976) 调用 `hybm_remove_imported`，先移除传输资源，再清理映射。GM 用[实际发送的批次请求号](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1034-L1056)核对[成功的 REMOVE_ACK](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L896-L912)，忽略失败和过期回执。
3. [驱动线程](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L789-L811) 在回执收齐或 5 秒期限到达后安排[回复 LEAVE](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L1963-L1981)。这是 GM 的等待期限，不能据此断定硬件已排空。独立部署 [CloseDevice 失败时保留底层资源](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/entity/hybm_entity_default.cpp#L1991-L2010)。

## 3. 三次提交改了哪些文件

相对与 master 的共同基线 `912a0d902`，PR 共涉及 **90 个文件**，其中 HYBM 65 个、SMEM 7 个、UT 和桩 18 个。新增 2 个、修改 59 个、删除 29 个，合计新增 2,878 行、删除 10,055 行，净减 7,177 行。

| 提交 | 主要改动 |
| --- | --- |
| [`49b457648`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/49b457648f96bb6ea63c08e43ec892a262871680) | 统一成员交换、建链和拷贝，新增 `multi_device_transport_manager.h/.cpp`，删除 26 个专用源码文件和 3 个专属 UT |
| [`b982ae46a`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/b982ae46a6aa211526c8c875002df74405374940) | A2 独立部署按进程打开 HCCP 服务，A5 同机 SHM 场景让 Proxy 也推进 URMA 建链 |
| [`b3e25b495`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/b3e25b495ddaa82c3f2db606685ffb64d1061858) | DCMI 查询某个 URMA 索引失败时继续扫描，补充有效端点、全部失败和歧义端点的测试与桩 |

### 旧代码的去向

| 删除范围 | 现在由谁负责 |
| --- | --- |
| 15 个 Device 控制、Proxy、私有协议和完成通知文件 | Config Store 交换信息，Compose 和单卡 Transport 建链并处理完成通知。移除旧 Provider 控制协议后，新旧独立部署节点需整组升级或回滚 |
| 5 个 Device 封装文件 | 适配器切换上下文，单卡管理器管理资源。[HCCP 动态加载](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.cpp#L120-L130) 移除旧的 Typical QP 专用符号，保留端口探测 |
| 5 个 Host 传输和 ProviderService 文件 | HCOM 接管监听、拨号、断链处理与回收 |
| `hybm_conn_based_provider.cpp` | 共用池工具和连接型内存段接管建池、导入和地址分类。移除 `HYBM_DRAM_PROVIDER` 及按切片猜角色的逻辑 |
| `provider_rdma_path_test`、`provider_urma_path_test`、`rdma_provider_completion_test` | 旧专属用例删除，部分行为改由下列模块测试覆盖。[设计第 3 节](./standalone-provider-config-store-design.md)列出原文件清单 |

### 走查测试时优先打开这些用例

| 想确认的行为 | 对应 UT |
| --- | --- |
| GM 用真实实体字节判断拓扑，融合和独立退组不同 | [实体导出往返](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/test/ut/testcase/smem/store/test_group_manager.cpp#L897-L927) · [回执匹配与超时](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/test/ut/testcase/smem/store/test_group_manager.cpp#L279-L321) |
| 两端选卡和异常输入 | [同平面、无共同卡、截断的端点与 key](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1928-L1967)。选卡用例构造的是 RDMA 数据，未覆盖真实 URMA 端点匹配 |
| A2 同卡与多卡 | [QP 状态、不同 DVA 和零容量 peer](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L553-L613) · [HCCP 服务生命周期](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L793) · [跨卡批次隔离](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L645) |
| A5 同机与跨机 | [本地 Provider 建链](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1436) · [EID 枚举](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L1605) · [角色和默认端口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5331) |
| Host RDMA 和 Provider 迁移 | [HCOM 主被动、断链和大切片](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L1833) · [同步 G2G 入口限制](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/test/ut/testcase/smem/smem_bm_test.cpp#L1358) |

## 4. 已提交代码与实测补丁的边界

### 12 月 16 日复测包含哪些额外修改

以下补丁由 [A2/A5 实测报告](./PR1949-A2-A5-benchmark.md)记录。核对时，GitCode 的 PR head 和 `refac` 均为 `b3e25b495`。

| 位置 | PR 已提交版本 | 报告中的本地补丁 |
| --- | --- | --- |
| Device Proxy | [按 standalone 创建适配器](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L142-L153)，单卡也经过 MultiDevice | Proxy 直接创建普通单卡管理器，Compose 在首次准备和更新时选取对端卡的完整信息。Provider 保留多卡管理 |
| URMA 端点匹配 | 使用本地首个描述的 localId 解析对端，结合协议和本地端点判断 | 用拓扑本地 ID 解析，并反向检查本地端点，两侧都要求唯一匹配 |
| A5 双机端口 | 取 `peer.listenPort` | 独立部署使用 `60001 + min(localRank, peerRank)` 避开同卡服务端冲突，同卡多作业复用相同 rank 仍需验证 |
| A2 AICPU 提交 | [FillDoorbellParam](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L547-L571) 写入 `logicDeviceId_` | 内核参数改传物理 `deviceId_`，线程状态仍按逻辑卡号索引。容器中物理 3、4 映射为逻辑 0、1 的场景复测通过 |

**本轮补丁版结果。** AArch64 DEBUG 下 7 组相关 UT 共 354 项通过。A2、A5 均完成同机和物理双机测试，覆盖独立、融合两种部署。每个独立场景 2 个方向 × 19 档，每个融合场景 8 个方向 × 19 档，合计 `4 × 38 + 4 × 152 = 760` 个测试点通过数据校验。

- **A5 同机独立部署发生 ACL 回退。** 本地 URMA 通道超时，数据校验成功只能说明回退路径可用。本次 A5 物理双机已实际跑通，早期单机双组模拟结果未重复计入。
- **独立部署只测 D2rH 写和 rH2D 读。** 这 760 点没有验证 Provider 间同步 G2G Push/Pull、Host RDMA 或运行中故障切卡。补丁版结果不能作为未加补丁的 PR head 通过全量验证的依据。
- **保留首版记录。** `49b457648` 做过静态检查、23 个生产文件目标编译、14 个 UT 文件语法检查和 80,724 组模拟选卡。首轮独立部署曾在 A2 HDC 和 A5 本地建链处失败，早期验证版通过的 760 点包含 A5 模拟双组。各轮构建条件与完整带宽矩阵见实测报告。

### 合入前优先核对

1. **确定要提交的代码版本。** 对照上表逐项核对补丁，按最终提交重跑 Linux 构建、全量 UT、A2 同卡跨进程两种 rank 顺序及端口冲突、A5 物理双机与本地加速。单独验证 A2/A5 双多卡 Provider 双向单笔和批量 G2G，核对数据和完成顺序。
2. **多卡注册和失败回滚。** [A2 swap](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L172-L188) 使用 `REG_MR_FLAG_ACL_DRAM`，适配器目前只为普通 DRAM 逐卡映射。核对每卡 DVA、重复注册引用、开卡或 Prepare 中途失败的清理，以及导出与关闭的并发访问。
3. **排空和重入。** [URMA](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2190-L2220) 发现仍有在途请求会立即返回错误，[RDMA](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L428-L440) 等待移除超时后仍返回成功。验证双方同时退组、等待期间 peer 掉线、延迟回复和同 rank 重入。补测 Host RDMA 断链重连、融合部署及 TRANS 回归。
4. **区分评审疑点与可复现故障。** [HCOM 断链回调](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L1450-L1481) 清空 channel 后还会进入下方检查，但有旧通道过滤。URMA [仅在整批成功时写回 batchRanks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2897-L2906)。需验证失败后实际在途任务、按卡批量同步及同机 SHM 两端的建链策略。
5. **对照设计收尾。** 继续核对 URMA 的 `standalone_` 分支、[Host DataOp 强转](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L36-L43)、内存段中的本地批量拷贝、`MEMFABRIC_PROVIDER_PORT` 旧文档和跟踪项。性能验收还需同条件比较入组延迟、重连时间、吞吐和稳态 Store 消息增量。
