# PR #1949 代码串讲讲义：独立部署 URMA 复用融合部署路径

> **对应 PR**：`Ascend/memfabric_hybrid#1949`（`refac` 分支）  
> **对比基线**：`upstream/master` (`207e0749`) → `refac` (`5f799c98` + 最新工作区收口)  
> **改动规模**：60 个文件，`+4173 / -4278` 行（净删约 105 行，删除整套独立 URMA 私有控制面/代理 ~1700 行）  
> **串讲主线（自顶向下按调用栈逐层下钻）**：  
> **总览 → 1. Entity → 2. ConnBasedSegment / HostShmPool → 3. ComposeTransport → 4. MultiDevice & DeviceURMA（含旧独立代码退场） → 5. DataOp → 6. SMEM 退组排空 & 构建/UT & Q&A**

---

## 0. 开场总览（3 分钟）

### 0.1 一句话讲清本次重构
此前 **Device URMA 独立部署（`STANDALONE`）** 为了支持“Provider 绑多张 NPU 卡 + Proxy 单卡接入”，在融合路径之外另起炉灶维护了一套私有 TCP 控制面和代理传输层（`UrmaProviderControlServer` + `UrmaProxyTransportManager` + `providerPeerClient_`）。

本 PR 围绕**“独立部署与融合部署尽可能复用同一套主路径”**完成收口：
- **Entity 层**：去掉 `providerPeerClient_` 和 `UrmaProviderControlServer` 专用分支，独立 URMA 直接并入融合的初始化、导入、建链、拷贝与释放主链；
- **MM 层（`ConnBasedSegment`）**：抽取 `HostShmPool` 复用共享池底层能力，并让 URMA Provider 导入对端池时同样标记 `ProviderPool` 以走统一 Key 导入；
- **传输层（`Compose` → `MultiDevice` / `DeviceURMA`）**：删掉整套独立 URMA 私有控制面/代理（8 个源码文件），Proxy 复用融合单卡 `DeviceUrmaTransportManager`（且在导入时即裁剪缓存选中卡），Provider 用薄的多卡容器 `MultiDeviceTransportManager` 托管多张 `DeviceUrmaTransportManager`；
- **DataOp 层**：去除对已删代理类的依赖，最小适配 `SupportsHbmSwap` / `RetainsRegistration`；
- **SMEM 控制面**：用 `Leave("drain")` 退组等待 `REMOVE_ACK` 替代原私有 TCP 的 `QUIESCE` 握手（仅对独立 URMA Provider 生效）。

### 0.2 改造前后架构对比

```mermaid
flowchart TB
    subgraph BEFORE["改造前（master：两套平行体系）"]
        direction TB
        B_FUSED["融合部署 URMA"] --> B_CTM["ComposeTransportManager"]
        B_CTM --> B_DUTM["DeviceUrmaTransportManager"]

        B_SP["独立 URMA Proxy"] --> B_PROXY["UrmaProxyTransportManager (删 612行)"]
        B_PROXY -->|私有 TCP RPC| B_CTRL["UrmaProviderControlServer (删 750行)"]
        B_CTRL --> B_PDEV["UrmaProviderDevice (删 185行)"]
        B_PDEV --> B_DUTM2["DeviceUrmaTransportManager (旧特化接口)"]
        B_PROTO["UrmaProviderProtocol (删 181行)"] -.编解码.-> B_CTRL
        B_PROV_P2P["Provider↔Provider 跨机拷贝"] --> B_PCLIENT["MemEntityDefault::providerPeerClient_"]
        B_PCLIENT --> B_PROXY
    end

    subgraph AFTER["改造后（PR #1949：自顶向下统一复用融合主路径）"]
        direction TB
        A_ENT["1. MemEntityDefault (统一编排)"] --> A_SEG["2. HybmConnBasedSegment + HostShmPool"]
        A_ENT --> A_CTM["3. ComposeTransportManager (导入选卡裁剪)"]
        A_ENT --> A_DOP["5. DataOpDeviceURMA"]

        A_CTM -->|单卡 Proxy / 融合| A_DUTM["4. DeviceUrmaTransportManager"]
        A_CTM -->|多卡 Provider| A_MDTM["4. MultiDeviceTransportManager"]
        A_MDTM -->|封装 N 张可见卡| A_DUTM
        A_SEL["urma_card_selector (编解码/对称选卡)"] -.-> A_CTM
        A_SEL -.-> A_MDTM
        A_DOP --> A_CTM
        A_STORE["6. SMEM ConfigStore (PendingLeave 排空)"] -.ADD / REMOVE.-> A_ENT
    end
```

