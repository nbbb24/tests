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

---

[早期版本的分层讲义与六张详图](./pr1949-refactoring-walkthrough.md) · 该讲义对应 `aab316f5`。本文包含后续同机 SHM 跳过建链的修改。独立部署的 RDMA 路径仍保留原有机制。
