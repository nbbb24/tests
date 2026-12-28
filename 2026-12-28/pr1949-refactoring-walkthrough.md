# PR #1949 架构重构串讲讲义：独立部署 Device URMA 回归融合主干

> **基线**：`207e0749` → **PR**：`aab316f5`（分支 `refac`，对应 [GitCode PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949/diffs)）  
> **定位**：面向技术分享与**代码串讲**的顶层架构讲义。先用 **Before vs After 流程图**拉通全局认知，再按 **6 站式切入路线**直接回到源码逐一印证。  
> **重构边界**：本次架构收口聚焦 **BM 独立部署 + Device URMA**；`Device RDMA` / `Host RDMA` 暂保留原有 `ProviderService` 路径。

---

## 一、先看全景：这次重构到底干了一件什么大事？

### 1.1 一句话总结

重构前，**融合部署**是一套架构，**独立部署（Provider / Proxy）**另起炉灶写了一整套专用文件、专用 TCP 控制服务和私有握手协议；  
重构后，彻底砍掉独立 URMA 的平行世界，**新建 `MultiDeviceTransportManager` 封装多卡（内部循环可见设备复用普通 `DeviceUrmaTransportManager`）**，把控制面 TCP 交换、选卡、内存注册、数据面读写和退组排空**全部收敛回融合部署的统一主干**。

### 1.2 整体架构 Before vs After

```mermaid
flowchart TB
    subgraph BEFORE["重构前（207e0749）：融合一套，独立部署另起一套平行世界"]
        direction TB
        B_ENT["MemEntityDefault（充斥大量独立部署特判胶水）"]

        subgraph B_CONV["世界 A：融合部署路径"]
            B_CTM["ComposeTransportManager"] --> B_DURMA1["DeviceUrmaTransportManager"]
            B_CDOP["HostComposeDataOp -> DataOpDeviceURMA"] --> B_DURMA1
        end

        subgraph B_SA["世界 B：独立部署 URMA 专用路径（8 个专用传输文件 + 1 个专用内存文件）"]
            B_P_SRV["UrmaProviderControlServer（私有 TCP 监听服务 + 会话表）"]
            B_P_DEV["UrmaProviderDevice x N"]
            B_P_CLI["providerPeerClient_（Provider 互访额外挂一套 Proxy 客户端）"]
            B_X_MGR["UrmaProxyTransportManager（Proxy 专用包装 + ControlLoop）"]
            B_MEM_P["hybm_conn_based_provider.cpp（独立共享池实现）"]

            B_P_SRV --> B_P_DEV --> B_DURMA2["DeviceUrmaTransportManager"]
            B_P_SRV -. "G2G 主动读写截胡" .-> B_P_CLI --> B_DURMA2
            B_X_MGR -. "私有 TCP 4帧握手 / DRAIN" .-> B_P_SRV
            B_X_MGR --> B_DURMA3["DeviceUrmaTransportManager"]
        end

        B_ENT --> B_CTM
        B_ENT --> B_CDOP
        B_ENT -- "Provider 绕过常规路径" --> B_P_SRV
        B_ENT -- "Proxy 走专用管理器" --> B_X_MGR
        B_ENT --- B_MEM_P
    end

    subgraph AFTER["重构后（aab316f5）：一条统一主干 + MultiDevice 组合适配"]
        direction TB
        A_STORE["SMEM TcpConfigStore（单轨 TCP：成员 + 全量导出 + REMOVE_ACK 排空屏障）"]
        A_ENT["MemEntityDefault（瘦身：只保留轻量编排与入口约束）"]
        A_SEG["HybmConnBasedSegment + HostShmPool（共享池能力统一复用）"]

        A_CTM["ComposeTransportManager（控制面统一入口 + 对称选卡缓存）"]
        A_CDOP["HostComposeDataOp -> DataOpDeviceURMA（数据面统一调度）"]

        A_SINGLE["DeviceUrmaTransportManager（融合 / 独立 Proxy 直接复用）"]
        A_MULTI["MultiDeviceTransportManager（独立 Provider：实现标准 TransportManager 接口）"]
        A_CARD0["Card 0: DeviceUrmaTransportManager（入站 + Provider 间主动读写）"]
        A_CARDN["Card 1..N-1: DeviceUrmaTransportManager（passive_=true 仅承接入站）"]

        A_STORE <--> A_ENT
        A_ENT --> A_SEG
        A_ENT --> A_CTM
        A_ENT --> A_CDOP
        A_CDOP -. "初始化直接持有底层 Transport" .-> A_SINGLE
        A_CDOP -. "初始化直接持有底层 Transport" .-> A_MULTI

        A_CTM -- "单卡（融合 / Proxy）" --> A_SINGLE
        A_CTM -- "多卡（Provider）" --> A_MULTI
        A_MULTI -- "for devId in 0..N-1 + DeviceContext 切卡" --> A_CARD0
        A_MULTI -- "for devId in 0..N-1 + DeviceContext 切卡" --> A_CARDN
    end
```

