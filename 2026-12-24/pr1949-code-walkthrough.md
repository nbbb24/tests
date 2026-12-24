# PR #1949 深度代码串讲：独立部署 URMA 复用融合部署路径

> **对应 PR**：`Ascend/memfabric_hybrid#1949`（`refac` 分支）  
> **对比基线**：`upstream/master` (`207e0749`) → `origin/refac` (`a8365f07`)  
> **改动规模**：47 个文件（新增 2，删除 10，修改 35），`+3699 / -4606`，**净删约 907 行**  
> **配套架构文档**：[`standalone-urma-convergence-guide.md`](./standalone-urma-convergence-guide.md)

---

## 阅读与使用指南

本文档按你的三个目标组织：
1. **理解整体流程** → 先看 [第 1 章：全局架构与 4 张核心端到端流程/时序图](#1-全局架构与端到端全流程)，10 分钟建立完整心智模型；
2. **看懂每一行代码，知道为什么删、为什么改** → 看 [第 2 章：删除代码去向总账](#2-为什么删被删除的-10-个文件去哪了) + [第 3~6 章：四大模块逐块代码精读](#3-模块一传输层复用与多卡装饰器)（全部带精确行号、关键代码片段、Before/After 对比与逐行意图）；
3. **给别人串讲** → 直接拿 [第 7 章：30 分钟串讲脚本与 IDE 领读顺序](#7-如何给别人串讲30-分钟讲稿与-ide-打开顺序) + [第 8 章：听众高频追问 Q&A 弹药库](#8-听众高频追问-qa-弹药库) 上场即可。

---

## 1. 全局架构与端到端全流程

### 1.1 一句话讲清整个 PR

以前 **Device URMA 独立部署（`STANDALONE`）** 为了解决“Provider 有多张 NPU 卡 + Proxy/Provider 不对等建链”，在融合路径之外**另起炉灶写了 ~2900 行私有控制面与代理层**（`UrmaProxyTransportManager` + `UrmaProviderControlServer` + `UrmaProviderDevice` + `UrmaProviderProtocol`）。

本 PR 做的事情本质上只有 **4 步收口**：
1. **砍掉整套独立 URMA 私有控制面/代理层（删 8 个传输文件 + 1 个旧 Provider 段文件）**；
2. **复用融合路径（`ComposeTransportManager` + `DeviceUrmaTransportManager` + `DataOpDeviceURMA` + `SMEM ConfigStore`）**，仅用 1 个薄的多卡装饰器 `MultiDeviceTransportManager` 吸收 Provider 多 NPU 差异；
3. **抽取 `HostShmPool`** 让融合 `HybmHostShmSegment` 和独立 `HybmConnBasedSegment` 共享建池/映射代码，同时把单笔与批量拷贝的地址分类合流；
4. **在 SMEM ConfigStore 增加按通用角色 `PROVIDER` 触发的 `PendingLeave` 退组排空**，零协议字段变更，为后续独立 RDMA 收敛铺平公共底座（本 PR 不改动现有独立 RDMA 路径）。

### 1.2 改造前后架构对比

```mermaid
flowchart TB
    subgraph BEFORE["改造前（master：两套平行体系）"]
        direction TB
        B_FUSED["融合部署 URMA"] --> B_CTM["ComposeTransportManager"]
        B_CTM --> B_DUTM["DeviceUrmaTransportManager"]

        B_SP["独立 URMA Proxy"] --> B_PROXY["UrmaProxyTransportManager (删 612行)"]
        B_PROXY -->|私有TCP控制面 RPC| B_CTRL["UrmaProviderControlServer (删 750行)"]
        B_CTRL --> B_PDEV["UrmaProviderDevice (删 185行)"]
        B_PDEV --> B_DUTM2["DeviceUrmaTransportManager (passive_/WaitRankReady特化)"]
        B_PROTO["UrmaProviderProtocol (删 181行)"] -.编解码.-> B_CTRL
    end

    subgraph AFTER["改造后（PR #1949：统一复用融合主路径）"]
        direction TB
        A_FUSED["融合部署 URMA"] --> A_CTM["ComposeTransportManager"]
        A_SP["独立 URMA Proxy (单卡)"] --> A_CTM
        A_SPR["独立 URMA Provider (多卡)"] --> A_CTM

        A_CTM -->|allVisibleDevices=false| A_DUTM["DeviceUrmaTransportManager (统一路径)"]
        A_CTM -->|allVisibleDevices=true| A_MDTM["MultiDeviceTransportManager (新增 918行装饰器)"]
        A_MDTM -->|封装 N 张卡| A_DUTM

        A_CTRL["SMEM ConfigStore (通用 PendingLeave 排空)"] -.交换端点/CARD_LIST/切片Key.-> A_CTM
    end
```

### 1.3 流程一：启动、建池注册与无握手对称建链（时序图）

```mermaid
sequenceDiagram
    participant Proxy as 独立 Proxy (rank=0, 单卡 phy=2)
    participant Store as SMEM ConfigStore
    participant Prov as 独立 Provider (rank=1, 多卡 phy=0..7)

    Note over Prov: 1. 本地 Initialize(): 多卡打开、建池注册、一次性导出全卡信息（此时尚未选卡）
    Prov->>Prov: MultiDevice::OpenDevice (枚举可见 NPU 并按 phyId 升序排序)
    Prov->>Prov: HybmConnBasedSegment + HostShmPool 建共享池
    Prov->>Prov: MultiDevice::RegisterMemoryRegion<br/>逐卡切 ACL Context + HalHostRegister(DVA) + 单卡 URMA 注册
    Prov->>Prov: hybm_export(slice): 导出 8 张卡拼接的 MemoryKey<br/>hybm_export(entity): 导出含 CARD_LIST(phy=0..7) 的 PrivateData

    Note over Proxy: 1. 本地 Initialize(): 单卡打开并导出单卡信息
    Proxy->>Proxy: ComposeTransportManager -> 单卡 DeviceUrma::OpenDevice (singlePhyId_=2)<br/>hybm_export(entity): 导出单卡 PrivateData (phyDevId=2, eid)

    Note over Proxy,Prov: 2. Join() 一次性上报 & ConfigStore 广播 ADD（同一份全卡信息服务 phy=0..7 所有 Proxy）
    Prov->>Store: JOINREQ (一次携带 entityInfo[CARD_LIST] + sliceInfo[8卡 MemoryKey])
    Proxy->>Store: JOINREQ (携带单卡 entityInfo[phyDevId=2, eid])
    Store-->>Proxy: ADD (原样下发 Provider 的 entityInfo + sliceInfo)
    Store-->>Prov: ADD (下发 Proxy 的 entityInfo)

    Note over Proxy,Prov: 3. 接收端 ADD 回调阶段一：实体导入 (ImportEntityExchangeInfo -> ImportForTransport(false))
    Proxy->>Proxy: Compose::Prepare -> MultiDevice::ProjectPeerCard<br/>调用 SelectMatchedCards(local=[phy2], peer=[phy0..7]) -> 选中 phy2
    Prov->>Prov: MultiDevice::PrepareRanks<br/>调用同一个 SelectMatchedCards(local=[phy0..7], peer=[phy2]) -> 选中 phy2
    Note over Proxy,Prov: 两端无握手、数学严格对称地选出同一对卡，并建立 HCOMM channel！

    Note over Proxy,Prov: 4. 接收端 ADD 回调阶段二：切片导入 (ImportSliceExchangeInfo -> ImportForTransport(true))
    Proxy->>Proxy: HybmConnBasedSegment::Import (同机锁外 PreOpen + 锁内 Verify/mmap)
    Proxy->>Proxy: 从同一份 ADD 携带的 8 卡 MemoryKey 中，经 ProjectPeerCard 裁出 phy2 的 Key<br/>调 UpdateRankOptions 导入远端内存 Key

    Note over Proxy,Prov: 5. ESTABLISH 对称建链 (ConnectRank)
    Note right of Proxy: rank0 < rank1 => Proxy 做 Server<br/>port = 60001 + min(0,1) = 60001
    Note left of Prov: rank1 > rank0 => Provider 做 Client<br/>port = 60001 + min(0,1) = 60001
    Proxy<<->>Prov: HcommChannelCreate + ConnectRank(只等目标 rank 就绪)
```

> **为什么 Provider 要导出全部 8 张卡的 `CARD_LIST` 和 `MemoryKey`，而不是只导出选中的 `phy2`？**  
> 1. **时序上**：`hybm_export` 在本地 `Initialize()` 时就已完成，早于 `Join()` 和任何 `SelectMatchedCards` 选卡；  
> 2. **拓扑上**：Config Store 只存 Provider 的**唯一一份** `entityInfo + sliceInfo` 并广播给集群里分布在 `phy0..7` 上的所有 Proxy（对 Proxy-0 是卡 0，对 Proxy-2 是卡 2），且每张卡 `HalHostRegister` 得到的 DVA 和 URMA MR Key 都不同，因此广播包必须带齐全部卡，各 Proxy 收到 `ADD` 后自己在本地用 `ProjectPeerCard` 裁出对应那 1 张卡的信息。

### 1.4 流程二：数据面单笔 & 批量拷贝路由决策（流程图）

```mermaid
flowchart TD
    START["CopyData / BatchCopyData 入口"] --> IS_CONN{"是否独立模式?<br/>GetPoolSegment() != nullptr"}
    IS_CONN -->|否: 融合部署| FUSED["ResolveCopyRank(addr)<br/>查 HBM/DRAM GVA 窗口归属 rank"]
    FUSED --> FUSED_OP["直接下发 dataOperator_"]

    IS_CONN -->|是: 独立部署| GET_SCOPE["HybmConnBasedSegment::GetAddressInfo / ClassifyGvaBatch<br/>返回 AddressScope + rank"]
    GET_SCOPE --> CHK_UNK{"src 或 dst 是否为<br/>AddressScope::UNKNOWN ?"}
    CHK_UNK -->|是| ERR["立即返回 BM_GVA_NOT_FOUND<br/>(单笔 & 批量统一拦截非法地址)"]
    CHK_UNK -->|否| CLASSIFY["ClassifyCopyAddress(ctx, va, dram)<br/>产出 (rank, isLocal)"]

    CLASSIFY --> BOTH_LOCAL{"isSrcLocal && isDstLocal ?"}
    BOTH_LOCAL -->|是| LOCAL_GRP["进入 localGroupMap<br/>(HostShmPolicy::PREFER)"]
    LOCAL_GRP --> A5_URMA{"A5 Proxy 且开启<br/>localShmUrmaEnabled_ ?"}
    A5_URMA -->|是| LOCAL_URMA["本机 SHM 走 A5 URMA 加速通路"]
    A5_URMA -->|否| LOCAL_SHM["本机共享内存直接拷贝 (memcpy/SDMA)"]

    BOTH_LOCAL -->|否: 任一端远端| REMOTE_GRP["进入 remoteGroupMap<br/>(HostShmPolicy::EXCLUDE)"]
    REMOTE_GRP --> DATAOP["HostComposeDataOp -> DataOpDeviceURMA"]
    DATAOP --> CTM["ComposeTransportManager"]
    CTM -->|单卡 Proxy| DUTM["DeviceUrmaTransportManager"]
    CTM -->|多卡 Provider| MDTM["MultiDeviceTransportManager::Dispatch / TransferRemoteBatchAsync<br/>短持锁按 routes_ 路由 -> 释锁切 Context -> 单卡 DeviceUrma"]
```

### 1.5 流程三：Provider 优雅退组排空（时序图）

```mermaid
sequenceDiagram
    participant Prov as 退组 Provider (rank=1)
    participant Store as SMEM ConfigStore Server
    participant Proxy as 在线 Proxy (rank=0)

    Prov->>Store: ControlLeave (reqId != 0)
    Store->>Store: Checkout(rank=1): role==PROVIDER && reqId!=0<br/>登记 pendingLeaves_[1].peers = {0 -> 0}, deadline = now + 5s<br/>ResetRankState + ClearPeerFromPendingLeavesLocked(1)
    Store->>Store: HandleControlLeave 调 ReplyAfterRemoval(1, replyCallback)<br/>挂起 Leave 回包，不立刻返回！

    Note over Store: 排空期间 AdmitJoin/MarkRankReconnected/ApplyLinkStateReport 均拒绝 rank=1

    Store->>Proxy: SendBatchAddRemove(REMOVE rank=1, reqId=R)<br/>记录 pendingLeaves_[1].peers[0] = R
    Proxy->>Proxy: RemoveImported({1}) -> 停流量 + 拆 URMA 通道 + 卸载映射
    Proxy-->>Store: CONTROL_REMOVE_FROM_WHITELIST_ACK (target=1, reqId=R)

    Store->>Store: OnControlAck 校验 requestId == R -> erase(0)<br/>peers 变空 -> driverCond_.notify_one()
    Store->>Prov: DrivePendingTransitions 执行 replyCallback<br/>返回 Leave SUCCESS
    Note over Prov: 此时所有对端已停流量并拆链，Provider 安全 CloseDevice & 释放内存池
```

---

## 2. 为什么删？被删除的 10 个文件去哪了？

读 PR diff 时最容易迷糊的是“怎么一下子删了近 3000 行？原来干的活丢了吗？”下面这张**删除代码去向总账**把每个被删文件的职责和接管位置一一对应清楚：

| 被删文件（删除行数） | 在 `master` 中负责什么 | 为什么必须删 | 现在的归宿（谁接管了这部分能力） |
|---|---|---|---|
| `urma_provider_control_server.{h,cpp}` (`-750` 行) | Provider 启动单独的 TCP 控制面服务，接收 Proxy 建链请求、分配通道端口、返回多卡信息与内存 Key | 与 SMEM ConfigStore 职责完全重叠，形成双控制面；故障/退组状态不同步导致僵死连接 | **SMEM ConfigStore** 负责元数据交换与优雅退组；**`MultiDeviceTransportManager`** 负责多卡信息打包与本地路由 |
| `urma_provider_protocol.{h,cpp}` (`-181` 行) | 定义上述私有 TCP 控制面的消息头与序列化协议 | 控制面已删除，私有协议随之消亡 | `MultiDeviceTransportManager` 内仅保留极简 `CARD_LIST` 魔数 + `Endpoint` 定长头（~45 行），随 SMEM 原有 `TransportPrivateData` 透传 |
| `urma_provider_device.{h,cpp}` (`-185` 行) | Provider 侧管理多张 NPU 卡的 `DeviceUrmaTransportManager` 实例及内存注册 | 耦合在私有控制面内，不实现标准 `TransportManager` 接口，导致上层无法复用 | 升级为实现标准 `TransportManager` 接口的 **`MultiDeviceTransportManager`**，任何上层组件（`Compose` / `DataOp`）无感复用 |
| `urma_proxy_transport_manager.{h,cpp}` (`-612` 行) | Proxy 侧代理类：连 Provider 控制面 TCP、拉取远端卡与 Key、再委托内部 `DeviceUrmaTransportManager` 建链 | 引入额外代理层，`DataOpDeviceURMA` 不得不 `dynamic_cast` 判断 `UsesProxy`，且 Proxy 建链逻辑与融合分叉 | **Proxy 直接复用融合的 `ComposeTransportManager` → `DeviceUrmaTransportManager`**，选卡直接调静态函数 `MultiDeviceTransportManager::ProjectPeerCard` |
| `hybm_conn_based_provider.cpp` (`-861` 行) | 独立模式下 Provider/Proxy 共享内存池创建、打开、大页/memfd 映射、同机映射管理 | 与 `hybm_host_shm_segment.cpp` 存在大量重复的 shm/hugetlbfs/memfd 映射代码，且把同一类 `HybmConnBasedSegment` 拆在两个 `.cpp` 里导致锁与校验不统一 | 通用建池/映射抽进 **`HostShmPool`（`hybm_host_shm_util.{h,cpp}`）** 供两段共用；段内逻辑收口进 **`hybm_conn_based_segment.cpp`** |
| `provider_urma_path_test.cpp` (`-317` 行) | 针对上述已删除私有代理/控制面类的单元测试 | 被测类已整体删除 | 由 `compose_transport_manager_test.cpp`、`device_urma_transport_manager_test.cpp`、`hybm_entity_default_test.cpp` 覆盖新复用路径 |

**一句话记住删减原因**：**删的不是功能，是“第二套平行烟囱”**。所有功能（多卡枚举、DVA 注册、选卡、同机 SHM、远端 URMA、Provider 间 G2G、安全退组）全部无损迁入了融合主路径。

---

## 3. 模块一：传输层复用与多卡装饰器

### 3.1 为什么要在 `TransportManager` 基类加 5 个能力接口？

文件：`src/hybm/csrc/transport/protocol/hybm_transport_manager.h`、`src/hybm/csrc/transport/common/hybm_transport_common.h`

以前上层为了区分“这是不是独立代理 / 多卡 Provider”，靠的是 **`dynamic_cast<UrmaProxyTransportManager>`**。删掉代理层后，必须把这些“身份判断”全部改写成**面向能力的虚函数**：

| 新增成员 / 接口 | 位置 | 为什么需要它（解决什么问题） | 默认实现 |
|---|---|---|---|
| `TransportOptions::standalone` | `hybm_transport_common.h` | 区分融合 vs 独立模式（端口公式、key 裁剪、端点唯一性检查） | `false` |
| `TransportOptions::allVisibleDevices` | `hybm_transport_common.h` | 告诉 `ComposeTransportManager`：URMA 下面装单卡 `DeviceUrma` 还是多卡 `MultiDevice` | `false` |
| `TransportMemoryRegion::deviceVa` | `hybm_transport_common.h` | 多卡 Provider 每张卡独立做 `HalHostRegister` 得到不同 DVA，需显式传给单卡注册 | `0` |
| `TransportPrivateData::phyDevId` | `hybm_transport_common.h` | 单卡 Proxy 上报自己物理卡号，供对称选卡优先配同 `phyId` | `0` |
| `CanConnectPeer(privateData)` | `hybm_transport_manager.h:L114` | 选卡时过滤掉本卡无法连通的对端端点（校验本地端点唯一匹配） | `return true` |
| `RetainsRegistration(addr)` | `hybm_transport_manager.h:L120` | 反注册失败时判断硬件是否仍引用该内存，替代旧的 `UsesProxy()` 粗暴判法 | `return false` |
| `SupportsHbmSwap()` | `hybm_transport_manager.h:L126` | 多卡 Provider 无单卡 HBM swap 语义，返回 `false` 让 `DataOpDeviceURMA` 跳过申请 | `return true` |
| `CurrentThreadPendingCount()` | `hybm_transport_manager.h:L131` | 替代 `CopyWithSwap` 里的 `dynamic_pointer_cast<UrmaProxyTransportManager>` | `return 0` |
| `GetConnectedMask(rankId)` | `hybm_transport_manager.h:L90` | 把 `GetConnectedProtocols(rankId)` 汇总成协议 bitmask，供 `Compose::GetLiveProtocols` 使用 | 汇总 vector |

---

### 3.2 `MultiDeviceTransportManager` 逐块代码精读（核心新增文件）

文件：`src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp`（823 行）

这是全 PR **唯一新增的核心类**，设计极其干净，用 **6 个关键片段**就能吃透它的全部 823 行。

#### 片段 1：`DeviceContext` RAII 守卫（`L34-L67`）
- **为什么要有它**：NPU 的 ACL 上下文（`aclrtContext`）和 HCOMM 当前设备状态是**线程局部**的。一个线程依次操作卡 0、卡 1、卡 2 时，每操作一张卡都必须：
  1. `SetCurrentContext(card.context)`；
  2. `DlHcommApi::RefreshCurrentDevice()`（刷新 HCOMM 内部缓存的当前设备，否则 HCOMM 会打到上一张卡！）。
- `DeviceContext` 构造时记住线程原本的 `previous_`，析构时自动切回 `previous_`，保证任何早退/异常分支都不会污染调用线程的 ACL 上下文。

#### 片段 2：多卡元数据编解码（`CARD_LIST` & `DecodeCards`，`L26-L117` / `L391-L465`）
- **设计巧思**：不改 SMEM 协议结构，直接把多张卡的信息编码进现有的 `TransportPrivateData::key.keys`（`std::vector<uint64_t>`）：
  ```text
  GetPrivateData() 线格式（多卡时）：
  [ CARD_LIST (0x4D46434152445301 = "MFCARDS\x01") ]
  [ Endpoint(card 0): phyId | words | nic[64] | ip[128] ] [ card0.key.keys (words 个 u64) ]
  [ Endpoint(card 1): phyId | words | nic[64] | ip[128] ] [ card1.key.keys (words 个 u64) ]
  ...

  QueryMemoryKey() 线格式（多卡时，长度前缀 TLV）：
  [ card0.WordCount ] [ card0.keys... ] [ card1.WordCount ] [ card1.keys... ] ...
  ```
- **防御性校验（`DecodeCards`, `L69-L117`）**：
  - 魔数不是 `CARD_LIST` → 当普通单卡直接 `cards.push_back(peer)` 返回 `true`（**天然兼容单卡 Proxy 和老对端**）；
  - 检查 `nic`/`ip` 末尾 `\0`、检查长度不越界、**强制校验 `desc.phyId > prev.phyId` 严格递增**（保证对端已排序，防止恶意或损坏数据破坏对称选卡）；
  - 解析 `peer.memKeys` 时允许某个 `key.keys.empty()` 跳过（`L98-L100`）——这是因为**阶段一实体入组时还没导入切片，或对端是零容量节点**！

#### 片段 3：`OpenDevice` & `CloseDevice`（`L134-L240`）
- `OpenDevice`：
  1. 重复打开守卫：`if (opened_ || !cards_.empty()) return BM_ERROR`；
  2. `GetDeviceCount(&count)` 枚举所有可见 NPU，构造 `single = options; single.allVisibleDevices = false` 逐卡 `OpenDevice`；
  3. 某张卡 `OpenDevice` 失败时记 WARN 并跳过（允许部分卡不可用）；但如果卡打开后查 `context`/`logicId` 失败，**立即逆序关闭已打开的所有卡并清空 `cards_`**（完整回滚，不泄漏设备句柄）；
  4. **核心关键行 `L187`**：`std::sort(cards_.begin(), cards_.end(), [](a, b){ return a.phyId < b.phyId; });` —— 所有对称选卡都建立在**按 `phyId` 严格升序**的不变式上！
  5. 析构函数（`L127`）在 `opened_` 时兜底调用 `CloseDevice()`。
- `CloseDevice`：
  - 逐卡切 `context` 调 `card.manager->CloseDevice()`，成功后才释放该卡上的 `Binding`（调 `HalHostUnregisterEx`）；
  - 若任意一张卡关闭失败，**不清空 `registrations_`/`cards_`**，直接返回 `BM_ERROR`，配合上层 `MemEntityDefault::RetainUnreleasedTransport` 保活内存，防止硬件仍在访问时发生 UAF。

#### 片段 4：多卡内存注册与失败回滚（`Binding` & `RegisterMemoryRegion`，`L242-L368`）
```cpp
// L319-L325: 什么时候需要调 HalHostRegister 拿 DVA？
bool mapHost = (mr.flags & REG_MR_FLAG_DRAM) && !mr.deviceVa;
const auto initedLogicId = static_cast<uint32_t>(HybmGetInitedLogicDeviceId());
if (mapHost && cards_.size() == 1 && cards_.front().logicId == initedLogicId) {
    auto dva = HybmVaManager::GetInstance().TransformVa(mr.addr, HVM_HVA, HVM_DVA);
    mapHost = dva == 0 || dva == HVM_INVALID_VA;
}
```
- **为什么要判断单卡已有 DVA？** 当 Provider 只有 1 张可见卡且正是初始化卡时，若段层已经通过 `HybmVaManager` 注册过 DVA，避免重复 `HalHostRegister`；多卡场景下每张卡都需要各自的 `HalHostRegister(..., card.logicId, &dva)`。
- **精细回滚（`L330-L344`）**：第 `i` 张卡失败时，调 `RollbackRegistrationLocked(i, mr.addr, entry)` 逆序释放 `[i, 0]` 的 URMA MR 和 HAL 映射；只有回滚全部成功才从 `registrations_` 擦除，如果连回滚都失败了，故意保留记录让 `RetainsRegistration(addr)` 返回 `true`，阻止上层误释放底层物理内存！
- **引用计数**：同一 `mr.addr` 重复注册（参数一致）只递增 `entry.references`；反注册时减到 0 才真正逐卡释放。

#### 片段 5：无握手对称选卡 `SelectMatchedCards` & `ProjectPeerCard`（`L477-L530`）

这是整份代码里**最值得给听众讲透的精华算法**，只有 40 行代码：

```cpp
// L498: 决定哪一端作为“主视角”来消歧
const bool localFirst = count == 1 || (remote.size() > 1 && localRank < rank);
size_t first = SIZE_MAX;
for (size_t i = 0; i < count; ++i) {
    for (size_t j = 0; j < remote.size(); ++j) {
        if (local[i].manager && !local[i].manager->CanConnectPeer(remote[j].privateData)) {
            continue;
        }
        if (local[i].phyId == remote[j].privateData.phyDevId) {
            common.emplace_back(i, j);
        }
        const auto primary = localFirst ? i : j;
        if (primary < first) { first = primary; fallback.clear(); }
        if (primary == first) { fallback.emplace_back(i, j); }
    }
}
const auto pair = common.empty() ? fallback[(localFirst ? localRank : rank) % fallback.size()]
                                 : common[(localRank + rank) % common.size()];
```

**怎么向听众一分钟证明它两端必然对称（无需握手）？**
- 前提：两端卡片均已按 `phyId` 升序排列，且 `CanConnectPeer` 在本端/对端判定对称。
- **情况 A：存在同 `phyId` 交集（`common` 非空）**
  - 交集里的卡对天然按 `phyId` 升序排列，A 看到的 `common` 和 B 看到的 `common` 是完全同序的一一对应（仅 `(i, j)` 互换为 `(j, i)`）；
  - 下标取 `(localRank + rank) % common.size()` —— **加法满足交换律**！所以两端一定命中同一对同 `phyId` 卡。
  - *算例*：Proxy(rank=3, `[phy2]`) ↔ Provider(rank=1, `[phy0..7]`)：`common = [(0, 2)]`，两端都选 `(Proxy phy2, Provider phy2)`。
  - *算例*：Provider A(rank=1, `[phy0..7]`) ↔ Provider B(rank=2, `[phy0..7]`)：`common` 有 8 对同卡，`(1 + 2) % 8 = 3`，两端都选 **phy3 ↔ phy3**（不同 rank 对还能自然负载均衡分散到不同卡上！）。
- **情况 B：无同 `phyId` 交集（`common` 为空，走 `fallback`）**
  - 谁的 `localFirst` 为 `true`？
    - 若一方 1 张卡、一方多张卡（如 Proxy `[phy2]` vs Provider `[phy4, phy5, phy6, phy7]`）：**单卡侧 `localFirst=true`**（`count == 1`），**多卡侧 `localFirst=false`**（`remote.size() == 1`）。于是两端都固定了单卡侧的 `index=0`，`fallback` 是单卡配多卡的全部卡（按 `phyId` 升序），下标取 `singleRank % fallback.size()` —— 两端一致，且不同单卡 Proxy 按自己 `rankId` 均匀打散到 Provider 的不同卡上！
    - 若双方都是多卡（如 Provider A rank=1 `[phy0,1]` vs Provider B rank=2 `[phy4,5]`）：`rank` 小的一侧 `localFirst=true`，`rank` 大的一侧 `localFirst=false`，两端都固定 `rank` 小侧的第 0 张卡，下标取 `min(rankA, rankB) % fallback.size()` —— 依然严格对称！
- **单卡 Proxy 怎么复用？** `ComposeTransportManager` 在单卡独立 URMA 时直接调静态方法 `MultiDeviceTransportManager::ProjectPeerCard` (`L477`)，传入 `local = {singlePhyId_, ...}`、`count = 1`，**和 Provider 跑的是字面意义上同一份函数**！

#### 片段 6：`PrepareRanks` 与无阻塞锁并发模型（`L532-L823`）
- **`PrepareRanks` (`L555`) 的两个细节**：
  1. **失败回滚（`L578`）**：按卡分组后逐卡调 `Prepare`/`UpdateRankOptions`。若第 `i` 张卡失败，`RollbackPreparedCardsLocked(groups, i)` 会精准算出 `[0, i)` 上**本次新增或迁入**的 rank（对比旧 `routes_`），只回滚新准备的，不动原本已建好链的老 rank。
  2. **换卡清理（`L584-L600`）**：如果某个 `rank` 更新后路由到了新卡 `newCardIdx`（与 `old = routes_[rank]` 不同），会自动在旧卡上 `RemoveRanks({rank})`，防止旧卡通道泄漏。
- **为什么 `Dispatch` / `RemoveRanks` / `SynchronizeRanks` / `TransferRemoteBatchAsync` 全部采用“两段式释锁”？**
  ```cpp
  // 以 RemoveRanks (L603-L642) 为例：
  // 第1步：shared_lock 下只做查表 + 拷贝 Card（含 TransManagerPtr），立刻释锁
  // 第2步：无锁状态下切 DeviceContext 调 card.manager->RemoveRanks({rank})（可能会阻塞等待在途排空！）
  // 第3步：unique_lock 下仅删除 routes_ 中仍指向原 cardIdx 的条目（防并发重连误删新路由！）
  ```
  - **如果不释锁会怎样？** 底层 `DeviceUrmaTransportManager::RemoveRanks` 内部会等在途 IO 结束；而在途线程如果要走 `Dispatch` 或 `Synchronize` 需要拿 `mutex_`，就会立刻与持 `unique_lock` 的 `RemoveRanks` **死锁**！
  - 第 3 步那个 `it->second == cardIdx` 校验也很精妙：避免释锁窗口期该 rank 重新 `Prepare` 路由到另一张卡后被误删。
- **`GetConnectedProtocols` (`L663`)**：查不到 `routes_` 时静默返回 `{}`（不再刷 ERROR 日志，因为上层定期探活未建链 rank 属于正常态）。

---

### 3.3 `DeviceUrmaTransportManager` 精简与收敛

文件：`src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp`

1. **删掉了哪些旧独立特化？为什么可以删？**
   - 删了 `passive_`、`WaitRankReady`、`OpenDeviceOnUserDevice`、`RegisterMappedHostMemory`、`Prepare(options, port)`。
   - 原因：以前 Provider 被动等 Proxy 经私有 TCP 发端口进来；现在两端都通过 SMEM 拿到对端信息并对称建链，不再需要“被动侧特化”。
2. **`BuildPeerChannelDesc` (`L2011-L2031`)**：
   ```cpp
   const bool client = rankId_ > peerRank;
   desc.role = client ? HCOMM_SOCKET_ROLE_CLIENT : HCOMM_SOCKET_ROLE_SERVER;
   desc.port = static_cast<uint16_t>(
       standalone_ ? STANDALONE_PORT_BASE + std::min(rankId_, peerRank) : peer.listenPort);
   ```
   - 融合模式：原样使用 `peer.listenPort`（与 `master` 100% 一致）；
   - 独立模式：`rankId` 大的做 Client，小的做 Server，端口用 `60001 + min(rankId_, peerRank)`（注：多 Provider 同机场景需 A5 硬件实测确认，见第 9 章）。
3. **`ConnectRank(uint32_t rankId)` (`L2074-L2096`)**：
   - 改造前（旧独立路径或全量等待）容易阻塞在不相关 rank 上；现在**只收集目标 `rankId` 自己的 `channels` 交给 `WaitForChannelsReady`**，融合和独立语义完全统一。
4. **`CreatePeerChannelsLocked` (`L2038-L2043`) + `CanConnectPeer` (`L812`)**：
   - 独立模式多本地端点场景下，强制要求 `peer.endpoint.localId` 能在 `localIds_` 中唯一匹配，匹配不到返回 `BM_INVALID_PARAM` / `false`；配套 `urma_topo_manager.cpp` 恢复了 EID 查询失败即刻返回（`4c7edf6e`）。
5. **`QueryMemoryKey` (`L1656`) & `RetainsRegistration` (`L1650`)**：
   - `standalone_` 下把 `key.keys` 裁剪为实际有效字节数（否则多卡拼接 8 份固定最大数组会撑爆包长）；
   - `RetainsRegistration(addr)` 直接查询 `mrs_` 中是否仍留存该 `addr`。

---

### 3.4 `ComposeTransportManager` 装配与批提交 Bug 修复

文件：`src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp`

1. **按 `allVisibleDevices` 装配（`OpenTransport`, `L154-L161` / `L205-L208`）**：
   - `allVisibleDevices == true` → 建 `MultiDeviceTransportManager`；
   - `allVisibleDevices == false` → 建单卡 `DeviceUrmaTransportManager`，若 `standalone` 则缓存 `singlePhyId_`。
   - 单卡 Proxy 在 `GetPrivateData()` (`L941`) 会把 `singlePhyId_` 填进 `data.phyDevId`，在 `GetTransportPrepareOptions()` 里调 `MultiDeviceTransportManager::ProjectPeerCard` 从多卡 Provider 的 `CARD_LIST` 中筛出匹配卡。
2. **`CloseDevice()` 异常保活（`L282-L290`）**：
   - 独立模式下如果底层 `CloseDevice` 返回错误，**直接返回错误而不清空 `transports_`/`mrs_`**，把清理决策交给上层 `MemEntityDefault::RetainUnreleasedTransport`；成功时才清空 `singlePhyId_` 和 `mrs_`。
3. **`mrs_` 引用计数统一加锁（`L300-L350`）**：
   - 整个 `RegisterMemoryRegion` 纳入 `mrsMutex_` 保护，并引入 `references` 引用计数，避免重复注册/反注册把共享内存段还在用的 MR 提前摘掉。
4. **`GetLiveProtocols` (`L573`)**：改为 `manager->GetConnectedMask(rankId) & candidates`，替代旧硬编码。
5. **`TransportBatch::Submit` (`L795`) 修复了一个隐蔽 bug**：
   - 合并多个传输返回的 `unregisteredGroups` 时，改为把 `indices` **append 拼接**，而不是 `std::map::merge`（`std::map::merge` 遇到相同的 `{srcRank, dstRank}` key 时会**直接丢弃后者的索引列表**！）。

---

### 3.5 `HybmStreamManager` 多卡线程流隔离

文件：`src/hybm/csrc/ts_engine/hybm_stream_manager.cpp`（`L88-L198`）

**为什么一定要改这个看似不起眼的文件？**
- 在 `master` 中，`GetThreadAclStream()` 写成 `static thread_local void *stream_ = nullptr;` —— 隐含假设是**“一个线程永远只操作一张 NPU 卡”**。
- 引入 `MultiDeviceTransportManager` 后，Provider 的同一个业务线程可能先向卡 0 发拷贝、再向卡 3 发拷贝。如果共用一条绑定在卡 0 的 stream，打到卡 3 会直接 ACL 报错或挂死！
- **改动拆解（只有 ~40 行，但每一行都有坑点）**：
  1. `GetThreadAclStream(uint32_t devId)` 线程局部缓存改为 `static thread_local std::unordered_map<uint32_t, AclrtStream> streams;`（按 `devId` 隔离；默认 `UINT32_MAX` 时自动取 `HybmGetInitedLogicDeviceId()`，**向后兼容所有老调用点**）；
  2. `AclrtStream` 创建时保存 `entry.context_`（`GetCurrentContext`），析构时先检查当前线程 context 是否等于 `context_`，不等则临时切回 `context_` 再 `DestroyStream`，销毁完再切回 `previous`——避免线程退出时在错误卡上下文里 destroy stream 崩溃；
  3. 显式 `= delete` 拷贝和移动构造（防止 `unordered_map` 误拷贝引发 double-destroy）；
  4. 全局故障中止登记表 `g_threadAclStreams` 从 `unordered_map<tid, stream>` 改为 `unordered_multimap<tid, stream>`，因为一个线程现在可能同时拥有多张卡的多条 stream，故障线程 `AbortAllThreadAclStreams()` 必须能全部中止到。

---

## 4. 模块二：实体编排与数据面

### 4.1 `MemEntityDefault` 装配矩阵与建池

文件：`src/hybm/csrc/entity/hybm_entity_default.cpp`

看 `InitTransManager` (`L1764-L1815`) 和 `InitDataOperator` (`L1817-L1850`)，用一张表记住全部 4 种部署形态：

| 形态 | `InitTransManager` 决策 | `InitDataOperator` 决策 | `AllocLocalMemory` 是否向 transport 注册 |
|---|---|---|---|
| **融合部署** | `ComposeTransportManager` (`standalone=false`) | 正常 `HostComposeDataOp` | 是 |
| **独立 URMA Proxy** | `ComposeTransportManager` (`standalone=true, allVisibleDevices=false`) | `HostComposeDataOp` + **A5 开启 `localShmUrmaEnabled_`** | 是 |
| **独立 URMA Provider** | `ComposeTransportManager` (`standalone=true, allVisibleDevices=true`) | **`HostComposeDataOp`**（G2G 迁移直接复用，删掉旧 `providerPeerClient_`！） | **是**（注册到多卡） |
| **独立 RDMA Proxy/Provider** | Provider 走 `InitProviderService`；Proxy 走 `options.isProxy=true` | Provider 跳过（`providerServer_ != nullptr`）；Proxy 走原路径 | Provider 跳过（`standaloneDeviceRdma`） |

**注意一个小细节（`d3884453` 修复的顺序坑）**：
`localShmUrmaEnabled_` 不能去查还没完全建好的 `dramSegment_`，而是直接用 `ResolveHostComboRole(options_.clusterRole, options_.hostVASpace) == HYBM_CLUSTER_ROLE_PROXY` 结合 `ASCEND_950` 芯片判断，保证 A5 Proxy 本机 URMA 开关在真实初始化顺序下准确开启。

### 4.2 `ImportForTransport(bool includeMemoryKeys)` 两阶段合流

文件：`src/hybm/csrc/entity/hybm_entity_default.cpp` (`L1578-L1628`)

- **以前的问题**：`ImportEntityExchangeInfo` 和 `ImportSliceExchangeInfo` 各写了一大段拼装 `HybmTransPrepareOptions` 调 `Prepare`/`UpdateRankOptions` 的重复逻辑，维护时经常漏改一边。
- **现在的做法**：统一收口到一个函数 `ImportForTransport(bool includeMemoryKeys)`：
  - `ImportEntityExchangeInfo` 传 `false`：只带 `nic` + `privateData`（含多卡 `CARD_LIST`），跑完即建立路由和通道（此时允许无切片，完美支持零容量对端）；
  - `ImportSliceExchangeInfo` 传 `true`：额外把 `importedMemories_[rank]` 塞进 `peer.memKeys` 调 `UpdateRankOptions`，并且**只在独立 RDMA Proxy 时**保留 `peer.isProvider` + `providerControlUrl` 兼容分支（`L1587-L1603`）。
- 同步在 `ReadEntityExportInfo` / `ReadSliceTransportKey` 放开了旧的 `MAX_TRANSPORT_KEY_WORDS` 上限，否则 8 卡 Provider 打包后的 `CARD_LIST` / 多卡 key 会被截断报错。

### 4.3 为什么删掉了 `LocateAddrAndRank`？（重点必讲！）

这是你最开始第一个提出的问题，也是审代码时别人最容易问的问题。看 **Before vs After** 对比一眼秒懂：

- **Before（`master`）**：
  - `CopyData`（单笔）走 `LocateAddrAndRank` + `IsLocalCopyAddress`；
  - `BatchCopyData`（批量）在独立模式走 `BuildHostComboCopyGroupMaps`，在融合模式走 `BuildP2pCopyGroupMaps`（又调回 `LocateAddrAndRank`）；
  - 结果：**单笔和批量在独立模式下各写了一套地址判定逻辑！** 不仅代码重复，还导致语义不一致（比如独立模式下地址落进 rank 窗口的空洞 `UNKNOWN` 时，单笔和批量表现不统一，甚至可能漏拦非法 GVA）。
- **After（PR #1949）**：职责彻底拆干净成两条清晰路径：
  1. **融合路径（`!GetPoolSegment()`）**：只需极简的 **`ResolveCopyRank(addr)`**（`L1630`，只有 9 行：查 `hbmSegment_->FindRemoteRankByVa` 或 `dramSegment_->FindRemoteRankByVa`，找不到就返回 `options_.rankId`）。单笔和批量都调它，零历史包袱。
  2. **独立路径（`auto conn = GetPoolSegment()`）**：**单笔 `CopyData` (`L1200-L1222`) 和批量 `BatchCopyData` (`L1260-L1281`) 共用同一套分类器 `ClassifyCopyAddress`（`hybm_copy_group_classifier.cpp:L43`）**：
     - 第一步：由 `HybmConnBasedSegment` 查出 `AddressInfo{scope, rank}`；
     - 第二步：**统一快速失败**——只要 `src` 或 `dst` 是 `AddressScope::UNKNOWN`，单笔和批量都立刻返回 `BM_GVA_NOT_FOUND`；
     - 第三步：按 `ClassifyCopyAddress` 真值表算出 `(rank, isLocal)`：

| 地址情况 | `dram.scope` | `isHbmHit` | 产出的 `rank` | 产出的 `isLocal` | 路由去向 |
|---|---|---|---|---|---|
| 本机用户 Host 内存 | `LOCAL_HOST` | `false` | `selfRank` | `true` | 本机 |
| 本机 HBM（GVA 窗口内） | `LOCAL_HOST` | `true` | HBM 所属 rank | `false` | 远端 / HBM |
| 同机 Provider 共享池有效切片 | `LOCAL_PROVIDER_SHM` | `false` | **`selfRank`**（强制归本机） | **`true`** | 本机 SHM / A5 本机 URMA |
| 远端 Provider 共享池 | `REMOTE_PROVIDER` | `false` | `dram.rank` | `false` | 跨机 URMA (`remoteGroupMap`) |
| 落在某 rank 窗口但不在合法切片内 | `UNKNOWN` | — | — | — | **直接拦截返回 `BM_GVA_NOT_FOUND`** |

- **`GvaWindowResolver` 小优化（`hybm_copy_group_classifier.cpp:L18-L41`）**：缓存上次命中的 `(lastRank_, lastWindowBase_)`，批量拷贝连续 KV-Cache 地址时跳过除法计算。

### 4.4 `DataOpDeviceURMA` 去代理耦合与资源释放

文件：`src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp`

看完整的 diff，一共就 3 处极干净的改动，彻底删掉了 `#include "urma_proxy_transport_manager.h"` 和 `UsesProxy()`：
1. **`Initialize()` (`L59`)**：
   `if (urmaSwapSpaceSize_ == 0 || (transportManager_ != nullptr && !transportManager_->SupportsHbmSwap()))` → 多卡 Provider 返回 `false`，直接跳过 HBM swap 内存申请。
2. **`FreeSwapMemory()` (`L133-L154`)**：
   ```cpp
   const auto ret = transportManager_->UnregisterMemoryRegion(addr);
   if (ret != 0) {
       BM_LOG_ERROR(...);
       if (transportManager_->RetainsRegistration(addr)) {
           return; // 仅当底层硬件仍强引用该地址时跳过 Free，防止 UAF！
       }
   }
   VendorApi::Api()->Free(urmaSwapBaseAddr_);
   ```
   - 以前用 `if (UsesProxy(transportManager_)) return;` 太粗暴（不管是不是真的还注册着，只要是 Proxy 失败就永久泄漏）；现在精准问底层 `RetainsRegistration(addr)`。
3. **`CopyWithSwap()` (`L794-L804`)**：
   删掉 `dynamic_pointer_cast<UrmaProxyTransportManager>`，直接用基类 `transportManager_->CurrentThreadPendingCount()` 判断本次失败提交是否已产生在途 pending 任务，若是则 `block.Reset()` 保活 swap block 避免踩踏。

### 4.5 退组清理与 `ReleaseResources` 异常保活

文件：`src/hybm/csrc/entity/hybm_entity_default.cpp` (`L1058-L1185`, `L1993-L2047`)

- `UnmapRank` / `RemoveImported` 抽出共用 **`EraseImportedRankInfo`**，统一擦除 `importedRanks_` 和 `importedMemories_`；
- **`ReleaseResources()` (`L2011-L2023`) 保护机制**：
  - 独立部署下若 `transportManager_->CloseDevice()` 失败（底层仍有在途硬件访问没排空），调用 `RetainUnreleasedTransport(...)` 把 `dramSegment_`、`transportManager_`、`dataOperator_`、`hbmSegment_`、`managedAllocations_` 全部 move 进静态托管容器保活，**宁可延迟释放也不允许野指针 UAF 导致 NPU/OS 崩溃**。

---

## 5. 模块三：内存段与共享内存池复用

### 5.1 为什么要抽 `HostShmPool`？

文件：`src/hybm/csrc/common/hybm_host_shm_util.{h,cpp}`

- 改造前，`HybmHostShmSegment`（融合/主机 SHM 段）和 `hybm_conn_based_provider.cpp`（独立 Provider/Proxy 段）各自维护一套 `/dev/hugepages` 文件创建、加锁、`memfd_create`、`MAP_FIXED` 映射、NUMA `MPOL_INTERLEAVE` 绑定以及对端文件重试打开逻辑。
- 改造后抽出 **`HostShmPool`** 7 个无状态工具函数，两类段共同复用：
  - `Directory(bool huge)` (`L150`)：返回大页目录或普通 shm 目录；
  - `MemfdPath(int pid, int fd)` (`L155`)：拼 `/proc/<pid>/fd/<fd>`；
  - `OpenPeer(path, rank)` (`L160`)：带重试等待地打开同机对端共享文件（重试常量提至文件顶部）；
  - `CreateFile(path, allowMissing)` (`L177`)：创建文件并分开校验加锁与清理失败（`e800b0fe`）；
  - `MapFile(...)` (`L216`) / `TryMapMemfd(...)` (`L238`) / `Map(...)` (`L261`)：固定地址映射 + 可选 NUMA 交错。
- **`HybmHostShmSegment` 兼容性守住两点**：保留融合部署原有的 **1 GiB 大页分配策略**（`b7238425`）以及**多 BM Entry 的共享内存文件名隔离**（`29f648f1`）。

### 5.2 `HybmConnBasedSegment` 合并后的 5 个关键加固点

文件：`src/hybm/csrc/mm/hybm_conn_based_segment.cpp`

把原 `hybm_conn_based_provider.cpp` 并进来之后，顺带修复了 5 个并发与安全隐患：

1. **锁外预打开 + 锁内校验（性能/防阻塞关键点）**：
   - `Import()` (`L369-L377`) 在加 `unique_lock(mutex_)` **之前**调用 **`PreOpenLocalProviderShm(infos, preopened)` (`L1080`)**。
   - *为什么必须放锁外？* 同机 Provider 文件就绪等待最长可能达 100s，如果持着写锁 `mutex_` 等文件，数据面线程的 `GetAddressInfo`（需要拿 `shared_lock(mutex_)`）会被全部卡死！
   - `ProviderShmFile` 用 RAII 析构自动 `close(fd)`，任何提前返回分支都不会泄漏 fd；且把 `useHugetlbfs` 先暂存在 `ProviderShmFile` 里，**进入锁内确认映射成功后再提交到成员变量 `useHugetlbfs_`**（无数据竞争）。
2. **复用同机映射前的 `dev + ino + mapSize` 身份校验（`VerifyMappedProviderShm`, `L1154`）**：
   - Provider 重启后可能复用同一个文件路径或 `/proc/pid/fd`，导致 Proxy 手里的旧 `mmap` 仍指着已删除的旧 inode！
   - 锁内直接复用 `preopened`（不再 sleep 重试），比对 `file.dev == providerShmDev_ && file.ino == providerShmIno_ && file.mapSize == localShmSize_`，一旦不一致拒绝复用旧映射，强制先 `TeardownLocalProviderShm()` 再重新 `mmap`。
3. **同机 Provider 切换/重连先拆再映（`ImportHostProvider`, `L1122-L1142`）**：
   - 替换旧同机映射时，先 `TeardownLocalProviderShm()`（解注册 HAL + 恢复 `PROT_NONE` 预留区 + 关旧 fd），并同步擦除旧 rank 在 `HybmVaManager` 和 `mappedGvaMem_` 中的记录，再映射新池并刷新 `importedProviders_[rank]`。
4. **`PROVIDER` 与 `PROXY` 双角色 `validGva` 严格边界校验（`Import`, `L383-L397`）**：
   ```cpp
   const bool validGva = clusterRole_ == HYBM_CLUSTER_ROLE_PROVIDER
                             ? info.gva == windowBase
                             : (info.gva >= windowBase && info.gva - windowBase <= options_.maxSize &&
                                info.size <= options_.maxSize - (info.gva - windowBase));
   ```
   - Provider 要求对端池从 `windowBase` 对齐；Proxy 允许带非零切片 `offset`，但严防无符号减法下溢和越界溢出。
5. **`allocatedSize_` 并发保护与有效切片区间（`LocalSliceRangeLocked`, `L1262`）**：
   - `allocatedSize_` 全程在 `mutex_` 保护下于 `AllocLocalMemory` 递增、于 `ReleaseSliceMemory` (`L767`) 扣减；
   - `LocalSliceRangeLocked()` 对 Proxy 直接返回 `importedProviders_[localProviderRank_]` 的 `{gva, size}`（正确处理非零 offset 切片），配合 `ClassifyGvaLocked` (`L1275`) 把本机合法访问严格限制在已分配切片范围内，越界一律判 `AddressScope::UNKNOWN`。

---

## 6. 模块四：SMEM Config Store 通用优雅退组

文件：`src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp`、`smem_tcp_config_store_server.cpp`

### 6.1 为什么要大改退组机制，却坚持“零协议变更”？

- **痛点**：删掉 `UrmaProviderControlServer` 后，Provider 退组时直接走 SMEM `ControlLeave`。如果 SMEM 像以前一样立刻给 Provider 回复 `SUCCESS`，Provider 就会立刻 `CloseDevice` 并释放共享内存池——而此时远端 Proxy 还没收到 `REMOVE`、还在往这张卡打 URMA 读写，轻则业务报错，重则硬件踩踏。
- **为什么不加 `SMEM_RANK_PROTOCOL_STANDALONE_URMA` 字段？**
  - “Provider 退组前等所有已连对端拆链排空”是 **所有独立部署 Provider 的共性诉求（URMA 和未来的 RDMA 都需要）**，不应耦合具体传输协议！
  - 因此 `smem_group_manager_def.h`、`smem_message_packer.cpp`、`smem_bm_entry.cpp` 相对 `master` **零 diff**，完全用现有 `SMEM_GROUP_RANK_ROLE_PROVIDER` 角色驱动。

### 6.2 串读 `PendingLeave` 的 6 个核心钩子

打开 `smem_group_manager_server.cpp`，按执行时间顺序只需要看 6 处：

1. **触发排空（`Checkout`, `L436-L455`）**：
   - 条件：`const bool drain = reqId != 0 && rankRole_[rankId] == SMEM_GROUP_RANK_ROLE_PROVIDER;`（`reqId == 0` 属于断链被动清理，无需回复）；
   - 先做 `ClearPeerFromPendingLeavesLocked(rankId)`（如果自己正在卡住别的退组 Provider，立刻放行对方）；
   - 若 `drain && !connectedPeers.empty()`，登记 `pendingLeaves_[rankId]`（`deadline = now + 5s`，所有 `peer` 初始 `reqId = 0`）并入队 `SendOp::REMOVE`。
2. **挂起回包（`HandleControlLeave` → `ReplyAfterRemoval`, `L460-L470`）**：
   - `smem_tcp_config_store_server.cpp:L2027` 不再直接调 `ReplyWithMessage`，而是把回包 lambda 交给 `ReplyAfterRemoval(rankId, callback)`：
     - 如果不在 `pendingLeaves_`（比如融合节点、Proxy、或没有已连对端），**释锁立刻执行回调**，零延迟；
     - 如果在 `pendingLeaves_`，把回调存起来，等排空完成再发回包。
3. **绑定 `reqId` 防陈旧 ACK（`SendBatchAddRemove`, `L1200-L1226`）**：
   - 发送 `REMOVE` 批次时，把本次生成的 `reqId` 写进 `leave->second.peers[srcRank] = reqId`；
   - **关键容错**：如果 `packed.empty()` 或 `sender_(srcRank, packed) != 0`（发包直接失败），**立刻从 `pendingLeaves_` 摘除该 `srcRank`**，若因此清空则唤醒 `driverCond_`——绝不等一个根本没发出去的包！
4. **收到 ACK / 对端断链 / 5 秒超时（3 条解除路径）**：
   - **`OnControlAck` (`L1054-L1067`)**：收到 `CONTROL_REMOVE_FROM_WHITELIST_ACK` 时，严格校验 `requestId != 0 && it->second == requestId` 后才 `erase(senderRankId)`，防止旧请求的乱序 ACK 提前放行；
   - **`OnLinkBroken` (`L1134`)**：对端意外断链时调用 `ClearPeerFromPendingLeavesLocked(rankId)`，防止死对端卡死退组；
   - **`DrivePendingTransitions` (`L911-L930`)**：当 `leave.peers.empty() || now >= leave.deadline` 时移出 `pendingLeaves_`，在**锁外**执行存好的 `reply()` 回调。
5. **排空期防重入（3 处守卫）**：
   - `AdmitJoinLocked` (`L207`)、`MarkRankReconnected` (`L349`)、`ApplyLinkStateReportLocked` (`L614`) 均判断 `pendingLeaves_.count(rankId)`，排空未结束前一律拒绝同 rank 重入、重连或覆盖链路状态。
6. **停机防 UAF（`Stop` `L1476` + `AccStoreServer::Shutdown` `L203`）**：
   - `AccStoreServer::Shutdown` 改为**先停 `groupManager_`（join 后台驱动线程并清空 `pendingLeaves_`），再销毁 `accTcpServer_`**，防止驱动线程在停机瞬间执行 `ReplyWithMessage` 调到已销毁的 TCP Server。

---

## 7. 如何给别人串讲？（30 分钟讲稿与 IDE 打开顺序）

如果你要给团队做 30 分钟代码串讲，建议**不要按 `git diff` 字母顺序讲**（会直接把听众讲晕），按下面 **5 幕节奏** 走，听众能从头跟到尾：

### 第 1 幕：定调子 & 抛架构对比图（5 分钟）
- **开场白**：“这个 PR 看着改了 47 个文件，但其实就干了一件事——**删掉独立 URMA 自己另起炉灶的 2900 行控制面和代理层，让它复用融合部署的路径**，整体净删 900 行，RDMA 独立部署保持不动。”
- **展示**：本文 [1.2 架构前后对比图](#12-改造前后架构对比) + [第 2 章删除去向总表](#2-为什么删被删除的-10-个文件去哪了)。
- **抛钩子引起兴趣**：“听完你脑子里一定会有 3 个问题：① 删了私有控制面，两端不握手怎么选出同一对卡？② 多卡 Provider 怎么无感塞进融合架构？③ Provider 退组时怎么防 Proxy 还在打流量？下面我们沿着代码逐个拆解。”

### 第 2 幕：核心创新点 —— `MultiDeviceTransportManager`（10 分钟）
- **IDE 打开顺序**：
  1. `hybm_transport_manager.h` (`L114-L135`) → 1 分钟讲清为什么用 5 个能力虚函数干掉 `dynamic_cast`；
  2. `multi_device_transport_manager.cpp`：
     - `L134` `OpenDevice`（扫一眼“枚举 + 按 `phyId` 排序 + 失败回滚”）；
     - `L391` `GetPrivateData`（讲 `CARD_LIST` 打包进现有 `TransportPrivateData`）；
     - **`L489` `SelectMatchedCards`**（**全场最重点，拿 1v8 和 8v8 两个例子手算一遍，证明无需握手**）；
     - **`L603` `RemoveRanks` & `L644` `Dispatch`**（讲为什么必须“短持锁查表 → 释锁 → 调底层”防排空死锁）；
  3. `hybm_stream_manager.cpp` (`L130`) → 1 分钟顺带提一句“多卡后同线程会跨卡发流，所以把线程流从单 stream 改成了 `devId -> AclrtStream` map”。

### 第 3 幕：单卡收敛 & 实体合流（6 分钟）
- **IDE 打开顺序**：
  1. `compose_transport_manager.cpp` (`L154`, `L205`, `L795`) → 讲 `allVisibleDevices` 分叉、单卡 Proxy 如何调用同一个 `ProjectPeerCard`，顺便亮一下修掉的 `map::merge` 丢索引 bug；
  2. `device_urma_transport_manager.cpp` (`L2011`, `L2074`) → 讲对称 `rankId_ > peerRank` 与端口公式、`ConnectRank` 只等目标 rank；
  3. `hybm_entity_default.cpp` (`L1764`, `L1578`, `L1188`) + `hybm_copy_group_classifier.cpp` (`L43`) → 用装配表讲清融合/独立 URMA/独立 RDMA 边界，讲清 `ImportForTransport(bool)` 两阶段合流，**顺势回答“为什么删 `LocateAddrAndRank`”**；
  4. `hybm_data_op_device_urma.cpp` (`L59`, `L133`, `L797`) → 展示删掉 `UsesProxy()` 后有多清爽。

### 第 4 幕：共享内存池复用 & 并发加固（4 分钟）
- **IDE 打开顺序**：
  1. `hybm_host_shm_util.cpp` (`L150-L261`) → 讲 `HostShmPool` 被 `HybmHostShmSegment` 和 `HybmConnBasedSegment` 共用；
  2. `hybm_conn_based_segment.cpp` (`L370`, `L1080`, `L1154`) → 重点只讲两个亮点：**锁外 `PreOpenLocalProviderShm` 防卡死数据面** + **锁内 `dev/ino/size` 校验防重连读到旧 inode**。

### 第 5 幕：SMEM 通用优雅退组 & 未来演进（5 分钟）
- **IDE 打开顺序**：
  1. `smem_group_manager_server.cpp` (`L436`, `L460`, `L1054`, `L1200`) + `smem_tcp_config_store_server.cpp` (`L200`, `L2027`)；
  2. 配合 [1.5 退组排空时序图](#15-流程三provider-优雅退组排空时序图) 讲清：零协议字段变更、按 `PROVIDER` 触发、4 条解除路径（ACK/断链/发失败/5s 超时）、先停 `groupManager_` 再停 TCP Server；
  3. **收尾升华**：“这套底座（`HostShmPool` + `HybmCopyGroupClassifier` + `ImportForTransport` + `MultiDeviceTransportManager` + SMEM 通用 `PendingLeave`）全部与协议解耦，下一步收敛独立 RDMA 时可以直接复用。”

---

## 8. 听众高频追问 Q&A 弹药库

1. **Q：你们把 `LocateAddrAndRank` 删了，融合部署的性能和行为受影响吗？**
   - **A**：完全无回退，反而更轻量。融合路径直接走 9 行的 `ResolveCopyRank`（只做 GVA 窗口查 rank），不再背独立模式的分支判断；独立模式则让单笔和批量共用 `ClassifyCopyAddress`，同时堵住了批量拷贝漏拦 `UNKNOWN` 地址的漏洞。
2. **Q：多卡 Provider 打包 `CARD_LIST` 放进 `TransportPrivateData`，不会超长吗？**
   - **A**：一方面 `DeviceUrmaTransportManager::QueryMemoryKey` 在 `standalone_` 下已裁剪为实际有效字节数（不按最大数组填充），另一方面 `MemEntityDefault::ReadEntityExportInfo` 和 `ReadSliceTransportKey` 已放开旧的 `MAX_TRANSPORT_KEY_WORDS` 固定上限。
3. **Q：如果 Provider 挂了某张卡，或者两台机卡数不一致，对称选卡会选歪吗？**
   - **A**：不会。只要 `OpenDevice` 完成后双方各自把存活卡按 `phyId` 升序打包发给 SMEM，两端收到的 `(localCards, peerCards)` 集合完全互为镜像，无论 1v8、4v8、还是无同 `phyId` 交集，`SelectMatchedCards` 在数学上保证选出同一对卡；如果热更新导致某 rank 换卡，`PrepareRanks` 还会自动在旧卡上 `RemoveRanks` 清理陈旧通道。
4. **Q：为什么要把 `PreOpenLocalProviderShm` 放到锁外？如果锁外打开了，但锁内发现用不上怎么办？**
   - **A**：锁外打开是因为同机 Provider 池就绪重试最长可能达 100s，持写锁会阻塞所有数据面线程的 `GetAddressInfo`；放锁外后用 `ProviderShmFile` RAII 托管 `fd`，一旦被消费就 `std::exchange(file.fd, -1)` 移交所有权，任何未消费或提前返回路径都会在析构时自动 `close(fd)`，零 fd 泄漏。
5. **Q：如果 `MultiDeviceTransportManager::CloseDevice` 或 `DataOpDeviceURMA::FreeSwapMemory` 反注册失败，不会内存泄漏吗？**
   - **A**：这是有意为之的安全权衡（Fail-Safe）。当 NPU/URMA 硬件驱动返回反注册失败且 `RetainsRegistration(addr)` 为真时，说明硬件可能仍在 DMA 访问这片物理页——此时如果强行 `Free` 归还给 OS/allocator，必然引发静默内存踩踏或整机挂死。所以选择用 `RetainUnreleasedTransport` / 跳过 `Free` 保活，等待进程退出回收；而正常成功或未注册场景下会干净释放。
6. **Q：SMEM `PendingLeave` 等 5 秒会不会拖慢正常退组？**
   - **A**：不会。正常场景下对端 Proxy 拆完通道立刻回 `CONTROL_REMOVE_FROM_WHITELIST_ACK`，`OnControlAck` 看到 `peers` 清空立即 `driverCond_.notify_one()` 毫秒级唤醒回复；5 秒只是兜底上限，防止极端网络黑洞把退组永久挂死。
7. **Q：为什么 `SendBatchAddRemove` 发送失败也要清理 `pendingLeaves_`？**
   - **A**：如果发给某个 peer 的 `REMOVE` 包本身就发送失败（比如连接刚半开），这个 peer 永远不可能回 ACK。如果不立刻把它从 `peers` 剔除，退组 Provider 就被迫干等 5 秒超时。
8. **Q：独立 RDMA 为什么没在这个 PR 里一起合？**
   - **A**：控制单 PR 爆炸半径，先拿 URMA 跑通并验证整套融合复用底座，RDMA 保持现有 `InitProviderService` / `isProxy` 路径零回归；但所有公共基础设施（共享池、拷贝分类、SMEM 退组排空、多卡装饰器模式）都已按协议无关设计，后续接 RDMA 只需做传输适配。

---

## 9. 全量 47 文件速查索引 & 上库前验证清单

### 9.1 源码改动总表（38 文件：增 2 / 删 9 / 改 27）

| 模块 | 状态 | 文件路径 | 核心变更速记 |
|---|---|---|---|
| **Transport 公共** | M | `src/hybm/csrc/transport/protocol/hybm_transport_manager.h` | 5 个能力虚接口 + `GetConnectedMask` |
| | M | `src/hybm/csrc/transport/common/hybm_transport_common.h` | `standalone` / `allVisibleDevices` / `deviceVa` / `phyDevId` |
| | M | `src/hybm/csrc/transport/common/device_kernel_helper.h` | 多卡/独立设备辅助适配 |
| | M | `src/hybm/csrc/transport/common/provider_device_context.h` | 供多卡复用的设备上下文工具 |
| **Transport 多卡/组合** | **A** | `src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.{h,cpp}` | 多卡装饰器核心实现（823 行） |
| | M | `src/hybm/csrc/transport/protocol/compose/compose_transport_manager.{h,cpp}` | 装配多卡、单卡 `ProjectPeerCard`、`mrs_` 引用计数、`TransportBatch::Submit` 修复 |
| **Transport URMA** | M | `src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.{h,cpp}` | 去 `passive_`/`WaitRankReady`；对称角色与端口；按 rank `ConnectRank`；key 裁剪；`CanConnectPeer`/`RetainsRegistration` |
| | M | `src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.{h,cpp}` | EID 查询失败即刻返回 + 本地端点唯一性 |
| | **D** | `src/hybm/csrc/transport/protocol/device/urma/urma_provider_{control_server,device,protocol}.{h,cpp}` | 删除旧私有控制面与设备封装（6 文件） |
| | **D** | `src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.{h,cpp}` | 删除旧 Proxy 代理类（2 文件） |
| **TS Engine** | M | `src/hybm/csrc/ts_engine/hybm_stream_manager.{h,cpp}` | 按 `devId` 隔离线程 ACL 流、析构切回 `context_`、全局表 `unordered_multimap` |
| **Entity & DataOp** | M | `src/hybm/csrc/entity/hybm_entity_default.{h,cpp}` | 装配矩阵、`ImportForTransport(bool)`、删 `LocateAddrAndRank`、退组清理与保活 |
| | M | `src/hybm/csrc/entity/hybm_copy_group_classifier.{h,cpp}` | 单/批量共用 `ClassifyCopyAddress`、`UNKNOWN` 返 `BM_GVA_NOT_FOUND` |
| | M | `src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp` | 去 `UsesProxy`、用 `SupportsHbmSwap`/`RetainsRegistration`/`CurrentThreadPendingCount` |
| **Common & MM** | M | `src/hybm/csrc/common/hybm_host_shm_util.{h,cpp}` | 抽离公共 `HostShmPool`（7 个工具函数） |
| | M | `src/hybm/csrc/mm/hybm_host_shm_segment.{h,cpp}` | 复用 `HostShmPool`，保留融合 1 GiB 大页与多 BM Entry 命名 |
| | M | `src/hybm/csrc/mm/hybm_conn_based_segment.{h,cpp}` | 合并旧 provider 段、锁外预打开/锁内校验、双角色边界校验、`allocatedSize_` 加锁 |
| | **D** | `src/hybm/csrc/mm/hybm_conn_based_provider.cpp` | 并入 `hybm_conn_based_segment.cpp` + `hybm_host_shm_util.cpp` |
| **SMEM Store** | M | `src/smem/csrc/config_store/tcp_store/smem_group_manager_server.{h,cpp}` | 按 `PROVIDER` 触发通用 `PendingLeave`、4 类解除路径、防重入、`Stop` 清理 |
| | M | `src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.{h,cpp}` | `HandleControlLeave` 走 `ReplyAfterRemoval`、`Shutdown` 先停 `groupManager_` |

### 9.2 单测改动总表（9 文件：删 1 / 改 8）

| 状态 | 单测文件 | 验证点 |
|---|---|---|
| M | `test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp` | 多卡装配、对称选卡、`GetLiveProtocols`、`TransportBatch::Submit` |
| M | `test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp` | 独立建链、按 rank `ConnectRank`、端点唯一性、key 裁剪、按设备校验 AICPU 门铃 |
| **D** | `test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp` | 删除对应已移除私有类的旧测试 |
| M | `test/ut/testcase/hybm/data_operator/hybm_compose_data_op_test.cpp` | `DataOpDeviceURMA` swap 跳过与 `FreeSwapMemory` 按 `RetainsRegistration` 判定 |
| M | `test/ut/testcase/hybm/entity/hybm_entity_default_test.cpp` | A5 Proxy 本机 URMA 初始化顺序、`ImportForTransport`、退组清理 |
| M | `test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp` | 单/批量分类、`UNKNOWN` 拦截、本机切片边界限制 |
| M | `test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp` | `HostShmPool` 映射、锁外预打开与同机重连校验、`allocatedSize_` 与偏移切片 |
| M | `test/ut/testcase/smem/store/test_group_manager.cpp` | `PROVIDER` 退组 `PendingLeave` ACK/断链/发失败/超时/防重入 |
| M | `test/ut/testcase/smem/smem_bm_test.cpp` | 端到端 BM 回归适配 |

### 9.3 上库前待在 Linux / A5 环境完成的验证清单

- [ ] **全量编译与单测**：`bash script/run_ut.sh`（aarch64 下 `MF_UT_BUILD_TYPE=DEBUG bash script/run_ut.sh`）
- [ ] **预提交格式与规范检查**：`bash script/ci-pre-commit-pr.sh`
- [ ] **融合部署 URMA 回归**：建链、读写、批量拷贝、1 GiB 大页建池、退组
- [ ] **独立部署 URMA 回归**：单机 Proxy↔Provider（含 A5 本机 URMA）、跨机 Proxy↔Provider、Provider↔Provider G2G 迁移、Provider 优雅退组、Provider 重启重连（验证 inode 切换重映）
- [ ] **独立部署 RDMA 回归**：确认原有 `InitProviderService` / `isProxy` 路径零回归
- [ ] **A5 硬件端口公式核实**：确认多 Provider 同机并发场景下 `STANDALONE_PORT_BASE (60001) + min(rankId_, peerRank)` 是否满足硬件部署约束
