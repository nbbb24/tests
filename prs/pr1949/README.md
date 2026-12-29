# PR #1949 · Device URMA 三种角色速读

[GitCode PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/merge_requests/1949) · `master f59136e9` → `refac 455d7fe5` · 仅讨论 BM 的 Device URMA 路径

**融合部署提供了原有的单卡传输流程。独立部署的 Proxy 现在直接复用它，Provider 通过 MultiDevice 管理多张卡。** 原来 Provider 专用 TCP 连接负责的两件事也有了新位置。入组时通过 Store 交换端点和内存注册信息（MR Key），退组时由 Store 等待对端清理确认。

## 1. 先看谁访问谁

假设机器 A 上有 Provider 0 和 Proxy 1，机器 B 上有 Provider 2。数字表示 **rank**，每台机器的卡号单独计算。

```mermaid
flowchart LR
    subgraph A["机器 A"]
        X["Proxy 1 · 使用内存"]
        P["Provider 0 · 提供内存池"]
        X -->|"同机映射 SHM"| P
    end
    subgraph B["机器 B"]
        Q["Provider 2 · 提供内存池"]
    end
    X -->|"跨机 URMA · 选可达卡"| Q
    P <-->|"跨机 URMA · 两端可见卡 0"| Q
    classDef proxy fill:#e0f2fe,stroke:#0369a1,color:#0c4a6e
    classDef pool fill:#dcfce7,stroke:#15803d,color:#14532d
    class X proxy
    class P,Q pool
```

箭头表示谁可以发起访问。Proxy 1 可以读写两个池，两个 Provider 可以互相迁移数据。Proxy 不提供池，Proxy 之间也不建链。融合部署中，同一 rank 可同时提供内存和访问其他 rank。

## 2. 从初始化到销毁，三种角色分别做什么

| 阶段 | 融合部署 | 独立 Proxy | 独立 Provider |
|---|---|---|---|
| 打开设备 | 使用当前设备的 DeviceUrma | 使用指定设备的 DeviceUrma | MultiDevice 枚举可见卡，每卡一个 DeviceUrma |
| Reserve / Alloc | 预留地址，按需分配并注册本地 Slice | 预留地址空间，不分配 Provider 池 | Reserve 创建共享内存池，Alloc 建立 Slice 并逐卡注册同一块内存 |
| 导出 Entity / Slice | 导出本端端点和本地 Slice 的 Key | 导出单卡端点和物理卡号，无池 Key | 导出各卡端点、物理卡号和对应的池 Key |
| 导入 Entity | 用对端端点准备通道 | 识别同机 SHM，跨机时从对端卡列表中选卡 | 跨机时按对端选本地卡，记录 rank 到卡的路由 |
| 导入 Slice | 导入对端 Slice 的 Key | 同机映射共享池，跨机取选中卡的池 Key | 记录其他 Provider 的池并取对应 Key，Proxy 没有池可导入 |
| 建链 | 与符合条件的对端等待通道就绪 | 只连接已导入的远端 Provider | 与远端 Proxy 和 Provider 建链，按路由交给对应卡 |
| 拷贝 | 按地址和方向选择本地或远端路径 | 同机访问映射的池，跨机通过 URMA 读写 | 主动拷贝限本地池与对端池之间的同步 G2G（全局 Host 到全局 Host），单笔和批量都适用 |
| 主动退组 | 普通 Leave | 普通 Leave。Provider 退组时仍须参与清理 | Leave 带 `drain`，等待有关对端成功确认 |
| 销毁 | 按原流程释放本地资源 | 单卡关闭前移除剩余对端 | 先确认退组，再清理多卡资源。池仍有注册记录时阻止释放 |

**读表时分清两个阶段。** Entity 描述“连哪张卡”，Slice 描述“访问哪块内存”。第一次准备走 `Prepare`，后续通常走 `UpdateRankOptions` 补 Key。遇到尚未准备的新 rank，单卡层可以回到 `Prepare`。`ConnectRank` 负责等通道就绪。

## 3. 相比 master，职责移到了哪里

| 环节 | master | PR #1949 |
|---|---|---|
| 设备管理 | 融合用单卡主流程。独立 Proxy 有专用客户端，Provider 有控制服务和单独的互访客户端 | 融合保留单卡主流程。Proxy 接入同一流程，Provider 在其上增加 MultiDevice |
| 交换信息 | 独立 URMA 先拿控制地址，再经专用 TCP 握手获取所选端点和池 Key | Store 随入组分发 Entity 和 Slice，双方在本地选卡 |
| 同机 Proxy 访问 | 已支持共享内存映射 | 提前用 Entity 中的节点标识识别 SHM 对端，双方跳过 URMA 选卡、准备、Key 导入和建链，保留映射 |
| Provider 互访 | 发起端另开客户端用可见卡 0，接收端按候选卡选择 | 两端固定使用各自的可见卡 0，先校验可达性。数据走统一 DataOp 和卡路由 |
| 退组 | Store 发出移除通知后即可回复。Provider 另用点对点 Session 协调 `DRAIN / QUIESCED` | 复用已有的 `REMOVE / REMOVE_ACK`。Store 为退组的 Provider 汇总成功确认，再回复 Leave |

