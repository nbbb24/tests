# PR #1949 完整代码串讲：独立部署 URMA 复用融合部署路径

> **对应 PR**：`Ascend/memfabric_hybrid#1949`（`refac` 分支）  
> **对比基线**：`upstream/master` (`207e0749`) → `origin/refac` (`a8365f07`)  
> **改动规模**：47 个文件（新增 2，删除 10，修改 35），`+3699 / -4606`，**净删约 907 行**  
> **配套架构收敛文档**：[`standalone-urma-convergence-guide.md`](./standalone-urma-convergence-guide.md)

---

## 0. 总体概览：这个 PR 到底干了什么？

### 一句话总结
把 **Device URMA 独立部署（`STANDALONE`）** 原本单独维护的一套控制面 + 代理层（约 2900 行代码）彻底删掉，让独立部署的 Proxy 和 Provider **复用融合部署（`IN_PROCESS`）的 `ComposeTransportManager` + `DeviceUrmaTransportManager` + `DataOpDeviceURMA` + `SMEM ConfigStore` 主路径**，并用一个薄的多卡装饰器 `MultiDeviceTransportManager` 吸收 Provider 多 NPU 的差异；同时把 **Device RDMA 独立部署** 原样留在原有路径不动，并为后续 RDMA 收敛预留了通用接口。

### 架构前后对比

```mermaid
flowchart TB
    subgraph BEFORE["改造前（master）"]
        direction TB
        B_FUSED["融合部署 URMA"] --> B_CTM["ComposeTransportManager"]
        B_CTM --> B_DUTM["DeviceUrmaTransportManager"]

        B_SP["独立 URMA Proxy"] --> B_PROXY["UrmaProxyTransportManager (删)"]
        B_PROXY -->|私有控制面 RPC| B_CTRL["UrmaProviderControlServer (删)"]
        B_CTRL --> B_PDEV["UrmaProviderDevice (删)"]
        B_PDEV --> B_DUTM2["DeviceUrmaTransportManager (passive_/WaitRankReady)"]
    end

    subgraph AFTER["改造后（PR #1949）"]
        direction TB
        A_FUSED["融合部署 URMA"] --> A_CTM["ComposeTransportManager"]
        A_SP["独立 URMA Proxy (单卡)"] --> A_CTM
        A_SPR["独立 URMA Provider (多卡)"] --> A_CTM

        A_CTM -->|单卡: allVisibleDevices=false| A_DUTM["DeviceUrmaTransportManager"]
        A_CTM -->|多卡: allVisibleDevices=true| A_MDTM["MultiDeviceTransportManager (新增装饰器)"]
        A_MDTM -->|封装 N 张卡| A_DUTM

        A_CTRL["SMEM ConfigStore (通用 PendingLeave 排空)"] -.控制面信息交换.-> A_CTM
    end
```

### 删 / 增 / 改概览
- **删除 10 个文件（~2900 行）**：
  - `src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.{h,cpp}`
  - `src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.{h,cpp}`
  - `src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.{h,cpp}`
  - `src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.{h,cpp}`
  - `src/hybm/csrc/mm/hybm_conn_based_provider.cpp`（并入 `hybm_conn_based_segment.cpp` + `hybm_host_shm_util.cpp`）
  - `test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp`
- **新增 2 个文件**：
  - `src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.{h,cpp}`（`.h` 95 行 / `.cpp` 823 行）
- **修改 35 个文件**：覆盖 `transport`、`ts_engine`、`entity`、`data_operation`、`common/mm`、`smem/config_store` 及 8 个单测文件。

### 贯穿全 PR 的 4 条主线
1. **传输层合流**：用 `TransportOptions::{standalone, allVisibleDevices}` + `MultiDeviceTransportManager` 让单卡/多卡 URMA 统一实现 `TransportManager`，`DataOpDeviceURMA` 彻底不感知“融合 vs 独立”。
2. **实体与数据面合流**：`ImportForTransport(bool includeMemoryKeys)` 统一端点/切片导入；单笔与批量拷贝共用 `HybmCopyGroupClassifier`；Provider 间 G2G 迁移统一走 `HostComposeDataOp`，删掉私有 `providerPeerClient_`。
3. **共享内存池复用**：抽取 `HostShmPool`，`HybmHostShmSegment` 与 `HybmConnBasedSegment` 共用建池、映射与释放；收紧 `HybmConnBasedSegment` 锁粒度与边界校验。
4. **SMEM 通用退组排空**：`SmemGroupManagerServer` 按通用角色 `SMEM_GROUP_RANK_ROLE_PROVIDER` 触发 `PendingLeave`（零协议字段变更），避免 Provider 退组时 Proxy 还在打 URMA 流量。

---

## 1. 端到端全生命周期串讲

先沿着一条真实运行链路把 4 个模块串起来，再逐模块看源码细节。

### 1.1 初始化与对象装配

入口在 `MemEntityDefault::InitTransManager` (`src/hybm/csrc/entity/hybm_entity_default.cpp`) (`L1764`) 与 `InitDataOperator` (`src/hybm/csrc/entity/hybm_entity_default.cpp`) (`L1817`)：

| 部署模式 | 角色判断 | `transportManager_` | `dataOperator_` | 说明 |
|---|---|---|---|---|
| 融合部署 (`IN_PROCESS`) | — | `ComposeTransportManager` → 单卡 `DeviceUrmaTransportManager` | 原融合 DataOp 组合 | 行为与 `master` 保持一致 |
| 独立 URMA Proxy | `isStandalone && !isProvider` | `ComposeTransportManager` (`standalone=true, allVisibleDevices=false`) → 单卡 `DeviceUrmaTransportManager` | `HostComposeDataOp`（含 `DataOpDeviceURMA` + 本地 SHM） | 复用融合单卡 URMA，开启 `localShmUrmaEnabled_`（A5 本机 URMA） |
| 独立 URMA Provider | `isStandalone && isProvider` | `ComposeTransportManager` (`standalone=true, allVisibleDevices=true`) → `MultiDeviceTransportManager` → N × `DeviceUrmaTransportManager` | `HostComposeDataOp`（含 `DataOpDeviceURMA` + 本地 SHM） | 不再起私有控制面 Server；Provider 间 G2G 直接复用 `HostComposeDataOp` |
| 独立 RDMA Proxy / Provider | `standaloneDeviceRdma` | 保持原有 `InitProviderService` / `isProxy` 路径 | 保持原有逻辑 | 本 PR 明确不改动 RDMA 独立部署路径 |