### 1.3 代码账本：删了什么、建了什么？（串讲开场最有说服力的数字）

`src/` 下总计 **净删 1,062 行**（`-3,594 / +2,532`），核心是**用 4 个干净的通用组合文件，换掉 9 个割裂的独立专用文件**：

| 动作 | 文件 | 规模 | 架构意义 |
|---|---|---|---|
| **整块删除（9 个文件）** | `urma_provider_control_server.{h,cpp}` | -750 行 | 彻底消灭 Provider 私有 TCP 监听服务、会话状态机与拷贝截胡 |
| | `urma_proxy_transport_manager.{h,cpp}` | -612 行 | Proxy 直接复用标准 `DeviceUrmaTransportManager` |
| | `urma_provider_device.{h,cpp}` | -185 行 | 消灭 Provider 单卡包装层 |
| | `urma_provider_protocol.{h,cpp}` | -181 行 | 消灭 `HELLO/OFFER/READY/ACK/DRAIN/QUIESCED` 私有帧协议 |
| | `hybm_conn_based_provider.cpp` | -861 行 | 共享池逻辑收敛回 `HybmConnBasedSegment`，公共能力抽成 `HostShmPool` |
| **核心新增（4 个文件）** | [multi_device_transport_manager.h](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.h) / [.cpp](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp) | +758 行 | 向上实现标准 `TransportManager`，向下循环可见设备组合标准 `DeviceUrmaTransportManager` |
| | [urma_card_selector.h](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.h) / [.cpp](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp) | +234 行 | 端点列表编解码 + 两端确定性对称选卡 + 按下标裁剪 MR Key |
| **关键抽离/升级** | [hybm_host_shm_util.h](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/common/hybm_host_shm_util.h) / [.cpp](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/common/hybm_host_shm_util.cpp) | +183 行 | 抽离 `HostShmPool`，供连接式段与 Host SHM 段共用 |
| | [smem_group_manager_server.cpp](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp) 等 | +150 行 | 扩展 `LEAVE(drain)` 与 `pendingLeaves_`，用现有 `REMOVE_ACK` 实现分布式退组排空屏障 |

### 1.4 提炼重构的 3 条设计哲学（串讲金句）

1. **组合替代特化**：不再给 Provider/Proxy 各写一套 Transport，而是用 `MultiDeviceTransportManager` 包装 N 个标准 `DeviceUrmaTransportManager`，让上层 `Entity` 和 `DataOp` 几乎无感知。
2. **对称计算替代网络协商**：不再让 Proxy 连 Provider 的私有 TCP 端口问“我连你哪张卡、Key 是啥”，而是 Provider 全量导出，两端跑同一套确定性算法（`urma_card_selector`）各自算出同一张卡。
3. **复用控制面替代另起炉灶**：成员元数据交换、选卡素材分发、退组排空确认全部收口回 SMEM `TcpConfigStore`，彻底消灭第二套 TCP 长连接。

---

## 二、五大核心流程对比（Before vs After 流程图）

> 串讲建议：按“**建池初始化 → TCP 交换与建链 → 数据面拷贝 → 退组排空 → 共享池收敛**”五个流程一路讲完，**先不打开源码**，只在每个流程末尾记下“代码切入锚点”，讲完五张图再一次性切进 IDE。

---

### 流程 1：初始化、建池与多卡内存注册

**核心变化**：旧版 Provider 绕过标准切片注册与 DataOp 初始化，在 `Reserve` 阶段把整池塞给私有控制服务；新版完全回归融合流程：`OpenDevice` 循环建单卡 → `AllocLocalMemory` 走标准 `Compose → MultiDevice` 逐卡映射/注册，并支持精确回滚。