### 0.3 串讲顺序与时间分配（约 35～40 分钟）

| 顺序 | 串讲模块 | 核心文件 | 重点回答的问题 | 建议时长 |
|---:|---|---|---|---|
| **Part 1** | **Entity 层** | `hybm_entity_default.{h,cpp}` | 上层如何把独立 URMA 并入融合主链，去掉 `providerPeerClient_` | 7 min |
| **Part 2** | **ConnBasedSegment & HostShmPool** | `hybm_conn_based_segment.{h,cpp}`、`hybm_host_shm_util.{h,cpp}`、`hybm_host_shm_segment.{h,cpp}` | 共享池如何抽取复用、Provider 导入如何打通 Key、为何地址分类复用 `master` | 5 min |
| **Part 3** | **ComposeTransport 层** | `compose_transport_manager.{h,cpp}`、`hybm_transport_manager.{h,cpp}`、`hybm_transport_common.h` | 组合层如何分流单/多卡、为何在导入阶段即裁剪缓存选中卡 | 6 min |
| **Part 4** | **MultiDevice & DeviceURMA 层** | `multi_device_transport_manager.{h,cpp}`、`urma_card_selector.{h,cpp}`、`device_urma_transport_manager.{h,cpp}` + 删除的 8 个旧文件 | 多卡容器如何管卡/注册/回滚/路由/批量下发；两端如何无握手对称选卡与定角色 | 11 min |
| **Part 5** | **DataOp 数据面层** | `hybm_data_op_device_urma.cpp` | 删除旧代理类后数据面如何只改 ~45 行就无缝接通 | 3 min |
| **Part 6** | **SMEM 退组排空 & 构建/UT & Q&A** | `src/smem/...`、`BUILD.bazel` / `CMakeLists.txt`、核心 UT | 删除私有控制面后如何保退组安全；UT 覆盖与高频追问 | 6 min |

### 0.4 全局端到端主线时序图（领读锚点）

```mermaid
sequenceDiagram
    participant Ent as 1. MemEntityDefault
    participant Seg as 2. ConnBasedSegment
    participant Ctm as 3. ComposeTransport
    participant Urma as 4. MultiDevice / DeviceURMA
    participant Dop as 5. DataOpDeviceURMA
    participant Store as 6. SMEM ConfigStore

    Note over Ent,Urma: 阶段 A：初始化 & 建池注册 & 导出
    Ent->>Ctm: InitTransManager -> OpenDevice(standalone, allVisibleDevices)
    Ctm->>Urma: Provider 建 MultiDeviceTransportManager / Proxy 建 DeviceUrmaTransportManager
    Ent->>Seg: ReserveMemorySpace / AllocLocalMemory (HostShmPool 建池)
    Ent->>Ctm: RegisterMemoryRegion (独立 URMA 放开注册，Provider 逐卡 HalHostRegister + 注册 MR)
    Ent->>Store: Join() 上报 Entity(CARD_LIST) + Slice(多卡 MemoryKey)

    Note over Ent,Urma: 阶段 B：导入即选卡裁剪 & 对称建链
    Store-->>Ent: ADD (广播对端 Entity + Slice)
    Ent->>Ctm: ImportEntityExchangeInfo -> SelectPeerCard (Proxy 原地裁剪成单卡并缓存 CardSelection)
    Ent->>Seg: ImportSliceExchangeInfo -> Import (标记 ProviderPool / 同机映射 SHM)
    Ent->>Ctm: ImportForTransportPrecheck -> SelectPeerMemoryKey (按缓存裁出单份 Key)
    Ent->>Urma: ImportForTransport -> Prepare / UpdateRankOptions -> ConnectRank

    Note over Ent,Dop: 阶段 C：数据面拷贝
    Ent->>Dop: CopyData / BatchCopyData (URMA Provider 走 BuildUrmaProviderBatch)
    Dop->>Urma: TransferRemoteBatchAsync (Provider 走 0 卡下发并拦截不完整批次)

    Note over Ent,Store: 阶段 D：安全退组 & 资源释放兜底
    Ent->>Store: URMA Provider Leave("drain") 等待远端全部 REMOVE_ACK
    Ent->>Ctm: ReleaseResources -> CloseDevice (失败时 RetainUnreleasedTransport 保底不释放内存)
```

---

## 1. Part 1：Entity 层（`MemEntityDefault`）—— 入口编排合流