### 1.2 建池与内存注册

1. **段建池（`HybmConnBasedSegment::ReserveMemorySpace` / `AllocLocalMemory`）**：
   - 调用公共 `HostShmPool` (`src/hybm/csrc/common/hybm_host_shm_util.cpp`) 创建/映射共享内存（大页 `hugetlbfs` 或 `memfd` + 可选 NUMA `MPOL_INTERLEAVE`）。
2. **传输层注册（`MemEntityDefault::AllocLocalMemory`, `L259`）**：
   - 仅 `standaloneDeviceRdma` 的 Provider 跳过向 `transportManager_` 注册；
   - **独立 URMA Provider 也会调用 `transportManager_->RegisterMemoryRegion(mr)`**。
3. **多卡注册（`MultiDeviceTransportManager::RegisterMemoryRegion`, `L299`）**：
   - 遍历每张可见 NPU 卡：
     1. 切换 ACL 设备上下文（`SetCurrentContext` + `RefreshCurrentDevice`）；
     2. 对 Host 内存调 `HalHostRegister` 得到该卡专属 `deviceVa`（DVA）；
     3. 调单卡 `DeviceUrmaTransportManager::RegisterMemoryRegion` 注册到该卡 URMA 通道；
   - 任意一张卡失败，立即调用 `RollbackRegistrationLocked` 逐卡反注册并释放 DVA，保证无状态残留。

### 1.3 入组、无握手对称选卡与建链

独立 URMA 删掉了 `UrmaProviderControlServer` 后，**怎么在两端不额外握手的前提下完成多卡对单卡 / 多卡对多卡的选卡？**

完整链路分两阶段，都在 `MemEntityDefault::ImportForTransport` (`src/hybm/csrc/entity/hybm_entity_default.cpp`) (`L1578`) 合流：

1. **阶段一：实体入组（`ImportEntityExchangeInfo` → `ImportForTransport(false)`）**：
   - 每个 rank 在导出实体信息时调用 `GetPrivateData()`：
     - 单卡 Proxy 导出自己的 `(eid, phyDevId)`；
     - 多卡 Provider 在 `MultiDeviceTransportManager::GetPrivateData()` (`L391`) 中把所有可见卡按 `phyId` 升序打包成 `CARD_LIST` 放进 `TransportPrivateData`。
   - 对端收到后，经 `ComposeTransportManager::Prepare` 进入 `MultiDeviceTransportManager::PrepareRanks`（或单卡 `ProjectPeerCard`）：
     - **对称选卡核心（`SelectMatchedCards`, `L489`）**：两端拿到相同的 `(localCards, peerCards)`（均已按 `phyId` 升序），执行完全对称的确定性算法：
       1. 优先匹配相同 `phyId` 的卡（若双方有交集，取 `phyId` 相同的确定性配对）；
       2. 若无同 `phyId` 交集，按统一规则取固定映射（对称消歧，依赖 `localRank` vs `peerRank` 保证 A 选 `(card_i, card_j)` 时 B 必然选 `(card_j, card_i)`）。
     - 选中本地卡后，在该卡对应的 `DeviceUrmaTransportManager` 上执行 `Prepare` / `UpdateRankOptions`，并在 `rankCardIndex_[peerRank]` 记录路由表。
2. **阶段二：切片导入（`ImportSliceExchangeInfo` → `ImportForTransport(true)`）**：
   - 把切片导出的 `TransportMemoryKey`（多卡 Provider 用长度前缀打包了每张卡的 key）交给 `UpdateRankOptions`；
   - `MultiDeviceTransportManager` 自动按已选中的卡拆出对应那张卡的 `TransportMemoryKey` 喂给对应单卡 `DeviceUrmaTransportManager`。
3. **建链（`ConnectRank(rankId)`）**：
   - `DeviceUrmaTransportManager::BuildPeerChannelDesc` (`L2011`) 在 `standalone_` 模式下：
     - 统一按 `rankId_ > peerRank` 决定哪端做 Client、哪端做 Server（彻底取消了旧的 `passive_` 标志）；
     - 端口固定为 `STANDALONE_PORT_BASE (60001) + min(rankId_, peerRank)`；
   - `DeviceUrmaTransportManager::ConnectRank(rankId)` (`L2074`) 改为**仅等待目标 `rankId` 的通道就绪**（融合与独立语义完全一致，不再全局阻塞等所有 rank）。

### 1.4 数据面拷贝（单笔 & 批量）

入口在 `MemEntityDefault::CopyData` (`src/hybm/csrc/entity/hybm_entity_default.cpp`) (`L1188`) 与 `BatchCopyData` (`src/hybm/csrc/entity/hybm_entity_default.cpp`) (`L1240`)：

- **融合部署**：走精简后的 `ResolveCopyRank` (`L1630`)，直接做 GVA 窗口解析与段查询，不再维护旧的 `LocateAddrAndRank`。
- **独立部署（单笔与批量统一走同一套分类器）**：
  1. 先由 `HybmConnBasedSegment` 查出地址归属 `AddressInfo`（`LOCAL_HOST` / `LOCAL_PROVIDER_SHM` / `REMOTE_PROVIDER` / `UNKNOWN`）；
  2. **快速失败**：单笔和批量只要 `src` 或 `dst` 为 `UNKNOWN`，统一立即返回 `BM_GVA_NOT_FOUND`（避免下发非法地址）；
  3. 调 `ClassifyCopyAddress` (`src/hybm/csrc/entity/hybm_copy_group_classifier.cpp`) (`L43`) 判出 `(rank, isLocal)`：
     - 双端 `isLocal`（如 Proxy 访同机 Provider SHM）→ 进 `localGroupMap`（本地内存拷贝，或 A5 启用 `localShmUrmaEnabled_` 时走本机 URMA）；
     - 任一端远端 → 进 `remoteGroupMap` → 走 `DataOpDeviceURMA` → `ComposeTransportManager` →（若是多卡 Provider，经 `MultiDeviceTransportManager::Dispatch` / `TransferRemoteBatchAsync` 路由到对应单卡）→ `DeviceUrmaTransportManager`。
  4. **Provider 间 G2G 迁移**：因为 URMA Provider 也装配了 `HostComposeDataOp`，G2G 直接走上面的标准路径，不再需要单独的 `providerPeerClient_`。