```mermaid
flowchart LR
    subgraph OLD1["旧版 Provider 初始化与注册（绕过主干）"]
        O1_1["Entity::InitTransManager"] --> O1_2["InitProviderService"]
        O1_2 --> O1_3["UrmaProviderControlServer::Init（建 N 个 UrmaProviderDevice + 监听 Socket）"]
        O1_3 --> O1_4["跳过 HostComposeDataOp 初始化"]
        O1_4 --> O1_5["ReserveMemorySpace 阶段硬调 providerServer_->RegisterMemory"]
        O1_5 --> O1_6["AllocLocalMemory 跳过常规设备 MR 注册"]
        O1_6 --> O1_7["Export 只写控制 URL 到 nic（无卡列表、无池 Key）"]
    end

    subgraph NEW1["新版 Provider 初始化与注册（回归融合主干）"]
        N1_1["Entity::InitTransManager（allVisibleDevices=true, standalone=true）"] --> N1_2["Compose::OpenTransport 创建 MultiDeviceTransportManager"]
        N1_2 --> N1_3["OpenDevice 循环 0..N-1：每卡建标准 DeviceUrma（0 卡全功能，非 0 卡 passive_=true）"]
        N1_3 --> N1_4["正常初始化 HostComposeDataOp + DataOpDeviceURMA"]
        N1_4 --> N1_5["Reserve 映射共享池 -> AllocLocalMemory 走标准 Compose::RegisterMemoryRegion"]
        N1_5 --> N1_6["MultiDevice 逐卡 DeviceContext 切卡 -> HalHostRegister -> 单卡注册 MR（Binding 追踪，失败逆序回滚）"]
        N1_6 --> N1_7["Export 导出全量卡列表（baseInfo）+ 各卡聚合 MR Key（externalInfo）"]
    end
```

- **容易忽略的亮点**：
  - **Proxy 初始化**：旧版走 `UrmaProxyTransportManager`；新版直接创建标准 `DeviceUrmaTransportManager`，仅在 `Compose` 缓存 `singlePhyId_`。
  - **单卡 0 的双职责**：旧版 Provider 主动访问其他 Provider 需要额外再开一个 `providerPeerClient_`；新版直接复用可见 0 卡（非 `passive_`），一套实例身兼“接入 Proxy”和“主动访问其他 Provider”。
- **代码切入锚点**：`InitTransManager` → `Compose::OpenTransport` → `MultiDevice::OpenDevice / RegisterMemoryRegion`。

---

### 流程 2：TCP 信息交换、选卡与建链（最核心变革）

**核心变化**：从 **“双轨 TCP（ConfigStore + 私有 4 帧握手长连接）”** 彻底收敛为 **“单轨 TCP（纯复用 SMEM ConfigStore）”**。

```mermaid
sequenceDiagram
    autonumber
    participant X as Proxy (X2)
    participant S as SMEM TcpConfigStore
    participant P as Provider (P1)

    rect rgb(255, 243, 230)
        Note over X,P: 重构前（双轨 TCP）：Store 只给控制 URL，建链全靠私有 TCP 4 帧握手 + 长连接
        P->>S: JOIN（nic = 私有控制 URL，无卡端点、无 MR Key）
        S->>X: ADD（下发 P1 控制 URL + pool GVA）
        S->>X: ESTABLISH（触发连接）
        X->>P: [私有 TCP] Connect + HELLO（rank / phyId / endpoint）
        Note over P: 控制服务单方面挑兼容卡、查该卡 MR Key、单卡 Prepare
        P->>X: [私有 TCP] OFFER（选中卡端点 + MR Key + 范围 + port）
        Note over X: 校正 GVA、单卡 Prepare、等本地通道
        X->>P: [私有 TCP] READY
        P->>X: [私有 TCP] ACK（保留私有 TCP 长连接用于后续 DRAIN）
        X->>S: ESTABLISH_ACK
    end

    rect rgb(232, 245, 233)
        Note over X,P: 重构后（单轨 TCP）：彻底消灭私有控制服务，全量导出 + 两端对称无协商选卡
        P->>S: JOIN（baseInfo = 全量卡端点列表，externalInfo = 全量各卡 MR Key）
        X->>S: JOIN（baseInfo = X2 单卡端点 + phyId，externalInfo = 空）
        par Store 双向分发 ADD
            S->>X: ADD(P1)（先 Entity 后 Slice 两阶段导入）
            Note over X: 1) ProjectPeerCard 对称选卡，记住 index/count<br/>2) SelectPeerMemoryKey 按 index 裁剪出对应卡 Key<br/>3) 单卡 Prepare（通道 + 视图）
        and
            S->>P: ADD(X2)（仅 Entity，无 Slice）
            Note over P: 1) SelectMatchedCards 用同一规则算出同一张本地卡<br/>2) MultiDevice 切到该卡 Prepare，写入 routes_[X2]
        end
        X->>S: ADD_ACK
        P->>S: ADD_ACK
        par Store 双向触发 ESTABLISH
            S->>X: ESTABLISH(P1) -> 单卡 ConnectRank 等通道就绪
        and
            S->>P: ESTABLISH(X2) -> MultiDevice 按 routes_[X2] 切卡 ConnectRank
        end
        X->>S: ESTABLISH_ACK
        P->>S: ESTABLISH_ACK
        S->>X: PROMOTE_TO_ACTIVE（双向齐备，Join 唤醒）
    end
```

