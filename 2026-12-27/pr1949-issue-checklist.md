# PR #1949 问题清单｜独立部署 URMA 复用融合部署路径

[Ascend/memfabric_hybrid PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949/diffs) · 2026-12-27 · 比较基线 `207e0749` → 审查提交 `558577cb`

**建议暂缓合入。** 优先保证 Provider 释放内存前，远端已停止访问，本地各卡也已完成反注册。随后处理 Proxy 设备上下文、建链隔离和重连状态。下表保留原编号，便于对照讨论。文中行号均对应审查提交。

## 12 项问题与行为变化

| 排序 | 原编号 | 优先级 | 影响范围 | 主要发现 | 建议 |
| --- | --- | --- | --- | --- | --- |
| 1 | #1 | P0 | URMA Provider 内存释放 | 反注册失败后仍会释放段内存，设备可能继续访问失效映射 | 保留失败的 slice 和 backing memory，清理完成后再释放 |
| 2 | #4 | P0 | URMA Provider 退组 | 退出顺序决定是否等待排空，丢失 ACK 后重试受阻，销毁首个失败会跳过其余 Entry | 补齐排空确认与重试机制，逐个清理 Entry |
| 3 | #2 | P1 | URMA Provider 和 Proxy 建链 | 同卡一个异常 peer 可使健康 peer 建链失败，未准备的目标也可能误报成功 | 独立部署按目标 rank 判定建链结果 |
| 4 | #3 | P1 | URMA Proxy 跨线程调用 | 部分回调和销毁入口缺少 ACL Context 切换与 HCOMM 设备刷新 | 恢复跨线程设备上下文保护 |
| 5 | #6 | P1 | URMA Proxy 导入和重连 | 重复导入可能沿用旧 endpoint，批量选卡失败可能留下部分缓存 | 校验新旧 endpoint，整批选卡成功后统一提交 |
| 6 | #5 | P2 | Provider 互联 | 两侧可见 0 卡不兼容时，即使其他卡可用也会建链失败 | 明确部署约束，再决定是否支持其他主动卡 |
| 7 | #7 | P2 | RDMA 和 URMA Proxy | 直接调用 `UnmapRank` 时，transport 清理失败会提前返回并保留映射 | 保留 URMA 安全保护，单独验证 RDMA 兼容性 |
| 8 | #8 | P3 | A5 本机 Proxy | 开启本机 URMA 时会建链，本机可达性仍按 HOST_SHM 上报 | 验证 SHM 可用但 URMA 建链失败时的 Join 和状态查询 |
| 9 | #9 | P3 | URMA Provider 多卡注册 | `QueryHasRegistered` 仅查询首卡，无法表明所有卡均注册成功 | 区分主动卡可用、全卡注册完成和残留注册 |
| 10 | #12 | P3 | 融合部署非标组合 | `IN_PROCESS + HOST_SHM + RDMA/URMA` 改按部署模式选择路径 | 回归历史配置，覆盖单 rank 和多 rank |
| 11 | #10 | 预期变更 | 独立 URMA 控制面 | 注册时机、链路状态来源和断连检测随独立 TCP 控制面移除而变化 | 保留架构调整，验证断连、重连与清理 |
| 12 | #11 | 正向改进 | Proxy 导入校验 | 扩大 Provider 窗口校验范围，同机更换 Provider 时先拆除旧映射 | 保留并回归非法地址和同机切换 |

## 合入前处理顺序

按代码依赖建议先处理 **#1 → #4**，再处理 **#3 → #2 → #6**。其余项目按上表确认设计约束和回归范围。

### P0 · #1 反注册失败仍释放内存

`SmemBmEntry::Uninitialize` 忽略 `hybm_free_local_memory` 的返回值，清空 slice 后继续调用 `hybm_unreserve_mem_space`。独立 URMA Provider 已改用 `transportManager_`，原先的 `providerServer_->CleanupComplete()` 无法保护这条路径。`ReleaseResources` 中的关闭失败保护执行得更晚。

- [ ] 反注册失败时保留相应 slice、entity 和底层映射，避免提前调用 `munmap`。
- [ ] 覆盖多卡部分注册成功、回滚失败的初始化路径。即使上层没拿到 slice，也应保留仍被设备使用的内存。
- [ ] 注入 HCOMM 反注册和 HAL 解除映射失败，检查重试仅处理未释放的资源。

定位文件为 `smem_bm_entry.cpp:225–281`、`hybm_entity_default.cpp:230–257, 406–414, 2184–2195`、`hybm_conn_based_segment.cpp:523–578`、`multi_device_transport_manager.cpp:269–303`。

### P0 · #4 退组确认取决于退出顺序

两 rank 隔离测试中，以下四种场景均未收到对端的 REMOVE 成功 ACK。