### 1.5 优雅退组与异常驻留保护

1. **SMEM 退组排空（`SmemGroupManagerServer`）**：
   - 当 `SMEM_GROUP_RANK_ROLE_PROVIDER` 角色带 `reqId != 0` 发起退组（`Checkout`）时，服务端挂起 `Leave` 响应（登记 `pendingLeaves_`），先向所有在线对端下发 `REMOVE`；
   - 等所有对端回复 `REMOVE` ACK（或对端断链 / 下发失败 / 5 秒超时）后，再向退出的 Provider 返回 `Leave` 成功；
   - 排空期间拒绝该 rank 重复加入/重连/上报链路状态，防止新旧状态串扰。
2. **HYBM 本地清理（`UnmapRank` / `RemoveImported` / `ReleaseResources`）**：
   - 统一通过 `EraseImportedRankInfo` 清理各表；
   - `RemoveRanks` 在 `MultiDeviceTransportManager` 中**先查路线、释锁后再调底层单卡 `RemoveRanks`**，避免等待通道排空时死锁；
   - 若独立部署 `CloseDevice()` 失败（底层硬件仍有未释放引用），通过 `RetainUnreleasedTransport` 延迟保活底层传输与 backing memory，防止 UAF；`DataOpDeviceURMA::FreeSwapMemory` 仅在 `UnregisterMemoryRegion` 失败**且** `transportManager_->RetainsRegistration(addr)` 为真时跳过释放 swap 内存。

---

## 2. 模块一：传输层复用与多卡装饰器

### 2.1 `TransportManager` 基类扩展

文件：`src/hybm/csrc/transport/protocol/hybm_transport_manager.h`、`src/hybm/csrc/transport/common/hybm_transport_common.h`

- **配置结构新增字段**：
  - `TransportOptions::standalone`：标记独立部署模式（控制端口规则、选卡策略、key 裁剪等）。
  - `TransportOptions::allVisibleDevices`：标记是否使用 `MultiDeviceTransportManager` 接管全部可见 NPU（URMA Provider 为 `true`）。
  - `TransportMemoryRegion::deviceVa`：支持调用方传入已做完 `HalHostRegister` 的卡内 DVA。
  - `TransportPrivateData::phyDevId`：单卡端点携带物理卡号，供对端做同 `phyId` 优先选卡。
- **基类新增虚接口（全部给出安全默认实现，不破坏 RDMA/HCOM/TCP 子类）**：
  - `CanConnectPeer(const TransportPrivateData &)` (`L114`)：校验对端是否能与本端连通（如本地 URMA 端点唯一性校验）。
  - `RetainsRegistration(uint64_t addr)` (`L120`)：当 `UnregisterMemoryRegion` 失败时，查询该地址是否仍被底层硬件/驱动强引用。
  - `SupportsHbmSwap()` (`L126`)：多卡 Provider 无单卡 HBM swap 语义，返回 `false` 让 `DataOpDeviceURMA` 跳过 swap 内存申请。
  - `CurrentThreadPendingCount()` (`L131`)：查询当前线程尚未同步的异步任务数。
  - `GetConnectedMask(uint32_t rankId)` (`L90`)：把 `GetConnectedProtocols(rankId)` 汇总成 bitmask，供 `ComposeTransportManager::GetLiveProtocols` 复用。

### 2.2 新增 `MultiDeviceTransportManager` 逐函数深挖

文件：`src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.h` / `src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp`（823 行）

定位：**面向多 NPU 的 `TransportManager` 装饰器**。对外表现为一个标准 `TransportManager`，内部持有按 `phyId` 排序的 `cards_` 列表（每张 `Card` 对应一个单卡 `DeviceUrmaTransportManager` + `DeviceContext`）和 `rankCardIndex_`（`peerRank -> localCardIdx`）路由表。

1. **`OpenDevice` (`L134`) 与 `CloseDevice` (`L208`)**：
   - 防重入：若 `opened_` 为真直接返回错误；析构函数在 `opened_` 时兜底调 `CloseDevice()`。
   - 枚举所有可见设备，读取物理卡号 `phyId` 并**按 `phyId` 升序排序**（这是两端对称选卡的前提）。
   - 为每张卡创建独立的 `DeviceContext` 和单卡 `DeviceUrmaTransportManager`，逐卡 `OpenDevice`。
   - 任意一张卡打开失败时，逆序关闭已打开的卡并清空 `cards_`，避免半初始化泄漏。
2. **`RegisterMemoryRegion` (`L299`) / `UnregisterMemoryRegion` (`L349`) / `Binding` (`L242`)**：
   - 在每张卡上执行 `Binding::Register`：切到该卡 ACL Context → 若是 Host 内存则 `HalHostRegister` 获取卡内 `deviceVa` → 调单卡 `RegisterMemoryRegion`。
   - 若第 `i` 张卡失败，调 `RollbackRegistrationLocked(i, addr, ...)` (`L284`) 把 `[0, i)` 已注册的卡和 DVA 全部回滚。
   - `RetainsRegistration(addr)` (`L375`)：只要任一卡仍保留该地址的注册（如反注册失败后残留），就返回 `true`。
3. **`GetPrivateData` (`L391`) & `QueryMemoryKey` (`L420`) & `DecodeCards` (`L69`)**：
   - `GetPrivateData`：把所有卡的 `TransportPrivateData` 编码为 `CARD_LIST` 负载，兼容单卡与多卡对端解析。
   - `QueryMemoryKey`：从每张卡查询单卡 `TransportMemoryKey`，按长度前缀（length-prefixed）顺序拼接进总 `TransportMemoryKey`。
   - `DecodeCards`：允许单卡 `TransportMemoryKey` 为空（适配“阶段一仅导入端点、阶段二再导入切片 key”或零容量对端）。
