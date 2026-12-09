# A5 standalone Provider 入组建链与 KV 拷贝

- **日期** 2026-12-09（UTC+8）
- **实现** `provider_link_master`，提交 `aff59195`。 [当前源码](https://gitcode.com/nbbb24/memfabric_hybrid/commit/aff591958fff40ab5724b0275d9d105e96f2b0e3)
- **基线** Ascend/memfabric_hybrid `master`，提交 `0927c2cb`。 [上游基线](https://gitcode.com/Ascend/memfabric_hybrid/commit/0927c2cb7f87ea5722b076121d6259d7d8ec6213)
- **改动量** 11 个文件，新增 608 行、删除 92 行，其中 2 个 UT 文件新增 61 行。 [PR !1867](https://gitcode.com/Ascend/memfabric_hybrid/merge_requests/1867)

## 入组和远端池登记

Provider 初始化时注册本地 DRAM 池并启动入向 URMA 服务。TCP Store 沿用现有的 `ShouldLink()` 和 `CheckIn()`，为满足拓扑和共同协议层条件的 Provider 对调度两个方向的建链。Store 收齐入组所需方向的成功回执后推进 rank 状态。 [筛选规则](https://gitcode.com/nbbb24/memfabric_hybrid/blob/aff591958fff40ab5724b0275d9d105e96f2b0e3/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L418) · [双向就绪判定](https://gitcode.com/nbbb24/memfabric_hybrid/blob/aff591958fff40ab5724b0275d9d105e96f2b0e3/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L680)

1. 白名单阶段导入对端 entity 和池描述。Provider 在 `ImportProviderPools()` 中保存其他 Provider 的池信息，校验 rank、GVA 基址和池大小。
2. `OnEstablishConnection()` 先调用 `hybm_mmap()`。每个进程把对端池的 GVA 在自己的 `HybmVaManager` 中登记为 `Imported`，HVA 和 DVA 留空。重复执行 `Mmap()` 会复用本实体已有的登记。
3. 回调随后调用 `hybm_transport_connect()`。URMA Provider 由 `ConnectProviderPeers()` 按对端控制地址和池 GVA 发起连接，出向客户端复用 `UrmaProxyTransportManager`，使用本地第一个可见设备。对端通过握手提供内存 key，客户端收到成功的 URMA `ACK` 后才报告该方向就绪。

[池描述导入](https://gitcode.com/nbbb24/memfabric_hybrid/blob/aff591958fff40ab5724b0275d9d105e96f2b0e3/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L393) · [GVA 登记](https://gitcode.com/nbbb24/memfabric_hybrid/blob/aff591958fff40ab5724b0275d9d105e96f2b0e3/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L418) · [建链回调](https://gitcode.com/nbbb24/memfabric_hybrid/blob/aff591958fff40ab5724b0275d9d105e96f2b0e3/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L948) · [出向建链](https://gitcode.com/nbbb24/memfabric_hybrid/blob/aff591958fff40ab5724b0275d9d105e96f2b0e3/src/hybm/csrc/entity/hybm_entity_default.cpp#L949) · [URMA 握手](https://gitcode.com/nbbb24/memfabric_hybrid/blob/aff591958fff40ab5724b0275d9d105e96f2b0e3/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L200)

```mermaid
sequenceDiagram
    participant S as TCP Store
    participant A as Provider A
    participant B as Provider B
    S->>A: 交换对端描述并调度 A→B
    S->>B: 交换对端描述并调度 B→A
    Note over A,B: 在各自进程登记对端池 GVA
    par A 建立 A→B
        A->>B: HELLO
        B-->>A: OFFER（对端池和内存 key）
        A->>B: READY
        B-->>A: URMA ACK
        A-->>S: A→B 建链回执
    and B 建立 B→A
        B->>A: HELLO
        A-->>B: OFFER（对端池和内存 key）
        B->>A: READY
        A-->>B: URMA ACK
        B-->>S: B→A 建链回执
    end
    Note over S: 所需的两个方向就绪后完成入组
```

## 拷贝路径

同步 DRAM G2G 沿用现有 `smem_bm_copy()` 和 `smem_bm_copy_batch()`，使用 `SMEMB_COPY_G2G`、`flags=0` 和空 stream。地址经过原有校验后，Entity 把 URMA Provider 请求分发到其出向客户端。客户端首次拷贝时注册本地池，远端地址由建链导入的 URMA 内存 key 解析。Proxy 继续走现有数据算子，同机 Provider 池通过 SHM 访问。 [单笔路径](https://gitcode.com/nbbb24/memfabric_hybrid/blob/aff591958fff40ab5724b0275d9d105e96f2b0e3/src/hybm/csrc/entity/hybm_entity_default.cpp#L1434) · [批量路径](https://gitcode.com/nbbb24/memfabric_hybrid/blob/aff591958fff40ab5724b0275d9d105e96f2b0e3/src/hybm/csrc/entity/hybm_entity_default.cpp#L1576) · [本地池注册](https://gitcode.com/nbbb24/memfabric_hybrid/blob/aff591958fff40ab5724b0275d9d105e96f2b0e3/src/hybm/csrc/entity/hybm_entity_default.cpp#L1649)

| 入口 | 发起端与完成条件 |
| --- | --- |
| `smem_bm_copy()` | 源 Provider 可推送，目标 Provider 可拉取。MemCache 单笔 `CopyBlob` 仍可派发到目标 rank，由目标端同步读取源池。 |
| `smem_bm_copy_batch()` | 源 Provider 批量推送到一个或多个远端 Provider。Entity 由 `BatchCopyProviderPeers()` 检查池范围并按目标 rank 分组，`SubmitProviderBatch()` 复用 `TransferRemoteBatchAsync()`，按描述符上限分段提交，并等待各段完成。 |

## 下线、重连和状态

Provider 在迁移完成后正常退组，沿用现有 Leave 与排空流程。相关 rank 的出向连接和入向会话先清理，再注销导入的远端 GVA。释放本地池前关闭出向客户端。若 rank 仍在组内而控制连接已经结束，收到新握手时先尝试回收已结束的旧会话，底层释放成功后才能接入新链。Provider 的可达性以实际用于 copy 的出向链为准。 [退组清理](https://gitcode.com/nbbb24/memfabric_hybrid/blob/aff591958fff40ab5724b0275d9d105e96f2b0e3/src/hybm/csrc/entity/hybm_entity_default.cpp#L1253) · [GVA 注销](https://gitcode.com/nbbb24/memfabric_hybrid/blob/aff591958fff40ab5724b0275d9d105e96f2b0e3/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L708) · [旧会话清理](https://gitcode.com/nbbb24/memfabric_hybrid/blob/aff591958fff40ab5724b0275d9d105e96f2b0e3/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L331) · [可达性](https://gitcode.com/nbbb24/memfabric_hybrid/blob/aff591958fff40ab5724b0275d9d105e96f2b0e3/src/hybm/csrc/entity/hybm_entity_default.cpp#L2238)

## 验证记录

| 版本与检查 | 结果 |
| --- | --- |
| `aff59195` 静态检查 | `git diff --check`、变更行格式及 Lizard 通过，已核对远端分支与 PR 提交。 |
| `0fbc0fdf` Ascend 950PR 镜像构建 | GCC 在 `ProviderReachTypes()` 报 `-Werror=extra`。构建退出，未执行本轮建链或拷贝验证。 |
| 同镜像最小编译验证 | 使用实际 `hybm_def.h` 验证将 `0U` 改为同枚举的 `HYBM_DOP_TYPE_DEFAULT`，通过 `-Wextra -Werror -fsyntax-only`。该修复已纳入 `aff59195`。 |
| `aff59195` 完整构建、UT 和实机运行 | 待验证。新增 UT 覆盖远端 GVA 登记生命周期及控制连接断开后同一 rank 重连。 |

[Ascend 950PR 复测记录](a5-standalone-kv-transfer.md)
