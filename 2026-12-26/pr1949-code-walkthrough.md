# PR #1949 代码串讲讲义：独立部署 URMA 复用融合部署路径

> **对应 PR**：`Ascend/memfabric_hybrid#1949`（`refac` 分支）  
> **对比基线**：`upstream/master` (`207e0749`) → `refac` (`5f799c98` + 最新工作区收口)  
> **改动规模**：60 个文件，`+4173 / -4278` 行（净删约 105 行，其中删掉整套独立 URMA 私有控制面/代理 ~1700 行）  
> **讲义日期**：`2026-12-26`

---

## 0. 一页纸总览（开场 2 分钟）

### 0.1 一句话讲清本次重构
此前 **Device URMA 独立部署（`STANDALONE`）** 为了支持“Provider 绑定多张可见 NPU + Proxy 单卡接入”，在融合路径之外维护了一套平行的私有 TCP 控制面和代理传输层（`UrmaProviderControlServer` + `UrmaProxyTransportManager` + `providerPeerClient_`）。

本次重构围绕**“独立部署和融合部署尽可能复用同一套主路径”**完成 5 件事：
1. **砍掉整套独立 URMA 私有控制面与代理实现**（8 个源码文件 + 1 个旧单测）。
2. **引入薄多卡装饰器 `MultiDeviceTransportManager` + 无握手选卡器 `urma_card_selector`**：Proxy 直接复用融合单卡 `DeviceUrmaTransportManager`，Provider 用多卡装饰器托管多张 `DeviceUrmaTransportManager`，双方共用 `ComposeTransportManager` 与 ConfigStore。
3. **导入即裁剪**：Proxy 在导入 Entity/Slice 阶段即选出唯一匹配卡并只缓存该卡的端点与 MemoryKey，不冗余持有全卡信息。
4. **SMEM 控制面补齐 URMA Provider 退组排空**：用 `Leave(waitForRemoval)` + `PendingLeave` 替代原私有控制面的 `QUIESCE` 握手，防止远端 Proxy 在途单边读写打到已释放内存。
5. **抽取 `HostShmPool`**：让融合 `HybmHostShmSegment` 与独立 `HybmConnBasedSegment` 复用共享池创建、加锁、映射与 memfd 逻辑（不改变独立 RDMA 现有路径，地址分类器与拷贝分组保持直接复用 `master`）。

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

    subgraph AFTER["改造后（PR #1949：统一复用融合路径）"]
        direction TB
        A_FUSED["融合部署 URMA"] --> A_CTM["ComposeTransportManager"]
        A_SP["独立 URMA Proxy (单卡)"] --> A_CTM
        A_SPR["独立 URMA Provider (多卡)"] --> A_CTM

        A_CTM -->|allVisibleDevices=false| A_DUTM["DeviceUrmaTransportManager"]
        A_CTM -->|allVisibleDevices=true| A_MDTM["MultiDeviceTransportManager (多卡容器)"]
        A_MDTM -->|封装 N 张可见卡| A_DUTM

        A_SEL["urma_card_selector<br/>(多卡编解码 & 确定性选卡)"] -.导入裁剪 & 路由选卡.-> A_CTM
        A_SEL -.路由选卡.-> A_MDTM
        A_STORE["SMEM ConfigStore<br/>(统一交换信息 + Provider 退组排空)"] -.ADD / REMOVE.-> A_CTM
    end
