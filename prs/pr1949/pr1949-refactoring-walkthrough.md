# PR #1949 架构重构讲义：独立部署 Device URMA 回归融合主干

> **基线**：`207e0749` → **PR**：`aab316f5`（分支 `refac`，对应 [GitCode PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949/diffs)）  
> **重构范围**：聚焦 **BM 独立部署 + Device URMA**；`Device RDMA` / `Host RDMA` 暂保留原有独立服务路径。

---

## 一、全局全景：这次重构解决了什么问题？

重构前，**融合部署**走一套主干，**独立部署（Provider / Proxy）**另起炉灶维护了一整套专用文件、私有 TCP 控制服务和四帧私有握手协议；  
重构后，彻底删除独立 URMA 的平行世界（删除 9 个专用文件、净减千余行代码），**新建 `MultiDeviceTransportManager` 负责多卡编排（内部循环可见设备复用普通 `DeviceUrmaTransportManager`）**，把初始化、TCP 信息交换、选卡、数据面读写和退组排空**全部收敛回融合部署的统一主干**。

### 整体架构 Before vs After

![整体架构 Before vs After 对比图](./pr1949-walkthrough-diagrams/01-arch-compare.svg)

[🔍 点击打开高清矢量大图（支持无损放大）](./pr1949-walkthrough-diagrams/01-arch-compare.svg)

### 三条核心设计哲学

1. **组合替代特化**：不再给 Provider / Proxy 各自维护专用 Transport，而是用 `MultiDeviceTransportManager` 包装 N 张标准 `DeviceUrmaTransportManager`，向上伪装成普通单卡接口。
2. **对称计算替代网络协商**：不再让 Proxy 连 Provider 的私有 TCP 端口问“连哪张卡、Key 是啥”，而是 Provider 全量导出，两端跑同一套确定性选卡规则各自算出同一张卡。
3. **复用控制面替代另起炉灶**：元数据交换、选卡素材分发和退组排空确认全部收口回 SMEM `TcpConfigStore`，彻底消灭第二套 TCP 长连接。

---

## 二、各层职责变化一览（从上到下）

| 架构层级 | 重构前（双轨割裂） | 重构后（统一主干） |
|---|---|---|
| **SMEM / ConfigStore 层** | 只同步成员与私有控制 URL；`LEAVE` 删完表立刻返回，不管远端是否停手 | 升级为**单轨控制面**：全量分发卡列表与池 Key；`LEAVE` 支持 `drain` 屏障，收齐所有关联对端 `REMOVE_ACK` 再回复 |
| **Entity 层** | 充斥独立 URMA 专用胶水；Provider 绕开常规初始化，拷贝入口提前截胡走控制服务 | 大幅瘦身，砍掉独立 URMA 专有路径与截胡逻辑；融合、Proxy、Provider 共用同一套编排主干 |
| **Compose 层** | Proxy 走专用代理分支；Provider 直接绕过该层 | 统一控制面入口：按单卡/多卡分发底层 Transport；Proxy 侧负责对称选卡与按卡下标裁剪池 Key |
| **Transport 层** | Provider 维护私有 TCP 监听服务、会话表、多卡包装与外挂互访客户端；Proxy 维护专用代理与长连接循环 | 删除整套独立包装与私有协议；Proxy 直接复用标准 `DeviceUrma`；Provider 新增 **`MultiDeviceTransportManager`** 循环标准 `DeviceUrma`（0 卡双职责，非 0 卡被动） |
| **DataOp 层** | Provider 跳过常规 DataOp 初始化；URMA 算子强耦合 Proxy 专用类 | 全角色统一走 `HostComposeDataOp → DataOpDeviceURMA`；算子改用多态能力查询，热路径直达单卡或多卡路由 |
| **Segment / 内存层** | 独立 Provider 逻辑拆在单独文件，与 Host SHM 段重复维护共享内存建池逻辑 | 删除独立 Provider 内存文件，收敛回连接式内存段，并抽离公共 `HostShmPool` 供两类内存段复用 |

---

## 三、五大核心流程对比（Before vs After）

### 流程 1：初始化、建池与注册（融合 / 独立 Proxy / 独立 Provider 全对比）

重构前三种角色各走各路：融合走标准主干，Proxy 套一层专用代理，Provider 直接绕开 Compose 和 DataOp；  
重构后全部汇入同一条主干，仅在 Compose 层按单卡 / 多卡轻量适配：Proxy 直接复用标准单卡，Provider 挂接多卡管理器逐卡映射注册并支持失败逆序回滚。