| 事件顺序 | Provider 立即收到成功 | 待确认 peer 数 |
| --- | --- | --- |
| Provider 先退组，Proxy 随后断连 | 否 | 1 |
| Proxy 先断连，Provider 随后退组 | 是 | 0 |
| Provider 先退组，Proxy 随后退组 | 否 | 1 |
| Proxy 先退组，Provider 随后退组 | 是 | 0 |

`ResetRankState` 清除链路状态后，后退组的 Provider 可能收集不到仍需确认的 peer。Proxy 主动退出时，Store 退组成功后才执行本地 `hybm_remove_all_imported`，两者之间存在清理窗口。

**不能把 Store 断连或 REMOVE 发送失败当作数据面已排空。** 原有测试 `FailedRemoveSendDoesNotAcknowledgeDrain` 和 `ProviderLeaveRequiresDrainEvenOnPeerCheckoutOrLinkBroken` 已明确这一约束。

- [ ] 单独跟踪已获得内存访问权限、尚未确认排空的 peer，覆盖上述四种顺序。
- [ ] 超时后允许重新发起 REMOVE，校验请求和实例，避免旧 ACK 确认新实例。保留无法确认时拒绝释放的保护。
- [ ] `Destroy` 遍历所有 Entry，释放成功项，保留失败项及其依赖的 Store 和 Runtime。
- [ ] 验证新旧 Store 混用。旧版解码器会将带 `drain` 的请求按普通 Leave 接收。若支持混用，应显式确认排空能力。
- [ ] 同步 C 和 Python 的退出与销毁文档，明确 Store 断连时的返回值、资源保留和重试方式。

定位文件为 `smem_group_manager_server.cpp:377–473, 918–934, 1054–1072, 1128–1157`、`smem_bm_entry.cpp:350–400`、`smem_bm_entry_manager.cpp:494–526`、`smem_message_packer.cpp:420–443`。

### P1 · #3 Proxy 跨线程设备上下文

Provider 由多卡管理器切换 ACL Context 并刷新 HCOMM。Proxy 直接使用单卡管理器，打开设备时已有刷新，导入和拷贝入口也会设置设备，但建链、移除、查询和销毁缺少同等保护。

- [ ] 从未绑定设备的线程和已绑定其他设备的线程调用 Connect、Remove、Query、Close，验证资源所属设备和调用方上下文恢复。
- [ ] 在 A5 上覆盖 ConfigStore 回调与业务线程切换。

定位文件为 `compose_transport_manager.cpp:154–160`、`multi_device_transport_manager.cpp:29–59`、`device_urma_transport_manager.cpp:861–874`。

### P1 · #2 同卡异常 peer 影响目标 rank

原独立路径使用 `WaitRankReady(rank)`。当前 `ConnectRank` 校验目标范围后轮询同一管理器中所有已准备通道。隔离测试中，加入失败通道后健康目标返回 `BM_NOT_CONNECTED`。删除失败目标后再连接该未准备目标，其他通道正常时返回了 `BM_OK`。

- [ ] 独立部署先检查目标 rank 和通道是否存在，按目标全部有效通道判定结果。可继续轮询其他通道以推进握手。
- [ ] 分别覆盖目标缺失、其他 peer 失败、其他 peer 超时及重试，保留融合部署原有统一轮询测试。

定位文件为 `device_urma_transport_manager.cpp:2079–2101`、`hcomm_api_wrapper.cpp:367–439`、`device_urma_transport_manager_test.cpp:1713–1759`。

### P1 · #6 重连复用旧通道与批量导入半提交

`Prepare` 检测到 endpoint 改变会拒绝热替换。已有通道时，`UpdateRankOptions` 可能直接更新内存 Key，跳过 endpoint 比较。批量导入中，前面选卡成功的 rank 会提前写入 `selectedCards_` 和 `importedRanks_`。

- [ ] 同 rank 重启且 endpoint 变化时，先安全清理旧连接。清理失败时阻止继续复用旧通道。
- [ ] 让最后一个 rank 选卡失败，检查两个缓存均与导入前一致。
- [ ] 正常 SMEM 组网已有 `ShouldLink` 过滤 Proxy 对。另行验证 HYBM 直接导入非 Provider 的行为。

定位文件为 `hybm_entity_default.cpp:951–967, 1779–1787`、`compose_transport_manager.cpp:417–435`、`device_urma_transport_manager.cpp:1988–2015, 2230–2287`、`smem_reconnect_manager.cpp:40–55`。

## 验证范围

已检查 PR 差异和相关调用链，`git diff --check` 通过。使用抽取的原函数和模拟依赖验证了释放调用顺序、跨 peer 建链结果、退组顺序、endpoint 更新及新旧 Leave 消息解码。隔离测试未模拟真实设备访问，也未验证实际发生内存失效访问。仓库完整 UT 和 A5 真机 ST 尚未执行。上方复选框为待完成的修复与验收项。
