# PR #1949 问题清单｜独立部署 URMA 复用融合部署路径

[Ascend/memfabric_hybrid PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949/diffs) · 2026-12-27 · 比较基线 `207e0749` → 审查提交 `558577cb` · 另核对 `upstream/master 82715849`

**建议暂缓合入。** 优先保证 Provider 释放内存前，远端已停止访问，本地各卡也已完成反注册。随后处理 Proxy 设备上下文、建链隔离和重连状态。下表保留原编号，便于对照讨论。文中行号均对应审查提交。

## 14 项问题与行为变化

| 排序 | 原编号 | 优先级 | 影响范围 | 主要发现 | 建议 |
| --- | --- | --- | --- | --- | --- |
| 1 | #1 | P0 | URMA Provider 内存释放 | **已解决（本地）**。反注册失败且仍持有注册时，阻止释放 Provider 内存池 | 9 项隔离测试通过，修复尚未推送至 GitCode PR |
| 2 | #4 | P0 | URMA Provider 入组与退组 | Join 应答丢失或退出顺序变化可能跳过排空，REMOVE ACK 丢失后重试受阻，销毁失败还会跳过其余 Entry | 补齐入组结果确认和退组重试，逐个清理 Entry |
| 3 | #13 | P0 | 独立 URMA Provider 退出 | 分层协议覆盖后，实际使用 URMA 的 Provider 可能跳过排空确认 | 按最终生效的协议判断是否等待 REMOVE ACK |
| 4 | #3 | P1 | URMA Proxy 跨线程调用 | 部分回调和销毁入口缺少 ACL Context 切换与 HCOMM 设备刷新 | 恢复跨线程设备上下文保护 |
| 5 | #2 | P1 | URMA Provider 和 Proxy 建链 | 同卡一个异常 peer 可使健康 peer 建链失败，未准备的目标也可能误报成功 | 独立部署按目标 rank 判定建链结果 |
| 6 | #6 | P1 | URMA Proxy 导入和重连 | 重复导入可能沿用旧 endpoint，批量选卡失败可能留下部分缓存，迟到的 REMOVE 可能删除新实例 | 校验 endpoint 和实例，整批选卡成功后统一提交 |
| 7 | #14 | P1 | URMA Provider 多卡路由 | 换卡或回滚时清理失败，后续按当前路由移除可能漏掉残留资源 | 保留清理失败的卡与 rank 的对应关系，验证重试 |
| 8 | #8 | P1（待真机确认） | A5 同机 Proxy 与 Provider | SHM 映射前已选卡并准备通道，映射后双方又按不同依据上报状态 | 验证同机 URMA 异常对入组、重连和跨机通信的影响 |
| 9 | #5 | P2 | Provider 互联 | 两侧可见 0 卡不兼容时，即使其他卡可用也会建链失败 | 明确部署约束，再决定是否支持其他主动卡 |
| 10 | #7 | P2 | RDMA 和 URMA Proxy | 直接调用 `UnmapRank` 时，transport 清理失败会提前返回并保留映射 | 保留 URMA 安全保护，单独验证 RDMA 兼容性 |
| 11 | #9 | P3 | URMA Provider 多卡注册 | `QueryHasRegistered` 仅查询首卡，无法表明所有卡均注册成功 | 区分主动卡可用、全卡注册完成和残留注册 |
| 12 | #12 | P3 | 融合部署非标组合 | `IN_PROCESS + HOST_SHM + RDMA/URMA` 改按部署模式选择路径 | 回归历史配置，覆盖单 rank 和多 rank |
| 13 | #10 | 预期变更 | 独立 URMA 控制面 | 注册时机、链路状态来源和断连检测随独立 TCP 控制面移除而变化 | 保留架构调整，验证断连、重连与清理 |
| 14 | #11 | 正向改进 | Proxy 导入校验 | 扩大 Provider 窗口校验范围，同机更换 Provider 时先拆除旧映射 | 保留并回归非法地址和同机切换 |

## 合入前处理顺序

