# PR #1949 逐文件审查表

[GitCode 差异](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949/diffs) · [原讲义](../2026-12-24/pr1949-code-walkthrough.md) · [12 月 27 日问题清单](../2026-12-27/pr1949-issue-checklist.md) · [故障场景](../2026-12-27/pr1949-urma-fault-scenarios.md)

**本轮已初审 1 个文件，62 个待逐项核对。** 下一份是 02 号 [hybm_conn_based_segment.h](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/mm/hybm_conn_based_segment.h)。下表记录审查建议，未标记为已修复。此前讨论过的文件也要按本轮标准核对。

**判断标准**　先找 master 对应的实现。能直接复用就沿用。重构删掉的必要保护要补回。两边本来就有的同一问题另记，只有能说明本次改动让哪条原有路径失效，才列为本次修复项。

## 01 · hybm_conn_based_segment.cpp

[当前文件](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/mm/hybm_conn_based_segment.cpp) · [master 的 Segment](https://gitcode.com/Ascend/memfabric_hybrid/blob/82715849c712454b161a0ea2077af20394d3f33e/src/hybm/csrc/mm/hybm_conn_based_segment.cpp) · [master 的 Provider](https://gitcode.com/Ascend/memfabric_hybrid/blob/82715849c712454b161a0ea2077af20394d3f33e/src/hybm/csrc/mm/hybm_conn_based_provider.cpp)

当前文件增加 637 行、删除 93 行。新增行中有 578 行集中在第 816 行以后的 Provider 相关实现。旧 Provider 文件同时删除了 861 行。比较时先把两个旧文件合起来看，再区分搬迁和行为变化。

| 代码位置 | master 怎么做 | 当前变化与影响 | 审查建议 |
| --- | --- | --- | --- |
| [AllocLocalMemory](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L214) | Provider 和普通段分别创建切片 | 合并了容量判断、切片创建和计数。上层取得切片后才注册 MR | 可恢复原分支。先核对零长度和容量边界 |
| [Export](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L294) | 调用 GetProviderMemfdFd() | 将同一条件表达式展开 | 可恢复原写法，需与头文件一起看 |
| [Import](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L350)、[ImportHostProvider](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1074) | Provider 用 ImportProviderPools 保存对端池，Proxy 单独处理 | 共用导入循环。URMA Provider 需要将对端池标为 ProviderPool，否则 [Entity](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/entity/hybm_entity_default.cpp#L1698) 会跳过池 Key | 保留标记。可评估沿用原来两条导入路径，只在有效条目上补标记 |
| [FreeMemory](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L509) | 清理映射、fd 和地址 | [5967b8ae](https://gitcode.com/nbbb24/memfabric_hybrid/commit/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4) 已移除额外加锁和批量重置，仍有指针清零顺序差异 | 不再加状态。对照 master 的清理条件即可 |
| [RegisterMemory / ReleaseSliceMemory](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L738) | 用户注册不增加 allocatedSize_，释放也不扣减 | 新逻辑对所有 Provider 切片扣减。外部注册的切片也会被扣 | **优先核对**。区分池分配失败回滚与外部注册释放，避免误扣 |
| [文件打开和身份校验](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L849)、[建池](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1350) | 独立段管理池文件、重试和映射 | 共用 [HostShmPool](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/common/hybm_host_shm_util.cpp#L151)。具名文件仍须判断文件就绪，重用映射前核对设备号和 inode | 保留公共工具和已有差异，避免更改重试和映射策略 |
| [TryLocalUrmaBatch](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L948)、[地址分类](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1236) | 实现在旧 Provider 文件中 | 搬入 Segment，地址分类沿用 master 的起点判断 | 不在本次扩大地址校验范围 |

**计数对照**　使用两个版本的 ReleaseSliceMemory 函数做隔离测试，模拟内存段与地址管理依赖。初始计数为 64，下面两项独立运行，数字使用同一容量单位。

| 释放对象 | master 释放后 | PR 释放后 | 说明 |
| --- | ---: | ---: | --- |
| 池切片 64 | 64 | 0 | 需核对 [MR 注册失败](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/entity/hybm_entity_default.cpp#L305) 后是否在同一段重试分配 |
| 用户注册切片 16，池仍在 | 64 | 48 | 用户注册未增加池计数，释放时却减少 16 |

以上只验证了计数分支。真实设备上的分配、重试和传输仍需单独验证。

## 全部文件 · 按阅读顺序

按 `master 82715849` 与 `refac 5967b8ae` 的共同祖先 `207e0749` 统计 PR 差异。共 63 个文件，新增 4 个、修改 49 个、删除 10 个。合计 +4369 / −4194 行。删除项链接到 master，其余链接到 PR 固定提交。表中的核对点是阅读任务。

### 内存段和共享池（7）

| 序号 | 文件 | 变化 | 增 / 删 | 本轮状态 | 对照 master 的核对点 |
| ---: | --- | --- | ---: | --- | --- |
| 01 | [`hybm_conn_based_segment.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/mm/hybm_conn_based_segment.cpp) | 修改 | +637 / −93 | 已初审 | 保留 ProviderPool 标记，核对释放外部注册内存时的计数。见上表 |
| 02 | [`hybm_conn_based_segment.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/mm/hybm_conn_based_segment.h) | 修改 | +14 / −14 | 待审 | 核对 ProviderShmFile 的 fd 归属、ReadMetadata 和新增的 rank 查询接口 |
| 03 | [`hybm_conn_based_provider.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/82715849c712454b161a0ea2077af20394d3f33e/src/hybm/csrc/mm/hybm_conn_based_provider.cpp) | 删除 | +0 / −861 | 待审 | 按函数追踪建池、映射、重启校验、地址分类分别移到了哪里 |
| 04 | [`hybm_host_shm_util.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/common/hybm_host_shm_util.h) | 修改 | +13 / −0 | 待审 | 区分通用文件操作与各内存段决定的策略，核对参数默认值 |
| 05 | [`hybm_host_shm_util.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/common/hybm_host_shm_util.cpp) | 修改 | +170 / −0 | 待审 | 对照 master 两份建池代码，检查锁、失败清理、NUMA 策略和 memfd 回退 |
| 06 | [`hybm_host_shm_segment.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/mm/hybm_host_shm_segment.h) | 修改 | +0 / −2 | 待审 | 两个旧 memfd 接口删除后，哪些调用改由 HostShmPool 承担 |
| 07 | [`hybm_host_shm_segment.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/mm/hybm_host_shm_segment.cpp) | 修改 | +17 / −143 | 待审 | 检查融合部署的文件命名、fallocate 和 OFFLOAD 普通页回退是否保留 |

### 实体与拷贝（4）

| 序号 | 文件 | 变化 | 增 / 删 | 本轮状态 | 对照 master 的核对点 |
| ---: | --- | --- | ---: | --- | --- |
| 08 | [`hybm_entity_default.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/entity/hybm_entity_default.h) | 修改 | +9 / −29 | 待审 | 核对移除 providerPeerClient_ 后保留哪些 RDMA 专用成员 |
| 09 | [`hybm_entity_default.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/entity/hybm_entity_default.cpp) | 修改 | +264 / −471 | 待审 | 串起分配、注册、导入 Key 和释放，检查注销失败时底层池能否保留 |
| 10 | [`hybm_data_op_device_urma.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp) | 修改 | +23 / −25 | 待审 | 对照 CopyWithSwap 和 G2G 批量回退，检查融合路径是否也改变 |
| 11 | [`hybm_define.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/common/hybm_define.h) | 修改 | +1 / −0 | 待审 | 核对卡表魔数及其与普通单卡描述的区别 |

### Transport 公共接口与 Compose（7）

| 序号 | 文件 | 变化 | 增 / 删 | 本轮状态 | 对照 master 的核对点 |
| ---: | --- | --- | ---: | --- | --- |
| 12 | [`hybm_transport_common.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/transport/common/hybm_transport_common.h) | 修改 | +3 / −0 | 待审 | 分清 deviceId、phyDevId、standalone、allVisibleDevices 的写入方和读取方 |
| 13 | [`hybm_transport_manager.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/transport/protocol/hybm_transport_manager.h) | 修改 | +27 / −0 | 待审 | 逐个核对新增虚函数的调用方及其他协议的默认行为 |
| 14 | [`hybm_transport_manager.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/transport/protocol/hybm_transport_manager.cpp) | 修改 | +9 / −0 | 待审 | 检查显式设备地址为零时是否仍分派给原注册接口 |
| 15 | [`compose_transport_manager.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h) | 修改 | +7 / −0 | 待审 | 区分选卡缓存和 MR 表，检查同一 rank 重入时的缓存生命周期 |
| 16 | [`compose_transport_manager.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp) | 修改 | +88 / −10 | 待审 | 追踪选端点、选 Key、移除、重试，核对失败后是否残留旧选择 |
| 17 | [`device_kernel_helper.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/transport/common/device_kernel_helper.h) | 修改 | +5 / −1 | 待审 | 检查新增的可选用户设备号输出是否影响原调用 |
| 18 | [`provider_device_context.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/transport/common/provider_device_context.h) | 修改 | +0 / −38 | 待审 | 旧 URMA 上下文保护被移除后，谁负责切换和恢复设备 |

### 选卡与多卡管理（4）

| 序号 | 文件 | 变化 | 增 / 删 | 本轮状态 | 对照 master 的核对点 |
| ---: | --- | --- | ---: | --- | --- |
| 19 | [`urma_card_selector.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/transport/common/urma_card_selector.h) | 新增 | +37 / −0 | 待审 | 分清本端 Card 和对端 CardSelection 的索引含义 |
| 20 | [`urma_card_selector.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/transport/common/urma_card_selector.cpp) | 新增 | +197 / −0 | 待审 | 手算 Proxy 同号优先、无同号回退，以及两个 Provider 的可见 0 卡不可达场景 |
| 21 | [`multi_device_transport_manager.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.h) | 新增 | +92 / −0 | 待审 | 对照 cards_、registrations_、routes_ 各自管理的资源 |
| 22 | [`multi_device_transport_manager.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp) | 新增 | +666 / −0 | 待审 | 逐卡检查打开、注册回滚、路由迁移、批量同步和关闭失败重试 |

### 单卡 URMA 与拓扑（4）

| 序号 | 文件 | 变化 | 增 / 删 | 本轮状态 | 对照 master 的核对点 |
| ---: | --- | --- | ---: | --- | --- |
| 23 | [`device_urma_transport_manager.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h) | 修改 | +7 / −12 | 待审 | 逐项核对被移除的设备选择、注册和等待接口由哪里接手 |
| 24 | [`device_urma_transport_manager.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp) | 修改 | +73 / −124 | 待审 | 检查 passive_、通道角色、Prepare 回滚、ConnectRank 等待范围和退出排空 |
| 25 | [`urma_topo_manager.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.h) | 修改 | +1 / −1 | 待审 | 核对 GetLocalId 声明增加 const 的使用场景 |
| 26 | [`urma_topo_manager.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.cpp) | 修改 | +1 / −1 | 待审 | 对照 GetLocalId 定义，确认是否仅签名发生变化 |

### 删除的 URMA 专用实现（8）

| 序号 | 文件 | 变化 | 增 / 删 | 本轮状态 | 对照 master 的核对点 |
| ---: | --- | --- | ---: | --- | --- |
| 27 | [`urma_provider_control_server.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/82715849c712454b161a0ea2077af20394d3f33e/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h) | 删除 | +0 / −111 | 待审 | 对照旧服务接口，确认建链、池迁移和清理职责各有去处 |
| 28 | [`urma_provider_control_server.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/82715849c712454b161a0ea2077af20394d3f33e/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp) | 删除 | +0 / −639 | 待审 | 追踪旧选卡、握手、在途 IO 排空和关闭失败保护 |
| 29 | [`urma_provider_device.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/82715849c712454b161a0ea2077af20394d3f33e/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h) | 删除 | +0 / −64 | 待审 | 核对旧设备对象持有的上下文、映射和注册资源 |
| 30 | [`urma_provider_device.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/82715849c712454b161a0ea2077af20394d3f33e/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp) | 删除 | +0 / −121 | 待审 | 对照多卡管理器，确认设备初始化失败时已获取的资源如何释放 |
| 31 | [`urma_provider_protocol.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/82715849c712454b161a0ea2077af20394d3f33e/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.h) | 删除 | +0 / −34 | 待审 | 列出 HELLO、OFFER、READY、ACK、DRAIN、QUIESCED 的替代流程 |
| 32 | [`urma_provider_protocol.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/82715849c712454b161a0ea2077af20394d3f33e/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp) | 删除 | +0 / −147 | 待审 | 检查旧协议编码的端点、池 Key 和端口在新路径中从何取得 |
| 33 | [`urma_proxy_transport_manager.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/82715849c712454b161a0ea2077af20394d3f33e/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.h) | 删除 | +0 / −89 | 待审 | 对照旧 Proxy 的接口，区分单卡管理器和 Compose 的职责 |
| 34 | [`urma_proxy_transport_manager.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/82715849c712454b161a0ea2077af20394d3f33e/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp) | 删除 | +0 / −523 | 待审 | 检查旧 Proxy 的设备切换、连接等待、断链和重连行为 |

### SMEM 入口与生命周期（5）

| 序号 | 文件 | 变化 | 增 / 删 | 本轮状态 | 对照 master 的核对点 |
| ---: | --- | --- | ---: | --- | --- |
| 35 | [`smem_bm_entry.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/smem/csrc/smem_bm/smem_bm_entry.h) | 修改 | +3 / −1 | 待审 | 检查 joined_、removalPending_ 的含义及更新入口 |
| 36 | [`smem_bm_entry.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/smem/csrc/smem_bm/smem_bm_entry.cpp) | 修改 | +26 / −13 | 待审 | 比较 Join 超时、显式 Leave、销毁时 Leave 和批量 REMOVE 的失败行为 |
| 37 | [`smem_bm_entry_manager.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/smem/csrc/smem_bm/smem_bm_entry_manager.h) | 修改 | +1 / −1 | 待审 | 检查 Destroy 返回值对调用者的约束 |
| 38 | [`smem_bm_entry_manager.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/smem/csrc/smem_bm/smem_bm_entry_manager.cpp) | 修改 | +4 / −3 | 待审 | 单个 Entry 销毁失败后，其他 Entry 是否仍能完成清理 |
| 39 | [`smem_bm.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/smem/csrc/smem_bm/smem_bm.cpp) | 修改 | +7 / −4 | 待审 | 对照单实例销毁和全局反初始化失败后的状态 |

### Config Store 退组确认（9）

| 序号 | 文件 | 变化 | 增 / 删 | 本轮状态 | 对照 master 的核对点 |
| ---: | --- | --- | ---: | --- | --- |
| 40 | [`smem_group_manager.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/smem/csrc/config_store/smem_group_manager.h) | 修改 | +1 / −1 | 待审 | 确认 Leave 的默认参数不改变未启用等待的调用者 |
| 41 | [`smem_message_packer.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/smem/csrc/config_store/tcp_store/smem_message_packer.h) | 修改 | +2 / −2 | 待审 | 核对 Leave 编解码签名和等待标记 |
| 42 | [`smem_message_packer.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp) | 修改 | +8 / −3 | 待审 | 比较普通 Leave、带 drain 标记的 Leave 和非法参数 |
| 43 | [`smem_tcp_config_store.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.h) | 修改 | +1 / −1 | 待审 | 检查 TCP 客户端覆盖签名与默认行为 |
| 44 | [`smem_tcp_config_store.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp) | 修改 | +2 / −2 | 待审 | 检查等待标记传递以及服务端超时如何返回调用方 |
| 45 | [`smem_tcp_config_store_server.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.h) | 修改 | +2 / −1 | 待审 | 核对延迟回复时使用静态 ReplyWithMessage 的原因 |
| 46 | [`smem_tcp_config_store_server.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp) | 修改 | +10 / −3 | 待审 | 跟踪 Checkout、ReplyAfterRemoval 和超时应答 |
| 47 | [`smem_group_manager_server.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h) | 修改 | +9 / −1 | 待审 | 对照 pendingLeaves_ 的 rank、peer、请求号、截止时间和回复回调 |
| 48 | [`smem_group_manager_server.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp) | 修改 | +94 / −5 | 待审 | 检查 ACK 匹配、发送失败、迟到 ACK、重试和同 rank 重入 |

### 构建配置（3）

| 序号 | 文件 | 变化 | 增 / 删 | 本轮状态 | 对照 master 的核对点 |
| ---: | --- | --- | ---: | --- | --- |
| 49 | [`BUILD.bazel`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/BUILD.bazel) | 修改 | +3 / −0 | 待审 | 核对 Bazel 是否包含新增目录下的源码和头文件 |
| 50 | [`CMakeLists.txt`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/src/hybm/csrc/CMakeLists.txt) | 修改 | +1 / −0 | 待审 | 核对 CMake 的多卡头文件搜索路径 |
| 51 | [`test/ut/CMakeLists.txt`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/test/ut/CMakeLists.txt) | 修改 | +1 / −0 | 待审 | 核对单测构建是否能找到移动后的多卡头文件 |

### 回归测试（12）

| 序号 | 文件 | 变化 | 增 / 删 | 本轮状态 | 对照 master 的核对点 |
| ---: | --- | --- | ---: | --- | --- |
| 52 | [`hybm_conn_based_segment_test.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp) | 修改 | +211 / −79 | 待审 | 对照两种池后端、映射失败和释放重试，检查是否覆盖外部注册内存的计数 |
| 53 | [`hybm_entity_default_test.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/test/ut/testcase/hybm/hybm_entity_default_test.cpp) | 修改 | +487 / −21 | 待审 | 核对 ProviderPool 的 Key 导入、注销失败保留和融合拷贝分组 |
| 54 | [`hybm_compose_data_op_test.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/test/ut/testcase/hybm/data_operator/hybm_compose_data_op_test.cpp) | 修改 | +9 / −3 | 待审 | 验证同机加速成功、失败、未接管三种结果不会重复提交 |
| 55 | [`hybm_data_op_device_urma_test.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/test/ut/testcase/hybm/data_operator/hybm_data_op_device_urma_test.cpp) | 修改 | +21 / −0 | 待审 | 检查未注册内存的 G2G 批量回退 |
| 56 | [`compose_transport_manager_test.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp) | 修改 | +564 / −6 | 待审 | 检查选卡一致性、重复注册、部分失败、0 卡和路由回滚 |
| 57 | [`device_urma_transport_manager_test.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp) | 修改 | +280 / −73 | 待审 | 检查端点匹配、被动卡、在途 IO 排空及单卡失败对其他 rank 的影响 |
| 58 | [`provider_urma_path_test.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/82715849c712454b161a0ea2077af20394d3f33e/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp) | 删除 | +0 / −411 | 待审 | 逐项核对旧专用测试的有效断言是否迁入新用例 |
| 59 | [`smem_bm_entry_test.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/test/ut/testcase/smem/smem_bm_entry_test.cpp) | 修改 | +48 / −1 | 待审 | 检查哪些角色等待移除确认，未确认时是否保留内存 |
| 60 | [`smem_bm_test.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/test/ut/testcase/smem/smem_bm_test.cpp) | 修改 | +5 / −3 | 待审 | 核对 Device RDMA 和 Host RDMA 的 Provider G2G 限制 |
| 61 | [`test_group_command_async_dispatcher.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/test/ut/testcase/smem/store/test_group_command_async_dispatcher.cpp) | 修改 | +1 / −1 | 待审 | 检查模拟对象的 Leave 签名适配与批量 ACK 覆盖范围 |
| 62 | [`test_group_manager.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/test/ut/testcase/smem/store/test_group_manager.cpp) | 修改 | +196 / −0 | 待审 | 检查成功、超时、掉线、错误请求号和同 rank 重试 |
| 63 | [`test_message_packer.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/5967b8ae1b951654c6b40ff30ed1cf67a0411ce4/test/ut/testcase/smem/store/test_message_packer.cpp) | 修改 | +11 / −2 | 待审 | 核对普通和带等待标记的 Leave 消息往返及非法标记 |