- **涉及文件**：`src/hybm/csrc/entity/hybm_entity_default.h` / `.cpp`
- **本层核心目标**：让独立部署 URMA 从“走 `UrmaProviderControlServer` + `providerPeerClient_` 私有分支”收敛到融合的 `transportManager_` + `dataOperator_` 主链（独立 RDMA 保持原路径不变）。

### 1.1 先看删掉了什么
- 删除成员变量 `providerPeerClient_` 及 9 个 URMA Provider 专用方法：`GetUrmaProvider`、`ProviderCopyOptions`、`ConnectProviderPeers`、`PrepareProviderPeerOptions`、`RemoveProviderRanks`、`QueryProviderLinkStates`、`ProviderReachTypes`、`ReleaseProviderTransport`、`PrepareDeviceProviderLinks`。

### 1.2 按生命周期 6 个关键点领读
1. **初始化合流 — `InitTransManager()`（`:1896-1940`）**：
   - 删除原来独立于融合路径的 `IsStandaloneTransportPath()` 重复代码块；
   - `STANDALONE` 模式下，仅 URMA 设置 `options.standalone = true`、`options.allVisibleDevices = provider`，与融合部署走**同一套** `TransportManager::Create(TT_COMPOSE)` + `OpenDevice(options)`；
   - 独立 RDMA 维持原 `InitProviderService`（Provider）与 `options.isProxy = true`（Proxy）逻辑不变。
2. **内存注册与变长导出/读取**：
   - `AllocLocalMemory()`（`:294`）：不再跳过所有 `HYBM_DOP_TYPE_DEVICE_TRANSPORT_MASK`，改为仅跳过独立 `DEVICE_RDMA`，放开独立 URMA 走传输层 MR 注册；
   - `ResolveSliceTransportKey()`（`:630`）：独立 URMA 查询内存 Key 失败直接返回错误，不再静默导出全 0 Key；
   - `ExportEntityExchangeInfo()`（`:590`）：若 `privateData.phyDevId != UINT32_MAX`，回填到 `exportInfo.phyDevId`；
   - `ReadEntityExportInfo()`（`:516`）与 `ReadSliceTransportKey()`（`:541`）：多卡 URMA 场景下按 `reader.LeftBytes() / sizeof(uint64_t)` 读取变长 word，承载多卡 `CARD_LIST` 与拼接的 `MemoryKey`。
3. **导入即裁剪选卡**：
   - `ImportEntityExchangeInfo()`（`:953`）：多卡 URMA 模式下调 `compose->SelectPeerCard(rankId, transportPrivateData)`，在写入 `importedRanks_` 前即裁成单卡端点；
   - `ImportForTransportPrecheck()`（`:1682`）：放开 `ProviderPool` 携带 `DEVICE_URMA` Key，并调 `compose->SelectPeerMemoryKey(rankId, transportKey.key)` 只缓存选中卡的 Key；
   - `ImportForTransport(bool includeMemoryKeys)`（`:1696`）：合并原 `ImportForTransportManager()` 与 `ImportForTransport()`，两阶段统一 `Prepare` / `UpdateRankOptions`（`DEVICE_RDMA` Proxy 的 `providerControlUrl` 准备也收口在此）。
4. **建链与链路状态查询**：
   - `ConnectTransportRanks()`（`:894`）：A5 Proxy 开启 `localShmUrmaEnabled_` 时允许与本机 Provider 建链；
   - `CanPrepareTransportPeer()`（`:921`）：`phyDevId == LocalPhyDevId()` 过滤收窄为仅 `DEVICE_RDMA` Proxy（URMA 由选卡器处理跨卡匹配）；
   - `QueryDataLinkStates()`（`:2016`）& `CanReachDataOperators()`（`:2049`）：为不再持有 `providerServer_` 的 URMA Provider 补齐基于 `ComposeTransportManager::GetLiveProtocols` 的存活探测。
5. **拷贝分发（融合/Proxy 复用 `master`，Provider 挂接批量通道）**：
   - `CopyData()` 与非 Provider 的 `BatchCopyData()` 完整复用 `master` 的 `LocateAddrAndRank`、`IsLocalCopyAddress`、`BuildBatchCopyGroupMaps` 和 `hybm_copy_group_classifier`（`hybm_copy_group_classifier.{h,cpp}` 与 `master` 0 diff）；
   - `BatchCopyData()`（`:1368`）针对 URMA Provider 新增 `BuildUrmaProviderBatch()`（`:1303`）：校验同步 G2G、源在本地池内、目标在已导入远端 Provider 池内，归入 `remoteOptions.groupMap[{self, peer}]` 后复用 `dataOperator_` 下发。