**#1 已在本地解决，待推送至 PR。** 后续按代码依赖建议先处理 **#4 → #13**，再处理 **#3 → #2 → #6 → #14 → #8**。其余项目按上表确认设计约束和回归范围。

### P0 · #1 反注册失败仍释放内存（已解决，待推送）

**本地修复**　`UnReserveMemorySpace()` 通过 `RetainsRegistration()` 检查 Provider 内存池的注册状态。仍有注册时先返回错误，阻止提前解除映射。销毁时 `ReleaseResources()` 调用 `CloseDevice()` 再次清理，成功后释放内存，失败则沿用 `RetainUnreleasedTransport()` 保留传输对象和底层内存。GitCode PR 的 `558577cb` 尚未包含此修复。

**原始问题**　`SmemBmEntry::Uninitialize` 忽略 `hybm_free_local_memory` 的返回值，清空 slice 后继续调用 `hybm_unreserve_mem_space`。独立 URMA Provider 已改用 `transportManager_`，原先的 `providerServer_->CleanupComplete()` 无法保护这条路径。`ReleaseResources` 中的关闭失败保护执行得更晚。

本地隔离测试共 9 项，修复前 5 项失败，修复后全部通过。设备和 HAL 接口使用模拟实现。

- [x] 反注册失败且关闭设备也失败时保留底层映射，关闭成功时再释放。
- [x] 多卡部分注册后回滚失败，即使上层未取得 slice，仍保护内存池。
- [x] 模拟第二张卡反注册失败和 HAL 解除映射失败，验证不会提前释放内存池。
- [ ] 真机验证重试只处理尚未释放的资源。

定位文件为 `smem_bm_entry.cpp:225–281`、`hybm_entity_default.cpp:230–257, 406–414, 2184–2195`、`hybm_conn_based_segment.cpp:523–578`、`multi_device_transport_manager.cpp:269–303`。

### P0 · #4 入组结果不明和退组顺序均可能影响排空确认

**仍待处理。** #1 已覆盖本地反注册失败。Proxy 先退组时，隔离测试确认 Provider 可能在 Proxy 开始本地清理前收到退组成功。此时反注册能否保证远端已下发的 IO 完成，仍待真机验证。REMOVE ACK 丢失后的重试和 `Destroy` 遇到失败后跳过其余 Entry 也尚未解决。

#### 退出顺序与 REMOVE ACK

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

#### 服务端已接受入组，客户端未收到 Join 应答

