# A5 上 memfabric_hybrid PR #1949 正常拷贝验证

2026-12-29（北京时间） · [PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · [实测 455d7fe5](https://gitcode.com/Ascend/memfabric_hybrid/commit/455d7fe529434ca40465836beee6a2bf08b7c036) · [上轮 2a14bbcd 完整记录](https://github.com/nbbb24/tests/blob/0b65dfbbc9a629360475b82a8ddb8105e974eb2c/2026-12-24/a5-pr1949-benchmark.md)

**同机 Provider 与 Proxy 走 HOST_SHM，未创建本机 URMA 数据通道。** 在两台 A5 上分别单独运行，独立部署的单卡和双卡都跑通了。上一轮单卡 Prepare 返回 -101、双卡等待本机对端返回 -7 的问题均未复现。双机各一卡和各两卡也通过。**仍有两项问题，Provider G2G 批量拉取失败，独立部署反初始化时设备引用未归零。**

## 同机为什么无需建链

上轮建议恢复双端本机建链有误，现予更正。旧版本中 Proxy 跳过本机 Provider，Provider 仍可能等本机 Proxy。正确做法是两端都跳过本机共享内存对端的 URMA 准备和连接。

- 本轮代码在[导入节点身份](https://gitcode.com/Ascend/memfabric_hybrid/blob/455d7fe529434ca40465836beee6a2bf08b7c036/src/hybm/csrc/entity/hybm_entity_default.cpp#L980)时用 `IsSameNodeShmPath` 标记 `localShmPeer`，在[准备传输](https://gitcode.com/Ascend/memfabric_hybrid/blob/455d7fe529434ca40465836beee6a2bf08b7c036/src/hybm/csrc/entity/hybm_entity_default.cpp#L939)、[导入传输密钥](https://gitcode.com/Ascend/memfabric_hybrid/blob/455d7fe529434ca40465836beee6a2bf08b7c036/src/hybm/csrc/entity/hybm_entity_default.cpp#L1759)及[连接对端](https://gitcode.com/Ascend/memfabric_hybrid/blob/455d7fe529434ca40465836beee6a2bf08b7c036/src/hybm/csrc/entity/hybm_entity_default.cpp#L910)时跳过相应本地对端。
- 两台各测一组，单卡各记录 1 次 `mapped provider shm`，双卡各记录 2 次。四次运行中 `device_urma created channels`、`device_urma Prepare success`、`HcommChannelGetStatus` 均为 0 次。SMEM 的 `OnEstablishConnection` 包含控制面处理，仅凭该回调不能判断建立了 URMA 通道。
- 真实双机每组一卡时，A 组 rank 0、1 创建通道的目标只包含 2、3，B 组反向只包含 0、1。每组两卡时，A 组只指向 3、4、5，B 组只指向 0、1、2。本组仍各映射 1 或 2 份共享内存。同机模拟两组时也只向另一组建通道。

## 独立部署

`--direction all` 在此配置下展开为 D2rH 和 rH2D。每组一个 Provider，每卡一个 Proxy。带宽取主组 64 MiB 的 GB/s，引用数取每组 Provider 反初始化时的日志。

| 场景 | 测点 | D2rH | rH2D | 剩余引用 |
|---|---:|---:|---:|---:|
| A 单卡 | 38/38 | 39.499 | 21.670 | 1 |
| B 单卡 | 38/38 | 37.043 | 21.043 | 1 |
| A 双卡 | 38/38 | 32.539 | 18.834 | 2 |
| B 双卡 | 38/38 | 34.436 | 25.561 | 2 |
| B 同机两组各一卡 | 38/38 | 40.836 | 28.465 | 各 1 |
| A 同机两组各两卡 | 38/38 | 40.873 | 27.358 | 各 2 |
| 真实双机各一卡 | 38/38 | 42.178 | 22.048 | 各 1 |
| 真实双机各两卡 | 38/38 | 43.656 | 23.322 | 各 2 |

## 融合部署

A 单卡本地 LD2LH、LH2LD 共 38/38，64 MiB 分别为 48.446、49.272 GB/s。其余场景使用 `all`，下表为主组 64 MiB 带宽（GB/s）。

| 场景 | 测点 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A 同机双卡 | 152/152 | 51.070 | 46.119 | 26.558 | 26.565 | 51.330 | 42.076 | 43.994 | 40.947 |
| A 同机两组各一卡 | 152/152 | 51.228 | 46.124 | 26.839 | 27.197 | 50.809 | 43.099 | 44.533 | 41.797 |
| 真实双机各一卡 | 152/152 | 46.414 | 46.294 | 22.485 | 21.728 | 46.278 | 35.708 | 37.880 | 35.498 |

## Provider 之间的 G2G

每组只有一个 Provider。B 上用两个不同的模拟节点身份，另在 A、B 上用真实节点身份复测。按上轮同节点限制，未把同机两个模拟身份计为同一节点的两个 Provider。

| 发起方式 | 同机模拟 | 真实双机 |
|---|---:|---:|
| 单次推送 | 38/38 | 38/38 |
| 单次拉取 | 38/38 | 38/38 |
| 批量推送 | 38/38 | 38/38 |
| 批量拉取 | 0/38 | 0/38 |
| 合计 | 114/152 | 114/152 |

用 BM Python 的 `copy_data` 和 `copy_data_batch`，池为 4 GiB DRAM，56 位 GVA。每种方式两个方向各 19 档，单次一块，批量两块。每档两轮随机数据，每轮连续复制 5 次后逐字节校验，并检查前后各 64 B 保护区。遇错停止该档，两侧日志按同一用例合并。

两种环境均从 256 B 开始，批量拉取全部在第 0 项返回 `BM_INVALID_PARAM (-2)`，每种环境各 76 个目标块均保持原值，保护区完整。两端完成清理，测试进程均因存在失败项返回 1。

[BuildUrmaProviderBatch](https://gitcode.com/Ascend/memfabric_hybrid/blob/455d7fe529434ca40465836beee6a2bf08b7c036/src/hybm/csrc/entity/hybm_entity_default.cpp#L1411) 只接受本地源和远端目的，目的端发起拉取时，远端源地址无法通过第一项检查。建议复用[单次拷贝的读写判定](https://gitcode.com/Ascend/memfabric_hybrid/blob/455d7fe529434ca40465836beee6a2bf08b7c036/src/hybm/csrc/entity/hybm_entity_default.cpp#L1273)，按读写方向、远端 rank 分组，校验源和目的的完整地址范围，再派发读或写。若接口只支持推送，需明确文档和错误提示。

## 反初始化时的设备引用

[此前的 master 207e0749 对照](https://github.com/nbbb24/tests/blob/1b8b370639ef021c73dad1ee73c295d65c63715f/2026-12-24/a5-pr1949-benchmark.md) 已复现单卡剩 1、双卡剩 2，说明此现象早于 PR #1949。该记录还显示此前独立修复副本双卡连续三轮归零。本轮未重跑 master。成功的独立部署 benchmark 每组单卡剩 1、双卡剩 2。G2G 显式退组和销毁后每端也剩 1。两台机器测试结束后均未发现本轮残留 NPU 进程。

双卡日志显示设备 0 执行一次 `aclrtResetDevice` 后该线程该设备仍有 1 个引用，随即 `hybm_uninit` 报全局剩余 2 个。[设备记账](https://gitcode.com/Ascend/memfabric_hybrid/blob/455d7fe529434ca40465836beee6a2bf08b7c036/src/hybm/csrc/under_api/vendor/ascend/ascend_api_impl.cpp#L230) 按线程和设备累加，[内存段强制设置设备](https://gitcode.com/Ascend/memfabric_hybrid/blob/455d7fe529434ca40465836beee6a2bf08b7c036/src/hybm/csrc/mm/hybm_mem_segment.cpp#L395) 会新增引用，[反初始化](https://gitcode.com/Ascend/memfabric_hybrid/blob/455d7fe529434ca40465836beee6a2bf08b7c036/src/hybm/csrc/hybm_entry.cpp#L138) 只对初始设备执行一次 ResetDevice 就检查全局计数。现有日志不能逐笔确定所有引用的获取点。建议在相关资源释放后，由持有线程按设备归还本库取得的引用，并增加同进程反复初始化和反初始化后计数为零的断言。

## 复测条件

- A、B 均为 Ascend950DT，驱动 26.3.0.b081，CANN 9.3.0.P253。按顺序切到 PR 提交、执行 `bash script/build_and_pack_run.sh`、执行 `bash output/memfabric_hybrid-*.run`、执行 `mfcli kernel install` 和 `mfcli kernel info`，最后在容器内测试。未改产品代码，未注入故障。
- 仅使用健康空闲卡。B 的一次双卡试跑因监控发现未识别进程中止，该轮已排除，表中为重新检查空闲后完整复测的结果。容器使用主机网络供 UB 枚举，单机用回环地址。独立部署设置 `MF_HOST_SHM_USE_MEMFD=0` 使用命名共享内存，未覆盖默认大页 memfd。独立部署同机模拟用 `TEST_MF_STANDALONE_NODE_GROUP=0/1` 区分节点。
- 公共命令为 `mfcli benchmark bm --log 0 --protocol device_urma --block-size 256B:64M --batch-size 2 --warmup-count 5 --copy-count 5`。按表选择 `--deployment-mode standalone` 或 `in_process`，`--device 0` 或 `0-1`，融合单卡为 `--direction local`，其余为 `--direction all`。双组各指定 `--group 0` 或 `1`、共同的 `--ip` 和对应的网络地址。
- Benchmark 按主组 JSON 核对提交、参数、进程返回码、每方向 19 档及正有限带宽。对端输出未重复计数。表内数据用于功能验证，不作性能基线。逐字节校验仅用于另测的 Provider G2G。未跑本提交全量 UT。