4. **对称选卡：`SelectMatchedCards` (`L489`) & `ProjectPeerCard` (`L477`)**：
   - 核心问题：Provider 有多张卡 `[P_0, P_1, ...]`，对端（Proxy 单卡或另一 Provider 多卡）有 `[Q_0, ...]`，两端各自独立运行 `PrepareRanks`，**必须在没有额外握手的情况下选出互为镜像的 `(localCard, peerCard)`**。
   - 算法要点：
     - 两端卡片列表均按 `phyId` 升序排列；
     - 第一优先级：寻找相同 `phyId` 的卡对；
     - 第二优先级（无同 `phyId` 交集）：基于确定性索引规则选出唯一卡对，且当双方互换 `(local, peer)` 角色时，结果严格对称（A 选 `(L_a, R_b)` ⇔ B 选 `(R_b, L_a)`）。
   - `ProjectPeerCard`：供**单卡 Proxy**在 `ComposeTransportManager` 中复用同一套选卡函数，确保 Proxy 对多卡 Provider 与 Provider 对 Proxy 使用**同一份 C++ 逻辑**，不会出现两边算法漂移。
5. **`PrepareRanks` (`L555`) 与回滚/换卡清理**：
   - 对一批 peer ranks 计算各自目标 `cardIdx`，按卡分组后下发到单卡 `Prepare` / `UpdateRankOptions`。
   - **换卡清理**：如果某 `peerRank` 之前路由在 `oldCardIdx`，这次更新后迁到了 `newCardIdx`，会通知旧卡 `RemoveRanks({peerRank})`，防止旧卡残留陈旧连接。
   - **失败回滚**：如果其中某张卡 `Prepare` 失败，调 `RollbackPreparedCardsLocked` (`L532`) 清理本次已准备的卡，保证路由表与底层一致。
6. **无阻塞锁并发设计（非常关键！）**：
   - **`Dispatch` (`L644`)**（被 `ConnectRank` / `ReadRemote` / `WriteRemote` / `Synchronize` 等复用）：先短持 `mutex_` 查 `rankCardIndex_` 拿到 `TransManagerPtr` 拷贝，**释放 `mutex_` 后再调用底层方法**。
   - **`RemoveRanks` (`L603`)**：先持锁按卡分组摘除路由表并拷贝卡指针，**释放 `mutex_` 后再调用各卡 `RemoveRanks`**。
     - *为什么必须释锁？* 底层 `DeviceUrmaTransportManager::RemoveRanks` 内部会等待在途流量排空；如果在途请求又需要进 `Dispatch` / `Synchronize`，持外层 `mutex_` 调底层会立刻死锁。
   - **`SynchronizeRanks` (`L721`) & `TransferRemoteBatchAsync` (`L771`)**：同理，先在锁内把 `rankIds` / `groupMap` 按本地卡分组并拿到卡指针列表，**释锁后再逐卡下发**，最后汇总 `localIndices` / `unregisteredGroups` / `batchRanks`。
   - **`GetConnectedProtocols` (`L663`)**：未找到路由时静默返回 `{}`（不再打误导性 ERROR 日志，因为周期性探测未建链 rank 属于正常路径）。

### 2.3 `DeviceUrmaTransportManager` 精简与收敛

文件：`src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h` / `src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp`

- **删除的独立部署特化**：移除了 `passive_` 标志、`WaitRankReady`、`OpenDeviceOnUserDevice`、`RegisterMappedHostMemory`、`Prepare(options, port)` 重载——不再为独立模式维护第二套建链状态机。
- **`BuildPeerChannelDesc` (`L2011`)**：
  - 融合模式完全保持 `master` 原逻辑；
  - 独立模式（`standalone_`）统一用 `rankId_ > peerRank` 决定 Client/Server，端口用 `STANDALONE_PORT_BASE (60001) + min(rankId_, peerRank)`（注：该端口公式在多 Provider 共机场景下需结合 A5 硬件验证确认，详见第 8 节）。
- **`ConnectRank(uint32_t rankId)` (`L2074`)**：
  - 改为**只等待目标 `rankId` 的通道连接完成**，不再阻塞等待其他不相关 rank，融合与独立模式行为对齐。
- **`QueryMemoryKey` (`L1656`)**：
  - 在 `standalone_` 模式下把返回的 `TransportMemoryKey` 裁剪到实际有效字节长度（避免多卡 `MultiDeviceTransportManager` 拼接多个固定最大缓冲时越界或膨胀）。
- **`CanConnectPeer` (`L812`)**：
  - 校验本机是否能唯一匹配到合法本地 URMA 端点，配合 `urma_topo_manager.{h,cpp}` 恢复了 EID 查询失败即刻返回的行为（`4c7edf6e`）。
- **`RetainsRegistration` (`L1650`)**：
  - 精准报告某个 `addr` 是否仍在 `mrs_` 注册表中（如底层反注册失败导致未移除）。

### 2.4 `ComposeTransportManager` 装配与批提交

文件：`src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h` / `src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp`

- **`OpenDeviceTransport` (`L127`) & `OpenDevice` (`L217`)**：
  - 当 `options.allVisibleDevices` 为 `true` 时，创建并打开 `MultiDeviceTransportManager`；
  - 当单卡独立 URMA 时，记录 `singlePhyId_`，并在 `Prepare` / `UpdateRankOptions` 中复用 `MultiDeviceTransportManager::ProjectPeerCard` 从多卡 Provider 的 `CARD_LIST` 中挑出匹配卡。
- **统一的 `mrs_` 引用计数（`RegisterMemoryRegion` `L298` / `UnregisterMemoryRegion` `L328`）**：
  - 统一在 `mrsMutex_` 保护下维护注册表；`CloseDevice` (`L272`) 成功时清理 `singlePhyId_` 和 `mrs_`。
- **`GetLiveProtocols` (`L573`)**：
  - 统一改为 `manager->GetConnectedMask(rankId) & candidates`，替代原来硬编码假设。
- **`TransportBatch::Submit` (`L795`)**：
  - 多卡/多传输提交时，把未注册索引向量改为 **append 合并**（而不是 `std::map::merge`，`merge` 在 key 冲突时会直接丢弃重复 rank 的索引列表！这是之前一个非常隐蔽的 bug）。
- **透传新能力**：实现 `RetainsRegistration` (`L364`) 与 `CurrentThreadPendingCount` (`L374`)。

### 2.5 `HybmStreamManager` 多卡线程流隔离

文件：`src/hybm/csrc/ts_engine/hybm_stream_manager.h` / `src/hybm/csrc/ts_engine/hybm_stream_manager.cpp`