6. **退组移除与安全释放兜底**：
   - `UnmapRank()`（`:1064`）：`STANDALONE` 下统一转调 `RemoveImported`（失败早退而非仅告警）；
   - `ReleaseResources()`（`:2125`）：`STANDALONE` 下 `transportManager_->CloseDevice()` 失败时调用 `RetainUnreleasedTransport` 留存 `dramSegment_`、`transportManager_`、`dataOperator_` 等，避免释放仍被硬件引用的内存。

---

## 2. Part 2：段管理与共享池层（`HybmConnBasedSegment` & `HostShmPool`）

- **涉及文件**：
  - `src/hybm/csrc/common/hybm_host_shm_util.{h,cpp}`（新增 `struct HostShmPool`，+177 行）
  - `src/hybm/csrc/mm/hybm_host_shm_segment.{h,cpp}`（融合 HOST_SHM 复用 `HostShmPool`，-162 行）
  - `src/hybm/csrc/mm/hybm_conn_based_segment.{h,cpp}`（合并原 `hybm_conn_based_provider.cpp`，复用 `HostShmPool`）
- **本层核心目标**：消除融合 `HybmHostShmSegment` 与独立 `HybmConnBasedSegment` 在共享池建池/打开/映射上的重复代码，同时打通 URMA Provider 的 `Import` 标记。

### 2.1 `HostShmPool` 公共能力抽取
在 `hybm_host_shm_util.{h,cpp}` 中新增 `HostShmPool`，将两类共享池的通用系统调用收口到一处：
- `Directory(huge)` / `MemfdPath(pid, fd)`：统一 `/dev/hugepages`、`/dev/shm`、`/proc/<pid>/fd/<fd>` 路径拼装；
- `OpenPeer(path, rank)`：统一对端共享池 `ENOENT` 轮询打开（100 次 × 10ms）；
- `CreateFile(path, allowMissing)`：统一 `O_CREAT|O_EXCL` + `flock(LOCK_EX|LOCK_NB)` 创建与陈旧文件加锁清理；
- `MapFile(...)` / `TryMapMemfd(...)` / `Map(..., interleave)`：统一 `fallocate`/`ftruncate` + `mmap(MAP_FIXED|MAP_SHARED|MAP_POPULATE)`，支持按需启用 NUMA `MPOL_INTERLEAVE` 并在映射后恢复线程默认内存策略。
- **复用效果**：`HybmHostShmSegment::MapLocalShm()` / `OpenImportedShmFd()` 和 `HybmConnBasedSegment::MapProviderShm()` / `AcquireProviderShm()` / `OpenProviderMemfd()` 均改调 `HostShmPool`。

### 2.2 `HybmConnBasedSegment` 关键变更
1. **打通 URMA Provider 导 Key（`Import`，`:365-406`）**：
   - 将原独立的 `ImportProviderPools` 与 Proxy 导入分支合流：当 `clusterRole_ != HYBM_CLUSTER_ROLE_DEFAULT` 且为 URMA Provider 时，导入远端 Provider 池后同样执行 `entryKinds[index] = ImportEntryKind::ProviderPool`（原 `master` 留成了 `IgnoredProxy`，导致不会读远端 URMA Key）。
   - 同时补充 `rankId < rankCnt`、`size != 0`、`gva` 窗口越界校验，并在 `FreeMemory()` / `Unmap()` / `ReleaseSliceMemory()` 中完善状态复位。
2. **地址分类接口保持复用 `master`**：
   - `GetAddressScope(gva)` 与 `ClassifyGvaBatch(gvas, count, ranks, scopes)` 维持 `master` 原有接口与语义，不引入拷贝热路径的分叉。

---

## 3. Part 3：组合传输层（`ComposeTransportManager` & `TransportManager` 基类）

- **涉及文件**：
  - `src/hybm/csrc/transport/common/hybm_transport_common.h`
  - `src/hybm/csrc/transport/protocol/hybm_transport_manager.{h,cpp}`
  - `src/hybm/csrc/transport/protocol/compose/compose_transport_manager.{h,cpp}`
- **本层核心目标**：作为 Entity 与具体协议层的唯一桥梁，屏蔽“单卡 vs 多卡”的差异，并在 Proxy 导入期完成选卡裁剪与缓存。

