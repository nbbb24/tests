# A5 standalone Provider 入组建链与 KV 拷贝

本文对应 PR #1867 的当前 head `a29ad6671bf8feaf1da17b587b1f707f4dd7246c`（`provider_link_master`）。PR 与目标分支的合并基线为 `0927c2cb`，相对基线改动 11 个文件，新增 606 行、删除 75 行，其中 2 个 UT 文件新增 61 行。 [当前实现](https://gitcode.com/nbbb24/memfabric_hybrid/commit/a29ad6671bf8feaf1da17b587b1f707f4dd7246c) · [合并基线](https://gitcode.com/Ascend/memfabric_hybrid/commit/0927c2cb7f87ea5722b076121d6259d7d8ec6213) · [PR #1867](https://gitcode.com/Ascend/memfabric_hybrid/pull/1867/diffs) · [Issue #814](https://gitcode.com/Ascend/memfabric_hybrid/issues/814)

## 入组与远端池登记

![TCP Store 调度两个建链方向，各 Provider 进程登记对端池 GVA，再复用 URMA 握手](figures/a5-provider-join-va.png)

1. Provider 启动时注册本地 DRAM 池，并启动 `UrmaProviderControlServer` 接收入向连接。TCP Store 以现有的 `ShouldLink()` 和 `CheckIn()` 筛选满足拓扑和共同协议条件的对端。白名单阶段导入对端 Entity 描述，`ImportProviderPools()` 保存远端 Provider 池的 rank、GVA 和大小。
2. `OnEstablishConnection()` 先执行 `hybm_mmap()`。A 在自己进程的 `HybmVaManager` 登记 B 的池，B 同样登记 A 的池。登记用 `AddressOwnership::Imported` 和 `onlyGva=true`，HVA 与 DVA 留空。`mappedGvaMem_` 避免同一个 segment 重复登记。
3. 回调接着执行 `hybm_transport_connect()`。URMA Provider 进入 `ConnectProviderPeers()`，由 `PrepareProviderPeerOptions()` 按回调给出的 rank 取出对端控制地址和池基址，再调用出向 `UrmaProxyTransportManager` 的 `Prepare()` 和 `ConnectRank()`。出向 client 按需创建，使用第一个可见设备。
4. A 到 B、B 到 A 分别发起已有的 `HELLO → OFFER → READY → ACK` 握手。接收端在 `HandleClient()` 中筛选能连接对端的卡，优先选择与 HELLO 中物理卡号匹配的卡，其他情况按 rank 从候选卡中选择。收到 ACK 的发起端报告该方向就绪，TCP Store 收齐该次 Join 要求的方向回执后推进 rank 状态。

[Store 建链筛选](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L418) · [Join 就绪判定](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L680) · [池导入与 VA 登记](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L393) · [Join 回调](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L948) · [Provider 出向建链](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L949) · [URMA 握手](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L200) · [接收端选卡](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L149)

| 路径 | 导入阶段 | 建链回调阶段 |
| --- | --- | --- |
| `master` Proxy → Provider | 读取已导入池，组装控制地址和 GVA，调用 transport 的 `Prepare()` | `Mmap()` 后使用 Proxy 的 `transportManager_->ConnectRank()` |
| 当前 Provider → Provider | 保存远端 Provider 的 Entity 和池描述 | `Mmap()` 后按回调 rank 准备参数，用 Provider 独立的出向 client 调用 `Prepare()`、`ConnectRank()` |