- **背景问题**：以前 `GetThreadAclStream` 假设“一个线程只用一张 NPU 卡”，只缓存单个 `void *stream`。独立 URMA Provider 引入 `MultiDeviceTransportManager` 后，同一个工作线程会轮流往多张卡提交拷贝任务。
- **核心改动**：
  - 线程局部缓存改为 `std::unordered_map<uint32_t, AclrtStream>`（按 `devId` 隔离）；
  - `AclrtStream` 在创建时记录所属 ACL `context_`，析构时先切回 `context_` 再销毁 stream（防止在错误设备上下文下 destroy stream 崩溃），并显式禁用拷贝与移动构造；
  - 全局活跃流登记表改为 `std::unordered_multimap`（同一线程 `tid` 可同时挂多张卡的 stream），供 `AbortAllThreadAclStreams` (`L159`) 与 `UnregisterThreadAclStream` (`L186`) 精确管理。

---

## 3. 模块二：实体编排与数据面

### 3.1 `MemEntityDefault` 装配与建池

文件：`src/hybm/csrc/entity/hybm_entity_default.h` / `src/hybm/csrc/entity/hybm_entity_default.cpp`

- **`InitTransManager` (`L1764`)**：
  - 角色判断统一用清晰的 `isProvider` / `isProxy`；
  - 仅 **独立 RDMA** 走旧的 `InitProviderService` / 代理逻辑；
  - **独立 URMA** 无论 Proxy 还是 Provider，统一走 `ComposeTransportManager`：
    - `options.standalone = true`
    - `options.allVisibleDevices = isProvider`
- **`InitDataOperator` (`L1817`)**：
  - 独立 URMA Provider 同样创建 `HostComposeDataOp`（彻底删除旧的 `providerPeerClient_` 专用 G2G 通道）；
  - `localShmUrmaEnabled_` 通过 `ResolveHostComboRole` 按初始化配置正确判定（修复 A5 Proxy 本机 URMA 开关因初始化顺序误关的问题，对应提交 `d3884453`）。
- **`AllocLocalMemory` (`L259`)**：
  - 只有 `standaloneDeviceRdma` 的 Provider 跳过 `transportManager_->RegisterMemoryRegion`；独立 URMA Provider 正常注册到多卡 `MultiDeviceTransportManager`。

### 3.2 `ImportForTransport` 两阶段合流

- `ImportEntityExchangeInfo` (`src/hybm/csrc/entity/hybm_entity_default.cpp`) (`L926`) → 调 `ImportForTransport(false)`（只同步端点信息，允许尚无切片 memory key）；
- `ImportSliceExchangeInfo` (`src/hybm/csrc/entity/hybm_entity_default.cpp`) (`L805`) → 调 `ImportForTransport(true)`（附带切片 memory keys，并对 RDMA Proxy 保留控制面 URL）；
- `ImportForTransport` (`src/hybm/csrc/entity/hybm_entity_default.cpp`) (`L1578`) 把两段重复的拼装、`Prepare` / `UpdateRankOptions` 逻辑收成一份；
- `ReadEntityExportInfo` / `ReadSliceTransportKey` 放开原 `MAX_TRANSPORT_KEY_WORDS` 的固定字数上限，以承载多卡 Provider 的 `CARD_LIST` 和多卡 `TransportMemoryKey`。

### 3.3 `CopyData` / `BatchCopyData` 与 `HybmCopyGroupClassifier`

文件：`src/hybm/csrc/entity/hybm_entity_default.cpp` (`L1188` / `L1240` / `L1630`)、`src/hybm/csrc/entity/hybm_copy_group_classifier.h` / `src/hybm/csrc/entity/hybm_copy_group_classifier.cpp`

- **融合路径**：用精简的 `ResolveCopyRank` (`L1630`) 替代旧的 `LocateAddrAndRank`（见第 7 节 FAQ 详细解释）。
- **独立路径**：
  - 单笔 `CopyData` 与批量 `BatchCopyData` 共用 `ClassifyCopyAddress` (`src/hybm/csrc/entity/hybm_copy_group_classifier.cpp`) (`L43`) 和 `BuildCopyGroupMaps` (`src/hybm/csrc/entity/hybm_copy_group_classifier.cpp`) (`L57`)；
  - `AddressScope::UNKNOWN` 检查：在单笔和批量下发前，只要 `src` 或 `dst` 落在本机已知 Provider 切片范围外，统一直接返回 `BM_GVA_NOT_FOUND`（`a5174e8c`）；
  - `GvaWindowResolver` (`L18`) 缓存上一次命中的 rank 窗口（`lastRank_`, `lastWindowBase_`），加速连续地址批量分类。

### 3.4 `DataOpDeviceURMA` 去代理耦合

文件：`src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp`

- 彻底删除对 `UrmaProxyTransportManager` 的头文件依赖、`dynamic_cast` 和 `UsesProxy` 分支——`DataOpDeviceURMA` 只面向抽象 `TransportManager` 编程。
- **`Initialize` (`L52`) / Swap 内存**：通过 `transportManager_->SupportsHbmSwap()` 判断是否需要初始化 HBM swap 缓冲（多卡 Provider 返回 `false` 直接跳过）。
- **`FreeSwapMemory` (`L133`)**：
  - 总是尝试 `transportManager_->UnregisterMemoryRegion(swapAddr)`；
  - 仅在反注册失败 **且** `transportManager_->RetainsRegistration(swapAddr)` 返回 `true` 时，才跳过释放 swap 内存（防止把仍被硬件引用的内存归还给 allocator；而在测试或未注册场景下不会无故泄漏）。

### 3.5 链路查询、退组清理与异常保活

- `QueryDataLinkStates` (`L1884`) & `CanReachDataOperators` (`L1917`)：通过统一的 `transportManager_->GetConnectedMask` / 协议检查判断连通性。
- `UnmapRank` (`L1058`) / `RemoveImported` (`L1090`) / `EraseImportedRankInfo` (`L1137`)：抽离共用清理函数，确保 entity 映射表、segment 映射、transport rank 状态同步清理。
- `ReleaseResources` (`L1993`)：若独立部署下 `transportManager_->CloseDevice()` 返回失败，通过 `RetainUnreleasedTransport` 保活相关对象，避免在硬件未完全排空时析构内存导致踩踏。

---

## 4. 模块三：内存段与共享内存池复用

### 4.1 公共共享池工具 `HostShmPool`

文件：`src/hybm/csrc/common/hybm_host_shm_util.h` / `src/hybm/csrc/common/hybm_host_shm_util.cpp`