### 选卡示例 · Proxy 1 连接 Provider 2

```mermaid
flowchart TD
    E["Provider 2 导出各卡端点"] --> C["两端按拓扑筛选可达卡"]
    C --> M{"有同物理卡号吗？"}
    M -->|"有"| S["优先选同物理卡号"]
    M -->|"没有，但有可达卡"| R["按 Proxy rank 对候选数取模"]
    S --> I["记住导出列表下标 i"]
    R --> I
    I --> K["取第 i 项的池 Key"]
```

例如 Provider 2 的可达卡按导出顺序为物理卡 4、6，Proxy 1 的物理卡号为 7。没有同号卡，`1 % 2 = 1`，双方选中物理卡 6，Proxy 取第二份 Key。没有可达卡时建链失败。

**谁发起建链和谁能发起 IO 是两个问题。** Proxy 与 Provider 建链时，Proxy 是 Socket Client。Provider 互访和融合部署由较大 rank 做 Client。Provider 的可见卡 0 即使作为 Server，也能主动发起 IO。其他卡只接受访问。可见卡 0 指进程看到的第一张卡，物理卡号可能是 4。

## 4. 退组示例 · Provider 2 何时可以释放池

```mermaid
sequenceDiagram
    participant P as Provider 2
    participant S as Store
    participant X as Proxy 1
    participant Q as Provider 0
    P->>S: LEAVE 带 drain
    Note over S: rank 2 置为 IDLE，等待 1 和 0
    S->>X: REMOVE 2
    S->>Q: REMOVE 2
    Note over X,Q: 排空 IO，清理连接和导入
    X-->>S: REMOVE_ACK 成功
    Note over S: 还在等 Provider 0
    alt Provider 0 也确认成功
        Q-->>S: REMOVE_ACK 成功
        S-->>P: Leave 成功
        Note over P: 销毁时还要检查本地注册
    else 到期仍缺确认
        S-->>P: Leave 超时
        Note over P: 保留内存，销毁时再次确认
    end
```

- **Store 看对端确认。** `pendingLeaves_[2].peers` 记录还在等谁。只有发送方、目标 rank、REMOVE 请求 ID 匹配且结果成功，才删除对应 peer。等待期间即使 rank 已是 `IDLE`，同 rank 也不能重新入组。
- **对端看本地在途 IO。** DeviceUrma 先禁止向退组节点发起新 IO，默认最多等 105.1 秒排空在途 IO。Store 默认等 130 秒，计时从登记退组开始，还覆盖消息排队和后续清理。失败 ACK 不计入成功确认。
- **销毁看两项条件。** 退组未确认，SMEM 保留 Entry 和内存。超时后若成功 ACK 迟到，后续 Leave 可确认结果，重试不会自动重发 REMOVE。即使确认完成，Entity 仍要检查 `RetainsRegistration`，避免释放尚未反注册的池。

## 5. 对照源码看关键改动

行号对应 `refac 455d7fe5`。看建链先读 **Entity**，看多卡分发先读 **MultiDevice**，看退组先读 **GroupManagerServer**。

### 5.1 从建池到发起 IO

以下文件位于 `src/hybm/csrc/`。沿用前面的例子，跟着 Proxy 1 访问 Provider 2 的过程读。

| 文件 | 先看这些函数 | 这次改动解决了什么问题 |
|---|---|---|
| **`hybm_entity_default.cpp`** | `InitTransManager` L1976、`ImportForTransport` L1776、`ConnectTransportRanks` L898 | 删除独立 URMA 的 `ConnectProviderPeers` 分支。Provider 和 Proxy 都走 Compose。导入 Entity 时准备端点，导入 Slice 时补 Key。同机 SHM 对端在这两步及连接阶段都会跳过 URMA。 |
| `hybm_conn_based_segment.cpp` | `MapProviderShm` L1365、`AllocLocalMemory` L214、`ImportHostProvider` L1071 | 合入原 `hybm_conn_based_provider.cpp`，建池复用 `HostShmPool`。两种角色都能登记对端池并标记 `ProviderPool`，只有同机 Proxy 需要映射该池。Entity 根据标记继续读远端 Key。 |
| `compose_transport_manager.cpp` | `CreateUrmaTransport` L52、`SelectPeerCard` L448、`SelectPeerMemoryKey` L468 | Proxy 直接用单卡 DeviceUrma，Provider 使用 MultiDevice。Proxy 先记住选中卡的下标，导入池时再取同一下标的 Key，避免端点与 Key 错配。 |
| `urma_card_selector.cpp`（新增） | `ProjectPeerCard` L118、`SelectMatchedCards` L161 | Proxy 从远端卡列表选，Provider 从本地卡列表选。双方使用相同的可达性、物理卡号和取模规则。遇到另一个 Provider 时，单独检查两端可见卡 0 能否互通。 |
| **`multi_device_transport_manager.cpp`**（新增） | `RegisterMemoryRegion` L259、`PrepareRanks` L425、`Dispatch` L499 | 同一块池逐卡注册，建链时按卡分组并记录 `routes_[rank]`。Provider 2 可以为 Proxy 1 和 Provider 0 都建路由，但主动读写只允许发往 Provider 0。 |
| `device_urma_transport_manager.cpp` | `OpenDevice` L839、`BuildPeerChannelDesc` L2039、`RemoveRanks` L2200 | 分开判断卡能否主动发 IO、建链时谁当 Client。原来由专用客户端循环等待的在途 IO，现在由单卡层在拆链前等待。 |
| `hybm_data_op_device_urma.cpp` | `Initialize` L53、`FreeSwapMemory` L134、`CopyWithSwap` L795 | Provider 使用已注册池直接做 G2G，MultiDevice 跳过 HBM 中转区分配。单卡路径保留中转能力，反注册失败时检查地址是否仍被持有。 |