### 3.1 选项与基类最小扩展
- **`hybm_transport_common.h`**：
  - `TransportOptions` 增加 `bool standalone{false}`、`bool allVisibleDevices{false}`；
  - `TransportPrivateData` 增加 `uint32_t phyDevId{UINT32_MAX}`。
- **`TransportManager` 基类（`hybm_transport_manager.{h,cpp}`）**：
  - `RegisterMemoryRegion(mr, deviceVa)`：支持多卡层传入显式 `deviceVa`；
  - `CanConnectPeer(privateData)`：供选卡器做对称可达性判断；
  - `RetainsRegistration(addr)`：查询注销/回滚失败后是否仍残留注册；
  - `SupportsHbmSwap()`：控制 `DataOpDeviceURMA` 是否分配 HBM swap（多卡 Provider 返回 `false`）；
  - `GetConnectedMask(rankId)`：辅助返回已连接协议位掩码。

### 3.2 `ComposeTransportManager` 4 个核心改动
1. **单卡/多卡统一装配 — `OpenTransport()`（`:155-210`）**：
   - `DEVICE_URMA_PROTOCOL` 下：`options.allVisibleDevices ? MultiDeviceTransportManager : DeviceUrmaTransportManager`（彻底移除 `UrmaProxyTransportManager`）；
   - 单卡 standalone 场景（`standalone && !allVisibleDevices`）记录本卡物理 ID `singlePhyId_`，并在 `GetPrivateData()`（`:946`）中写入 `data.phyDevId = singlePhyId_`。
2. **导入即裁剪缓存 — `SelectPeerCard()`（`:417`）& `SelectPeerMemoryKey()`（`:437`）**：
   - Proxy 收到 Provider 的多卡 `TransportPrivateData` 时，`SelectPeerCard` 调 `urma::ProjectPeerCard` 选出唯一匹配卡，原地覆写为单卡数据，并将 `CardSelection{index, count, nic}` 缓存到 `selectedCards_[rank]`；
   - Proxy 收到多卡拼接的切片 `TransportMemoryKey` 时，`SelectPeerMemoryKey` 直接用 `selectedCards_[rank].SelectPoolKey(key)` 裁出该卡单份 Key；
   - `GetTransportPrepareOptions()`（`:490`）命中 `selectedCards_` 时回填 `info.isProvider = true` 和 `info.nic`，`RemoveRanks()`（`:537`）成功移除后同步清理缓存。
3. **关闭保护 — `CloseDevice()`（`:283`）**：
   - `options_.standalone` 且下层关闭返回错误时，不清空 `transports_`，保持状态与上层留存策略一致。
4. **状态聚合 — `RetainsRegistration()`（`:357`）& `GetLiveProtocols()`（`:591`）**：
   - 汇总下层传输的残留注册与实时存活协议，服务于 `DataOpDeviceURMA` 与 `MemEntityDefault::QueryDataLinkStates`。

---

## 4. Part 4：多卡 & 单卡 URMA 传输层（本 PR 核心设计）

- **新增文件**：
  - `src/hybm/csrc/common/hybm_define.h`（`URMA_CARD_LIST_MAGIC = 0xAABB1234FFFFEE06UL`）
  - `src/hybm/csrc/transport/common/urma_card_selector.{h,cpp}`（258 行）
  - `src/hybm/csrc/transport/multi_device/multi_device_transport_manager.{h,cpp}`（743 行）
- **修改文件**：
  - `src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.{h,cpp}`
  - *（附带小幅清理：`device_kernel_helper.h`、`urma_topo_manager.{h,cpp}`、`provider_device_context.h` 删 `UrmaProviderContext`）*
- **删除旧文件（8 个源码 + 1 个旧 UT，共 -2137 行）**：
  - `urma_provider_control_server.{h,cpp}`（-750）、`urma_proxy_transport_manager.{h,cpp}`（-612）、`urma_provider_device.{h,cpp}`（-185）、`urma_provider_protocol.{h,cpp}`（-181）、`provider_urma_path_test.cpp`（-411）。

### 4.1 选卡编解码器 — `urma_card_selector.{h,cpp}`
1. **多卡序列化 — `EncodeCards()`（`:118`）& `DecodeCards()`（`:35`）**：
   - 线格式：`[URMA_CARD_LIST_MAGIC, cardCount, (Endpoint{phyId, words, nic, ip} + cardKeyWords) * N]`，兼容复用现有 `TransportPrivateData.key.keys` 字段；
   - 解码严格校验边界、字符串结尾 `\0`、`phyId` 唯一性和卡数一致。