以前 `HybmHostShmSegment` 和旧 `hybm_conn_based_provider.cpp` 各自复制了一份共享内存创建、重试打开、大页/memfd 映射和 NUMA 交错绑定逻辑。本 PR 将它们抽成 7 个职责清晰的静态工具函数，**两类段共同复用**：

| 函数（`hybm_host_shm_util.cpp`） | 行号 | 职责 |
|---|---|---|
| `HostShmPool::Directory(bool huge)` | `L150` | 返回大页（`/dev/hugepages`）或普通共享内存目录 |
| `HostShmPool::MemfdPath(int pid, int fd)` | `L155` | 拼装 `/proc/<pid>/fd/<fd>` 供同机进程跨进程映射 |
| `HostShmPool::OpenPeer(path, rank)` | `L160` | 带重试地打开同机对端共享内存文件 |
| `HostShmPool::CreateFile(path, allowMissing)` | `L177` | 创建共享内存文件并分开检查加锁与清理失败（`e800b0fe`） |
| `HostShmPool::MapFile(...)` | `L216` | 文件预分配 + `mmap` 到指定 GVA 基址 |
| `HostShmPool::TryMapMemfd(...)` | `L238` | `memfd_create` + `mmap`（含可选 NUMA 交错） |
| `HostShmPool::Map(base, size, fd, interleave)` | `L261` | 底层固定地址 `MAP_FIXED` 映射 + 可选 `MPOL_INTERLEAVE` |

- `HybmHostShmSegment`（`hybm_host_shm_segment.{h,cpp}` (`src/hybm/csrc/mm/hybm_host_shm_segment.cpp`)）：改为直接复用 `HostShmPool`，同时恢复并保持融合部署原有的 1 GiB 大页分配策略（`b7238425`）及多 BM Entry 的共享内存命名隔离（`29f648f1`）。

### 4.2 `HybmConnBasedSegment` 合并与并发/校验加固

文件：`src/hybm/csrc/mm/hybm_conn_based_segment.h` / `src/hybm/csrc/mm/hybm_conn_based_segment.cpp`（合并原 `hybm_conn_based_provider.cpp`）

关键改动集中在 5 个点：

1. **锁外打开 + 锁内校验（消除持锁 sleep / I/O 阻塞）**：
   - `PreOpenLocalProviderShm` (`src/hybm/csrc/mm/hybm_conn_based_segment.cpp`) (`L1080`)：在**不持有 `mutex_`** 的情况下提前打开并重试同机 Provider 的 SHM 文件，结果（含 `fd` 与 `useHugetlbfs`）存入 `ProviderShmFile`；
   - `VerifyMappedProviderShm` (`src/hybm/csrc/mm/hybm_conn_based_segment.cpp`) (`L1154`)：在 `unique_lock` 内复用预打开的 `ProviderShmFile` 校验映射并提交状态，锁内无任何重试或睡眠。
2. **双角色边界校验（`PROVIDER` + `PROXY`）**：
   - 导入切片时，对 `PROVIDER` 和 `PROXY` 两种角色均严格校验 `info.gva` 与 `offset` 不越界、不溢出，堵住仅校验单一角色的漏洞。
3. **切片区间与已分配容量并发安全**：
   - `allocatedSize_` 统一纳入 `mutex_` 保护，在 `AllocLocalMemory` (`L214`) 增加、在 `ReleaseSliceMemory` (`L767`) 扣减；
   - `LocalSliceRangeLocked` (`src/hybm/csrc/mm/hybm_conn_based_segment.cpp`) (`L1262`)：精确计算当前有效本地切片区间（正确处理非零 `offset` 切片），配合 `ClassifyCopyAddress` 把本机访问限制在合法切片内。
4. **同机 Provider 重连覆盖映射**：
   - `ImportHostProvider` (`src/hybm/csrc/mm/hybm_conn_based_segment.cpp`) (`L1107`)：如果该同机 Provider 之前已映射过，先调用 `UnmapLocalProviderRegionAsReserved` (`L1033`) 恢复为预留区再重新映射，并刷新 `importedProviders_[rank]`，避免旧映射残留。
5. **完整释放与状态复位**：
   - `Unmap` (`L476`) 与 `FreeMemory` (`L518`) 清理 `importedProviders_`、归还共享内存文件与映射状态。

---

## 5. 模块四：SMEM Config Store 通用优雅退组

文件：`smem_group_manager_server.{h,cpp}` (`src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp`)、`smem_tcp_config_store_server.{h,cpp}` (`src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp`)

### 5.1 为什么可以做到“零协议变更”？

前期草案曾引入专用协议枚举 `SMEM_RANK_PROTOCOL_STANDALONE_URMA`，导致协议定义、打包器和 BM 入口耦合 URMA 细节。最终方案将其完全移除：
- `smem_group_manager_def.h`、`smem_message_packer.cpp`、`smem_bm_entry.cpp` 相对 `master` **零 diff**；
- 退组排空改为按**通用角色 `SMEM_GROUP_RANK_ROLE_PROVIDER`** 触发——这意味着未来 **独立 RDMA 收敛时可以直接复用同一套退组排空机制**，无需再改 SMEM。

### 5.2 `PendingLeave` 完整状态机

```mermaid
stateDiagram-v2
    [*] --> Active: Join 成功
    Active --> PendingLeave: Checkout(rankId, reqId!=0) 且 role==PROVIDER
    PendingLeave --> Left: 所有在线 peer 回复 REMOVE ACK
    PendingLeave --> Left: 剩余 peer 断链(OnLinkBroken) 或退组(Checkout)
    PendingLeave --> Left: SendBatchAddRemove 下发失败清除对应 peer
    PendingLeave --> Left: 超过 5s 超时兜底 (Driver 线程唤醒)
    PendingLeave --> [*]: Stop() 清理全部 pendingLeaves_
    Left --> [*]
```

源码对应关系（`src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp`）：
1. **进入排空（`Checkout`, `L422`）**：
   - 若退组的是 `PROVIDER` 且 `reqId != 0`（需要同步等待响应的优雅退组），把当前所有需通知的对端加入 `pendingLeaves_[rankId].peers`，挂起回复；同时调用 `ClearPeerFromPendingLeavesLocked(rankId)` (`L376`)，防止自身也在卡住其他正在退组的 Provider。