```

### 0.3 六大串讲模块总览

| 序号 | 串讲模块 | 核心问题 | 建议时长 |
|---|---|---|---|
| **Part 1** | 退场清理（删除旧独立 URMA 体系） | 删了哪些平行的私有控制面/代理代码，原职责由谁接管 | 5 min |
| **Part 2** | 多卡适配器 & 选卡编解码（核心新增） | 多卡 Provider 如何打包、两端如何无握手对称选卡与路由 | 10 min |
| **Part 3** | 融合传输层适配（`TransportManager` / `Compose` / `DeviceURMA`） | 融合层做了哪些克制改动来接住独立部署 | 6 min |
| **Part 4** | Entity 编排 & DataOp 数据面打通 | 初始化、导出/导入裁剪、建链、批量拷贝、资源兜底全链路 | 7 min |
| **Part 5** | SMEM 退组排空 & `HostShmPool` 共享池复用 | 删掉私有 TCP 后如何保退组安全，共享池底层如何收口复用 | 6 min |
| **Part 6** | 构建配置与单测看护 + Q&A | 目录与构建变更、核心 UT 覆盖矩阵、高频评审问答 | 5 min |

---

## 1. 端到端核心流程（串讲主线图）

### 1.1 流程一：初始化、多卡注册、导入裁剪选卡与无握手建链

```mermaid
sequenceDiagram
    participant Proxy as 独立 Proxy (rank=P, 单卡 phy=2)
    participant Store as SMEM ConfigStore
    participant Prov as 独立 Provider (rank=R, 多卡 phy=0..7)

    Note over Prov: 1. Initialize(): 多卡打开、建池注册、导出全卡信息
    Prov->>Prov: MultiDeviceTransportManager::OpenDevice<br/>枚举可见 NPU(0..N-1)，逐卡打开 DeviceUrmaTransportManager
    Prov->>Prov: HybmConnBasedSegment + HostShmPool 建共享池
    Prov->>Prov: MultiDevice::RegisterMemoryRegion<br/>逐卡切 ACL Context + HalHostRegister(DVA) + 单卡 URMA 注册
    Prov->>Prov: ExportEntity: EncodeCards 打包 CARD_LIST(URMA_CARD_LIST_MAGIC)<br/>ExportSlice: QueryMemoryKey 拼接 N 张卡的 MemoryKey

    Note over Proxy: 1. Initialize(): 单卡打开并导出单卡端点
    Proxy->>Proxy: Compose -> 单卡 DeviceUrma::OpenDevice (记录 singlePhyId_=2)<br/>ExportEntity: 导出单卡 PrivateData (phyDevId=2, eid)

    Note over Proxy,Prov: 2. Join() 上报与 ConfigStore 广播 ADD
    Prov->>Store: JOINREQ (entityInfo[CARD_LIST] + sliceInfo[N卡 MemoryKey])
    Proxy->>Store: JOINREQ (单卡 entityInfo[phyDevId=2, eid])
    Store-->>Proxy: ADD (Provider 的全卡 entityInfo + sliceInfo)
    Store-->>Prov: ADD (Proxy 的单卡 entityInfo)

    Note over Proxy,Prov: 3. 阶段一：实体导入 (ImportEntityExchangeInfo) —— 导入即选卡裁剪
    Proxy->>Proxy: Compose::SelectPeerCard -> urma::ProjectPeerCard<br/>从 CARD_LIST 选中 phy=2，原地裁剪 PrivateData 并缓存 CardSelection
    Proxy->>Proxy: ImportForTransport(false) -> 单卡 DeviceUrma::Prepare
    Prov->>Prov: ImportForTransport(false) -> MultiDevice::PrepareRanks<br/>调 SelectMatchedCards 从本地 0..7 选中 phy=2，路由到 cards_[2]

    Note over Proxy,Prov: 4. 阶段二：切片导入 (ImportSliceExchangeInfo) —— 按选中卡裁出单份 Key
    Proxy->>Proxy: HybmConnBasedSegment::Import (同机走 SHM 映射，跨机记远端)
    Proxy->>Proxy: ImportForTransportPrecheck -> Compose::SelectPeerMemoryKey<br/>按缓存的 CardSelection 从 N 卡 Key 中仅裁出 phy=2 的 Key
    Proxy->>Proxy: ImportForTransport(true) -> UpdateRankOptions 导入远端 MR Key

    Note over Proxy,Prov: 5. 对称建链 (ConnectRank)
    Note right of Proxy: Proxy↔Provider: Proxy 固定 CLIENT<br/>Provider 固定 SERVER
    Note left of Prov: Provider↔Provider: 固定双方 cards_[0]<br/>按 rankId > peerRank 决定 CLIENT/SERVER
    Proxy<<->>Prov: HcommChannelCreate + ConnectRank
```

### 1.2 流程二：数据面拷贝路径（单笔 & 批量）

```mermaid
flowchart TD
    ENTRY["MemEntityDefault::CopyData / BatchCopyData"] --> ROLE{"是否独立 URMA Provider<br/>且走 BatchCopyData?"}

    ROLE -->|是| PROV_BATCH["BuildUrmaProviderBatch<br/>校验同步 G2G、本地源范围、远端 Provider 目标范围<br/>全部归入 remoteOptions.groupMap[{self, peer}]"]
    PROV_BATCH --> DATA_OP["HostComposeDataOp -> DataOpDeviceURMA"]
    DATA_OP --> MD_BATCH["MultiDeviceTransportManager::TransferRemoteBatchAsync<br/>校验全部路由为 Provider -> 切 cards_[0] 下发单卡批量传输<br/>若出现 localIndices 或 unregisteredGroups：同步已下发批次并报错"]

    ROLE -->|否: 融合或独立 Proxy| MASTER_CLS["复用 master 地址分类与分组逻辑<br/>LocateAddrAndRank / BuildBatchCopyGroupMaps / hybm_copy_group_classifier"]
    MASTER_CLS --> LOCAL["localGroupMap (HostShmPolicy::PREFER)<br/>本机 SHM 拷贝 / A5 Proxy 本机 URMA 加速"]
    MASTER_CLS --> REMOTE["remoteGroupMap (HostShmPolicy::EXCLUDE)<br/>直接走单卡 DeviceUrmaTransportManager"]