[服务端 CheckIn](https://gitcode.com/Ascend/memfabric_hybrid/blob/558577cb7d83a9e8a669eac01b7d6d98e79a0211/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L263) 已发布 rank 并安排双向 ADD，[成功应答](https://gitcode.com/Ascend/memfabric_hybrid/blob/558577cb7d83a9e8a669eac01b7d6d98e79a0211/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L1988) 在后。[客户端 Join](https://gitcode.com/Ascend/memfabric_hybrid/blob/558577cb7d83a9e8a669eac01b7d6d98e79a0211/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L312) 收到调用失败直接返回，仅在已收到应答后等待 PROMOTE 超时才执行补偿 Leave。

隔离测试模拟服务端 CheckIn 成功、客户端 Join 返回失败，并在收到 PROMOTE 前销毁 Entry。服务端链路为 EXCHANGING，客户端 `joined_=false`、`removalPending_=false`。[Uninitialize](https://gitcode.com/Ascend/memfabric_hybrid/blob/558577cb7d83a9e8a669eac01b7d6d98e79a0211/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L237) 发送 Leave 0 次，调用 unreserve 和 destroy 各 1 次。服务端仍有 2 个成员。master 的 Join 也有提前返回，但原 URMA Provider 在释放前还会停专属服务并检查清理完成。

- [ ] 分开验证服务端明确拒绝、请求未到达、服务端已接收但响应丢失、等待 PROMOTE 超时。对结果未知的请求，按实例确认后才能释放，避免误退同 rank 的其他实例。
- [ ] 将批量 REMOVE 部分失败纳入重试验收。[dispatcher](https://gitcode.com/Ascend/memfabric_hybrid/blob/558577cb7d83a9e8a669eac01b7d6d98e79a0211/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L260) 对同批目标使用同一结果。检查已完成的 peer 也收到失败结果时能否恢复。

### P0 · #13 分层协议覆盖后，独立 URMA Provider 可能跳过远端排空确认

[HYBM 协议解析](https://gitcode.com/Ascend/memfabric_hybrid/blob/558577cb7d83a9e8a669eac01b7d6d98e79a0211/src/hybm/csrc/entity/hybm_entity_default.cpp#L82) 将 `tagOpInfo` 的层掩码写入私有的 `options_`，[SMEM 保存配置](https://gitcode.com/Ascend/memfabric_hybrid/blob/558577cb7d83a9e8a669eac01b7d6d98e79a0211/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L218) 仍保留传入的掩码。[NeedsRemovalAck](https://gitcode.com/Ascend/memfabric_hybrid/blob/558577cb7d83a9e8a669eac01b7d6d98e79a0211/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L495) 按原掩码决定是否等 REMOVE ACK。分层覆盖本来就存在，PR 新增的退出判断使用了另一份配置。

| 传入的网络协议，均含 HOST_SHM | tagOpInfo | HYBM 选择 | 等待 REMOVE ACK |
| --- | --- | --- | --- |
| DEVICE_RDMA | `host_shm:device_urma` | 多卡 URMA Provider | 否 |
| DEVICE_URMA | `host_shm:device_urma` | 多卡 URMA Provider | 是 |

- [ ] 在配置生效处统一协议判断，或在入口拒绝不支持的冲突配置。能成功创建的独立 URMA Provider 均应等待排空。
- [ ] 覆盖显式 Leave、直接 Destroy、等待 PROMOTE 超时三条调用路径。验证反向覆盖不会给 RDMA 新增 URMA 退组条件。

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

### P1 · #6 重连时复用旧通道、批量导入半提交与实例识别

`Prepare` 检测到 endpoint 改变会拒绝热替换。已有通道时，`UpdateRankOptions` 可能直接更新内存 Key，跳过 endpoint 比较。批量导入中，前面选卡成功的 rank 会提前写入 `selectedCards_` 和 `importedRanks_`。

- [ ] 同 rank 重启且 endpoint 变化时，先安全清理旧连接。清理失败时阻止继续复用旧通道。
- [ ] 让最后一个 rank 选卡失败，检查两个缓存均与导入前一致。
- [ ] 正常 SMEM 组网已有 `ShouldLink` 过滤 Proxy 对。另行验证 HYBM 直接导入非 Provider 的行为。

定位文件为 `hybm_entity_default.cpp:951–967, 1779–1787`、`compose_transport_manager.cpp:417–435`、`device_urma_transport_manager.cpp:1988–2015, 2230–2287`、`smem_reconnect_manager.cpp:40–55`。

#### 旧 REMOVE 与新实例交错

[BM 删除回调](https://gitcode.com/Ascend/memfabric_hybrid/blob/558577cb7d83a9e8a669eac01b7d6d98e79a0211/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L982) 按 rank 删除，未比较实例描述。[ESTABLISH](https://gitcode.com/Ascend/memfabric_hybrid/blob/558577cb7d83a9e8a669eac01b7d6d98e79a0211/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1051) 已比较 baseInfo。隔离测试中，先写入新实例的 ADD 记录，再投递旧实例的 REMOVE。底层删除调用了 1 次，新记录被清除，后续新实例的 ESTABLISH 被过滤。该回调行为 master 已有，列为重连验收，未验证真实网络发生该顺序的概率。

- [ ] 对照旧 REMOVE、新 ADD、旧 ESTABLISH 的不同顺序，检查新实例保留及 ACK 归属。

### P1 · #14 换卡和回滚时清理失败，后续移除可能漏掉旧卡

[PrepareRanks](https://gitcode.com/Ascend/memfabric_hybrid/blob/558577cb7d83a9e8a669eac01b7d6d98e79a0211/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L444) 先改路由再清旧卡。旧卡移除失败只记录 WARN，更新仍返回成功。[回滚](https://gitcode.com/Ascend/memfabric_hybrid/blob/558577cb7d83a9e8a669eac01b7d6d98e79a0211/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L389) 清理失败只记录 ERROR，失败资源没有路由可供后续重试。[RemoveRanks](https://gitcode.com/Ascend/memfabric_hybrid/blob/558577cb7d83a9e8a669eac01b7d6d98e79a0211/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L462) 只查当前路由，无记录时跳过。

| 故障注入 | 第一次操作结果 | 后续 RemoveRanks | 故障卡清理总调用次数 |
| --- | --- | --- | --- |
| rank 从物理卡 4 迁至 3，卡 4 清理失败 | Update 返回 0 | 仅清理卡 3，返回 0 | 1 |
| 卡 3 准备成功，卡 4 准备失败，卡 3 回滚失败 | Prepare 返回 -1 | 无路由，返回 0 | 1 |

- [ ] 在旧卡成功清理前保留重试依据，验证换卡失败、部分准备失败及后续同 rank 重入。
- [ ] 故障解除后再次移除，确认旧卡也完成清理，再向上层返回成功。

问题 #6 涉及 Proxy 的导入缓存，本项涉及 Provider 的底层资源。隔离测试确认后续移除没有重试故障卡，未验证残留通道是否仍能传输。

### P1 · #8 A5 同机 URMA 依赖早于 SHM 映射（待真机确认）

master 独立部署会跳过已映射的同机 Provider 的 BM 建链。符合条件的本机批量拷贝由 Proxy 进程内的 `LocalCopyUrmaEngine` 加速，该引擎自行创建 Host 与 Device 两端的传输管理器。

[选卡和 Prepare](https://gitcode.com/Ascend/memfabric_hybrid/blob/558577cb7d83a9e8a669eac01b7d6d98e79a0211/src/hybm/csrc/entity/hybm_entity_default.cpp#L957) 发生在 [导入切片](https://gitcode.com/Ascend/memfabric_hybrid/blob/558577cb7d83a9e8a669eac01b7d6d98e79a0211/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L890) 之前。即使恢复 ConnectRank 的本地跳过条件，先前的选卡、通道创建和 [内存 Key 处理](https://gitcode.com/Ascend/memfabric_hybrid/blob/558577cb7d83a9e8a669eac01b7d6d98e79a0211/src/hybm/csrc/entity/hybm_entity_default.cpp#L1724) 仍可失败。

Provider 也会为 Proxy 建立反向路由。Proxy 的本地状态依据 SHM，Provider 依据通道，[组管理](https://gitcode.com/Ascend/memfabric_hybrid/blob/558577cb7d83a9e8a669eac01b7d6d98e79a0211/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L802) 对需建链的双方检查双向状态。

- [ ] 覆盖无兼容卡、创建通道失败、SHM 已映射但 URMA 未就绪、重连后双向状态，以及同机通道异常但同卡远端通道正常的混合场景。
- [ ] 比较 master 和 PR 同机单次及批量 D2H/H2D，保留 HAL 注册和进程内本地 URMA 加速。跨机、Provider 互联及融合部署应保持既有路径。

## 验证范围

已检查 PR 差异和相关调用链，`git diff --check` 通过。使用抽取的原函数和模拟依赖验证了释放调用顺序、跨 peer 建链结果、退组顺序、endpoint 更新及新旧 Leave 消息解码。

补充核对在 macOS 临时兼容环境中运行了 5 个隔离用例，分别复现协议覆盖、换卡清理失败、准备回滚失败、Join 应答丢失和旧 REMOVE 删除新实例。用例使用项目组管理和多卡路由代码，模拟设备、网络应答和内存释放。协议选择用例用观察对象代替真实设备打开。A5 同机路径另行核对了选卡、建链、地址分组和链路状态判断。

隔离测试仅验证了分支、返回值和调用顺序，未验证真实设备发生失效内存访问。仓库完整 UT、真实网络丢包测试和 A5 真机 ST 尚未执行。已勾选项表示完成了所述范围内的验证。