2. **4 类解除等待的路径**：
   - **正常 ACK**：`OnControlAck` (`L1023`) 收到某对端对 `REMOVE` 的确认后从 `peers` 剔除，若 `peers` 变空则唤醒 `driverCond_` 立即回复 `Leave` 成功；
   - **对端断链 / 退组**：`OnLinkBroken` (`L1122`) 与 `Checkout` (`L422`) 调用 `ClearPeerFromPendingLeavesLocked`；
   - **下发失败**：`SendBatchAddRemove` (`L1173`) 给某对端发送 `REMOVE` 失败时，直接从 `pendingLeaves_` 剔除该对端（避免永远等不到一个根本没发出去的 ACK）；
   - **5 秒超时兜底**：后台驱动线程定期检查超时并完成回复，防止单点僵死拖垮整个集群退组。
3. **排空期防重入**：
   - `AdmitJoinLocked` (`L205`)、`MarkRankReconnected` (`L341`)、`ApplyLinkStateReportLocked` (`L612`) 均检查 `pendingLeaves_`，拒绝处于排空中的 rank 重入、重连或覆盖链路状态。
4. **停机顺序修复**：
   - `SmemGroupManagerServer::Stop()` (`L1462`) 清理 `pendingLeaves_`；
   - `AccStoreServer::Shutdown` (`src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp` `L200`) **先停 `groupManager_` 再停 `accTcpServer_`**，防止驱动线程在停机瞬间向已销毁的 TCP server 发回包导致崩溃。

---

## 6. 全量 47 文件速查索引 & 单测覆盖

### 6.1 源码改动索引（38 文件：增 2 / 删 9 / 改 27）

| 模块 | 状态 | 文件路径 | 核心职责 / 变更要点 |
|---|---|---|---|
| **Transport (公共)** | M | `src/hybm/csrc/transport/protocol/hybm_transport_manager.h` | 新增 `CanConnectPeer` / `RetainsRegistration` / `SupportsHbmSwap` / `CurrentThreadPendingCount` / `GetConnectedMask` |
| | M | `src/hybm/csrc/transport/common/hybm_transport_common.h` | `TransportOptions::{standalone, allVisibleDevices}`、`deviceVa`、`phyDevId` |
| | M | `src/hybm/csrc/transport/common/device_kernel_helper.h` | 多卡/独立设备上下文辅助适配 |
| | M | `src/hybm/csrc/transport/common/provider_device_context.h` | 供 `MultiDeviceTransportManager` 复用的每卡设备上下文 |
| **Transport (组合/多卡)** | **A** | `src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.{h,cpp}` | 多 NPU 装饰器：排序开卡、多卡 DVA 注册/回滚、`CARD_LIST`、无握手对称选卡、无阻塞锁分发/排空 |
| | M | `src/hybm/csrc/transport/protocol/compose/compose_transport_manager.{h,cpp}` | 按 `allVisibleDevices` 装配多卡、单卡复用 `ProjectPeerCard`、`GetLiveProtocols`、`TransportBatch::Submit` 合并修复 |
| **Transport (URMA)** | M | `src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.{h,cpp}` | 移除 `passive_`/`WaitRankReady`；`ConnectRank` 按 rank 等待；对称端口/角色；`QueryMemoryKey` 裁剪；`CanConnectPeer`/`RetainsRegistration` |
| | M | `src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.{h,cpp}` | EID 查询失败即刻返回 + 本地端点唯一性支持 |
| | **D** | `src/hybm/csrc/transport/protocol/device/urma/urma_provider_{control_server,device,protocol}.{h,cpp}` | 删除旧独立 URMA Provider 私有控制面与设备封装（6 文件） |
| | **D** | `src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.{h,cpp}` | 删除旧独立 URMA Proxy 代理传输管理器（2 文件） |
| **TS Engine** | M | `src/hybm/csrc/ts_engine/hybm_stream_manager.{h,cpp}` | 线程流按 `devId` 隔离、`AclrtStream` 析构切回原 ACL `context_`、全局表改 `unordered_multimap` |
| **Entity & DataOp** | M | `src/hybm/csrc/entity/hybm_entity_default.{h,cpp}` | 装配合流、`ImportForTransport(bool)`、单/批量拷贝合流、`EraseImportedRankInfo`、`RetainUnreleasedTransport` |
| | M | `src/hybm/csrc/entity/hybm_copy_group_classifier.{h,cpp}` | 单/批量共用 `ClassifyCopyAddress`、`UNKNOWN` 统一返 `BM_GVA_NOT_FOUND` |
| | M | `src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp` | 去 `UrmaProxyTransportManager` 耦合、按 `SupportsHbmSwap` 跳 swap、`FreeSwapMemory` 按 `RetainsRegistration` 判定 |
| **Common & MM** | M | `src/hybm/csrc/common/hybm_host_shm_util.{h,cpp}` | 抽出公共 `HostShmPool` 7 个工具方法 |
| | M | `src/hybm/csrc/mm/hybm_host_shm_segment.{h,cpp}` | 复用 `HostShmPool`，保留融合 1 GiB 大页策略与多 BM Entry 命名 |
| | M | `src/hybm/csrc/mm/hybm_conn_based_segment.{h,cpp}` | 合并旧 provider 段、锁外预打开/锁内校验、双角色边界校验、`allocatedSize_` 锁保护、重连先卸载 |
| | **D** | `src/hybm/csrc/mm/hybm_conn_based_provider.cpp` | 逻辑合并入 `hybm_conn_based_segment.cpp` 与 `hybm_host_shm_util.cpp` |
| **SMEM Store** | M | `src/smem/csrc/config_store/tcp_store/smem_group_manager_server.{h,cpp}` | `PROVIDER` 通用 `PendingLeave` 排空、防重入、4 类解除路径、`Stop` 清理 |
| | M | `src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.{h,cpp}` | `Shutdown` 先停 `groupManager_` 再停 `accTcpServer_` |

### 6.2 单测改动索引（9 文件：删 1 / 改 8）