2. **对称无握手选卡 — `SelectProviderCard()`（`:66`）**：
   - 规则：① 过滤 `canConnect(i) == true` 的候选卡；② **优先命中 `physicalId(i) == initiatorPhyId` 同号物理卡**；③ 否则按 `candidates[initiatorRank % candidates.size()]` 确定性选卡。
   - **Proxy 侧（`ProjectPeerCard`，`:142`）**与 **Provider 侧（`SelectMatchedCards`，`:186`）** 传入完全相同的 `(ProxyRank, ProxyPhyId, Provider卡表)`，两端不握手即可数学对称命中同一张卡。
   - **Provider ↔ Provider（`SelectMatchedCards`，`:190-204`）**：对端同为 `CARD_LIST` 时，双方固定使用各自可见 0 卡（`local.front()` ↔ `remote.front()`）。
3. **切片 Key 裁剪 — `CardSelection::SelectPoolKey()`（`:165`）**：
   - Provider 单卡时直接透传；多卡时按 `[len_0, words_0..., len_1, words_1...]` 仅抽出选中 `index` 的那一段 Key。

### 4.2 多卡容器 — `MultiDeviceTransportManager`
1. **线程安全切卡 — `DeviceContext`（`:28-58`）**：
   - 每次操作卡前 `Switch(card.context)` 执行 `SetCurrentContext` + `DlHcommApi::RefreshCurrentDevice()`，析构自动恢复调用线程原 ACL Context。
2. **多卡打开与关闭 — `OpenDevice()`（`:91`）& `CloseDeviceLocked()`（`:149`）**：
   - `GetDeviceCount` 枚举全部可见卡 `0..count-1`，每张卡以 `standalone=true, allVisibleDevices=true, deviceId=id` 打开一个 `DeviceUrmaTransportManager`；失败整体回滚。
   - 关闭时逐卡 `CloseDevice()`，成功后释放该卡上的 `HalHostUnregisterEx` 映射；任一卡失败返回错误并保留状态供上层兜底。
3. **多卡内存注册、回滚与 Key 拼接 — `RegisterMemoryRegion()`（`:245`）& `QueryMemoryKey()`（`:327`）**：
   - 拒绝同 `mr.addr` 重复注册；逐卡执行 `HalHostRegister` + `card.manager->RegisterMemoryRegion(region, deviceVa)`（单卡且 `HybmVaManager` 已有 DVA 时复用）；
   - 失败时 `RollbackRegistrationLocked` 逆序卸载；若回滚卸载本身失败，**保留 `registrations_` 记录**，使 `RetainsRegistration(addr)` 返回 `true`；
   - `QueryMemoryKey` 逐卡查询并按 `[len, words...]` 拼接（单卡保持原始长度不加前缀）。
4. **路由管理 — `PrepareRanks()`（`:411`）& `RemoveRanks()`（`:462`）**：
   - 调 `urma::SelectMatchedCards` 将每个对端路由到对应卡，按卡分组调用 `Prepare`/`UpdateRankOptions`，失败回滚本次新加路由；若对端换卡则自动清理旧卡上的残留 rank。
5. **Provider↔Provider 批量下发 — `TransferRemoteBatchAsync()`（`:603-650`）**：
   - 校验 `groupMap` 内所有远端均有 `provider` 路由，切到 `cards_.front()`（0 卡）复用单卡 `DeviceUrmaTransportManager::TransferRemoteBatchAsync`；
   - 若出现未注册或本地残留（`!localIndices.empty() || !unregisteredGroups.empty()`），先 `SynchronizeRanks(batchRanks)` 排空已下发传输再返回错误——将 Provider 批量保护收口在多卡层内部，不污染 DataOp 层。

### 4.3 单卡融合层最小适配 — `DeviceUrmaTransportManager`
1. **清理旧特化接口**：删除 `EnableStandaloneLifecycle`、`OpenDeviceOnUserDevice`、`WaitRankReady`、`CleanupComplete`、`RegisterMappedHostMemory`。
2. **`OpenDevice()`（`:858-871`）**：记录 `standalone_` 与 `passive_`（仅多卡非 0 卡为 passive），`standalone_` 下主动 `SetDevice(options.deviceId)` + `RefreshCurrentDevice()`。
3. **`CanConnectPeer()`（`:822`）**：直接检查 `localEndpointDesc_` 中匹配 `peer.localId`（或 `-1`）的端点唯一性；`ParsePrivateDataToEndpointDesc` 失配日志降为 `DEBUG` 避免探卡刷屏。
4. **`BuildPeerChannelDesc()`（`:2025-2027`）**：一行公式统一全部建链角色：
   ```cpp
   const bool localProvider = options_.allVisibleDevices;
   const bool client = (!standalone_ || (localProvider && peerIsProvider)) ? rankId_ > peerRank : !localProvider;
   ```
   - 融合部署：`rankId_ > peerRank`；
   - 独立 Provider ↔ Provider：`rankId_ > peerRank`（双方用 0 卡）；
   - 独立 Proxy ↔ Provider：Proxy 固定 `CLIENT`，Provider 固定 `SERVER`。