在 `master`，Provider 启动入向服务，回调中的普通 `ConnectTransport()` 在 `transportManager_` 为空时返回。当前代码在该判断之前给 URMA Provider 分流。`PrepareProviderPeerOptions()` 组装的 `isProvider`、`providerControlUrl` 和 `providerGvaBase` 与 `master` 的 Proxy 路径对应，准备时机改为当前 Join 回调。 [master 的 Proxy 参数准备](https://gitcode.com/Ascend/memfabric_hybrid/blob/0927c2cb7f87ea5722b076121d6259d7d8ec6213/src/hybm/csrc/entity/hybm_entity_default.cpp#L825) · [master 的 ConnectTransport](https://gitcode.com/Ascend/memfabric_hybrid/blob/0927c2cb7f87ea5722b076121d6259d7d8ec6213/src/hybm/csrc/entity/hybm_entity_default.cpp#L899) · [当前分流](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L909) · [Provider 参数准备](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L1002)

## 单笔和批量拷贝

![Entity 按角色分流，Provider 经出向客户端、Proxy 经 DataOperator，远端 URMA 共用 DeviceUrmaTransportManager](figures/a5-provider-copy-path.png)

同步 DRAM G2G 沿用 `smem_bm_copy()`、`smem_bm_copy_batch()`，使用 `SMEMB_COPY_G2G`、`flags=0` 和空 stream。Entity 按角色调用 Provider 的 `DataCopy()` / `BatchDataCopy()` 或原有 `dataOperator_`。Provider 通过 `UrmaProviderCopyOptions` 获得远端池和出向 client，Proxy 沿用 `ExtOptions` 和同机 SHM 路径。

| 入口 | 发起端 | Provider 提交方式 |
| --- | --- | --- |
| `smem_bm_copy()` | 源 Provider 推送，或目标 Provider 拉取 | 校验地址，解析对端 rank，注册本地池并将本地 GVA 转为 HVA，再调用出向 client 的 `WriteRemote()` 或 `ReadRemote()` 并同步完成 |
| `smem_bm_copy_batch()` | 源 Provider 向一个或多个目标批量推送 | 校验整批池范围、按 rank 分组，由 `SubmitPeerBatch()` 每片最多提交 8,190 项，逐片调用 `TransferRemoteBatchAsync()` 和 `SynchronizeRanks()` |

MemCache 单笔 `CopyBlob` 可以沿用目标端派发，由目标 Provider 拉取源池数据。源端批量推送是此提交的批量模式。出向 `UrmaProxyTransportManager` 检查连接并把提交转发给 `DeviceUrmaTransportManager`。两个底层文件 `device_urma_transport_manager.cpp` 和 `device_urma_transport_manager.h` 相对该 `master` 基线均为零 diff。 [Entity 单笔分流](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L1393) · [Entity 批量分流](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L1441) · [Provider 单笔](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L421) · [Provider 批量](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L458) · [客户端批量转发](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L485) · [底层 URMA 批量提交](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2996)

### Proxy 的同机与跨机路径

Proxy 用 Provider 的 `localIp` 与 `metaIp` 判断节点身份，同节点映射 Provider 的 SHM 池，远端 Provider 走 URMA。单机模拟时，`TEST_MF_STANDALONE_NODE_GROUP` 为各组设置独立的 `localIp`。双机实测分别使用 `.86` 和 `.87` 的实际 `localIp`，共用 `.86` 上的 TCP Store，两端的 `metaIp` 均为 `.86`。测试用 `MF_HYBM_URMA_SWAP_SPACE_SIZE=16` 为未预注册的主机缓冲区提供 URMA 中转区。 [节点组配置](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/smem/csrc/smem_bm/smem_bm.cpp#L333) · [Provider 导入判定](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L373) · [URMA 中转区](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L64)

## 下线与重连

正常退组沿用 Leave。清理相关 rank 的出向连接和入向会话后，`HybmConnBasedSegment::RemoveImported()` 注销远端 GVA 并清理该 rank 的池描述。Provider 销毁时先关闭出向 client，再释放本地池。控制会话已经结束但对端仍在组内时，新握手可以尝试回收已结束的旧会话，释放成功后接受新连接。可达性以实际用于 copy 的出向连接为准。 [退组清理](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L1253) · [远端池注销](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L708) · [旧会话释放](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L322) · [可达性查询](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L2113)

## PR 改动逐行说明

以下定位到 `a29ad667`，覆盖相对合并基线 `0927c2cb` 的 11 个变更文件。每个表项解释一条语句或同一检查、日志和返回组成的连续源码行。 [PR 完整 diff](https://gitcode.com/Ascend/memfabric_hybrid/pull/1867/diffs)

### `hybm_entity_default.cpp`

| 源码行 | 行为 |
| --- | --- |
| [L35](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L35) | 引入出向 URMA client 的完整类型，供创建设备、查询和清理使用。 |
| [L247–L255](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L247) | 释放地址空间前持有 `transportMutex_`。先关闭出向 client，失败时记录 rank 和返回码并立即退出，成功后清空 client，再进入既有入向服务关闭流程。 |
| [L916–L919](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L916) | Provider 服务和 DRAM segment 齐备且启用 DEVICE_URMA 时，Join 回调进入 `ConnectProviderPeers()`。 |
| [L923–L927](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L923) | 将既有普通传输分支移到 `ConnectTransportRanks()`，仍以 Join 回调传入的 rank 列表驱动。 |
| [L949–L958](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L949) | 先构造各对端的 prepare 参数，透传失败。没有需要建链的 peer 时直接完成。 |
| [L960–L970](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L960) | 持有传输锁，按需创建出向 client。沿用实体的 rank、world size、类型与 scene，选择逻辑卡 0，使用 DEVICE_URMA 并以 transport proxy 身份建立出向连接。 |
| [L971–L979](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L971) | 构造 `UrmaProxyTransportManager` 并打开设备。打开失败保留错误码，成功才保存到 `providerPeerClient_`。 |
| [L981–L985](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L981) | 一次把准备好的 peer 选项交给 client；`Prepare()` 失败立即返回。 |
| [L986–L1000](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L986) | 对每个 peer 调用 `ConnectRank()`。某条失败时仅移除失败的 rank，分别记录建链和清理错误，并返回原建链错误。 |
| [L1002–L1011](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L1002) | 从 DRAM segment 读取 Provider 导入状态。在导入锁内遍历回调的 rank，跳过未登记为远端 Provider 的 rank。 |
| [L1012–L1022](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L1012) | 查找 peer 实体；缺失返回 `BM_NOT_INITIALIZED`。已配置分层协议时，仅对包含 DEVICE_URMA 的层建链。 |
| [L1023–L1035](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L1023) | 拒绝空控制地址，将对端 Provider 标记、控制 URL 和远端池 GVA 基址写入每个 rank 的 prepare 选项。 |
| [L1208–L1213](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L1208) | 只有 Provider 服务、DRAM segment 和该 rank 的导入池均存在时，才把它识别为导入的 Provider。 |
| [L1220–L1222](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L1220) | `UnmapRank()` 对已导入的 Provider 使用统一的 `RemoveImported()` 清理。 |
| [L1253–L1266](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L1253) | 加传输锁后先移除出向 rank，再由 Provider 控制服务清理入向 rank。出向失败立即返回。 |
| [L1274–L1279](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L1274) | 实体的导入清理调用 `RemoveProviderRanks()`，然后进入已有的 transport、HBM、DRAM 与实体记录清理。 |
| [L1380–L1392](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L1380) | `GetUrmaProvider()` 按 DEVICE_URMA 位取得 Provider 控制服务。`ProviderCopyOptions()` 把 segment、出向 client、stream 和 flags 交给服务。 |
| [L1403–L1407](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L1403) | 单条 API 在既有入参检查后持传输锁，调用 Provider 的 `DataCopy()`。 |
| [L1451–L1455](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L1451) | 批量 API 使用同样的 Provider 分流和传输锁，调用 `BatchDataCopy()`。 |
| [L1525–L1534](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L1525) | 普通 Proxy 批量路径按 local、remote 的原顺序提交非空分组；错误日志带 `scope`，并返回对应失败码。 |
| [L2092–L2111](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L2092) | 数据链路状态优先读取已导入 Provider 的出向 client。入向服务只补充其余 peer 的状态。 |
| [L2113–L2126](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L2113) | 导入 Provider 的可达类型依赖实际出向连接，返回 DEVICE_URMA 或 `HYBM_DOP_TYPE_DEFAULT`。其余 peer 合并入向服务报告的协议位。 |
| [L2128–L2134](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L2128) | Provider 实体的链路查询统一调用 `QueryProviderLinkStates()`。 |
| [L2160](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L2160) | 数据算子可达性查询转交 `ProviderReachTypes()`。 |
| [L2235–L2263](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L2235) | 析构先关闭出向 transport。关闭失败时保留服务、segment 和 client，避免提前释放已注册源池。入向清理未完成时也保留相应底层资源。 |
| [L2271–L2274](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L2271) | Provider 出向清理失败时清除初始化状态并停止后续常规析构，待保留的资源继续持有 backing。 |
| [L2287–L2288](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.cpp#L2287) | 旧的入向服务关闭块已前移到统一 Provider 释放函数；此处继续既有 data operator 与普通 transport 的释放。 |

### `hybm_entity_default.h`

| 源码行 | 行为 |
| --- | --- |
| [L33–L35](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.h#L33) | 前置声明控制服务、拷贝选项和出向 client 类型。 |
| [L130–L140](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.h#L130) | 声明 Join 分流、对端参数准备、导入判定、退组、可达性、关闭与拷贝选项方法。 |
| [L169](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.h#L169) | 将 `transportMutex_` 声明为 `mutable`，允许 const 查询方法在读取出向状态时加锁。 |
| [L173](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/entity/hybm_entity_default.h#L173) | 实体新增 `providerPeerClient_` 成员，持有出向连接及其设备资源。 |

### `hybm_conn_based_segment.cpp`

| 源码行 | 行为 |
| --- | --- |
| [L355–L359](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L355) | Provider 导入分支继续把通用条目标记为忽略 Proxy，并将已解码的池描述交给 `ImportProviderPools()`。 |
| [L393–L402](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L393) | 只处理 DEVICE_URMA，获取写锁，过滤非 Provider 描述和本 rank。 |
| [L403–L408](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L403) | 校验 rank 范围、固定池 GVA、非零池大小及上限，失败记录池的关键参数。 |
| [L409–L416](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L409) | 按 rank 插入导入池。重复导入必须保持同一池大小。 |
| [L418–L426](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L418) | 非默认角色在 `Mmap()` 中遍历导入的池，跳过已有本地 SHM 映射的 Provider 和已登记的 GVA。 |
| [L427–L435](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L427) | 登记为 `Imported` 的全局 Host 范围；Provider 使用 `onlyGva=true`，HVA/DVA 为 0。注册失败立即返回，成功才写入 `mappedGvaMem_`。 |
| [L436–L438](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L436) | 清除本批导入暂存并返回成功。 |
| [L468–L477](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L468) | Provider 按 GVA、HVA=0、DVA=0 的形式撤销 VA 登记，其他角色沿用按 GVA 删除。 |
| [L489](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L489) | 整段 `Unmap()` 复用角色对应的 VA 删除。 |
| [L711–L717](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L711) | HostCombo 的 rank 清理先处理被移除的本地 Provider SHM，失败时保留后续状态供返回处理。 |
| [L718–L728](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L718) | 只清理目标 rank。存在登记时先从 `mappedGvaMem_` 移除并撤销 VA，再删除导入池表项。 |

### `hybm_conn_based_segment.h`

| 源码行 | 行为 |
| --- | --- |
| [L115–L116](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/mm/hybm_conn_based_segment.h#L115) | 声明远端 Provider 池导入和角色对应的 GVA 清理方法。 |

### `urma_provider_control_server.cpp`

| 源码行 | 行为 |
| --- | --- |
| [L14–L16](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L14) | 引入连接段、出向 URMA client 和算法依赖。 |
| [L149–L159](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L149) | 读取并验证 HELLO，要求协议为 DEVICE_URMA、rank 在范围内且是对端。在接受新会话前尝试回收该 rank 已结束的旧会话。 |
| [L160–L181](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L160) | 检查接受状态与 rank 移除代次。从 `CanConnectPeer()` 为真的卡中先按 rank 取候选，再优先使用与 HELLO 物理卡号匹配的卡。通过后保存会话。 |
| [L314–L320](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L314) | 正常移除 rank 统一调用 `ReleaseSession()`，保留具体清理错误。 |
| [L322–L331](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L322) | 找到目标 rank 已结束的会话，保存待回收对象。 |
| [L332–L344](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L332) | 使用 `removeMutex_` 串行化清理并二次核对会话对象；保存当前设备 context 后执行回收。 |
| [L345–L357](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L345) | 切到旧会话的卡 context，再移除设备层 rank。失败时保留会话并返回实际错误。 |
| [L358–L365](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L358) | 设备清理成功后 shutdown socket；只擦除仍指向该对象的 rank 表项，并移除 `accepted_` 中同一个会话。 |
| [L406–L413](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L406) | Provider G2G 入口要求全局 Host 到全局 Host、空 stream 和 flags 为 0。 |
| [L414–L419](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L414) | 缺出向 client 返回 `BM_NOT_CONNECTED`，缺内存 segment 返回 `BM_NOT_INITIALIZED`。 |
| [L421–L428](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L421) | 单条拷贝校验模式并直接透传前置检查的错误。 |
| [L429–L436](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L429) | 读取源、目的 GVA 和长度。源区间在本地池时是推送，否则以源 GVA 为远端、目标 GVA 为本地来尝试拉取。 |
| [L437–L442](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L437) | 拉取要求本地目的区间完整落在本地池；按远端 GVA 查对端 rank，并排除自身 rank。 |
| [L444–L447](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L444) | 确保实际发起 I/O 的本地池注册到出向 client。 |
| [L448–L456](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L448) | 本地 GVA 按池偏移换算为 HVA，远端 GVA 交给 `WriteRemote()` 或 `ReadRemote()`。返回实际传输结果。 |
| [L458–L465](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L458) | 批量拷贝复用同步 G2G 和连接状态检查。 |
| [L466–L470](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L466) | 读取导入池快照，按 8,190 项上限分配各分片的分组容器。 |
| [L471–L481](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L471) | 逐项取源、目的与长度，校验源区间在本地池并解析远端 rank，拒绝写回自身。 |
| [L482–L491](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L482) | 目的 Provider 要出现在导入池快照中，目标完整区间要落在对应池内。前者失败返回未连接，后者失败返回参数错误。 |
| [L492–L497](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L492) | 以 `i / limit` 选分片，以 `(本 rank, peer rank)` 分组，以 `i % limit` 记录片内下标。整批检查完成后注册本地池，再开始提交。 |
| [L499–L506](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L499) | 按 offset 和描述符上限切出当前片，源、目的、长度三个数组使用一致偏移。 |
| [L507–L512](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L507) | 收集本地项、未注册项和实际参与提交的 rank，调出向 client 的 `TransferRemoteBatchAsync()`。 |
| [L513–L517](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L513) | 提交失败记录 rank、片偏移、片大小和返回码，停止后续分片。 |
| [L518–L524](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L518) | 按本片参与提交的 rank 等待完成。同步失败透传错误；异常的本地或未注册分组返回 `BM_INVALID_PARAM`。 |
| [L525–L528](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L525) | 完成本片才推进 offset，全部分片成功后返回 0。 |
| [L530–L535](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L530) | 使用本地池 HVA 和长度查询出向 client 是否已经注册，已注册直接返回。 |
| [L536–L546](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L536) | 构造 `REG_MR_FLAG_DRAM` 区域，复用第一张设备已有的 mapped host address 为出向 client 注册，失败日志记录 HVA、大小和错误码。 |
| [L560–L565](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L560) | `Stop()` 持会话锁遍历并 shutdown 已接受的 socket，之后沿用 join worker 和释放卡的流程。 |

### `urma_provider_control_server.h`

| 源码行 | 行为 |
| --- | --- |
| [L20–L32](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h#L20) | 声明连接段和 client 类型；`UrmaProviderCopyOptions` 传入 segment、出向 client、stream 和 flags。 |
| [L48–L51](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h#L48) | 公开 Provider 同步单条和批量拷贝入口。 |
| [L69–L75](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h#L69) | 声明旧会话回收、会话释放、拷贝选项校验、注册本地池及分片提交方法。 |

### `urma_provider_device.h`

| 源码行 | 行为 |
| --- | --- |
| [L44–L47](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h#L44) | `GetMappedHostAddress()` 暴露已有设备侧映射地址，供出向注册复用。 |

### `urma_proxy_transport_manager.cpp`

| 源码行 | 行为 |
| --- | --- |
| [L15](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L15) | 引入 VA 管理声明。 |
| [L129–L139](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L129) | `RegisterMappedHostMemory()` 切到出向设备 context，失败记录 rank 和内存区；成功后把已映射的设备 VA 原样传给底层 transport 注册。 |

### `urma_proxy_transport_manager.h`

| 源码行 | 行为 |
| --- | --- |
| [L35](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.h#L35) | 声明出向 client 的已映射主机内存注册接口。 |

### `hybm_conn_based_segment_test.cpp`

| 源码行 | 行为 |
| --- | --- |
| [L212–L231](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L212) | 构造带 56 位 GVA 的 URMA Provider，并序列化对端池描述。 |
| [L232–L242](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L232) | 验证 Import 先仅登记描述；Mmap 后远端地址被分类为全局 Host，HVA/DVA 为 0，重复 Import/Mmap 仍可完成。 |
| [L243–L250](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L243) | 分别验证单 rank 删除和整段 Unmap 后 GVA 不再可换算。 |

### `provider_urma_path_test.cpp`

| 源码行 | 行为 |
| --- | --- |
| [L291–L299](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L291) | 启动 Provider，构造 peer 并先建立正常 URMA 控制握手。 |
| [L301–L309](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L301) | 关闭当前控制 socket，等待服务将会话标记为 ended。然后关闭 client 并用同一 rank 重新准备。 |
| [L310–L312](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L310) | 再次 ConnectRank，并等待服务端报告可达协议，覆盖同 rank 旧会话回收。 |

## 验证记录

| 提交与环境 | 结果 |
| --- | --- |
| `dc316492` Windows 静态检查 | `git diff --check`、变更行格式及 Lizard 检查通过。 |
| `0fbc0fdf` Ascend 950PR 镜像 | `ProviderReachTypes()` 混用枚举和 `0U`，触发 GCC `-Werror=extra`。将回退值改为同枚举的 `HYBM_DOP_TYPE_DEFAULT` 后，最小编译验证通过。 |
| `dc316492` Ascend 950PR | `MF_BUILD_JOBS=6 bash script/build_and_pack_run.sh` 构建、安装及 A5 算子准备通过。同一台物理机运行 3 个 Provider 和 4 个 Proxy，自动建立 C→A、C→B，32,761 项批量写入两个目标，两次单笔推送和原有 Proxy 读写均通过数据校验。 |
| `a29ad667` 单机模拟 | 在 `.87` 上模拟三个节点，3 个 Provider、4 个 Proxy。同节点 Proxy 4/4、模拟跨机 Proxy 8/8。32,761 项双目标 Provider batch 和两次 Provider 单条推送均通过。 |
| `a29ad667` 双机 | `.86`、`.87` 各运行 1 个 Provider、2 个 Proxy。同机 Proxy 4/4、双机 Proxy 4/4，两个方向各两组，每组 64 KiB，源端、目标 Provider 和目标 Proxy 校验均零失配。 |
| `a29ad667` 双机 Provider 完整复测 | .86↔.87 的两个出向链路均在 Join 后就绪。每方向一次 Provider 单条推送、单条拉取和 32,761 项 batch。API 均返回 0，接收端逐字节校验载荷、槽尾和保护区均零失配。同一轮同机 Proxy 4/4、跨机 Proxy 4/4。 |
| 待验证 | 迁移后退组与断线重连，以及相关 UT 的执行结果。 |

[单机模拟与双机实测统一报告](a5-standalone-kv-transfer.md) · [远端 GVA 生命周期 UT](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L212) · [同 rank 断线重连 UT](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L291)