| 状态 | 单测文件 | 覆盖重点 |
|---|---|---|
| M | `test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp` | 多卡装配、对称选卡、`GetConnectedProtocols`/`GetLiveProtocols`、`TransportBatch::Submit` |
| M | `test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp` | 独立建链、按 rank `ConnectRank`、端点唯一性、key 裁剪、按设备校验 AICPU 门铃 |
| **D** | `test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp` | 删除对应已移除代理/控制面类的旧测试 |
| M | `test/ut/testcase/hybm/data_operator/hybm_compose_data_op_test.cpp` | `DataOpDeviceURMA` swap 跳过与 `FreeSwapMemory` 释放策略 |
| M | `test/ut/testcase/hybm/entity/hybm_entity_default_test.cpp` | Proxy/Provider 初始化顺序（含 A5 本机 URMA 开关）、`ImportForTransport`、退组清理 |
| M | `test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp` | 单/批量分类、`UNKNOWN` 返回 `BM_GVA_NOT_FOUND`、本机切片范围限制 |
| M | `test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp` | `HostShmPool` 映射/大页/memfd、同机 Provider 预打开与重连、`allocatedSize_` 与偏移切片 |
| M | `test/ut/testcase/smem/store/test_group_manager.cpp` | `PROVIDER` 退组 `PendingLeave` ACK/断链/下发失败/超时/防重入 |
| M | `test/ut/testcase/smem/smem_bm_test.cpp` | 端到端 BM 行为回归适配 |

---

## 7. Review 高频核心问题 FAQ

### Q1：为什么把原来的 `LocateAddrAndRank` 删掉了？
- 原 `LocateAddrAndRank` 是把融合路径和独立路径杂糅在一起的“大而全”查表函数，随着独立部署引入 `AddressScope`（本机 Host / 本机 Provider SHM / 远端 Provider / `UNKNOWN`），既要支持批量分类又要判本机切片边界，继续塞在 `LocateAddrAndRank` 里会让融合和独立互相牵扯。
- 改造后职责一分为二：
  - **融合路径**：走精简的 `ResolveCopyRank`（只做融合需要的 GVA 窗口与段解析，零冗余分支）；
  - **独立路径**：单笔和批量统一走 `HybmConnBasedSegment::GetAddressInfo` + `ClassifyCopyAddress`，避免单笔和批量各写一套地址判定导致行为分叉（例如单笔报错、批量却漏判 `UNKNOWN`）。

### Q2：删了 `UrmaProviderControlServer` 后，两端不握手怎么保证选到同一对卡？
- 依赖两个不变量：
  1. 两端在 `OpenDevice` 时都把可见卡按物理卡号 `phyId` 升序排列，并通过 SMEM ConfigStore 交换完整 `CARD_LIST`；
  2. 两端都调用同一套纯函数 `SelectMatchedCards` / `ProjectPeerCard`（单卡 Proxy 和多卡 Provider 调的都是同一个实现），该函数对输入顺序严格对称。
- 只要双方拿到的 `CARD_LIST` 一致，无需额外一轮 RPC 握手即可算出一对互为镜像的 `(localCard, peerCard)`。

### Q3：`MultiDeviceTransportManager` 里 `Dispatch` 和 `RemoveRanks` 为什么不能持 `mutex_` 调用底层？
- 底层 `DeviceUrmaTransportManager::RemoveRanks` 在删通道前会等待该 rank 的在途传输排空；
- 如果线程 A 持着 `MultiDeviceTransportManager::mutex_` 调用 `card->RemoveRanks()`，而在途业务线程 B 正在调用 `Dispatch` / `Synchronize` 等待拿 `mutex_` 来完成同步，就会形成经典的 **锁序反转死锁**；
- 改成“短持锁查表/摘除并拷贝 `shared_ptr` → 释锁 → 调底层”后，既保证了路由表线程安全，又彻底消除了排空死锁。

### Q4：为什么 `DataOpDeviceURMA` 不再 `dynamic_cast` 检查是不是代理模式？
- 面向接口而不是具体实现：把“是否需要 HBM swap”和“反注册失败后是否仍持有内存引用”抽象为 `TransportManager::SupportsHbmSwap()` 和 `RetainsRegistration(addr)` 两个语义化虚接口。
- 结果：`DataOpDeviceURMA` 对融合、单卡独立 Proxy、多卡独立 Provider 完全一视同仁，零特判。

### Q5：这套架构后续怎么把独立 RDMA 也收敛进来？
- 本 PR 已经把**与传输协议无关的公共底座**全部铺平了：
  1. `HostShmPool` + `HybmConnBasedSegment`（共享内存池与同机映射）；
  2. `ImportForTransport(bool)` + `HybmCopyGroupClassifier`（实体入组与拷贝路由）；
  3. `SmemGroupManagerServer` 按 `SMEM_GROUP_RANK_ROLE_PROVIDER` 触发的通用 `PendingLeave`（退组排空）；
  4. `MultiDeviceTransportManager` 的多卡装饰器模式与 `TransportManager` 能力接口。
- 后续收敛独立 RDMA 时，只需把 RDMA 的单卡传输适配到 `TransportManager`（或复用同一套多卡包装模式）并移除 `InitProviderService` 分支即可，不需要再动 SMEM、内存段或数据面分类逻辑。

---

## 8. 上库前待在 Linux / A5 环境完成的验证清单

当前修改已在本地完成代码审计、`git diff --check` 及全量 120 列格式检查，受限于本地 macOS 环境，以下项需在 Linux / Ascend 环境执行确认：

1. **全量编译与单测**：
   - `bash script/run_ut.sh`（aarch64 下使用 `MF_UT_BUILD_TYPE=DEBUG bash script/run_ut.sh`），重点核验：
     - `compose_transport_manager_test`
     - `device_urma_transport_manager_test`
     - `hybm_entity_default_test`
     - `hybm_copy_group_classifier_test`
     - `hybm_conn_based_segment_test`
     - `hybm_compose_data_op_test`
     - `test_group_manager`
2. **预提交格式化检查**：`bash script/ci-pre-commit-pr.sh`
3. **A5 实机端到端回归**：
   - 融合部署 URMA 读写 & 退组回归；
   - 独立部署 URMA（单机 Proxy↔Provider 本机 URMA + 跨机 Proxy↔Provider + Provider↔Provider G2G 迁移 + Provider 优雅退组）；
   - 独立部署 RDMA 路径回归（确认未被影响）；
   - **端口公式核实**：确认同机多 Provider 并发建链场景下 `STANDALONE_PORT_BASE (60001) + min(rankId_, peerRank)` 是否满足 A5 部署约束，如需演进再针对性调整。
