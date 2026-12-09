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

## 验证记录

| 提交与环境 | 结果 |
| --- | --- |
| `dc316492` Windows 静态检查 | `git diff --check`、变更行格式及 Lizard 检查通过。 |
| `0fbc0fdf` Ascend 950PR 镜像 | `ProviderReachTypes()` 混用枚举和 `0U`，触发 GCC `-Werror=extra`。将回退值改为同枚举的 `HYBM_DOP_TYPE_DEFAULT` 后，最小编译验证通过。 |
| `dc316492` Ascend 950PR | `MF_BUILD_JOBS=6 bash script/build_and_pack_run.sh` 构建、安装及 A5 算子准备通过。同一台物理机运行 3 个 Provider 和 4 个 Proxy，自动建立 C→A、C→B，32,761 项批量写入两个目标，两次单笔推送和原有 Proxy 读写均通过数据校验。 |
| `a29ad667` 单机模拟 | 在 `.87` 上模拟三个节点，3 个 Provider、4 个 Proxy。同节点 Proxy 4/4、模拟跨机 Proxy 8/8。32,761 项双目标 Provider batch 和两次 Provider 单条推送均通过。 |
| `a29ad667` 双机 | `.86`、`.87` 各运行 1 个 Provider、2 个 Proxy。同机 Proxy 4/4、双机 Proxy 4/4，两个方向各两组，每组 64 KiB，源端、目标 Provider 和目标 Proxy 校验均零失配。 |
| 待验证 | 双机 Provider G2G 数据拷贝、目标端单笔拉取、迁移后退组与断线重连，以及本轮新增 UT 的执行结果。 |

[单机模拟与双机实测统一报告](a5-standalone-kv-transfer.md) · [远端 GVA 生命周期 UT](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L212) · [同 rank 断线重连 UT](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L291)
