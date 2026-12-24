# A5 上 memfabric_hybrid PR #1949 的 BM 拷贝验证

[GitCode PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · 本轮固定提交 [31ca4a4c](https://gitcode.com/Ascend/memfabric_hybrid/commit/31ca4a4cedcef49cb0a01d2cdbd1ab51a527af7b) · 2026-12-25（北京时间）

## 本轮结论

**原版的两种部署都完成了 mfcli 测点，但独立部署仍有问题。** 融合 494/494，独立 152/152。两台机器没有预留大页，独立测试设置 `MF_HOST_SHM_USE_MEMFD=0` 后使用普通页命名共享文件，部分建链等待超时后恢复，退出时设备引用仍未归零。

- **纯 Provider 间的 Host G2G 在原版无法建链。** 同机模拟、真实跨机各跑 1+1 和 2+2，均未进入拷贝。两端都先等待主动通道，接收通道未被推进。此前的 `7224da4d` 在这四组纯 Provider 测试中能建链。`dfc0c9b0` 拆分主动实例后及本版均复现阻塞。
- **在独立副本同时推进两侧通道，四组均能开始拷贝。** 每组 114/152。单次推送、单次拉取、批量推送全部通过，批量拉取全部被当前接口的方向检查拒绝。两个 Provider 共用同一张物理卡还会遇到独立的监听端口冲突。
- **设备引用问题在 master 已存在。** 单卡仍剩 1，双卡从 master 的 2 增至 3，四卡本版剩 5。双卡额外的 1 次来自为主动实例切回逻辑 0 卡。轮询副本只改建链顺序，未处理引用释放。

### 原版 mfcli 结果

| 部署与拓扑 | 按 npu-smi 编号选卡 | 方向 × 档数 | 完成且通过 | mfcli 退出码 | 退出或建链情况 |
|---|---|---:|---:|---|---|
| 融合同机 | B 3–6 | 8 × 19 | 152/152 | 0 | 未见错误 |
| 融合双组模拟 | B 3、4 和 5、6 | 8 × 19 | 152/152 | 0、0 | 未见错误 |
| 融合真实跨机 | A 3 和 B 1 | 8 × 19 | 152/152 | 0、0 | 未见错误 |
| 融合本地方向补测 | B 1、2 | 2 × 19 | 38/38 | 0 | 未见错误 |
| 独立同机 | B 3–6 | 2 × 19 | 38/38 | 0 | 1 个 Provider、4 个 Proxy，退出剩 5 个引用 |
| 独立双组模拟 1+1 | B 1 和 2 | 2 × 19 | 38/38 | 0、0 | 两端各超时 1 次后恢复，每端剩 1 个引用 |
| 独立双组模拟 2+2 | B 3、4 和 5、6 | 2 × 19 | 38/38 | 0、0 | 未见通道超时，每端剩 3 个引用 |
| 独立真实跨机 | A 3 和 B 1 | 2 × 19 | 38/38 | 0、0 | 两端各超时 2 次后恢复，每端剩 1 个引用 |

按“方向 × 块大小”计数，多进程共用同一份结果。融合 `--direction all` 覆盖 8 个对端方向，另用 `local` 测 LD2LH、LH2LD。独立 `all` 只覆盖 D2rH、rH2D。主表 646 个测点，单卡、双卡的引用诊断与纯 Provider G2G 另计。双组模拟是在同一主机上分组启动进程，真实跨机使用两台机器。

### 建链的阻断点

[引入独立主动实例的提交](https://gitcode.com/Ascend/memfabric_hybrid/commit/dfc0c9b071e48589a9b0b32e519303b8d3993060) 在每张可见卡创建接收实例，并在逻辑 0 卡额外创建主动实例。独立部署按 `!passive_` 选择客户端，接收实例负责监听。[后续修改](https://gitcode.com/Ascend/memfabric_hybrid/commit/e2ad1aadb9da626ed12d7e8f53d72fdfd1933f43) 恢复独立部署内存 key 的完整导出长度，`31ca4a4c` 移动了管理器文件，未更改建链的先后顺序。

**同机分卡模拟 1+1 的首个异常。** A 上两个进程各自先后创建两条通道。HCCL 的 `FillChannelD2HMap` 显示，接收句柄于 05:23:47.855756 和 .856036 建立，尾号为 43000（十六进制）。主动句柄于 .865941 和 .865686 建立，尾号为 47000。两端的 `PrintChannelStatusDistribution` 从 .878479 和 .878779 起仅显示主动句柄 `socket_ok[1] link_ready[0]`。05:24:12.978201 和 .977958，双方 `WaitForChannelsReady:431` 都只报告主动句柄，状态 1，244 轮后等待超时（25100 ms）。重试仍停在相同的句柄。中间版本默认超时 100100 ms 也复现了相同等待，见下方历史对照。

对应源码均在 `src/hybm/csrc/transport/`。

- `multi_device_transport_manager.cpp:113–125,446–474` 先准备接收卡，再准备主动端。`ConnectRank:583–605` 却先同步等待主动端，失败即返回，跳过接收端。
- `protocol/device/urma/device_urma_transport_manager.cpp:1935–1937,2030–2032,2089–2102` 设置角色和端口，随后每个实例只收集自己持有的通道。`wrapper/hcomm/hcomm_api_wrapper.cpp:379–385` 虽已逐轮查询传入的句柄，却无法查询另一个实例的句柄。

**轮询实验的唯一改动。** 在两台机器各自的独立副本、同一提交上，仅修改 `MultiDeviceTransportManager::ConnectRank`。有两个实例时，新线程切换到主动端的设备上下文，原线程推进接收端，等待两边完成并检查两边的返回值。仅有接收端时保持原路径。差异文件 SHA-256 均为 `ea414657c9dd30b2bc5430bfb3314a7b1825ad85cf1c50272dd1604faa1fd46b`。没有合入设备引用或匿名文件实验，也没有向源仓库提交变更。

**建议用于正式修复的做法。** 两个实例都准备完成后，在同一截止时间内轮流推进它们的未就绪通道。查询时切到对应设备上下文，保留通道句柄的生命周期保护。两边都就绪才返回成功，任一侧失败记录角色、rank、卡号和未就绪句柄，清理双方。实验用了额外线程以隔离验证等待顺序，未做大规模并发压力测试。

#### 原版与轮询副本在相同卡组上的对照

| 测试 | 31ca4a4c 原版 | 轮询实验副本 |
|---|---|---|
| 纯 Provider 模拟 1+1 | 建链超时，0 个开始 | 114/152 |
| 纯 Provider 模拟 2+2 | 建链超时，0 个开始 | 114/152 |
| 纯 Provider 跨机 1+1 | 建链超时，0 个开始 | 114/152 |
| 纯 Provider 跨机 2+2 | 建链超时，0 个开始 | 114/152 |
| 独立 mfcli 模拟 1+1 | 每端 1 次等待超时后完成 38/38 | 38/38 |
| 独立 mfcli 跨机 1+1 | 每端 2 次等待超时后完成 38/38 | 38/38 |

原版四组纯 Provider 测试中，每组两端各记录 3 次通道等待超时。真实 1+1 的第一次超时分别为 05:27:38.877326 和 .901377，真实 2+2 为 05:29:21.732668 和 .746083。95 秒后由外层 `timeout` 终止，每个进程退出码 124。没有任何一个测点进入拷贝，不能按数据错误计算。超时计数只统计 `HcommChannelGetStatus wait TIMEOUT`，后续的 -7 和上层错误不重复计数。

mfcli 还包含 Proxy。原版真实跨机时，05:31:06.436115 和 .689411，Provider 2 和 0 互等超时。Proxy 1 和 3 也分别在 05:31:06.738055、05:31:07.513797 等待 Provider 2 超时。随后两端仍产出了完整结果。轮询副本在这两组 mfcli 测试中都未出现通道等待超时，进程均返回 0，退出时各端仍剩 1 个引用。

**共用同一张卡的独立复现。** B 的 1 卡上以不同模拟节点标识运行两个 Provider，计划做 1 MiB 的 8 个组合。05:25:00.805477，HCCL `orion_adapter_hccp.cc:439` 报 `port 60001 have already been bound`，05:25:00.805898 创建通道返回 4。另一端于 05:25:25.920803 报连接失败，两端均在 120 秒后被终止（124），未开始拷贝。两个接收实例仍争用同一设备监听端口，应隔离并交换监听端口或复用监听服务。调整 store 端口无效，轮询副本仅验证分卡场景。

### 轮询修复后，Provider 间的 Host G2G 仍不支持批量拉取

`mfcli benchmark bm --direction all` 在独立部署中由 Proxy 发起，无法覆盖纯 Provider 间的 G2G。下表是轮询副本的 Python BM 功能测试，两个进程均为 Provider。每行两个进程共同完成 152 个组合，两端日志各有一份，统计时只计一次。每类有两个数据方向，每方向 19 档。源端调用是推送，目的端调用是拉取。单次用 `copy_data`，批量用 `copy_data_batch` 同时传两个区间，起点偏移为 1 MiB 和 97 MiB。每档先预热 5 次再拷贝 5 次，两个阶段分别重置随机数据、取反的目标和 64 字节边界哨兵，逐字节检查，遇返回错误即停止该测点。

| 位置与可见卡 | 单次推送 | 单次拉取 | 批量推送 | 批量拉取 | 通过 | 各端退出剩余引用 |
|---|---:|---:|---:|---:|---:|---:|
| A 模拟，1 和 2 | 38 | 38 | 38 | 0 | 114/152 | 1 |
| A 模拟，1、2 和 3、4 | 38 | 38 | 38 | 0 | 114/152 | 3 |
| 跨机，A 3 和 B 1 | 38 | 38 | 38 | 0 | 114/152 | 1 |
| 跨机，A 3、4 和 B 1、2 | 38 | 38 | 38 | 0 | 114/152 | 3 |

四组都核对了两端的 152 条明细，方向与块大小无缺失。各端都打印了 `TOTAL 114 38` 和 `CLEANED`，测试进程因存在失败点返回 1。未出现 `MISMATCH`。失败点在数据下发前返回错误，不能视作已校验数据。从 256 B 起，两方向的批量拉取均失败。每端发起的 19 个批量拉取均返回 `-2`，日志为 `invalid URMA provider batch range`。

[4756ac20](https://gitcode.com/Ascend/memfabric_hybrid/commit/4756ac203a7c57b633239e79446daad8621e5102) 恢复了批量写方向限制。检查 `src/hybm/csrc/entity/hybm_entity_default.cpp:1240–1277,1305–1314`，同步 G2G 进入 `BuildUrmaProviderBatch`，每项都要求本地源和已导入的远端目标。反向项在第 1259 行报错，随后返回 `BM_INVALID_PARAM`。对应 UT `hybm_entity_default_test.cpp:1399–1408` 明确预期反向项被拒绝。这里引用的是测试源码，本轮未执行 UT。

**该限制与 master 的历史模拟结果一致，和首轮 PR 的能力有差别。** `a8365f07` 模拟 1+1、2+2 及真实 1+1 均为 152/152。现有调用可让源端批量推送，或由目标端单次拉取。如果接口要求双向批量，应按每项判定本地端和远端，分离读写分组，选择对应通道并补齐双向、混合方向和非法范围校验。仅放开入口检查无法保证读路径正确。

### 设备引用与匿名文件

**master 已有引用未归零问题，最新提交增加了多卡时的剩余量。** 上轮在同一环境的 `master 207e0749` 与 `a8365f07` 均为单卡剩 1、双卡剩 2。这次核对 master 提交未变，沿用该对照数据。A 上原版独立同机单卡和双卡各用 1 MiB 复核 D2rH 与 rH2D，都完成了拷贝。

| A 端可见卡数 | Provider 打开 URMA 实例的物理卡顺序 | uninit 报错时间 | 本版剩余 | master 剩余 |
|---:|---|---|---:|---:|
| 1 | 2、2 | 05:23:11.584073 | 1 | 1 |
| 2 | 2、3、2 | 05:23:36.897608 | 3 | 2 |

本次按 Provider 主线程过滤 CANN 日志。TID 1436 的 `aclrtSetDevice` 成功序列为逻辑卡 0、0，TID 1612 为 0、0、1、0。HYBM 在 05:23:11.584054 和 05:23:36.897591 各打印一次 `aclrtResetDevice deviceId: 0`，该卡分别还剩 1、2 个引用。双卡时逻辑卡 1 还剩 1 个，合计 3 个。其他线程的设置调用不计入主线程序列。

`multi_device_transport_manager.cpp:114–125` 打开所有接收端后再开逻辑 0 卡主动端。`device_urma_transport_manager.cpp:865–872` 进入 `SetDevice`，`ascend_api_impl.cpp:230–257` 对同卡的非强制设置直接返回，实际切卡成功才新增记录。单卡最后仍在 0 卡，双卡则从 1 切回 0。`hybm_entry.cpp:140–143` 最后只归还初始化设备的一次引用。历史来源见下方 master 对照。

**多次初始化会累积。** 轮询副本显式设置 Provider 标志 `cfg.flags = 1 << 12`，每端两卡，各进程连续三轮执行初始化、1 MiB G2G、退组和反初始化。每端每轮 6/8，引用按 **2 → 4 → 6** 累积。中间版本 `7224da4d` 的相同探针为 1 → 2 → 3。显式传入角色标志仍无法解决多卡累积。计数来自进程内的退出检查，不能据此认定进程退出后仍占卡。

建议沿用上轮单独验证过的修法。在最后一次反初始化、释放流等资源之后、卸载库之前，逐卡归还本库在当前线程账本中尚持有的全部引用，对每一次归还检查返回码，再做总数检查。避免按可见卡数盲目重置或清零计数。当前 `ascend_api_impl.cpp:277–291` 即使底层 reset 失败也扣账，正式修复须保留错误可见性并限制失败重试。上轮单独修引用的副本在三轮测试中为 0 → 0 → 0。本次未把该改动叠加到轮询实验。

**默认大页 memfd 仍失败。** 两机预留大页均为 0。A 单卡在 05:22:47.796852 的 `TryMapMemfd` 请求 4 GiB、`hugepage=1`，返回 ENOMEM（12）。`hybm_conn_based_segment.cpp:1361` 默认选大页，未自动回退到普通页匿名文件。其余独立测试设置 `MF_HOST_SHM_USE_MEMFD=0`，在本环境回退到普通页命名共享文件。上轮普通页匿名 memfd 仅在单独实验副本验证，未带入本轮。建议保留大页优先并提供明确的普通页 memfd 选项，单独确认性能要求。上轮同一节点标识下第二个 Provider 的 JOIN 仍受限制，本轮同机双组显式模拟了不同的节点标识。

### 本轮环境与执行顺序

- 两台 Ascend 950PR，HDK 26.3.0.b060，CANN 9.3.0.P253，GCC 12.3.1，Python 3.12.13。主机 A 为组 0，主机 B 为组 1。编号按各自 `npu-smi info`，A 的编号 1–4 对应物理 ID 2–5，B 的 1–6 对应物理 ID 1–6。A 的卡显示 Warning。每轮启动前复查进程、利用率和显存，避开有任务的设备，未选 A 的 0 卡，第三台 950DT 有卡处于 Critical 状态，未在该机运行。测试范围不代表全部卡对。
- 两端用独立检出目录、venv 和 SDK，容器隔离 CANN 写层。两端均先切分支，构建 RELEASE 包、安装，再执行 kernel 安装和检查，之后才运行实验。构建脚本和 SDK 的 CommitId 均核对到 `31ca4a4c`。B 上两组互不重叠的空闲卡同期使用，四卡组另外执行了 kernel 安装，05:16:52 通过。带宽仅供功能验证。
- [master 207e0749](https://gitcode.com/Ascend/memfabric_hybrid/commit/207e07494fe56e4f14f14d0da431177d4f608d11) 是共同基点，距本轮 PR 为 36 个提交。相对首轮 PR 新增 10 个提交。原版工作区不含补丁。轮询副本另切 `codex/test-1949-31ca-poll`，只应用上述差异，再走相同构建顺序。

| 主机 | 构建及安装时段 | kernel 检查结束 | run 包 SHA-256 |
|---|---|---|---|
| A 原版 | 05:14:00–05:14:41 | 05:22:33 | `01691bcc573696cb16ed80986dd8aa976a4fb279a63abfa1e61655ff05a36976` |
| B 原版 | 05:14:01–05:14:41 | 05:21:21 | `1b82b084dee4312d4b124d3f7ceaf6c66a103f93a826d8d24104b34e0907a2a7` |
| A 轮询副本 | 05:16:16–05:16:56 | 05:34:34 | `5dd54f5ba2b26c86325094d11a12198ec5dbacea7c73f2a9e1948cc21597b83f` |
| B 轮询副本 | 05:16:16–05:16:57 | 05:34:35 | `1627f4700d905c446488ca884ceaa96c43c03f5a957f78c7ac7e6b57fe871b27` |

关键命令如下。假定已导入 PR 对象并准备好独立目录 `W`、CANN 环境及 Python 虚拟环境。

```bash
git switch -c codex/recheck-1949-31ca 31ca4a4cedcef49cb0a01d2cdbd1ab51a527af7b
MF_BUILD_JOBS=24 bash script/build_and_pack_run.sh
bash output/memfabric_hybrid-1.6.0_linux_aarch64.run --install --install-path="$W/sdk"
mfcli kernel install --soc-version A5
mfcli kernel info

npu-smi info
export ASCEND_RT_VISIBLE_DEVICES="$CARDS"
if [ "$MODE" = standalone ]; then export MF_HOST_SHM_USE_MEMFD=0; fi
mfcli benchmark bm --protocol device_urma --deployment-mode "$MODE" \
  --device "$DEV" --direction "$DIR" --block-size 256B:64M \
  --warmup-count 5 --copy-count 5 --ip "tcp://$STORE_HOST:$PORT" --log 2 "${args[@]}"
```

单组 `args=(--result "$OUT")`，双组分别用 `args=(--group 0 --result "$OUT")`、`args=(--group 1)`。各组的设备按可见列表从 0 重编号，1、2、4 卡分别设 `DEV=0`、`0-1`、`0-3`。同机使用回环地址，跨机使用组 0 可达地址。独立双组模拟再分别设置 `TEST_MF_STANDALONE_NODE_GROUP=0/1`，跨机取消该变量。真实跨机、同机独立 1+1 模拟、融合同机双组和分卡 G2G 探针显式设置 `MF_QP_READY_CHECK_TIMEOUT_BASE=25`。B 机的四卡容器只映射 3–6，容器中可见卡编号 0–3，双组分别使用 0、1 和 2、3。独立共享内存设置见前文。

Python 测试用两个独立进程，在同一 TCP store 下分别启动 rank 0 和 1，world size 为 2。传入 `local_dram_size=max_dram_size=4<<30`、HBM 大小 0、`DEVICE_URMA`、`enable_56bits_gva=True` 和 `STANDALONE`。全量用例由本地内存大小推断 Provider 角色，运行日志核对 `role=provider`。加入后取两端 Host GVA。对两种调用方、两个数据方向和单次及批量两种 API 循环，每次在两端同步初始化数据、执行、校验。模拟与真实跨机使用与 mfcli 对应的卡组和节点标识设置。轮询实验保持相同入组顺序和分卡。镜像中的 memcache-hybrid、vllm-ascend 提示版本依赖冲突，本次仅测 BM，不涉及上层应用。

### 验证边界和清理

本轮验证 BM 的功能和错误路径。设备引用统计取自 HYBM 反初始化日志，带宽取自 mfcli 结果。未做长稳、故障恢复压力或上层应用验证。设备引用释放及普通页匿名 memfd 的独立修复数据来自历史对照，未在本轮原版及轮询副本中启用。测试完成后仅停止本轮空闲容器。05:38:10 和 05:38:14 复查 A、B 两端，所用设备均无运行进程。两端原版检出目录均无源码改动，实验副本各仅有一处文件变动（13 行增加，6 行删除）。

<details>
<summary>展开 31ca4a4c 原版带宽矩阵和结果校验记录</summary>

### 完整带宽矩阵（GB/s）

表格取自 mfcli 的 bandwidth_gbps，保留三位小数。每份完整矩阵均核对 A5、源码提交、CANN、协议、预热和拷贝次数、预期方向与 19 档大小的组合。无缺失或重复，原始带宽均为有限正数。不同卡数和拓扑的带宽不宜直接比较。失败启动及仅做功能验证的 G2G 不生成带宽表。

#### 融合同机 · 四卡

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.275 | 0.271 | 0.271 | 0.268 | 0.272 | 0.272 | 0.275 | 0.273 |
| 512 B | 0.544 | 0.541 | 0.545 | 0.541 | 0.550 | 0.545 | 0.549 | 0.544 |
| 1 KiB | 1.099 | 1.084 | 1.096 | 1.089 | 1.095 | 1.089 | 1.097 | 1.085 |
| 2 KiB | 2.193 | 2.166 | 2.190 | 2.178 | 2.190 | 2.162 | 2.194 | 2.170 |
| 4 KiB | 4.349 | 4.292 | 4.319 | 4.300 | 4.384 | 4.335 | 4.363 | 4.343 |
| 8 KiB | 8.655 | 8.603 | 8.668 | 8.624 | 8.721 | 8.639 | 8.692 | 8.637 |
| 16 KiB | 17.289 | 17.130 | 17.154 | 17.048 | 17.310 | 17.108 | 17.196 | 17.089 |
| 32 KiB | 34.222 | 33.212 | 31.238 | 30.075 | 34.300 | 32.874 | 29.513 | 28.933 |
| 64 KiB | 65.526 | 38.056 | 35.550 | 34.575 | 65.709 | 38.021 | 32.949 | 32.539 |
| 128 KiB | 119.402 | 41.187 | 38.694 | 37.546 | 117.187 | 41.038 | 34.784 | 34.550 |
| 256 KiB | 171.703 | 42.445 | 40.054 | 38.880 | 164.329 | 42.468 | 35.643 | 35.418 |
| 512 KiB | 184.587 | 43.497 | 40.813 | 39.586 | 188.889 | 43.179 | 36.424 | 35.771 |
| 1 MiB | 192.608 | 44.270 | 41.074 | 39.736 | 189.662 | 44.022 | 36.316 | 36.373 |
| 2 MiB | 211.415 | 44.411 | 41.152 | 40.794 | 210.445 | 45.070 | 37.006 | 36.863 |
| 4 MiB | 222.939 | 44.734 | 42.634 | 41.373 | 224.142 | 45.463 | 37.438 | 36.689 |
| 8 MiB | 229.802 | 45.925 | 42.440 | 42.017 | 229.487 | 45.713 | 37.453 | 37.327 |
| 16 MiB | 230.039 | 46.035 | 42.309 | 41.686 | 232.780 | 46.261 | 37.458 | 37.483 |
| 32 MiB | 231.526 | 45.291 | 43.005 | 36.407 | 235.436 | 45.838 | 37.742 | 37.157 |
| 64 MiB | 235.000 | 45.347 | 42.658 | 41.824 | 235.588 | 45.748 | 37.406 | 37.310 |

#### 融合同机双组 · 2+2

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.274 | 0.270 | 0.271 | 0.269 | 0.272 | 0.273 | 0.273 | 0.270 |
| 512 B | 0.540 | 0.541 | 0.543 | 0.539 | 0.545 | 0.541 | 0.550 | 0.542 |
| 1 KiB | 1.109 | 1.085 | 1.095 | 1.085 | 1.088 | 1.065 | 1.082 | 1.080 |
| 2 KiB | 2.193 | 2.170 | 2.191 | 2.173 | 2.199 | 2.141 | 2.201 | 2.152 |
| 4 KiB | 4.364 | 4.327 | 4.365 | 4.327 | 4.364 | 4.261 | 4.374 | 4.324 |
| 8 KiB | 8.598 | 8.577 | 8.605 | 8.538 | 8.671 | 8.594 | 8.722 | 8.466 |
| 16 KiB | 17.052 | 16.934 | 16.908 | 16.823 | 17.238 | 17.045 | 17.309 | 16.983 |
| 32 KiB | 33.822 | 32.807 | 32.649 | 31.090 | 33.706 | 33.263 | 32.559 | 31.671 |
| 64 KiB | 65.553 | 37.600 | 37.549 | 36.423 | 65.256 | 38.319 | 36.960 | 36.589 |
| 128 KiB | 119.797 | 41.082 | 41.042 | 39.683 | 117.382 | 41.103 | 40.334 | 39.662 |
| 256 KiB | 119.006 | 42.867 | 41.685 | 41.923 | 173.637 | 42.924 | 41.985 | 41.700 |
| 512 KiB | 183.524 | 42.850 | 43.334 | 38.051 | 186.615 | 42.785 | 42.413 | 42.486 |
| 1 MiB | 193.024 | 44.031 | 43.093 | 43.640 | 180.750 | 43.953 | 43.204 | 42.804 |
| 2 MiB | 212.221 | 44.534 | 44.558 | 44.416 | 210.714 | 44.817 | 43.858 | 43.928 |
| 4 MiB | 203.991 | 45.094 | 45.148 | 38.243 | 223.991 | 45.021 | 43.450 | 44.507 |
| 8 MiB | 223.837 | 45.771 | 45.278 | 40.293 | 233.172 | 45.706 | 43.878 | 44.403 |
| 16 MiB | 224.559 | 45.771 | 45.419 | 45.663 | 236.144 | 45.533 | 44.241 | 44.571 |
| 32 MiB | 227.645 | 44.511 | 45.642 | 45.368 | 225.602 | 44.864 | 44.517 | 44.718 |
| 64 MiB | 221.022 | 45.933 | 45.445 | 45.451 | 240.847 | 46.085 | 44.753 | 44.591 |

#### 融合真实跨机 · 1+1

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.288 | 0.280 | 0.288 | 0.287 | 0.275 | 0.272 | 0.275 | 0.272 |
| 512 B | 0.565 | 0.561 | 0.577 | 0.574 | 0.550 | 0.546 | 0.551 | 0.546 |
| 1 KiB | 1.133 | 1.144 | 1.152 | 1.147 | 1.095 | 1.087 | 1.097 | 1.090 |
| 2 KiB | 2.260 | 2.281 | 2.290 | 2.267 | 2.207 | 2.185 | 2.204 | 2.192 |
| 4 KiB | 4.398 | 4.465 | 4.486 | 4.469 | 4.408 | 4.355 | 4.404 | 4.362 |
| 8 KiB | 9.082 | 8.841 | 8.866 | 8.853 | 8.766 | 8.620 | 8.749 | 8.673 |
| 16 KiB | 17.689 | 17.820 | 17.807 | 17.842 | 17.236 | 16.988 | 17.192 | 17.085 |
| 32 KiB | 33.895 | 33.113 | 32.749 | 31.904 | 34.475 | 33.501 | 33.335 | 32.336 |
| 64 KiB | 66.808 | 38.022 | 37.569 | 37.091 | 65.292 | 38.177 | 37.806 | 36.848 |
| 128 KiB | 120.149 | 41.175 | 40.866 | 40.447 | 118.721 | 41.332 | 40.838 | 40.718 |
| 256 KiB | 164.157 | 42.669 | 42.531 | 42.270 | 171.360 | 42.926 | 42.944 | 42.641 |
| 512 KiB | 179.353 | 43.650 | 43.540 | 43.324 | 186.866 | 43.698 | 43.514 | 43.500 |
| 1 MiB | 187.105 | 44.063 | 44.038 | 43.967 | 190.964 | 44.154 | 44.003 | 44.044 |
| 2 MiB | 198.077 | 44.988 | 44.854 | 44.561 | 207.238 | 44.789 | 45.099 | 44.916 |
| 4 MiB | 218.540 | 45.489 | 45.282 | 45.088 | 226.001 | 41.943 | 45.708 | 45.599 |
| 8 MiB | 218.014 | 45.919 | 45.588 | 45.278 | 227.531 | 45.758 | 44.430 | 45.718 |
| 16 MiB | 215.852 | 46.064 | 45.694 | 45.490 | 234.030 | 45.928 | 45.905 | 45.926 |
| 32 MiB | 214.266 | 46.042 | 45.648 | 45.528 | 230.955 | 45.939 | 45.915 | 45.939 |
| 64 MiB | 225.193 | 46.041 | 45.746 | 45.579 | 230.310 | 46.187 | 45.209 | 46.060 |

#### 融合本地与独立同机

| 块大小 | 融合本地 LD2LH | 融合本地 LH2LD | 独立同机 D2rH | 独立同机 rH2D |
|---|---:|---:|---:|---:|
| 256 B | 0.062 | 0.069 | 0.053 | 0.052 |
| 512 B | 0.121 | 0.137 | 0.107 | 0.104 |
| 1 KiB | 0.260 | 0.256 | 0.211 | 0.208 |
| 2 KiB | 0.477 | 0.523 | 2.087 | 2.034 |
| 4 KiB | 0.940 | 0.941 | 4.120 | 4.030 |
| 8 KiB | 1.913 | 2.164 | 8.164 | 7.878 |
| 16 KiB | 4.085 | 4.263 | 16.522 | 15.693 |
| 32 KiB | 8.226 | 8.890 | 24.591 | 23.690 |
| 64 KiB | 15.436 | 17.450 | 26.061 | 24.661 |
| 128 KiB | 26.301 | 25.998 | 26.320 | 25.256 |
| 256 KiB | 33.344 | 33.808 | 26.786 | 25.352 |
| 512 KiB | 39.492 | 39.998 | 27.175 | 25.396 |
| 1 MiB | 43.791 | 43.830 | 26.460 | 25.327 |
| 2 MiB | 46.040 | 46.082 | 26.611 | 26.205 |
| 4 MiB | 47.429 | 47.460 | 27.127 | 25.550 |
| 8 MiB | 48.185 | 48.353 | 26.892 | 25.058 |
| 16 MiB | 48.612 | 48.708 | 26.828 | 26.386 |
| 32 MiB | 49.445 | 49.568 | 26.905 | 26.491 |
| 64 MiB | 49.464 | 49.636 | 26.993 | 26.837 |

#### 独立双组与跨机

| 块大小 | 模拟 1+1 D2rH | 模拟 1+1 rH2D | 模拟 2+2 D2rH | 模拟 2+2 rH2D | 跨机 1+1 D2rH | 跨机 1+1 rH2D |
|---|---:|---:|---:|---:|---:|---:|
| 256 B | 0.273 | 0.271 | 0.269 | 0.270 | 0.278 | 0.277 |
| 512 B | 0.545 | 0.545 | 0.540 | 0.539 | 0.554 | 0.554 |
| 1 KiB | 1.091 | 1.087 | 1.076 | 1.074 | 1.110 | 1.105 |
| 2 KiB | 2.170 | 2.167 | 2.151 | 2.152 | 2.218 | 2.217 |
| 4 KiB | 4.314 | 4.319 | 4.273 | 4.311 | 4.425 | 4.411 |
| 8 KiB | 8.706 | 8.601 | 8.569 | 8.506 | 8.848 | 8.822 |
| 16 KiB | 17.331 | 16.990 | 16.904 | 16.732 | 17.181 | 17.320 |
| 32 KiB | 33.030 | 30.571 | 32.926 | 32.331 | 32.847 | 31.577 |
| 64 KiB | 34.748 | 35.032 | 37.917 | 37.402 | 37.956 | 36.480 |
| 128 KiB | 40.878 | 37.421 | 40.889 | 40.252 | 41.139 | 38.768 |
| 256 KiB | 42.322 | 39.127 | 42.587 | 41.925 | 42.865 | 40.715 |
| 512 KiB | 43.423 | 39.451 | 43.560 | 42.212 | 43.679 | 41.957 |
| 1 MiB | 44.111 | 39.923 | 44.144 | 43.230 | 44.276 | 42.147 |
| 2 MiB | 44.695 | 40.670 | 45.149 | 44.573 | 45.075 | 42.184 |
| 4 MiB | 45.173 | 41.138 | 45.489 | 44.720 | 45.584 | 43.286 |
| 8 MiB | 45.102 | 42.006 | 45.385 | 45.315 | 45.862 | 43.729 |
| 16 MiB | 45.422 | 42.157 | 45.967 | 45.366 | 46.004 | 43.661 |
| 32 MiB | 45.370 | 41.287 | 46.015 | 45.484 | 45.908 | 43.553 |
| 64 MiB | 45.410 | 42.026 | 46.091 | 45.454 | 46.101 | 43.630 |

#### 原版结果 SHA-256

单卡、双卡的 ref1、ref2 只测 1 MiB，用于定位设备引用。

| 结果 | 北京时间 | rank 数 | 测点 | SHA-256 |
|---|---|---:|---:|---|
| f2.json | 05:22:33 | 4 | 152 | `237e9edfb2297a930f08dcafd2f34c79684c4300f3920270216a986a5a868f01` |
| fx.json | 05:24:33 | 4 | 152 | `635a6dd740d10982b20b244df5ab28d1c20ec59931153f44f206f382f62953f8` |
| xf.json | 05:33:55 | 2 | 152 | `be6db4acca42b2bd9b87161054b44436db0619bb0073a2910760b3148afb28f3` |
| fl.json | 05:23:09 | 2 | 38 | `32a116190ca7083348ebe48558fdc5ca2c8543802e9b4a69989cbbaf356dd2dc` |
| s3.json | 05:19:13 | 5 | 38 | `204ee7d81d7ba7a2ecd68ae4e357c0d5f3f9db1d2ac1c0f22ecf2bb0cf11df23` |
| s11.json | 05:24:48 | 4 | 38 | `a9291235ef217d55bc837f6cffec9884b743ec82e293ad51b2bc9d2b87713ac9` |
| sx.json | 05:20:34 | 6 | 38 | `3020ecd3a041968a611c4e2f1febcf6f03578f3483fddfadd826a2bfd0607ae8` |
| xs.json | 05:32:01 | 4 | 38 | `4fe3f2da39c6ed1f4fbb09893271b07c11f9a754bbf2ae14660d495748a95e54` |
| ref1.json | 05:23:11 | 2 | 2 | `266a0f4ea9c6bdbfbd601824f626080372c4d3844a8a29ef86a65f4e1e2472ff` |
| ref2.json | 05:23:37 | 3 | 2 | `202c641e813f4f0cfbd18afb6e94eac927b55ad9092d9f3e4bc472b9e47c654d` |

#### 轮询副本的独立部署对照结果 SHA-256

| 结果 | 北京时间 | rank 数 | 测点 | SHA-256 |
|---|---|---:|---:|---|
| s11.json | 05:35:48 | 4 | 38 | `142a0e41a4f0cd1029029de3f463166d1fc967e8a8804f90ee81d793dab2cf9d` |
| xs.json | 05:37:56 | 4 | 38 | `862390ceb5a010580727cc3ecae5d6f4ef02773e463f0e12f154ba4f08f7ed5a` |

</details>

## 历史对照

<details>
<summary>中间版本 dfc0c9b0 及首次轮询对照</summary>

在 [dfc0c9b0](https://gitcode.com/Ascend/memfabric_hybrid/commit/dfc0c9b071e48589a9b0b32e519303b8d3993060) 上，两台机器独立切分支、编译、安装、执行 kernel，然后实验。原版 mfcli 融合 494/494，独立 152/152。纯 Provider 的同机模拟及真实跨机各跑 1+1、2+2，均在建链阶段阻塞，两个进程均被超时终止，状态 124。

1. **分卡时，通道创建成功，随后两端都等待主动通道。** A 上的纯 Provider 单卡双组中，rank 0 和 1 分别在 05:02:02.407313、05:02:02.408034 创建接收通道，随后在 .418153、.418615 创建主动通道。两端进程各自的前一个句柄尾号为 574400，后一个为 590784。05:03:00 双方均显示 `socket_ok[1]`、`link_ready[0]`。05:03:42.524370 和 .523570 两端均只在等后一个句柄，状态 1，轮询 972 轮，默认 100100 ms 到期。单独增大等待时间无法推动另一侧。
2. **一张物理卡上的两个模拟 Provider 仍有端口冲突。** B 的 1 卡上，两个模拟节点各启动一个 Provider。05:06:05.594243 HCCL 报端口 60001 已绑定，05:06:05.594654 建通道返回 4，另一端 05:06:30.702321 等待超时。两端 120 秒后退出码都是 124，1 MiB 的 8 个组合均未开始。这里在创建通道时就失败了。若需支持同卡双 Provider，应为不同的监听实例分配并公布不同端口，或复用同一监听服务。单改 store 地址没有作用。

B 上原版独立 1+1 模拟有两次超时后恢复，38/38。真实跨机 1+1 也在每端两次等待超时后恢复，38/38。同机模拟 2+2 未记录到通道超时。 单卡、双卡、四卡同机退出分别剩 1、3、5 个引用。

同提交的独立轮询实验副本仅在原路径 `protocol/compose/multi_device_transport_manager.cpp` 同时推进主动和接收实例。补丁 SHA-256 为 `9dfd5803b49887d3781f0ba53a3f77533de5be7a51b72a0e9a296528ce65996d`。模拟及真实跨机 1+1 的 mfcli 均为 38/38。纯 Provider 模拟和跨机各测 1+1、2+2，四种均从无法建链变为 114/152，均有 38 个批量拉取失败。一次跨机 2+2 的 A 端有一行输出与调试日志交织，用 B 端的完整明细和双方的总数交叉核对。

B 的这一实验环境曾出现 torch ABI 检查失败和 SoC 识别为空。安装阶段关闭 torch 自动加载并重试，结束本轮映射相同设备的旧空闲容器后，确认卡数与 SoC，再重新运行。未把初始化异常计为拷贝失败。

</details>

<details>
<summary>中间版本 7224da4d 的复测与端口冲突证据</summary>

12 月 25 日先检出 [7224da4d](https://gitcode.com/Ascend/memfabric_hybrid/commit/7224da4d9d1d012eed11d287e88c1a6faff24e10)，两机均在 P253 按下文相同顺序独立编译、安装、执行 kernel。以下内容只描述这个中间版本。复核 PR 时发现提交又有更新，因此重新检出和构建了报告首页的版本。

融合校验完成 494/494，独立同机完成 38/38，四卡仍剩 4 个引用。独立双组模拟 1+1、2+2 及真实跨机 1+1 均未进入拷贝，两端都被外层超时终止，退出码 124，模拟限时 210 秒，真实跨机限时 420 秒。纯 Provider 的模拟和跨机各测 1+1、2+2，四组均为 114/152，批量拉取返回 -2。显式 Provider 标志的双卡同进程循环三次，每端剩余引用依次为 1、2、3。

### 7224da4d 的独立双组在拷贝前失败

跨机的第一处通信错误来自组 0。以下时间为北京时间，省略设备地址。组 0 的 Provider 和 Proxy 共用物理设备 4，同一 EID 上具有不同的进程号。

| 时间 | 进程或调用 | 观察 |
|---|---|---|
| 04:42:25.018065 | Provider 0，PID 2586 | `RaSocketListenStart` 请求 60001，随后本组 Proxy 连入 |
| 04:42:26.585020 | Proxy 1，PID 2587 | 同一 EID 再次请求监听 60001，准备连接对端 Provider 2 |
| 04:42:26.587230 | HCCL，`orion_adapter_hccp.cc:439` | `port 60001 have already been bound` |
| 04:42:26.587560 | `CreatePeerChannelsLocked:2095` | `HcommChannelCreate` 返回 4，peer 2、lane 0。随后导入和白名单更新失败 |
| 04:42:51.125287 | 组 1，PID 1563 | `WaitForChannelsReady:431` 等待 rank 1 超时，返回 -7 |

**新旧版本用的是同一对设备。** 上轮组 0 的 HCCP 日志显示，00:55:30.977738、00:55:32.523246 两个进程分别请求 60001、60002，组 1 的 Provider 监听 60003，完成了 38 个测点。本轮三者均请求 60001。组 0 上的冲突发生在本次测试的两个进程之间。修改 `--ip` 指定的 store 端口无法分离这两个设备监听端口。

[30a611a3](https://gitcode.com/Ascend/memfabric_hybrid/commit/30a611a3191460dd67a6904cecf72d46dab9f89a) 修改了独立部署的通道端口。原版 `device_urma_transport_manager.cpp:2025` 按 `60001 + min(rank, peer)` 区分监听方。新版 `ComposeTransportManager` 和 `MultiDeviceTransportManager` 走单参数 `Prepare`，`device_urma_transport_manager.cpp:1935,2049–2053` 传入 0，实测 HCOMM 选择 60001。Proxy 与 Provider 之间按较小 rank 监听，0↔1 和 1↔2 的监听方分别是 0、1。Provider 双向通道上的 rank 标签只区分连接，无法让不同进程共享同一个监听地址。

同机模拟复现了相同顺序。B 上 1+1 时，04:54:37.322857 和 04:54:39.093083 两个进程先后请求物理卡 1 的 60001，04:54:39.094334 第二次绑定失败。A 上 2+2 时，Provider 在物理卡 2、3 上分别启动监听，04:57:40.977239 和 04:57:42.312102 两个 Proxy 分别在对应卡上遇到相同冲突。

作为对照，保持 B 的两张卡与 4 个进程不变，使用 Python 测试框架按 Provider、Proxy、Provider、Proxy 的 rank 顺序运行，50 秒超时。改为两个 Provider 排在前面，两个 Proxy 分别读写对端 Provider，04:59:17 完成 76/76。两种顺序的区别是实际监听方。此项用于定位中间版本，未纳入新版 mfcli 统计。

**两组共用一张卡的额外验证。** B 的 1 卡上用不同模拟节点标识启动两个 Provider，计划进行 1 MiB 的 8 个组合。两端分别在 04:51:20.953657、04:51:20.956101 请求同一设备地址的 60001，04:51:20.962245 其中一端在 HCCL 报已绑定，另一端等待通道超时。185 秒后两个进程均为 124，未进入拷贝。上轮这项曾进入通知等待阶段，本轮更早受阻，无法判断旧的通知超时是否已解决。

</details>

<details>
<summary>展开 a8365f07、master 与两个独立实验副本的历史结果（12 月 24–25 日）</summary>

[GitCode PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · 分支 `refac` · [`a8365f07`](https://gitcode.com/Ascend/memfabric_hybrid/commit/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a) · 2026-12-24 至 12-25（北京时间）

## 结论

**在 1–4 卡上，两种部署的适用方向都通过了拷贝校验。本次环境下独立部署需要调整共享内存配置，退出阶段仍有错误。** 首轮为同机及双组模拟，12 月 25 日补测两台 A5 各一张卡。不能据此判定默认配置、全部设备或完整资源生命周期均已通过。

- **设备引用问题在 master 已存在。** 同参单卡、双卡分别残留 1、2。仅修复当前线程的引用释放后均归零。每端两卡、显式设置 Provider 标志时，原 PR 同进程三轮剩余 1 → 2 → 3，修复后为 0 → 0 → 0。
- **真实跨机原版 PR** 的融合 `mfcli` 152/152、独立 `mfcli` 38/38、独立 Provider G2G 152/152。独立两项均在退出时每端剩 1 个引用。master 模拟 1+1 的 G2G 另有 38 个批量拉取失败，PR 均通过。
- **普通页匿名 memfd 可行。** 同机一个 Provider 和两个 Proxy 的读写 38/38 通过。相同节点标识下第二个 Provider 的 JOIN 被拒绝（-402），不能靠匿名文件解除该限制。普通页与引用修复分别验证，两个实验副本均未合入 PR。

### 首轮同机与双组模拟

| 场景 | 方向数 × 块大小档数 | 通过测点 | mfcli 退出码 | 退出时 HYBM 错误 |
|---|---:|---:|---|---|
| 融合同机对端 | 8 × 19 | 152/152 | 0 | 未见 |
| 融合双组模拟 | 8 × 19 | 152/152 | 两端均为 0 | 未见 |
| 融合本地补测 | 2 × 19 | 38/38 | 0 | 未见 |
| 独立同机 | 2 × 19 | 38/38 | 0 | Provider 剩 4 个引用 |
| 独立双组模拟 | 2 × 19 | 38/38 | 两端均为 0 | 两个 Provider 各剩 2 个引用 |

首轮主测试共 418 个测点，其中 `--direction all` 为 380 个，另有 38 个本地方向测点。独立部署额外用 0–5 卡跑完 38 个同机测点，合计 456 个。单卡和双卡诊断不计入。以上只统计完成的扫描，首次启动、默认大页和含 0 卡建链失败均单独记录在下文。

### 64 MiB 块的发起端平均带宽（GB/s）

| 方向 | 融合同机 | 融合双组 | 独立同机 | 独立双组 |
|---|---:|---:|---:|---:|
| D2rD | 235.256 | 233.384 | — | — |
| D2rH | 45.948 | 46.167 | 34.798 | 42.047 |
| H2rD | 35.555 | 45.697 | — | — |
| H2rH | 33.937 | 45.924 | — | — |
| rD2D | 235.904 | 238.364 | — | — |
| rH2D | 46.287 | 46.305 | 28.433 | 41.547 |
| rD2H | 46.284 | 37.486 | — | — |
| rH2H | 45.214 | 37.898 | — | — |
| LD2LH | 49.666 | — | — | — |
| LH2LD | 49.679 | — | — | — |

“—”表示该部署或拓扑不适用。独立同机由 4 个 Proxy 同时访问 1 个 Provider，双组模拟每轮由 2 个 Proxy 访问对组 Provider。并发度和实际数据路径均有差异，不宜将带宽差值解读为物理跨机的性能增益。

## 环境与执行顺序

- 2026-12-24 23:43（北京时间）开始构建，23:44 首次执行 kernel 安装，23:46 在主机网络容器内再次确认安装。单台 A5，Ascend 950PR，aarch64，`npu-smi` 26.3.0.b060，CANN 9.3.0.P253，GCC 12.3.1，Python 3.12.13，torch 2.13.0+cpu，torch-npu 2.13.0.post1。
- `npu-smi info` 只列出 0–6，`info -m` 对应芯片物理 ID 1–7。下文卡号均按前者。7 张卡初查无进程，健康状态均为 Warning，有电源传感器数据转换告警，SIO 收发错误计数均为 0。每轮启动前复查进程、利用率和显存占用。卡号 6 未纳入偶数配对，未见卡号 7。链路可用性另用 UB 探测验证。
- 采用 CMake、RELEASE、NPU、Python ON、旧 C++ ABI。在独立工作目录中切到 PR 源分支，未改 PR 源码。只读容器内使用独立 venv、SDK 和 CANN 写层。安装包 SHA-256 为 `b9b635c42388ab315203de19b9f75c76d1df0476f173d91a82f3809cca897279`。SDK 的 `version.info` 中 CommitId 与 PR 一致。安装器提示镜像预装的 vllm-ascend 和 memcache-hybrid 对旧版本有依赖，首轮仅运行新环境内的 mfcli，未验证这些上层应用。

以下为关键命令。假定 PR 对象已导入，`W` 是独立工作目录，容器已提供 NPU 设备、驱动和 CANN，运行阶段使用主机网络、36 GiB 私有共享内存及容器内独立的 CANN 写层。

```bash
git switch -c refac a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a
git rev-parse HEAD
export ASCEND_HOME_PATH=/usr/local/Ascend/cann
MF_BUILD_JOBS=32 bash script/build_and_pack_run.sh
python3 -m venv --system-site-packages "$W/venv"
export PATH="$W/venv/bin:$PATH"
bash output/memfabric_hybrid-1.6.0_linux_aarch64.run --install --install-path="$W/sdk"
cat "$W/sdk/memfabric_hybrid/latest/version.info"
export LD_LIBRARY_PATH="$W/sdk/memfabric_hybrid/latest/aarch64-linux/lib64:$ASCEND_HOME_PATH/lib64:$LD_LIBRARY_PATH"
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=2
mfcli kernel install --soc-version A5
mfcli kernel info
```

确认 AICPU、AccOffload、Extend 均已安装后才执行 benchmark。切换运行容器网络后，沿用同一构建和安装产物，再次执行 kernel 安装与检查。

## 测试范围和复现

在 `mfcli benchmark bm` 中，`D` 表示设备 HBM，`H` 表示主机 DRAM，`r` 指对端池，`L` 指当前 rank。按该提交的 `benchmark/common/params.py:45–61,149–168`，融合部署的 `all` 覆盖 4 写、4 读，另用 `local` 补测两个本地方向。独立部署只开放 Proxy 与 Provider DRAM 间的 `D2rH` 和 `rH2D`，其余方向不适用。

| 场景 | NPU 和 rank 分配 | 数据流 |
|---|---|---|
| 融合同机 | 1–4 卡，单组，4 个工作 rank | 0 ↔ 2、1 ↔ 3，前半组发起写，后半组发起读 |
| 融合双组 | 1、2 卡为组 0，3、4 卡为组 1，两个独立启动命令 | 配对同上，组 0 输出全局矩阵，组 1 发起 4 个读方向 |
| 融合本地 | 1–4 卡，同一 rank 内 | 每张卡访问自己的池，两个方向均由 4 个 rank 发起 |
| 独立同机 | 1–4 卡，另测 0–5 卡 | 所有 Proxy 访问本组 Provider 0 |
| 独立双组 | 每组 1 个 Provider 和 2 个 Proxy | 两组轮流发起，rank 1、2 访问 Provider 3，rank 4、5 访问 Provider 0，两个方向均测两轮 |

两组共享回环地址上的 store 和同步端口。融合部署用 `--group` 将发起端和对端分开，两组仍在同一物理主机。独立部署另设置 `TEST_MF_STANDALONE_NODE_GROUP`，使 `smem_bm.cpp:431–467` 和 `smem_hybm_helper.h:47` 为两组生成不同节点标识，影响 `hybm_conn_based_segment.cpp` 中的同机共享内存判定。两组日志分别确认 rank 0–2 和 3–5 的组号。四卡和六卡同机的 10 份 Proxy 跟踪均出现 `TP_HYBM_HOST_SHM_COPY`，双组的 4 份 Proxy 跟踪均出现 `TP_HYBM_URMA_REMOTE_IO_WRITE` 和 `TP_HYBM_URMA_REMOTE_IO_READ`。建链期间有重试，随后两端正常完成。该模拟能覆盖组间配对及独立部署的远端访问分支，不能验证两台服务器的物理网络、跨主机带宽或故障恢复。

以下按场景排列。每轮先用 `npu-smi info` 复查空闲，确认端口及其后一端口可用。以下命令在同一 SDK 环境中分轮执行，双组命令需同时启动。设备号按可见列表重新编号。每轮使用独立结果名。实际运行还为每条 mfcli 命令加了 `timeout -k 15 900`。

```bash
bench() {
  local mode=$1 direction=$2 port=$3
  shift 3
  mfcli benchmark bm --protocol device_urma --deployment-mode "$mode" \
    --direction "$direction" --block-size 256B:64M --warmup-count 5 --copy-count 5 \
    --ip "tcp://127.0.0.1:$port" "$@"
}

export ASCEND_RT_VISIBLE_DEVICES=1,2,3,4
bench in_process all 41942 --device 0-3 --result f2.json
bench in_process local 41948 --device 0-3 --result fl.json
MF_HOST_SHM_USE_MEMFD=0 bench standalone all 41940 --device 0-3 --result s3.json
ASCEND_RT_VISIBLE_DEVICES=0,1,2,3,4,5 MF_HOST_SHM_USE_MEMFD=0 \
  bench standalone all 41940 --device 0-5 --result s2.json

(
  export MF_QP_READY_CHECK_TIMEOUT_BASE=25
  ASCEND_RT_VISIBLE_DEVICES=1,2 bench in_process all 41946 --device 0-1 --group 0 --result fx.json &
  a=$!
  ASCEND_RT_VISIBLE_DEVICES=3,4 bench in_process all 41946 --device 0-1 --group 1 &
  b=$!
  ra=0; rb=0; wait "$a" || ra=$?; wait "$b" || rb=$?
  test "$ra" = 0 && test "$rb" = 0
)
(
  export MF_HOST_SHM_USE_MEMFD=0
  ASCEND_RT_VISIBLE_DEVICES=1,2 TEST_MF_STANDALONE_NODE_GROUP=0 \
    bench standalone all 41944 --log 2 --device 0-1 --group 0 --result sx.json &
  a=$!
  ASCEND_RT_VISIBLE_DEVICES=3,4 TEST_MF_STANDALONE_NODE_GROUP=1 \
    bench standalone all 41944 --log 2 --device 0-1 --group 1 &
  b=$!
  ra=0; rb=0; wait "$a" || ra=$?; wait "$b" || rb=$?
  test "$ra" = 0 && test "$rb" = 0
)
```

- 每个方向按 2 倍步进取 19 档，自动批次每次传 128 MiB，256 B 对应 524288 块，64 MiB 对应 2 块。每档预热 5 次、正式拷贝 5 次。融合双组额外设置了建链等待参数，独立双组打开 WARN 和 TRACE 日志。
- `benchmark/common/pairwise.py:47–86` 在计时后逐项校验，`benchmark/bm/pairwise.py:109–130` 在预热后覆盖目标或接收区，写方向还会回读比对，字节不一致即抛错。带宽仅统计正式拷贝，按 `benchmark/common/output.py:110–121` 对发起端求算术平均，单位为十进制 GB/s。表中每个测点代表一个方向和块大小的组合，不能当作整机总吞吐。单次扫描用于功能验证，未做多次重复或性能回归判定。

## 问题定位与对照

### 1. 初次设备初始化失败

隔离网络容器中存在 `/dev/uburma` 设备节点，但 `urma_admin show` 没有设备条目。23:45:39 的 plog 先报 `urma_get_device_by_eid: urma get device list failed`，继而 `hdc_urma_init` 获取 UB 设备失败（ret=14，num=0），UB 上下文创建失败，最终出现 `TsdOpen failed` 和 `SetDevice 507033`。切到主机网络后可见 26 条 ACTIVE EID 记录，设备初始化通过。只读镜像下的 snapshot 目录报错 errno=30 在后续成功初始化时仍存在，不能据此解释此次失败。

### 2. 独立部署默认大页路径失败

主机网络下，23:47:02 首个错误为 `TryMapMemfd: cannot map memfd memfabric_hybrid_provider_0 size=4294967296 hugepage=1 errno=12`。随后 Provider rank 0 创建 BM handle 失败，其余 rank 报 peer failed，尚未执行拷贝。

- `/proc/meminfo` 中 Hugepagesize 为 2048 KiB，HugePages_Total、HugePages_Free 和大页超配上限均为 0。每个 Provider 最少申请 4 GiB，按此页大小需 2048 页，双 Provider 共需 4096 页。缩小块大小不会降低 4 GiB 下限。
- `src/hybm/csrc/mm/hybm_conn_based_segment.cpp:1359–1370` 默认选择大页 memfd，映射失败直接返回。`src/hybm/csrc/common/hybm_host_shm_util.cpp:238–253` 在 mmap 失败处打印 errno。这里没有自动重试普通页。
- 同一安装包和同一组卡仅在独立部署进程中设置 `MF_HOST_SHM_USE_MEMFD=0`，在无预留大页的环境走容器私有 `/dev/shm`。复测观察到约 4.1 GiB 共享内存占用并进入拷贝。未更改宿主机大页设置。若要求默认方式通过，需在具备足够大页的环境重测。

### 3. 融合部署六卡建链超时（0–5 卡）

23:48:57 起 rank 0 在 60001 端口监听，rank 1 向其发起连接。HCCL 日志持续为 `link_ready[0] socket_ok[0] connecting[1]`。23:50:37–38，`hcomm_api_wrapper.cpp:431 WaitForChannelsReady` 报超时（100100 ms）。rank 0 等待 1，rank 1–5 均等待 0，随后 `ConnectRank` 返回 -7。记录错误后终止了仍在等待的本轮命令。

在 HCOMM 日志对应的 EID 上用 `hccn_tool -t -ub_ping -i <逻辑卡号> -src_eid <源> -dst_eid <目的> -cnt 3 -interval 200` 逐对探测。下表为每个有向卡对收到的包数，每对发 3 包。

| 源卡 ↓ / 目的卡 → | 0 | 1 | 2 | 3 | 4 | 5 |
|---|---:|---:|---:|---:|---:|---:|
| 0 | — | 0 | 0 | 0 | 0 | 0 |
| 1 | 0 | — | 3 | 3 | 3 | 3 |
| 2 | 0 | 3 | — | 3 | 3 | 3 |
| 3 | 0 | 3 | 3 | — | 3 | 3 |
| 4 | 0 | 3 | 3 | 3 | — | 3 |
| 5 | 0 | 3 | 3 | 3 | 3 | — |

涉及 0 卡的 10 条有向路径合计 0/30，其余路径 60/60。`hccn_tool -g -dev_info -i 0` 显示 UDie 0 的 1–8 号 UB 光口均 DOWN。可定位到 0 卡所选 UB 平面与其他卡不通，无法仅凭这些记录判断光模块、布线或交换侧的具体故障。移除 0 卡并选用 1–4 卡后，同一包和同一测试参数的同机建链成功。建议恢复该平面的双向可达性后再跑含 0 卡的融合测试。未更改设备或网络配置。

### 4. 独立部署 Provider 退出时设备引用未归零

所有拷贝结束后出现 `hybm uninit finished with outstanding device refs`。双组的组 0 在 23:57:56.883365 打印 `aclrtResetDevice deviceId: 0 ... remain: 1`，14 微秒后打印进程总剩余引用数 2。该 ERROR 出现在 Provider 清理阶段，独立于数据校验。仅检查退出码无法暴露此问题。

| 对照 | 每个 Provider 的可见卡数 | 每个 Provider 退出时的剩余引用 |
|---|---:|---:|
| 同机六卡 | 6 | 6 |
| 同机四卡 | 4 | 4 |
| 双组模拟 | 2 | 2、2 |
| 双卡诊断，1 MiB | 2 | 2 |
| 单卡诊断，1 MiB | 1 | 1 |

**根因是 Provider 初始化取得的设备引用与反初始化归还的引用数量不匹配。** 诊断复用同一安装包、普通页、两个方向和 5 次预热及拷贝，改用 `--block-size 1M --log 0` 和 `ASCEND_GLOBAL_LOG_LEVEL=1`。双卡设置可见卡 1、2 和 `--device 0-1`，单卡设置可见卡 1 和 `--device 0`。设备日志的 deviceId 为进程内编号。

将 Provider 主线程的 ASCENDCL 成功日志和 HYBM 归还记录按线程号对齐，得到以下序列。两个诊断命令都返回 0，均通过两个方向的拷贝校验。

| 对照 | 主线程成功调用 aclrtSetDevice 的设备序列 | HYBM 退出前 ResetDevice | 检查时未归还 |
|---|---|---|---|
| 单卡 | 0、0 | 00:05:45 归还设备 0 一次，remain=1 | 1 |
| 双卡 | 0、0、1 | 00:05:21 归还设备 0 一次，remain=1 | 2 |

双卡主线程在 00:05:06.195940 记录 `hybm_init_hbm_gva` 选中设备 0，00:05:07.685465 和 00:05:07.690103 两次设置设备 0 成功，00:05:09.505059 设置设备 1 成功。传输层已打印 `CloseDevice success`，但这些关闭动作未将 HYBM 的引用计数归零。对应源码路径如下。

1. `benchmark/bm/rank.py:102–127` 先以 Provider 的设备索引 0 调用 `bm.initialize`，初始化配置未显式传入 Provider 标志，随后才用 `create2` 指定独立部署。`smem_bm.cpp:106–123,162–163` 在有 store URL 时先初始化 HYBM，只有 Provider 标志会请求跳过单设备初始化。`driver/hybm_gva.cpp:69–84` 走常规路径时设置设备 0。
2. `mm/hybm_mem_segment.cpp:183,395–406` 初始化内存段时还会强制设置设备。`multi_device_transport_manager.cpp:142–181` 遍历可见卡，`device_urma_transport_manager.cpp:866` 在独立部署中设置对应设备。`ascend_api_impl.cpp:230–257` 对实际成功的 SetDevice 逐次增加线程和进程引用计数，非强制且当前设备相同时直接返回。
3. `MultiDeviceTransportManager::CloseDevice` 切换上下文关闭各卡资源，`DeviceUrmaTransportManager::CloseDevice` 没有逐卡配对 ResetDevice。`hybm_entry.cpp:137–146` 仅对 `initedDeviceId` 归还一次引用，随后检查进程计数，记录 ERROR 并清理库。该函数返回 void，`benchmark/bm/pairwise.py:178–188` 仍能发布成功结果。线程局部引用表的析构晚于这次检查，不能保证此处已清零。

建议按线程和设备记录本次实际取得的引用，在关闭关联资源后、卸载运行库前配对释放。回归时在同一进程重复初始化、建池和销毁，检查引用回到初值，并核实调用方已有的设备上下文不受影响。首轮未修改代码，后续独立副本的建销实验见第 5 节。12 月 25 日 00:06 停止并移除测试容器后，`npu-smi info` 显示 0–6 卡利用率均为 0，均无运行进程。

### 5. master 对照与设备引用修复（12 月 25 日）

**#1949 之前已经能复现。** 拉取上游后，`master` 为 [207e0749](https://gitcode.com/Ascend/memfabric_hybrid/commit/207e07494fe56e4f14f14d0da431177d4f608d11)，也是与 PR 的共同基点。`git rev-list --left-right --count 207e0749...a8365f07` 为 `0 26`。对比这两个提交，`hybm_entry.cpp`、`ascend_api_impl.cpp`、`hybm_mem_segment.cpp` 和 `hybm_gva.cpp` 无差异。进一步对 master 的 `hybm_entry.cpp:140` 执行 `git blame`，并核对 [3d6bc7e2 的差异](https://gitcode.com/Ascend/memfabric_hybrid/commit/3d6bc7e2c0f308a92c4be0f6adc5f54b06b1026f)。12 月 21 日这次改动将 `ResetOwnedDevices()` 替换为 `ResetDevice(initedDeviceId)`，并将逐卡归还移到线程局部对象析构。退出检查在析构之前执行。该提交是现有单次归还逻辑的源码来源，未对它及其父提交逐一做实机二分。

在同一台 A5、相同 CANN 和容器镜像中，分别切换到 master、PR，两个实验副本也分别从 PR 的原始提交切出。每个版本在独立目录按上文顺序构建、安装 run 包、执行 `mfcli kernel install --soc-version A5` 和 `mfcli kernel info`，再做硬件测试。实验副本只改各自要验证的逻辑，未提交产品代码。master 首次运行容器缺少 UMMU 设备映射，plog 在 SetDevice 507033 前报映射检查及 token 分配失败。补齐容器内的 `/dev/ummu/tid`、`/dev/iommu` 映射后重新安装检查 kernel，以下对照均已进入拷贝。

| 代码 | 同机独立部署，1 MiB | Provider 主线程成功 SetDevice | 成功 ResetDevice（按设备计） | 退出检查剩余 |
|---|---|---|---|---:|
| master | 单卡，2/2 | 0、0 | 0 × 1 | 1 |
| PR | 单卡，2/2 | 0、0 | 0 × 1 | 1 |
| master | 双卡，2/2 | 0、0、1 | 0 × 1 | 2 |
| PR | 双卡，2/2 | 0、0、1 | 0 × 1 | 2 |
| PR 仅修引用 | 单卡，2/2 | 0、0 | 0 × 2 | 0 |
| PR 仅修引用 | 双卡，2/2 | 0、0、1 | 0 × 2、1 × 1 | 0 |

master 的双卡、单卡在 00:35:44 和 00:36:06 分别报剩余 2、1。master 在 `urma_provider_control_server.cpp:51–54` 遍历卡，经 `urma_provider_device.cpp:38–41` 进入 `device_urma_transport_manager.cpp:827–839`。PR 改用 `MultiDeviceTransportManager` 遍历，各卡仍会按需 SetDevice。两版最终都只 Reset 初始化设备一次。

**只改角色标志不够。** 两版直接调用 BM 时，在 Provider 的 `bm.initialize` 前设置 `cfg.flags |= 1 << 12`（`SMEM_BM_FLAG_PROVIDER`），可跳过单设备 GVA 初始化。每个 Provider 可见一张卡时，退出剩余从 1 降到 0，两张卡时从 2 降到 1。建议给 benchmark 显式传递 Provider 标志，并用具名常量。多卡仍需修生命周期。

**仅修改设备引用释放的实验。** 在 `codex/diag-refs` 保留原来的角色配置和共享内存逻辑，设置 `MF_HOST_SHM_USE_MEMFD=0`。将 Ascend 的 `DeviceRefLedger` 析构逻辑提取为可重复调用的 `Release()`，由析构及 `ReleaseCurrentThreadDeviceRefs()` 共用。在最后一次 `hybm_uninit` 中，先释放通知、缓冲和流，再用这个接口替换单次 `ResetDevice(initedDeviceId)`，然后检查进程总计数并卸载库。释放范围限定为本库在当前线程实际取得且尚未归还的引用，不按卡数盲目 Reset，也不直接清零总数。

```diff
     HybmStreamManager::ExplicitDestroyAllThreadHybmStream();
-    VendorApi::Api()->ResetDevice(initedDeviceId);
+    VendorApi::Api()->ReleaseCurrentThreadDeviceRefs();
     auto outstanding = VendorApi::Api()->OutstandingDeviceRefs();
```

每个 Provider 保持原进程，连续三轮 BM 初始化、创建、入组、1 MiB G2G、退组、销毁及反初始化。每轮 8 个组合各执行 1 次。下列每种配置均为两端一致，每轮 8/8。表内 0 由归还成功日志、每卡剩余及非零检查共同核对。第一次带标志的修复版 2+2 探针因同步端口处于 TIME_WAIT 未启动，另选端口后完整重跑。

| 每个 Provider 的配置 | PR 原版三轮剩余 | 仅修引用三轮剩余 |
|---|---|---|
| 单卡，默认 | 1 → 1 → 1 | 0 → 0 → 0 |
| 单卡，设 Provider 标志 | 0 → 0 → 0 | 未测 |
| 双卡，默认 | 未做三轮 | 0 → 0 → 0 |
| 双卡，设 Provider 标志 | **1 → 2 → 3** | **0 → 0 → 0** |

- 单、双卡 `mfcli` 退出均为 0。双卡 01:02:15.833 连续两次归还设备 0，依次剩 1、0，01:02:26.418 归还设备 1 后剩 0。最后一次调用耗时约 10.6 秒，期间有运行时 `GetTaskInfo: taskId is invalid` 告警。此次验证不承诺退出时延。融合部署双卡补测 1 MiB 的 8 个方向全部通过。
- aarch64 DEBUG 定向 UT 通过 20/20，包括新增的重复绑定与多设备归还、保留调用方已有绑定、二次初始化失败不影响首次引用。隔离环境无法拉取 HCOM 依赖，关闭 HCOM/RDMA 后另有 `compose_transport_manager_test.cpp` 的 `COMPOSE_HOST_RDMA` 编译错误，故仅在独立 UT 副本编译 `hybm_thread_device_test.cpp` 的两组测试，未完成全量 UT。
- 已证明特定多卡配置中，同进程计数会累积。进程退出后的永久泄漏没有证据。正式修复仍应保证其他持有引用的线程在卸载前自行释放，并单独核查初始化失败回滚。现有账本在 Reset 失败时也会扣减计数，回归必须同时检查实际调用结果，不能只看总数。

### 6. Provider 之间的 Host G2G

`mfcli benchmark bm --direction all` 没有独立部署 Provider ↔ Provider 这一项。另起两个 Python BM 进程，使用同一 TCP store，各自注册为 Provider，无 Proxy。以下 1+1 代表两端各独占一张卡，2+2 代表各两张卡。模拟两组时分别设置 `TEST_MF_STANDALONE_NODE_GROUP=0/1`，真实跨机时取消这个变量。

| 版本与拓扑 | 单次推送 | 单次拉取 | 批量推送 | 批量拉取 | 合计通过 | 每端退出剩余引用 |
|---|---:|---:|---:|---:|---:|---:|
| master，模拟 1+1 | 38 | 38 | 38 | 0 | 114/152 | 1 |
| PR，模拟 1+1 | 38 | 38 | 38 | 38 | 152/152 | 1 |
| PR，模拟 2+2 | 38 | 38 | 38 | 38 | 152/152 | 2 |
| PR，真实跨机 1+1 | 38 | 38 | 38 | 38 | 152/152 | 1 |
| 仅改普通页 memfd，模拟 1+1 | 38 | 38 | 38 | 38 | 152/152 | 1 |
| 仅修引用，模拟 2+2 | 38 | 38 | 38 | 38 | 152/152 | 0 |

每种操作都测 0 → 1、1 → 0，源端发起为推送，目的端发起为拉取。每个方向 256 B 到 64 MiB 共 19 档。批量使用两个相互独立的区间，起点为 1 MiB、97 MiB。每档预热 5 次、正式 5 次，两阶段分别写入新随机源数据和按位取反的目标数据，前后各放 64 字节哨兵。阶段结束同步后，两端逐字节检查源、目标和哨兵。任一调用返回错误即判该点失败。两端共同完成一个测点，只计一次。PR 模拟 2+2 时 rank 0 有一条 32 KiB 批量推送记录与 DEBUG 行交错，按对端完整明细和两端 `TOTAL 152 0` 复核。此表记录功能校验，未测 G2G 带宽。

复现时各端先 `mf.initialize()`，在 `bm.BmConfig` 中设 `rank_id`、`auto_ranking=False`、`start_store=(rank == 0)`，以 `bm.initialize(url, 2, 0, cfg)` 初始化。下列为关键调用，两个 rank 都创建和加入，拷贝只由当轮发起端调用，`src`、`dst` 为 rank 编号。退出时按 rank 1、0 顺序 leave，随后 destroy、uninitialize。

```python
h = bm.create2(id=0, local_dram_size=4 << 30, max_dram_size=4 << 30,
               local_hbm_size=0, max_hbm_size=0, data_op_type=bm.BmDataOpType.DEVICE_URMA,
               enable_56bits_gva=True, flags=0, deployment_mode=bm.BmDeploymentMode.STANDALONE)
h.join()
g = [h.peer_rank_ptr(i, bm.BmMemType.HOST) for i in range(2)]
local_va = h.gva_to_va(g[rank], bm.BmMemType.LOCAL_HOST)
s = [g[src] + off for off in (1 << 20, 97 << 20)]
d = [g[dst] + off for off in (1 << 20, 97 << 20)]
if batch:
    rc = h.copy_data_batch(s, d, [n, n], 2, bm.BmCopyType.G2G, 0)
else:
    rc = h.copy_data(s[0], d[0], n, bm.BmCopyType.G2G, 0)
```

**master 的 38 个失败全部是批量拉取。** 首次失败在 00:37:42.980468，256 B，`BatchDataCopy` 报 `invalid URMA provider copy range`，返回 -2。master 的 `urma_provider_control_server.cpp:492–507` 对单次拷贝接受源或目的在本端，但 `:534–538` 的批量校验只接受本地源写远端。拉取在发起传输前就被拒绝。PR 的 `hybm_data_op_device_urma.cpp:364–392,708–759` 和 `multi_device_transport_manager.cpp:771–813` 支持两个方向。日志包含 `role=provider`、`CopyGH2GH` 和批量 `localGroups=0, remoteGroups=1`。

**两个模拟节点共用同一张物理卡另测失败。** 1 MiB 的 8 个组合全部失败，两端 JOIN 后首个故障为 00:45:04 的 `NOTIFY_WAIT` 任务超时（60 秒）。`SynchronizePreSubmittedNotifiesLocked` 记录 `waitRet=0, syncRet=107020`，随后注册内存失败。改成两端各一张卡可通过。已定位到通知同步环节，现有证据不足以判断共卡时超时的底层原因。这一项不与单 Provider 单卡、两卡模拟或物理跨机混算。

### 7. 能否改用匿名文件

**可以用普通页匿名 memfd。它能解决这里的大页分配和命名文件锁冲突，但同一节点的第二个 Provider 仍无法入组。** 这里要在独立进程之间共享内存，采用带文件描述符的 `memfd_create` 加共享映射，保留原有 Proxy 获取 fd 的机制。

| 同机两进程，未覆盖节点标识 | 首个阻断点 | 结果 |
|---|---|---|
| 原版 PR，默认大页 memfd | 4 GiB 映射返回 ENOMEM（12） | 未建成池 |
| master 和 PR，禁用 memfd，普通页命名文件 | 已有共享池锁定失败，errno=11 | 未进入拷贝 |
| PR 仅改普通页 memfd | 两份池均建成，第二个 Provider 被 TCP store 拒绝，返回 -402 | 未进入拷贝 |

1. 两台机器预留大页数均为 0。在单机用同一名字单独创建两个普通页 memfd，4 GiB 共享映射得到不同 inode，首尾写入后读回互不影响。该探针只触及首尾，实际数据通路另测。master 的 `hybm_conn_based_provider.cpp:790–828` 使用 `MFD_HUGETLB`。PR 虽已有 `CreateNormalMemfd`，但 `MapProviderShm` 默认要求大页，`MF_HYBM_ENABLE_4K_PAGE` 不会改变这里的选择。
2. 在 `codex/diag-anon` 仅把 `hybm_conn_based_segment.cpp` 的 Provider 调用改成 `HostShmPool::TryMapMemfd(name, localVirtualBase_, options_.size, interleave, false)`，并让 `useHugetlbfs_ = false`，保持 `MF_HOST_SHM_USE_MEMFD=1`。同节点 00:48:23.518539 报 `same node provider conflict, rank=1 rejected, existing provider rank=0`。两版 `smem_group_manager_server.cpp:185–203` 的 `HasSameNodeProvider` 按 nodeKey 检查唯一性，PR 在 `smem_tcp_config_store_server.cpp:1966` 的 JOIN 路径拒绝第二个 Provider。更换名字或匿名化都不会改变该检查。
3. 两个模拟节点各用一张卡时，进程映射显示两份独立的 `rw-s /memfd:memfabric_hybrid_provider_… (deleted)`，Host G2G 152/152。同机采用一个 Provider 和两个 Proxy，1 MiB 读写 2/2。两个 Proxy 的 `MapLocalProviderShmInternal` 均映射 `/proc/275/fd/189`（inode 89122）。全量重跑时三个进程的 `/proc/<pid>/maps` 指向同一个 4 GiB `/memfd:memfabric_hybrid_provider_0 (deleted)`，设备号 00:01，inode 68708。全量扫描中，`D2rH`、`rH2D` 共 38/38 通过，64 MiB 分别为 35.631、28.624 GB/s。退出码为 0，Provider 仍剩 2 个引用。两轮高日志量诊断中途停止，未计入结果。完整扫描用 `ASCEND_GLOBAL_LOG_LEVEL=3` 和 `--log 2`，可见卡为 1、2，`--device 0-1`，预热和拷贝次数与首轮一致。`aproxy3.json` 的 SHA-256 为 `0beb4629578255058dae21eed7ee72e4fabc9d42fde836e0d77a58d77c3e67fc`。
4. 建议将普通页 memfd 作为明确可选策略，或在允许降级且大页不足时回退，同时准确记录实际页类型。若要支持同一节点多个 Provider，还需定义 Proxy 到 Provider 的选择和路由规则。此次未关闭入组检查，也未更改主机大页配置。

### 8. 两台 A5 实机各一张卡

PR 原版分别在两台主机切换到相同提交并按规定顺序构建安装。第二台主机最初有其他任务，待卡空闲并复核后才运行 kernel 和实验。组 0 用主机 A 的 3 卡，组 1 用主机 B 的 1 卡，两个容器内都只向测试进程暴露一张逻辑设备 0。单卡映射容器内照搬宿主机编号，首次导致可见设备下标越界，修正设备可见范围后重测。两端通过主机网络使用相同的 TCP 地址，不设模拟节点标识。

| 原版测试 | 全局 rank | 校验通过 | 两端退出码 | 退出检查 |
|---|---:|---:|---|---|
| 融合 `mfcli` | 2 | 152/152 | 0、0 | 未见引用错误 |
| 独立 `mfcli` | 4 | 38/38 | 0、0 | 每个 Provider 剩 1 |
| 独立 Provider G2G | 2 | 152/152 | 0、0 | 每个 Provider 剩 1 |

两台机器各自设置 `GROUP` 为 0、1，`STORE_HOST` 指向组 0 的可达地址。分别执行两轮，`MODE=standalone` 时用 42203，`MODE=in_process` 时用 42207。两端同时启动，组 0 保存全局矩阵。

```bash
unset TEST_MF_STANDALONE_NODE_GROUP
export MF_HOST_SHM_USE_MEMFD=0 MF_QP_READY_CHECK_TIMEOUT_BASE=25
result=()
if [ "$GROUP" = 0 ]; then result=(--result "$MODE.json"); fi
mfcli benchmark bm --protocol device_urma --deployment-mode "$MODE" \
  --device 0 --group "$GROUP" --ip "tcp://$STORE_HOST:$PORT" \
  --direction all --block-size 256B:64M --warmup-count 5 --copy-count 5 --log 2 "${result[@]}"
```

组 0 与组 1 的 G2G 明细各有 152 条，排序后 SHA-256 相同（`c93b349fe23ebca08ad7ed7809efe602c2b5566a16c4c81180cedda418844d2f`），两端均记录 `TOTAL 152 0` 和 `CLEANED`。跨机完成后已停止两端的测试容器。01:11:51 最后的同机匿名文件容器也已停止，`npu-smi info` 复查未见测试进程。以上跨机测试仅验证两台机器所选卡之间的连接，未覆盖全部卡对、真实跨机 master 或两个实验副本的真实跨机运行。

### 补测版本记录

| 版本 | run 包 SHA-256 |
|---|---|
| PR，跨机组 1 独立构建 | `7059b2ad71735ad743c2b78cb1e81164181c3085b9244948aa468cb7e9d7f739` |
| master，207e0749 | `ab4699754b93924e41f209543935a1eab8298b885b9fe006c63f66fd32ee2ac1` |
| PR 仅改普通页 memfd | `2f031294ed569473cb001aef396bea6e8be260f376d9fe98e732b66605691530` |
| PR 仅改引用释放 | `ba27753118b29ea103c587c3fea100430ce206b31e4b30537953ab10308cb6de` |

## 完整带宽矩阵（GB/s）

### 融合部署 · 同机对端（1–4 卡）

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 256 B | 0.275 | 0.273 | 0.276 | 0.274 | 0.287 | 0.285 | 0.287 | 0.285 |
| 512 B | 0.544 | 0.542 | 0.545 | 0.540 | 0.576 | 0.571 | 0.577 | 0.570 |
| 1 KiB | 1.092 | 1.069 | 1.086 | 1.087 | 1.147 | 1.142 | 1.153 | 1.141 |
| 2 KiB | 2.201 | 2.190 | 2.206 | 2.189 | 2.305 | 2.261 | 2.271 | 2.244 |
| 4 KiB | 4.389 | 4.376 | 4.392 | 4.359 | 4.579 | 4.561 | 4.544 | 4.547 |
| 8 KiB | 8.759 | 8.724 | 8.733 | 8.652 | 9.148 | 9.063 | 9.075 | 9.037 |
| 16 KiB | 17.240 | 17.133 | 17.094 | 16.960 | 18.156 | 17.865 | 17.794 | 17.744 |
| 32 KiB | 34.073 | 33.401 | 27.566 | 26.500 | 35.969 | 33.617 | 33.161 | 32.321 |
| 64 KiB | 65.682 | 38.249 | 30.812 | 29.308 | 68.487 | 38.425 | 38.117 | 37.420 |
| 128 KiB | 120.143 | 41.257 | 32.240 | 31.819 | 125.394 | 41.443 | 41.411 | 40.450 |
| 256 KiB | 167.905 | 42.774 | 33.417 | 32.446 | 174.826 | 43.124 | 43.087 | 42.621 |
| 512 KiB | 187.194 | 43.758 | 34.600 | 33.147 | 189.611 | 43.984 | 43.988 | 43.044 |
| 1 MiB | 193.302 | 44.216 | 34.884 | 33.156 | 196.899 | 44.415 | 44.401 | 43.479 |
| 2 MiB | 212.000 | 45.088 | 35.389 | 33.632 | 215.876 | 45.394 | 45.366 | 44.248 |
| 4 MiB | 219.244 | 45.532 | 35.250 | 34.016 | 230.945 | 45.783 | 45.702 | 44.716 |
| 8 MiB | 227.980 | 45.883 | 35.553 | 34.102 | 235.451 | 46.077 | 46.015 | 45.210 |
| 16 MiB | 229.054 | 45.899 | 35.192 | 34.130 | 238.969 | 46.129 | 46.017 | 45.018 |
| 32 MiB | 227.428 | 45.739 | 35.623 | 34.234 | 238.173 | 46.159 | 46.193 | 45.091 |
| 64 MiB | 235.256 | 45.948 | 35.555 | 33.937 | 235.904 | 46.287 | 46.284 | 45.214 |

### 融合部署 · 双组模拟（1、2 卡和 3、4 卡）

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 256 B | 0.277 | 0.275 | 0.277 | 0.274 | 0.287 | 0.285 | 0.286 | 0.285 |
| 512 B | 0.564 | 0.550 | 0.553 | 0.559 | 0.576 | 0.573 | 0.576 | 0.572 |
| 1 KiB | 1.107 | 1.097 | 1.106 | 1.097 | 1.162 | 1.146 | 1.152 | 1.143 |
| 2 KiB | 2.199 | 2.185 | 2.201 | 2.195 | 2.287 | 2.283 | 2.290 | 2.274 |
| 4 KiB | 4.412 | 4.374 | 4.406 | 4.446 | 4.577 | 4.525 | 4.576 | 4.526 |
| 8 KiB | 8.844 | 8.702 | 8.754 | 8.876 | 9.141 | 9.042 | 9.019 | 9.051 |
| 16 KiB | 17.310 | 17.169 | 17.286 | 17.479 | 18.092 | 17.874 | 18.022 | 17.856 |
| 32 KiB | 34.859 | 33.490 | 33.006 | 32.751 | 35.855 | 33.528 | 29.723 | 29.172 |
| 64 KiB | 66.871 | 38.319 | 37.942 | 37.702 | 68.610 | 38.342 | 33.006 | 32.869 |
| 128 KiB | 120.326 | 41.280 | 40.795 | 40.496 | 124.871 | 41.531 | 34.699 | 34.886 |
| 256 KiB | 172.575 | 42.986 | 42.618 | 42.649 | 178.693 | 43.228 | 35.887 | 36.004 |
| 512 KiB | 188.168 | 43.900 | 43.854 | 43.726 | 191.116 | 44.178 | 36.324 | 36.518 |
| 1 MiB | 195.929 | 44.322 | 44.155 | 44.154 | 200.853 | 44.542 | 36.731 | 36.609 |
| 2 MiB | 208.287 | 45.223 | 44.912 | 45.144 | 215.410 | 45.393 | 37.196 | 37.331 |
| 4 MiB | 226.349 | 45.692 | 45.143 | 45.498 | 229.215 | 45.878 | 37.497 | 37.339 |
| 8 MiB | 224.709 | 45.980 | 45.713 | 45.702 | 235.319 | 46.068 | 37.413 | 37.706 |
| 16 MiB | 227.209 | 46.097 | 45.500 | 45.841 | 232.731 | 46.186 | 37.873 | 37.521 |
| 32 MiB | 235.735 | 46.077 | 45.581 | 45.750 | 235.024 | 46.335 | 37.486 | 37.510 |
| 64 MiB | 233.384 | 46.167 | 45.697 | 45.924 | 238.364 | 46.305 | 37.486 | 37.898 |

### 融合部署 · 本地（1–4 卡）

| 块大小 | LD2LH | LH2LD |
| --- | ---: | ---: |
| 256 B | 0.051 | 0.058 |
| 512 B | 0.104 | 0.116 |
| 1 KiB | 0.202 | 0.219 |
| 2 KiB | 0.423 | 0.434 |
| 4 KiB | 0.830 | 0.876 |
| 8 KiB | 1.683 | 1.818 |
| 16 KiB | 3.239 | 3.585 |
| 32 KiB | 6.483 | 7.302 |
| 64 KiB | 13.089 | 14.430 |
| 128 KiB | 24.100 | 26.127 |
| 256 KiB | 33.030 | 33.589 |
| 512 KiB | 39.482 | 40.058 |
| 1 MiB | 43.632 | 43.622 |
| 2 MiB | 46.208 | 46.384 |
| 4 MiB | 47.498 | 47.429 |
| 8 MiB | 48.012 | 48.298 |
| 16 MiB | 48.516 | 48.646 |
| 32 MiB | 49.594 | 49.540 |
| 64 MiB | 49.666 | 49.679 |

### 独立部署 · 同机和双组模拟

| 块大小 | 同机四卡 D2rH | 同机四卡 rH2D | 双组 D2rH | 双组 rH2D | 同机六卡 D2rH | 同机六卡 rH2D |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 256 B | 0.051 | 0.052 | 0.280 | 0.279 | 0.051 | 0.053 |
| 512 B | 0.102 | 0.103 | 0.559 | 0.559 | 0.106 | 0.104 |
| 1 KiB | 0.216 | 0.201 | 1.114 | 1.113 | 0.210 | 0.214 |
| 2 KiB | 2.137 | 2.108 | 2.225 | 2.214 | 2.125 | 2.081 |
| 4 KiB | 4.245 | 4.181 | 4.460 | 4.485 | 4.220 | 4.153 |
| 8 KiB | 8.379 | 8.198 | 8.905 | 8.812 | 8.345 | 8.203 |
| 16 KiB | 17.070 | 16.639 | 17.593 | 17.334 | 16.867 | 16.302 |
| 32 KiB | 30.152 | 24.774 | 31.497 | 31.051 | 23.593 | 22.449 |
| 64 KiB | 32.540 | 26.246 | 35.655 | 35.073 | 25.208 | 24.795 |
| 128 KiB | 33.660 | 27.417 | 38.047 | 37.630 | 25.403 | 25.052 |
| 256 KiB | 34.193 | 27.704 | 39.560 | 39.026 | 26.050 | 25.399 |
| 512 KiB | 34.467 | 27.919 | 40.291 | 39.879 | 28.776 | 25.680 |
| 1 MiB | 33.970 | 28.364 | 40.584 | 40.125 | 24.998 | 25.822 |
| 2 MiB | 34.874 | 28.393 | 41.317 | 41.020 | 27.054 | 26.460 |
| 4 MiB | 34.340 | 28.511 | 41.605 | 41.174 | 25.756 | 25.987 |
| 8 MiB | 35.037 | 28.460 | 41.974 | 41.522 | 25.964 | 25.914 |
| 16 MiB | 34.461 | 28.556 | 42.099 | 41.532 | 27.298 | 26.680 |
| 32 MiB | 34.778 | 28.659 | 42.118 | 41.208 | 25.907 | 26.764 |
| 64 MiB | 34.798 | 28.433 | 42.047 | 41.547 | 26.705 | 26.762 |

### 两台 A5 实机 · 每台一张卡

前八列是融合部署，最后两列是独立部署，均为组 0 汇总结果。

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H | 独立 D2rH | 独立 rH2D |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.288 | 0.288 | 0.289 | 0.287 | 0.274 | 0.272 | 0.273 | 0.272 | 0.279 | 0.278 |
| 512 B | 0.571 | 0.567 | 0.570 | 0.566 | 0.553 | 0.548 | 0.550 | 0.545 | 0.557 | 0.556 |
| 1 KiB | 1.137 | 1.131 | 1.133 | 1.124 | 1.104 | 1.092 | 1.104 | 1.094 | 1.123 | 1.105 |
| 2 KiB | 2.303 | 2.292 | 2.299 | 2.286 | 2.214 | 2.193 | 2.196 | 2.193 | 2.214 | 2.213 |
| 4 KiB | 4.601 | 4.570 | 4.559 | 4.559 | 4.405 | 4.359 | 4.387 | 4.365 | 4.441 | 4.389 |
| 8 KiB | 9.150 | 9.078 | 9.112 | 9.049 | 8.752 | 8.668 | 8.697 | 8.682 | 8.789 | 8.660 |
| 16 KiB | 18.128 | 17.964 | 18.051 | 17.910 | 17.243 | 17.068 | 17.203 | 17.118 | 17.449 | 17.235 |
| 32 KiB | 35.953 | 33.520 | 32.904 | 32.057 | 34.308 | 33.524 | 33.399 | 32.512 | 32.890 | 31.690 |
| 64 KiB | 69.147 | 38.300 | 37.670 | 37.344 | 65.422 | 38.341 | 38.220 | 37.522 | 37.766 | 36.232 |
| 128 KiB | 125.211 | 41.356 | 40.989 | 40.542 | 118.483 | 41.320 | 41.377 | 40.770 | 40.919 | 39.083 |
| 256 KiB | 169.865 | 42.995 | 42.867 | 42.483 | 172.974 | 42.833 | 42.959 | 42.583 | 42.622 | 40.853 |
| 512 KiB | 187.401 | 43.838 | 43.713 | 43.431 | 189.438 | 43.955 | 43.876 | 43.597 | 43.551 | 41.185 |
| 1 MiB | 193.736 | 44.335 | 44.243 | 44.005 | 194.557 | 44.160 | 44.273 | 44.288 | 44.005 | 42.322 |
| 2 MiB | 211.172 | 45.173 | 44.979 | 44.791 | 214.556 | 45.072 | 45.183 | 45.130 | 44.909 | 43.632 |
| 4 MiB | 224.155 | 45.451 | 45.533 | 45.283 | 226.161 | 45.482 | 45.392 | 45.605 | 45.470 | 43.206 |
| 8 MiB | 225.425 | 45.854 | 45.690 | 45.641 | 231.098 | 45.793 | 45.848 | 45.493 | 45.812 | 43.233 |
| 16 MiB | 228.023 | 46.040 | 45.749 | 45.544 | 236.292 | 45.756 | 46.042 | 45.786 | 45.988 | 43.087 |
| 32 MiB | 232.028 | 45.957 | 45.838 | 45.757 | 241.229 | 45.830 | 45.899 | 45.899 | 45.967 | 43.920 |
| 64 MiB | 234.767 | 46.085 | 45.956 | 45.670 | 237.829 | 44.361 | 46.039 | 45.922 | 46.131 | 43.901 |

## 结果校验记录

对每份结果核对了源码提交、A5 标识、模式、协议、预热和拷贝次数、方向集合、19 档块大小和批次。方向与块大小的组合无缺失、无重复，所有带宽均为有限正数。下列 SHA-256 对应测试目录中的原始 JSON，表格保留三位小数。时间为北京时间。

| 结果 | 生成时间 | 全局 / 每组 rank 数 | 测点 | SHA-256 |
|---|---|---:|---:|---|
| f2.json | 12-25 00:02:32 | 4 / 4 | 152 | `0a005f9ec2e6ac278c74061281b4ae1e90fb5475382e1d656a4f5c4e867117f2` |
| fx.json | 12-24 23:56:32 | 4 / 2 | 152 | `29888e3571b17f771ef12651dc03a48e067768af42ad2531fd2ca3c9b9894cb7` |
| fl.json | 12-25 00:00:29 | 4 / 4 | 38 | `fcaefbaf9f994ac7b62e43dec433a243e38fe5fd85781c13e2338b9d667fb340` |
| s3.json | 12-25 00:04:49 | 5 / 5 | 38 | `6371b7963dbf263ac1d7b663918e2002b6eb40224c73dade6a34ef7324c5a140` |
| sx.json | 12-24 23:57:57 | 6 / 3 | 38 | `1d84afdea098dbb0125373cc99fc97585f16cf0ff5d4584f98721bcfaed87c6f` |
| s2.json | 12-24 23:54:31 | 7 / 7 | 38 | `b3f340c2398f1810d3b1c0a601f795b619acadf13c15efa55dcdfd7a85620e7a` |
| xstand.json | 12-25 00:56:29 | 4 / 2 | 38 | `5016013fc7f5c008ef7abface7b164bdefd15c674970822e3aee3a4e537e8f15` |
| xfuse.json | 12-25 01:00:31 | 2 / 1 | 152 | `427d2781a1f80042ea5b950a3392408187823e5f3baa7fa5b9a3501937a9ac54` |

</details>

