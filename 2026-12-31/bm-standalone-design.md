# BM 独立部署重构设计

2026-12-31 · 设计提案 · [当日待办](README.md) · [master 基线 672e3c29a](https://gitcode.com/Ascend/memfabric_hybrid/commit/672e3c29a3ff537fd3940567f290d8f9902f2540) · [Device URMA 先例 !1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949)

**建议保留 master 融合部署的主流程。** 独立部署只需在创建时确定谁提供内存、哪些角色需要通信、传输层管理几张卡。进入读写阶段后，按地址归属确定 rank，按协议找到已建好的通道。Proxy 访问同机和跨机 Provider 使用相同流程。

**两项工作需要交错实施。** 先停止独立部署选择 SHM，再把 Host RDMA、Device RDMA 依次迁到融合路径，最后删掉旧的共享池分配和 Provider 服务。直接删除建池代码会让当前两套 RDMA 服务失去注册内存所需的地址。

## 共用主流程

以下是目标结构。沿用现有对象和调用顺序，不新增一套独立部署执行器。

```mermaid
flowchart TD
    A["BM 创建 · 确定角色、池大小和协议"] --> B["Entity 创建传输并预留 GVA"]
    B --> C["仅出池方分配切片并注册内存"]
    C --> D["Config Store 交换实体信息和已有切片"]
    D --> E["Entity 按 rank 导入端点和内存 Key"]
    E --> F["Compose 分发 Prepare / UpdateRankOptions"]
    F --> G["建立连接 · hybm_mmap → ConnectRank"]
    G --> H["单次或批量读写 · 按地址归属和协议分发"]
    H --> I["退组 · RemoveImported → RemoveRanks 和地址清理"]
```

| 环节 | 复用 master 的入口 | 允许保留的差异 |
| --- | --- | --- |
| 创建与分配 | [SmemBmEntry 初始化](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L106) → Entity → MemSegment | 融合 rank 可出池并发起访问。独立 Provider 出 DRAM 池，Proxy 只预留地址窗口，仍可注册业务缓冲区。 |
| 成员与导入 | [OnAddToWhitelist](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L863) 先导入实体，再导入切片 | 在成员关系确定时排除 Proxy ↔ Proxy。无切片的 Proxy 仍有端点，不能按 Key 是否为空判断成员是否存在。 |
| 准备与建链 | [ImportForTransport](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/entity/hybm_entity_default.cpp#L1742) 首次 Prepare，之后 UpdateRankOptions。[OnEstablishConnection](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L981) 调用 hybm_mmap 和 hybm_transport_connect | Entity 保存 rank 级信息，Compose 按协议拆分，设备传输层选择端点。Host RDMA 无需选卡。 |
| 读写与退出 | DataOperator → 对应传输实现，退组按 rank 清理 | 角色决定允许发起的操作。地址转换、批量分组、完成通知和资源释放沿用对应的融合实现。 |

**评审时用一笔写入检查结构。** Proxy 3 把 HBM 写到 Provider 0 的 DRAM。地址为 Provider 0 的 GVA 加偏移，查到池的实际长度和所属 rank 后，用 rank 0 已导入的内存 Key 提交写入。把两个进程放到不同机器，变化只应出现在端点可达性和建链结果上。把发起端换成有本地池的融合 rank，读写代码也无需换一套。

## 移除独立部署 SHM

### 现状与删除边界

当前有两种不同的 SHM 依赖。一个决定 Proxy 怎么访问，另一个决定 Provider 在哪里分配内存。关掉协议位只能消除前者。

| master 配置 | Provider 的池 | Proxy 访问同机池 |
| --- | --- | --- |
| 纯 Device URMA | [ShmPoolRole](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/mm/hybm_conn_based_segment.h#L94) 绕开共享池，走普通切片分配 | 通过 Device URMA 建链 |
| 纯 Device RDMA 或 Host RDMA | 仍由 [MapProviderShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L174) 分配，旧服务从 [预留阶段](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/entity/hybm_entity_default.cpp#L201) 取得基址和大小 | 走 RDMA。即使 Proxy 没有映射，Provider 仍依赖共享池。 |
| 网络协议叠加允许的 HOST_SHM | 创建共享池 | Proxy 映射同机池。符合条件的 A5 批次由 [TryLocalUrmaBatch](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1063) 建立进程内 Host ↔ Device 链路。 |

**范围**仅含 BM 独立部署专用的共享文件、memfd、跨进程映射和选路。保留融合部署 HOST_SHM、独立的 SMEM SHM API、[Device RDMA 的本地 Swap 加速](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L109) 和通用 Device Copy。独立 SDMA 沿用 [普通段选择](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/mm/hybm_mem_segment.cpp#L155)，回归 VMM 和可用的其他段实现，不改变 SDMA 访问语义。

### 具体改法

1. **在创建入口校验配置。** 建议 [SmemBmValidateDataOp](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/smem/csrc/smem_bm/smem_bm.cpp#L455) 对独立部署中含 `HOST_SHM` 的配置返回 `SM_INVALID_PARAM`，错误日志提示去掉该位、保留原网络协议。直接使用 HYBM 的调用在其选项入口遵循相同规则。保留公共枚举值、C/Python 签名和融合配置。同步修改示例、参数说明和配置测试。静默忽略旧位会掩盖同机单卡无法建链等行为变化。
2. **让切片拥有内存。** [ReserveMemorySpace](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L132) 仅预留地址窗口。Provider 在 [AllocLocalMemory](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L215) 复用 `MapSlice`，保留单池、容量、对齐、NUMA 和 56 位 GVA 约束。Entity 拿到真实切片后注册，再导出 Key。Proxy 不申请空池。把 [释放条件](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L815) 从纯 URMA 判断改为按分配来源释放，外部注册内存只解注册。失败时按已完成步骤逆序撤销。
3. **合并导入。** 将 [IndexProviderSlicesLocked](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L430) 的纯 URMA 做法用于已迁移的 RDMA。保留 Provider 标识、rank、GVA、实际长度和必要的节点信息。有效池作为 `PeerSlice` 进入普通导入，忽略无池项。远端窗口登记为 `Imported`，不填本进程 HVA。删除独立部署预开文件、PID/FD 查找、inode 校验、重映射及相应清理。保留 `hybm_mmap` 的远端地址登记职责。
4. **统一地址归属。** 自有池按本地 Host 处理，其他 rank 的池即使同机也按远端处理。保留未导入、越界和已退组地址的错误。删除 [分类器](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L45) 中把同机 Provider 改写为自身 rank 的逻辑。单次和批量共用归属规则，尽量沿用融合的按 rank 分组，保留批量窗口查询，避免每条记录重复加锁。
5. **删除整条旁路。** 清理 `localShmPeer` 对准备、Key 导入和建链的跳过条件、`GetLocalProviderRank` 的连接状态特判，以及 [Compose](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L317) 中独立部署的 `localShmSegment`、`registeredHostShm` 和本地 URMA 尝试。只删无调用者的参数与实现，保留融合 SHM 正常分发及其测试。

### 两个容易漏掉的约束

- **同机准入。** [Store 的 HasSameNodeProvider](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L184) 用节点标识限制同机 Provider 数，原因为共享映射冲突。建议首轮保留现有准入行为，单独验证多 Provider 地址窗口、设备隔离和重入，再决定放开。保留角色索引用于过滤 Proxy 对，移除独立共享池字段时同步检查序列化和 Store 解析，避免改变共用结构布局。
- **同机单卡。** [A5 Device URMA](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L854) 在拓扑有效时跳过同机同一物理卡。旧 SHM 单卡部署迁移前要确认存在可达异卡。无候选时明确报错并提示检查可见卡。该规则不推广到 A2 Device RDMA。

**完成条件**　同机和跨机均可在没有共享文件访问权限的两个进程间完成对应协议的读写。还需确认 Provider 没有创建独立共享池，Proxy 没有打开对端 FD，退组后不再命中旧地址，融合 HOST_SHM 仍能正常工作。

## RDMA 复用融合部署

### 采用哪套实现

**以融合部署的传输实现为准，复用 !1949 的多卡组织方式。** 两种 RDMA 的迁移难点不同，分开提交、分别验收。配置存储传递成员、端点和内存信息，传输协议仍负责完成底层握手。

| 资源或行为 | 当前独立部署 | 建议归属 |
| --- | --- | --- |
| Provider 创建和注册 | [InitProviderService](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/entity/hybm_entity_default.cpp#L1933) 提前返回，绕过正常传输创建 | 与融合 rank 共用 Entity → Compose → 具体 Transport。Provider 是否允许主动读写仍由 [CheckProviderCopy](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L484) 控制。 |
| Host RDMA | [HostRdmaProviderService](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.cpp#L20) 包装 Provider，Proxy 选用 [StandaloneHostRdmaTransportManager](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/host/standalone_host_rdma_transport_manager.cpp#L19) | 每个 Entity 使用融合的 HcomTransportManager，保留 Host 端点、MR 和回调，不引入设备多卡模块。 |
| Device RDMA | [RdmaProxyTransportManager](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L389) 连接 Provider 控制服务，专门交换设备和内存信息 | 复用 [CreateRdmaTransport](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L89) 的 AICPU 或 HCOMM 后端，Provider 多卡由现有 MultiDevice 组织。 |
| 状态和退出 | [QueryDataLinkStates](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/entity/hybm_entity_default.cpp#L2072) 和 [ReleaseResources](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/entity/hybm_entity_default.cpp#L2186) 分别处理服务、Proxy 和普通传输 | 由传输实例报告连接状态。按 rank 清理连接、导入 Key 和 GVA。移除最后一个专用服务后删除对应生命周期分支。 |

### Host RDMA 先迁移

Host 路径已有融合 HCOM 实现。专用 Provider 服务主要负责创建端点、注册 DRAM 和导出 Key，其 [Start](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.cpp#L48) 只检查 Key 是否可用。这里的工作重点是恢复双端建链和正确的重连语义。

1. **两端走 HCOM。** 移除 [OpenHostTransport](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L162) 按 Proxy 选择专用类的分支，保留本地 URMA 使用 HostUrmaTransportManager 的分支。Provider 通过普通注册、`QueryMemoryKey` 和 `UpdateMemoryKey` 导出 Host Key，沿用 Compose 的 Host 编解码，核对 GVA 加偏移对应正确的 HVA。
2. **按融合的 rank 规则建链。** 目前 [Proxy 主动连接](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/host/standalone_host_rdma_transport_manager.cpp#L95)，融合 [ConnectRank](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L617) 由大 rank 发起、小 rank 等待。两端均须收到对端 NIC 并进入建链。若 Provider 为 5、Proxy 为 1，Provider 5 主动连接，即使 Proxy 没有导出池。反转 rank 后仍可读写。连接就绪与可访问远端池分开判断，只有访问目标池的一侧需要该池的 MR。
3. **一个组件负责重连。** 优先采用融合 HCOM 的后台重连。Store 负责成员增删与端点更新，HCOM 负责仍在组内的断链恢复。移除 rank 时取消重连、释放通道并清除对端 MR，保留本 rank 的注册。旧断链回调不得清空新连接。对照 [现有断链处理](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L1366) 验证断链、同 rank 重入及 NIC 变化。
4. **去掉 DataOp 对专用类型的依赖。** [HostDataOpRDMA](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L38) 目前按具体类型加锁，[无 Swap 的已注册 HBM 读](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L641) 也依赖该类型。先验证融合通道与 MR 在读写期间的有效性，再移除强转和 `LockForCopy`。按缓冲区是否已注册及后端能力处理无 Swap 读，保留未注册时的错误。完成后删除两个专用类及构建引用。

### Device RDMA 再迁移

**先解决单卡和无池对端，再做多卡。** [MultiDevice](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L60) 目前直接创建 Device URMA，打开时还检查协议位。只放开这项检查会同时遗漏端点格式、设备地址和完成通知。

| 差异 | master 依据 | 建议改法和验证方式 |
| --- | --- | --- |
| 连接与无池 Proxy | [AICPU WaitQpReady](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L990) 根据非空 MR 收集等待对象。[HCOMM Prepare](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L759) 收到 Key 后才创建通道。 | 在传输层区分“有端点但不出池”和“应有池但 Key 尚未到”。前者可参与双端建链，后者不可报告读写就绪。AICPU 按实际应连对端检查 QP，HCOMM 验证无池侧建通道需要的本地资源。Proxy 无需额外分配占位池。 |
| 多卡创建与选卡 | [旧服务选卡](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L289) 优先同号活动端口，再按 Proxy rank 轮转。URMA 的同机过滤只适用于自身。 | 复用单卡后端创建逻辑，MultiDevice 按卡打开实例并切换正确设备上下文。两端基于同一份已发布的候选卡和端口状态确定索引。物理卡号用于匹配，原始索引用于取 Key。端口失效时刷新信息后重选，禁止单端私自换卡。 |
| 内存注册 | [默认双参注册](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/hybm_transport_manager.cpp#L46) 拒绝非零 deviceVa。[AICPU](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L1361) 从 HVA 反查 DVA，[A5 Host RoCE](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L617) 直接使用 HVA。 | 一份 DRAM 只分配一次。需要 DVA 的后端按卡映射并显式接收该卡 DVA，避免复用初始化卡地址。Host RoCE 继续使用 HVA。映射和解映射由同一层负责。第 N 张卡失败时只撤销本轮已成功的资源。 |
| 端点、Key 与完成通知 | [Compose](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L432) 处理 NIC、私有数据和 Key。[AICPU](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L925) 解析 NIC，[HCOMM](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L747) 使用私有端点。 | 复用现有交换载体。按卡对应 NIC、私有端点、注册 Key 和后端所需通知资源。AICPU 需保留 QP 管理器握手、notify 地址及完成语义，HCOMM 保留通道与内存导入。单卡保持融合格式，只有多卡需要列表。 |

**建议按以下顺序改调用点。**

1. 双方先通过普通 Entity 导出端点。Provider 在切片分配后注册，移除 [跳过 Device RDMA 注册](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/entity/hybm_entity_default.cpp#L293) 的例外。检查 [ResolveSliceTransportKey](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/entity/hybm_entity_default.cpp#L662) 结果，目标池缺失必要 Key 时在导入或准备阶段报告，不把空 Key 当成可访问池。
2. [导入端点](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/hybm/csrc/entity/hybm_entity_default.cpp#L986) 时缓存完整信息，首次 `Prepare`。切片导入后由 `UpdateRankOptions` 补齐 Key。沿用 [已有连接回调](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1008)，确保重复导入、晚到 Key 和重新入组不会重复创建 QP。实体层不按本机物理卡号提前过滤，选卡留在设备传输层。
3. 保留融合 DataOp 的已注册直传、未注册缓冲区中转、单次与批量完成处理。只读写 Proxy ↔ Provider 的既有业务范围，不因复用通道就开放 RDMA Provider 主动拷贝。若 Provider 初始化引入不需要的 Swap 或算子资源，在创建阶段按发起能力裁剪。
4. 验证新路径接管全部职责后，删除 `FillRdmaProviderOptionsLocked`、专用控制 URL、HELLO 交换、`RdmaProxyTransportManager` 和 `RdmaProviderControlServer`。逐一检查旧设备上下文、完成通知、公共控制 I/O 的调用者后再清理，保留底层 RDMA 自身需要的资源。

### 端点和内存信息如何对应

以 A2 上一个可见卡顺序为 4、7 的 Provider 为例。Proxy 优先匹配物理卡 7，选中的原始下标是 1。导入阶段应使用第 1 号端点及第 1 号 Key（下标从 0 开始）。即使过滤后只剩卡 7，也不能拿过滤后下标 0 去索引原始 Key 数组。Provider 侧用同一选择规则把该 Proxy 的请求交给卡 7 的单卡实例。Host RDMA 没有此步骤。

| 阶段 | 交接内容 | 谁保留状态 |
| --- | --- | --- |
| 实体导入 | rank、协议、NIC、后端私有端点，必要时携带有序卡列表 | Entity 按 rank 保存完整描述，传输层选择端点并记住原始索引 |
| 切片导入 | 所属 rank、GVA、实际长度、对应的注册 Key | Segment 保存地址归属，传输层将 Key 绑定到已选端点。缺项或不匹配时返回错误 |
| 退出与重入 | 只传待移除的 rank | 删除该 rank 的路由、导入 Key、端点和窗口。重入时用新描述重新选择，不能复用旧索引 |

### 什么时候算合并完成

- 从 `SmemBmEntry` 沿融合主流程能读完创建、导入、建链、拷贝和退出。选择部署角色集中在入口，选卡、协议握手、MR 注册不进入 Entity 的拷贝循环。
- 沿用协议本身的握手与重连机制，删除 Proxy 专用传输和重复的控制握手。`Prepare` 和 `UpdateRankOptions` 共用同一份 rank 信息。连接查询和读写使用同一条有效路由。
- 按 rank 移除时仅清空相应对端。整组退出时先按现有调用约定停止提交，释放依赖通道的资源，注销本地 MR 后再解除映射和释放池。保留关闭失败时保护仍被引用内存的行为，按资源状态处理，不能简单删掉错误分支。

## 合入顺序与验证

| 顺序 | 可独立评审的交付 | 合入前要证明 |
| --- | --- | --- |
| 1 | 补融合与独立基线用例，拒绝独立 HOST_SHM 组合，移除 Proxy 映射和同机旁路 | 旧配置有明确迁移提示。两套旧 RDMA 服务仍可获得 Provider 池，纯 URMA 和融合 SHM 行为不变。 |
| 2 | Host RDMA 双端切到融合 HCOM，独立 Provider 改用普通切片 | 两种 rank 顺序均通过，覆盖已注册 HBM 无 Swap 读、断链重连、退组后不重连。 |
| 3 | 补齐 Device RDMA 单卡无池对端与多卡注册能力，再成对切换 Proxy 和 Provider | A2 单卡同物理卡、多卡端口降级、端点与 Key 对齐、注册失败回滚及双机读写通过。单卡原型不替换仍需多卡的生产路径。 |
| 4 | 删除旧服务和独立共享池残留，合并归属判断，清理构建、文档、测试 | 检查引用及资源释放，回归融合、SDMA、Device URMA 和两种 RDMA。 |

### 验证计划

下列命令是实施后的验证入口。本文基于代码走查，尚未执行实现变更、UT、真机 ST 或性能测试。[上一轮验证](../2026-12-30/a5-pr1949-benchmark.md) 提供 A2 同机同卡和 A5 同机异卡基线。该记录的 A5 双端为单机模拟，Provider 退出后的设备引用问题也需复测。

```bash
bash script/run_ut.sh --fast SmemBmTest
bash script/run_ut.sh --fast HybmConnBasedSegmentTest
bash script/run_ut.sh --fast HybmEntityDefaultTest
bash script/run_ut.sh --fast HybmComposeDataOpTest
bash script/run_ut.sh --fast HcomTransportManagerTest
bash script/run_ut.sh --fast HybmDataOpHostRdmaTest
bash script/run_ut.sh --fast RdmaAicpuMockTest
bash script/run_ut.sh --fast DeviceRdmaHcommTransportManagerTest
bash script/run_ut.sh --fast MultiDeviceTransportManagerTest
```

**同机起测示例**　A2 和 A5 分别执行对应命令。A5 需保证 Provider 与 Proxy 能看到可互通的异卡。双机及 Host RDMA 的网卡、Store 地址按 [benchmark 说明](https://gitcode.com/Ascend/memfabric_hybrid/blob/672e3c29a3ff537fd3940567f290d8f9902f2540/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/README.md#L87) 配置。

```bash
mfcli benchmark bm --deployment-mode standalone --protocol device_rdma --device 0 --direction D2rH,rH2D
mfcli benchmark bm --deployment-mode standalone --protocol device_urma --device 0,1 --direction D2rH,rH2D
```

- **功能**　核对逐块数据、单次和批量、注册和未注册、本地与远端混合地址、无效范围、无可达卡、退组重入与失败回滚。检查无池 Proxy 不相互建链，Provider 原有操作限制仍生效。用纯协议同机和真实双机分别回归，不能用同机模拟替代双机结果。
- **性能与资源**　以固定基线和候选提交在相同机型、驱动、CANN、可见卡、NUMA、页配置、块长及批量下对比建池耗时、建链耗时、读写带宽、退出后 FD、设备引用和 MR 数。分别记录融合和独立数据。旧 SHM 与纯 URMA 的差异单列，尤其关注小块批量，不预设一定提速。
- **结构**　检查生产调用链、构建清单和测试桩。不得残留独立共享池依赖、专用 Provider 监听端口或基于专用类类型的读写分流。错误日志保留阶段、本端与对端 rank、协议、设备及返回码，不输出内存 Key 内容。

### 兼容性与待确认项

1. **旧配置的处理。** 本文建议显式拒绝独立部署的 HOST_SHM 组合。发布前确认是否需要过渡版本。C/Python 函数签名不变，配置行为有变化。传输端点和 Key 的交换格式变更需要同组升级或回退，混合版本未经验证。
2. **多卡与空池能力。** 先验证 AICPU、HCOMM 对无池对端的握手和完成通知。若后端不满足要求，在对应协议层解决，保留旧发布版本直至验证通过，避免向公共主流程添加临时分支。
3. **不随本次扩展的能力。** 同机多 Provider 准入、RDMA Provider 主动 G2G、以 Device Copy 替换普通 BM 批量传输均需单独评审。本提案尚未关联新的实现 Issue 或 PR。