![流程 1：初始化、建池与注册对比（融合 / 独立 Proxy / 独立 Provider）](./pr1949-walkthrough-diagrams/02-init-register.svg)

[🔍 点击打开高清矢量大图（支持无损放大）](./pr1949-walkthrough-diagrams/02-init-register.svg)

---

### 流程 2：TCP 信息交换、对称选卡与建链

这是控制面最核心的变化：从 **“ConfigStore + 私有 TCP 4 帧握手长连接”** 的双轨制，收敛为 **“纯复用 ConfigStore”** 的单轨制。

- **全量导出**：Provider 入组时一次性导出所有可见卡端点列表和各卡内存 Key。
- **对称无协商选卡**：Proxy 与 Provider 两端运行完全一致的规则（连通性过滤 → 同物理卡优先 → 否则按 Proxy rank 取模；Provider 互连固定走双方可见 0 卡），无需网络协商即可命中同一张卡，并在两阶段 `ADD` 中精准裁剪出对应卡的 Key。

![流程 2：TCP 控制面交换与建链对比图](./pr1949-walkthrough-diagrams/03-tcp-exchange.svg)

[🔍 点击打开高清矢量大图（支持无损放大）](./pr1949-walkthrough-diagrams/03-tcp-exchange.svg)

---

### 流程 3：数据面读写与批量分发

旧版 Provider 主动读写在 Entity 层就被提前截胡，绕到控制服务和外挂互访客户端；  
新版所有角色统一走 `Entity → HostComposeDataOp → DataOpDeviceURMA`，由多卡管理器按路由表切卡直达对应单卡，并通过路由角色标记防止 Provider 误向零池 Proxy 发起写入。

![流程 3：数据面读写与批量分发对比图](./pr1949-walkthrough-diagrams/04-data-path.svg)

[🔍 点击打开高清矢量大图（支持无损放大）](./pr1949-walkthrough-diagrams/04-data-path.svg)

---

### 流程 4：退组排空与资源安全销毁

去掉私有 TCP 长连接后，原来靠私有会话 `DRAIN / QUIESCED` 实现的退出保护，被升级为**分布式确认屏障 + 本地引用兜底**：

- **远端确认**：Provider 发起带 `drain` 标志的 `LEAVE`，Store 向关联对端分发 `REMOVE` 并等待精确匹配的 `REMOVE_ACK`；对端单卡先拒绝新写、排空在途任务再拆链回执。
- **本端防线**：未收到完整确认或本机仍存在未解除的 MR / 设备引用时，SMEM 与 HyBM 逐层保留资源不提前释放，避免设备踩踏。

![流程 4：退组排空与资源安全销毁对比图](./pr1949-walkthrough-diagrams/05-leave-drain.svg)

[🔍 点击打开高清矢量大图（支持无损放大）](./pr1949-walkthrough-diagrams/05-leave-drain.svg)

---

### 流程 5：内存段与共享池复用

删除独立的 Provider 内存文件，把角色管理与同机共享池打开/校验逻辑统一收敛回连接式内存段，同时抽离公共 `HostShmPool` 供连接式段与 Host SHM 段共用。

![流程 5：内存段与共享池复用对比图](./pr1949-walkthrough-diagrams/06-shm-unify.svg)

[🔍 点击打开高清矢量大图（支持无损放大）](./pr1949-walkthrough-diagrams/06-shm-unify.svg)

---

## 四、讲完流程后，按层切回代码的推荐顺序

看完上面的图之后，建议**按层级自顶向下切入源码**，而不是按调用栈从头硬读：

1. **Entity 层**：先看融合 / Proxy / Provider 如何在初始化和数据入口合流，独立 URMA 专有胶水如何消失。
2. **Compose 层**：看单卡与多卡如何分发，以及 Proxy 侧如何完成对称选卡和 Key 裁剪。
3. **Transport 层（核心）**：重点看 `MultiDeviceTransportManager` 如何循环封装普通 `DeviceUrmaTransportManager`、管理切卡上下文与路由隔离，以及两端共用的对称选卡算法。
4. **DataOp 层**：看 URMA 算子如何脱离对 Proxy 专用类的强耦合，统一服务所有角色。
5. **Segment 层**：快速对照共享池工具的抽离与复用。
6. **SMEM / ConfigStore 层**：最后收尾看退组 `drain` 屏障与对端排空、本端资源保留如何形成安全闭环。