```

### 1.3 流程三：独立 URMA Provider 退组排空与失败兜底

```mermaid
sequenceDiagram
    participant Prov as 独立 URMA Provider
    participant Store as SMEM GroupManagerServer
    participant Proxy as 远端 Proxy (1..K)

    Prov->>Store: SmemBmEntry::Leave -> Leave(waitForRemoval=true)<br/>PackLeave(rank, "drain")
    Store->>Store: Checkout(..., waitForRemoval=true)<br/>登记 pendingLeaves_[rank] (deadline=5s, peers={1..K})
    Store->>Store: ReplyAfterRemoval(rank, callback) 挂起 LEAVREQ 响应
    Store-->>Proxy: SendBatchAddRemove(SendOp::REMOVE, reqId)
    Proxy->>Proxy: RemoveImported({Prov}) -> 销毁 URMA 通道 & 清理 selectedCards_
    Proxy-->>Store: CONTROL_REMOVE_FROM_WHITELIST_ACK (reqId)
    Store->>Store: OnControlAck 逐个擦除 peers（若对端断连 OnLinkBroken 也擦除）
    alt 全部 peers 排空
        Store-->>Prov: LEAVREQ 回复 SUCCESS
    else 5s 超时仍有未回 ACK 的 peer
        Store-->>Prov: LEAVREQ 回复 TIMEOUT (保持 timedOut=true，支持再次 Leave 重试)
    end
    Note over Prov: ReleaseResources(): CloseDevice() 失败时<br/>RetainUnreleasedTransport 持有 segment/transport，避免释放仍在被硬件引用的内存
