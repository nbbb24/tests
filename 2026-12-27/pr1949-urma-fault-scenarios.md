# PR #1949 独立部署 URMA 故障测试

[PR 差异](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949/diffs) · [候选 cb9b8a6d](https://gitcode.com/Ascend/memfabric_hybrid/commit/cb9b8a6d4d732883f60b9b877740b5692d447427) · [master 82715849](https://gitcode.com/Ascend/memfabric_hybrid/commit/82715849c712454b161a0ea2077af20394d3f33e) · [历史问题清单](./pr1949-issue-checklist.md) · [下载执行记录表](./pr1949-urma-fault-results.csv)

**先测一笔已经下发的写 IO，目标 Provider 在同步前退组。** 重点看三件事。旧 IO 的结果能否核实，退组后新 IO 能否被拦住，同 rank 重新入组后旧 IO 会不会写到新内存池。下面是待执行计划，表中判据均为测试目标。没有填入真机通过结论。

首轮跑 **B00 → F01 → F02 → F03 → F04 → F05 → R01**。故障用例各自重新建组，只有明确要求原地重试的步骤保留现场。先在两机各有一张空闲卡的环境跑跨机，排除同机 SHM 绕过远端 URMA 的影响。

## 1. 测试环境与验数

| 代号 | 进程与配置 |
|---|---|
| P0 | 机器 A 的 Provider，rank 0。建议 localDRAMSize 和 maxDramSize 均为 512 MiB，HBM 池为 0。提供被读写的内存池。 |
| X1 | 机器 B 的 Proxy，rank 1。localDRAMSize、localHBMSize 均为 0，maxDramSize 与 P0 一致。使用本机 NPU 的业务缓冲区。 |
| X2 / P2 | 三 rank 测试时再加 rank 2。X2 为另一个 Proxy，P2 为另一个 Provider，按用例二选一。保证需要测远端的两端跨机。 |
| Store | 尽量用独立进程，故障注入期间保持运行。记录谁承载 Store，避免终止 P0 时同时终止 Store。 |

- 两版分别用同一套硬件、可见卡顺序、驱动、CANN、超时和数据尺寸。每次记录实际加载的库、版本、节点、物理卡和进程 PID。使用测试专用进程和内存池。跨机统一用同一个可达 Store 地址，固定 rank，worldSize 与用例匹配。
- BM 创建使用 `SMEM_BM_DEPLOYMENT_MODE_STANDALONE`、`SMEMB_DATA_OP_DEVICE_URMA`、空 `tagOpInfo`，除非用例另有说明。各进程并行入组，确认双向链路成功并预热一次。每次入组后重新用 `smem_bm_ptr_by_mem_type(handle, SMEM_MEM_TYPE_HOST, 0)` 获取 P0 的地址。
- X1 写 P0 用 `SMEMB_COPY_L2GH`，读 P0 用 `SMEMB_COPY_GH2L`。先用单笔 `smem_bm_copy` 验通，再用 `smem_bm_copy_batch`，stream 为空、flags 为 0。远端批量走已注册的本地缓冲区，确认对应 rank 出现在 `batchRanks`。建议先测 4 KiB 单笔、16 × 1 MiB 批量，再按设备容量加压。
- 每笔使用独立槽位，头尾各放 64 B 保护区，初始填 0xA5。载荷写入轮次、发起 rank、序号和块号，并用这些字段生成可复算的逐字节图案。不同 Proxy 使用不重叠区间。先留存每个块的期望值，再提交 IO。读验证完整目标缓冲区，写由 P0 在池仍合法时检查，也可由仍在组内的独立读端交叉验证。禁止在销毁后解引用旧地址。
- **成功必须验数。** 整批成功就逐块比对并检查保护区。断进程、失联、同步异常时允许返回明确错误，失败批次可能已部分写入，要逐块记录旧值、新值和混合值。无证据时标为“结果未知”。不得越界、污染其他 rank 或新实例。超时后仍可能有设备访问时，保留缓冲区，停止复用并采集现场。
- 只在独立测试环境执行进程终止、断连和注入。记录每个操作的开始、返回、耗时、返回码。使用独立于 BM 和 Store 的控制通道传递测试事件。跨机按事件序号对齐，单机用单调时钟计时。若接口不支持同一 handle 上并发 Leave 和拷贝，改用内部测试桩交错触发，并标为内部压力用例。

### 预热参考

已安装相应版本和算子后，可用下列命令验证空闲双卡的基础环境。按实际卡号调整。跨机故障需使用能控制各 rank 生命周期的 BM 测试程序。mfcli 的带宽结果不能证明命中了 IO 与退组重叠的窗口。

```bash
mfcli kernel info
mfcli benchmark bm --protocol device_urma --deployment-mode standalone \
  --device 0-1 --direction all --block-size 256B:64M --warmup-count 5 --copy-count 5
```

参考已有 [A5 基线](../2026-12-24/a5-pr1949-benchmark.md) 和 [A2 基线](../2026-12-25/a2-pr1949-benchmark.md)。如果 A5 缺预留大页，单独记录 `MF_HOST_SHM_USE_MEMFD=0` 命名共享文件对照组，避免混淆两种配置。

## 2. 如何命中“已下发、未同步”

**原版压力测法**　X1 循环发带序号的批量 IO。独立控制进程收到第 N 批开始事件就让 P0 调用 `smem_bm_leave(handle, 0)`，X1 的业务线程继续运行。用多轮不同延迟覆盖提交前、提交后、同步后三个时机。只有观测到目标 IO 已提交且排空开始时仍有 pending，才计入命中。单靠 sleep、API 进入时间或“大包应该很慢”只能算压力测试。

**精确测法**　使用带符号的测试构建，按以下事件在测试副本设置一次性闸门，或用支持 non-stop 的调试器只暂停业务线程。保持 Store、回调和设备运行时线程工作。不要暂停整个进程。下列事件名是测试记录标签，产品默认不会全部打印。

| 事件 | 在何处观察或暂停 |
|---|---|
| S 已提交 | X1 的 [BatchDataCopyMultiRank](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L760) 中，`TransferRemoteBatchAsync` 成功且 `batchRanks` 含 P0，在第 777 行 `SynchronizeRanks` **调用前**停一次。选择纯远端批次。同步回收前检查目标 pending > 0。 |
| D 开始排空 | X1 收到 REMOVE，进入 [RemoveRanks](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2212)，在 `BeginRankDrain(0)` 完成后、等待 `IsRankDrained(0)` 时记录。确认此刻仍有 pending，立即让回调线程继续。 |
| C 同步完成 | 放行 X1 业务线程，记录同步返回码、目标 pending 归零和完整拷贝返回码。参考 [同步及计数回收](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3295)。 |
| A 对端清理确认 | 记录 X1 的 REMOVE 回调返回值和 Store 收到的 ACK，核对目标、发送者、请求 ID 及结果。Provider 的 Leave 请求 ID 与 Store 发出的 REMOVE 请求 ID 分开记录。 |
| L / U 退组与释放 | L 记录 P0 的 Leave 结果。U 分别记录内存反注册、解除映射的时刻和结果。显式 Leave 与后续释放分开观测。 |

以 [F01](#f01) 为例。在 X1 预热后，让测试程序等待一条带外指令再发目标批次。对允许调试的 X1 测试进程，先启动 GDB，设置 non-stop 再 attach。把下面的 12345 换成实际测试 PID。若一个进程有多个业务线程，预热后只让指定线程提交目标批次。

```gdb
set non-stop on
set breakpoint pending on
attach 12345
tbreak hybm_data_op_device_urma.cpp:777
continue -a
```

控制端通知 X1 发起目标批次。命中断点后用 `info threads` 确认停住的是业务线程，必要时用 `thread <编号>` 切到它。执行 `print submitRet`、`print batchRanks` 核实目标。另一个终端让 P0 退组，观察 D 后在 GDB 中执行 `continue` 放行业务线程。行号对应候选提交，其他版本请重新定位。若不支持 non-stop，使用测试桩。等待闸门时不要持有传输锁或 pending 锁。要求同时命中 S 和 D 的用例缺少其中之一时标“未命中”并记录实际传输路径。S 证明软件尚未完成同步，设备可能已经完成 DMA。要断言设备仍在写入，需再取设备任务或 notify 的时间证据。单笔路径可从实际 launch 成功到同步之间另行观测。Device URMA 的 [DataCopyAsync / Wait](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L498) 不能用作这个闸门。

<a id="f01"></a>
### F01 逐步执行示例

1. P0 与 X1 入组。写一批再读回，确认位置和图案。换用未写过的目标槽。
2. X1 发起一批写，在 S 停下。控制进程通知 P0 主线程调用 Leave。P0 此时保留池和进程，不调用 Destroy。
3. 观察 X1 到 D。**保持 S 未放行**，核对 Store 尚未收到成功 ACK，P0 没有成功退组或释放池。若 D 未到，先检查回调线程、锁和注入位置，不能直接判为排空成功。
4. 放开 S。检查 C 的同步结果和目标 pending。X1 移除成功后 Store 才能接受对应 A，P0 才能成功返回 L。线程调度可能使业务 API 的返回日志晚于 A，应以实际完成事件和计数为准。
5. P0 在池仍合法且访问已结束时验数，再按正常顺序销毁。X1 在确认已移除后重新查询 P0 映射，用测试桩检查旧请求是否被拒绝，不直接访问失效指针。
6. 使用新实例重新入组，重新取地址，执行 R01。新旧地址的数值可以相同，依靠轮次和数据图案区分实例。

## 3. 故障场景矩阵

优先级 P0 先跑，P1 扩展覆盖。表内“两机”默认 P0 与 X1 跨机，“双卡”要求 Provider 至少有两张可见卡或两张模拟卡。进程类只在隔离环境终止指定业务子进程，禁止影响公共 Store。“注入”需要测试桩或 mock。下方脚本仅作基线和已有 UT 入口，故障按步骤触发。


### 基线与正常退组交错

| 编号 | 场景 | 拓扑与方式 | 触发步骤 | 通过标准与观察点 |
|---|---|---|---|---|
| B00 · P0 | 无故障基线 | 两机 · 原版 | X1 对 P0 单笔、批量各写入并读回，随后空闲退组。交换退出顺序再跑。 | 每笔成功，数据和保护区正确。记录真实路径、延迟、正常退出和重入耗时。 |
| F01 · P0 | 写已提交，P0 先退 | 两机 · 闸门 | 按上文六步执行。X1 到 S，P0 Leave，X1 到 D 后放行。 | 正常窗口内旧写完成且验数正确。D 时 pending 非零不得成功确认。归零且 REMOVE 成功后才能成功退组。 |
| F02 · P0 | 读已提交，P0 先退 | 两机 · 闸门 | P0 预置固定图案。X1 发 GH2L，S 后让 P0 Leave。到 D 后放行并取回 X1 的目标数据。 | 正常退组时读到完整旧图案，保护区不变。比较读写方向的 A、L 顺序。 |
| F03 · P0 | 排空时继续发新 IO | 两机 · 闸门 | X1 第一笔到 S，P0 Leave。观察 D 后，另一业务线程使用独立缓冲区向 P0 再发一笔，记录是否进入设备提交。闸门由独立控制线程及时放开。 | 旧 IO 可完成。在 D 到移除完成之间不得对该 rank 下发新任务。新请求可被上层串行化或拒绝，记录实际返回点。 |
| F04 · P0 | X1 先退，P0 立即跟退 | 两机 · 闸门 | X1 有 pending 时发起 X1 Leave。测试桩停在 Store 退组成功后、本地 remove_all_imported 前，随后 P0 Leave。记录 P0 的待确认集合和返回时刻，放行两处。先释放 X1 清理闸门，再放行业务线程。 | 检查 P0 是否在 X1 清理前返回成功。单独记录提前返回与实际释放。若无法证明安全，保留池并标待核实。不能仅凭 Store 成功判已排空。 |
| F05 · P0 | 两端几乎同时退组 | 两机 · 闸门 | S 后分别让 P0 领先、X1 领先、双方同时调用 Leave。每种顺序独立跑，记录 Store 实际先处理哪一方。 | 双方均有明确结果，无互等失控或重复回收。遇到无法确认的访问，记录超时和资源保留。对照 F04。 |
| F06 · P0 | 一个 Proxy 有 IO，另一个空闲 | 三进程 · 闸门 | P0 同时连接 X1、X2。仅 X1 在 S 停住，P0 Leave。让 X2 先完成 REMOVE，再放 X1。交换两者。 | 单个成功 ACK 不能代替全部对端确认。两者均成功清理后才允许 P0 正常退出。 |
| F07 · P1 | 同批访问两个 Provider | 三进程 · 闸门 | X1 同批向 P0、P2 的不同区域写入，确认两者均在 batchRanks。S 后仅 P0 Leave，放行后再单独向 P2 连续发 32 笔。 | 记录整批结果和每个块的内容。P2 的新请求应可继续且验数正确。单批失败与持续影响 P2 分开判。 |
| F08 · P1 | Provider 之间有 G2G 时对端退组 | 两机 · 闸门 | 用两个 Provider，先验通同步 G2G 单笔和批量推送。P2 向 P0 推送时让 P0 退出，再反向跑。未走批量 S 时在实际提交路径取证。 | 成功写入逐块一致，未完成访问受保护。单笔拉取与批量拉取先各跑无故障基线，入口拒绝的组合不计为在途用例。 |

### 异常退出、断连与超时

| 编号 | 场景 | 拓扑与方式 | 触发步骤 | 通过标准与观察点 |
|---|---|---|---|---|
| E01 · P0 | 目标 Provider 突然退出 | 两机 · 进程 | X1 持续写，确认 S 后只终止测试 P0 进程，独立 Store 保持运行。恢复 X1 线程，观察本笔、下一笔及链路事件，再重启 P0。 | 已确认完成的 IO 可成功。失联期间不得持续误报成功。记录无法验数的笔次，检查 X1 无崩溃、无无限等待，恢复后跑 R01。 |
| E02 · P0 | Proxy 在排空期间崩溃 | 两机 · 进程 | P0 已发 Leave，X1 已到 D 但没有成功 ACK 时终止 X1。另起一轮先终止 X1，再让 P0 Leave。 | 区分先退组和先断连。已在等待的 peer 不能仅凭断连转成成功 ACK。记录是否超时、是否保留池、两种顺序的差异。 |
| E03 · P1 | 控制连接中断，数据面仍可用 | 两机 · 控制面 | 仅断开测试 P0 与 Store 的会话，保留 URMA 和 X1。分别在提交前、S 后调用 P0 Leave。恢复会话再重试。 | 需要远端确认时断连不得直接报成功。记录 Leave 返回值、Store 状态、原 IO 结果和恢复后能否重试。 |
| E04 · P0 | 排空超时后恢复 | 两机 · 闸门 | S 后让 P0 Leave，X1 到 D 后保持闸门直至本地排空超时。取证后放开 S，等待原 IO 返回，在不重启 Store 的情况下再次 Leave。 | 超时不提前销毁通道或池。原 IO 恢复后记录 pending 是否归零、重试能否重新发 REMOVE。资源保留和恢复能力分列。 |

### 控制消息失败与重试

| 编号 | 场景 | 拓扑与方式 | 触发步骤 | 通过标准与观察点 |
|---|---|---|---|---|
| A01 · P0 | REMOVE 成功但 ACK 丢失 | 两机 · 注入 | X1 完成删除后仅扣留首个匹配 REMOVE ACK。P0 超时后在原进程重试。分别执行永久丢失、延迟后补发两轮。 | 超时前不放行。记录是否重发、剩余 peer 和重试码。迟到的同一次请求的正确 ACK 与无关 ACK 分开验证。关注 #4。 |
| A02 · P0 | 对端清理首次失败 | 两机 · 注入 | 让 X1 针对 P0 的 RemoveRanks 首次返回错误，保留通道。下一次恢复正常，等待 P0 超时后重试 Leave。 | 失败 ACK 不得算成功。确认重试真正进入 X1 清理逻辑，并核实成功后无重复销毁。若一直 removal still pending，记录 #4。 |
| A03 · P1 | 错误、重复和跨实例 ACK | 两机 · 注入 | 在 Store 用例中依次送入错误请求 ID、失败结果、正确结果和重复 ACK。换代后再送旧实例 ACK。 | 只有当前等待集合中对应发送者、目标和请求 ID 的成功结果能消除等待。旧 ACK 不得确认新实例。 |
| A04 · P1 | 入组已登记，Join 应答丢失 | 两机 · 注入 | Store CheckIn 成功后扣留 Join 成功响应，在 PROMOTE 前令客户端超时。与请求从未到达及明确拒绝分别对照。 | 对照客户端 joined、服务端成员和远端导入状态。核实发布过的资源是否仍可访问、有无残留成员及同 rank 能否重入。不能从成员数推断 IO 已发生。 |

### 重入与实例切换

| 编号 | 场景 | 拓扑与方式 | 触发步骤 | 通过标准与观察点 |
|---|---|---|---|---|
| R01 · P0 | 同 rank 重新入组 | 两机 · 原版 | 故障解除后按正常流程创建新 P0 并在开放新写入前初始化测试区，沿用 rank，换轮次和图案。X1 重新获取地址，先查新池初值，再读写 32 笔。 | 未写区域保留新图案，无旧数据迟到覆盖。新 IO 全部验数正确。原地恢复和重启后恢复分别记录。 |
| R02 · P1 | 重连变更 endpoint | 两机 · 注入 | 保留 X1，重启 P0 并记录真实的新旧 endpoint 标识。分别测试先正常 REMOVE 和延迟旧 REMOVE 到新 ADD 之后。 | 变化确实发生才计命中。不得把新 Key 配旧通道继续写。记录新实例能否建链、旧 REMOVE 是否删除新记录。与 master 同现的行为另列。 |

### 多卡与内存池

| 编号 | 场景 | 拓扑与方式 | 触发步骤 | 通过标准与观察点 |
|---|---|---|---|---|
| M01 · P0 | 第二张卡反注册失败 | 双卡 · 注入 | P0 至少两卡。对内存池注册句柄定向注入第二张卡反注册失败。分别让 Close 重试成功和持续失败。再测注册半成功后回滚失败。 | 仍有注册时不得解除池映射。恢复后才可释放，成功卡不重复反注册。未取得 slice 的部分注册也要检查。对应 #1。 |
| M02 · P1 | 换卡或部分 Prepare 回滚失败 | 双卡 · 注入 | 构造原路由卡 A、新路由卡 B。令 A 的旧通道首次移除失败，再按 rank 移除。另测 A 已准备、B 准备失败且 A 回滚失败。 | 记录两卡清理次数和路由。若按 rank 返回成功但旧卡从未重试，记 #14。最终 Close 是否清理残留另列。 |

### 配置、线程与拓扑对照

| 编号 | 场景 | 拓扑与方式 | 触发步骤 | 通过标准与观察点 |
|---|---|---|---|---|
| T01 · P1 | Tag 覆盖后退组 | 两机 · 配置 | 独立部署设 HOST_SHM + DEVICE_RDMA，tagOpInfo=host_shm:device_urma。与初始 HOST_SHM + DEVICE_URMA 同 Tag 对照。先确认最终协议和建链，再做 F01。 | 实际为 URMA Provider 时两组均应请求等待 REMOVE ACK。记录有效协议、Leave 的 waitForRemoval 和 peer 数。创建阶段失败单列。对应 #13。 |
| T02 · P1 | A5 同机与跨机混合 | 同机＋跨机 · 原版 | X1 访问同机 P0 和跨机 P2。依次做本地读写、远端读写、同机端退组、远端继续读写。再用桩让本机选卡或建通道失败。 | 分别记录 SHM 映射、进程内本地 URMA、ACL 回退和远端 URMA。区分入组失败、路径回退和数据错误。对照 #8。 |
| T03 · P1 | 不同线程调用与回调 | 两机 · 线程 | 业务线程 A 预热，线程 B 未绑定设备或绑定另一张测试卡，在允许的入口发起查询和退组。记录 Store 回调线程及调用前后的设备。 | 检查目标卡、ACL Context、HCOMM 刷新与调用方上下文恢复。记录首个底层错误，比较同线程组。对应 #3。 |
| T04 · P1 | 三 rank 建链与故障隔离 | 三进程 · 原版 | 先做三个 Provider 全互联，再做融合部署三 rank。改变加入顺序，正常建立后使一个 peer 无法就绪，观测健康 peer。 | 健康拓扑不应回环超时。故障组分别记录单目标与整批返回、轮询的 peer。比较两版，不以融合部署等待全部通道单独判回归。 |

## 4. 故障注入与超时判定

| 用例 | 推荐注入位置与核对方法 |
|---|---|
| F04、F05 | X1 的 [SmemBmEntry::Leave](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L371) 中，Store 成功返回后、获取 peerMutex 和清理导入之前停一次。在 Store 记录 P0 Checkout 收集的 connectedPeers。 |
| E04、A01–A03 | 在 [GroupManagerTest](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/test/ut/testcase/smem/store/test_group_manager.cpp#L306) 复用已建的 Provider、Proxy 和请求 ID。扣留 ACK 时保持 TCP 正常，只在测试桩中跳过这一次 OnControlAck。将测试对象的 deadline 置为过去，执行 DrivePendingTransitions，再用新的 Leave 请求 ID 调用 Checkout。统计 REMOVE 实际发送次数。 |
| A02 | 让 X1 的 [OnRemoveFromWhitelist](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L977) 下层清理失败一次。追加两个目标同批 REMOVE 的变体，记录整批结果是否影响已经成功的目标。 |
| A04、T01 | 分别观察 [Join](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L312)、[NeedsRemovalAck](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L495) 与 [InitTagManager](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/hybm/csrc/entity/hybm_entity_default.cpp#L82)。只在测试桩中延迟应答，避免破坏其他 rank 的连接。 |
| M01、M02 | 复用 [MultiDeviceTransportManagerTest](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2101) 的两张模拟卡。检查每张卡的 RemoveRanks、反注册、CloseDevice 调用及返回，和 [路由更新与清理](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L459) 对照。 |

**候选版本的时间窗口**　默认 `MF_QP_READY_CHECK_TIMEOUT_BASE=100` 秒。[设备侧单次 RemoveRanks](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2216) 的 pending 等待预算为基础值加 5.1 秒，[Store 等待 REMOVE ACK](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/smem/csrc/common/smem_async_callback_guard.h#L102) 为基础值加 30 秒。两者起点不同，默认约 105.1 秒和 130 秒。单个 rank 的预算不能当成整个退出流程的上限。记录客户端 RPC、驱动超时和多 rank 串行等待。普通用例建议在命中 D 后立即放行，超时注入另开一轮，优先用可控时钟的 UT。超出预设观察窗口先抓取线程栈和首错，标为待定位。

**重试重点**　[Checkout](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L422) 遇到尚有 peer 的超时记录会拒绝重试。分别记录原 ACK 迟到、永久丢失、远端明确失败三种结果。资源被安全保留可以满足保护要求，仍需独立验证故障解除后的恢复能力。不要为了跑通用例而清空待确认集合。

### 已有 UT 与日志

下列命令可在候选提交的 MemFabric 源码根目录执行，覆盖已有的部分逻辑。先按项目要求准备 UT 依赖与独立构建目录。首次快速构建或配置变化可能清理当前工作树的 build 和 output。以下命令不包含上述全部故障注入。

```bash
git submodule update --recursive --init
MF_UT_BUILD_TYPE=DEBUG bash script/run_ut.sh --fast 'StandaloneRemoveWaitsForPendingTransfers:*StandaloneCloseWaitsForPendingTransfers:*ProxyCloseContinuesAfterRankRemovalFails:*CloseWaitsForSuccessfulRankRemovalBeforeClosingCards:*UrmaProviderKeepsRegisteredPoolUntilTransportCloses'
MF_UT_BUILD_TYPE=DEBUG bash script/run_ut.sh --fast 'ProviderLeave*:*FailedRemoveSendDoesNotAcknowledgeDrain:*OnlyStandaloneDeviceUrmaProviderWaitsForRemoval'
```

把本轮各进程日志放到独立目录，按 rank 保存。用下面的命令收集线索，同时保留完整日志，避免只留下最后一个错误。

```bash
grep -nE 'submit to draining rank|drain timed out|batch notify synchronize failed|removal still pending|timeout waiting for REMOVE|peer removal timed out|removal unconfirmed|provider pool still registered|HcommMemUnreg failed|cleanup moved ranks|rollback prepared ranks|retaining registered backing' ./*.log
```

## 5. 如何记录结论

[执行记录表](./pr1949-urma-fault-results.csv) 为每项预留 master 和候选两行。复制行区分读写、拓扑、注入时机和重试次数。每轮保留原始返回码、事件时序和可定位到本轮的脱敏日志路径。公开表中不要写入 Store 凭据、私有地址或完整内存内容。

- **通过**　触发目标已确认，结果满足该行判据。普通压力组建议至少 20 轮，确定性闸门组每个顺序至少命中 3 次。单列执行数、命中数、失败数。
- **失败**　成功返回却验数错误、保护区变化、已知仍有访问时提前释放、旧实例污染新池、崩溃或可复现的恢复失败。保留首次异常之前的上下文。
- **未命中 / 阻塞 / 待核实**　未走目标路径、未进入故障窗口、前置条件不满足或缺少设备侧证据。记录具体原因，不能计为通过。
- **对照归因**　master 独立部署使用专属 TCP 会话，观察会话排空、QUIESCED 和清理结果。候选观察 REMOVE ACK 与本地 pending。只比较共同的可见结果。候选特有的内部注入在 master 行注明“不适用”。两版均能复现的现象单列，只有候选新增或明显加重的行为才列为本次重构回归。