5. **`RegisterMemoryRegion(mr, deviceVa)`（`:1503`）& `RetainsRegistration(addr)`（`:1650`）**：承接多卡层传入的显式 `deviceVa` 并提供残留注册查询。

---

## 5. Part 5：数据面算子层（`DataOpDeviceURMA`）

- **涉及文件**：`src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp`（仅 ~48 行改动；`hybm_compose_data_op.cpp` 与 `hybm_data_operator.h` 均与 `master` 0 diff）
- **核心改动（仅 3 处）**：
  1. `Initialize()`（`:60`）：`!transportManager_->SupportsHbmSwap()` 时跳过 swap 内存分配（多卡 Provider 不做 HBM swap）；
  2. `FreeSwapMemory()`（`:145`）：注销失败时改查 `transportManager_->RetainsRegistration(addr)`（取代原 `UsesProxy(...)`），残留注册则不提前 `Free` swap 内存；
  3. `CopyWithSwap()`（`:798`）：`dynamic_pointer_cast` 目标由已删除的 `UrmaProxyTransportManager` 改为 `DeviceUrmaTransportManager`。

---

## 6. Part 6：SMEM 退组排空、构建配置与单测看护

### 6.1 SMEM 控制面退组等待 `REMOVE_ACK` 排空
- **为什么需要**：URMA 是单边操作，Provider 无法感知远端 Proxy 在途读写。删除 `UrmaProviderControlServer` 的 `QUIESCE` 握手后，需要在 Provider 释放共享池前确认远端已完成 `REMOVE`。
- **端到端流转**：

```mermaid
sequenceDiagram
    participant Prov as 独立 URMA Provider
    participant Store as SMEM GroupManagerServer
    participant Proxy as 远端 Proxy (1..K)

    Prov->>Store: SmemBmEntry::Leave -> Leave(waitForRemoval=true)<br/>PackLeave(rank, "drain")
    Store->>Store: Checkout(..., waitForRemoval=true)<br/>登记 pendingLeaves_[rank] (deadline=5s, peers={1..K})
    Store->>Store: ReplyAfterRemoval(rank, callback) 挂起 LEAVREQ 响应
    Store-->>Proxy: SendBatchAddRemove(SendOp::REMOVE, reqId)
    Proxy->>Proxy: RemoveImported({Prov}) 拆链 & 清 selectedCards_
    Proxy-->>Store: CONTROL_REMOVE_FROM_WHITELIST_ACK (reqId)
    Store->>Store: OnControlAck / OnLinkBroken 逐个擦除 peers
    alt 全部 peers 排空
        Store-->>Prov: 回复 SUCCESS
    else 5s 超时
        Store-->>Prov: 回复 TIMEOUT (置 timedOut=true，支持再次 Leave 重试)
    end
```

- **涉及文件**：`smem_bm_entry.{h,cpp}`（`NeedsRemovalAck()` 严格门控为仅独立 URMA Provider；Store 断连时直接拒退）、`smem_group_manager.h`、`smem_message_packer.{h,cpp}`（追加 `"drain"` 标记，兼容老客户端）、`smem_tcp_config_store.{h,cpp}`、`smem_group_manager_server.{h,cpp}`（`pendingLeaves_` 状态机 + 排空期拦截重连/重入组/LNKSRSP）、`smem_tcp_config_store_server.{h,cpp}`。

### 6.2 构建配置与单元测试覆盖
- **构建配置**：`src/hybm/csrc/BUILD.bazel`、`src/hybm/csrc/CMakeLists.txt`、`test/ut/CMakeLists.txt`（注册 `transport/multi_device` 目录）。
- **核心 UT 覆盖矩阵**：

