<a id="top1949"></a>

# MemFabric Hybrid PR #1949 讲义

**独立部署 Device URMA 的完整生命周期**　[打印版 PDF](./pr1949-lecture.pdf) · [离线网页版](./pr1949-lecture.html) · [同提交 A5 验证](https://github.com/nbbb24/tests/blob/main/2026-12-28/a5-pr1949-benchmark.md)

**20 张流程图　·　20 个读图案例　·　43 节源码讲义**

[只看图](./pr1949-diagrams.md)　·　[下载横版图集 PDF](./pr1949-diagrams.pdf)　·　[旧版握手](#f04)　·　[PR 入组](#f05)　·　[拷贝](#f11)　·　[退组](#f17)　·　[正文目录](#chapters)

以 X2 向远端 P1 写 4 KiB 为主线。P0、P1 提供内存池，X2、X3 使用内存池。P0 与 X2 在节点 A，P1 与 X3 在节点 B。字母后的数字是 rank。

<a id="f01"></a>

![图 01　同一笔远端写，改动落在哪四步？](./pr1949-diagrams/01-overview.svg)

横向管道从左向右读，泳道图按编号从上向下读，折返箭头表示本地动作。示例编号、地址和时刻用于推演。 基线 `207e0749`，PR `aab316f5`。对应 [GitCode #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949/diffs)。

<a id="figures"></a>

## 图集目录

- **从创建到入组**
  - [图 01　同一笔远端写，改动落在哪四步？](#f01)
  - [图 02　两套 Compose 分别在哪条路径上？](#f02)
  - [图 03　建池前先定角色，建池后再导出](#f03)
  - [图 04　旧版的四帧私有握手发生在哪一步？](#f04)
  - [图 05　PR 版入组，为什么 JOIN 成功还不能写？](#f05)

- **选卡与资源准备**
  - [图 06　把两条有向链路画成两行状态机](#f06)
  - [图 07　ADD 为何分两次导入？](#f07)
  - [图 08　同号、取模和首卡，分别何时生效？](#f08)
  - [图 09　同一块共享池，为什么要注册两次？](#f09)
  - [图 10　准备资源与确认就绪之间还有哪些步骤？](#f10)

- **拷贝与完成**
  - [图 11　X2 写 P1 的 4 KiB，数据究竟经过谁？](#f11)
  - [图 12　一次批量调用，怎样拆成不同的传输？](#f12)
  - [图 13　同机已经连上 URMA，这次一定走它吗？](#f13)
  - [图 14　P0 主动写 P1，旧客户端去了哪里？](#f14)
  - [图 15　同步 API 返回错误，设备上还可能有任务吗？](#f15)

- **退组与销毁**
  - [图 16　退组时，谁来证明远端已经停手？](#f16)
  - [图 17　P1 退组，一条 REMOVE 怎样往返？](#f17)
  - [图 18　REMOVE 与业务写并发，谁先拿到锁？](#f18)
  - [图 19　超时之后，迟到的 ACK 还有用吗？](#f19)
  - [图 20　LEAVE 成功后，哪一步才允许释放共享池？](#f20)


---

## 图 01　同一笔远端写，改动落在哪四步？

[回看总览](#f01)

[打开矢量图](./pr1949-diagrams/01-overview.svg)　·　[图集目录](#figures)　·　关联正文　[§01](#s01)　[§04](#s04)　[§05](#s05)　[§14](#s14)　[§26](#s26)　[§31](#s31)

<a id="n01"></a>

### 读图推演　一笔写要先拿到哪三份信息

课堂开始先给出一条请求。节点 A 的 X2 希望把本地设备缓冲 L 的 4096 字节，写进节点 B 上 P1 池内偏移 4096 的位置。P1 对外贡献 3 GiB，X2 不出池。请先遮住图中第三列，只用前两列解释这笔写需要哪些准备。

#### 沿三个问题读两行
| 要确定的事实 | 旧版去哪里找 | PR 版去哪里找 |
|---|---|---|
| 可否与 P1 建链 | Store 的成员关系和控制服务地址 | Store 接纳并按角色、拓扑判断是否应连 |
| 连的是哪张卡 | P1 处理 HELLO 后在 OFFER 中给出 | X2、P1 两端用相同准则计算，X2 保存端点下标 |
| 可以访问哪段内存 | OFFER 中该卡的池 Key、起址和长度 | 从 Slice 取同下标 Key，单卡导入成远端视图 |

现在把第三列揭开。X2 只给出一个全局地址，单卡管理器却必须拿到设备能识别的视图地址。中间的联系由前两列建立。Store 不需要逐次接收用户缓冲或转发这 4096 字节。

#### 讲到退组时把问题倒过来
P1 正要把池还给系统。此时 X2 缓存的端点、导入的视图、已经提交的写各自还活多久？先要求 X2 停止新提交，再等旧任务完成，最后撤销导入并反馈。旧服务在私有会话中等静默，PR 版由 Store 串起删除结果。

> 现场可以追问，能否只保留成员管理，去掉所有退出确认？如果 X2 刚把描述交给设备，P1 从成员表消失并不会撤回该描述。必须另有证据说明访问已经结束。

**源码**　[旧·控制服务 213](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L213 "旧版 src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp · L213–296") · [旧·Proxy 200](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L200 "旧版 src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp · L200–306") · [群组 410](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L410 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L410–475") · [单卡 2376](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2376 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L2376–2451")

---

<a id="f02"></a>

## 图 02　两套 Compose 分别在哪条路径上？

![图 02　两套 Compose 分别在哪条路径上？](./pr1949-diagrams/02-layers.svg)

[打开矢量图](./pr1949-diagrams/02-layers.svg)　·　[图集目录](#figures)　·　关联正文　[§03](#s03)　[§08](#s08)　[§16](#s16)　[§17](#s17)　[§20](#s20)　[§25](#s25)

<a id="n02"></a>

### 读图推演　拿一次请求区分六份状态

假设只允许在调试器里查看六处状态。先查 X2 为什么还不能对 P1 发起写，再问哪一层能解释每个现象。以下是推演用的观察点，各字段分属不同对象。

| 观察对象 | 以 P1 为目标时能读到什么 | 还不能回答什么 |
|---|---|---|
| Store | 方向 2→1 的建链状态 | 1→2 是否完成 |
| Entity | 端点描述、已导入内存 Key | 单卡是否导入为设备视图 |
| Segment | 目标落入哪个池，是否有本机映射 | 设备通知是否到达 |
| 传输 Compose | 为 P1 保存的卡下标、连接成功的协议 | 本笔请求实际执行的候选 |
| 算子 Compose | 对应 rank 对的可用算子次序 | 该算子最终同步是否成功 |
| 单卡管理器 | 远端通道、视图、按 rank 的在途计数 | Store 有没有收到 REMOVE_ACK |

#### 用调用方向消除一个常见误读
先在 `HostComposeDataOp::Initialize` 看它从传输管理器取出具体实现。X2 取到单卡对象，P1 取到多卡对象。再到 `DataOpDeviceURMA` 看实际读写。上图两行的右端引用了同一批通信资源，所以建立资源和使用资源可以分开追踪。

#### 判断一次看似矛盾的快照
假设 X2 已持有 P1 的端点，`selectedCards_` 也有 P1，但池内存还查不到。若此时刚处理完 Entity 导入，这个快照合理。若 Slice 已成功导入且 P1 确实带池，再查 Key 裁剪、设备导入及取样的管理器实例。

> 在多卡进程里，先写下当前查看的卡下标和进程 rank。查看卡 0 的远端表，无法排除卡 1 已替同一进程承接 X2。

**源码**　[Entity 1995](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1995 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1995–2029") · [传输 Compose 414](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L414 "PR src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp · L414–452") · [算子 Compose 36](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L36 "PR src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp · L36–103") · [多卡 512](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L512 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L512–564")

---

<a id="f03"></a>

## 图 03　建池前先定角色，建池后再导出

![图 03　建池前先定角色，建池后再导出](./pr1949-diagrams/03-create.svg)

[打开矢量图](./pr1949-diagrams/03-create.svg)　·　[图集目录](#figures)　·　关联正文　[§07](#s07)　[§08](#s08)　[§09](#s09)　[§10](#s10)　[§12](#s12)　[§13](#s13)

<a id="n03"></a>

### 读图推演　从 BM 初始化追到第一份导出材料

假设四个进程各自选择手动 rank，使用同一个 Store 地址和 BM 实例编号 7。先看 Store 在什么时候可用，再看池的实际容量。两者属于不同的初始化步骤。

#### 第一步，建立实例上下文
`SmemBmEntryManager::Initialize` 支持两类输入。地址和 worldSize 都给出时，初始化阶段准备 Store。地址为空且 worldSize 为 0 时，允许把集群信息留到创建条目时指定。只给一半不能通过这里的检查。

手动编号时，rank 0 且启用启动服务才用 `CSM_BOTH`，其余用客户端。自动编号分支可先竞争成为服务端，再分配 rank。`PrepareStoreWithRetry` 最多尝试 5 次，相邻失败尝试间隔 20 秒。这段等待发生在入组之前。

#### 第二步，区分公共值和本地值
| 设置 | P1 | X2 | 检查位置 |
|---|---|---|---|
| BM 实例 | 7 | 7 | 初始化上下文路径下叠加 BM_ 和 (7)_ 前缀 |
| 每 rank 最大 DRAM | 4 GiB | 4 GiB | 一致性检查比较上限 |
| 本地 DRAM | 3 GiB | 0 | 决定角色和本地切片 |
| 本地 HBM | 0 | 0 | 本部署的共享池使用 DRAM |

`CheckRankConfigConsistency` 使用 Store 的 CAS 建立首份配置，后续比较结构大小、两种容量上限及 56 位 GVA 开关。若把 X2 的最大 DRAM 也填为 0，可能先在配置校验阶段失败。不能把“我不提供本地池”理解为“整个组没有地址窗口”。

> 创建完成时，P1 有池切片与实体导出材料，X2 有实体材料。此时还没有收到其他进程的 ADD。

**源码**　[Entry 管理 48](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry_manager.cpp#L48 "PR src/smem/csrc/smem_bm/smem_bm_entry_manager.cpp · L48–152") · [Entry 管理 179](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry_manager.cpp#L179 "PR src/smem/csrc/smem_bm/smem_bm_entry_manager.cpp · L179–235") · [Entry 733](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L733 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L733–781") · [BM 471](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm.cpp#L471 "PR src/smem/csrc/smem_bm/smem_bm.cpp · L471–550") · [Entry 141](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L141 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L141–219")

---

<a id="f04"></a>

## 图 04　旧版的四帧私有握手发生在哪一步？

![图 04　旧版的四帧私有握手发生在哪一步？](./pr1949-diagrams/04-old-handshake.svg)

[打开矢量图](./pr1949-diagrams/04-old-handshake.svg)　·　[图集目录](#figures)　·　关联正文　[§04](#s04)　[§05](#s05)　[§06](#s06)

<a id="n04"></a>

### 读图推演　旧版的控制地址能不能直接当作池地址

把 X2 持有的信息按获取时刻列成清单。控制地址只帮助定位协商服务。服务选中的设备、该设备导出的内存描述和传输通道，要从后面的交互中逐一获得。

| 暂停位置 | X2 已经知道 | 下一步的必要动作 |
|---|---|---|
| ADD 后 | P1 的控制 URL 和池的全局基址 | 解析并缓存，准备连接控制服务 |
| 发 HELLO 后 | 自己已经发送 rank、物理号和端点信息 | P1 选兼容设备，处理池 Key 和通道 |
| 收 OFFER 后 | 对方给出的选定端点、范围、Key、端口 | 核验响应，校正 Key 地址，准备本端通道 |
| 发 READY 后 | X2 侧已达到发送 READY 的条件 | P1 还要核对自己的就绪状态和收到的帧 |
| 收 ACK 后 | 该私有会话已完成协商 | 按群组流程回报 ESTABLISH 的执行结果 |

#### 把两个等待点放到两端
如果只看 X2，会发现它发出 READY 后还在等。此时切换到 P1，检查所选设备实例的通道等待和 READY 校验。图中 P1 的就绪画在 READY 下方，表示两者都需要满足。两端的等待可以重叠，不能据此计算固定的串行耗时。

#### 删除私有握手后要去哪里找证据
在 PR 版找不到 OFFER 时，向前检查 P1 在创建阶段导出的卡列表和池描述，接着检查 X2 收到的 ADD，最后检查单卡导入。旧报文里放在一起的字段已经分散到这些阶段。

> 课堂练习。请判断，若 OFFER 给出的 rank 与目标不一致，能否依靠后续 Store 的成功回执修复？不能。当前私有会话本身尚未通过校验。

**源码**　[旧·Entity 813](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L813 "旧版 src/hybm/csrc/entity/hybm_entity_default.cpp · L813–839") · [旧·Proxy 200](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L200 "旧版 src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp · L200–306") · [旧·控制服务 213](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L213 "旧版 src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp · L213–296") · [旧·帧定义 16](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.h#L16 "旧版 src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.h · L16–30")

---

<a id="f05"></a>

## 图 05　PR 版入组，为什么 JOIN 成功还不能写？

![图 05　PR 版入组，为什么 JOIN 成功还不能写？](./pr1949-diagrams/05-join.svg)

[打开矢量图](./pr1949-diagrams/05-join.svg)　·　[图集目录](#figures)　·　关联正文　[§13](#s13)　[§14](#s14)　[§15](#s15)　[§16](#s16)　[§17](#s17)　[§21](#s21)

<a id="n05"></a>

### 读图推演　从一份 JOIN 报文追到两个线程

X2 先建立 `joinComplete_`，把本端 rank、role、Entity 描述以及有效切片放进 `RankFullInfo`，再调用群组 Join。下面只讨论一个正常请求，不把多个线程的日志强行排成固定的时间顺序。

#### 手工拆开一份报文
为方便计算，假设 base 长度 80 字节，两段示意切片分别是 36、52 字节。实际二进制描述长度由导出结果决定。只算 values 中的序列化内容，排除消息头及其他封装。

| 字段 | 示例字节数 | 累计 |
|---|---:|---:|
| base 长度与 base | 8 + 80 | 88 |
| 切片数量 | 8 | 96 |
| 两份长度与切片 | 8 + 36 + 8 + 52 | 200 |
| 协议与角色 | 1 + 1 | 202 |

出池的 P1 可以携带切片。若换成 X2 且沿用例中的 80 字节 base，切片计数为 0，长度变成 98 字节。没有切片仍有端点，rank 另由消息的 `userDef` 携带。

#### 接收响应和唤醒等待者是两个动作
服务端接纳后可以回复 JOIN。应用线程接着等 future，控制命令由客户端回调处理。遇到建链慢时，异步分发线程在每轮取出白名单任务、查询和切片工作，但只取一个连接任务。这样下一轮还有机会处理排队的删除或查询。

> 诊断时记下三次时间。JOIN 请求结束、收到 PROMOTE、应用 Join 返回。第一项很快而后两项很慢时，应先查看双向命令和通道等待。

**源码**　[报文 362](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L362 "PR src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp · L362–419") · [Entry 284](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L284 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L284–336") · [分发 168](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L168 "PR src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp · L168–212") · [群组 237](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L237 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L237–305") · [Entry 843](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L843 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L843–880")

---

<a id="f06"></a>

## 图 06　把两条有向链路画成两行状态机

![图 06　把两条有向链路画成两行状态机](./pr1949-diagrams/06-link-state.svg)

[打开矢量图](./pr1949-diagrams/06-link-state.svg)　·　[图集目录](#figures)　·　关联正文　[§14](#s14)　[§15](#s15)　[§21](#s21)　[§22](#s22)

<a id="n06"></a>

### 读图推演　在纸上填出四个 rank 的连接矩阵

假设 P0、P1、X2、X3 都存活，除 Proxy 之间无需建立连接外，拓扑和协议允许其余关系。行是执行命令的本端，列是被导入的目标。表格填入服务端线性数组的下标。

| 本端 ＼ 对端 | P0 | P1 | X2 | X3 |
|---|---:|---:|---:|---:|
| P0 | 自身 | 1 | 2 | 3 |
| P1 | 4 | 自身 | 6 | 7 |
| X2 | 8 | 9 | 自身 | 跳过 |
| X3 | 12 | 13 | 跳过 | 自身 |

#### 为什么 X2 出方向全部稳定仍可能卡住
`PromoteCheckedInRanks` 先检查应连的出方向是否都在稳定状态。这里 IDLE 和 CONNECTED 都可能通过第一层判断。再由 `HasEnoughConnectedLinks` 数出应连的有效 peer，并要求每一对的两个方向都已连接。

假设第 8、2、9 格为 CONNECTED，第 6 格为 CONNECTING。X2 出方向的第 8、9 格都稳定，第一关通过。但有效 peer 有两个，只有 P0 的两个方向完成，第二关得到 1 / 2。补上第 6 格，才可能成为 2 / 2。

#### 反过来检查离组
当 P1 退出时，同时看第 4 与 1、6 与 9、7 与 13 格。若一个方向已经有进展而另一个仍为 IDLE，也可能需要发送 REMOVE。判断是否要清理的条件比判断能否成功入组宽。

> 有个特例。组里还没有需要连接的 peer，数量为零时可以通过数量检查。因此只看“已经 ACTIVE”不能推出它一定拥有某条远端链路。

**源码**　[群组 476](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L476 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L476–531") · [群组 755](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L755 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L755–811") · [群组 377](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L377 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L377–410") · [群组 1311](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1311 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L1311–1341")

---

<a id="f07"></a>

## 图 07　ADD 为何分两次导入？

![图 07　ADD 为何分两次导入？](./pr1949-diagrams/07-add.svg)

[打开矢量图](./pr1949-diagrams/07-add.svg)　·　[图集目录](#figures)　·　关联正文　[§13](#s13)　[§16](#s16)　[§17](#s17)　[§18](#s18)　[§20](#s20)

<a id="n07"></a>

### 读图推演　用下标把两份二进制描述拼回同一张卡

把 P1 的两张卡想成两行数据。端点描述按可见顺序导出，池的 Key 也按相同顺序导出。X2 先读端点列表，记住自己选择的下标。等处理池描述时，它必须还能用这个下标找回同一行。

#### 一次手算
令 K0 占 3 个 64 位字，K1 占 2 个字，仅用来示意外层的长度与位置。设备负载需要 1 + 3 + 1 + 2 = 7 个字，Host 负载长度为 0。外层再加两个字。

| 下标 | 0 | 1 | 2 | 3–5 | 6 | 7–8 |
|---|---|---|---|---|---|---|
| 内容 | 7 | 0 | 3 | K0 | 2 | K1 |

选择记录为 `index=1, count=2`。从下标 2 开始读出 3，跳过三个字，来到 6。长度为 2，取走下标 7 和 8。交还给 Compose 的结果带新的外层长度，写成 `[2, 0, K1…]`。这个演算只描述外层封装，示意负载不足以直接当作可用 HCOMM Key。

#### 两处边界条件
- 如果只发布一张卡，Provider 的端点仍有卡列表标记，但设备侧的 Key 保留单卡原始负载，不能硬读一个多卡长度。
- 如果两卡数据在 K1 后还多出一个字，解析器会检查最终位置。哪怕已经取到想要的 K1，也不能把尾随数据默默忽略。

> 先问取到的端点和 Key 是否属于同一可见卡，再检查 Key 内部的设备描述。两层格式混着看，容易把封装长度误读成卡号。

**源码**　[选卡 67](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp#L67 "PR src/hybm/csrc/transport/common/urma_card_selector.cpp · L67–156") · [多卡 347](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L347 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L347–393") · [传输 Compose 434](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L434 "PR src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp · L434–451") · [Key 178](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/hybm_transport_common.h#L178 "PR src/hybm/csrc/transport/common/hybm_transport_common.h · L178–207")

---

<a id="f08"></a>

## 图 08　同号、取模和首卡，分别何时生效？

![图 08　同号、取模和首卡，分别何时生效？](./pr1949-diagrams/08-card-choice.svg)

[打开矢量图](./pr1949-diagrams/08-card-choice.svg)　·　[图集目录](#figures)　·　关联正文　[§09](#s09)　[§18](#s18)　[§19](#s19)　[§20](#s20)　[§21](#s21)

<a id="n08"></a>

### 读图推演　把取模算在候选表上

先给 P1 增加一张示意卡，令它的原始可见顺序为 [7, 6, 2]。假设此例发起方是物理号 5 的 Proxy，rank 为 3。端点检查后，只有物理 7 和 2 可以连接。

| 原始可见下标 | 物理号 | 能否连接 | 兼容候选内的下标 |
|---|---:|---|---|
| 0 | 7 | 能 | 0 |
| 1 | 6 | 不能 | 不进入列表 |
| 2 | 2 | 能 | 1 |

#### 三个数字不要混用
没有同号兼容卡，候选表保存原始下标 `[0, 2]`。计算 `3 % 2 = 1`，取候选表第 1 项，得到原始下标 2。选中的物理号恰好也是 2，这个巧合会掩盖程序里的下标错误。把原始顺序改成 [7, 6, 9] 再算一遍，结果是原始下标 2、物理号 9。

#### 只改变一个条件重新推导
让发起方改用物理 7，其他条件不变，命中同号后直接选择下标 0。再让 7 失去兼容性，此时只有原始下标 2 留下，同号偏好失效。若所有候选都失效，选择函数返回 `BM_NOT_CONNECTED`，不会对空列表计算余数。

#### 为什么两个 Provider 不能照搬
遇到对端也是卡列表时，`SelectMatchedCards` 检查本地首卡能否连对方首卡，选择下标固定为 0。诊断首卡失败时，应首先记录双方的可见顺序。

> 课堂上可以追问，HCOMM 谁当 client 是否决定取模用谁的 rank？在 Proxy 与 Provider 这一类关系中，选卡输入明确使用 Proxy 的 rank，双方要得出一致结果。

**源码**　[选卡 45](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp#L45 "PR src/hybm/csrc/transport/common/urma_card_selector.cpp · L45–68") · [选卡 117](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp#L117 "PR src/hybm/csrc/transport/common/urma_card_selector.cpp · L117–197") · [单卡 814](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L814 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L814–828") · [多卡 UT 2276](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2276 "PR test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp · L2276–2372")

---

<a id="f09"></a>

## 图 09　同一块共享池，为什么要注册两次？

![图 09　同一块共享池，为什么要注册两次？](./pr1949-diagrams/09-mr.svg)

[打开矢量图](./pr1949-diagrams/09-mr.svg)　·　[图集目录](#figures)　·　关联正文　[§10](#s10)　[§11](#s11)　[§12](#s12)　[§18](#s18)　[§37](#s37)

<a id="n09"></a>

### 读图推演　注册报错以后，为什么仍要查设备状态

多卡登记表以区域起址 H 为键，保留原始区域和各卡 Binding。先假设卡 0 已完成注册，卡 1 的 HAL 映射也已建立。此时卡 1 的单卡注册接口返回失败。只知道返回码，还不能直接决定是否解除映射。

#### 卡 1 的两种失败现场
| 条件 | registered | mapped | 回滚的第一步 |
|---|---|---|---|
| 单卡未保留登记 | 假 | 真 | 解除自己建立的 HAL 映射 |
| 单卡仍持有登记 | 真 | 真 | 先对卡 1 请求反注册 |
| 反注册失败 | 真 | 真 | 该卡保留两项，继续检查其他卡 |
| 反注册成功，解除映射失败 | 假 | 真 | 后续释放只需处理剩余映射 |

`Binding::Register` 把注册成功和单卡仍持有该地址登记两种情况都记作 registered。图中下行选用第一种现场。若换成第二种，必须补上卡 1 的反注册步骤。

#### 再检查卡 0
`RollbackRegistrationLocked` 从失败位置倒序遍历到卡 0。卡 1 本次没清完也会继续检查卡 0。只要有一次切卡或释放失败，总体释放结果就不完整，整个 H 对应的登记项要留下。后续再次遇到 H，不能把它当作从未注册的新起址。

> 调试时，每张卡分别记下逻辑号、切换上下文结果、registered、mapped 和最后一次释放返回值。一个笼统的“注册失败”无法说明还剩哪些资源。

**源码**　[多卡 197](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L197 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L197–303") · [多卡 304](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L304 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L304–330") · [单卡 1522](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1522 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L1522–1582") · [多卡 UT 2023](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2023 "PR test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp · L2023–2072")

---

<a id="f10"></a>

## 图 10　准备资源与确认就绪之间还有哪些步骤？

![图 10　准备资源与确认就绪之间还有哪些步骤？](./pr1949-diagrams/10-prepare.svg)

[打开矢量图](./pr1949-diagrams/10-prepare.svg)　·　[图集目录](#figures)　·　关联正文　[§16](#s16)　[§17](#s17)　[§20](#s20)　[§21](#s21)　[§22](#s22)

<a id="n10"></a>

### 读图推演　新来的 peer 为什么先走 Update

把实体运行一段时间再增加成员。假设 P1 先与 P0 建立过通信，实体的 `transportPrepared_` 已经置真。现在 X2 首次出现。进入 Update 并不意味着单卡层已经认识 X2。

| 所在层 | 判断依据 | 这次处理 X2 的结果 |
|---|---|---|
| Entity | 整个实体是否做过 Prepare | 调用 UpdateRankOptions |
| 传输 Compose | 协议、NIC、端点和 Key | 提取传给 URMA 的选项 |
| MultiDevice | X2 应由本地哪张卡承接 | 生成候选路由，按卡送下去 |
| 单卡 | 该 rank 的通道与线程资源是否完整 | 不完整则回到 Prepare，完整则按需导入 Key |

#### 再加入一个已经准备过的 peer
假设同一批还有 X3，两个 Proxy 分别落在不同的卡上。多卡管理器先构造各卡的分组，切换上下文逐组处理。如果后处理的卡失败，回滚逻辑比较候选路由和旧路由，只选出新增或迁移到相应卡的关联去清理。原来就存在且仍在原卡上的 peer 不会因为出现在本批里就被一律删除。

#### 为什么日志里看见 Prepare 成功还会卡在 Join
Prepare 说明准备动作返回成功。ESTABLISH 还要过滤旧实例、登记尚未记录的远端 GVA，并检查通道。单卡管理器可能把该卡其他已准备的非零通道一起纳入轮询。把阻塞日志关联到具体设备实例后，再查看同一卡上的其他 peer。

> 定位顺序可以记成三个问题。实体有没有准备过？这张卡上有没有这个 peer？本次等待究竟包含哪些通道？

**源码**　[Entity 1742](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1742 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1742–1793") · [多卡 404](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L404 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L404–476") · [单卡 1953](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1953 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L1953–2058") · [单卡 2251](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2251 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L2251–2308")

---

<a id="f11"></a>

## 图 11　X2 写 P1 的 4 KiB，数据究竟经过谁？

![图 11　X2 写 P1 的 4 KiB，数据究竟经过谁？](./pr1949-diagrams/11-write.svg)

[打开矢量图](./pr1949-diagrams/11-write.svg)　·　[图集目录](#figures)　·　关联正文　[§23](#s23)　[§24](#s24)　[§25](#s25)　[§26](#s26)　[§30](#s30)

<a id="n11"></a>

### 读图推演　从 GVA 算到设备实际收到的地址

沿用图中的 4 KiB 写。为便于手算，用十六进制示意 R 和 V。R 是远端注册区在调用者视角的全局起址，V 是导入后可供设备使用的视图起址。两者可以不同。

| 量 | 示意值 | 来源 |
|---|---|---|
| R | `0x400000000` | P1 的注册区起址 |
| V | `0x900000000` | X2 上导入后的视图 |
| rAddr | `0x400001000` | 用户给出的目的 GVA |
| offset | `0x1000` | rAddr 减 R |
| translatedRemoteAddr | `0x900001000` | V 加 offset |

#### 只把目的地址向后移
令注册区有效长度为 N，要求传输长度保持 4096。偏移 N − 4096 时，半开区间终点正好是 N，最后访问的字节下标是 N − 1。偏移再加 1 时，起点仍可能在池内，但尾部越界。因此即使已经算出目标 rank，单卡查找注册时还需要完整长度。

#### 再把写改成读
调用者把全局地址放在源位置，本地缓冲成为目的。进入单卡后，`ReadRemote` 和 `WriteRemote` 的参数次序仍是 rank、本地地址、远端地址、长度。`RemoteIo` 通过写入标记确定搬运方向，远端地址的换算不变，本地注册地址则单独校正。

> 如果 L 未注册，请从 SafePut 或 SafeGet 查中转分配器。若远端区间本身不合法，给 L 增加注册无法修复远端描述。

**源码**　[Entry 500](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L500 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L500–589") · [URMA 算子 334](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L334 "PR src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp · L334–382") · [URMA 算子 811](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L811 "PR src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp · L811–848") · [单卡 2376](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2376 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L2376–2451")

---

<a id="f12"></a>

## 图 12　一次批量调用，怎样拆成不同的传输？

![图 12　一次批量调用，怎样拆成不同的传输？](./pr1949-diagrams/12-batch.svg)

[打开矢量图](./pr1949-diagrams/12-batch.svg)　·　[图集目录](#figures)　·　关联正文　[§24](#s24)　[§25](#s25)　[§27](#s27)　[§28](#s28)　[§30](#s30)

<a id="n12"></a>

### 读图推演　报错在第二片第 1 项，原数组是哪一项

先把分组和分片拆成两个坐标变换。假设 X2 发起一个批次，索引 0 和 3 指向同机 P0，其余项全部指向 P1。为讲清索引，先只看前六项。

| 原始下标 | 0 | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|
| 目标 | P0 | P1 | P1 | P0 | P1 | P1 |
| 所属组 | 本地 | 远端 | 远端 | 本地 | 远端 | 远端 |
| 在该组中的次序 | 0 | 0 | 1 | 1 | 2 | 3 |

`groupMap` 保存的是原始下标列表。例如远端组为 [1, 2, 4, 5]，组内次序 2 对应原请求 4。按组构造子数组时必须同时用相同的索引提取源、目的与长度。直接拿“第 2 项”查原数组，可能查到另一对地址。

#### 独立演算 8192 项
现在换成连续的 8192 项 URMA 输入，全部进入同一批处理函数。第 1 片覆盖半开区间 [0, 8190)，第 2 片覆盖 [8190, 8192)。第二片片内下标 1 的原始下标为 8190 + 1 = 8191，即最后一项。下标从 0 开始。

#### 失败时能否整批重试
若错误发生在分组校验期，先确认是否已经开始调用执行器。若错误发生在第二片同步期，要考虑第一片已完成、第二片的部分调用可能已经提交。应按已完成的目标范围和业务允许的重复写语义决定重试范围。

> 复盘时记录原始下标、rank 对、分片起始位置、片内下标和本片已提交的 rank。只记“批量失败”很难还原进度。

**源码**　[分组 25](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L25 "PR src/hybm/csrc/entity/hybm_copy_group_classifier.cpp · L25–85") · [Entity 1369](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1369 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1369–1466") · [URMA 算子 709](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L709 "PR src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp · L709–792") · [多卡 590](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L590 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L590–666") · [HCOMM 45](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/under_api/vendor/ascend/dl_hcomm_api.h#L45 "PR src/hybm/csrc/under_api/vendor/ascend/dl_hcomm_api.h · L45–50")

---

<a id="f13"></a>

## 图 13　同机已经连上 URMA，这次一定走它吗？

![图 13　同机已经连上 URMA，这次一定走它吗？](./pr1949-diagrams/13-local.svg)

[打开矢量图](./pr1949-diagrams/13-local.svg)　·　[图集目录](#figures)　·　关联正文　[§11](#s11)　[§21](#s21)　[§25](#s25)　[§29](#s29)　[§40](#s40)

<a id="n13"></a>

### 读图推演　同样是 128 MiB，哪一批能尝试本地 URMA

设 X2 和 P0 在同一台 A5。X2 已经映射 P0 的池，设备与方向正确，调度已进入优先 HOST_SHM 的按组分支。以下每组总量都是 128 MiB。先只看数量门槛，暂不判断设备最终执行结果。

| 每项大小 | 项数 | 只看项数的判断 |
|---|---:|---|
| 64 MiB | 2 | 太少，不进入本地引擎执行 |
| 2 MiB | 64 | 达到下限，继续检查 |
| 4 KiB | 32,768 | 在范围内，继续检查 |
| 2 KiB | 65,536 | 正好达到上限 |
| 1 KiB | 131,072 | 超过上限 |

#### 入口数量与本地组数量不同
再设一次调用共 100 项，40 项访问同机 P0，60 项访问远端 P1。分组后本机只有 40 项。如果拿原始的 100 与阈值 64 比，就会错误地预测本机路径。还要核实是否进入了按组调度，优先候选是否真的是 HOST_SHM。

#### 返回值要分三种
没有取到 optional 的值，调用方继续原有候选。取到成功值，本组已由本地引擎处理。取到错误值，本次尝试已经有明确执行结果，不能把失败吞掉，再假定后面的候选一定能重做。

> 对照第 40 节的 A5 记录。数据校验通过可以证明对应样本读写正确。要证明是本地 URMA 在执行，还要补充实际命中分支、引擎初始化和执行返回的证据。

**源码**　[Entity 2001](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L2001 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L2001–2012") · [算子 Compose 306](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L306 "PR src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp · L306–333") · [Segment 945](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L945 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L945–996") · [本地拷贝 30](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/common/hybm_local_copy_define.h#L30 "PR src/hybm/csrc/common/hybm_local_copy_define.h · L30–36")

---

<a id="f14"></a>

## 图 14　P0 主动写 P1，旧客户端去了哪里？

![图 14　P0 主动写 P1，旧客户端去了哪里？](./pr1949-diagrams/14-g2g.svg)

[打开矢量图](./pr1949-diagrams/14-g2g.svg)　·　[图集目录](#figures)　·　关联正文　[§06](#s06)　[§08](#s08)　[§19](#s19)　[§25](#s25)　[§27](#s27)　[§28](#s28)

<a id="n14"></a>

### 读图推演　Provider 可以收连接，为什么不能任意主动写

在 P0 上把目标逐个换成 P1、P0、X2。X2 有设备端点，P0 可以为它准备通道。但 X2 没有提供一个供 P0 以 G2G 写入的池。回答这个问题要同时检查 BM 的调用限制、Entity 的地址归属和 Transport 的路由类型。

| 请求 | 单笔 Provider 路径 | 批量 Provider 路径 |
|---|---|---|
| P0 池 → P1 池 | 可走 WriteRemote | 区间合法时可进入批量写 |
| P1 池 → P0 池 | 可走 ReadRemote | 源不在本池，拒绝 |
| P0 池 → P0 池 | 两端都在本池，拒绝 | 目标不是其他 Provider，拒绝 |
| 其他两端的池互拷 | 两端均不在本池，拒绝 | 源不在本池，拒绝 |

#### 完整追踪一条正确的读
P0 请求从 P1 读回，stream 为空、flags 为 0，方向为全局 Host 到全局 Host。Entity 要求目的区间完整落在本地池，源解析到另一 rank。算子把本地目的转换为本机可用地址，远端仍用全局地址。多卡层核对 P1 的路由属性并切入首卡，单卡再验证远端区间和本地注册。

#### 分清三次角色判断
P0 是提供内存的 Provider。在 P0 与 P1 的 HCOMM 关系里，rank 更大的 P1 为 client。可是这笔读仍由 P0 的应用发起。由此可见，持有内存、建立连接和执行读写对应三个不同的问题。

> 调试时若发现路由存在但 Dispatch 返回未连接，除了看卡号，还要看 route.provider。可接纳 Proxy 的连接，不等于可把这个 Proxy 当作远端池。

**源码**　[Entry 500](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L500 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L500–516") · [Entity 1226](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1226 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1226–1288") · [Entity 1369](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1369 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1369–1466") · [多卡 512](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L512 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L512–589") · [URMA 算子 362](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L362 "PR src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp · L362–397")

---

<a id="f15"></a>

## 图 15　同步 API 返回错误，设备上还可能有任务吗？

![图 15　同步 API 返回错误，设备上还可能有任务吗？](./pr1949-diagrams/15-pending.svg)

[打开矢量图](./pr1949-diagrams/15-pending.svg)　·　[图集目录](#figures)　·　关联正文　[§26](#s26)　[§28](#s28)　[§30](#s30)　[§34](#s34)　[§37](#s37)

<a id="n15"></a>

### 读图推演　用两个线程演算一次在途计数

假设 X2 的线程 A 和线程 B 共享同一单卡管理器，同时访问 P1。每次示意提交只给 P1 增加一项。每个线程跟踪自己的完成记录，排空逻辑则按管理器内的 rank 计数观察整体进度。

| 时间 | 线程 A | 线程 B | P1 在途数 |
|---|---|---|---:|
| t0 | 第一笔登记完毕 | 尚未提交 | 1 |
| t1 | 等待设备通知 | 第二笔登记完毕 | 2 |
| t2 | 仍在等待 | 确认没有提交，回滚 | 1 |
| t3 | 同步成功，移除记录 | 无本次在途项 | 0 |

#### 只改变 t2
若第二笔启动返回失败，但 `mayHaveSubmitted` 为真，B 设置 `launchUncertain` 并保留相关记录。此时计数仍是 2。到 t3，A 的成功只对已确认的任务生效，不能替 B 将计数减到 0。若之后没有完成确认，P1 的移除流程会继续等待。

#### 为什么中转块也受这个结果影响
本地未注册缓冲经 Swap 中转时，设备可能仍在使用本次刚分配的那块内存。`CopyWithSwap` 比较调用前后当前线程的 pending 数。失败后如果多了在途记录，自动归还该块可能导致下次请求过早复用它，因此要取消本次自动归还。

> 核对一个同步写错误时，区分启动返回值、是否可能已提交、是否已经同步成功。仅凭 API 返回错误无法把本次传输当作完全没有发生。

**源码**　[URMA 算子 795](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L795 "PR src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp · L795–883") · [单卡 2814](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2814 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L2814–2868") · [单卡 3230](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3230 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L3230–3319") · [单卡 783](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L783 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L783–794")

---

<a id="f16"></a>

## 图 16　退组时，谁来证明远端已经停手？

![图 16　退组时，谁来证明远端已经停手？](./pr1949-diagrams/16-leave-compare.svg)

[打开矢量图](./pr1949-diagrams/16-leave-compare.svg)　·　[图集目录](#figures)　·　关联正文　[§06](#s06)　[§31](#s31)　[§32](#s32)　[§34](#s34)　[§36](#s36)

<a id="n16"></a>

### 读图推演　谁发 LEAVE，Store 就一定要等谁吗

把客户端是否请求等待和服务端是否真正进入等待分开。客户端通过 `NeedsRemovalAck` 判断是否附带移除确认要求。服务端创建新的待办前，还要检查请求号、已知成员角色及可用的发送器。

| 新请求的条件 | Store 的行为 |
|---|---|
| X2 普通退组，未请求等待 | 更新成员，按需要分发删除，不等待各个成功回执 |
| P1 请求等待，但请求号为 0 | 不满足本次 drain 条件 |
| P1 有效请求，要求等待，没有发送器 | 返回错误，无法建立确认过程 |
| P1 有效请求，存在发送器，无关联 peer | 无待办可等，能够直接回复 |
| P1 有效请求，有关联 peer | 保存待办、消息 ID 和截止时间，稍后回复 |

#### 正确理解“关联”
P1 离组前，假设 P0 和它已经双向连接，X2 只在一个方向进入 EXCHANGING，X3 仍然两向 IDLE。三者都处于 ACTIVE 或 CHECKED_IN。此时 P0 和 X2 会计入，X3 不计入。只统计已完全建链的 peer 会漏掉可能已导入过部分资源的 X2。

#### 对照旧版
旧版在同样的场景中还要回到私有会话表，确认哪些存活会话已经对外暴露资源、哪些已经静默。PR 版把需要确认的对象放到 Store 的待办里，具体设备清理仍在每个 peer 本地执行。

> 表格只讨论没有旧 pending 记录的新请求。如果 P1 之前已超时留下记录，先走图 19 的重试判断。

**源码**　[旧·群组 401](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L401 "旧版 src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L401–433") · [旧·控制服务 335](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L335 "旧版 src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp · L335–378") · [Entry 489](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L489 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L489–499") · [报文 420](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L420 "PR src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp · L420–446") · [群组 377](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L377 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L377–475")

---

<a id="f17"></a>

## 图 17　P1 退组，一条 REMOVE 怎样往返？

![图 17　P1 退组，一条 REMOVE 怎样往返？](./pr1949-diagrams/17-remove.svg)

[打开矢量图](./pr1949-diagrams/17-remove.svg)　·　[图集目录](#figures)　·　关联正文　[§31](#s31)　[§32](#s32)　[§33](#s33)　[§34](#s34)　[§35](#s35)

<a id="n17"></a>

### 读图推演　给两条 REMOVE 分配同一个请求号会怎样

先回到图 17。17 对应 P1 发给 Store 的原始 LEAVE，42 对应 Store 发给 X2 的删除命令。下面扩展示例，在同一轮中 P0 也退出，Store 要让 X2 同时删除 P0 和 P1。

#### 分组键决定一个包能包含谁
`ProcessBatch` 按执行 rank 和操作类型分组。两项请求的执行者都是 X2，操作都是 REMOVE，可能被打成同一包。`SendBatchGroup` 取该组首项的请求号，随后组包函数把实际发出的请求号写回各目标对应的待办。

| 待办记录 | 执行者 | 假定合包后的请求号 |
|---|---|---:|
| pendingLeaves_[1] | X2 | 42 |
| pendingLeaves_[0] | X2 | 42 |

#### 收到 ACK，为什么必须再看 target
只查发送者 X2 和请求号 42，无法区分是在确认删除 P0 还是 P1。Store 还需要读取结果项中的目标 rank，找到这个目标的待办，再核对发送者及请求号。若同包回调失败，dispatcher 会把总体失败结果写入各目标项，不能因为某个目标本地步骤已经做完就推断服务端也删除了它。

#### 反过来读日志
先从 P1 等待的集合找到缺失的执行者，再查包含 P1 的实际发包记录，并检查同一批里的其他目标。这样可以解释为何只盯 P1 对应的局部操作，看起来全成功，最终仍然没有收到对 P1 有效的确认。

> 这是对合包分支的教学推演。图中正常案例只跟踪 P1 一次退出，三条发给不同 peer 的消息各用自己的编号。

**源码**　[群组 1159](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1159 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L1159–1216") · [群组 1285](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1285 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L1285–1309") · [分发 253](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L253 "PR src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp · L253–280") · [群组 1029](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1029 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L1029–1088")

---

<a id="f18"></a>

## 图 18　REMOVE 与业务写并发，谁先拿到锁？

![图 18　REMOVE 与业务写并发，谁先拿到锁？](./pr1949-diagrams/18-drain-race.svg)

[打开矢量图](./pr1949-diagrams/18-drain-race.svg)　·　[图集目录](#figures)　·　关联正文　[§30](#s30)　[§32](#s32)　[§34](#s34)　[§35](#s35)　[§37](#s37)

<a id="n18"></a>

### 读图推演　一次删除两个 rank，谁先停止接收新任务

把图 18 扩展到 `RemoveRanks({P1, P0})`。这里假定两个目标位于同一单卡管理器的同一次独立部署调用中。它会先给全部目标设置 draining，再按顺序观察各自的在途计数。

#### 用一条时间线讲清共享截止时间
| 相对时刻 | 动作 | 推论 |
|---|---|---|
| 0 秒附近 | 依次标记 P1 和 P0，建立本次截止时间 | 开始等 P1 时，P0 也已拒绝新提交 |
| 第 80 秒 | P1 的计数归零 | 转去看 P0，不重置本次预算 |
| 第 100 秒 | P0 仍为 1 | 仍在等待旧提交的完成 |
| 约 105.1 秒 | P0 仍未归零 | 本次排空返回超时，不进入后续逐个拆链循环 |

#### 为什么 P1 明明为零，却可能仍保有通道
这段实现把“等全部目标排空”和“持独占锁逐个拆资源”分为两个阶段。只要第一阶段中途超时，第二阶段就还没有开始。若全部计数均为 0，实际拆除时某个 rank 失败，循环会继续尝试其余 rank，并保留第一个错误作为总体结果。

#### 看错分支会得到相反结论
独立部署先设 draining 和等待计数。另一分支有故障标记和中止线程流的做法。阅读同一函数时要先确认 `standalone_`，否则会误以为正常独立退组也会中止所有业务流。

> 时间采用默认 T = 100 秒。调度、轮询和上层消息耗时各自存在，105.1 秒是此处等待预算，无法作为接口完成时刻的保证。

**源码**　[单卡 65](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L65 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L65–73") · [单卡 783](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L783 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L783–794") · [单卡 2199](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2199 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L2199–2248") · [单卡 2820](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2820 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L2820–2868")

---

<a id="f19"></a>

## 图 19　超时之后，迟到的 ACK 还有用吗？

![图 19　超时之后，迟到的 ACK 还有用吗？](./pr1949-diagrams/19-late-ack.svg)

[打开矢量图](./pr1949-diagrams/19-late-ack.svg)　·　[图集目录](#figures)　·　关联正文　[§32](#s32)　[§33](#s33)　[§34](#s34)　[§35](#s35)　[§36](#s36)

<a id="n19"></a>

### 读图推演　把迟到 ACK 放回原来的时间线

下表把 Store 建立等待记录作为 0 秒。设默认等待预算为 130 秒，P1 的连接始终存在，回调已经挂入。所有编号和到达时刻仅用于推演。

| 时刻 | 到达事件 | Store 还在等谁 |
|---|---|---|
| 0 秒 | 发出三条 REMOVE | P0、X2、X3 |
| 2 秒 | P0 成功 #41，X3 成功 #43 | X2 |
| 90 秒 | X2 的错误编号 #17 | X2 |
| 约 130 秒 | 驱动发现到期且集合非空，原请求收到超时 | X2，旧回复已消费 |
| 132 秒 | P1 立刻重试等待型 LEAVE | 仍有 X2，重试失败 |
| 138 秒 | X2 的匹配成功 #42 终于到达 | 空，旧记录仍在 |
| 140 秒 | P1 再次重试等待型 LEAVE | 满足清旧记录条件，本次成功 |

#### 超时发生在哪个线程
`DrivePendingTransitions` 在锁内观察集合与截止时间，收集要执行的回复，并在锁外调用。超时回复后，原来的回复函数被清掉。迟到的成功 ACK 只更新待办。当回复已经不存在时，驱动不会再次向同一请求发送第二份结果。

#### 迟到与本地排空失败要区分
上表示例可以理解为一份已经产生的成功结果延迟到达。若 X2 实际返回的是排空失败，不能自行假设随后必然产生新的成功回执。应当检查 X2 的清理结果、服务端发送记录和后续处理证据。

> 这个分支说明为何只延长客户端等待时间不一定有效。要先找出是谁没有确认，以及它是没有完成清理，还是没有交付有效结果。

**源码**　[群组 418](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L418 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L418–448") · [群组 907](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L907 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L907–938") · [群组 1029](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1029 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L1029–1088") · [群组 1128](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1128 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L1128–1157") · [群组 UT 340](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/smem/store/test_group_manager.cpp#L340 "PR test/ut/testcase/smem/store/test_group_manager.cpp · L340–361")

---

<a id="f20"></a>

## 图 20　LEAVE 成功后，哪一步才允许释放共享池？

![图 20　LEAVE 成功后，哪一步才允许释放共享池？](./pr1949-diagrams/20-teardown.svg)

[打开矢量图](./pr1949-diagrams/20-teardown.svg)　·　[图集目录](#figures)　·　关联正文　[§31](#s31)　[§35](#s35)　[§36](#s36)　[§37](#s37)　[§41](#s41)

<a id="n20"></a>

### 读图推演　最后一张图，如何验证没有提前释放

从 P1 的退出现场拿出四份信息。Store 的待确认集合、Entry 的状态、各张卡的注册记录、传输对象关闭结果。每份证据都解释一个不同层次的问题。

| 现场 | 初步判断 | 下一处检查 |
|---|---|---|
| 显式 Leave 返回错误，joined_ 仍为真 | 可能在清加入标志前就返回 | Store 连通性与待确认集合 |
| Destroy 返回，Entry 仍在 | void 接口不表示销毁完成 | Uninitialize 的布尔结果 |
| 对端都已确认，池仍存在 | 还可能有本机 MR 或 HAL 映射 | 每卡 Binding 和 RetainsRegistration |
| 提示传输关闭失败 | 有仍被引用的资源被保留 | 单卡移除结果、多卡逐卡关闭结果 |
| 全局退出未走到底层 runtime | 某个条目不允许继续销毁 | 遍历剩余 Entry 逐一核对 |

#### 最后五分钟的课堂推演
先假设所有远端都已成功处理 P1 的删除。再给 P1 自己的卡 1 留下一份未注销的 MR。此时 Store 可以回复离组成功，HyBM 仍需保留底层池。反过来，P1 的本地计数全为 0，但 X2 的确认尚未到达，SMEM 也不能据此结束需要等待确认的销毁。

#### 把结论带回实际测试
核对第 40 节的 A5 记录时，把数据正确性、建链条件和退出清理分开报告。看到进程返回 0 又看到设备引用错误，只能说明需要进一步定位。仅凭这两条现象，无法断定是迟到 ACK、MR 未释放，还是其他设备引用没有归还。

> 最后想一想，如果只能在日志里增加四个观察字段，建议先选退出 rank、执行 peer、实际 REMOVE 请求号和阶段结果。再用单卡计数和 Binding 解释失败原因。

**源码**　[BM 176](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm.cpp#L176 "PR src/smem/csrc/smem_bm/smem_bm.cpp · L176–195") · [BM 778](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm.cpp#L778 "PR src/smem/csrc/smem_bm/smem_bm.cpp · L778–796") · [Entry 225](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L225 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L225–282") · [Entry 管理 494](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry_manager.cpp#L494 "PR src/smem/csrc/smem_bm/smem_bm_entry_manager.cpp · L494–527") · [Entity 2171](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L2171 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L2171–2222")

---

<a id="chapters"></a>

## 正文目录

建议先读第 1–6 节，了解旧版的私有控制服务。追一笔拷贝可从第 23 节起读，排查退出问题从第 31 节起读。正文每节末尾的源码链接固定到所讲提交，标有“旧”的链接指向基线。

- **导读**
  - [01 从一次远端写看懂这次重构](#s01)
  - [02 用四个 rank 贯穿整堂课](#s02)
  - [03 认清两套 Compose 和六份状态](#s03)
- **旧版**
  - [04 创建时已有两条控制路径](#s04)
  - [05 入组后还要完成私有握手](#s05)
  - [06 Provider 主动拷贝与会话退出](#s06)
- **创建与注册**
  - [07 SMEM 如何把请求变成一份配置](#s07)
  - [08 Entity 何时选择单卡和多卡](#s08)
  - [09 可见卡 0、物理号和端点 ID](#s09)
  - [10 从地址窗口到真实共享池](#s10)
  - [11 同机共享池如何建立与重用](#s11)
  - [12 一段 DRAM 怎样注册到多张卡](#s12)
  - [13 两份导出材料如何装入 JOIN](#s13)
- **入组与建链**
  - [14 从 Join 到 ACTIVE 要过哪些关](#s14)
  - [15 Store 维护两套状态机](#s15)
  - [16 ADD 上半场，导入 Entity](#s16)
  - [17 ADD 下半场，导入切片和 Key](#s17)
  - [18 端点列表和池 Key 怎样一一对应](#s18)
  - [19 选卡先看可连性，再看编号](#s19)
  - [20 从 Compose 到单卡 Prepare](#s20)
  - [21 ESTABLISH 与真正的就绪条件](#s21)
  - [22 怎样判断一条链路仍可用](#s22)
- **拷贝与完成**
  - [23 从 smem_bm_copy 追到 Entity](#s23)
  - [24 地址归属、可访问范围和 rank](#s24)
  - [25 数据面的 Compose 怎样选择算子](#s25)
  - [26 例一，X2 向 P1 远端写 4 KiB](#s26)
  - [27 例二，P0 主动写入或读回 P1](#s27)
  - [28 例三，批量请求怎样拆分与同步](#s28)
  - [29 例四，X2 访问同机 P0 的池](#s29)
  - [30 未注册内存、Swap 与在途计数](#s30)
- **退组与销毁**
  - [31 谁要等 REMOVE 的确认](#s31)
  - [32 P1 正常退组的完整时序](#s32)
  - [33 如何判断一条 ACK 真的有效](#s33)
  - [34 对端收到 REMOVE 后怎样清理](#s34)
  - [35 超时、重连和迟到的回执](#s35)
  - [36 Leave、Destroy 与 Uninit 的边界](#s36)
  - [37 MR 没有解除时为什么仍要保留池](#s37)
- **对照与实战**
  - [38 融合部署借给了独立部署哪些能力](#s38)
  - [39 动态成员、扩容和异常恢复](#s39)
  - [40 用已有的 A5 记录验证流程判断](#s40)
  - [41 按首个失败阶段定位问题](#s41)
  - [42 课堂实验与单测阅读清单](#s42)
  - [43 用六个问题复述整条调用链](#s43)

---

<a id="s01"></a>

## 01　从一次远端写看懂这次重构

如果一个 Proxy 要向远端 Provider 的池内写入 4 KiB，谁告诉它该连哪张卡？谁给它这张卡的内存 Key？Provider 退出时，谁确认这笔写已经结束？这三个问题串起了 PR 的主要改动。

### 先看三条路径
| 问题 | 旧版 · 207e0749 | PR 版 · aab316f5 |
|---|---|---|
| 谁交换资源 | Store 组织入组，随后 URMA 私有连接再交换选中卡和 Key | Store 的 ADD 携带 Entity 与 Slice，两端在导入时确定设备和 Key |
| 谁发起拷贝 | Proxy 经 DataOp 和专用代理，Provider 经控制服务和额外客户端 | 两端都经 HostComposeDataOp，Provider 由多卡管理器分发 |
| 谁确认退出 | Store 回复成员退出，私有会话另做 DRAIN / QUIESCED | 指定 Provider 请求 drain，Store 收齐匹配的 REMOVE 成功 ACK 再回复 |

### 45 分钟串讲路线
用 5 分钟讲清四个 rank 与两套 Compose，7 分钟对照旧握手，13 分钟拆解新入组和多卡选路，10 分钟演算单笔与批量写，最后 10 分钟让听众判断迟到 ACK 能否安全释放池。第 40 节提供真实故障案例。

### 版本和边界
取自 [GitCode PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949/diffs) 的 Git 对象。源分支是 `refac`，目标为 `master`。共同基线至 PR 头共 **63 个文件，增加 4,369 行，删除 4,194 行**。核对时目标头为 `82715849`，GitCode 试合并为 `d42e339d`。两组差异的稳定补丁 ID 一致。试合并引用不代表已经合入。

> 主线限定为 BM、独立部署、Device URMA。文中“旧版”指共同基线，“新版”指本次 PR 快照。示例地址、编号和事件顺序用于推演，未做真机性能或兼容性测试。

**源码**　[旧·Entity 2085](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L2085 "旧版 src/hybm/csrc/entity/hybm_entity_default.cpp · L2085–2125") · [Entity 1942](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1942 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1942–1994") · [群组 410](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L410 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L410–475")

---

<a id="s02"></a>

## 02　用四个 rank 贯穿整堂课

下面假设两个节点，协议层配置与拓扑允许目标链路。P 表示出池的 Provider，X 表示使用池的 Proxy。字母后面的数字就是 rank，所有示例沿用这套编号。

```mermaid
flowchart LR
  subgraph A[节点 A]
   X2[X2 · Proxy] -->|同机映射| P0[P0 · Provider]
  end
  subgraph B[节点 B]
   X3[X3 · Proxy] -->|同机映射| P1[P1 · Provider]
  end
  P0 <-->|G2G| P1
  X2 -->|远端| P1
  X3 -->|远端| P0
```

| 进程 | 本地贡献 | 设备可见顺序示例 | 本课任务 |
|---|---|---|---|
| A 上 P0 | 2 GiB DRAM | 物理卡 [5, 2] | 接受本机映射，向 P1 发 G2G |
| B 上 P1 | 3 GiB DRAM | 物理卡 [7, 2] | 被远端写入，最后主动退组 |
| A 上 X2 | 0 | 使用物理卡 2 | 读 P0 的本地池，写 P1 的远端池 |
| B 上 X3 | 0 | 使用物理卡 7 | 本地使用 P1，远程访问 P0 |

### 自测第一题
假设四个 rank 都已加入，且除角色剪枝外没有其他限制。四个点最多组成 6 对无向关系，去掉 X2 与 X3，剩下 **5 对关系、10 条有向建链状态**。P1 退出时，P0、X2、X3 都可能要处理它的 REMOVE。

> “P1 在 B 节点”只描述内存归属。X3 可以把同机的 P1 池映射进自己的地址空间，拷贝分组有时把这个地址算作 X3 本地。P1 的 rank 身份仍然是 1。

**源码**　[BM 400](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm.cpp#L400 "PR src/smem/csrc/smem_bm/smem_bm.cpp · L400–426") · [群组 493](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L493 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L493–531") · [Segment 1145](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1145 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L1145–1210")

---

<a id="s03"></a>

## 03　认清两套 Compose 和六份状态

从上往下读创建流程，再从下往上看一次拷贝怎样完成。最容易混淆的是两个 Compose。一个安排通信资源，一个为每笔数据操作挑执行器。

**资源准备**　`SMEM` → `Entity` → `ComposeTransport` → `单卡或多卡`

**数据提交**　`Entity` → `HostComposeDataOp` → `Device URMA 算子` → `已选传输实例`

| 看哪一层 | 主要状态 | 它能回答什么 |
|---|---|---|
| SMEM / Store | `joined_`、`states_`、`links_` | 哪些 rank 应当通信？谁已被提升为 ACTIVE？ |
| MemEntityDefault | `importedRanks_`、`importedMemories_` | 有哪些对端描述和 Key？何时准备传输、何时清理？ |
| HybmConnBasedSegment | `importedProviders_`、`localShmBase_` | 这段 GVA 属于谁，是否已有同机映射？ |
| ComposeTransportManager | `transports_`、`selectedCards_`、`connectedProtocols_` | 有哪些协议实例？Proxy 对某个 Provider 选了哪张卡？ |
| 多卡 / 单卡 Transport | `routes_`、`remoteRanks_`、`pendingCounts_` | 在哪张卡上，使用哪个通道和内存视图？还有多少提交待确认？ |
| HostComposeDataOp | `rankProtocols_`、具体 DataOp | 这次优先用 SHM、URMA，还是其他可用算子？ |

> 初始化时 HostComposeDataOp 从传输 Compose 取出具体的子管理器，交给 DataOpDeviceURMA。热路径因此可以直接调用单卡或多卡管理器。不要把两套 Compose 画成每笔 IO 必经的两层串联转发。

**源码**　[Entity 1995](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1995 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1995–2029") · [传输 Compose 414](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L414 "PR src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp · L414–452") · [算子 Compose 36](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L36 "PR src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp · L36–103") · [多卡 512](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L512 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L512–564")

---

<a id="s04"></a>

## 04　创建时已有两条控制路径

旧版的 SMEM 负责群组成员与建链编排。独立 URMA 又维护专用的 Provider 监听端和 Proxy 客户端，处理按卡协商。先分开看二者各自准备的对象。

### Provider 进程 P1
1. `SmemBmEntry::Initialize` 设置 Store 回调并创建 Entity。旧 `InitTransManager` 判断独立部署角色，Provider 直接进入 `InitProviderService`。
2. `UrmaProviderControlServer::Init` 枚举可见卡。每张卡一个 `UrmaProviderDevice`，里面已有 `DeviceUrmaTransportManager`。服务侧按被动模式打开，另建监听 socket 并生成 control URL。
3. `ReserveMemorySpace` 先由 Segment 映射共享池。Entity 将整池 HVA、大小、GVA 和 rank 交给 `providerServer_->RegisterMemory`，逐卡注册。`Start` 启动接收循环。
4. `AllocLocalMemory` 给池建立切片。旧 Device 传输路径跳过这次常规 DRAM 注册。导出 Entity 时把控制 URL 写入 `nic`。有 `providerServer_` 的路径跳过普通 DataOp 初始化。

### 这套对象如何保留设备上下文
旧服务的每个设备包装对象保存自己的上下文，切卡时要恢复对应环境。重构后，多卡管理器用 Card 保存这些数据，按操作切换上下文。旧 UrmaProviderDevice 和 UrmaProviderContext 随之移除。原头文件仍保留 RDMA 上下文。

### Proxy 进程 X2
`InitTransManager` 创建传输 Compose 并标记 `isProxy`。旧 `OpenTransport` 选出 `UrmaProxyTransportManager`，其内部再持有单卡设备。Proxy 仍创建 HostComposeDataOp，有资格走本机 SHM 或远端 URMA。

> 此时 Store 可以告诉 X2 去哪里找到 P1。P1 的具体卡和可用远端内存 Key 要等下一阶段的私有协商才能确定。

**源码**　[旧·Entity 2050](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L2050 "旧版 src/hybm/csrc/entity/hybm_entity_default.cpp · L2050–2134") · [旧·Entity 203](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L203 "旧版 src/hybm/csrc/entity/hybm_entity_default.cpp · L203–224") · [旧·控制服务 37](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L37 "旧版 src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp · L37–108") · [旧·传输 Compose 148](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L148 "旧版 src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp · L148–172") · [旧·Proxy 82](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L82 "旧版 src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp · L82–99") · [多卡 27](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L27 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L27–82")

---

<a id="s05"></a>

## 05　入组后还要完成私有握手

先有 JOIN、ADD，再有 ESTABLISH。旧 Proxy 在导入切片后调用 `PrepareDeviceProviderLinks`，跳过本机 Provider，按已导入的远端池组装 `providerControlUrl` 和 `providerGvaBase`。专用 Proxy 的 `Prepare` 解析地址并缓存 Provider 信息。

```mermaid
sequenceDiagram
    participant p0 as X2 · Proxy
    participant p1 as P1 · 控制服务
    participant p2 as P1 · 单卡
    p0->>p1: ConnectToHost 后发送 HELLO
    p1->>p2: 筛选兼容卡，查询池 Key，Prepare
    p1-->>p0: OFFER · 卡端点 / 池范围 / Key / port
    p0->>p1: X2 导入并等待通道，发送 READY
    p2-->>p1: P1 在本端等待对应 rank 的通道就绪
    p1-->>p0: 检查 READY 后返回 ACK
```

### 各帧分别解决什么
- **HELLO** 带发起方 rank、物理设备号、协议和端点。P1 在兼容候选里优先找同物理号，找不到则按发起 rank 对候选数取模。
- **OFFER** 给出这一张卡的私有数据、GVA 基址、池长和 Key。X2 校验 rank、协议与范围，把 Key 地址更新为本端所用的 Provider GVA，调用单卡 `Prepare`。
- **READY / ACK** 汇合两边各自的就绪结果。图中两侧的通道等待可以并行。握手成功后保留控制连接，用于后续会话管理。

> 私有 ACK 只完成这条会话。Store 的 ESTABLISH_ACK 和最终的 PROMOTE 仍有各自的状态条件。大块业务数据经 HCOMM 传输。

**源码**　[旧·Entity 813](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L813 "旧版 src/hybm/csrc/entity/hybm_entity_default.cpp · L813–839") · [旧·Proxy 200](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L200 "旧版 src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp · L200–306") · [旧·控制服务 213](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L213 "旧版 src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp · L213–296") · [旧·帧定义 16](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.h#L16 "旧版 src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.h · L16–30")

---

<a id="s06"></a>

## 06　Provider 主动拷贝与会话退出

P0 既要对外提供池，也可能主动向 P1 写。旧版为这两个方向分别维护服务对象和出站客户端，因而同一个 Provider 有两套连接管理入口。

**被访问**　`对端 Proxy` → `控制服务会话` → `UrmaProviderDevice` → `单卡 Transport`

**主动发起**　`P0 的 Entity` → `控制服务 DataCopy` → `额外 PeerClient` → `单卡 Transport`

### P0 写 P1 时，谁负责地址换算
`ConnectProviderPeers` 仅为符合条件的对端 Provider 组织选项，按需在可见设备 0 上再开一个 `UrmaProxyTransportManager`。这是 `providerPeerClient_`，也会连接对方的私有服务。

旧 Entity 的 `CopyData` 命中 `GetUrmaProvider()` 就提前转给服务。服务检查方向和范围，经 `RegisterPeerPool` 确保出站客户端可用本地池，然后按 `本地 HVA = 池 HVA +（本地 GVA − 池 GVA）` 换算，调用客户端的 WriteRemote 或 ReadRemote。批量路径在服务里校验、分片、按 peer 分组和同步。

### 旧版也有排空机制
Store 的 Checkout 安排 REMOVE 后即可回复。私有会话另行处理退出。服务把会话置为 closing，对已暴露且尚未静默的存活会话发 `DRAIN`，等 `QUIESCED` 或会话结束。Proxy 标记 draining，检查在途计数，排空后尝试发 `QUIESCED`，再清理单卡资源。超时可保留资源。

> 新版删掉了该 URMA 私有会话层。后文要追问的是谁接替了旧会话提供的退出确认，以及哪些数据面保护继续保留。

**源码**　[旧·Entity 976](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L976 "旧版 src/hybm/csrc/entity/hybm_entity_default.cpp · L976–1022") · [旧·Entity 1431](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1431 "旧版 src/hybm/csrc/entity/hybm_entity_default.cpp · L1431–1454") · [旧·控制服务 479](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L479 "旧版 src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp · L479–560") · [旧·控制服务 335](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L335 "旧版 src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp · L335–378") · [旧·Proxy 329](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L329 "旧版 src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp · L329–386") · [旧·群组 401](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L401 "旧版 src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L401–433")

---

<a id="s07"></a>

## 07　SMEM 如何把请求变成一份配置

以 `smem_bm_init` 后调用 `smem_bm_create2` 的 BM 用法为例。创建阶段得到可参加入组的本地对象，向远端发起拷贝还需要完成 Join。

**创建**　`create2` → `填充 hybm_options` → `Entry.Initialize` → `Entity 与池就绪`

### 三处“角色”分别给谁用
| 位置 | 判断依据 | 实际用途 |
|---|---|---|
| SMEM 创建层 | 独立模式下 `localDRAMSize > 0` 推导 Provider，否则为 Proxy。显式角色标志须一致 | 写入 `clusterRole`，Proxy 本地 DRAM 和 HBM 都应为零 |
| Entry / Store | `DeriveRankRole` 按本地 DRAM 与 HBM 是否都为零推导 `rankRole_` | JOIN 消息携带，服务端据此剪掉 Proxy 对，判断 drain 请求 |
| Entity / Segment | 初始化按 `ResolveHostComboRole` 读取配置，Segment 在校验和预留时解析角色 | 决定打开几张卡、是否出池、哪些映射属于本机 |

`maxDramSize` 变成每个 rank 的 `maxDRAMSize`。`localDRAMSize` 变成 `hostVASpace`，表示这一端实际贡献的容量。X2 的前者可以非零，后者为零。

### 入口限制是理解后续分支的前提
BM 为独立 Device URMA 补 `HOST_SHM`。这条组合路径要求只配一种相应传输方式，池只使用 DRAM。`smem_bm_create2` 解析节点身份，并把 rank、worldSize、设备号、协议及部署模式交给 HyBM。用户在本地仍可使用设备缓冲区做数据源或目的。

> Store 的 `providerRanks_` 另从 externalInfo 识别 Provider 切片。仅凭一个 rank 在 Store 中被标为有内存贡献，无法反推客户端一定会请求 drain。

**源码**　[BM 400](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm.cpp#L400 "PR src/smem/csrc/smem_bm/smem_bm.cpp · L400–426") · [BM 471](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm.cpp#L471 "PR src/smem/csrc/smem_bm/smem_bm.cpp · L471–550") · [Entry.h 130](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.h#L130 "PR src/smem/csrc/smem_bm/smem_bm_entry.h · L130–134") · [群组 1534](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1534 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L1534–1544")

---

<a id="s08"></a>

## 08　Entity 何时选择单卡和多卡

`MemEntityDefault::Initialize` 先校验并保存配置，依次初始化 TagManager、扩展库、Segment、Transport 和 DataOp。随后 Entry 才调 `hybm_reserve_mem_space`。这个顺序决定了哪些角色信息已经可用。

**初始化**　`InitSegment` → `InitTransManager` → `InitDataOperator` → `Reserve`

| 分支 | 传给 Transport 的关键信息 | 创建出来的对象 |
|---|---|---|
| 独立 URMA Provider | `standalone=true`，`allVisibleDevices=true` | Compose → MultiDevice → 每张可见卡一个 DeviceUrma |
| 独立 URMA Proxy | `standalone=true`，`allVisibleDevices=false` | Compose → 单个 DeviceUrma，记录 `singlePhyId_` |
| 融合 Device URMA | 不打开独立、多卡标志 | 需要传输时走 Compose → DeviceUrma |
| 独立 Device RDMA | Provider 走服务分支，Proxy 设置 `isProxy` | 保留 RdmaProviderControlServer 与 RDMA 代理 |
| 独立 Host RDMA | Provider 仍进入 `InitProviderService` | 使用 HostRdmaProviderService，不能套用 URMA 多卡规则 |

### 两处容易沿用旧结论的地方
- 普通单 rank 有跳过传输的优化，独立部署不受这条提前返回限制。即使当前没有其他对端，也需要准备未来可被访问的池。
- 新版 URMA Provider 不再设置 `providerServer_`，因此能进入普通 HostComposeDataOp 初始化。`localShmUrmaEnabled_` 按配置角色、独立模式、Device URMA 和 `ASCEND_950` 一起判断，仅适用于 Proxy。

> 看到 `providerServer_` 仍在文件中很正常。查看赋值分支比搜索变量名更可靠。PR 删除的是 URMA 的专用服务实现。

**源码**　[Entity 98](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L98 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L98–125") · [Entity 1922](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1922 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1922–2029") · [传输 Compose 146](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L146 "PR src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp · L146–210") · [Entity UT 1947](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1947 "PR test/ut/testcase/hybm/hybm_entity_default_test.cpp · L1947–2000")

---

<a id="s09"></a>

## 09　可见卡 0、物理号和端点 ID

P1 的可见设备顺序为 [7, 2]。在该进程内，用户设备号 0 对应物理 7，用户设备号 1 对应物理 2。这里假设驱动给出了这样的可见顺序，选卡还要满足端点兼容性。

| 标识 | 来自哪里 | 在哪里使用 |
|---|---|---|
| rankId | 群组中的进程编号 | Store 消息、路由键、Provider 间建链角色 |
| deviceId / userId | 当前进程可见的设备序号 | `SetDevice`、拓扑初始化、判断是否为可见 0 卡 |
| logicId | 由用户设备号查询得到 | HAL 注册和反注册 Host 内存时指定设备 |
| phyId | 当前卡对应的物理编号 | 对端筛选、优先同物理号、诊断日志 |
| localId / remoteId | URMA 端点描述中的拓扑标识 | 检查一对端点能否唯一匹配 |

### 打开设备时发生了什么
`MultiDeviceTransportManager::OpenDevice` 查询可见 NPU 数，按用户设备号顺序执行 `OpenCard`。每张卡保存物理号、逻辑号、ACL context 与单卡管理器。打开失败会尝试关闭此前成功的卡。常用 NIC 信息来自首卡。

独立单卡打开时切换设备并刷新 HCOMM 当前设备。Provider 的非零可见卡设置 `passive_=true`，仍能提供端点和内存，跳过主动提交需要的一些初始化。可见 0 卡既能接入 Proxy，也能主动发起 Provider 间传输。切卡时 `DeviceContext` 同步切换 ACL 并刷新 HCOMM，作用域结束时尝试恢复原上下文。

> 被动卡、socket 的 server 角色、Provider 进程是三个不同概念。即使 P0 在连接上是 server，也可以用可见 0 卡发起写。

**源码**　[多卡 26](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L26 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L26–127") · [单卡 482](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L482 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L482–507") · [单卡 838](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L838 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L838–894") · [单卡 2038](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2038 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L2038–2057")

---

<a id="s10"></a>

## 10　从地址窗口到真实共享池

假设每个 rank 的 DRAM 窗口 W 为 4 GiB，起点为 B。Segment 预留总跨度 4W。下面按教学示例标出各自实际贡献的容量。X2 和 X3 有 rank 窗口，但没有贡献池。

```text
B                B + W            B + 2W           B + 3W           B + 4W
| P0 2 GiB ····· | P1 3 GiB   ··· | X2 未出池 ····· | X3 未出池 ····· |
```

### 从地址可以算出什么
- 对落在整个预留区内的地址 A，窗口编号为 `floor((A − B) / W)`，rank r 的窗口基址为 `B + r × W`。
- `B + W + 4 KiB` 位于 P1 的池内。`B + W + 3.5 GiB` 也在 rank 1 窗口，但已经超出 3 GiB 实际池。只求出 rank 无法证明整笔传输有效。
- 普通地址模式预留时用 `PROT_NONE` 保留窗口，本地基址取本 rank 窗口起点。56 位 GVA 模式用 VA 管理器给出的本地地址，不能假设 GVA、HVA 和 DVA 数值相同。

### 两个不同的时刻
`ReserveMemorySpace` 中，Provider 用 `MapProviderShm` 在本地基址映射实际池。稍后的 `AllocLocalMemory` 才登记 GVA 到 Host VA 的关系、推进 `allocatedSize_` 并创建 MemSlice。当前 Provider 只支持一个在册池切片，按 2 MiB 对齐，不能超过实际容量。Proxy 自己分配会被拒绝，SMEM 在零贡献时提前跳过。

> `ReleaseSliceMemory` 清除 VA 登记、导出缓存和切片记录，保留已分配计数。单独释放切片不能据此推断同一段可重新从偏移 0 分配。新一轮 Reserve 才初始化这些计数。

**源码**　[Segment 131](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L131 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L131–190") · [Segment 214](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L214 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L214–256") · [Segment 746](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L746 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L746–784") · [Segment.h 206](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.h#L206 "PR src/hybm/csrc/mm/hybm_conn_based_segment.h · L206–209") · [常量 31](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/common/hybm_define.h#L31 "PR src/hybm/csrc/common/hybm_define.h · L31–38")

---

<a id="s11"></a>

## 11　同机共享池如何建立与重用

原 `hybm_conn_based_provider.cpp` 被删除，Provider 的角色、导入、映射与地址分类集中在 `HybmConnBasedSegment`。通用的文件和映射操作收进 `HostShmPool`，供连接式内存段和 Host SHM 段复用。

| 路径 | Provider 创建 | Proxy 打开 |
|---|---|---|
| 默认 memfd | `MF_HOST_SHM_USE_MEMFD` 默认 1，`TryMapMemfd` 默认使用大页。创建、调整长度、固定共享映射 | 用描述里的 PID 与 FD 组出 `/proc/<pid>/fd/<fd>`，打开后读取文件元数据 |
| 命名文件 | 关闭 memfd 后，根据大页文件系统可用性选目录。文件名含节点身份哈希，创建时独占加锁 | 先试偏好目录，再试另一目录。未就绪可做最多 50 轮查找，轮间等待 2 秒 |

### X2 收到同机 P0 的池描述
1. `PreOpenLocalProviderShm` 在段写锁外预打开，减少文件等待对地址分类的影响。记录大小、设备号和 inode。相同路径重新创建的文件可能已换了底层对象。
2. `ImportHostProvider` 识别重复描述，检查大小以及 Proxy 关心的 GVA、切片编号与节点身份。复用同一映射前还要核对文件身份，否则先拆旧映射。
3. `MapLocalProviderShmInternal` 检查偏移和长度，把池映到 Proxy 本地基址，登记导入 GVA → HVA，按条件调用 `RegisterLocalShmForUrma`，最后接管 FD。

> memfd 分支失败会返回错误。命名文件分支的目录选择与重试是另一条流程。看到大页 memfd 分配失败时，不应等待它自动切到普通文件。

**源码**　[旧·原池实现 793](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L793 "旧版 src/hybm/csrc/mm/hybm_conn_based_provider.cpp · L793–861") · [Segment 1365](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1365 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L1365–1390") · [共享池 178](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/common/hybm_host_shm_util.cpp#L178 "PR src/hybm/csrc/common/hybm_host_shm_util.cpp · L178–265") · [Segment 893](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L893 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L893–923") · [Segment 1071](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1071 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L1071–1143") · [Segment 1145](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1145 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L1145–1230")

---

<a id="s12"></a>

## 12　一段 DRAM 怎样注册到多张卡

旧 Provider 在 Reserve 阶段交给控制服务逐卡注册。新版独立 URMA 经正常切片分配路径，以 `MemSlice.vAddress_` 为注册起点，把同一段 DRAM 交给传输 Compose。独立 Device RDMA 仍有跳过常规注册的条件。

**注册**　`Entity 分配切片` → `Compose 按协议` → `MultiDevice 按卡` → `DeviceUrma 注册`

### 用 P1 的两张卡演算
| 记录 | 可见 0 · 物理 7 | 可见 1 · 物理 2 |
|---|---|---|
| Host 侧 | 同一 HVA 及 3 GiB 池长 | 同一 HVA 及 3 GiB 池长 |
| 设备侧 | 切入 context 0，按 logicId 映射出 DVA₀ | 切入 context 1，按 logicId 映射出 DVA₁ |
| Binding | 记录是否拥有 HAL 映射、是否持有 MR | 独立记录本卡的 mapped 和 registered |
| 导出 | 查询本卡的 Key K₀ | 查询本卡的 Key K₁ |

这里的 MR 指 Memory Region。多卡层用 `registrations_[mr.addr]` 持有原区域和各卡 Binding，拒绝重复起址。DRAM 未提供显式 DVA 时通常逐卡 `HalHostRegister`，单卡且已有合适 VA 转换时可复用。调用 `RegisterMemoryRegion(mr, deviceVa)` 将映射结果传入单卡。

### 第二张卡失败怎么办
反向遍历本次已尝试的卡，包括失败卡。只对持有的 MR 做反注册，只对自有 HAL 映射做解除。全部释放成功才删除表项。释放不完整会保留记录，使 `RetainsRegistration` 能阻止过早释放底层池。Compose 层还负责跨协议的逆序回滚。

**源码**　[Entity 266](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L266 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L266–318") · [传输 Compose 295](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L295 "PR src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp · L295–321") · [多卡 197](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L197 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L197–330") · [单卡 1522](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1522 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L1522–1582") · [多卡 UT 2023](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2023 "PR test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp · L2023–2072")

---

<a id="s13"></a>

## 13　两份导出材料如何装入 JOIN

Entry 创建时先导出本地切片，再导出 Entity。接收方则先读 Entity，再读切片。发送与接收的处理顺序不同，原因是接收方必须先决定端点，才能从一组 Key 中取出对应的那份。

| 消息位置 | 生产者和内容 | 消费者 |
|---|---|---|
| `RankFullInfo.baseInfo` | `ExportEntityExchangeInfo` 写 rank、物理号、NIC、分层协议、拓扑及传输私有数据 | `ImportPeerEntities` 恢复对端身份和端点，准备通道 |
| `externalInfo[i]` 前半 | Segment 写 `HostExportInfo`，包括 GVA、长度、rank、切片号、段类型、节点身份与共享池信息 | `ImportForSegment` 识别池，按需映射同机共享内存 |
| `externalInfo[i]` 后半 | `ResolveSliceTransportKey` 查询 MR，必要时用 GVA 更新 Key，随后追加传输描述 | `ImportForTransportPrecheck` 取 Key，按选卡结果保留所需部分 |

### 两个经常被混用的字段
`TransportPrivateData.key.keys` 这里承载端点描述，`SliceExportTransportKey.key.keys` 承载内存注册导出数据。它们都表现为若干个 64 位字，解释方式完全不同。设备 Key 中还可能含设备标记区的描述，用于传输完成相关操作。

### 旧版与新版差异
旧 URMA 服务通过 `nic` 传递控制地址，服务基类默认 `ExportMemoryKey` 不填池 Key，真正的 Key 在 OFFER 才给出。新版由 Compose 导出传输私有数据，独立 Device URMA 对非空池查询 Key 失败会使导出失败。零贡献 X2 仍有 baseInfo，可被 P1 准备成通信对端。

**源码**　[Entry 141](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L141 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L141–219") · [Entity 509](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L509 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L509–556") · [Entity 578](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L578 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L578–662") · [Segment 278](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L278 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L278–301") · [旧·服务接口 23](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/common/provider_service.h#L23 "旧版 src/hybm/csrc/transport/common/provider_service.h · L23–33") · [旧·控制服务 237](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L237 "旧版 src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp · L237–260")

---

<a id="s14"></a>

## 14　从 Join 到 ACTIVE 要过哪些关

假设 P1 已经 ACTIVE，新的 X2 请求加入。图中省去其他 rank 和重试，两个方向的 ADD、ESTABLISH 可以交错。读图时先只沿 X2 的箭头走一遍，再看 P1 为什么也必须参与。

```mermaid
sequenceDiagram
    participant p0 as X2 · 新成员
    participant p1 as Store · GM
    participant p2 as P1 · 已在组
    p0->>p1: JOIN · role / baseInfo / externalInfo
    p1-->>p0: CheckIn 成功，回复 JOIN 请求
    p1->>p2: ADD · 交给 P1 的 X2 端点
    p1-->>p0: ADD · 交给 X2 的 P1 端点和池
    p2-->>p1: ADD_ACK · P1 已处理导入
    p0->>p1: ADD_ACK · X2 已处理导入
    p1-->>p0: ESTABLISH · 映射并确认通道
    p1->>p2: ESTABLISH · 对端也执行
    p0->>p1: ESTABLISH_ACK · X2 → P1
    p2-->>p1: ESTABLISH_ACK · P1 → X2
    p1-->>p0: PROMOTE_TO_ACTIVE · 唤醒 Join
```

### 为什么 JOIN 回复成功还会超时
`SmemBmEntry::Join` 先创建 promise，再发送包含本地描述的 `RankFullInfo`。`TcpConfigStore::Join` 返回后，Entry 还要等 future。服务端 CheckIn 会安排双向 ADD，发送线程与 JOIN 回复没有图示以外的严格先后保证。只有客户端收到 PROMOTE，回调才写 `joined_=true` 并兑现 promise。

> 默认 `MF_GROUP_JOIN_MAX_TIMEOUT` 为 900 秒。收到拒绝与收到 JOIN 成功后等不到 PROMOTE 是两种不同失败。后者会额外发 Leave 清理，本 PR 为指定 Provider 加上了退出确认。

**源码**　[Entry 284](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L284 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L284–336") · [Entry 843](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L843 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L843–880") · [Store 客户 198](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L198 "PR src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp · L198–224") · [Store 服务 1946](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L1946 "PR src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp · L1946–1990") · [群组 237](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L237 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L237–305") · [常量 62](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/common/smem_types.h#L62 "PR src/smem/csrc/common/smem_types.h · L62–66")

---

<a id="s15"></a>

## 15　Store 维护两套状态机

rank 状态描述一个成员的生命周期，link 状态描述某个方向的命令执行进度。`LinkIndex(src,dst) = src × maxRanks + dst`。X2 导入 P1 与 P1 导入 X2 各有一个格子。

**成员状态**　`IDLE` → `CHECKED_IN` → `ACTIVE` → `退出后 IDLE`

**单向链路**　`EXCHANGING` → `EXCHANGED` → `CONNECTING` → `CONNECTED`

| 事件 | 服务端动作 | 还缺什么 |
|---|---|---|
| CheckIn 接纳 | 保存 base、external、role，置 CHECKED_IN，登记 alive | 对每个应连接的现存 peer 发双向 ADD |
| ADD 成功 ACK | `EXCHANGING → EXCHANGED` | 转换驱动安排 ESTABLISH |
| ESTABLISH 发送成功 | `EXCHANGED → CONNECTING` | 等执行端完成映射和通道确认 |
| ESTABLISH 成功 ACK | `CONNECTING → CONNECTED` | 还要检查对向格及其他应连 peers |
| Promote | 成员进入 ACTIVE，锁外通知客户端 | 客户端回调设置 joined 并唤醒等待者 |

### 哪些对端要计入
`ShouldLink` 排除自己、越界和 Proxy 对。协议元数据不全、层掩码为零或拓扑无效时保持兼容，继续尝试。信息齐全时，按同节点、同超节点或跨超节点过滤可用层，再求交集。可识别的同节点重复 Provider 还会在准入时被拒绝。

`PromoteCheckedInRanks` 先看相关出向格是否稳定，再由 `HasEnoughConnectedLinks` 要求每个已在组且应连的 peer **双向 CONNECTED**。没有应连 peer 也可通过。因此第一个成员能先加入，后续成员再动态建立关系。

**源码**　[群组 175](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L175 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L175–235") · [群组 493](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L493 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L493–531") · [群组 755](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L755 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L755–811") · [群组 1090](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1090 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L1090–1126") · [群组 1311](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1311 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L1311–1341")

---

<a id="s16"></a>

## 16　ADD 上半场，导入 Entity

客户端收到命令后，由异步 dispatcher 调用 Entry 回调。`OnAddToWhitelist` 先批量导入实体，再批量导入切片，成功才更新 `addedPeers_` 和 `removedPeers_`。下面只看第一步。

**实体导入**　`ImportPeerEntities` → `hybm_import` → `导入层协议` → `准备端点`

### 把 X2 和 P1 同时放进调试器
| 步骤 | X2 收到 P1 | P1 收到 X2 |
|---|---|---|
| 读 baseInfo | 读到多卡列表和协议层 | 读到单卡私有数据，即使 X2 没出池 |
| `SelectPeerCard` | 根据 X2 的物理号及可连性投影出一张卡 | 多卡 Compose 没有单卡选择标志，此处不裁剪 |
| 写入 `importedRanks_` | 保存选中卡的私有数据 | 保存 X2 端点 |
| `ImportForLayerProtocols` | 检查层数，配置 TagManager | 同样配置，供后续按协议过滤 |
| `ImportForTransport(false)` | 组织不带池 Key 的 peer 选项 | 多卡管理器选本地承接 X2 的卡，建立路由 |

### 首次 Prepare 与后续 Update
`transportPrepared_` 是 Entity 级状态。第一次成功调用 `Prepare` 后置真，后续改用 `UpdateRankOptions`。它与“当前导入的是 Entity 还是 Slice”是两个独立维度。新 rank 动态到来时，首次看到这个 rank 也可能进入 Update，再由单卡层回到 Prepare。

> `CanPrepareTransportPeer` 仍要求 NIC 字段非空。Compose 会组装带设备前缀的 NIC 字符串。旧 Device Proxy 的物理号相等限制在新版只留给 Device RDMA，URMA 用端点兼容性来选卡。

**源码**　[Entry 882](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L882 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L882–936") · [Entity 933](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L933 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L933–998") · [Entity 1742](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1742 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1742–1793") · [传输 Compose 246](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L246 "PR src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp · L246–269") · [Entity UT 1734](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1734 "PR test/ut/testcase/hybm/hybm_entity_default_test.cpp · L1734–1789")

---

<a id="s17"></a>

## 17　ADD 下半场，导入切片和 Key

`ImportPeerSlices` 展平所有 peer 的 externalInfo。总切片数为 0 就成功返回。P1 收到仅含 X2 的 ADD 时会走这条分支，之前准备的 X2 端点继续存在。

**切片导入**　`ImportForSegment` → `判断条目类型` → `读取并裁剪 Key` → `更新传输选项`

### 为什么必须先过 Segment
Segment 先辨认切片类型、池归属及同机映射，回填 `ImportEntryKind`。Entity 之后才知道该读哪些传输字段。独立 Provider 导入其他 Provider 的池时会检查 rank、大小和池起始 GVA。Proxy 会做重复描述与同机映射检查，两端的校验路径并不完全相同。

| 导入条目 | 预检及后续处理 |
|---|---|
| `IgnoredProxy` | 跳过传输 Key。不能把“没有池”解释为“没有端点” |
| `PeerSlice` | 按通用对端切片处理，读取非空 Key |
| `ProviderPool` | Device URMA 和 Host RDMA 会读池 Key。Device RDMA 的控制 URL 和池基址另行组合 |

### 怎样把 Key 交给已经准备的通道
X2 取出先前保存的选卡索引，在 Compose 的 `SelectPeerMemoryKey` 中保留同一张卡的 Key。Entity 将结果插入按 rank 索引的 `importedMemories_`。随后 `ImportForTransport(true)` 遍历可准备的 rank，有 Key 才附加。已准备的无池 peer 不会被丢掉。

> 导入成功后才能回复 ADD_ACK。批量中任一实体或切片导入失败会使本次回调报错。此时排查应先找第一个导入错误，最终的 Join 超时只说明 ACTIVE 条件没有达成。

**源码**　[Entry 937](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L937 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L937–975") · [Entity 812](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L812 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L812–855") · [Segment 350](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L350 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L350–393") · [Entity 1688](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1688 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1688–1793") · [传输 Compose 434](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L434 "PR src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp · L434–451")

---

<a id="s18"></a>

## 18　端点列表和池 Key 怎样一一对应

把两份真实的二进制结构简写成一串 64 位字。方括号中的数字表示字数，长度字段本身也占一个字。下面用 Eᵢ 表示第 i 张卡的端点负载，Kᵢ 表示同一张卡的池 Key。

### 端点列表放在 Entity 描述里
```text
MAGIC  |  2  |  (7 << 32) + n₀  | E₀… |  (2 << 32) + n₁  | E₁…
卡列表标记  卡数       物理号 + 字数                物理号 + 字数
```
`EncodeCards` 按可见顺序生成。`DecodeCards` 要求完整魔数、非零数量、每段不越界、物理号不重复、最终卡数相符。单卡 Provider 也带卡列表标记。普通 Proxy 不使用这个列表格式。

### 内存数据放在 Slice 描述里
```text
Compose 外层      [设备字数, 0] | 设备负载
两卡设备负载       len(K₀) | K₀… | len(K₁) | K₁…
单卡设备负载       K₀…
选中 index=1 后   [len(K₁), 0] | K₁…
```
单卡 URMA Key 内有自己的导出标记、地址字段、HCOMM 内存及标记区描述。多卡聚合时逐卡写长度，单卡保留原始布局。读多卡描述时用剩余字节数界定读取上限，裁剪时继续校验每卡长度和尾随数据。

> 在 P1 的 [7, 2] 列表上，若 X2 选中物理 2，保存的是 `index=1, count=2`。下次读池 Key 必须取 K₁。用物理号 2 直接做数组下标就会越界。P1 端没有 Proxy 式预裁剪，向其他 Provider 的选择放在多卡层完成。

**源码**　[选卡 19](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp#L19 "PR src/hybm/csrc/transport/common/urma_card_selector.cpp · L19–45") · [选卡 67](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp#L67 "PR src/hybm/csrc/transport/common/urma_card_selector.cpp · L67–156") · [多卡 341](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L341 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L341–393") · [单卡 1749](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1749 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L1749–1783") · [Key 178](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/hybm_transport_common.h#L178 "PR src/hybm/csrc/transport/common/hybm_transport_common.h · L178–207") · [多卡 UT 2373](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2373 "PR test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp · L2373–2420")

---

<a id="s19"></a>

## 19　选卡先看可连性，再看编号

规则分两类。只要发起者是 Proxy，双方都用该 Proxy 的信息作选择。Provider 互连则固定看双方的首卡。这保证设备端点、内存 Key 和后续主动发送的设备一致。

### Proxy 与 Provider 如何选到同一张卡
1. X2 在 `ProjectPeerCard` 中遍历 P1 发布的卡。P1 在 `SelectMatchedCards` 中遍历自己的本地卡。两侧都调用各自单卡管理器的 `CanConnectPeer`。
2. 单卡先检查已打开、可解析、协议一致。本端描述中满足 `remoteId == peer.localId` 或通配 `remoteId == -1` 的数量必须恰好是 1。物理号相同也要先过这关。
3. 有兼容的同物理号卡就选它。否则按可见顺序保留兼容候选，用 **Proxy rank % 候选数** 取下标。若为空，返回 `BM_NOT_CONNECTED`。

| 推演条件 | 结果 |
|---|---|
| X2 物理 2，P1 为 [7, 2]，两卡均兼容 | 同号优先，选 index 1 |
| 同上，只有物理 7 兼容 | 同号卡已被筛掉，选 index 0 |
| X3 物理 7，P0 为 [5, 2]，两卡均兼容 | 无同号，3 % 2 = 1，选物理 2 |
| P0 与 P1 互连 | 物理 5 对物理 7，首卡不通就失败，不转试第二卡 |

> 这里的“均兼容”是演算假设。实机拓扑可能没有同卡自环。先列出实际通过 CanConnectPeer 的候选，再谈取模。

**源码**　[选卡 48](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp#L48 "PR src/hybm/csrc/transport/common/urma_card_selector.cpp · L48–68") · [选卡 117](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp#L117 "PR src/hybm/csrc/transport/common/urma_card_selector.cpp · L117–197") · [单卡 814](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L814 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L814–828") · [多卡 UT 2276](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2276 "PR test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp · L2276–2372")

---

<a id="s20"></a>

## 20　从 Compose 到单卡 Prepare

`ImportForTransport` 调用 Compose。它按 TagManager 给出的协议筛掉无关 peer，从 NIC 拆出对应部分，从外层 Key 提取设备负载，并保留对端私有数据。单卡 Proxy 有选卡记录时会把这个 peer 标为 Provider。

### 多卡 Provider 侧的 PrepareRanks
`SelectMatchedCards` 为每个非自身 rank 产生卡索引与裁剪后的选项，临时记录 `Route{card, provider}`。按卡分组、切换上下文、逐卡调用 Prepare 或 Update。成功后写入 `routes_`，若旧路由换卡则尝试清理原卡的旧状态。

第二张卡准备失败时，`RollbackPreparedCardsLocked` 尝试删除本次新建或迁移到新卡的关联，避免直接用未完成的新路由替换旧表。这并不承诺把单卡内部所有副作用都做事务回滚。

### 单卡侧的两轮处理
| 执行点 | 做什么 |
|---|---|
| `PreparePeerChannelsLocked` | 解析对端描述，找到对应本地端点，为需要的 peer 创建 channel 及线程资源 |
| `ImportRemoteMemKeysLocked` | 没有 Key 可直接返回。有 Key 时按端点匹配导出描述，导入内存视图和必要的标记区，写入对端状态 |
| `UpdateRankOptions` | 已存在且通道和线程可用时直接补导 Key。缺少 rank 或资源时释放当前锁，再回到 Prepare |

> 旧版把“取到某张卡的 Key”与私有 OFFER 绑定。新版可以先创建通道资源，再补内存视图。因此日志中的 `Prepare success` 与 `imports: 0` 可以同时成立。要结合对端角色和所处阶段判断。

**源码**　[传输 Compose 451](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L451 "PR src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp · L451–514") · [多卡 404](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L404 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L404–476") · [单卡 1953](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1953 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L1953–2035") · [单卡 2251](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2251 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L2251–2308")

---

<a id="s21"></a>

## 21　ESTABLISH 与真正的就绪条件

客户端 `OnEstablishConnection` 先通过 `SelectEstablishTargets` 排除已 REMOVE 或同 rank 重加后 baseInfo 不匹配的旧实例。全部取消时跳过映射并回复未就绪。部分取消时只处理有效目标，同时避免把整批旧目标确认成成功。

**建链**　`过滤目标` → `MmapWithTrace` → `transport_connect` → `缓存协议`

### Mmap 和 Connect 分别完成什么
同机 SHM 的真实映射可能已经在导入切片时完成。`HybmConnBasedSegment::Mmap` 为尚未记录的远端池登记导入 GVA，跳过本机映射和已登记项。此操作不会把其他机器的 DRAM 变成普通 CPU 指针。

`ConnectTransportRanks` 对 Proxy 跳过未导入的 Provider，并在未开启本机 SHM URMA 时跳过同机 Provider。A5 对应的 `ASCEND_950` 分支可继续连接本机 Provider。Compose 按协议尝试连接并缓存成功项，至少一个协议成功才整体成功。

| 链路 | HCOMM 角色在 Prepare 时就已确定 |
|---|---|
| Proxy 与 Provider | Proxy 为 client，Provider 为 server，不看两者 rank 大小 |
| Provider 与 Provider | 双方可见 0 卡直连，rank 较大端为 client，另一端为 server |
| 融合 URMA | 按 rank 大小分配角色，端口取对端 listenPort。独立路径用传入的 channelPort，常规 Prepare 默认传 0 |

> 单卡 `ConnectRank(r)` 会收集该实例中所有已准备 peer 的非零通道，统一等待。另一个 peer 不就绪也可能使本次调用失败。多卡层先按 r 选卡，轮询范围在该卡的实例内。

**源码**　[Entry 1000](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1000 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L1000–1059") · [Segment 408](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L408 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L408–428") · [Entity 888](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L888 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L888–931") · [传输 Compose 544](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L544 "PR src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp · L544–580") · [单卡 2038](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2038 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L2038–2058") · [单卡 2100](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2100 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L2100–2122")

---

<a id="s22"></a>

## 22　怎样判断一条链路仍可用

连接成功后的缓存、设备实时通道状态、上层数据可达性是三种观测。它们回答不同问题。排查某个 rank “已经进组但不能写”时，先明确手上是哪一种证据。

| 观察点 | 信息来源 | 能说明什么 |
|---|---|---|
| Compose 的 `GetConnectedProtocols` | `ConnectRank` 保存的成功协议 | 上次建立过哪些传输 |
| `GetConnectedMask` | 把上述向量按位或 | 用一个掩码传递候选集合 |
| Compose 的 `GetLiveProtocols` | 逐个查询候选子管理器，再与候选掩码求交 | 目前哪些候选仍能报告可用 |
| DeviceUrma 的 `GetConnectedProtocols` | 检查打开状态、清理失败、rank 故障、对端记录和首通道 HCOMM 状态 | 该单卡实例当前能否报告 URMA |
| `CanReachDataOperators` | 根据角色、映射、配置掩码和传输状态判断 | 针对这个 rank 应暴露什么数据访问方式 |

### 一次查询如何回到 Store
`OnQueryLinkState` 通过 `HybmQueryDataLinkStates` 请求 Entity 状态。Provider 查看已导入并可准备的对端，包括零池 Proxy。Proxy 遍历导入的 Provider，对远端按连接掩码查询实时协议，对同机根据 `LOCAL_PROVIDER_SHM` 报 HOST_SHM。若重连清理要求 reset，Entry 把所报状态改为 IDLE。

> X2 在 A5 上可能已经为 P0 做过 URMA 建链，同时把 P0 报成 HOST_SHM 可达。一个结论来自通信资源，另一个来自本机地址能否访问。实际用了哪个拷贝算子，还要看下面的数据路径。

**源码**　[Entry 1060](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1060 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L1060–1102") · [Entity 2062](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L2062 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L2062–2140") · [传输 Compose 582](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L582 "PR src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp · L582–599") · [单卡 796](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L796 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L796–813") · [群组 616](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L616 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L616–652")

---

<a id="s23"></a>

## 23　从 smem_bm_copy 追到 Entity

先确定调用者、内存类型和数据方向，再讨论走哪条链。X2 写远端 P1 的 Host 池与 P0 写 P1 的池，目标相同，起点和允许的接口语义不同。

**单笔**　`smem_bm_copy` → `Entry.DataCopy` → `hybm_data_copy` → `Entity.CopyData`

**批量**　`smem_bm_copy_batch` → `DataCopyBatch` → `hybm_data_batch_copy` → `BatchCopyData`

### 第一道检查在 SMEM
检查输入、初始化和 `joined_`。未指定使用外部流时会把 stream 清空，指定时消费对应标志，再把剩余 flags 传下去。`TransToHybmDirection` 根据地址和调用方给的类型解析方向。独立 URMA Provider 在这里仅接受有效参数为 **同步、全局 Host 到全局 Host、空 stream、剩余 flags 为 0** 的请求。批量逐项检查。

### 第二道检查在 HyBM 入口
单笔用 VA 管理器给源和目的分类。AUTO 通过方向查找表推导。显式方向会与地址掩码核对。AUTO 批量在 `BatchCopyByAutoGroup` 里逐条推导方向，按方向建立子数组，再分别调用 Entity。后续“索引”均相对于本次传入的批次或方向子批次。

| 例子 | 方向 | 主要下游路径 |
|---|---|---|
| X2 本地设备 → P1 的池 | LD → GH | 远端 Device URMA 写 |
| P0 的池 → X2 本地设备 | GH → LD | X2 上的本机 SHM，满足条件可试本地 URMA |
| P0 主动把自己的池复制给 P1 | GH → GH | 多卡 Provider 的可见 0 卡 |
| X2 想直接搬两份都不在本机的池 | 两端都为远端 | Device URMA 不能代两个远端做第三方拷贝 |

> LD / LH 表示本地 Device / Host，GD / GH 表示全局 Device / Host。这里的 G2G 专指两个全局 Host 池之间的拷贝。

**源码**　[BM 918](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm.cpp#L918 "PR src/smem/csrc/smem_bm/smem_bm.cpp · L918–957") · [Entry 500](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L500 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L500–589") · [Entry 655](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L655 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L655–695") · [拷贝入口 106](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/hybm_data_op_entry.cpp#L106 "PR src/hybm/csrc/hybm_data_op_entry.cpp · L106–147") · [拷贝入口 159](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/hybm_data_op_entry.cpp#L159 "PR src/hybm/csrc/hybm_data_op_entry.cpp · L159–200")

---

<a id="s24"></a>

## 24　地址归属、可访问范围和 rank

假设在 X2 进程中，P0 共享映射已成功，P1 的远端 Key 已导入。现在给出一个地址，要依次问“窗口属于谁”“本地可访问吗”“整段长度是否落在有效区域”。

| X2 看到的地址 | `AddressScope` | 数据分组的结果 |
|---|---|---|
| 整个 DRAM 窗口之外的普通 Host 缓冲 | `LOCAL_HOST` | 未命中其他窗口时按 X2 本地 |
| B + 64 KiB | `LOCAL_PROVIDER_SHM` | 逻辑池为 P0，Proxy 在本地可访问，按 X2 分组 |
| B + 3 GiB | `UNKNOWN` | 落在 P0 的 4 GiB 窗口，却超过本机 2 GiB 映射 |
| B + W + 4 KiB | `REMOTE_PROVIDER` | 远端 P1，还要查注册范围 |
| B + W + 3.5 GiB | `REMOTE_PROVIDER` | 能算出 rank 1，但超过实际池，整段 MR 检查不能通过 |

### 单笔与批量有何差异
单笔 `LocateAddrAndRank` 先从 HBM 或 DRAM 窗口解析 rank。Proxy 已映射的本机 Provider 地址改为自身 rank。`IsLocalCopyAddress` 排除只命中 HBM 的情况，只有两端可本地访问且策略允许时才优先 SHM。未知地址不会因此被当成本机 SHM。

普通池化批量先用 `ClassifyGvaBatch` 扫描两端。任何 `UNKNOWN` 在这一轮构建分组时直接返回 `BM_GVA_NOT_FOUND`，避免下发该批。`BuildCopyGroupMaps` 随后把每项索引加入 local 或 remote 的 rank 对。Provider 的 URMA 批量另有更严格的整段检查。

> 分类用于选路径。窗口归属、已映射长度、有效切片范围和传输层 MR 覆盖范围不能互换。单笔调用还可能更早被 HyBM 入口的方向检查拒绝。

**源码**　[Segment 1234](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1234 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L1234–1288") · [Entity 1177](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1177 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1177–1197") · [Entity 1794](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1794 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1794–1818") · [Entity 1300](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1300 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1300–1348") · [分组 25](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L25 "PR src/hybm/csrc/entity/hybm_copy_group_classifier.cpp · L25–85")

---

<a id="s25"></a>

## 25　数据面的 Compose 怎样选择算子

`HostComposeDataOp` 在初始化时取得各协议的 Transport，并创建相应 DataOp。它对数据操作进行选择。`ComposeTransportManager` 在资源准备、连接和协议查询时承担另一份职责。

### 单笔选择顺序
1. 若 rank 对有本端，先看 `rankProtocols_[peer]`。`CacheRankProtocols` 结合协议层顺序与实际连接结果填缓存。SDMA 和 HOST_SHM 属本地协议，不要求网络管理器为它们报告连接。
2. 缓存没有产生候选时，`ResolvePeerProtocols` 重新求可用协议，再结合当前存在的算子构建候选列表。不能只凭配置位推断最终选中项。
3. `HostShmPolicy::PREFER` 把已有 SHM 候选移到队首。`EXCLUDE` 移除该候选。前者不会凭空创建一个算子。
4. 单笔循环给每个候选传一份参数副本。遇到成功或 `BM_GVA_NOT_FOUND` 就停止。其他错误可继续尝试剩余候选，列表为空时报错。

### 批量选择顺序
| 条件 | 动作 |
|---|---|
| 所有组都支持 SDMA 且满足该分支 | 统一调用 SDMA 批量实现 |
| 所有组首选 Device URMA | 整个 groupMap 交给 URMA，多 rank 仍能合批 |
| 混合情况 | 逐组查看首选项，把 URMA 组汇总，其余组交给 `BatchDataCopyByGroup` |
| 逐组路径 | 按索引构造子数组，符合本机 SHM 条件时先尝试本地 URMA，否则调用该组候选 |

> PR 中 `hybm_compose_data_op.cpp` 没有代码差异。它对这次重构仍然关键，因为 Provider 现在进入这套既有调度，且 URMA 算子拿到的是新的多卡管理器。

**源码**　[算子 Compose 36](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L36 "PR src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp · L36–103") · [算子 Compose 204](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L204 "PR src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp · L204–284") · [算子 Compose 286](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L286 "PR src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp · L286–341") · [算子 Compose 414](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L414 "PR src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp · L414–535") · [Entity 901](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L901 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L901–920")

---

<a id="s26"></a>

## 26　例一，X2 向 P1 远端写 4 KiB

假设 X2 有已注册的本地设备缓冲 L。目标地址为 P1 的池基址 R 加 4 KiB，长度 4 KiB。假设选卡后对应 P1 的物理卡 2，X2 已导入其 Key。

```mermaid
sequenceDiagram
    participant p0 as X2 · Entity
    participant p1 as X2 · DataOp
    participant p2 as X2 · 单卡 URMA
    p0->>p1: rank 对 (2, 1)，SHM 排除
    p1->>p2: SafePut 命中注册，WriteRemote
    p2->>p2: 查找远端 MR，校正本地地址
    p2->>p2: RemoteIo 构造写描述并下发
    p2->>p2: Synchronize 等待对应 rank
    p2-->>p1: 返回本次写入结果
    p1-->>p0: 向上返回，SMEM 转换部分错误码
```

### 地址算一遍
`DataOpDeviceURMA::DataCopy` 处理本地地址转换，远端仍按 GVA 寻址。`CopyLD2GH` 对远端走 `SafePut`。`CopyURMA` 发现源 rank 是自己，调用 `WriteRemote(1, L, R+4096, 4096)`。底层检查整个远端区间和本地注册。若导入视图的基址为 V，则设备实际看到的远端地址为 `V + ((R + 4096) − R) = V + 4096`。

反向读取时，目标 rank 为自己，调用 `ReadRemote(1, L, R+4096, 4096)`。此处两个 API 都先传本地地址。用户的源与目的顺序随读写变化，底层的本地与远端参数顺序保持不变。

> 旧 Proxy 还要经过 `UrmaProxyTransportManager` 转交设备。新版数据算子已持有单卡管理器。Store、ADD 及选卡不会为每个 4 KiB 请求重跑。

**源码**　[旧·Proxy 459](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L459 "旧版 src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp · L459–497") · [URMA 算子 334](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L334 "PR src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp · L334–382") · [URMA 算子 811](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L811 "PR src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp · L811–848") · [单卡 1475](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1475 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L1475–1521") · [单卡 2376](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2376 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L2376–2451")

---

<a id="s27"></a>

## 27　例二，P0 主动写入或读回 P1

旧版在服务对象中提前处理。新版在 Entity 保留专门的范围检查，后续地址转换、执行器选择、提交和同步都复用普通拷贝路径。该差异最适合用两条调用栈对照。

**旧**　`Entity` → `Provider 服务` → `PeerClient` → `单卡 URMA`

**新**　`Entity` → `HostComposeDataOp` → `Device URMA 算子` → `MultiDevice`

### 写入与读回在单笔路径各走一次
- **写入**。源区间完整落在 P0 本池，目标地址解析为其他 rank。算子将本地全局 Host 地址转换为可用本地地址，远端保留 GVA，调用 `WriteRemote`。
- **读回**。源不在本池，目的区间必须完整落在 P0 本池，源应解析为另一 rank。`CopyGH2GH → CopyURMA` 根据本地是目的端，调用 `ReadRemote`。
- **拒绝**。非同步 G2G、两端都在自身池、两端都不在自身池，或应为远端的地址无法解析为其他 rank 时，无法通过这一专用检查。

### 多卡管理器如何防止发错设备
`Dispatch` 查 `routes_[peer]`。没有路由或目标不是 Provider 时，返回 `BM_NOT_CONNECTED`。成功则取出对应 Card，切换上下文并调用单卡管理器。P0 ↔ P1 的路由固定可见 0 卡。`ConnectRank` 允许承接 Proxy 路由，而主动读写的 Dispatch 额外要求 `provider=true`。

> 单笔 Entity 只在此处完整验证本池区间，并解析对端窗口。远端全长是否在已导入 MR 内由后续传输层验证。下一页的 Provider 批量会更早检查远端切片。

**源码**　[旧·控制服务 479](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L479 "旧版 src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp · L479–515") · [Entity 1226](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1226 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1226–1288") · [URMA 算子 362](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L362 "PR src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp · L362–397") · [多卡 512](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L512 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L512–589") · [单卡 1475](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1475 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L1475–1520")

---

<a id="s28"></a>

## 28　例三，批量请求怎样拆分与同步

普通 Proxy 与 Provider 的批量入口共用 `BatchCopyData`，分组规则不同。这里假设所有条目的方向已明确，索引均相对于当前批次。

### X2 的三项批量
| 索引 | 目的地，源均为本地设备缓冲 | 分组键 |
|---|---|---|
| 0 | 同节点 P0 池内 + 4 KiB | local，(2, 2) → [0] |
| 1、2 | 远端 P1 池内两个偏移 | remote，(2, 1) → [1, 2] |

Entity 先处理非空 local 组，再处理 remote 组。若加入一项落在未知窗口的地址，常规分组会先失败。如果分组已成功而后续远端提交失败，前面完成的本地操作不会自动撤销。

### P0 的批量 G2G
`BuildUrmaProviderBatch` 限制为同步 G2G，**每条都要求源在本池、目标在其他已导入 Provider 的有效切片内**，然后填 `groupMap[{本端, peer}]`。单笔允许读回，不能据此推断批量也接受反向读。旧服务批量也有限制。

`BatchDataCopyMultiRank` 按 `HCOMM_BATCH_TRANSFER_MAX_DESC_NUM = 8190` 切片。假设当前批有 8,192 项，原索引 8,190 和 8,191 落在第二片，片内索引为 0 和 1。每片先 `TransferRemoteBatchAsync`，随后按本片 `batchRanks` 调 `SynchronizeRanks`。

> Provider 多卡路径检查每对 rank 和目标路由，然后统一交给首卡。如果底层返回需另行处理的本地项或未注册组，先同步已提交的 rank，再报错。通用 Proxy 的补处理逻辑不能直接套用到 Provider。

**源码**　[Entity 1369](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1369 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1369–1466") · [URMA 算子 709](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L709 "PR src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp · L709–792") · [多卡 590](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L590 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L590–666") · [HCOMM 45](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/under_api/vendor/ascend/dl_hcomm_api.h#L45 "PR src/hybm/csrc/under_api/vendor/ascend/dl_hcomm_api.h · L45–50") · [多卡 UT 2195](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2195 "PR test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp · L2195–2240")

---

<a id="s29"></a>

## 29　例四，X2 访问同机 P0 的池

本机存在三种同时成立的事实。X2 可以映射 P0 的共享池，可以为 P0 建立 URMA 链路，某一次拷贝仍可能由 Host SHM 算子完成。区分这三件事才能正确解读 A5 日志。

### 单笔
X2 把 P0 的已映射池当作本地可访问地址。Entity 将 rank 对归入本地并优先考虑 HOST_SHM。`HostDataOpHostShm::DataCopy` 经地址转换后按方向调用 Host 到 Host、Device 到 Host 或 Host 到 Device 的厂商拷贝接口。

### 批量，何时尝试本地 URMA
| 条件 | 判定点 |
|---|---|
| 独立 Proxy、Device URMA、ASCEND_950 | 初始化设置 `localShmUrmaEnabled_`，导入时执行 HAL 映射注册 |
| 进入按组调度且当前为优先的 HOST_SHM 候选 | `BatchDataCopyByGroup` 调 `TryLocalUrmaBatch` |
| GH → LD 或 LD → GH，组内数量 64 到 65,536 | 由本地引擎允许的方向和批量上下限决定 |
| 已有本机池，逐条范围合法，大小可表示 | 检查切片偏移和剩余长度，单项不超过 UINT32_MAX |
| 有可用流和 URMA 引擎 | 缺省取线程 ACL stream，按需初始化 localCopy，转换 Host 地址并同步执行 |

`TryLocalUrmaBatch` 返回空 optional，表示本次未采用该引擎，继续走候选算子。返回带值的 optional 表示已经作出执行决定，哪怕值是错误，也会结束这次尝试。不能将所有失败都概括为自动降级。

> 检查 64 MiB × 2 的本机测试时，数量只有 2，首先就不满足批量门槛。带宽高低无法证明本地 URMA 实际执行过。

**源码**　[Entity 2001](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L2001 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L2001–2012") · [Segment 1213](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1213 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L1213–1230") · [算子 Compose 306](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L306 "PR src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp · L306–333") · [Segment 945](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L945 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L945–996") · [SHM 算子 60](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_data_op_host_shm.cpp#L60 "PR src/hybm/csrc/data_operation/host/hybm_data_op_host_shm.cpp · L60–106") · [本地拷贝 30](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/common/hybm_local_copy_define.h#L30 "PR src/hybm/csrc/common/hybm_local_copy_define.h · L30–36")

---

<a id="s30"></a>

## 30　未注册内存、Swap 与在途计数

同步 API 的实现内部仍会异步提交。若要安全释放内存，必须能区分“确定没有提交”“可能已经提交”和“已经确认完成”。这也是理解退组的前提。

### Swap 解决什么问题
`SafePut / SafeGet` 检查本地缓冲是否已有传输注册。已注册可以直接 CopyURMA，未注册需要可用的中转分配器，按中转区大小分块搬运。`MF_HYBM_URMA_SWAP_SPACE_SIZE` 默认 0，单位按 MiB 换算。多卡 Provider 明确返回 `SupportsHbmSwap()=false`。不要假设任何未注册地址都有兜底。

`CopyWithSwap` 在单卡调用前后比较当前线程的 pending 数。如果失败后新增在途记录，就解除当前块的自动归还，避免可能仍在用的块过早复用。释放整个 swap 时若反注册失败且管理器仍持有登记，会先保留内存。

### 一次提交如何计账
| 时间点 | 独立 URMA 的动作 |
|---|---|
| 下发之前 | 按管理器实例取当前线程的 CompletionContext。持 pending 锁检查 draining，逐 rank 增加计数、登记 pending 和 notify 槽 |
| 下发明确失败 | 回滚本次新增记录和计数，归还本次占用的资源 |
| 可能已经下发 | 设置 `launchUncertain`，保留 pending 记录，不能假定任务消失 |
| 同步确认成功 | 等 notify 和流同步，释放 notify、扣减对应 rank 计数、移出已完成记录 |
| 同步失败 | 返回错误，不能把尚未确认的任务按成功路径扣账 |

> `pendingCounts_` 统计按 rank 记下的在途提交，并非待传字节数。退组轮询计数本身不会替业务线程完成一次缺失的同步。

**源码**　[URMA 算子 53](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L53 "PR src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp · L53–86") · [URMA 算子 795](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L795 "PR src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp · L795–883") · [多卡接口 24](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.h#L24 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.h · L24–34") · [单卡 459](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L459 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L459–475") · [单卡 2820](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2820 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L2820–2868") · [单卡 3283](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3283 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L3283–3316")

---

<a id="s31"></a>

## 31　谁要等 REMOVE 的确认

假设 P1 要主动退出，X2 有一笔写还在设备上执行。若 P1 只等 Store 删掉成员记录就释放注册池，X2 仍可能持有指向它的视图。旧版主要由私有会话协调，新版把确认接到现有 REMOVE 回执上。

### 请求在哪一层开启
`SmemBmEntry::NeedsRemovalAck` 要求三个条件同时成立。**独立部署、明确为 Provider、协议含 Device URMA**。显式 Leave、Join 等 PROMOTE 超时后的清理，以及 Uninitialize 中需要离组时都要考虑这个条件。

| 调用方 | 客户端行为 | 正常服务端行为 |
|---|---|---|
| 独立 Device URMA Provider | `Leave(true)` | 有需通知的 peer 时等待匹配的成功回执 |
| 独立 Proxy | `Leave(false)` | 安排 REMOVE，可直接回复 |
| 融合成员或其他协议 Provider | 普通 Leave | 无本次新增的跨 peer 等待 |
| 需确认的 Provider 发现 Store 已断开 | 显式 Leave 返回 `SM_NOT_CONNECTED` | 没有可供确认的正常请求 |
| 其他角色发现 Store 已断开 | 记录跳过 Store 请求，继续本地处理 | 无 Store 往返 |

### 报文与入口
`PackLeave` 在 CONTROL_LEAVE 之后可选附加第二个 key `drain`，rank 放在 userDef。新解包器接受旧单 key 报文，对额外未知值或多余 key 报错。`TcpConfigStore::Leave` 分配非零 requestId 并阻塞等待响应。服务端还检查请求 ID 非零及保存的角色确属 Provider。

> 服务端并不自行从报文推导 Device URMA。客户端决定是否请求，服务端根据已知角色决定是否挂起回复。报文能被解析也不足以证明跨版本部署能提供相同退出语义。

**源码**　[Entry 350](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L350 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L350–401") · [Entry 489](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L489 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L489–499") · [报文 420](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L420 "PR src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp · L420–446") · [Store 客户 244](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L244 "PR src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp · L244–265") · [Store 服务 1992](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L1992 "PR src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp · L1992–2031")

---

<a id="s32"></a>

## 32　P1 正常退组的完整时序

图中的“各 peer”代表 P0、X2、X3。Store 必须分别记住每一个 peer，应答可以乱序返回。这里只画出所有需要的确认都成功的情况。

```mermaid
sequenceDiagram
    participant p0 as P1 · 退出端
    participant p1 as Store · GM
    participant p2 as 各 peer
    participant p3 as 单卡实例
    p0->>p1: LEAVE + drain
    p1->>p1: 记录待确认集合，安排 REMOVE
    p1->>p2: REMOVE(P1) + 本次消息 requestId
    p2->>p3: RemoveRanks，停止对 P1 新提交
    p3->>p3: 等 pending 归零，拆通道和导入视图
    p3-->>p2: 清理成功，继续移除映射与元数据
    p2-->>p1: REMOVE_ACK · 结果与原消息 ID
    p1->>p1: 所有匹配回执到齐，驱动处理
    p1-->>p0: 回复 LEAVE 成功
    p0->>p0: 清除加入状态，清理本端导入
```

### 服务端如何在成员已移除后继续等待
`Checkout` 在清理成员前记住被移除方的 baseInfo。`ResetRankState` 将 P1 置 IDLE，并从 ACTIVE 或 CHECKED_IN 的其他成员中收集**任一方向 link 不为 IDLE** 的 peer。仍在交换或连接中的关系也可能需要确认。

若存在待确认 peer，`pendingLeaves_[1]` 保存 peer 到请求 ID 的映射、截止时间和回复函数。`ReplyAfterRemoval` 在需要等待时挂入回调，驱动线程稍后在锁外回复。若没有待办项则直接回复。要求 drain 却没有发送器时 Checkout 报错。

> 退组期间同时看到 `states_[1] == RANK_IDLE` 与 `pendingLeaves_.count(1) == 1` 是合理的。前者表示不再正常参加群组，后者表示原来的访问关系还在收尾。

**源码**　[群组 377](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L377 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L377–475") · [群组 907](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L907 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L907–938") · [群组 955](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L955 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L955–966") · [Store 服务 1992](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L1992 "PR src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp · L1992–2031")

---

<a id="s33"></a>

## 33　如何判断一条 ACK 真的有效

教学推演中令 P1 的 LEAVE 请求号为 17。Store 随后分别向 P0、X2、X3 发送 REMOVE，请求号假定为 41、42、43。创建待确认记录时先记零，`SendBatchAddRemove` 组包时写入实际发往对应 peer 的请求号。

```text
pendingLeaves_[1].peers = { 0 → 41, 2 → 42, 3 → 43 }
```

| 到达事件 | 剩余 peer | 原因 |
|---|---|---|
| X2 对 P1 报成功，ID 17 | 0、2、3 | LEAVE 的 ID 不能当 REMOVE 的 ID |
| X2 对 P1 报失败，ID 42 | 0、2、3 | 失败结果无效 |
| X3 对 P1 报成功，ID 43 | 0、2 | 删除 sender 3 |
| X3 重复成功，ID 43 | 0、2 | 这一项已不在待确认集合 |
| P0 对 P1 报成功，ID 41 | 2 | 仍需等待 X2 |
| X2 对 P1 报成功，ID 42 | 空 | 通知驱动，具备回复成功的条件 |

### 读 OnControlAck 时记住四个键
先筛选 `CONTROL_REMOVE_FROM_WHITELIST_ACK` 和成功结果，用 **targetRankId** 找离开的 P1，再用 **senderRankId** 找执行清理的 X2。最后核对 **requestId 非零且相等**。接收线程清集合，驱动线程决定何时回复。

> dispatcher 把一次回调的总体结果填给批内各个目标。即使只观察一条 rank 的退出，也要检查同一批 REMOVE 中有没有其他目标处理失败。发送消息成功本身不会删掉待确认项。

**源码**　[群组 1179](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1179 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L1179–1216") · [群组 1029](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1029 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L1029–1088") · [分发 253](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L253 "PR src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp · L253–280") · [群组 UT 306](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/smem/store/test_group_manager.cpp#L306 "PR test/ut/testcase/smem/store/test_group_manager.cpp · L306–387")

---

<a id="s34"></a>

## 34　对端收到 REMOVE 后怎样清理

把镜头移到 X2。它可能正在执行对 P1 的读写。下面的顺序决定什么时候可以安全地给 Store 回成功。

### 从 SMEM 到设备，再返回 SMEM
1. `OnRemoveFromWhitelist` 先把 P1 放进 `removedPeers_`，删掉 `addedPeers_` 的旧记录，防止已经排队的 ESTABLISH 再把它连起来。经 `hybm_remove_imported` 进入 Entity。
2. `RemoveImported` 先让 Transport 删除 rank。Compose 先清连接协议缓存，调用子管理器。单卡路径的选卡记录等删除成功才清。多卡端按路由切卡，单卡成功后才删除仍匹配的路由。
3. 单卡 `BeginRankDrain` 在 pending 锁下标记 P1。新提交遇到该标记会报 `BM_NOT_CONNECTED`。已有任务通过正常同步扣减计数。`RemoveRanks` 定期检查，超时返回 `BM_TIMEOUT`。
4. 计数归零后，`RemoveRankLocked` 销毁通道和线程，再取消导入内存和标记区。独立路径发生关键清理失败会保留状态。成功才删除远端记录及对应的 draining 和 pending 项。
5. Entity 继续清理 Segment 的导入，必要时拆本机 SHM，再触发 DataOp 清理，移除 TagManager、rank 与内存 Key 信息。dispatcher 根据回调结果发送 REMOVE_ACK。

### 如果 X2 在第 3 步超时
池化路径的 Transport 错误会向上传递，阻止后续 Segment 清理。独立传输的 Entry 回调将失败传回 dispatcher。Store 收到失败 ACK 后仍保留 X2 这一项。这样，P1 看不到错误的成功确认。

> P0 收到同一事件时会多经过 MultiDevice 的路由表。X3 则可能还要释放 P1 的同机 SHM 映射。三个对端执行的局部操作不必完全相同。

**源码**　[Entry 977](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L977 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L977–999") · [Entity 1105](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1105 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1105–1165") · [传输 Compose 517](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L517 "PR src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp · L517–543") · [多卡 477](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L477 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L477–510") · [单卡 2166](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2166 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L2166–2248") · [Segment 688](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L688 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L688–711")

---

<a id="s35"></a>

## 35　超时、重连和迟到的回执

“超时”可能来自不同等待点。下表基于本快照的默认值，T 表示 `MF_QP_READY_CHECK_TIMEOUT_BASE` 的秒数，默认 100。它们不是相加后的接口时延承诺。

| 等待点 | 代码中的预算 | 默认值或公式 |
|---|---|---|
| Entry 等 PROMOTE | `MF_GROUP_JOIN_MAX_TIMEOUT` | 900 秒 |
| 单卡 ConnectRank | T 加每个被轮询通道 100 ms | 100 秒 + 0.1 秒 × 通道数 |
| 一次独立 RemoveRanks 的排空 | T 加 5,100 ms，每 10 ms 检查 | 105.1 秒，同次调用共享截止时间 |
| Store 等待 REMOVE ACK | `SmemGetCallbackDrainTimeoutMs()` | T + 30 秒，默认 130 秒 |
| Entry 分离回调 | 同一个预算计算函数 | 自己单独等待，超时记录 ERROR |

### 迟到 ACK 可以补齐什么
以 X2 未及时回复为例。截止时间到且尚有 peer，转换驱动把本次回复记为失败，清空回复函数，却保留未完成集合。`HandleControlLeave` 向请求端回 TIMEOUT。此时同 rank 新 JOIN 被挡住，重连和链路报告也不能直接恢复它。

X2 的迟到成功 ACK 若仍匹配，可以把集合清空，但原请求已经结束。只有后续要求等待的 Checkout 看到**已过期、没有旧回复、peer 为空**，才清掉这条记录并返回成功。未收齐时重复请求会失败，不能把重试当作自动重发全部 REMOVE。

> X2 自己离组或断链不会代替它给 P1 的成功 ACK。另一方面，`OnLinkBroken(1)` 会删除 P1 自己的待离组记录，走异常断链清理。不要将这个异常分支解释为所有设备都已确认安全。

**源码**　[群组 418](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L418 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L418–448") · [群组 907](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L907 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L907–938") · [群组 1128](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1128 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L1128–1157") · [单卡 65](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L65 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L65–73") · [回调 98](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/common/smem_async_callback_guard.h#L98 "PR src/smem/csrc/common/smem_async_callback_guard.h · L98–107") · [群组 UT 340](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/smem/store/test_group_manager.cpp#L340 "PR test/ut/testcase/smem/store/test_group_manager.cpp · L340–361")

---

<a id="s36"></a>

## 36　Leave、Destroy 与 Uninit 的边界

P1 退出群组后，调用者还可能保留 BM 句柄。能否继续释放本地资源，涉及三个不同的接口和两层保留措施。

| 入口 | 正常动作 | 关键失败行为 |
|---|---|---|
| `smem_bm_leave` | 请求退出，清 joined 和 peer 记录，调用 remove_all_imported | 需确认且 Store 不通或 Leave 失败时提前返回。本地导入清理失败则记 WARN，末尾仍返回成功 |
| `smem_bm_destroy` | `Uninitialize` 后移出 EntryManager | 若 Uninitialize 返回 false，保留 Entry，void 接口直接返回 |
| `smem_bm_uninit` | 先让 EntryManager 清理所有条目，再注销故障注入点、退出 HyBM runtime | 有 Entry 不允许销毁时提前返回，不继续拆底层运行时 |

### 第一层，SMEM 保留未获确认的 Provider
`Uninitialize` 在 `joined_ || removalPending_` 时尝试离组，按 `waitForRemoval && ret != SM_OK` 更新 removalPending，然后分离回调。尚未确认时，返回 false，停在释放切片和 Entity 之前。Join 等 PROMOTE 超时且补偿 Leave 失败，也会设置该标记。

显式 `Leave` 失败是另一条分支，它在清状态前直接返回，不能说它一定写了 removalPending。分离回调超时本身只记录错误，真正触发这里提前返回的是待确认标记。

### 第二层，HyBM 保留仍注册的底层池
确认成功后，Entry 依次尝试释放池切片、导出信息、外部登记，撤销预留并销毁 Entity。Entry 没有逐项消费这些返回码。HyBM 自身仍要检查未反注册的池和关闭失败的传输资源，下一页展开。

**源码**　[BM 176](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm.cpp#L176 "PR src/smem/csrc/smem_bm/smem_bm.cpp · L176–195") · [BM 778](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm.cpp#L778 "PR src/smem/csrc/smem_bm/smem_bm.cpp · L778–796") · [Entry 225](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L225 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L225–282") · [Entry 319](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L319 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L319–335") · [Entry 370](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L370 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L370–401") · [Entry 管理 494](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry_manager.cpp#L494 "PR src/smem/csrc/smem_bm/smem_bm_entry_manager.cpp · L494–527")

---

<a id="s37"></a>

## 37　MR 没有解除时为什么仍要保留池

远端都确认删除了 P1，只能说明这些执行端的 REMOVE 已成功。P1 本地仍可能持有设备注册、映射和传输对象。看销毁路径时必须同时检查它们的所有权。

**释放依赖**　`对端移除确认` → `本端 IO 排空` → `解除 MR 和映射` → `释放共享池`

### 反注册与解除映射
`FreeLocalMemory` 先按切片地址请求 `UnregisterMemoryRegion`。独立 Device URMA 或 Host RDMA 失败会提前返回。单卡独立路径发现仍有 pending 计数时拒绝反注册。多卡 Binding 按先 MR 后自有 HAL 映射的顺序释放，成功步骤不会在后续重试时重复执行。

`UnReserveMemorySpace` 进一步检查 Provider 池基址。若 `RetainsRegistration` 仍然为真，保留底层内存。这里检查的是“是否还持有资源”，不等于询问一段地址能否正常用于新传输。

### 关闭设备
- **单卡 Proxy**。独立且不是多卡子实例时，先快照远端 rank，逐个 RemoveRanks。某个失败仍继续处理其余 rank，若存在错误就不进入最终设备关闭。
- **多卡 Provider**。先按路由移除 rank，再关闭每张卡，释放自己拥有的映射。任一卡清理不完整会返回失败。
- **Entity**。独立 Transport 关闭失败时，`ReleaseResources` 把传输对象、内存段、DataOp 和管理的分配交给 `RetainUnreleasedTransport`，避免对象析构连带释放仍被设备引用的内存。

> 保留资源是一条失败路径，不能当作正常释放成功，也没有在此处承诺后台自动回收。诊断要分别记录远端回执、本机在途计数、MR 和设备引用。

**源码**　[Entity 230](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L230 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L230–264") · [Entity 406](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L406 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L406–433") · [单卡 1252](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1252 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L1252–1301") · [多卡 143](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L143 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L143–196") · [Entity 2171](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L2171 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L2171–2222") · [Entity UT 702](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L702 "PR test/ut/testcase/hybm/hybm_entity_default_test.cpp · L702–748")

---

<a id="s38"></a>

## 38　融合部署借给了独立部署哪些能力

读标题中的“复用”时，先画出一个普通的融合 URMA rank。假设存在多个 rank，协议已启用，各自有独立的本地内存和运行设备。

### 融合 Device URMA 的主路径

**建立**　`Entity` → `Compose` → `DeviceUrma` → `通道及内存视图`

**拷贝**　`地址与分组` → `HostComposeDataOp` → `DataOpDeviceURMA` → `单卡执行`

融合部署通过同一套实体和切片交换机制准备 peer，做 Mmap、Connect 与协议缓存。数据面根据 rank 对和可用层调度。旧独立 Provider 提前转向专用服务，PR 使它也能进入这两条路径。以下差异仍要保留。

| 维度 | 融合 URMA 的典型情况 | PR 的独立 URMA |
|---|---|---|
| 出池与用池 | rank 可以拥有自己的内存 | Provider 贡献 DRAM，Proxy 零贡献 |
| 端点 | 普通单卡描述 | Provider 发布列表，Proxy 选择，Provider 互连取首卡 |
| 地址和分组 | 普通窗口解析和 rank 对 | 加入同机 SHM、未知窗口处理和 Provider 批量范围限制 |
| 设备移除 | 单卡非独立分支可标记故障并中止流 | 独立分支先标记 draining，等待已提交任务确认 |
| 主动退出 | 普通 Leave | 指定 Provider 请求 Store 等待 peer 移除 |

> 外部 BM 入口沿用原签名。内部 Leave 接口、Transport 虚函数及交换负载语义发生变化。旧实现期待 URMA 控制 URL 和私有协议，新实现消费卡列表与池 Key，不能把源级调用方式未变视作混部兼容证据。

**源码**　[Entity 1942](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1942 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1942–1994") · [Entity 1290](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1290 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1290–1348") · [传输 Compose 151](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L151 "PR src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp · L151–171") · [单卡 2199](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2199 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L2199–2247")

---

<a id="s39"></a>

## 39　动态成员、扩容和异常恢复

同一个“更新”在三个层面有不同含义。先确定变化的是成员、内存，还是控制连接，再去找对应的函数。

### 新成员晚到
P1 可以先独自达到 ACTIVE。之后 X2 加入，Store 给双方安排新的 ADD 和 ESTABLISH，P1 只需处理新关系。已初始化的 Entity 可能进入 `UpdateRankOptions`。单卡发现新 peer 尚无通道时会转入 Prepare。

### 已有成员增加内存
通用 BM 的 `smem_bm_extend_local_mem → ExtendLocalMem` 分配并导出切片，调用 `ExtendMemory`。服务器要求 rank 已 ACTIVE，再追加 externalInfo、更新 Provider 集合并通知其他存活 rank。接收端 `OnAddSlices` 导入新增切片并执行 Mmap。Entry 旧 `Update` 接口已是空操作。

这条通用机制有前置条件。当前独立连接式 Provider 在已有池切片时拒绝第二次池分配，Proxy 也不允许本地出池。因此不能仅凭通用扩容接口推断独立 URMA Provider 能动态扩第二个池。

### 控制连接断开或旧消息迟到
- 断链清理、正常 Checkout、重连查询是不同入口。`MarkRankReconnected` 和 `ApplyLinkStateReportLocked` 对仍处于 pending leave 的 rank 有保护。
- REMOVE 和 ESTABLISH 可能来自不同任务队列。`removedPeers_` 阻止已取消的目标重连，`addedPeers_` 的 baseInfo 比较帮助识别同号旧实例。
- 链路重试达到阈值后可能降为 IDLE。对仍应互连的活跃 peer，IDLE 仍然不满足双向 CONNECTED 的数量要求。

> 调试时记录 rank、操作名、请求号和本轮 baseInfo 是否相同。只看 rank，容易把上一次实例的旧回执或旧建链命令当成本次结果。

**源码**　[Entry 338](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L338 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L338–348") · [Entry 403](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L403 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L403–453") · [Entry 1103](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1103 "PR src/smem/csrc/smem_bm/smem_bm_entry.cpp · L1103–1154") · [群组 307](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L307 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L307–367") · [群组 676](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L676 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L676–709") · [Segment 214](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L214 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L214–235")

---

<a id="s40"></a>

## 40　用已有的 A5 记录验证流程判断

以下摘录自同目录的 [A5 拷贝验证报告](https://github.com/nbbb24/tests/blob/34cce755ed732b9a3f8cf2a8085747720f9e4446/2026-12-28/a5-pr1949-benchmark.md)，被测提交同为 `aab316f5`。测试在一台 A5 上完成。双端使用不同设备视图、进程及模拟节点身份，不提供两台物理机器的网络验证结论。

| 该报告的观察 | 对应的源码阶段 | 能推出的结论 |
|---|---|---|
| 默认 4 GiB 池，`hugepage=1 errno=12`，大页为零 | Reserve → MapProviderShm → TryMapMemfd | 按 2 MiB 大页需要 2,048 页。先解决建池，尚未到选卡 |
| 关闭 memfd，私有 tmpfs，双端各一张卡，`no compatible provider card` | ADD → SelectProviderCard → CanConnectPeer | 该拓扑没有所需自环。单端同卡也能复现，不能归因于传输块大小 |
| 每端改为两张可用卡，模拟双端独立 38/38 | 建链后进入批量拷贝 | 该配置下的数据校验完成，不能外推所有设备都要求双卡 |
| DCMI 索引 3 返回 −8005 | 本地引擎查询与初始化 | 检查实际使用的本地引擎。数据正确不能证明 URMA 加速已启用 |
| Provider 进程返回 0，退出时仍有设备引用 | 设备绑定、资源释放与 runtime 退出 | 分别核对设备引用和内存注册，不能仅凭退出码断言释放成功 |

### 如何在课堂上用这张表
依次遮住第二列，让听众判断现象最早在哪一步发生。若卡在建池，改 Join 超时无助于解决首错。若端点候选为空，应查看设备视图和拓扑。若只在退出看到 ERROR，应区分设备引用、未确认 REMOVE 和未释放 MR。

> 原报告还给出同机独立 38/38、两组融合各 152/152 和本地读写 38/38。五组完成扫描共 418 点，包含配置调整后的独立部署。这里没有重新跑硬件测试。

**源码**　[Segment 1365](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1365 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L1365–1390") · [共享池 244](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/common/hybm_host_shm_util.cpp#L244 "PR src/hybm/csrc/common/hybm_host_shm_util.cpp · L244–265") · [单卡 814](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L814 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L814–828") · [Segment 945](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L945 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L945–996") · [单卡 861](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L861 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L861–885")

---

<a id="s41"></a>

## 41　按首个失败阶段定位问题

先按进程、rank 和对应请求的 requestId定位第一条异常，再去对端核对。表中英文片段可以用作日志检索关键词。

| 看到什么 | 先查哪里 | 下一步要找的证据 |
|---|---|---|
| `provider map local shm failed` | Segment 创建 | memfd 或文件模式、映射大小、大页和首个 errno |
| `same node provider conflict` | Store 准入 | 节点身份和已存活、恢复中的 Provider |
| `no compatible provider card` | ADD 选卡 | 两边可见卡顺序、协议、localId 和 remoteId 是否唯一匹配 |
| `URMA provider card not selected` | 切片导入 | 之前是否处理了对应 rank 的 Entity，是否拿到了列表标记 |
| `device_urma Prepare success` 且 imports 为零 | 单卡准备 | 是首轮只建端点、零池 Proxy，还是缺少应有的第二轮 Key |
| `timeout waiting for PROMOTE` | 群组状态 | 两个方向各自最后一次成功 ACK，是否另一个已准备通道不就绪 |
| `remote address is not prepared` | RemoteIo | 目标 rank、GVA 偏移、长度和远端 MR 哪一个不匹配 |
| `submit to draining rank` | 设备提交 | 同一 peer 是否刚收到 REMOVE，新提交会被拒绝 |
| `timeout waiting for REMOVE` | Store 待办 | 每个 sender 对应的 REMOVE requestId、结果和设备排空日志 |
| `provider pool still registered` | Entity 释放 | 多卡哪项 Binding 仍持有 MR 或 HAL 映射 |

> 一次排查记录至少分三行写清楚，哪一端先失败，另一端收到什么结果，最终 API 返回什么。这样能避免把后到的超时误认为根因。

**源码**　[群组 186](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L186 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L186–213") · [选卡 48](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp#L48 "PR src/hybm/csrc/transport/common/urma_card_selector.cpp · L48–68") · [传输 Compose 434](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L434 "PR src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp · L434–451") · [单卡 2376](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2376 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L2376–2417") · [群组 914](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L914 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L914–938") · [Entity 230](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L230 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L230–260")

---

<a id="s42"></a>

## 42　课堂实验与单测阅读清单

先读断言，预测结果，再回源码找对应判断。下表是所核对提交中的测试入口，列出的是测试意图。本次制作讲义未执行这些 UT。

| 问题 | 可定位的用例名 |
|---|---|
| 无切片 peer 为什么仍能建链 | `EntityImportPreparesBothPeersAndOnlyProviderAddsKeys` |
| 选中的端点与池 Key 是否来自同一张卡 | `SingleDeviceImportsMatchingCardAndKeys` |
| 同物理号不可用怎样选 | `ProxyAndProviderSelectSameFallbackInVisibleOrder` |
| Provider 的首卡不可达会不会改走第二卡 | `UnreachableProviderDeviceZeroDoesNotFallBackToAnotherCard` |
| 第二张卡准备失败，原路由还在吗 | `FailedSecondCardPrepareKeepsPreviousRoutesUntilRetry` |
| 调 ConnectRank 时另一个 peer 失败会怎样 | `ConnectRankFailsWhenAnotherPreparedPeerFails` |
| 清理是否等待在途任务结束 | `StandaloneRemoveWaitsForPendingTransfers` |
| 少一个对端成功 ACK 能否离开 | `ProviderLeaveRequiresMatchingAckFromEveryPeer` |
| 未确认离组能否直接销毁池 | `UnconfirmedUrmaLeaveKeepsProviderMemory` |

### 在具备仓库 UT 环境的独立工作树里复现
```bash
git submodule update --recursive --init
bash script/run_ut.sh --fast SingleDeviceImportsMatchingCardAndKeys
bash script/run_ut.sh --fast ProviderLeaveRequiresMatchingAckFromEveryPeer
```
首次快速构建或配置指纹变化会清理当前工作树的 build 和 output。仓库提示在 aarch64 与 mockcpp 冲突时可给命令设置 `MF_UT_BUILD_TYPE=DEBUG`。单元测试能检查逻辑分支，真实设备和网络需要另做验证。

**源码**　[Entity UT 1734](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1734 "PR test/ut/testcase/hybm/hybm_entity_default_test.cpp · L1734–1770") · [多卡 UT 2173](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2173 "PR test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp · L2173–2194") · [多卡 UT 2353](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2353 "PR test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp · L2353–2413") · [单卡 UT 4739](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L4739 "PR test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp · L4739–4753") · [群组 UT 364](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/smem/store/test_group_manager.cpp#L364 "PR test/ut/testcase/smem/store/test_group_manager.cpp · L364–387") · [Entry UT 190](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/test/ut/testcase/smem/smem_bm_entry_test.cpp#L190 "PR test/ut/testcase/smem/smem_bm_entry_test.cpp · L190–217")

---

<a id="s43"></a>

## 43　用六个问题复述整条调用链

### 01　Provider 收到没有切片的 Proxy，为什么 ADD 能成功？
Proxy 有 Entity 描述。Provider 用它选择承接卡并准备通道，零切片使 ImportPeerSlices 直接完成。能接入 Proxy 与能向另一个 Provider 主动读写使用不同的路由条件。

### 02　能从 GVA 解析出 P1，为什么这笔写仍然失败？
窗口揭示 rank，内存注册才给出合法区间。查看目标起点和整段长度是否被 P1 导入的 MR 覆盖，再核对 X2 本地注册、匹配卡和设备视图。

### 03　为什么可见 0 卡发起的 G2G 可以由较小 rank 执行？
连接握手的 client/server 角色由 rank 大小决定。建立后的 Provider 首卡可双向使用。主动发起 IO 仍要求目标有 Provider 路由，本端卡不是 passive。

### 04　为什么本机读写不一定走 URMA？
Proxy 映射本机池后可优先使用 SHM。A5 批量还要过方向、数量、范围、流和引擎检查。协议配置、建链成功、执行引擎是三个判断。

### 05　为什么 P1 已经 IDLE 仍不能重入？
Checkout 先移除成员，再用 pendingLeaves 单独等所有相关 peer 成功确认。若超时，迟到 ACK 和后续满足条件的再次 Checkout 才能在正常重试路径上结束旧记录。

### 06　一句话概括 PR 的设计取舍？
独立 Device URMA 复用 Store 的成员协议和已有数据算子，把多卡选择、注册与分发交给传输层。代价是两端必须对同一张卡和 Key 达成一致，退出时还要协调跨进程确认与设备在途任务。

**源码**　[Entity 1742](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1742 "PR src/hybm/csrc/entity/hybm_entity_default.cpp · L1742–1793") · [多卡 512](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L512 "PR src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp · L512–531") · [单卡 2038](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2038 "PR src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp · L2038–2057") · [Segment 945](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L945 "PR src/hybm/csrc/mm/hybm_conn_based_segment.cpp · L945–996") · [群组 410](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L410 "PR src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp · L410–475")
