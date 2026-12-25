# A5 上 memfabric_hybrid PR #1949 的 BM 拷贝验证

[GitCode PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · [ef3e8976](https://gitcode.com/Ascend/memfabric_hybrid/commit/ef3e8976d826353b2430a83edb15342e06877a0f) · 2026-12-26（北京时间）

**两种部署的 mfcli 测点均通过。独立部署使用命名共享文件。Provider 之间的批量拉取仍全部失败。** 与上版 `329af015` 相比，原版 UT 已能编译，新增的排空等待用例通过。常规独立部署的设备引用问题仍可复现，master 上也存在。

[查看上版完整报告和历次对照](https://github.com/nbbb24/tests/blob/a3f05be64b052fa645ebed7721d91d7bdafa7974/2026-12-24/a5-pr1949-benchmark.md)

## mfcli 结果

| 场景 | 融合部署 | 独立部署 |
|---|---:|---:|
| 单卡（融合另测 local） | 38/38 | 38/38 |
| 同机双卡 | 152/152 | 38/38 |
| 同机分两组模拟跨机 | 152/152 | 38/38 |
| 真实跨机 1+1 | 152/152 | 38/38 |
| 真实跨机 2+2 | 152/152 | 38/38 |
| **合计** | **646/646** | **190/190** |

各组均正常退出。融合 all 包括 D2rD、D2rH、H2rD、H2rH、rD2D、rH2D、rD2H、rH2H，local 包括 LD2LH、LH2LD。独立 all 包括 D2rH、rH2D。按方向和 19 档块大小逐项检查结果，未发现缺项、重复、非有限或非正带宽。双组按汇总结果计一次。单独的 Provider 间数据校验见下文。

**复现方式。** 每台先切换到上述提交对应的分支，依次执行 `bash script/build_and_pack_run.sh`、`bash output/memfabric_hybrid-…run`、`mfcli kernel install --soc-version A5` 和 `mfcli kernel info`，核对版本后再运行 benchmark。本轮使用原版产品和测试源码。

```bash
mfcli benchmark bm --protocol device_urma --deployment-mode in_process \
  --device 0-1 --direction all --block-size 256B:64M --warmup-count 5 --copy-count 5

MF_HOST_SHM_USE_MEMFD=0 mfcli benchmark bm --protocol device_urma --deployment-mode standalone \
  --device 0-1 --direction all --block-size 256B:64M --warmup-count 5 --copy-count 5
```

以上展示核心参数。单卡用 `--device 0`，融合单卡指定 `--direction local`。双组指定共同的 `--ip`，分别传 `--group 0` 和 `--group 1`，每组仅使用分配给自己的空闲设备。

**两项额外验证未计入上表。**

- 原版默认大页 memfd 在没有可用预留大页时无法启动。失败点在 `hybm_host_shm_util.cpp` 的 `TryMapMemfd`，发生在拷贝之前。关闭 memfd 后走命名共享文件。上版普通页匿名 memfd 独立副本通过 38/38，本轮没有将这项改动带入原版。
- 另一次单卡 1 MiB 验证完成 2/2，但本地 URMA 通道建链超时，`hybm_local_copy_wrapper.cpp` 切换到 ACL。结果文件仍标记为请求的协议。现有证据无法进一步区分地址选择、链路或驱动原因。

## Provider 之间的 G2G

独立部署的 mfcli 由 Proxy 发起。另用两个 Provider 直接调用 `copy_data` 和 `copy_data_batch`，按两个发起端、两种方向、单笔与批量、19 档大小共 152 项检查数据与保护区。每个组合只统计一次。

| 组别 | 单次推送 | 单次拉取 | 批量推送 | 批量拉取 | 合计 |
|---|---:|---:|---:|---:|---:|
| 同机 1+1 | 38/38 | 38/38 | 38/38 | 0/38 | 114/152 |
| 同机 2+2 | 38/38 | 38/38 | 38/38 | 0/38 | 114/152 |
| 跨机 1+1 | 38/38 | 38/38 | 38/38 | 0/38 | 114/152 |
| 跨机 2+2 | 38/38 | 38/38 | 38/38 | 0/38 | 114/152 |

**根因。** 每组两个方向的批量拉取全部返回 `BM_INVALID_PARAM`（−2）。`hybm_entity_default.cpp:1322` 的 `BuildUrmaProviderBatch` 要求源在本地、目标在远端，拉取时远端源地址在下发前就被拒绝。成功项未发现数据不一致。两端均执行清理，子进程因失败项退出 1。此次对 `BuildHostComboCopyGroupMaps` 地址窗口初始化和 `UnmapRank` 传参的调整没有改动这条检查。

如需支持批量拉取，建议按读写方向分别校验完整的本地及远端范围，按对端和方向分组，向传输层下发读操作。补充纯拉取、混合方向、越界和未导入对端用例。此方案待验证。

## 设备引用与 master 对照

**引用未归零早于 #1949。** [master 207e0749](https://gitcode.com/Ascend/memfabric_hybrid/commit/207e07494fe56e4f14f14d0da431177d4f608d11) 未更新，沿用此前同参实测。常规独立部署单卡剩 1、双卡剩 2，与本轮 PR 一致。两版的 `hybm_gva.cpp`、`hybm_mem_segment.cpp`、`ascend_api_impl.cpp` 和 `hybm_entry.cpp` 均无差异。

每端在同一进程内连续三轮执行 BM 初始化、建池入组、1 MiB G2G、退组销毁、反初始化。两个进程的计数一致。每轮 G2G 均为 6/8，失败项仍为批量拉取。

| 每端设备数 | 初始化标志 | 第 1 轮剩余 | 第 2 轮剩余 | 第 3 轮剩余 |
|---|---|---:|---:|---:|
| 1 | 默认 | 1 | 1 | 1 |
| 1 | 显式 Provider | 0 | 0 | 0 |
| 2 | 默认 | 2 | 3 | 4 |
| 2 | 显式 Provider | 1 | 2 | 3 |

`SetDevice` 实际设卡成功后，库按线程和设备记录引用。显式设置 `SMEM_BM_FLAG_PROVIDER` 跳过初始设卡，内存段仍会强制设卡，多卡时还会切换设备。`hybm_entry.cpp:140` 最后只对初始设备调用一次 `ResetDevice`。双卡每轮都少归还第二张卡的一次引用。单次归还逻辑可追溯到 [3d6bc7e2](https://gitcode.com/Ascend/memfabric_hybrid/commit/3d6bc7e2c0f308a92c4be0f6adc5f54b06b1026f)。计数反映反初始化时库内的设备引用。进程退出后复查测试卡，未见残留测试进程。

**建议修复。** 在释放依赖设备的流和缓冲区后、卸载库前，各线程按设备逐次归还本库持有的引用，检查每次归还结果，最后核对总数。此前仅修改引用归还的独立副本，单卡和双卡均归零，双卡三轮为 0 → 0 → 0。此修复不改变批量拉取的结果。

## 定向 UT

8 个文件共 616 项，**通过 608，失败 2，跳过 6**。该结果仅覆盖所选范围。上版 `Result` 类型歧义已由 `1774388f` 修复，`StandaloneRemoveWaitsForPendingTransfers`、同名池替换后重新映射、地址分类、批量范围检查和退组确认相关用例通过。两个失败与上轮限定类型后的结果一致。

- `RemoteIoAndSynchronizeUseDeviceKernel` 对无参的 `GetThreadAclStream()` 加了参数匹配约束。建议去掉该约束，保留次数和返回值校验。
- `FreeSwapMemoryFreesAfterCloseAndRetainsWhenStillRegistered` 期望释放一次，实际统计三次。当前钩子也统计了其他缓冲区的释放，建议按 swap 地址单独计数。现有结果不足以说明同一地址被重复释放。
