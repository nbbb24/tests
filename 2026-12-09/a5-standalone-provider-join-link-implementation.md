# TCP Store 入组时建立 URMA Provider 双向链路

- **日期** 2026-12-09（UTC+8）
- **实现** `provider_link_master`，[提交 `d7a60374`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/d7a603745ab68e6541f8529d1eb433126efb514d)。
- **基线** Ascend/memfabric_hybrid `master`，[提交 `0927c2cb`](https://gitcode.com/Ascend/memfabric_hybrid/commit/0927c2cb7f87ea5722b076121d6259d7d8ec6213)。

## 入组建链

基线的 TCP Store 已经会为满足拓扑和传输层条件的 Provider 对调度入组建链。原来独立部署的 Provider 只有入站服务，`transportManager_` 为空，`ConnectTransport` 会直接返回 `BM_OK`。因此 Store 的成功回执可能只表明回调返回成功。此次在这个入口补上了 URMA Provider 的出站侧。 [拓扑筛选](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L418) · [ConnectTransport](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/hybm/csrc/entity/hybm_entity_default.cpp#L909)

1. `OnAddToWhitelist` 导入成员的实体和内存描述。URMA Provider 在 `HybmConnBasedSegment::Import` 缓存其他 Provider 的 `HYBM_DRAM_PROVIDER` 描述。出站准备使用对端实体导出的控制 URL 和对应的池 GVA 基址。 [白名单回调](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L835) · [Provider 描述导入](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L343)
2. `OnEstablishConnection` 调用 `hybm_mmap` 和 `hybm_transport_connect`。在 Provider 分支，`ConnectProviderPeers` 从本次请求中选取已导入且符合 URMA 层条件的 Provider。首个符合条件的对端触发创建 `providerPeerClient_`，复用 `UrmaProxyTransportManager`。出站客户端使用本地第一个可见设备（逻辑设备 `0`），随后对每个对端执行 `Prepare` 和 `ConnectRank`。 [建链回调](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L948) · [出站客户端准备与连接](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/hybm/csrc/entity/hybm_entity_default.cpp#L944)
3. `ConnectRank` 发起 `HELLO`，收到 `OFFER` 后准备通道并等待本地 rank 就绪，再发 `READY`。对端 Provider 服务等待自身通道就绪、确认 `READY` 成功后回 URMA `ACK`。客户端收到成功 `ACK` 后才把该出站链标为就绪。 [URMA 客户端握手](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L188) · [Provider 服务端握手](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L146)
4. 组管理客户端等建链回调结束后发送 `CONTROL_ESTABLISH_CONNECTION_ACK`。A→B 和 B→A 分别建链、分别回执。Store 对每个符合条件的成员对检查两个方向都达到 `LINK_CONNECTED`，再将满足条件的入组 rank 提升为 `RANK_ACTIVE`。 [组管理回执](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L297) · [入组状态推进](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L650) · [双向检查](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L680)

```mermaid
sequenceDiagram
    participant S as TCP Store
    participant A as Provider A
    participant B as Provider B
    S->>A: 通知建立 A→B
    S->>B: 通知建立 B→A
    par A 发起 A→B
        A->>B: HELLO
        B-->>A: OFFER
        A->>B: READY
        B-->>A: URMA ACK
        A-->>S: A→B 建链成功回执
    and B 发起 B→A
        B->>A: HELLO
        A-->>B: OFFER
        B->>A: READY
        A-->>B: URMA ACK
        B-->>S: B→A 建链成功回执
    end
    Note over S: 收齐入组所需方向的成功回执后推进状态
```

## 链路状态与 Proxy 拷贝

- **状态查询。** 对端是已导入的 Provider 时，`QueryDataLinkStates` 查询出站客户端的状态。对端 Proxy 的状态继续由本地 Provider 入站服务报告。这样，B→A 的入站握手成功时，A 报给 Store 的 A→B 状态仍取决于 A 自己的出站链。 [链路状态查询](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/hybm/csrc/entity/hybm_entity_default.cpp#L2049)
- **失败和离组。** 对端准备或握手失败时，错误码经原建链回调回到 Store。`ConnectRank` 失败后尝试移除该出站 rank，供原入组重试重建。成员离组时按 rank 清理出站连接、入站会话和导入描述，释放本地内存池时先关闭出站客户端。 [握手失败清理](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/hybm/csrc/entity/hybm_entity_default.cpp#L1002) · [离组清理](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/hybm/csrc/entity/hybm_entity_default.cpp#L1235) · [释放内存池](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/hybm/csrc/entity/hybm_entity_default.cpp#L244)
- **拷贝选路。** `providerPeerClient_` 是 Provider 入组用的独立出站实例。原 Proxy 的单笔和批量 BM 拷贝仍由原有数据算子和 `transportManager_` 处理，按目标 Provider 的地址选择其 Proxy→Provider 通道。 [单笔和批量拷贝](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/hybm/csrc/entity/hybm_entity_default.cpp#L1356)

## 验证记录

| 检查 | 结果 |
| --- | --- |
| Patch 和远端提交 | `git diff --check` 通过。远端分支提交和父提交已核对。 |
| Proxy 拷贝静态比对 | `CopyData`、`BatchCopyData`、`InitDataOperator` 和原传输准备代码与基线一致。 |
| 相关 UT | 本地 Windows 环境缺少 `Unix Makefiles` 所需的工具，CMake 配置失败，测试未运行。 |
| Ascend 950DT 自动建链 | 通过。单机模拟 3 个逻辑节点，3 个 Provider 入组时建立了 6 个方向的 URMA 链路。 |
| Ascend 950DT Proxy 基线读写 | 通过。4 个 Proxy 各对所属 Provider 执行 64 KiB `H2GH` 写入和 `GH2H` 读回，返回码均为 0，数据逐字节一致。 |
| Ascend 950DT Provider 跨双目标批量拷贝 | 失败。Provider C 用一次 `smem_bm_copy_batch` 提交 32,761 个交错指向 A、B 的描述符，返回 `-1`（`SMEM_ERROR`），两个接收区均保持预填数据。 |
| 后续实机验证 | 单向失败后的入组重试、离组重入、跨物理机部署和 Proxy 批量拷贝。 |

实测源码和安装的 SDK 对应本页提交 `d7a60374`。Provider 批量拷贝在 `BatchCopyData` 检查 `dataOperator_` 时提前返回 `BM_ERROR`，描述符未提交。当前 `providerPeerClient_` 用于入组建链、状态查询和清理。 [实测报告](../2026-12-08/a5-standalone-kv-transfer.md) · [Provider 初始化](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/hybm/csrc/entity/hybm_entity_default.cpp#L1998) · [批量拷贝错误分支](https://gitcode.com/nbbb24/memfabric_hybrid/blob/d7a603745ab68e6541f8529d1eb433126efb514d/src/hybm/csrc/entity/hybm_entity_default.cpp#L1411)

相关 UT 命令

```bash
bash script/run_ut.sh --fast 'HybmEntityDefaultTest*:*HybmConnBasedSegmentTest*:*GmGroupManagerTest'
```