**为什么 Provider 可以和 Proxy 建链，却不能主动向它写？** `PrepareRanks` 记录的是连接关系。Proxy 没有导出可供 Provider 写入的池，所以 `Dispatch` 还要检查路由中的 `provider` 标记。

### 5.2 Provider 2 退组时，谁负责等谁

`master` 的 Store 在 REMOVE 入队后即可回复。此时 `SmemBmEntry::Leave` 还会继续调用 `hybm_remove_all_imported`。Provider 侧经 `RemoveProviderRanks` 进入旧的 `UrmaProviderControlServer::RemoveRanks`，对仍需排空的 Session 发送 `DRAIN`，等待 `QUIESCED` 或会话结束。该阶段清理失败时，旧版 BM Leave 只记 WARN。

这次删除了专用控制通道。**等待对端确认的位置从 Provider 的 Session 移到了 Store，排空 IO 的工作仍由各对端执行。** 按下面的顺序看 `src/smem/csrc/`。

| 步骤 | 文件与入口 | 关键行为 |
|---|---|---|
| ① 请求退组 | `smem_bm_entry.cpp` · `NeedsRemovalAck` L492、`Leave` L347 | 只有独立 Device URMA Provider 要求等待。Store 断开时返回错误，无法确认就不按成功处理。 |
| ② 传递标记 | `smem_tcp_config_store.cpp` · `Leave` L244 → `smem_message_packer.cpp` · `PackLeave` L420 | 复用 LEAVE 消息，按需加上 `drain`。调用方沿用已有的同步等待。 |
| ③ 决定何时回复 | `smem_tcp_config_store_server.cpp` · `HandleControlLeave` L1992 | 调用 `Checkout` 后，把回复函数交给 `ReplyAfterRemoval`。没有待确认记录就立即回复，有记录就保存到该 rank 名下。 |
| ④ 汇总确认 | **`smem_group_manager_server.cpp`** · `Checkout` L410、`OnControlAck` L1029、`DrivePendingTransitions` L907 | 登记待确认的对端，逐个核对成功 ACK。收齐后回复成功，超时则回复失败并保留记录。 |
| ⑤ 保护本地池 | `smem_bm_entry.cpp` · `Uninitialize` L225 → `smem_bm.cpp` · `smem_bm_destroy` L764 | 销毁时若退组仍未确认，返回 `false`，保留 Entry 和池。全局退出时 `smem_bm_entry_manager.cpp` 的 `Destroy` 也会把失败传给 `smem_bm_uninit`，阻止关闭底层运行环境。 |

以 Provider 2 为例，`smem_group_manager_server.h` 中的 `PendingLeave`（L399）保存等待名单、截止时间和回复函数。下面用示例请求号跟踪一次成功退组。

```text
pendingLeaves_[2].peers
Checkout                 {1 → 0,   0 → 0}     登记 Proxy 1 和 Provider 0
SendBatchAddRemove       {1 → 101, 0 → 102}   写入发给各对端的 REMOVE 请求号
OnControlAck             {0 → 102}            Proxy 1 确认成功
OnControlAck             {}                   Provider 0 也确认成功
DrivePendingTransitions  删除记录              调用保存的回复函数，通知 Provider 2
```

**对端在哪一步清理？** 收到 REMOVE 后，Proxy 1 和 Provider 0 都经过已有的 `SmemBmEntry::OnRemoveFromWhitelist`（L969）调用 `hybm_remove_imported`。Proxy 直接交给单卡层，Provider 经 MultiDevice 找到对应卡。回调完成后才发送带结果的 REMOVE_ACK。这个 ACK 在 `master` 就有，本次新增的是 Store 用它决定 Leave 的回复时机。

---

[早期版本的分层讲义与六张详图](./pr1949-refactoring-walkthrough.md) · 该讲义对应 `aab316f5`。本文包含后续同机 SHM 跳过建链的修改。独立部署的 RDMA 路径仍保留原有机制。