**为什么不用 TCP 问一轮，两端还能选到完全同一张卡？**（`urma_card_selector` 对称规则）：
- **Proxy ↔ Provider**：双方基于同一份可见卡顺序，先用 `CanConnectPeer` 过滤出连通候选 → 优先匹配同 `phyId` → 否则统一按 **`proxyRank % candidates.size()`** 取模。双方输入一致、顺序一致，必然命中同一张卡。
- **Provider ↔ Provider**：固定双方可见 **0 卡**直连（`SelectMatchedCards` 识别对端也是卡列表后固定 `index = 0`），不再需要额外客户端。
- **两阶段 `ADD` 配合**：第一阶段 `ImportPeerEntities` 先选卡并记录 `CardSelection{index, count}`，第二阶段 `ImportPeerSlices` 按该下标从多卡 Key 中精准裁出同一张卡的 MR Key，避免缓存多余卡信息。
- **代码切入锚点**：`SmemBmEntry::OnAddToWhitelist` → `urma_card_selector.cpp` → `Compose::SelectPeerCard / SelectPeerMemoryKey` → `MultiDevice::PrepareRanks`。

---

### 流程 3：数据面读写与批量分发

**核心变化**：旧版 Provider 读写在 `Entity` 入口就被 `GetUrmaProvider()` 截胡，绕到控制服务和外挂的 `providerPeerClient_`；新版 Provider 与 Proxy 全部汇入统一的 `HostComposeDataOp → DataOpDeviceURMA`，由多卡管理器按路由表透明转发给单卡。

```mermaid
flowchart LR
    subgraph OLD3["旧版数据面（分叉截胡 + RTTI 耦合）"]
        O3_1["Entity::CopyData / BatchCopyData"] --> O3_2{"GetUrmaProvider()?"}
        O3_2 -- "是（Provider 主动 G2G）" --> O3_3["UrmaProviderControlServer::DataCopy / BatchDataCopy"]
        O3_3 --> O3_4["外挂 providerPeerClient_（UrmaProxyTransportManager）"]
        O3_4 --> O3_5["单卡 DeviceUrma::WriteRemote / ReadRemote"]
        O3_2 -- "否（Proxy / 融合）" --> O3_6["HostComposeDataOp -> DataOpDeviceURMA（dynamic_cast 识别 Proxy）"]
        O3_6 --> O3_7["UrmaProxyTransportManager / DeviceUrma"]
    end

    subgraph NEW3["新版数据面（统一 DataOp 调度 + 多态路由）"]
        N3_1["Entity::CopyData / BatchCopyData（仅做 Provider 入口 G2G 约束校验）"] --> N3_2["HostComposeDataOp（融合 / Proxy / Provider 统一选算子）"]
        N3_2 --> N3_3["DataOpDeviceURMA（去 RTTI，改用 SupportsHbmSwap / RetainsRegistration 多态接口）"]
        N3_3 -- "Proxy / 融合" --> N3_4["DeviceUrmaTransportManager（直达单卡，无代理转发层）"]
        N3_3 -- "Provider" --> N3_5["MultiDeviceTransportManager::Dispatch / TransferRemoteBatchAsync"]
        N3_5 --> N3_6["查 routes_[peer]（强校验 route.provider==true）-> DeviceContext 切至 0 卡 -> 单卡执行"]
    end
```

- **两个精妙的细节**：
  1. **路由权限隔离**：`MultiDevice` 的 `Route` 同时记录 `{card, provider}`。控制面 `ConnectRank` 允许承接 Proxy 路由，但数据面主动 IO 的 `Dispatch` 强制要求 `route.provider == true`，防止 Provider 误把零池 Proxy 当远端池写入。
  2. **热路径零额外跳转**：`HostComposeDataOp` 初始化时已直接取出 `DeviceUrma` 或 `MultiDevice` 指针交给 `DataOpDeviceURMA`，单笔/批量拷贝不再经过 `ComposeTransportManager` 转发，也不再经过旧的 `UrmaProxyTransportManager` 壳层。
- **代码切入锚点**：`MemEntityDefault::CopyData / BatchCopyData` → `DataOpDeviceURMA::Initialize / CopyGH2GH / CopyWithSwap` → `MultiDevice::Dispatch / TransferRemoteBatchAsync`。

---

### 流程 4：退组排空与资源安全销毁

**核心变化**：删掉私有 TCP 长连接后，原来靠私有连接发 `DRAIN → QUIESCED` 来防止“Provider 提前释放池导致远端 RMA 踩踏”的机制没了。新版把退组排空升级为 **“Store 分布式移除屏障 + 对端单卡排空 + 本端三道引用兜底”**。