| 测试文件 | 变动量 | 重点验证场景 |
|---|---:|---|
| `hybm_entity_default_test.cpp` | +448 | 独立 URMA 走融合初始化、多卡变长导出与导入裁剪、A5 本机 URMA 建链、Provider 链路查询与 `BatchCopyData`、关闭失败留存兜底 |
| `hybm_conn_based_segment_test.cpp` | +262 | `HostShmPool` 建池/陈旧文件清理、Provider 导入标记 `ProviderPool`、重映射与复位 |
| `compose_transport_manager_test.cpp` | +548 | 多卡打开/注册/失败回滚与残留注册、多卡编解码与选卡、`SelectPeerCard`/`SelectPeerMemoryKey`、Provider 0 卡批量下发与不完整批拦截、`GetLiveProtocols` |
| `device_urma_transport_manager_test.cpp` | +282 | `standalone` 设卡、`CanConnectPeer`、Proxy↔Provider 与 Provider↔Provider 建链角色、`RegisterMemoryRegion(mr, deviceVa)`、`RetainsRegistration` |
| `hybm_data_op_device_urma_test.cpp` / `hybm_compose_data_op_test.cpp` | +33 | `SupportsHbmSwap=false` 跳过 swap、`RetainsRegistration=true` 注销失败不释放 swap |
| `test_group_manager.cpp` / `test_message_packer.cpp` / `smem_bm_entry_test.cpp` | +200 | `Leave("drain")` 编解码、全 ACK 收敛、对端断连提前排空、超时重试、排空期防重入、`NeedsRemovalAck` 门控 |

---

## 7. 听众高频追问 Q&A 弹药库

1. **Q：为什么 Provider 要把全部 8 张卡的信息都打包进 ConfigStore？**  
   **A**：`hybm_export` 发生在 `Join()` 之前的本地初始化阶段，且 ConfigStore 只存 Provider 唯一一份元信息并广播给集群里落在不同物理卡（0..7）上的所有 Proxy；每张卡 `HalHostRegister` 得到的 DVA 和 URMA MR Key 都不同，因此广播包必须带齐全部卡，各 Proxy 收到后在本地裁剪。
2. **Q：两端不握手，怎么保证 Proxy 和 Provider 选到同一张卡？**  
   **A**：两端调用同一个 `SelectProviderCard`，输入完全对称（Proxy 的 `rank` 和 `phyDevId`、Provider 的有序卡表），优先同 `phyDevId` 亲和，否则按 `proxyRank % candidates.size()` 确定性取模，且 `CanConnectPeer` 对称，数学上必然命中同一张卡。
3. **Q：为什么要在 `Import` 阶段就做 `SelectPeerCard` / `SelectPeerMemoryKey`，而不是等 `Prepare` 时再裁？**  
   **A**：避免在大集群下 `importedRanks_` 和 `importedMemories_` 常驻全卡数据，也避免每次 `UpdateRankOptions` 重复反序列化全量卡表。
4. **Q：为什么 Proxy↔Provider 固定 Proxy=Client / Provider=Server，而 Provider↔Provider 按 `rankId > peerRank`？**  
   **A**：Proxy 面向常驻 Provider 动态接入，固定为 Client 最符合连接方向；Provider↔Provider 是对等关系且固定走双方可见 0 卡，按 `rankId > peerRank` 与融合部署完全一致，避免多卡对多卡组合爆炸。
5. **Q：为什么 `smem` 要加 `Leave("drain")`，而融合部署没有？**  
   **A**：独立部署 Provider 共享池承载多个远端 Proxy 的单边读写，原来靠私有控制面 `QUIESCE` 排空；`Leave("drain")` 复用 ConfigStore 现有 `REMOVE`/`REMOVE_ACK` 补齐该安全保障，且通过 `NeedsRemovalAck()` 仅对独立 URMA Provider 生效，不影响融合和其他协议。
6. **Q：如果 `CloseDevice()` 或 `UnregisterMemoryRegion()` 在硬件忙时失败了怎么办？**  
   **A**：传输层通过 `RetainsRegistration(addr)` 保留未注销状态，阻止提前释放内存；`MemEntityDefault::ReleaseResources()` 在 `CloseDevice()` 失败时通过 `RetainUnreleasedTransport` 留存底层 segment 与 transport，宁可保底泄漏也不触发硬件踩内存。
7. **Q：为什么本次没有顺带改造独立 RDMA（`DEVICE_RDMA` / `HOST_RDMA`）？**  
   **A**：控制变更半径与回归风险。本次先完成 Device URMA 路径收口并沉淀 `MultiDeviceTransportManager`、`HostShmPool` 和 ConfigStore 退组排空底座，独立 RDMA 保持 `master` 原实现不动，后续可平滑跟进。