```

---

## 2. Part 1：退场清理——删除独立 URMA 专用控制面与代理

串讲时先快速过一遍“删掉了什么、能力迁到哪”，帮听众建立重构价值感：

| 被删除的旧代码 | 行数 | 原职责 | 重构后的去向 |
|---|---:|---|---|
| `urma_provider_control_server.{h,cpp}` | -750 | Provider 独立 TCP 控制面（监听、握手、QUIESCE、Provider 拷贝） | 建链/元信息交换交给 **SMEM ConfigStore**；退组排空交给 `PendingLeave`；拷贝复用 `DataOpDeviceURMA` + `MultiDeviceTransportManager` |
| `urma_proxy_transport_manager.{h,cpp}` | -612 | Proxy 独立传输管理器（连私有 TCP、维护远端 Key） | 直接复用融合 `ComposeTransportManager` + `DeviceUrmaTransportManager` |
| `urma_provider_device.{h,cpp}` | -185 | Provider 单卡封装（Context + HalHostRegister） | 收口进 `MultiDeviceTransportManager` 的 `Card` + `Binding` |
| `urma_provider_protocol.{h,cpp}` | -181 | 私有 TCP 报文编解码 | 删除，复用 `urma_card_selector` 的 `CARD_LIST` 编码 |
| `provider_device_context.h` 中 `UrmaProviderContext` | -38 | Provider 切 ACL Context + 刷新 HCCL | 移入 `multi_device_transport_manager.cpp` 匿名空间 `DeviceContext` |
| `provider_urma_path_test.cpp` | -411 | 旧私有路径单测 | 由 `compose_transport_manager_test.cpp` / `hybm_entity_default_test.cpp` 新用例替代 |
| `MemEntityDefault` 中 `providerPeerClient_` 等 9 个私有方法 | ~-300 | Provider↔Provider 专用建链、查询、释放、拷贝 | 统一走 `transportManager_` 与 `dataOperator_` |
| `DeviceUrmaTransportManager` 旧特化方法 | ~-100 | `EnableStandaloneLifecycle`、`OpenDeviceOnUserDevice`、`WaitRankReady`、`CleanupComplete`、`RegisterMappedHostMemory` | 删掉无用接口；`RegisterMappedHostMemory` 收口为基类重载 `RegisterMemoryRegion(mr, deviceVa)` |

---

## 3. Part 2：核心新增——多卡适配器与选卡编解码（重点深讲）

### 3.1 `urma_card_selector.{h,cpp}` & `hybm_define.h`
- **代码位置**：
  - `src/hybm/csrc/common/hybm_define.h`：`URMA_CARD_LIST_MAGIC = 0xAABB1234FFFFEE06UL`
  - `src/hybm/csrc/transport/common/urma_card_selector.h` / `.cpp`
- **数据结构与编解码**：
  - `EncodeCards(cards)`（`:118`）：把 Provider 全部可见卡打包进 `TransportPrivateData.key.keys`：
    `[URMA_CARD_LIST_MAGIC, cardCount, (Endpoint{phyId, words, nic, ip} + cardPrivateKeyWords) * N]`，同时把 `data.phyDevId` 设为 `cards.front().phyId`（0 卡）。
  - `DecodeCards(peer, cards)`（`:35`）：严格校验长度、字符串结尾 `\0`、`phyId` 不重复、卡数与头一致。
- **确定性无握手选卡算法**：
  - `SelectProviderCard(initiatorRank, initiatorPhyId, count, canConnect, physicalId, index)`（`:66`）：
    1. 过滤掉 `canConnect(i) == false` 的卡；
    2. **优先选 `physicalId(i) == initiatorPhyId` 的同号物理卡**（同平面亲和）；
    3. 若无同号卡，按 `candidates[initiatorRank % candidates.size()]` 确定性选卡。
  - **为什么两端不需要握手就能选出同一张卡？**
    - Proxy 调 `ProjectPeerCard`（`:142`）时，传入 `(localRank=ProxyRank, phyId=ProxyPhyId, count=Provider卡数)`；
    - Provider 调 `SelectMatchedCards`（`:186`）时，传入 `(initiatorRank=ProxyRank, initiatorPhyId=ProxyPhyId, count=Provider卡数)`；
    - 两端入参完全一致、候选集 `CanConnectPeer` 对称，因此必然命中同一张卡！
  - **Provider ↔ Provider 场景**（`SelectMatchedCards:190-204`）：
    - 当对端也是 `CARD_LIST` 时，双方固定使用各自可见 0 卡（`local.front()` ↔ `remote.front()`），前提是 `CanConnectPeer` 通过。
- **MemoryKey 按卡裁剪**：
  - `CardSelection::SelectPoolKey(key)`（`:165`）：Provider 单卡时直接透传；多卡时按 `[len_0, words_0..., len_1, words_1...]` 解析，只提取第 `index` 张卡的 key 原地写回 `key.keys`。

### 3.2 `MultiDeviceTransportManager`
- **代码位置**：`src/hybm/csrc/transport/multi_device/multi_device_transport_manager.{h,cpp}`
- **核心设计（5 个必讲点）**：
  1. **`DeviceContext` RAII 切卡（`:28-58`）**：构造记录调用线程原 ACL Context，每次 `Switch(card.context)` 执行 `SetCurrentContext` + `DlHcommApi::RefreshCurrentDevice()`，析构自动恢复原 Context，避免污染调用方线程。
  2. **`OpenDevice`（`:91-125`）**：`GetDeviceCount` 枚举可见卡 `0..count-1`，每张卡设置 `single.allVisibleDevices = true; single.standalone = true; single.deviceId = id`，复用 `DeviceUrmaTransportManager::OpenDevice`，任一卡失败立即 `CloseDeviceLocked()` 整体回滚。
  3. **`RegisterMemoryRegion` & 回滚保护（`:179-290`）**：
     - 拒绝重复注册同一 `mr.addr`。
     - 每张卡由 `Binding::Register` 调 `DlHalApi::HalHostRegister(..., card.logicId, &dva)` 映射 DVA，再调 `card.manager->RegisterMemoryRegion(region, deviceVa)`；单卡且 `HybmVaManager` 已有 DVA 时复用不重复映射。
     - 任一卡注册失败执行 `RollbackRegistrationLocked` 逆序卸载；若回滚期间某张卡注销失败（如硬件忙），**保留 `registrations_` 记录**，通过 `RetainsRegistration(addr)` 通知上层不得释放底层内存。
  4. **`PrepareRanks` / `UpdateRankOptions` / `RemoveRanks`（`:380-496`）**：
     - `PrepareRanks` 对每个对端调 `SelectMatchedCards` 得到 `(cardIndex, selectedInfo)`，按卡分组调用对应卡的 `Prepare` / `UpdateRankOptions`；失败时回滚本次新准备的卡；如果某 rank 路由切换了卡，自动清理旧卡上的残留路由。
     - `RemoveRanks` 查 `routes_` 定位目标卡，切 Context 后调用单卡 `RemoveRanks`，成功才擦除路由。
  5. **Provider↔Provider 批量传输（`TransferRemoteBatchAsync`，`:603-650`）**：
     - 校验 `groupMap` 中所有对端均已建立 `provider` 路由，切到 `cards_.front()`（0 卡）复用单卡 `DeviceUrmaTransportManager::TransferRemoteBatchAsync`。
     - 若返回存在 `localIndices` 或 `unregisteredGroups`（说明该批未完整命中远端已注册 MR），先 `SynchronizeRanks(batchRanks)` 排空已下发的异步传输再返回错误——将 Provider 批量校验完全收口在多卡管理器内部，不污染 `DataOpDeviceURMA` 和 `HostComposeDataOp`。

---

## 4. Part 3：融合传输层的克制适配

### 4.1 公共结构与基类扩展
- `src/hybm/csrc/transport/common/hybm_transport_common.h`：
  - `TransportOptions` 新增 `bool standalone{false}`、`bool allVisibleDevices{false}`。
  - `TransportPrivateData` 新增 `uint32_t phyDevId{UINT32_MAX}`。
- `src/hybm/csrc/transport/protocol/hybm_transport_manager.{h,cpp}`：
  - `RegisterMemoryRegion(mr, deviceVa)`（默认 `deviceVa == 0` 转发单参版本，否则返回 `BM_NOT_SUPPORTED`）。
  - `CanConnectPeer(privateData)`（默认 `true`）、`RetainsRegistration(addr)`（默认 `false`）、`SupportsHbmSwap()`（默认 `true`，仅 `MultiDeviceTransportManager` 返回 `false`）。
  - `GetConnectedMask(rankId)`（把 `GetConnectedProtocols` 归约成 bitmask）。

### 4.2 `ComposeTransportManager` 接入
- **代码位置**：`src/hybm/csrc/transport/protocol/compose/compose_transport_manager.{h,cpp}`
- **必讲 4 处改动**：
  1. `OpenTransport`（`:155-210`）：`DEVICE_URMA_PROTOCOL` 下 `allVisibleDevices ? MultiDeviceTransportManager : DeviceUrmaTransportManager`；单卡 standalone 场景记录 `singlePhyId_`，并在 `GetPrivateData()`（`:946`）中回填 `data.phyDevId = singlePhyId_`。
  2. `SelectPeerCard`（`:417`）与 `SelectPeerMemoryKey`（`:437`）：单卡 standalone Proxy 在导入阶段提前裁剪 `CARD_LIST` 和多卡 `MemoryKey`，将 `CardSelection` 缓存在 `selectedCards_[rank]`，在 `GetTransportPrepareOptions`（`:490`）回填 `info.isProvider = true` 和 `info.nic`，并在 `RemoveRanks`（`:537`）清理。
  3. `CloseDevice`（`:283`）：`standalone` 模式下若下层关闭失败，保留 `transports_` 不清空，便于上层识别释放未完成。
  4. `RetainsRegistration`（`:357`）与 `GetLiveProtocols`（`:591`）：聚合底层传输状态。

### 4.3 `DeviceUrmaTransportManager` 最小改动
- **代码位置**：`src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.{h,cpp}`
- **必讲 4 处改动**：
  1. `OpenDevice`（`:858-871`）：记录 `standalone_ = options.standalone`，`passive_ = standalone_ && options.allVisibleDevices && options.deviceId != 0`；`standalone_` 模式下主动调 `SetDevice(options.deviceId)` + `RefreshCurrentDevice()`。
  2. `CanConnectPeer`（`:822-824`）：改为检查 `localEndpointDesc_` 中匹配 `peer.localId`（或 `-1`）的端点数量为 1，直接复用本地端点描述符判断可达性；`ParsePrivateDataToEndpointDesc` 失配日志降为 `DEBUG`（探卡时属于正常分支）。
  3. `BuildPeerChannelDesc`（`:2025-2027`）：统一三种模式的建链角色：
     ```cpp
     const bool localProvider = options_.allVisibleDevices;
     const bool client = (!standalone_ || (localProvider && peerIsProvider)) ? rankId_ > peerRank : !localProvider;
     ```
     - **融合部署**：`rankId_ > peerRank`；
     - **独立 Provider ↔ Provider**：`rankId_ > peerRank`（与融合一致，双方用可见 0 卡）；
     - **独立 Proxy ↔ Provider**：Proxy 固定 `CLIENT`，Provider 固定 `SERVER`。
  4. `RegisterMemoryRegion(mr, deviceVa)`（`:1503`）与 `RetainsRegistration(addr)`（`:1650`）：支持由多卡管理器显式传入 `HalHostRegister` 得到的 `deviceVa`，并暴露残留注册查询。

---

## 5. Part 4：Entity 编排与 DataOp 数据面打通

### 5.1 `MemEntityDefault` 全生命周期串讲
- **代码位置**：`src/hybm/csrc/entity/hybm_entity_default.{h,cpp}`
- **按生命周期 5 个点串讲**：
  1. **初始化合流（`InitTransManager`，`:1896-1940`）**：
     - 删掉原来与融合平行的 `IsStandaloneTransportPath()` 重复分支；
     - 在 `STANDALONE` 模式下，仅 URMA 设 `standalone=true, allVisibleDevices=provider` 并走同一套 `TransportManager::Create(TT_COMPOSE)` + `OpenDevice`；非 URMA（即 RDMA）保持原有 `InitProviderService` / `isProxy` 逻辑不变。
  2. **内存注册与变长 Key 读写**：
     - `AllocLocalMemory`（`:294`）：仅对独立 `DEVICE_RDMA` 跳过传输层注册，独立 URMA 走融合注册链路。
     - `ResolveSliceTransportKey`（`:630`）：独立 URMA 查 key 失败直接返回错误，不静默导出全 0 key。
     - `ReadEntityExportInfo`（`:516`）& `ReadSliceTransportKey`（`:541`）：多卡 URMA 场景下按 `reader.LeftBytes() / sizeof(uint64_t)` 读取变长 word，突破单卡 `MAX_TRANSPORT_KEY_WORDS` 上限。
  3. **导入即选卡裁剪（`ImportEntityExchangeInfo` `:953` & `ImportForTransportPrecheck` `:1682` & `ImportForTransport` `:1696`）**：
     - Entity 导入时调用 `compose->SelectPeerCard`，Slice 导入预检时调用 `compose->SelectPeerMemoryKey`，合并 `ImportForTransportManager` 与 `ImportForTransport` 为 `ImportForTransport(bool includeMemoryKeys)`。
  4. **建链与链路状态查询**：
     - `ConnectTransportRanks`（`:894`）：A5 Proxy 开启 `localShmUrmaEnabled_` 时允许对本机 Provider 建链。
     - `QueryDataLinkStates`（`:2016`）& `CanReachDataOperators`（`:2049`）：为无 `providerServer_` 的 URMA Provider 补齐基于 `ComposeTransportManager::GetLiveProtocols` 的存活查询。
  5. **拷贝与安全释放**：
     - 融合与 Proxy 拷贝完整复用 `master` 的 `LocateAddrAndRank` / `IsLocalCopyAddress` / `BuildBatchCopyGroupMaps` / `hybm_copy_group_classifier`。
     - `BatchCopyData`（`:1368`）针对 URMA Provider 新增 `BuildUrmaProviderBatch`（`:1303`）校验同步 G2G 与合法地址范围，经 `dataOperator_` 路由到 `MultiDeviceTransportManager::TransferRemoteBatchAsync`。
     - `UnmapRank`（`:1064`）在 `STANDALONE` 统一走 `RemoveImported`；`ReleaseResources`（`:2125`）在 standalone 下 `CloseDevice()` 失败时调用 `RetainUnreleasedTransport` 保住底层段和传输对象。

### 5.2 `DataOpDeviceURMA` 最小适配
- **代码位置**：`src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp`
- **仅 3 处改动**（`hybm_compose_data_op.cpp` 与 `hybm_data_operator.h` 均保持与 `master` 0 diff）：
  1. `Initialize`（`:60`）：`!transportManager_->SupportsHbmSwap()` 时跳过 HBM swap 内存分配（Provider 不分配 swap）。
  2. `FreeSwapMemory`（`:145`）：注销失败时用 `transportManager_->RetainsRegistration(addr)` 替代旧的 `UsesProxy(...)`，若仍残留注册则不释放 swap 内存。
  3. `CopyWithSwap`（`:798`）：`dynamic_pointer_cast` 目标从已删除的 `UrmaProxyTransportManager` 改为 `DeviceUrmaTransportManager`。

---

## 6. Part 5：SMEM 退组排空 & 共享内存池复用

### 6.1 SMEM 控制面退组同步排空
- **背景**：URMA 是单边 RDMA/URMA 读写，Provider 自身感知不到远端 Proxy 正在读写本机共享池。删除 `UrmaProviderControlServer` 后，需要一个机制保证 Provider 释放内存前远端 Proxy 已收到 `REMOVE` 并拆链。
- **涉及文件**：
  - `src/smem/csrc/smem_bm/smem_bm_entry.{h,cpp}`
  - `src/smem/csrc/config_store/smem_group_manager.h`
  - `src/smem/csrc/config_store/tcp_store/smem_message_packer.{h,cpp}`
  - `src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.{h,cpp}`
  - `src/smem/csrc/config_store/tcp_store/smem_group_manager_server.{h,cpp}`
  - `src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.{h,cpp}`
- **串讲主线（5 步状态流转）**：
  1. **精准触发**：`SmemBmEntry::NeedsRemovalAck()` 仅对 `IsStandaloneProvider() && (HYBM_DOP_TYPE_DEVICE_URMA != 0)` 返回 `true`；若 Store 已断连且需要确认排空，`Leave()` 直接返回 `SM_NOT_CONNECTED` 拒绝盲退。
  2. **协议标记**：`PackLeave(rankId, waitForRemoval)` 在 `msg.keys` 追加 `"drain"` 标记，老客户端无此字段完全兼容。
  3. **挂起回包**：`AccStoreServer::HandleControlLeave` 调 `Checkout(..., waitForRemoval)` 登记 `pendingLeaves_[rank]`（记录所有 `connectedPeers`、5s `deadline`、`removedBaseInfo`），随后通过 `ReplyAfterRemoval` 挂载回调，不立即回复客户端。
  4. **排空收敛**：
     - `SendBatchAddRemove` 下发 `REMOVE` 时把每个 peer 对应的 `reqId` 写进 `pendingLeaves_[dst].peers[src]`；
     - 收到匹配的 `CONTROL_REMOVE_FROM_WHITELIST_ACK`（`OnControlAck`）或对端断连/退组（`OnLinkBroken` / `ClearPeerFromPendingLeavesLocked`）时移除对应 peer；
     - 驱动线程 `DrivePendingTransitions` 在 `peers.empty()` 时回复 `SUCCESS`，超时 5s 回复 `TIMEOUT` 并置 `timedOut=true`（允许客户端再次 `Leave` 补发 `REMOVE` 重试）。
  5. **排空期防护**：`AdmitJoinLocked`、`MarkRankReconnected`、`ApplyLinkStateReportLocked` 均拦截仍在 `pendingLeaves_` 中的 rank，防止旧状态污染。

### 6.2 共享内存池工具 `HostShmPool` & `HybmConnBasedSegment`
- **代码位置**：
  - `src/hybm/csrc/common/hybm_host_shm_util.{h,cpp}`
  - `src/hybm/csrc/mm/hybm_host_shm_segment.{h,cpp}`
  - `src/hybm/csrc/mm/hybm_conn_based_segment.{h,cpp}`（合并原 `hybm_conn_based_provider.cpp`）
- **必讲要点**：
  1. `HostShmPool` 统一封装 `Directory`、`MemfdPath`、`OpenPeer`、`CreateFile`（含陈旧文件加锁清理）、`MapFile`、`TryMapMemfd`、`Map`（含可选 NUMA `MPOL_INTERLEAVE` 并在映射后恢复线程策略），让融合 `HybmHostShmSegment` 与独立 `HybmConnBasedSegment` 共享底层实现。
  2. `HybmConnBasedSegment::Import` 合并 Provider 与 Proxy 的导入逻辑，关键点在于 **URMA Provider 导入对端 Provider 池时同样标记 `entryKinds[i] = ImportEntryKind::ProviderPool`**，从而打通后续 `ImportForTransportPrecheck` 的远端 MR Key 读取。
  3. 地址分类接口（`GetAddressScope`、`ClassifyGvaBatch`）与 `hybm_copy_group_classifier` 保持与 `master` 一致，不引入额外拷贝路径风险。

---

## 7. Part 6：构建配置与单元测试覆盖矩阵

- **构建文件（3 个）**：`src/hybm/csrc/BUILD.bazel`、`src/hybm/csrc/CMakeLists.txt`、`test/ut/CMakeLists.txt`（注册 `src/hybm/csrc/transport/multi_device` 目录）。
- **核心单测矩阵**：

| 测试文件 | 变动量 | 重点验证场景 |
|---|---:|---|
| `compose_transport_manager_test.cpp` | +548 | 多卡打开/注册/失败回滚与残留注册、多卡编码/解码/同卡亲和与取模选卡、`SelectPeerCard` & `SelectPeerMemoryKey` 裁剪缓存、Provider↔Provider 0 卡批量下发与不完整批拦截、`GetLiveProtocols` |
| `hybm_entity_default_test.cpp` | +448 | 独立 URMA 初始化走融合路径、多卡变长导出导入与 Proxy 裁剪缓存、A5 Proxy 本机 URMA 建链、URMA Provider 链路查询与 `BatchCopyData` 校验、关闭失败保底留存 |
| `device_urma_transport_manager_test.cpp` | +282 | `standalone` 设卡、`CanConnectPeer` 双向端点匹配、Proxy↔Provider 与 Provider↔Provider 建链角色、`RegisterMemoryRegion(mr, deviceVa)`、`RetainsRegistration` |
| `hybm_conn_based_segment_test.cpp` | +262 | `HostShmPool` 映射/陈旧文件清理、Provider/Proxy 导入校验与 `ProviderPool` 标记、重映射与清理 |
| `test_group_manager.cpp` / `test_message_packer.cpp` / `smem_bm_entry_test.cpp` | +200 | `Leave("drain")` 编解码、全部 peer ACK 后回包、对端断连触发提前排空、超时重试、排空期间拦截重连/重入组、`NeedsRemovalAck` 门控 |
| `hybm_data_op_device_urma_test.cpp` / `hybm_compose_data_op_test.cpp` | +33 | `SupportsHbmSwap=false` 跳过 swap、`RetainsRegistration=true` 注销失败不释放 swap |

---

## 8. 串讲领读脚本与高频追问 Q&A

### 8.1 IDE 领读打开顺序（35～40 分钟）
1. **看架构图（第 0、1 章）**（5 min）：讲清改造前两套平行体系 vs 改造后 `MultiDeviceTransportManager` 收口。
2. **跳看被删文件清单**（3 min）：扫一眼 `urma_provider_control_server` / `urma_proxy_transport_manager` 删除量，建立收益感知。
3. **精读 `urma_card_selector.cpp` + `multi_device_transport_manager.cpp`**（10 min）：重点讲 `EncodeCards` → `SelectProviderCard` → `RegisterMemoryRegion` 回滚 → `PrepareRanks` → `TransferRemoteBatchAsync`。
4. **精读 `compose_transport_manager.cpp` + `device_urma_transport_manager.cpp`**（6 min）：重点讲 `OpenTransport`、`SelectPeerCard`/`SelectPeerMemoryKey`、`BuildPeerChannelDesc` 一行角色公式。
5. **走读 `hybm_entity_default.cpp` + `hybm_data_op_device_urma.cpp`**（6 min）：按 `InitTransManager` → `Export` → `Import` → `Connect` → `BatchCopy` → `ReleaseResources` 串一遍。
6. **快读 `smem_group_manager_server.cpp` + `hybm_host_shm_util.cpp` + UT**（7 min）：讲清 `pendingLeaves_` 状态机与 `HostShmPool` 复用点，留 3～5 分钟 Q&A。

### 8.2 听众高频追问 Q&A 弹药库

1. **Q：为什么 Provider 要把全部 8 张卡的信息打包进 ConfigStore，而不是建链时按需发？**  
   **A**：`hybm_export` 发生在本地 `Initialize()` 阶段（早于 `Join()`），且 ConfigStore 只存 Provider 唯一一份元信息并广播给集群里落在不同物理卡（0..7）上的所有 Proxy；每张卡 `HalHostRegister` 得到的 DVA 和 URMA MR Key 都不同，因此广播包必须带齐全部卡，各 Proxy 收到后本地裁剪。

2. **Q：两端不握手，怎么保证 Proxy 和 Provider 一定选到同一张卡？**  
   **A**：两端调用同一个 `SelectProviderCard` 函数，使用完全相同的输入参数（Proxy 的 `rank` 和 `phyDevId`、Provider 的有序卡列表），优先同 `phyDevId` 亲和，否则按 `proxyRank % candidates.size()` 取模；且 `CanConnectPeer` 基于双方对称拓扑/端点 ID，因此数学上严格确定且对称。

3. **Q：为什么要做 `SelectPeerCard` / `SelectPeerMemoryKey` 在导入时就裁剪，而不是在 `Prepare` 时再裁？**  
   **A**：Proxy 在大集群里可能导入大量 Provider 和多次扩展切片。在 `ImportEntityExchangeInfo` / `ImportForTransportPrecheck` 阶段立刻裁出唯一匹配卡，后续 `importedRanks_`、`importedMemories_` 只存单卡数据，避免每次 `UpdateRankOptions` 重复反序列化整张卡表，也减少常驻内存占用。

4. **Q：为什么 Proxy↔Provider 固定 Proxy=Client / Provider=Server，而 Provider↔Provider 改按 `rankId > peerRank`？**  
   **A**：Proxy 往往动态扩缩容、主动接入常驻 Provider，固定 Proxy 为 Client 最符合连接方向；而 Provider↔Provider 是对等关系（且固定双方用可见 0 卡），按 `rankId > peerRank` 与融合部署完全一致，避免了多卡对多卡的组合爆炸和双向重复建链。

5. **Q：删掉 `UrmaProviderControlServer` 后，为什么要在 `smem` 里加 `Leave("drain")` 排空，融合部署为什么没有？**  
   **A**：独立部署下 Provider 共享池承载了多个远端 Proxy 的单边 URMA 读写，Provider 自身感知不到远端在途请求。原私有控制面通过 `QUIESCE` 保证远端停用后再释放池内存；`Leave("drain")` 用 ConfigStore 已有的 `REMOVE` / `REMOVE_ACK` 通道补齐了同等语义，且用 `NeedsRemovalAck()` 严格门控在独立 URMA Provider，不影响融合和其他协议。

6. **Q：如果 `CloseDevice()` 或 `UnregisterMemoryRegion()` 在硬件忙/异常时失败了怎么办？**  
   **A**：多卡管理器和单卡 URMA 都会通过 `RetainsRegistration(addr)` 保留未注销记录，阻止 `DataOpDeviceURMA::FreeSwapMemory` 或回滚逻辑提前释放内存；`MemEntityDefault::ReleaseResources()` 在 `CloseDevice()` 失败时调用 `RetainUnreleasedTransport` 持有 segment/transport，宁可保底泄漏也不触发 use-after-free / 硬件踩内存。

7. **Q：为什么这次没有把独立 RDMA（`DEVICE_RDMA` / `HOST_RDMA`）一起收口？**  
   **A**：刻意控制变更半径与回归风险。本次先完成 Device URMA 的融合路径收口并验证多卡容器、`HostShmPool` 和 ConfigStore 退组排空底座；独立 RDMA 保持 `master` 原有 `RdmaProviderControlServer` / `HostRdmaProviderService` 逻辑不变，后续可基于同一架构平滑收敛。