```mermaid
flowchart TB
    subgraph OLD4["旧版退组排空（Store 与私有会话割裂）"]
        O4_1["Provider 调 Leave"] --> O4_2["Store Checkout 删成员、发 REMOVE 后立即回复成功"]
        O4_2 --> O4_3["私有 UrmaProviderControlServer 另行向存活会话发 DRAIN"]
        O4_3 --> O4_4["Proxy 标记 draining，等在途结束回 QUIESCED"]
        O4_4 --> O4_5["服务收齐或超时后关闭（控制面与成员面两张皮）"]
    end

    subgraph NEW4["新版退组排空（Store 分布式屏障 + 本地纵深防线）"]
        N4_1["Provider 调 Leave / Uninitialize（NeedsRemovalAck=true，PackLeave 附带 drain）"] --> N4_2["Store Checkout：将 P1 置 IDLE，收集任一方向非 IDLE 的关联 peer 写入 pendingLeaves_[P1]"]
        N4_2 --> N4_3["Store 分发 REMOVE(P1) 并记录每个 peer 对应的实际 requestId"]
        N4_3 --> N4_4["对端 OnRemoveFromWhitelist -> 单卡 BeginRankDrain（拒绝新提交）-> 等 pendingCounts_ 归零 -> 拆通道与视图"]
        N4_4 --> N4_5["对端回 REMOVE_ACK(target, sender, requestId, status)"]
        N4_5 --> N4_6{"Store OnControlAck：精确匹配四要素且全部收齐？"}
        N4_6 -- "全部收齐" --> N4_7["ReplyAfterRemoval 回复 Provider LEAVE 成功"]
        N4_6 -- "超时未齐" --> N4_8["回复 TIMEOUT，但保留 pendingLeaves_ 阻止同 rank 重入；迟到 ACK 清空集合后允许重试 Checkout 收尾"]
        N4_7 --> N4_9["本端安全释放防线检查"]
        N4_8 --> N4_10["防线 1：SMEM removalPending_=true -> 保留 Entry，拒绝销毁池与底层 Runtime"]
        N4_9 --> N4_11{"防线 2 & 3：本机 MR 未解除（RetainsRegistration）或独立 Transport 关闭失败？"}
        N4_11 -- "是" --> N4_12["保留底层池 / RetainUnreleasedTransport 防止析构踩踏"]
        N4_11 -- "否" --> N4_13["安全解除 HAL 映射、释放共享池、销毁 Entity"]
    end
```

- **这一节最能体现工程深度**：
  - **两套视角同时锁死安全边界**：远端用 Store `REMOVE_ACK` 证明“没人再访问我”，本端用 `pendingCounts_`、`RetainsRegistration` 和 `RetainUnreleasedTransport` 证明“我自己也没再持有设备引用”。
  - **向后兼容**：`PackLeave` 仅把 `"drain"` 作为可选第二个 key 附加，旧单 key 报文仍可正常解包。
- **代码切入锚点**：`SmemBmEntry::NeedsRemovalAck / Leave / Uninitialize` → `SmemGroupManagerServer::Checkout / OnControlAck / DrivePendingTransitions` → `DeviceUrma::BeginRankDrain / RemoveRanks` → `MemEntityDefault::UnReserveMemorySpace / ReleaseResources`。

---

### 流程 5：内存段与共享池复用（顺带收口）

**核心变化**：把被拆出去的 861 行独立文件 `hybm_conn_based_provider.cpp` 收编，抽离公共 `HostShmPool` 消除两类 Segment 的重复实现。

```mermaid
flowchart LR
    subgraph OLD5["旧版内存段（重复造轮子 + 文件割裂）"]
        O5_1["hybm_conn_based_provider.cpp（861 行独立维护 Provider memfd/文件/mmap）"]
        O5_2["HybmHostShmSegment（再写一套 memfd/hugetlbfs/mmap）"]
    end

    subgraph NEW5["新版内存段（统一收敛 + 工具复用）"]
        N5_1["HybmConnBasedSegment（收敛 Provider/Proxy 角色、预打开、文件 dev/inode 校验）"]
        N5_2["HybmHostShmSegment"]
        N5_3["HostShmPool（hybm_host_shm_util.{h,cpp}：统一 Directory / OpenPeer / MapFile / TryMapMemfd）"]
        N5_1 --> N5_3
        N5_2 --> N5_3
    end
```

---

## 三、回归代码：如何丝滑切入源码串讲？（6 站式 IDE 串讲脚本）

> **切入铁律**：展示完上面 5 张图后，**千万不要从 `smem_bm_init()` 第一行顺着往下念**（全是参数校验和样板代码，10 分钟就会把听众讲困）。  
> **最佳切入姿势**是：**“从架构合流的分叉点直接空降，顺着最干净的新增骨架逐站印证，每一站顺手用 `git diff` 亮一下删掉的旧代码”**。

### 串讲路线总览

