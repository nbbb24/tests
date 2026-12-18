# BM 独立部署中，为什么 A5 的 Proxy 能发起 G2G，而 A2 默认不行？

**关键在于 Proxy 能否把其中一个全局地址当作本地端点。** A5 用 `device_urma` 时，Proxy 映射同机 Provider 的 DRAM 池，拷贝时把这段地址的 rank 解析为自己。A2 用纯 `device_rdma` 时，Proxy 仍能找到这段地址属于哪个 Provider，但没有映射这块内存，所以保留 Provider 的 rank。源和目的解析出的 rank 都不等于 Proxy 的 rank 时，单次 RDMA 或 URMA 读写都无法执行这笔 G2G。

**改动前的 A2 也能通过本地端点判断。** 当时同机默认走 SHM，Proxy 可以对同机池和异机池之间的 G2G 发起 RDMA 读写。能否传输成功还取决于本地内存注册、可用的中转缓冲区和对端链路。

本文对照 Ascend/memfabric_hybrid 的 `master` [`e36f87d2`](https://gitcode.com/Ascend/memfabric_hybrid/commit/e36f87d285da65153b2702776103cffd4a602c7e) 与同机 RDMA 改动前的 [`99e75881`](https://gitcode.com/Ascend/memfabric_hybrid/commit/99e75881d9b1454839cb2a002442fa0823dc3b75)。范围是 BM 独立部署、两个全局 DRAM 地址之间的拷贝（`HYBM_GLOBAL_HOST_TO_GLOBAL_HOST`）。以下为源码推导，未做 A2、A5 真机验证。

## 用同一笔 G2G 对比三条路径

A 机的 Provider 0 持有源池，Proxy 1 发起拷贝。B 机的 Provider 2 持有目的池。调用者传入两个 GVA，源、目的分别落在 rank 0、2 的地址窗口内。

| 配置 | Proxy 1 映射了池 0 吗 | 拷贝时的 (srcRank, destRank) | 单笔写入走向 |
| --- | --- | --- | --- |
| A2 改动前，`device_rdma` 自动补 SHM | 是 | **(1, 2)** | `SafePut`，向 2 写 |
| A2 当前，纯 `device_rdma` | 否 | **(0, 2)** | 两端都不等于 1，RDMA 拒绝 |
| A5 当前，`device_urma` 自动补 SHM | 是 | **(1, 2)** | `WriteRemote`，向 2 写 |

反向从池 2 读到池 0 时，映射成功的两条路径得到 `(2, 1)`，分别调用 `SafeGet` 和 `ReadRemote`。池 0 始终由 Provider 0 持有，变化的只是这次拷贝交给传输层的 rank。

## 1. 哪次改动让 A2 不再映射同机池？

[`3a6e0676`](https://gitcode.com/Ascend/memfabric_hybrid/commit/3a6e0676f5054637d75529a1feeab5cf39e9bdc8)（[PR !1852](https://gitcode.com/Ascend/memfabric_hybrid/pull/1852)）为改善 A2 小包性能，让纯 `device_rdma` 同机也走 RDMA。

- **改动前**，[SMEM 在独立部署时自动加上 HOST_SHM](https://gitcode.com/Ascend/memfabric_hybrid/blob/99e75881d9b1454839cb2a002442fa0823dc3b75/src/smem/csrc/smem_bm/smem_bm.cpp#L350)。[导入 Provider 时只判断是否同机](https://gitcode.com/Ascend/memfabric_hybrid/blob/99e75881d9b1454839cb2a002442fa0823dc3b75/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L370)，同机就调用 `MapLocalProviderShmInternal`。[旧版 LocateAddrAndRank](https://gitcode.com/Ascend/memfabric_hybrid/blob/99e75881d9b1454839cb2a002442fa0823dc3b75/src/hybm/csrc/entity/hybm_entity_default.cpp#L1891) 已经会把已映射的地址归到 Proxy 自己。
- **当前版本**，[SmemBmNeedsLocalShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/e36f87d285da65153b2702776103cffd4a602c7e/src/smem/csrc/smem_bm/smem_bm.cpp#L354) 只为 `device_urma` 自动补上 `HOST_SHM`。[IsSameNodeRdmaPath](https://gitcode.com/Ascend/memfabric_hybrid/blob/e36f87d285da65153b2702776103cffd4a602c7e/src/hybm/csrc/mm/hybm_conn_based_segment.h#L159) 决定是否跳过同机 SHM 映射。

```cpp
bool IsSameNodeRdmaPath() const noexcept
{
    return IsHostCombo() && (options_.dataOpType & (HYBM_DOP_TYPE_DEVICE_RDMA | HYBM_DOP_TYPE_HOST_RDMA)) != 0U &&
           (options_.dataOpType & HYBM_DOP_TYPE_DEVICE_URMA) == 0U &&
           (options_.dataOpType & HYBM_DOP_TYPE_HOST_SHM) == 0U;
}
```

[IsSameNodeShmPath](https://gitcode.com/Ascend/memfabric_hybrid/blob/e36f87d285da65153b2702776103cffd4a602c7e/src/hybm/csrc/mm/hybm_conn_based_segment.h#L169) 的返回值是 `!IsSameNodeRdmaPath() && IsSameNode(other)`。因此纯 `device_rdma` 跳过映射，显式配置 `HOST_SHM | DEVICE_RDMA` 仍可走同机映射。只去掉 SMEM 自动补位也不会让 URMA 走同机直连，上面的判断还明确排除了 `DEVICE_URMA`。

## 2. 为什么没有映射就保留 Provider 的 rank？

[导入同机 Provider](https://gitcode.com/Ascend/memfabric_hybrid/blob/e36f87d285da65153b2702776103cffd4a602c7e/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L439) 时，Proxy 先记录 Provider 信息，再按同机策略决定是否映射。[映射成功后](https://gitcode.com/Ascend/memfabric_hybrid/blob/e36f87d285da65153b2702776103cffd4a602c7e/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L513)，Proxy 登记 GVA 到本进程 HVA 的对应关系，并设置 `localShmBase_`、`localShmSize_` 和 `localProviderRank_`。

[ClassifyGvaLocked](https://gitcode.com/Ascend/memfabric_hybrid/blob/e36f87d285da65153b2702776103cffd4a602c7e/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L587) 只把映射范围内的地址标为本机池。

```cpp
if (rank == localProviderRank_ && LocalProviderMapped()) {
    if (gva < windowBase + localShmSize_) {
        return AddressScope::LOCAL_PROVIDER_SHM;
    }
}
```

纯 RDMA 跳过上述映射，已导入的同机池在这里被归为 [REMOTE_PROVIDER](https://gitcode.com/Ascend/memfabric_hybrid/blob/e36f87d285da65153b2702776103cffd4a602c7e/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L598)。这也解释了为什么 Proxy 能通过 RDMA 读写池 0，却不能把池 0 当成自己的本地缓冲区。[RemoteIO](https://gitcode.com/Ascend/memfabric_hybrid/blob/e36f87d285da65153b2702776103cffd4a602c7e/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L902) 用 GVA 偏移和对端的 DVA、RKey 访问池 0，同时还要查找 Proxy 自己的本地 MR。

决定本次拷贝 rank 的代码在 [LocateAddrAndRank](https://gitcode.com/Ascend/memfabric_hybrid/blob/e36f87d285da65153b2702776103cffd4a602c7e/src/hybm/csrc/entity/hybm_entity_default.cpp#L1900)。找到 GVA 所属窗口后，只有本机 SHM 命中时才返回 Proxy 的 rank。

```cpp
if (connSegment != nullptr && connSegment->IsHostProxy() &&
    connSegment->GetAddressScope(va) == HybmConnBasedSegment::AddressScope::LOCAL_PROVIDER_SHM) {
    return options_.rankId;
}
return rank;
```

对源地址而言，映射时执行 `return options_.rankId`，结果为 1。未映射时执行 `return rank`，结果为 0。批量拷贝的 [ClassifyCopyAddress](https://gitcode.com/Ascend/memfabric_hybrid/blob/e36f87d285da65153b2702776103cffd4a602c7e/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L55) 也按这个规则分组。

## 3. G2G 最终在哪里放行或拒绝？

**A5 的单笔写入。** [CopyGH2GH](https://gitcode.com/Ascend/memfabric_hybrid/blob/e36f87d285da65153b2702776103cffd4a602c7e/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L385) 在一端为远端时调用 [CopyURMA](https://gitcode.com/Ascend/memfabric_hybrid/blob/e36f87d285da65153b2702776103cffd4a602c7e/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L364)。代入 `(1, 2)`，源 rank 等于 Proxy 自己，命中第一个分支。

```cpp
if (options.srcRankId == rankId_) {
    ret = transportManager_->WriteRemote(options.destRankId, src, dest, length);
    BM_ASSERT_LOG_AND_RETURN(ret == BM_OK, "Failed to write src to dest", ret);
} else if (options.destRankId == rankId_) {
    ret = transportManager_->ReadRemote(options.srcRankId, dest, src, length);
    BM_ASSERT_LOG_AND_RETURN(ret == BM_OK, "Failed to read src to dest", ret);
} else {
    BM_LOG_ERROR("Invalid param, local rank:" << rankId_ << ", srcId: " << options.srcRankId
                                              << ", dstId: " << options.destRankId);
    return BM_INVALID_PARAM;
}
```

**A2 的单笔写入。** [当前 CopyGH2GH](https://gitcode.com/Ascend/memfabric_hybrid/blob/e36f87d285da65153b2702776103cffd4a602c7e/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L565) 和 [改动前的 CopyGH2GH](https://gitcode.com/Ascend/memfabric_hybrid/blob/99e75881d9b1454839cb2a002442fa0823dc3b75/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L561) 都按本地源走 `SafePut`、本地目的走 `SafeGet`。纯 RDMA 解析出 `(0, 2)`，两个 rank 都不等于 1，进入最后的错误分支。

```cpp
BM_LOG_ERROR("global host copy has no local endpoint, srcRank:" << options.srcRankId
                                                                << " dstRank:" << options.destRankId);
return BM_INVALID_PARAM;
```

如果两个池都在异机，A5 也会命中 `CopyURMA` 的最后一个分支。即使 Proxy 和两个 Provider 都已建链，两个远端 MR 也无法替代本地端点。

## 4. 如何区分地址归属问题和注册问题？

1. 看 [LocateAddrAndRank 的调试日志](https://gitcode.com/Ascend/memfabric_hybrid/blob/e36f87d285da65153b2702776103cffd4a602c7e/src/hybm/csrc/entity/hybm_entity_default.cpp#L1916)。本例中 `srcRank: 0, destRank: 2` 表示源仍归 Provider 0。此时应先核对协议和同机映射，单独增大中转缓冲区无法改变 rank。
2. 如果得到 `srcRank: 1, destRank: 2`，本地端点判断已经通过。旧版 A2 的单笔 [SafePut](https://gitcode.com/Ascend/memfabric_hybrid/blob/99e75881d9b1454839cb2a002442fa0823dc3b75/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L1568) 和 [SafeGet](https://gitcode.com/Ascend/memfabric_hybrid/blob/99e75881d9b1454839cb2a002442fa0823dc3b75/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L1606) 在非 HCOMM 且本地内存已注册时可直传，否则需要可用的中转缓冲区。[旧版批量 G2G](https://gitcode.com/Ascend/memfabric_hybrid/blob/99e75881d9b1454839cb2a002442fa0823dc3b75/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L1503) 直接提交批量描述符，不能套用单笔的中转逻辑。
3. A5 的 [SHM 映射和 HAL 注册](https://gitcode.com/Ascend/memfabric_hybrid/blob/e36f87d285da65153b2702776103cffd4a602c7e/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L540) 与 [URMA 传输层本地注册检查](https://gitcode.com/Ascend/memfabric_hybrid/blob/e36f87d285da65153b2702776103cffd4a602c7e/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1538) 是两步。若报 `local addr not registered`，应检查 Proxy 侧本地缓冲区的传输注册。

相关背景见 [BM 独立部署 Provider / Proxy 逐文件走读](../2026-12-15/standalone-provider-proxy-walkthrough.md)。
