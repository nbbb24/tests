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

## 6. 逐函数改动索引

对照 `master f59136e9` 和 `refac 455d7fe5`，按文件展开查看。共 **295 项源码变更**和 **125 项测试及辅助函数变更**。同一函数的声明与实现合并，跨文件迁移只记一次。行号取自这两个提交，`—` 表示该版本没有这个函数。

[6.1 Entity 与数据拷贝](#61-entity-与数据拷贝) · [6.2 内存段与共享池](#62-内存段与共享池) · [6.3 选卡与多卡管理](#63-选卡与多卡管理) · [6.4 Compose 与单卡 URMA](#64-compose-与单卡-urma) · [6.5 SMEM 与 Store 退组](#65-smem-与-store-退组) · [6.6 master 删除的独立 URMA 控制通道](#66-master-删除的独立-urma-控制通道) · [6.7 单元测试与测试辅助函数](#67-单元测试与测试辅助函数)

### 6.1 Entity 与数据拷贝

建链从 `ImportEntityExchangeInfo` 开始看。端点决定用哪张卡，随后 `ImportSliceExchangeInfo` 补齐那张卡访问内存需要的 Key。

<details>
<summary><code>hybm_entity_default.cpp</code> · 44 项</summary>

`src/hybm/csrc/entity/hybm_entity_default.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `UnReserveMemorySpace` | 修改 | 232 → 229 | 解除 VA 预留前检查 Provider 池是否仍被注册，有残留就返回 BM_ERROR。 |
| `AllocLocalMemory` | 修改 | 269 → 265 | 独立 Device URMA 的池也向 transport 注册，独立 Device RDMA 仍跳过。 |
| `ReadEntityExportInfo` | 修改 | 533 → 523 | 解析 Entity 的端点数据，多卡列表长度受剩余报文字节数限制。 |
| `ReadSliceTransportKey` | 修改 | 556 → 547 | 读取 Slice 的 MR Key，多卡允许拼接多份 Key，单卡沿用原长度上限。 |
| `ExportEntityExchangeInfo` | 修改 | 565 → 557 | 独立 URMA 池额外导出节点标识，供对端识别同机 SHM。 |
| `ImportSliceExchangeInfo` | 修改 | 840 → 809 | 导入 Slice 后调用 ImportForTransport(true)，一起补齐内存 Key 和建链参数。 |
| `ConnectTransport` | 修改 | 925 → 885 | 移除 Provider 专用建链入口，统一按 rank 调用 transport。 |
| `ConnectTransportRanks` | 修改 | 942 → 898 | Proxy 只连已导入的 Provider，独立 URMA 两端都跳过走同机 SHM 的对端。 |
| `IsStandaloneDeviceUrma` | 新增 | — → 927 | 同时检查部署方式和协议位，限定独立 Device URMA 的处理范围。 |
| `IsLocalShmPeerLocked` | 新增 | — → 933 | 在已持有导入锁时查 rank 的同机 SHM 标记。 |
| `CanPrepareTransportPeer` | 修改 | 965 → 939 | 筛掉同机 SHM 和空 NIC。仅 Device RDMA Proxy 额外要求物理卡号相同。 |
| `ImportEntityExchangeInfo` | 修改 | 1099 → 949 | 读对端节点和物理卡信息，标记同机路径、选卡并缓存，再准备不带 Key 的参数。 |
| `UnmapRank` | 修改 | 1234 → 1098 | 独立部署统一走 RemoveImported，让单个 rank 离开时也先处理链路。 |
| `RemoveImported` | 修改 | 1287 → 1130 | 先移除传输关系，再清理导入记录。池路径移除失败时向上返回错误。 |
| `EraseImportedRankInfo` | 新增 | — → 1177 | 删除指定 rank 的标签，再加导入锁清除 Entity 和内存 Key 缓存。 |
| `CopyData` | 修改 | 1436 → 1251 | 校验 URMA Provider 的同步 G2G 请求，一端须在本池，另一端须能定位到远端，再交给算子。 |
| `BuildBatchCopyGroupMaps` | 修改 | 1484 → 1315 | 调用前已筛出组合池，有池走 Host 分组，其余按点对点分组。 |
| `BuildUrmaProviderBatch` | 新增 | — → 1394 | 逐项检查 Provider 池间拷贝的地址和方向，按远端 rank 组织批次。 |
| `BatchCopyData` | 修改 | 1563 → 1433 | Provider 用专门的池间分组，其余沿用通用分组，统一交给数据算子执行。 |
| `Wait` | 修改 | 1659 → 1530 | 等待算子任务完成。仅删除了 Provider 不创建算子的过时注释。 |
| `HasImportedTransportKey` | 修改 | 1843 → 1713 | 判断导入项是否携带 Key，覆盖普通 Slice 和 Device URMA、Host RDMA 的 Provider 池。 |
| `ImportForTransportPrecheck` | 修改 | 1849 → 1720 | 解析导入项的 Key，跳过同机 SHM，按选卡结果取出对应的池 Key 并缓存。 |
| `ImportForTransport` | 修改 | 1891 → 1776 | 合并两次导入的参数构造。Entity 提供端点，Slice 补 Key，首次 Prepare，后续 UpdateRankOptions。 |
| `InitProviderService` | 修改 | 2060 → 1956 | 保留 RDMA Provider 的控制服务，移除独立 URMA 服务的创建分支。 |
| `InitTransManager` | 修改 | 2084 → 1976 | 独立 URMA 进入 Compose，Provider 开全部可见卡，Proxy 用指定卡，RDMA 保留原分流。 |
| `InitDataOperator` | 修改 | 2154 → 2029 | 仍有专用服务的 Provider 跳过算子，其余创建算子，并判断 950 Proxy 的本地 SHM 路径。 |
| `GetPoolSegment` | 新增 | — → 2077 | 仅当 DRAM 段属于 Host 组合池时才返回它，集中处理类型和角色判断。 |
| `QueryDataLinkStates` | 修改 | 2257 → 2096 | Provider 按导入的可准备对端查链路，Proxy 按池查实时协议，RDMA 服务仍自行查询。 |
| `CanReachDataOperators` | 修改 | 2285 → 2129 | 按角色汇总实际可用协议，并结合本地配置返回可达类型。 |
| `ReleaseResources` | 修改 | 2382 → 2205 | 独立 transport 先关设备再释放内存。关闭或服务清理失败时保留关联资源。 |
| `PrepareDeviceProviderLinks` | 删除 | 812 → — | 原来单独准备 Proxy 到 Provider 的连接参数，现并入 ImportForTransport。 |
| `ConnectProviderPeers` | 删除 | 975 → — | 原来用 Provider 专属客户端连其他 Provider，现按统一的 rank 路由建链。 |
| `PrepareProviderPeerOptions` | 删除 | 1028 → — | 原来为 Provider 互连组装客户端参数，现由统一导入和多卡选卡完成。 |
| `ImportForTransportManager` | 删除 | 1062 → — | 原来只按 Entity 信息准备 transport，现对应 ImportForTransport(false)。 |
| `IsImportedProvider` | 删除 | 1228 → — | 原来判断某 rank 是否是已导入的 Provider，供旧客户端分流使用。 |
| `RemoveProviderRanks` | 删除 | 1273 → — | 原来分别清理 Provider 主动客户端和被动服务，现按实际持有的管理器移除。 |
| `IsStandaloneRdmaOnly` | 删除 | 1373 → — | 原来识别独立 RDMA 配置，相关分支已收进初始化流程。 |
| `IsStandaloneTransportPath` | 删除 | 1381 → — | 原来判断是否走独立传输路径，初始化时直接按部署方式处理。 |
| `GetUrmaProvider` | 删除 | 1423 → — | 原来取出 URMA 专用 Provider 服务执行拷贝，现走数据算子。 |
| `ProviderCopyOptions` | 删除 | 1430 → — | 原来为专用 Provider 拷贝封装 stream 和 flags，现复用通用参数。 |
| `IsStandaloneShmUrmaEnabled` | 删除 | 2200 → — | 原来判断本地 SHM 能否使用 URMA，条件移入 InitDataOperator。 |
| `QueryProviderLinkStates` | 删除 | 2220 → — | 原来合并主动客户端和服务端的链路状态，现由 QueryDataLinkStates 统一查询。 |
| `ProviderReachTypes` | 删除 | 2241 → — | 原来按主动和被动连接分别计算协议，现合入 CanReachDataOperators。 |
| `ReleaseProviderTransport` | 删除 | 2353 → — | 原来先关主动客户端再停服务，现由 ReleaseResources 按资源类型处理。 |

</details>

<details>
<summary><code>hybm_data_op_device_urma.cpp</code> · 4 项</summary>

`src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `Initialize` | 修改 | 59 → 53 | 初始化拷贝算子。多卡 Provider 只做池间拷贝，跳过 HBM 中转区分配。 |
| `FreeSwapMemory` | 修改 | 139 → 134 | 先反注册中转区。失败后若仍有注册就保留内存，确认无残留才释放。 |
| `CopyWithSwap` | 修改 | 797 → 795 | 用单卡 DeviceUrma 的在途计数判断失败后中转块能否复用。 |
| `UsesProxy` | 删除 | 38 → — | 原来通过类型转换识别旧 Proxy，旧类型移除后删除该判断。 |

</details>

### 6.2 内存段与共享池

`hybm_conn_based_provider.cpp` 中有 22 个同名函数移到 `hybm_conn_based_segment.cpp`。表中的「迁移」表示逻辑沿用，「迁改」表示搬迁时也改了实现或签名。这两类的旧行号都指向原文件。

<details>
<summary><code>hybm_conn_based_segment.cpp</code> · 28 项</summary>

`src/hybm/csrc/mm/hybm_conn_based_segment.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `AllocLocalMemory` | 修改 | 204 → 214 | 统一检查容量和对齐。Provider 登记已有池的 GVA 到主机地址映射，普通段调用 MapSlice。 |
| `Export` | 修改 | 274 → 258 | 导出池描述，只有 memfd 模式才带本地文件描述符，其余填写 -1。 |
| `Import` | 修改 | 366 → 350 | 独立池路径跳过自身和非 Provider 条目，Proxy 和 Provider 共用 ImportHostProvider。 |
| `FreeMemory` | 修改 | 542 → 509 | 回收段的映射并清空本地 VA 指针，池的清理集中在释放映射流程。 |
| `ReleaseProviderMapping` | 迁移 | 57 → 817 | 撤销池映射。普通地址恢复成不可访问的预留区，56 位 GVA 模式直接解除映射。 |
| `GetProviderShmFilePath` | 迁改 | 76 → 836 | 按大页配置选目录，拼出 Provider 共享文件路径。 |
| `OpenProviderShm` | 迁改 | 86 → 846 | 打开有名共享文件并读取元数据，文件缺失或长度为零时报告尚未就绪。 |
| `ProviderShmFile::ReadMetadata` | 新增 | — → 864 | 用 fstat 获取文件大小、设备号和 inode，限制实际映射长度。 |
| `OpenProviderMemfd` | 迁改 | 129 → 883 | 根据对端 PID 和 fd 打开 memfd，再读取映射所需的文件信息。 |
| `OpenLocalProviderPool` | 迁改 | 230 → 893 | 按描述打开 memfd，或按大页可用性依次尝试两个文件目录并重试。 |
| `GetLocalProviderPoolPath` | 迁改 | 238 → 924 | 根据存储方式定位同机 Provider 池，供打开和校验时使用。 |
| `UnlinkProviderShmFile` | 迁移 | 247 → 933 | 清理由本进程创建的有名共享文件。 |
| `TryLocalUrmaBatch` | 迁移 | 270 → 945 | Proxy 检查整批地址是否都在同机池内，满足条件就转成本地地址交给 URMA 拷贝引擎。 |
| `UnmapLocalProviderRegionAsReserved` | 迁移 | 322 → 997 | 释放本地拷贝引擎、撤销设备注册和池映射，成功后清空基址及大小。 |
| `CloseImportedShmFd` | 迁移 | 347 → 1022 | 关闭导入时持有的同机共享文件描述符并复位。 |
| `TeardownLocalProviderShm` | 迁移 | 356 → 1031 | 撤销同机池映射，成功后关闭导入的 fd 并重置本地 Provider rank。 |
| `PreOpenLocalProviderShm` | 迁移 | 369 → 1044 | 提前打开需要映射的同机池，为后续导入准备文件和元数据。 |
| `ProviderShmFile::~ProviderShmFile` | 迁移 | 386 → 1061 | 临时文件对象析构时关闭仍由它持有的 fd。 |
| `ImportHostProvider` | 迁改 | 396 → 1071 | 两种角色都登记对端池描述并标为 ProviderPool。只有同机 SHM 的 Proxy 执行映射。 |
| `VerifyMappedProviderShm` | 迁改 | 456 → 1121 | 按实际使用的大页目录查文件身份，判断现有映射是否仍指向同一个池。 |
| `MapLocalProviderShmInternal` | 迁改 | 479 → 1145 | 先拒绝低于本 rank 窗口起点的 GVA，再映射同机池、登记地址并保存本地 Provider 状态。 |
| `RegisterLocalShmForUrma` | 迁改 | 549 → 1213 | 把 950 独立 URMA 的同机池映射注册到设备，去掉未使用的导出信息参数。 |
| `ClassifyGvaLocked` | 迁移 | 569 → 1233 | 在持锁情况下判断单个 GVA 属于本地池、远端池还是未知范围。 |
| `GetAddressScope` | 迁移 | 618 → 1282 | 为单地址查询加读锁，返回地址归属。 |
| `ClassifyGvaBatch` | 迁移 | 626 → 1290 | 一次持锁对一批 GVA 分类，供批量拷贝选择路径。 |
| `AcquireProviderShm` | 迁改 | 769 → 1347 | 通过公共 CreateFile 取得带独占锁的池文件。 |
| `MapProviderShm` | 迁改 | 822 → 1365 | 按配置选择 memfd 或文件映射，保存本地池基址、大小和共享方式。 |
| `ImportProviderPools` | 删除 | 416 → — | 原来单独导入其他 Provider 的池描述，现由 Import 和 ImportHostProvider 共用处理。 |

</details>

<details>
<summary><code>hybm_conn_based_segment.h</code> · 2 项</summary>

`src/hybm/csrc/mm/hybm_conn_based_segment.h`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `GetImportedProviderRanks` | 新增 | — → 186 | 返回已导入 Provider 的 rank 快照，查询链路时无需复制全部池描述。 |
| `GetProviderMemfdFd` | 删除 | 221 → — | 原来返回待导出的 memfd 描述符，判断已内联到 Export。 |

</details>

<details>
<summary><code>hybm_host_shm_segment.cpp</code> · 5 项</summary>

`src/hybm/csrc/mm/hybm_host_shm_segment.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `HybmHostShmSegment::GetShmFilePath` | 修改 | 358 → 344 | 普通 Host SHM 段也使用公共目录选择逻辑。 |
| `HybmHostShmSegment::MapLocalShm` | 修改 | 402 → 350 | 用公共 memfd 和文件映射工具建立本地 SHM，保留本段的回退策略。 |
| `HybmHostShmSegment::OpenImportedShmFd` | 修改 | 502 → 389 | 复用公共路径和打开逻辑获取对端共享内存 fd。 |
| `HybmHostShmSegment::TryMapLocalMemfdWithFallback` | 删除 | 364 → — | 原来封装 memfd 映射失败后的回退，现由 MapLocalShm 组织。 |
| `HybmHostShmSegment::TryMapLocalMemfd` | 删除 | 372 → — | 原来在普通段内创建并映射 memfd，现复用 HostShmPool::TryMapMemfd。 |

</details>

<details>
<summary>已删除 · <code>hybm_conn_based_provider.cpp</code> · 8 项</summary>

`src/hybm/csrc/mm/hybm_conn_based_provider.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `GetProviderMemfdPath` | 删除 | 123 → — | 原来拼接对端 memfd 路径，改由 HostShmPool::MemfdPath 生成。 |
| `OpenProviderShmWithRetry` | 删除 | 161 → — | 原来按单一路径重试打开池文件，现由 OpenLocalProviderPool 统一处理重试。 |
| `OpenLocalProviderShm` | 删除 | 193 → — | 原来按大页可用性轮询两个目录，现合入 OpenLocalProviderPool。 |
| `MapProviderShmAt` | 删除 | 259 → — | 原来在指定地址映射池，现交给 HostShmPool::Map。 |
| `OpenAndLockLocalShm` | 删除 | 683 → — | 原来打开并独占锁定本地共享文件，改由公共 CreateFile 处理。 |
| `CleanupStaleLocalShm` | 删除 | 702 → — | 原来清理上次残留的共享文件，改由 CreateFile 检查文件锁后清理。 |
| `MapInterleavedProviderShm` | 删除 | 727 → — | 原来单独处理 NUMA 交错映射，现通过公共映射参数选择。 |
| `CreateProviderMemfd` | 删除 | 793 → — | 原来单独创建 Provider memfd，改用公共 TryMapMemfd。 |

</details>

<details>
<summary><code>hybm_host_shm_util.cpp</code> · 7 项</summary>

`src/hybm/csrc/common/hybm_host_shm_util.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `Directory` | 新增 | — → 151 | 按是否使用大页选择共享文件目录，供两类 Host 内存段共用。 |
| `MemfdPath` | 新增 | — → 156 | 用进程号和文件描述符拼出对端 memfd 的 /proc 路径。 |
| `OpenPeer` | 新增 | — → 161 | 打开对端共享文件，处理对端尚未建好文件时的重试。 |
| `CreateFile` | 新增 | — → 178 | 独占创建并加锁，只有能锁住旧文件才会清理它并重试。 |
| `MapFile` | 新增 | — → 217 | 设置文件大小，按需预分配，再把文件映射到指定地址。 |
| `TryMapMemfd` | 新增 | — → 244 | 创建并映射 memfd，按参数选择大页和 NUMA 交错布局。 |
| `Map` | 新增 | — → 267 | 执行指定地址的共享映射，集中处理交错分配。 |

</details>

### 6.3 选卡与多卡管理

Proxy 在导入时选对端卡，Provider 在 `PrepareRanks` 里给每个对端分配本地卡。下文的首卡是用户可见的 0 号卡，物理号可以不同。

<details>
<summary>新增 · <code>urma_card_selector.cpp</code> · 8 项</summary>

`src/hybm/csrc/transport/common/urma_card_selector.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `IsCardList` | 新增 | — → 21 | 通过标记识别私有数据中是否装有 Provider 的卡列表。 |
| `DecodeCards` | 新增 | — → 26 | 校验并拆解卡列表，还原各卡物理号和单卡端点信息。 |
| `SelectProviderCard` | 新增 | — → 49 | 先筛可达卡，优先物理号相同的卡，否则用发起方 rank 对候选数取余。 |
| `SelectMemoryKey` | 新增 | — → 71 | 按每段长度定位目标卡的 MR Key，拒绝越界或格式错误的分段。 |
| `EncodeCards` | 新增 | — → 101 | 把各卡物理号和端点私有数据编码成一份 Provider Entity 数据。 |
| `ProjectPeerCard` | 新增 | — → 118 | Proxy 选出可达的 Provider 卡，用单卡端点替换完整列表，并记住索引和卡数。 |
| `CardSelection::SelectPoolKey` | 新增 | — → 140 | 校验组合 Key 的外层格式，按 Entity 选定的索引取出同一张卡的池 Key。 |
| `SelectMatchedCards` | 新增 | — → 161 | Provider 遇到另一 Provider 时固定首卡对首卡，遇到 Proxy 时按可达性和物理号选本地卡。 |

</details>

<details>
<summary>新增 · <code>multi_device_transport_manager.cpp</code> · 38 项</summary>

`src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `DeviceContext::DeviceContext` | 新增 | — → 29 | 保存调用线程原先的设备上下文，供跨卡操作结束后恢复。 |
| `DeviceContext::~DeviceContext` | 新增 | — → 33 | 离开作用域时恢复原设备上下文。 |
| `DeviceContext::Switch` | 新增 | — → 39 | 切换到目标卡的 ACL 上下文，并刷新 HCOMM 当前设备。 |
| `OpenCard` | 新增 | — → 60 | 打开一张卡的 DeviceUrma 管理器，记录物理号、逻辑号和上下文。 |
| `~MultiDeviceTransportManager` | 新增 | — → 83 | 对象销毁时尝试关闭所有已打开的设备。 |
| `OpenDevice` | 新增 | — → 90 | 枚举可见 NPU，逐卡打开，任一卡失败就回收已打开的卡。 |
| `ForEachCard` | 新增 | — → 128 | 依次切换上下文并执行传入操作，遇到首个错误就返回。 |
| `CloseDevice` | 新增 | — → 142 | 先取路由快照并移除所有 rank，移除失败就保留设备，成功才加独占锁逐卡关闭。 |
| `CloseDeviceLocked` | 新增 | — → 163 | 尝试关闭所有卡并释放各卡映射，任一步失败都保留台账，全部成功才清空路由和设备。 |
| `Binding::Register` | 新增 | — → 196 | 按需把 Host 池映射到当前卡，再注册 MR，记录映射和注册是否仍存在。 |
| `Binding::Release` | 新增 | — → 216 | 先反注册 MR，再撤销本层建立的设备映射，失败时保留未完成的状态。 |
| `RollbackRegistrationLocked` | 新增 | — → 239 | 注册中途失败时，从失败卡开始逆序释放，返回是否已全部撤销。 |
| `RegisterMemoryRegion(mr)` | 新增 | — → 254 | 未指定设备地址的入口，传入 0 复用双参数注册流程。 |
| `RegisterMemoryRegion(mr, deviceVa)` | 新增 | — → 259 | 按主机地址建记录，逐卡注册同一块池，可复用已有 DVA，回滚不完整时保留记录。 |
| `UnregisterMemoryRegion` | 新增 | — → 303 | 逐卡解除指定地址的注册和映射，全部成功才删除记录。 |
| `QueryHasRegistered` | 新增 | — → 318 | 向首卡查询整个地址范围是否已注册。 |
| `RetainsRegistration` | 新增 | — → 324 | 检查地址是否还在多卡注册表中，包括回滚未清完的记录。 |
| `GetNic` | 新增 | — → 330 | 返回首卡的 NIC，供 Entity 导出。 |
| `GetPrivateData` | 新增 | — → 340 | 把所有卡的端点打包为一份私有数据，供对端选卡。 |
| `QueryMemoryKey` | 新增 | — → 346 | 逐卡查同一地址的 Key。单卡保留原格式，多卡为每段加上字数再拼接。 |
| `UpdateMemoryKey` | 新增 | — → 368 | 按长度拆开每张卡的 Key，更新其中的地址后写回原位置。 |
| `Prepare` | 新增 | — → 393 | 首次准备入口，要求各卡对分到的 rank 执行 Prepare。 |
| `UpdateRankOptions` | 新增 | — → 398 | 后续导入入口，按相同分组逻辑更新各卡的 rank 参数。 |
| `RollbackPreparedCardsLocked` | 新增 | — → 403 | 某卡准备失败时，撤销本轮在已处理卡上新建的 rank，保留已有路由。 |
| `PrepareRanks` | 新增 | — → 425 | 匹配对端、按本地卡分组并调用单卡准备或更新，全部成功后写入 rank 路由。 |
| `RemoveRanks` | 新增 | — → 464 | 逐 rank 找卡移除，成功且路由未变才删记录，失败保留路由并继续处理其他 rank。 |
| `Dispatch` | 新增 | — → 499 | 按 rank 找到 Provider 路由，释放读锁、切卡，再调用传入的单卡成员函数。 |
| `GetConnectedProtocols` | 新增 | — → 518 | 按路由切卡查询实际连接协议，找不到路由或切换失败就返回空集合。 |
| `ConnectRank` | 新增 | — → 536 | 按准备好的路由切卡，调用单卡 ConnectRank，缺少路由就报未连接。 |
| `ReadRemote` | 新增 | — → 552 | 经 Dispatch 从远端 Provider 同步读到本地。 |
| `WriteRemote` | 新增 | — → 557 | 经 Dispatch 把本地数据同步写到远端 Provider。 |
| `ReadRemoteAsync` | 新增 | — → 562 | 按路由提交异步远端读，完成由后续同步确认。 |
| `WriteRemoteAsync` | 新增 | — → 567 | 按路由提交异步远端写，完成由后续同步确认。 |
| `Synchronize` | 新增 | — → 572 | 切到对应卡，等待指定 Provider 的异步操作完成。 |
| `SynchronizeRanks` | 新增 | — → 577 | Provider 主动操作集中在首卡，一次等待指定的一组 rank。 |
| `WriteRemoteBatchAsync` | 新增 | — → 595 | 把发往同一 Provider 的一批写描述符交给对应卡。 |
| `ReadRemoteBatchAsync` | 新增 | — → 600 | 把来自同一 Provider 的一批读描述符交给对应卡。 |
| `TransferRemoteBatchAsync` | 新增 | — → 605 | 校验每组包含本端且远端有 Provider 路由，再由首卡提交。出现未处理项时先同步已提交部分再报错。 |

</details>

<details>
<summary>新增 · <code>multi_device_transport_manager.h</code> · 1 项</summary>

`src/hybm/csrc/transport/multi_device/multi_device_transport_manager.h`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `SupportsHbmSwap` | 新增 | — → 29 | 返回 false，告诉算子多卡 Provider 无需创建 HBM 中转区。 |

</details>

### 6.4 Compose 与单卡 URMA

`TransportOptions` 的 `standalone` 表示独立部署，`allVisibleDevices` 表示管理全部可见卡。`TransportPrivateData::phyDevId` 携带物理号，`URMA_CARD_LIST_MAGIC` 标识卡列表。

<details>
<summary><code>compose_transport_manager.cpp</code> · 9 项</summary>

`src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `CreateUrmaTransport` | 修改 | 52 → 52 | 按 allVisibleDevices 选择 MultiDevice 或单卡 DeviceUrma，取消旧 Proxy 专用实现。 |
| `OpenTransport` | 修改 | 207 → 207 | 打开独立单卡 URMA 时缓存本地物理卡号，供后续匹配对端。 |
| `CloseDevice` | 修改 | 299 → 303 | 独立模式关闭失败时保留状态。正常关闭时重置物理号并清空选卡记录。 |
| `RetainsRegistration` | 新增 | — → 388 | 查询下层管理器是否仍持有该地址的注册，供上层决定能否释放内存。 |
| `SelectPeerCard` | 新增 | — → 448 | 导入 Entity 时为单卡 Proxy 选定 Provider 端点，按 rank 保存卡索引。 |
| `SelectPeerMemoryKey` | 新增 | — → 468 | 导入 Slice 时按已保存的索引提取池 Key，确保端点和 MR 属于同一张卡。 |
| `GetTransportPrepareOptions` | 修改 | 429 → 482 | 按协议拆分准备参数，为已选卡的 rank 设置 isProvider，供单卡层确定建链角色。 |
| `RemoveRanks` | 修改 | 492 → 550 | 下层成功移除 rank 后同步删除该 rank 的选卡结果。 |
| `GetLiveProtocols` | 新增 | — → 620 | 只查询候选协议对应的底层管理器，汇总当前仍连通的协议位。 |

</details>

<details>
<summary><code>device_urma_transport_manager.cpp</code> · 19 项</summary>

`src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `ParsePrivateDataToEndpointDesc` | 修改 | 238 → 241 | 解析匹配的端点。选卡探测中不匹配很常见，相关日志由 ERROR 调成 DEBUG。 |
| `InitLocalDeviceInfoLocked` | 修改 | 479 → 482 | 改用公共设备信息函数取得用户号、物理号和拓扑信息，去掉重复查询。 |
| `CanConnectPeer` | 修改 | 901 → 815 | 检查对端描述能否解析，并要求本地恰好有一个匹配端点，避免选到歧义链路。 |
| `OpenDevice` | 修改 | 930 → 839 | 独立模式先选用户设备并刷新 HCOMM，Provider 的非首卡只作被动端。 |
| `CloseDevice` | 修改 | 1330 → 1253 | 独立单卡 Proxy 正常关闭前逐个移除远端，失败时返回并保留后续清理机会。 |
| `RegisterMemoryRegion(mr)` | 修改 | 1579 → 1523 | 单参数入口转调双参数重载，传 0 表示未指定 DVA，由后者持锁。 |
| `RegisterMemoryRegion(mr, deviceVa)` | 新增 | — → 1528 | 持锁注册 MR，允许多卡层传入该卡的 DVA，也支持按原逻辑查找映射。 |
| `RetainsRegistration` | 新增 | — → 1675 | 检查本地注册表中是否仍有该基址，供关闭或注册回滚失败时判断。 |
| `Prepare(options, channelPort)` | 修改 | 2017 → 1959 | 准备每个对端时传递完整 rank 参数，使下层能拿到对端角色。 |
| `PreparePeerChannelsLocked` | 修改 | 2068 → 2010 | 解析端点，判断能否复用已有通道，需要新建时带上对端角色构造描述。 |
| `BuildPeerChannelDesc` | 修改 | 2096 → 2039 | Proxy 对 Provider 做客户端。Provider 互连及融合部署由较大 rank 做客户端。 |
| `CreatePeerChannelsLocked` | 修改 | 2117 → 2061 | 直接按上层构造好的描述创建通道，角色判断移出创建函数。 |
| `RemoveRanks` | 修改 | 2257 → 2200 | 独立模式移除前轮询在途计数，超时返回 BM_TIMEOUT，融合路径保留原故障处理。 |
| `EnableStandaloneLifecycle` | 删除 | 808 → — | 原来单独设置独立和被动标记，现由 OpenDevice 根据参数确定。 |
| `OpenDeviceOnUserDevice` | 删除 | 828 → — | 原来先选择用户设备再打开，现合入 OpenDevice。 |
| `WaitRankReady` | 删除 | 843 → — | 原来为专用握手等待指定 rank 就绪，现使用通用通道就绪流程。 |
| `CleanupComplete` | 删除 | 923 → — | 原来查询单卡清理是否完成，现通过关闭结果和按地址的注册状态判断。 |
| `RegisterMappedHostMemory` | 删除 | 1585 → — | 原来为已映射 Host 内存提供专用入口，现使用带 DVA 的注册重载。 |
| `RegisterMemoryRegionLocked` | 删除 | 1593 → — | 原来执行持锁后的实际注册工作，现并入双参数 RegisterMemoryRegion。 |

</details>

<details>
<summary><code>urma_topo_manager.cpp</code> · 1 项</summary>

`src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `UrmaTopoManager::GetLocalId` | 修改 | 604 → 604 | 读取拓扑的本地 ID，改为 const，允许可达性检查在只读上下文调用。 |

</details>

<details>
<summary><code>device_kernel_helper.h</code> · 1 项</summary>

`src/hybm/csrc/transport/common/device_kernel_helper.h`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `InitLocalDeviceInfo` | 修改 | 164 → 164 | 读取本机设备拓扑时可同时返回用户设备号，供单卡管理器识别当前设备。 |

</details>

<details>
<summary><code>hybm_transport_manager.cpp</code> · 1 项</summary>

`src/hybm/csrc/transport/protocol/hybm_transport_manager.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `RegisterMemoryRegion(mr, deviceVa)` | 新增 | — → 46 | 为显式 DVA 增加默认入口。传 0 沿用单参数注册，其他地址由支持该能力的实现处理。 |

</details>

<details>
<summary><code>hybm_transport_manager.h</code> · 4 项</summary>

`src/hybm/csrc/transport/protocol/hybm_transport_manager.h`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `GetConnectedMask` | 新增 | — → 88 | 把某 rank 的已连接协议合并成位掩码，供 Compose 和 Entity 筛选。 |
| `CanConnectPeer` | 新增 | — → 115 | 提供端点可达性检查接口，默认放行，DeviceUrma 覆盖具体匹配规则。 |
| `RetainsRegistration` | 新增 | — → 121 | 提供按地址检查残留注册的接口，默认返回 false。 |
| `SupportsHbmSwap` | 新增 | — → 127 | 提供 HBM 中转能力查询，默认支持，多卡 Provider 覆盖为不支持。 |

</details>

### 6.5 SMEM 与 Store 退组

沿 `SmemBmEntry::Leave` → `HandleControlLeave` → `Checkout` → `OnControlAck` → `DrivePendingTransitions` 看。Store 负责等对端的清理结果，设备侧的在途 IO 由各对端的 `RemoveRanks` 等待。

<details>
<summary><code>smem_bm_entry.cpp</code> · 4 项</summary>

`src/smem/csrc/smem_bm/smem_bm_entry.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `Uninitialize` | 修改 | 225 → 225 | 已入组或上次退出未确认时尝试 Leave，仍未确认就返回 false，保留注册内存。 |
| `Join` | 修改 | 280 → 281 | 等待晋升超时时按角色发起退组回滚，记录未获确认的结果。 |
| `Leave` | 修改 | 344 → 347 | 根据角色选择是否等待移除确认。需要确认却连不上 Store 时返回错误，确认后清除挂起标志。 |
| `NeedsRemovalAck` | 新增 | — → 492 | 仅独立部署且启用 Device URMA 的 Provider 返回 true，Proxy 和融合角色沿用普通 Leave。 |

</details>

<details>
<summary><code>smem_group_manager.h</code> · 1 项</summary>

`src/smem/csrc/config_store/smem_group_manager.h`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `SmemGroupManager::Leave(bool)` | 声明 | 36 → 36 | 组管理器的退组接口增加 waitForRemoval，默认 false，原调用方无需传参。 |

</details>

<details>
<summary><code>smem_tcp_config_store.cpp</code> · 1 项</summary>

`src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `TcpConfigStore::Leave` | 修改 | 244 → 244 | 把调用方的等待选项编码进发往 Store 的 Leave 请求。 |

</details>

<details>
<summary><code>smem_message_packer.cpp</code> · 2 项</summary>

`src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `SmemMessage::PackLeave` | 修改 | 420 → 420 | 只有请求等待时才附加 drain 字段，普通 Leave 沿用原格式。 |
| `SmemMessage::UnpackLeave` | 修改 | 428 → 431 | 从 Leave 解析 rank 和等待标记，兼容旧消息并拒绝未知附加字段。 |

</details>

<details>
<summary><code>smem_tcp_config_store_server.cpp</code> · 1 项</summary>

`src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `AccStoreServer::HandleControlLeave` | 修改 | 1992 → 1992 | 解析等待标记并执行 Checkout，注册回复函数，根据回调结果向退出方返回成功或超时。 |

</details>

<details>
<summary><code>smem_tcp_config_store_server.h</code> · 1 项</summary>

`src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.h`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `AccStoreServer::ReplyWithMessage(…, const std::string &)` | 声明 | 212 → 212 | 字符串回复重载改为静态函数，延迟回调只需保存请求上下文即可回复退出方。 |

</details>

<details>
<summary><code>smem_group_manager_server.cpp</code> · 10 项</summary>

`src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `AdmitJoinLocked` | 修改 | 205 → 206 | 接收入组前检查该 rank 是否还在等待退组确认，防止同一 rank 提前重入。 |
| `MarkRankReconnected` | 修改 | 337 → 342 | 忽略仍在退组的 rank 的重连通知，防止它重新进入可用状态。 |
| `Checkout` | 修改 | 401 → 410 | 发布退组并取已连接对端。需等待时按退出 rank 保存对端和截止时间，重试时检查上次是否已补齐。 |
| `ReplyAfterRemoval` | 新增 | — → 463 | 有等待记录就保存回复函数并唤醒驱动线程，没有等待记录就立即回调成功。 |
| `ApplyLinkStateReportLocked` | 修改 | 570 → 616 | 忽略正在退组的 rank 发来的链路状态报告，防止恢复旧关系。 |
| `DrivePendingTransitions` | 修改 | 857 → 907 | 对端全部确认就删除记录并回成功。超时只取走回调并回失败，保留未确认列表。回调在锁外执行。 |
| `OnControlAck` | 修改 | 958 → 1029 | 成功的 REMOVE_ACK 必须匹配退出 rank、发送方和非零请求号，才划掉该对端，最后一个确认唤醒驱动。 |
| `OnLinkBroken` | 修改 | 1043 → 1128 | 清除断链 rank 自己发起的等待记录，不能替它向其他退出者确认成功。 |
| `SendBatchAddRemove` | 修改 | 1093 → 1179 | 发送 REMOVE 前把实际请求号记到对应对端，供 ACK 回来时核对。 |
| `Stop` | 修改 | 1366 → 1453 | 等待驱动线程退出后清空待回复的退组记录。 |

</details>

<details>
<summary><code>smem_bm_entry_manager.cpp</code> · 1 项</summary>

`src/smem/csrc/smem_bm/smem_bm_entry_manager.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `SmemBmEntryManager::Destroy` | 修改 | 494 → 494 | 逐个检查 Entry 的清理结果，遇到未确认的退组就返回 false，阻止继续销毁。 |

</details>

<details>
<summary><code>smem_bm.cpp</code> · 2 项</summary>

`src/smem/csrc/smem_bm/smem_bm.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `smem_bm_uninit` | 修改 | 174 → 174 | 先检查所有 Entry 能否销毁，失败时停止卸载，保留运行环境。 |
| `smem_bm_destroy` | 修改 | 763 → 764 | 单个 Entry 清理未完成时直接返回，保留对象供后续重试。 |

</details>

### 6.6 master 删除的独立 URMA 控制通道

以下各表说明旧函数原来做什么。原来的会话握手由入组信息交换和通用建链流程接替，逐卡资源交给 MultiDevice，退组确认交给 Store。RDMA 的 Provider 服务仍保留。

<details>
<summary>已删除 · <code>urma_provider_control_server.cpp</code> · 30 项</summary>

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `Session::~Session` | 删除 | 28 → — | 会话销毁时关闭对应的控制连接。 |
| `~UrmaProviderControlServer` | 删除 | 33 → — | 销毁服务对象时停止监听并清理资源。 |
| `Init` | 删除 | 37 → — | 打开配置的设备，创建监听 socket 并生成 Provider 控制地址。 |
| `RegisterMemory` | 删除 | 78 → — | 把本地 Host 池注册到各张 Provider 卡，供对端访问。 |
| `Start` | 删除 | 97 → — | 检查监听端口和每张卡的池注册均已就绪，再启动接入线程。 |
| `Send` | 删除 | 109 → — | 按会话串行发送控制消息，受操作截止时间限制。 |
| `AcceptLoop` | 删除 | 115 → — | 循环接收新控制连接，安排握手处理。 |
| `HandleClient` | 删除 | 148 → — | 处理单个客户端的握手和后续静默通知，结束时收尾。 |
| `AcceptPeerSession` | 删除 | 176 → — | 接收 HELLO，为通过校验的 rank 建立会话。 |
| `ValidHelloMessage` | 删除 | 194 → — | 检查 HELLO 类型、对端身份和建链参数是否有效。 |
| `PeerSessionRejected` | 删除 | 201 → — | 判断会话是否应被拒绝，防止已移除的连接重新生效。 |
| `CollectConnectableCards` | 删除 | 212 → — | 枚举可与对端端点匹配的本地卡。 |
| `SelectCard` | 删除 | 223 → — | 在可达卡中按物理号和发起方 rank 选定一张卡。 |
| `PrepareOffer` | 删除 | 237 → — | 用选中卡的端点和池 Key 组装 OFFER，发给发起方。 |
| `FinalizeHandshake` | 删除 | 266 → — | 等待对端 READY，回复 ACK，握手完成后标记会话可用。 |
| `ServeQuiesceLoop` | 删除 | 297 → — | 在控制连接上等待 QUIESCED 或连接结束，推动会话清理。 |
| `DrainPeerSession` | 删除 | 324 → — | 停止该 rank 的新提交，清理单卡资源并记录静默结果。 |
| `RemoveRanks` | 删除 | 335 → — | 向相关会话发 DRAIN，等待静默或会话结束，再按结果释放资源。 |
| `RemoveEndedSession` | 删除 | 380 → — | 重连前复查并清理同 rank 已结束的旧会话。 |
| `ReleaseSession` | 删除 | 403 → — | 释放指定会话持有的单卡连接和相关记录。 |
| `GetConnectedProtocols` | 删除 | 424 → — | 按会话和底层通道状态返回该 rank 的连通协议。 |
| `GetPeerRanks` | 删除 | 442 → — | 列出服务端已记录的对端 rank，供链路状态查询。 |
| `CleanupCards` | 删除 | 450 → — | 逐卡关闭设备，处理尚未完全释放的资源。 |
| `CheckCopyOptions` | 删除 | 464 → — | 检查 Provider 拷贝方向、流和标志是否满足同步池间拷贝要求。 |
| `DataCopy` | 删除 | 479 → — | 判定本地端和远端池，调用主动客户端完成一笔 G2G 读写。 |
| `BatchDataCopy` | 删除 | 516 → — | 校验并组织多笔 Provider 间的拷贝，交给主动客户端。 |
| `SubmitPeerBatch` | 删除 | 557 → — | 提交按对端分组的批量操作并处理同步结果。 |
| `RegisterPeerPool` | 删除 | 588 → — | 复用首卡的设备地址，为额外的主动客户端注册本地源池。 |
| `Stop` | 删除 | 606 → — | 停止监听和会话处理，回收连接及卡资源。 |
| `CleanupComplete` | 删除 | 634 → — | 报告服务是否清理完毕，供 Entity 判断能否释放池。 |

</details>

<details>
<summary>已删除 · <code>urma_provider_control_server.h</code> · 2 项</summary>

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `GetControlUrl` | 删除 | 41 → — | 返回旧握手使用的 Provider 控制地址。 |
| `Session::Session` | 删除 | 55 → — | 创建会话并保存接入的控制 socket。 |

</details>

<details>
<summary>已删除 · <code>urma_provider_device.cpp</code> · 6 项</summary>

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `UrmaProviderDevice` | 删除 | 18 → — | 构造时创建一个单卡 DeviceUrma 管理器。 |
| `~UrmaProviderDevice` | 删除 | 20 → — | 析构时尝试关闭设备，清理失败就保留单卡管理器。 |
| `Open` | 删除 | 32 → — | 按用户设备号打开卡并保存对应的设备上下文。 |
| `RegisterMemory` | 删除 | 57 → — | 在该卡上映射和注册 Host 池，记录设备地址。 |
| `Close` | 删除 | 83 → — | 关闭单卡 transport，再回收由该卡持有的映射。 |
| `CleanupComplete` | 删除 | 117 → — | 检查单卡资源是否已全部释放。 |

</details>

<details>
<summary>已删除 · <code>urma_provider_device.h</code> · 8 项</summary>

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `UrmaProviderDevice(const UrmaProviderDevice &)` | 删除 | 22 → — | 禁用设备对象的拷贝构造，避免复制资源所有权。 |
| `operator=` | 删除 | 23 → — | 禁用设备对象的拷贝赋值。 |
| `Transport()` | 删除 | 28 → — | 返回可修改的单卡 transport 引用。 |
| `Transport() const` | 删除 | 32 → — | 返回只读单卡 transport 引用，供状态查询。 |
| `GetPhysicalId` | 删除 | 36 → — | 取得该卡物理号，供服务端匹配对端。 |
| `GetContext` | 删除 | 40 → — | 取出该卡上下文，供控制线程切换设备。 |
| `GetMappedHostAddress` | 删除 | 44 → — | 取出 Host 池在该卡的设备地址，供主动客户端复用。 |
| `IsMemoryRegistered` | 删除 | 48 → — | 查询该卡是否仍持有池注册。 |

</details>

<details>
<summary>已删除 · <code>urma_provider_protocol.cpp</code> · 6 项</summary>

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `Append` | 删除 | 28 → — | 把字段追加到独立控制协议的消息缓冲区。 |
| `Read` | 删除 | 33 → — | 按偏移和长度从控制报文读取一个字段。 |
| `Invalid` | 删除 | 40 → — | 记录报文解析失败原因并返回错误。 |
| `UrmaProviderDeadline` | 删除 | 46 → — | 为一轮控制协议操作计算截止时间。 |
| `SendUrmaProviderMessage` | 删除 | 51 → — | 编码握手或退组消息并在截止时间内发往控制连接。 |
| `ReceiveUrmaProviderMessage` | 删除 | 94 → — | 在截止时间内接收控制消息并校验、解码各字段。 |

</details>

<details>
<summary>已删除 · <code>urma_proxy_transport_manager.cpp</code> · 34 项</summary>

`src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `ValidPoolOffer` | 删除 | 27 → — | 检查对端 OFFER 中的池地址、大小和 Key 是否符合预期。 |
| `Link::~Link` | 删除 | 61 → — | 销毁一条连接时关闭控制 socket。 |
| `~UrmaProxyTransportManager` | 删除 | 66 → — | 销毁旧 Proxy 管理器时关闭设备及控制资源。 |
| `OpenDevice` | 删除 | 82 → — | 初始化主动侧设备并启动控制处理流程。 |
| `CloseDevice` | 删除 | 100 → — | 停止控制线程、清理各 rank 链路再关设备，失败时保留清理状态。 |
| `RegisterMemoryRegion` | 删除 | 124 → — | 把本地内存注册请求转发到单卡管理器。 |
| `RegisterMappedHostMemory` | 删除 | 129 → — | 接收已映射的设备地址，为 Provider 主动端注册同一池。 |
| `UnregisterMemoryRegion` | 删除 | 140 → — | 转发指定主机地址的反注册请求。 |
| `QueryHasRegistered` | 删除 | 145 → — | 查询本地地址范围是否已有注册。 |
| `QueryMemoryKey` | 删除 | 149 → — | 向底层设备查询本地内存的传输 Key。 |
| `UpdateMemoryKey` | 删除 | 153 → — | 让底层设备更新 Key 中的地址。 |
| `GetNic` | 删除 | 157 → — | 返回单卡设备的 NIC。 |
| `GetPrivateData` | 删除 | 161 → — | 返回单卡端点私有数据，供控制握手使用。 |
| `Prepare` | 删除 | 165 → — | 缓存 Provider 控制地址和池基址，供后续主动连接。 |
| `UpdateRankOptions` | 删除 | 196 → — | 复用 Prepare 刷新已知 Provider 的参数。 |
| `ConnectRank` | 删除 | 200 → — | 按 rank 找到 Provider 控制地址，发起或复用连接。 |
| `RunHandshake` | 删除 | 240 → — | 执行 HELLO、OFFER、READY 和 ACK 握手。 |
| `AcceptProviderOffer` | 删除 | 259 → — | 检查 OFFER，导入选定端点和池 Key，准备设备通道。 |
| `CompleteReadyAck` | 删除 | 280 → — | 通知服务端本端已就绪，收到成功 ACK 后完成连接。 |
| `AbortRankConnect` | 删除 | 307 → — | 握手失败时撤销本轮创建的链路和部分准备状态。 |
| `Drain` | 删除 | 329 → — | 阻止新提交，检查在途操作是否排空，排空后发送 QUIESCED。 |
| `RemoveRanks` | 删除 | 350 → — | 对指定连接执行排空和移除，再清理缓存的对端信息。 |
| `ControlLoop` | 删除 | 387 → — | 轮询控制连接上的 DRAIN，持续尝试排空并回复静默状态。 |
| `GetConnectedProtocols` | 删除 | 433 → — | 提供按 rank 查询连接协议的入口。 |
| `QueryConnectedProtocols` | 删除 | 437 → — | 结合控制连接状态、设备上下文和实际通道判断连通性。 |
| `ReadRemote` | 删除 | 459 → — | 转发单笔同步远端读。 |
| `WriteRemote` | 删除 | 464 → — | 转发单笔同步远端写。 |
| `ReadRemoteAsync` | 删除 | 469 → — | 转发单笔异步远端读。 |
| `WriteRemoteAsync` | 删除 | 476 → — | 转发单笔异步远端写。 |
| `ReadRemoteBatchAsync` | 删除 | 483 → — | 为同一 rank 提交批量异步读。 |
| `WriteRemoteBatchAsync` | 删除 | 490 → — | 为同一 rank 提交批量异步写。 |
| `Synchronize` | 删除 | 497 → — | 等待指定 rank 的提交完成。 |
| `SynchronizeRanks` | 删除 | 502 → — | 等待多个 rank 的提交完成。 |
| `TransferRemoteBatchAsync` | 删除 | 507 → — | 转交批量传输并返回已提交和待另行处理的分组。 |

</details>

<details>
<summary>已删除 · <code>urma_proxy_transport_manager.h</code> · 2 项</summary>

`src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.h`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `CurrentThreadPendingCount` | 删除 | 26 → — | 读取当前线程的待完成数，供中转区判断本次失败是否已提交 IO。 |
| `CleanupComplete` | 删除 | 30 → — | 同时检查 Proxy 已关闭和底层设备已清理。 |

</details>

<details>
<summary>已删除 · <code>provider_device_context.h</code> · 4 项</summary>

`src/hybm/csrc/transport/common/provider_device_context.h`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `UrmaProviderContext::UrmaProviderContext` | 删除 | 32 → — | 原来构造 Provider 专用上下文保护对象，现由多卡层统一管理。 |
| `UrmaProviderContext::~UrmaProviderContext` | 删除 | 37 → — | 原来在作用域结束时恢复设备上下文，改由 DeviceContext 析构处理。 |
| `UrmaProviderContext::SetCurrentContext` | 删除 | 42 → — | 原来切换到 Provider 指定卡，现由 DeviceContext::Switch 处理。 |
| `UrmaProviderContext::Valid` | 删除 | 55 → — | 原来单独检查上下文是否有效，现由切换操作返回结果。 |

</details>

### 6.7 单元测试与测试辅助函数

用例名省略 TEST 或 TEST_F 宏。每行说明该用例验证的行为，测试替身的行说明它模拟了哪一步。删除的测试记录旧机制原先覆盖的场景。

<details>
<summary><code>hybm_compose_data_op_test.cpp</code> · 1 项</summary>

`test/ut/testcase/hybm/data_operator/hybm_compose_data_op_test.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `local_shm_batch_uses_only_the_current_calls_segment` | 修改 | 1134 → 1134 | 补测同机批量拷贝返回失败、成功或未接管时的处理，检查只使用本次传入的段。 |

</details>

<details>
<summary><code>hybm_data_op_device_urma_test.cpp</code> · 1 项</summary>

`test/ut/testcase/hybm/data_operator/hybm_data_op_device_urma_test.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `G2GBatchFallsBackToSingleCopyForUnregisteredMemory` | 新增 | — → 828 | 验证普通 G2G 批量遇到未注册内存会回退到逐笔拷贝。 |

</details>

<details>
<summary><code>hybm_entity_default_test.cpp</code> · 27 项</summary>

`test/ut/testcase/hybm/hybm_entity_default_test.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `FakeMemSegment::RemoveImported` | 修改 | 171 → 171 | 记录段清理次数并返回可配置的结果，模拟移除失败。 |
| `FakeTransportManager::ConnectRank` | 新增 | — → 348 | 记录实际请求建链的 rank，供测试检查哪些对端被跳过。 |
| `FakeTransportManager::RetainsRegistration` | 新增 | — → 360 | 模拟指定池地址仍有注册残留。 |
| `FakeTransportManager::CloseDevice` | 修改 | 348 → 364 | 模拟关闭成功后清除保留地址。 |
| `FakeTransportManager::GetPrivateData` | 修改 | 395 → 412 | 返回预设的端点私有数据，供导入和选卡测试使用。 |
| `FakeDataOperator::DataCopy` | 修改 | 466 → 483 | 让单笔拷贝返回指定结果，检查错误能否透传。 |
| `FakeDataOperator::BatchDataCopy` | 修改 | 473 → 490 | 保存每批参数，便于检查拆分后的 rank 对和原始下标。 |
| `UrmaProviderKeepsRegisteredPoolUntilTransportCloses` | 新增 | — → 702 | 验证池仍有注册时拒绝解除预留，关闭 transport 后才允许回收。 |
| `FusionUnmapContinuesAfterFailureButBatchKeepsImportState` | 新增 | — → 987 | 比较融合模式单个解除映射与批量移除失败后保留导入状态的差异。 |
| `CopyData_TransScene_ResolvesWindowRanks` | 新增 | — → 1064 | 验证 TRANS 场景按窗口地址找出源和目的 rank。 |
| `FusionSingleAndBatchKeepRankPairsAndOriginalIndices` | 新增 | — → 1352 | 检查融合单笔和批量都保留正确的 rank 对，分组后下标仍对应原请求。 |
| `UrmaProviderValidatesSingleAndBatchCopiesBeforeDispatch` | 新增 | — → 1395 | 检查 Provider 在调用算子前拦截非法单笔和批量池间请求。 |
| `ProxyExcludesShmForUnknownSingleAddressesAndRejectsUnknownBatchAddresses` | 新增 | — → 1474 | 验证 Proxy 遇到未知地址时单笔避开 SHM，批量直接拒绝。 |
| `ImportForTransportManager_NoTransport_ReturnOk` | 修改 | 1431 → 1725 | 改测统一导入入口在没有 transport 时直接成功。 |
| `EntityImportPreparesBothPeersAndOnlyProviderAddsKeys` | 新增 | — → 1734 | 先为两个对端准备端点，再更新参数，只有导入内存的对端补上 Key。 |
| `ImportForTransportManager_Update_WhenPrepared` | 修改 | 1467 → 1775 | 验证已准备时走 UpdateRankOptions，避免重复首次准备。 |
| `UrmaProviderSelectsCardByProxyPhysicalId` | 新增 | — → 1824 | 检查 Provider 根据 Proxy 物理号选择本地可达卡。 |
| `DeviceRdmaProxyPreparesControlUrlOnlyAfterPoolImport` | 新增 | — → 1861 | 验证 Device RDMA Proxy 在导入池之后才补控制地址。 |
| `ProviderPoolKeyComesFromStoreOnlyForDeviceUrmaAndHostRdma` | 新增 | — → 1891 | 检查只有 Device URMA 和 Host RDMA 从交换数据读取 Provider 池 Key。 |
| `MultiCardUrmaPoolAcceptsCombinedKeyBeyondSingleTransportLimit` | 新增 | — → 1920 | 验证长度超过单卡限制的合法组合 Key 仍能解析。 |
| `StandaloneUrmaPreparesAndConnectsOnlyRemotePeers` | 新增 | — → 1984 | 分别以 Proxy 和 Provider 为本端，检查准备和连接都跳过同机 SHM。 |
| `ProxySkipsMappedLocalProviderWithAndWithoutShmUrma` | 新增 | — → 2063 | 检查本地池已映射时，两种本地拷贝配置都跳过同机 Provider 建链。 |
| `ImportForTransport_PrepareWithOptions` | 修改 | 1516 → 2084 | 检查统一入口构造出的 NIC、端点及内存参数。 |
| `InitDataOperator_AutomaticallySelectsA5ShmUrmaOnly` | 修改 | 1773 → 2341 | 验证只有满足 950 独立 Proxy 条件时才自动启用本地 SHM URMA。 |
| `ImportForTransport_PrepareFail` | 修改 | 1988 → 2567 | 验证 Prepare 失败会向调用者返回错误。 |
| `CopyData_TransScene_UsesLocateAddrAndRank` | 删除 | 991 → — | 原来检查 TRANS 是否调用地址定位，改用实际窗口的 rank 结果验证。 |
| `ImportForTransportManager_PrepareConnect_FirstTime` | 删除 | 1440 → — | 原来单独检查首次 Prepare，现与补 Key 后的更新流程一起验证。 |

</details>

<details>
<summary><code>hybm_conn_based_segment_test.cpp</code> · 16 项</summary>

`test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `ClassifyGvaBatch_MatchesPerItemClassification` | 修改 | 147 → 148 | 对照单笔地址查询，检查批量分类得到的地址范围和 rank。 |
| `RemoteProviderVaRegistrationFollowsImportLifetime` | 修改 | 207 → 217 | 验证远端池 VA 随导入和移除生效，补测重复导入与描述冲突。 |
| `OpenProviderMemfdReadsZeroLength` | 新增 | — → 269 | 检查打开零长度 memfd 时读到的映射长度。 |
| `FailedProviderImportPreservesReservedWindow` | 修改 | 246 → 283 | 补测起始 GVA 越界，确认导入失败仍保留预留窗口。 |
| `FreeMemory_ReleasesSlicesAndReservedWindow` | 修改 | 456 → 496 | 验证释放切片和窗口后，可以在同一地址重新预留。 |
| `ReleaseRegisteredHostMemory_UnregistersDeviceForProviderAndProxy` | 修改 | 598 → 642 | 检查两种角色反注册外部 Host 内存后，池内分配计数保持正确。 |
| `ReleaseProviderPoolAndProxyDeviceSlice_DoesNotUnregisterHost` | 修改 | 626 → 673 | 检查释放池切片或 Proxy 设备切片不会误反注册 Host 内存或破坏池计数。 |
| `HybmProviderNumaPolicyTest::SetUp` | 修改 | 732 → 781 | NUMA 测试改为模拟公共 CreateFile，替代旧的私有文件锁函数。 |
| `ReplacedInodeRemapsNewPoolDespitePreopenedOldDescriptor` | 修改 | 880 → 923 | 验证文件 inode 更换时，即使预先打开旧文件也会重新映射新池。 |
| `ProviderPoolFilesDistinguishNotReadyLiveAndStalePools` | 修改 | 1002 → 1061 | 检查池文件未就绪、仍被占用和已失效时分别如何处理。 |
| `StandaloneSameNodeRdmaHonorsExplicitShm` | 新增 | — → 1171 | 验证独立同机 RDMA 配置下仍尊重显式选择的 SHM 路径。 |
| `ProviderPoolExportsConfiguredBackingAndReleasesResources` | 新增 | — → 1302 | 验证按配置导出池的共享方式和对应描述，并释放资源。 |
| `ProviderMemfdMapFailureClosesFdWithoutFileFallback` | 新增 | — → 1426 | 验证 memfd 映射失败会关闭 fd，且不会擅自切换到文件模式。 |
| `LocalUrmaBatchTranslatesImportedShmSlice` | 修改 | 1364 → 1468 | 对两个拷贝方向检查批量大小上下界，仅支持的批次才转换 SHM 地址。 |
| `FailedUnmapKeepsProviderFdAndAddressUntilRetry` | 新增 | — → 1567 | 验证撤销映射失败会保留 fd 和地址，便于重试。 |
| `ProviderMemfdPoolExportsProcHandleAndReleasesHugePages` | 删除 | 1223 → — | 原来仅验证 memfd 句柄与大页释放，现扩展到按配置验证池后端。 |

</details>

<details>
<summary><code>compose_transport_manager_test.cpp</code> · 32 项</summary>

`test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `FakeTransportManager::RegisterMemoryRegion(mr)` | 修改 | 65 → 70 | 测试替身的单参数注册转调双参数入口，默认 DVA 为 0。 |
| `FakeTransportManager::RegisterMemoryRegion(mr, deviceVa)` | 新增 | — → 75 | 记录每次注册使用的设备地址并模拟注册结果。 |
| `FakeTransportManager::Prepare` | 修改 | 97 → 108 | 保存 Prepare 收到的分组和端点，便于检查按卡分发。 |
| `FakeTransportManager::CanConnectPeer` | 新增 | — → 121 | 用开关和禁止的物理号模拟某些卡不可达。 |
| `FakeTransportManager::GetConnectedProtocols` | 新增 | — → 132 | 模拟底层协议连接状态，供实时查询测试。 |
| `FakeTransportManager::UpdateRankOptions` | 修改 | 115 → 137 | 保存更新后的 rank 参数，便于与首次准备对照。 |
| `FakeTransportManager::GetPrivateData` | 修改 | 126 → 149 | 返回测试指定的卡和端点信息。 |
| `FakeTransportManager::TransferRemoteBatchAsync` | 修改 | 185 → 208 | 模拟批量提交后仍有本地项或未注册分组。 |
| `DeviceRdmaProxyKeepsProviderControlUrlAndPoolBase` | 新增 | — → 663 | 验证 Device RDMA Proxy 的控制地址与池基址在拆分参数后仍保留。 |
| `MultiDeviceTransportManagerTest::SetUp` | 新增 | — → 1949 | 安装设备上下文和 Host 映射模拟，准备多卡测试环境。 |
| `MultiDeviceTransportManagerTest::TearDown` | 新增 | — → 1969 | 恢复模拟前的设备接口和测试状态。 |
| `RegistrationUsesCardLocalDvaAndKeepsLiveMappings` | 新增 | — → 1989 | 验证同一池在各卡使用各自 DVA，仍在使用的映射不会被提前释放。 |
| `FailedSecondRegistrationRollsBackOnlyAcquiredResources` | 新增 | — → 2016 | 第二张卡注册失败时，只回滚本轮已取得的资源。 |
| `FailedUnregisterRetriesOnlyOutstandingCard` | 新增 | — → 2034 | 验证反注册重试只处理上次未完成的卡。 |
| `DirectRegistrationRejectsDuplicatesAndRetriesUnmap` | 新增 | — → 2047 | 验证直接注册拒绝重复地址，撤销映射失败可以重试。 |
| `CloseWaitsForSuccessfulRankRemovalBeforeClosingCards` | 新增 | — → 2067 | 移除失败时所有卡暂不关闭，重试只移除未完成的 rank，成功后再关卡。 |
| `CloseOnlyUnmapsCardOwnedMappings` | 新增 | — → 2087 | 验证关闭只撤销本层建立的设备映射。 |
| `DeviceZeroExportsItsOwnKeyAndUnregistersBeforeUnmap` | 新增 | — → 2098 | 检查首卡导出自己的 Key，先反注册再撤销映射。 |
| `FailedDeviceZeroCloseRetainsOnlyItsOwnMapping` | 新增 | — → 2114 | 首卡关闭失败时保留它的映射，其他成功的卡可以回收。 |
| `DeviceZeroInitiatesTransfersOnlyToProviders` | 新增 | — → 2125 | 验证首卡可以主动访问 Provider，但不能向 Proxy 发起拷贝。 |
| `FailedSecondCardPrepareKeepsPreviousRoutesUntilRetry` | 新增 | — → 2139 | 第二张卡准备失败时保留上一轮路由，重试成功再提交。 |
| `ProviderBatchAndSyncUseDeviceZero` | 新增 | — → 2161 | 验证 Provider 批量提交和多 rank 同步都使用首卡。 |
| `IncompleteProviderBatchSynchronizesSubmittedRanksWithoutFallback` | 新增 | — → 2189 | 批量未全部接管时先同步已提交的 rank，再返回错误，不重复提交。 |
| `PrepareRollbackAndEmptyMemoryKeyDecode` | 新增 | — → 2216 | 覆盖准备失败后的回滚和空内存 Key 的解码。 |
| `ProviderPeersUseDeviceZeroInBothDirectionsRegardlessOfPhysicalOrder` | 新增 | — → 2242 | 交换双方物理卡顺序，验证两方向仍按首卡对首卡建链。 |
| `UnreachableProviderDeviceZeroDoesNotFallBackToAnotherCard` | 新增 | — → 2282 | 对端首卡不可达时应失败，禁止退到其他卡。 |
| `SingleCardProviderAndProxyWithSamePhysicalIdUseDifferentRoutes` | 新增 | — → 2294 | 验证即使物理号相同，也能区分单卡 Provider 和 Proxy 路由。 |
| `ProxyAndProviderSelectSameFallbackInVisibleOrder` | 新增 | — → 2319 | 没有同号可达卡时，检查双方按相同可见顺序算出同一张卡。 |
| `SingleDeviceImportsMatchingCardAndKeys` | 新增 | — → 2339 | 验证单卡端从多卡列表中选到匹配的端点和同卡 Key。 |
| `CardListRequiresExactMagic` | 新增 | — → 2400 | 只有完整匹配标记值才把私有数据识别为卡列表。 |
| `RejectsTruncatedMultiDeviceEndpointAndMemoryKey` | 新增 | — → 2413 | 检查端点或 Key 数据被截断时拒绝解析。 |
| `GetLiveProtocolsUsesConnectedMask` | 新增 | — → 2442 | 验证实时协议查询按候选掩码筛选实际连通的协议。 |

</details>

<details>
<summary><code>device_urma_transport_manager_test.cpp</code> · 17 项</summary>

`test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `ConnectRankFailsWhenAnotherPreparedPeerFails` | 新增 | — → 1713 | 检查另一条已准备的通道失败时，当前 ConnectRank 也能报告错误。 |
| `MultiDeviceRollsBackFirstCardWhenSecondOpenFails` | 新增 | — → 1854 | 验证第二张卡打开失败会关闭第一张卡。 |
| `RemoteIoAndSynchronizeUseDeviceKernel` | 修改 | 2139 → 2234 | 补查远端 IO 和同步使用设备内核时请求的线程流参数。 |
| `RegisterMemoryRegionTracksRefCountAndQueryMemoryKeyExportsFlag` | 修改 | 3433 → 3531 | 补查融合和独立模式导出的 Key 字数，保留引用计数和标志校验。 |
| `RegisterMemoryRegionDramFallsBackToHvaWhenNoDvaMapping` | 修改 | 4061 → 4164 | 补测显式传入 DVA 的注册，和没有映射时使用 HVA 的路径对照。 |
| `CheckStandaloneDrain` | 新增 | — → 4701 | 构造存在在途操作的单卡环境，复用同一套等待与完成检查。 |
| `StandaloneRemoveWaitsForPendingTransfers` | 新增 | — → 4739 | 验证独立模式移除 rank 时等待在途操作排空。 |
| `StandaloneCloseWaitsForPendingTransfers` | 新增 | — → 4744 | 验证独立模式关闭设备时也要等待在途操作。 |
| `ProxyCloseContinuesAfterRankRemovalFails` | 新增 | — → 4749 | 一个 rank 移除失败后，Proxy 仍尝试清理其他 rank。 |
| `CardSelectionRequiresUniqueReciprocalEndpoint` | 新增 | — → 5494 | 验证候选卡必须双向端点唯一匹配才可用。 |
| `StandaloneProxyAndProviderChannelRolesIgnoreRankOrder` | 新增 | — → 5520 | 交换 rank 大小，确认 Proxy 始终为客户端，Provider 为服务端。 |
| `ProviderDeviceZeroSharesOneChannelWithPeerAndAcceptsProxy` | 新增 | — → 5559 | 验证 Provider 首卡既能复用另一 Provider 的通道，也能接收 Proxy 连接。 |
| `StandaloneSwapReuseDependsOnThisSubmission` | 修改 | 5381 → 5599 | 按本次提交前后的在途计数变化判断失败后能否复用中转块。 |
| `FreeSwapMemoryFreesAfterCloseAndRetainsWhenStillRegistered` | 新增 | — → 5630 | 检查关闭后可释放中转内存，仍有注册时必须保留。 |
| `StandaloneChannelRoleAndPortIgnoreRankOrder` | 删除 | 5315 → — | 原来统一检查独立通道角色和端口，现按对端角色分别验证。 |
| `StandaloneOfferExchangesDefaultOrExplicitChannelPort` | 删除 | 5351 → — | 原来验证旧 OFFER 消息交换默认或指定的设备通道端口。 |
| `ProxyReopensAfterCloseWithoutOldProviderOptions` | 删除 | 5426 → — | 原来验证旧 Proxy 客户端关闭重开不会沿用过期参数。 |

</details>

<details>
<summary>已删除 · <code>provider_urma_path_test.cpp</code> · 15 项</summary>

`test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `AscendRtApi` | 删除 | 42 → — | 取得 Ascend 运行时接口，供旧控制链路测试替换设备操作。 |
| `Await` | 删除 | 61 → — | 限时等待异步握手或清理条件满足。 |
| `ProviderUrmaPathTest::Hook` | 删除 | 76 → — | 安装旧设备和通信调用的测试替身。 |
| `ProviderUrmaPathTest::SetUp` | 删除 | 87 → — | 准备旧控制服务和代理握手所需的测试环境。 |
| `ProviderUrmaPathTest::TearDown` | 删除 | 209 → — | 关闭测试连接并恢复被替换的运行时接口。 |
| `ProviderUrmaPathTest::StartProvider` | 删除 | 218 → — | 启动测试 Provider，注册池并建立控制监听。 |
| `ProviderUrmaPathTest::PrepareProxy` | 删除 | 229 → — | 为测试 Proxy 准备控制地址和目标池参数。 |
| `RealControlHandshakeKeepsDeviceChannelPortIndependentOfTcpPort` | 删除 | 244 → — | 原来验证真实控制握手中设备通道端口独立于 TCP 监听端口。 |
| `SameRankRejoinsTwiceWithoutDrainingSurvivingRank` | 删除 | 274 → — | 原来验证同一 rank 连续重新入组不会排空其他在线 rank。 |
| `ReconnectsAfterPeerControlSocketCloses` | 删除 | 293 → — | 原来验证对端控制 socket 关闭后能够重连。 |
| `IncompatibleEndpointAndMalformedPoolOfferNeverExposeLink` | 删除 | 315 → — | 原来验证不兼容端点或错误 OFFER 不会暴露可用连接。 |
| `FailedPrepareCleansUpAndAllowsFreshHandshake` | 删除 | 332 → — | 原来验证准备失败后能清理残留并重新握手。 |
| `FailedRankCleanupIsRetriedBeforeClosingDevice` | 删除 | 347 → — | 原来验证关闭设备前重试失败的 rank 清理。 |
| `ProviderRegistrationAndPrepareRejectInvalidState` | 删除 | 366 → — | 原来验证旧服务拒绝在错误状态下注册或准备。 |
| `RemovalGenerationRejectsAnEarlierAcceptedHandshake` | 删除 | 388 → — | 原来验证移除发生前已接入的过期握手不会重新建链。 |

</details>

<details>
<summary><code>smem_bm_entry_test.cpp</code> · 5 项</summary>

`test/ut/testcase/smem/smem_bm_entry_test.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `TestConfigStoreManager::Join` | 新增 | — → 33 | 模拟入组成功，让用例进入退组流程。 |
| `TestConfigStoreManager::ExtendMemory` | 新增 | — → 37 | 模拟扩容成功，补齐测试用组管理器接口。 |
| `TestConfigStoreManager::Leave` | 新增 | — → 41 | 检查调用方要求等待移除确认，并模拟 Store 返回失败。 |
| `OnlyStandaloneDeviceUrmaProviderWaitsForRemoval` | 新增 | — → 173 | 验证只有独立 Device URMA Provider 需要等待对端移除。 |
| `UnconfirmedUrmaLeaveKeepsProviderMemory` | 新增 | — → 190 | 验证退组未确认时仍保留 Provider 内存。 |

</details>

<details>
<summary><code>smem_bm_test.cpp</code> · 1 项</summary>

`test/ut/testcase/smem/smem_bm_test.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `RejectsUnsupportedMigrationBeforeDispatch` | 修改 | 1549 → 1549 | 把不支持的迁移校验扩大到 Device RDMA 和 Host RDMA 的单笔、批量请求。 |

</details>

<details>
<summary><code>test_group_command_async_dispatcher.cpp</code> · 1 项</summary>

`test/ut/testcase/smem/store/test_group_command_async_dispatcher.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `FakeGroupManager::Leave` | 修改 | 63 → 63 | 适配带等待标记的 Leave 接口，保留原异步调度测试行为。 |

</details>

<details>
<summary><code>test_group_manager.cpp</code> · 8 项</summary>

`test/ut/testcase/smem/store/test_group_manager.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `ProviderLeaveWaitsForMatchingRemovalOrTimeout` | 新增 | — → 306 | 覆盖错误请求号、失败 ACK 和超时。迟到的成功 ACK 补齐后，再次 Leave 无需重发 REMOVE。 |
| `ProviderLeaveRequiresMatchingAckFromEveryPeer` | 新增 | — → 364 | 验证所有关联对端都必须返回匹配的 ACK，单个成功不足以完成退组。 |
| `ProviderLeaveWithoutDrainReturnsImmediately` | 新增 | — → 388 | 检查 Provider 未请求 drain 时可以立即回复。 |
| `FailedRemoveSendDoesNotAcknowledgeDrain` | 新增 | — → 402 | 验证发送 REMOVE 失败不会被当作已经确认。 |
| `ProviderLeaveRequiresDrainEvenOnPeerCheckoutOrLinkBroken` | 新增 | — → 424 | 对端自行退出或断链时仍须等待有效确认。 |
| `ProxyAndFusedLeaveReplyWithoutWaitingForRemoval` | 新增 | — → 458 | 验证 Proxy 和融合角色的普通 Leave 不等待移除 ACK。 |
| `LinkStateRecoveryPreservesProviderRoleForLeaveDrain` | 新增 | — → 473 | 检查链路状态恢复后仍保留 Provider 身份和退组等待语义。 |
| `FusedLeaveRepliesWithoutWaitingForRemoval` | 新增 | — → 488 | 验证融合退组在有对端需要移除时也能直接回复。 |

</details>

<details>
<summary><code>test_message_packer.cpp</code> · 1 项</summary>

`test/ut/testcase/smem/store/test_message_packer.cpp`

| 函数或用例 | 变更 | 旧行 → 新行 | 用途与变化 |
|---|---|---|---|
| `RoundTrip` | 修改 | 271 → 271 | 覆盖旧版 Leave、带 drain 的编解码往返，以及未知附加字段被拒绝。 |

</details>

---

[早期版本的分层讲义与六张详图](./pr1949-refactoring-walkthrough.md) · 该讲义对应 `aab316f5`。本文包含后续同机 SHM 跳过建链的修改。独立部署的 RDMA 路径仍保留原有机制。