```mermaid
flowchart LR
    S0["第 0 站（3 min）<br/>git diff --stat<br/>看 9 删 4 增"] --> S1["第 1 站（6 min）<br/>架构合流口 + 多卡循环<br/>InitTransManager -> MultiDevice"]
    S1 --> S2["第 2 站（8 min）<br/>无协商对称选卡<br/>urma_card_selector（纯算法！）"]
    S2 --> S3["第 3 站（6 min）<br/>数据面如何无感复用<br/>CopyData -> DataOp -> Dispatch"]
    S3 --> S4["第 4 站（4 min）<br/>共享池收敛<br/>HostShmPool + ConnSegment"]
    S4 --> S5["第 5 站（8 min）<br/>退组排空闭环<br/>Leave(drain) -> Store -> Drain -> Retain"]
```

---

### 第 0 站（破冰，3 分钟）：先亮出“删代码”的战果

- **衔接话术**：“前面 5 张图讲完了架构变化，现在回到代码。我们先不钻函数，先看一眼这次 PR 删了哪些文件、加了哪些文件，把刚才画的左右两半图和代码目录对上号。”
- **终端展示命令**：
  ```bash
  git diff --name-status 207e0749..aab316f5 -- src/
  ```
- **现场指点**：指着 `D` 开头的 9 个文件（`urma_provider_*`、`urma_proxy_*`、`hybm_conn_based_provider.cpp`）和 `A` 开头的 4 个文件（`multi_device_transport_manager.*`、`urma_card_selector.*`），一句话定调：**“今天我们就看这 4 个新文件，怎么顶替掉那 9 个旧文件。”**

---

### 第 1 站（最爽切入点，6 分钟）：架构合流分叉口 & 多卡循环单卡

- **衔接话术**：“怎么证明融合、独立 Proxy、独立 Provider 真走到了同一条主干？直接看 `Entity` 创建传输管理器的那一刻。”
- **打开顺序与精确行号**：
  1. [hybm_entity_default.cpp#L1942](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1942) — `MemEntityDefault::InitTransManager()`
     - **指给听众看**：旧版这里判断独立 URMA Provider 会直接拐进 `InitProviderService`；现在只留给 RDMA，URMA Provider 设置 `standalone=true` + `allVisibleDevices=true`，和融合/Proxy 一样统一创建 `ComposeTransportManager`！顺手看 [L1995](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1995) `InitDataOperator()`：因为不再设 `providerServer_`，Provider 自然初始化了 `HostComposeDataOp`。
  2. [compose_transport_manager.cpp#L146](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L146) — `ComposeTransportManager::OpenTransport()`
     - **指给听众看**：核心就 5 行分支——`allVisibleDevices` 为真建 `MultiDeviceTransportManager`，否则直接建普通 `DeviceUrmaTransportManager`（Proxy 额外记下 `singlePhyId_`）。原来的 `if (options.isProxy) UrmaProxyTransportManager` 已被彻底删掉。
  3. [multi_device_transport_manager.cpp#L91](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L91) — `MultiDeviceTransportManager::OpenDevice()` & [L28](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L28) `DeviceContext`
     - **指给听众看**：
       - `for (uint32_t id = 0; id < count; ++id)` 循环所有可见 NPU，调用 [L61](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L61) `OpenCard`，每张卡实例化一个普通的 `DeviceUrmaTransportManager`；
       - 顺手点开 [device_urma_transport_manager.cpp#L838](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L838) 说明非 0 卡如何自动标记 `passive_=true`；
       - 看 [L255-L325](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L255-L325) `RegisterMemoryRegion` / `UnregisterMemoryRegion`：每卡一个 `Binding{mapped, registered}`，配合 `DeviceContext` 切卡，失败时逆序回滚且保留未释放登记。

---

### 第 2 站（最巧设计，8 分钟）：砍掉私有 TCP 握手，两端怎么对称选卡？

- **衔接话术**：“多卡对象建好了，紧接着听众肯定会问：原来靠私有 TCP 的 `HELLO/OFFER` 来协商选卡和给 MR Key，现在私有 Server 删了，怎么靠 ConfigStore 的 `ADD` 做到两端选同一张卡？直接看一个不到 200 行的纯算法文件。”
- **打开顺序与精确行号**：
  1. [urma_card_selector.cpp#L101](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp#L101) — `EncodeCards`（Provider 导出）
     - **指给听众看**：Provider 在 [multi_device_transport_manager.cpp#L341](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L341) `GetPrivateData()` 把每张卡的 `phyId + words + payload` 打成带 `URMA_CARD_LIST_MAGIC` 的列表，经 `JOIN` 的 `baseInfo` 发给 Store。
  2. [urma_card_selector.cpp#L49](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp#L49) — `SelectProviderCard` & [L119](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp#L119) `ProjectPeerCard`（Proxy 侧） & [L162](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp#L162) `SelectMatchedCards`（Provider 侧）
     - **指给听众看**（这是整场串讲最精彩的代码对照）：
       - Proxy 调 `ProjectPeerCard` 和 Provider 调 `SelectMatchedCards`（遇到 Proxy 时）**调用的是同一个 `SelectProviderCard`**：`CanConnectPeer` → 同 `phyId` 优先 → `initiatorRank % candidates.size()`；
       - Provider 遇到另一个 Provider（`IsCardList(data)` 为真）直接走 [L165-L189](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp#L165-L189)：固定双方可见 0 卡直连（`index = 0`）并置 `selected.isProvider = true`。
  3. **把两阶段 `ADD` 串起来**：
     - [smem_bm_entry.cpp#L882](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L882) `OnAddToWhitelist`：先 `ImportPeerEntities`（[L909](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L909)）再 `ImportPeerSlices`（[L937](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L937)）；
     - 落到 [compose_transport_manager.cpp#L417-L449](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L417-L449) `SelectPeerCard` / `SelectPeerMemoryKey`：第一阶段记 `selectedCards_[rank]`，第二阶段按该下标裁出对应卡的池 Key；
     - 落到 Provider 侧 [multi_device_transport_manager.cpp#L426](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L426) `PrepareRanks`：按卡分组切上下文调单卡 `Prepare/Update`，写入 `routes_`。
     - 顺手点一下单卡 [device_urma_transport_manager.cpp#L2038](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2038) `BuildPeerChannelDesc`（如何决定 client/server 角色）和 [L2251](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2251) `UpdateRankOptions`（第二阶段补导 Key）。

---

### 第 3 站（数据面收口，6 分钟）：Provider 去掉截胡，怎么融入标准 `DataOp`？

- **衔接话术**：“链路和路由都建好了，现在看一次读写怎么流下去——重点看原来那套 `GetUrmaProvider()` 截胡和 `providerPeerClient_` 是怎么消失的。”
- **打开顺序与精确行号**：
  1. [hybm_entity_default.cpp#L1226](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1226) `CopyData` & [L1408](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1408) `BatchCopyData`（搭配 [L1369](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1369) `BuildUrmaProviderBatch`）
     - **指给听众看**：原来的 `if (auto *provider = GetUrmaProvider()) return provider->DataCopy(...)` 没了！现在只在入口检查同步 G2G 和地址范围，然后和融合/Proxy 一样落入 `dataOperator_->DataCopy / BatchDataCopy`。
  2. [hybm_data_op_device_urma.cpp#L53](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L53) `Initialize` & [L134](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L134) `FreeSwapMemory` & [L795](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L795) `CopyWithSwap`
     - **指给听众看**：原来靠 `dynamic_pointer_cast<UrmaProxyTransportManager>` 判断 Proxy，现在改成了面向 `TransportManager` 基类的多态查询（`SupportsHbmSwap()`、`RetainsRegistration()`），对 `MultiDevice` 和 `DeviceUrma` 完全解耦。
  3. [multi_device_transport_manager.cpp#L512](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L512) `Dispatch` & [L618](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L618) `TransferRemoteBatchAsync`
     - **指给听众看**：`Dispatch` 查 `routes_[rank]` 且检查 `route.provider == true`（隔离 Proxy 与远端池权限），切换 `DeviceContext` 后直接转发到单卡 `WriteRemote/ReadRemote`；批量拷贝则由多卡校验路由后统一交给 0 卡提交。

---

### 第 4 站（内存层收口，4 分钟）：共享池怎么合二为一？

- **衔接话术**：“除了传输层，内存层也同步干掉了一个 861 行的独立文件 `hybm_conn_based_provider.cpp`，我们快速扫一眼它收到了哪里。”
- **打开顺序与精确行号**：
  1. [hybm_host_shm_util.h#L29](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/common/hybm_host_shm_util.h#L29) / [hybm_host_shm_util.cpp#L151-L260](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/common/hybm_host_shm_util.cpp#L151-L260) — `HostShmPool`
     - **指给听众看**：抽出了统一的 `Directory`、`OpenPeer`、`MapFile`、`TryMapMemfd`，`HybmConnBasedSegment` 和 `HybmHostShmSegment` 共用同一套底层建池与打开逻辑。
  2. [hybm_conn_based_segment.cpp#L1365](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1365) `MapProviderShm` & [L1044](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1044) `PreOpenLocalProviderShm`
     - **指给听众看**：锁外预打开共享池、校验文件 `dev/inode` 防止路径复用踩旧文件，角色判断与导入全收敛在 Segment 内。

---

### 第 5 站（闭环升华，8 分钟）：退组排空与三道安全防线

- **衔接话术**：“最后回答全场最硬核的质疑：删掉私有 TCP 长连接后，Provider 退出释放内存池时，怎么保证远端已经停手、不会把设备打崩？我们顺着一条 `Leave` 一竿子捅到底。”
- **打开顺序与精确行号**：
  1. **客户端发起带屏障的退组**：
     - [smem_bm_entry.cpp#L495](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L495) `NeedsRemovalAck()`（独立 + Provider + Device URMA 三条件同时满足）；
     - [smem_message_packer.cpp#L420-L438](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L420-L438) `PackLeave / UnpackLeave`（附加可选 `"drain"` key，兼容旧报文）。
  2. **Store 服务端分布式屏障**：
     - [smem_group_manager_server.cpp#L410-L473](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L410-L473) `Checkout` & `ReplyAfterRemoval`：把关联 peer 记进 `pendingLeaves_[rank]`，挂起回复回调；
     - [smem_group_manager_server.cpp#L1179](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1179) `SendBatchAddRemove`：记录每个 peer 对应的真实 `REMOVE requestId`；
     - [smem_group_manager_server.cpp#L1029](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1029) `OnControlAck` & [L907](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L907) `DrivePendingTransitions`：精准核对 `target + sender + requestId + status`，收齐才回复成功；超时保留 `pendingLeaves_` 阻止 [L206](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L206) `AdmitJoinLocked` 重入。
  3. **对端排空拆链**：
     - [device_urma_transport_manager.cpp#L783](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L783) `BeginRankDrain` & [L2199](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2199) `RemoveRanks`：独立路径先标 `draining` 拒绝新写，再轮询等 `pendingCounts_` 归零后拆通道与导入视图。
  4. **本端三道不提前释放兜底**：
     - **防线 1（SMEM 层）**：[smem_bm_entry.cpp#L225-L260](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L225-L260) `Uninitialize()` — 只要 `removalPending_` 为真，直接返回 `false` 保留 Entry，阻止 `smem_bm_uninit` 拆底层运行时；
     - **防线 2（HyBM 内存层）**：[hybm_entity_default.cpp#L230](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L230) `UnReserveMemorySpace()` — 若 `transportManager_->RetainsRegistration()` 为真（任一卡还持 MR 或映射），保留共享池；
     - **防线 3（HyBM 析构层）**：[hybm_entity_default.cpp#L2171-L2195](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L2171-L2195) `ReleaseResources()` — 独立 Transport 关闭失败时交给 `RetainUnreleasedTransport`，避免对象析构释放仍被设备引用的内存。

---

## 四、现场 Q&A 速查表（听众高频追问 → 源码秒跳）

| 高频追问 | 一句话标准回答 | 现场跳转源码 |
|---|---|---|
| **1. `Device RDMA` / `Host RDMA` 为什么还留着 `providerServer_`？** | 本次 PR 明确将重构收敛在 Device URMA，避免一次改动波及全部协议；但 `MultiDeviceTransportManager` 放在通用 `transport/multi_device/` 下，接口层面已解耦。 | [hybm_entity_default.cpp#L1942](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1942) |
| **2. Provider 有多张卡，主动写另一个 Provider 走哪张卡？需要双倍客户端吗？** | 固定走双方**可见 0 卡**，不再需要旧版外挂的 `providerPeerClient_`；非 0 卡以 `passive_=true` 仅承接 Proxy 入站，0 卡身兼两职。 | [urma_card_selector.cpp#L162](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp#L162)、[multi_device_transport_manager.cpp#L512](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L512) |
| **3. 为什么 `ADD` 必须分两次（先 Entity 后 Slice）导入？** | Provider 的池 Key 是按卡序拼接的多份 Key；Proxy 必须先读 `baseInfo` 跑完 `SelectPeerCard` 知道选了第几张卡（`index`），第二轮导入 Slice 时才能从 Key 列表里裁出同一张卡的那一份。 | [smem_bm_entry.cpp#L882](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L882)、[compose_transport_manager.cpp#L417-L449](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L417-L449) |
| **4. 删了私有 TCP 长连接，新旧版本能混部吗？** | 不能。旧版期望 `nic` 传私有控制 URL 并发起 4 帧握手，新版传卡列表魔数和全量池 Key；但 `PackLeave` 报文格式本身对旧单 key 保持了向后兼容解析。 | [urma_card_selector.cpp#L101](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp#L101)、[smem_message_packer.cpp#L431](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L431) |
| **5. 退组时如果某个 Proxy 卡死没回 `REMOVE_ACK` 会怎样？** | Store 超时（默认 130s）回 Provider `TIMEOUT`，但保留 `pendingLeaves_` 阻止同 rank 重入；Provider 置 `removalPending_=true` 保留池不释放；等迟到的匹配 ACK 到齐后，再次 `Checkout` 可安全收尾。 | [smem_group_manager_server.cpp#L410-L435](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L410-L435)、[smem_bm_entry.cpp#L225-L260](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L225-L260) |
