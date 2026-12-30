# PR #1949 · A5 Device URMA 与 A2 Device RDMA 验证

2026-12-30 · [PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · [上一轮完整报告](https://github.com/nbbb24/tests/blob/960735412fae3147e3c5fe9c6b90d0c1d2a2ba9a/2026-12-30/a5-pr1949-benchmark.md)

## A5 · Device URMA · [92237558](https://gitcode.com/Ascend/memfabric_hybrid/commit/92237558c8909b7a848cbd843aba37e450c7a52d)

**同机双卡确认通过 Device URMA 建链和读写。** 物理 3、4 号卡交叉建链，Provider 及两个 Proxy 均未映射共享池文件，读写走 URMA。独立部署 76/76、融合部署 342/342，共 418/418 个拷贝测点通过。定向单测 163/163 通过。

默认配置已能在无预留大页的环境完成建池和拷贝。Provider 退出时仍有 2 个设备引用未归还。独立部署按每端双卡验收。A5 双端为单机模拟，未验证两台 A5 的真实网络。下方 A2 结果沿用 7661a5bd 的实测数据。

| 场景 | 通过测点 | 64 MiB 写入 / 读取（GB/s） |
|---|---:|---:|
| 同机独立，双卡 | 38/38 | 46.422 / 32.263 |
| 模拟双端独立，每端双卡 | 38/38 | 46.244 / 31.809 |
| 同机融合 | 152/152 | 45.538 / 35.595 |
| 模拟双端融合 | 152/152 | 46.501 / 36.971 |
| 融合本地读写 | 38/38 | 49.649 / 49.730 |

每个方向 19 档。独立部署的 all 覆盖 D2rH 和 rH2D，融合部署的 all 覆盖 8 个对端方向，另以 local 补测 LD2LH、LH2LD。表中写入和读取分别采用 D2rH、rH2D，本地组采用 LD2LH、LH2LD。完整扫描要求所有参与端均返回 0，汇总 JSON 的提交、协议、配置及测点集合一致，带宽为正且有限。2 MiB 单独诊断不计入 418 个测点。

双端模拟中，`cdef4link0.log` 和 `cdef4link1.log` 显示四个 Proxy（rank 1、2、4、5）分别与两个 Provider（rank 0、3）建链，并各自导入两份 4 GiB 内存。

### 默认建池已恢复

上轮 `5a77c83c` 在同一台机器上创建 4 GiB 的大页 memfd 池失败，必须设置 `MF_HOST_SHM_USE_MEMFD=0` 才能继续。本轮未设置该变量。内核仍显示 `HugePages_Total=0`、`HugePages_Free=0`、`Hugepagesize=2048 kB`。

- 新版本在[独立部署且只启用 Device URMA](https://gitcode.com/Ascend/memfabric_hybrid/blob/92237558c8909b7a848cbd843aba37e450c7a52d/src/hybm/csrc/mm/hybm_conn_based_segment.h#L94) 时跳过 [MapProviderShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/92237558c8909b7a848cbd843aba37e450c7a52d/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L174)。Provider 走 DRAM 切片分配，Proxy [按 PeerSlice 导入](https://gitcode.com/Ascend/memfabric_hybrid/blob/92237558c8909b7a848cbd843aba37e450c7a52d/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L460)，[预检接受多卡传输键](https://gitcode.com/Ascend/memfabric_hybrid/blob/92237558c8909b7a848cbd843aba37e450c7a52d/src/hybm/csrc/entity/hybm_entity_default.cpp#L1700)。
- `tracepair.log` 16:25:41.605078 记录大页 mmap 返回 errno 12，16:25:41.649768 已成功分配 4294967296 B 的切片。随后 HCCL 的 UB 注册日志给出一致的地址和大小。[AllocMemory](https://gitcode.com/Ascend/memfabric_hybrid/blob/92237558c8909b7a848cbd843aba37e450c7a52d/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L720) 在大页失败后仍可继续分配，Ascend 950 的 HAL 分支使用普通页。这次警告没有中断建池。该结论只适用于本轮纯 Device URMA 配置。

### 仍存在的退出清理问题

同机全量扫描、2 MiB 诊断、模拟双端的两个 Provider 分别在 16:25:21、16:25:47、16:27:53、16:27:54 报 `hybm uninit finished with outstanding device refs: 2`。各进程返回码均为 0。

诊断中 Provider 主线程 368611 依次成功绑定逻辑设备 0、0、1。退出时只归还一次设备 0，记录 `remain: 1`。[设备绑定](https://gitcode.com/Ascend/memfabric_hybrid/blob/92237558c8909b7a848cbd843aba37e450c7a52d/src/hybm/csrc/under_api/vendor/ascend/ascend_api_impl.cpp#L230) 维护线程内分设备计数和全局未归还计数，[独立部署初始化](https://gitcode.com/Ascend/memfabric_hybrid/blob/92237558c8909b7a848cbd843aba37e450c7a52d/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L508) 会切换设备。[hybm_uninit](https://gitcode.com/Ascend/memfabric_hybrid/blob/92237558c8909b7a848cbd843aba37e450c7a52d/src/hybm/csrc/hybm_entry.cpp#L138) 只对初始设备执行一次 ResetDevice，未配平多次绑定。应对实际新增的引用按持有线程和设备配对释放。该错误发生在拷贝完成后的清理阶段。

### 同机双卡的建链和拷贝证据

`stdefault.log` 中三方节点身份均为 127.0.0.1，协议为 UBC_CTP。16:24:51，两个 Proxy 为 peer 0 各创建一个通道，Provider 为 peer 1 和 2 分别创建通道。四次 [Prepare](https://gitcode.com/Ascend/memfabric_hybrid/blob/92237558c8909b7a848cbd843aba37e450c7a52d/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1988) 均成功。两个 Proxy 随后分别[导入 4 GiB 内存](https://gitcode.com/Ascend/memfabric_hybrid/blob/92237558c8909b7a848cbd843aba37e450c7a52d/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1920)并更新成功。

| 角色 | PID | 物理卡 | 对端 rank | 进程映射的池文件 |
|---|---:|---|---|---|
| Provider rank 0 | 360236 | 3、4 | 1、2 | 无 |
| Proxy rank 1 | 360237 | 3 | 0 | 无 |
| Proxy rank 2 | 360238 | 4 | 0 | 无 |

`pool-maps.log` 记录了 16:24:51 从本轮三个进程 `/proc/<pid>/maps` 读取的结果。三个进程均未映射 `/dev/shm/memfabric_hybrid_provider_*`。

另以相同卡组、2 MiB 块、`--log 0` 和 `ASCEND_GLOBAL_LOG_LEVEL=1` 采集 `tracepair.log` 以及 `plog/tracepair/debug/plog/`。按 HCCL 的 `AicpuTsUrmaChannel::ParseInputParam` 和 `end recv Finish Msg` 核对实际物理卡。

| 角色 | PID | 物理卡连接方向 | 收到 Finish 的时间 |
|---|---:|---|---|
| Proxy rank 1 | 368612 | 3 → 4 | 16:25:43.221207 |
| Proxy rank 2 | 368613 | 4 → 3 | 16:25:44.549754 |
| Provider rank 0 | 368611 | 4 → 3 | 16:25:43.333481 |
| Provider rank 0 | 368611 | 3 → 4 | 16:25:44.753615 |

两个 Proxy 的单次拷贝日志均有 LD → RH、RH → LD 两种 [CopyURMA](https://gitcode.com/Ascend/memfabric_hybrid/blob/92237558c8909b7a848cbd843aba37e450c7a52d/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L365) 记录，分别调用 WriteRemote、ReadRemote。每次长度是 134217728 字节。

两个 Proxy 每方向各 10 批，每批 64 块。全部 40 条 `BatchDataCopy` 记录均为 `localGroups=0, remoteGroups=1`。[BatchCopyData](https://gitcode.com/Ascend/memfabric_hybrid/blob/92237558c8909b7a848cbd843aba37e450c7a52d/src/hybm/csrc/entity/hybm_entity_default.cpp#L1430) 设置远端组策略为 EXCLUDE，[GetPrioritedDataOperators](https://gitcode.com/Ascend/memfabric_hybrid/blob/92237558c8909b7a848cbd843aba37e450c7a52d/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L484) 移除 HOST_SHM。这里的 remote 指传输分组，进程仍在同一台机器上。诊断未出现 Proxy 映射本地池或回退 ACL 的记录。

### 定向单测

新增的 `PureUrmaExchangesDramSlicesWithoutSharedMemory` 以及本次修改的多卡内存键、单次与批量拷贝测试均通过。

独立源码副本按项目锁定版本初始化 GoogleTest 和 MockCPP。使用 DEBUG、BUILD_UT=ON、BUILD_OPEN_ABI=ON、BUILD_HCOM=OFF、BUILD_PYTHON=OFF，测试环境只用模拟驱动。以下 163 个用例全部通过，完整结果保存在测试目录的 `unit/results.xml`。

| 测试套件 | 通过 | 覆盖重点 |
|---|---:|---|
| DeviceUrmaTransportManagerTest | 123 | 同卡过滤、端点注册失败回滚、设备内核提交和同步 |
| MultiDeviceTransportManagerTest | 17 | 多卡传输和内存注册 |
| HybmEntityDefaultTest | 14 | URMA、Proxy 地址判定与 SHM 选择 |
| HybmConnBasedSegmentTest | 9 | URMA 注册、显式 SHM 配置与映射生命周期 |

实机的 [端点匹配](https://gitcode.com/Ascend/memfabric_hybrid/blob/92237558c8909b7a848cbd843aba37e450c7a52d/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L324) 在 16:25:41 记录了四次 `match count=0`，涉及 localId 3 和 4。该拓扑先在端点解析时排除了无自环的候选，最终建立交叉连接。单测 `StandaloneSkipsSamePhysicalDeviceOnSameNode` 使用可以解析的同卡端点，直接命中 [CanConnectPeerLocked](https://gitcode.com/Ascend/memfabric_hybrid/blob/92237558c8909b7a848cbd843aba37e450c7a52d/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L844) 的同卡过滤条件。

```bash
./test_memfabric --gtest_filter='DeviceUrmaTransportManagerTest.*:HybmEntityDefaultTest.*Urma*:HybmEntityDefaultTest.ProxyExcludesShm*:HybmConnBasedSegmentTest.*Urma*:HybmConnBasedSegmentTest.StandaloneSameNodeTransportHonorsExplicitShm:HybmConnBasedSegmentTest.RemoteProviderVaRegistrationFollowsImportLifetime:MultiDeviceTransportManagerTest.*'
```

### A5 复现步骤

单台 Ascend 950DT，驱动 26.3.0.b050、CANN 9.3.0.P253、Python 3.12.13、GCC 12.3.1、MemFabric Hybrid 1.6.0。采用新源码副本和独立安装目录。16:23:29 切分支，16:23:31–16:24:04 构建，16:24:08 完成 run 安装，16:24:34 完成 kernel 安装和检查。VERSION 与汇总 JSON 的提交号均与 PR 一致。下列命令使用工作目录内的私有 CANN 配置和算子目录。

```bash
W=/home/sxy/pr1949-9223755-link1230
P="$W/install"
cd "$W/src"
git switch -c codex/pr1949-link-1230 92237558c8909b7a848cbd843aba37e450c7a52d
source /usr/local/Ascend/cann/set_env.sh
export MF_BUILD_JOBS=24
bash script/build_and_pack_run.sh
python3 -m venv --system-site-packages "$P/venv"
source "$P/venv/bin/activate"
export PIP_NO_INDEX=1 PIP_NO_DEPS=1
bash output/memfabric_hybrid-1.6.0_linux_aarch64.run --install-path="$P"
source "$P/memfabric_hybrid/set_env.sh"
export ASCEND_HOME_PATH="$P/cann" ASCEND_TOOLKIT_HOME="$P/cann"
export ASCEND_AICPU_PATH="$P/cann" ASCEND_OPP_PATH="$P/cann/opp"
TORCH_DEVICE_BACKEND_AUTOLOAD=0 mfcli kernel install --soc-version A5
TORCH_DEVICE_BACKEND_AUTOLOAD=0 mfcli kernel info
```

本轮 benchmark 未设置 `MF_HOST_SHM_USE_MEMFD` 和 `MF_GROUP_JOIN_MAX_TIMEOUT`。每次启动前用 `npu-smi info` 核对物理卡为 OK 且无运行进程。每组只映射选中的物理设备，在独立挂载命名空间中只读挂载本次安装的 vendors，使用独立的 12 GiB tmpfs。以下同机独立部署命令中的 0、1 对应物理 3、4。

```bash
export ASCEND_OPP_PATH=/usr/local/Ascend/cann/opp
export ASCEND_RT_VISIBLE_DEVICES=0,1 MEMFABRIC_PROVIDER_PORT=40310
mfcli benchmark --device 0,1 --deployment-mode standalone --direction all \
  --block-size 256B:64M --warmup-count 5 --copy-count 5 --log 1 \
  --ip tcp://127.0.0.1:40308 --result "$W/stdefault.json"
```

| 日志前缀 | 端口 | 物理卡 | 场景 |
|---|---:|---|---|
| stdefault | 40308 | 3、4 | 同机独立，默认建池 |
| tracepair | 40312 | 3、4 | 同机独立，2 MiB 调试 |
| cdef4link | 40320 | 3、4 与 6、7 | 双端独立，默认建池 |
| ip67 | 40350 | 6、7 | 同机融合 |
| cip67 | 40354 | 6 与 7 | 双端融合 |
| local34 | 40358 | 3、4 | 融合本地，direction local |

双端分别传入 `--group 0` 和 `--group 1`。独立部署双端另设置 `TEST_MF_STANDALONE_NODE_GROUP` 为相应组号。双端日志和 JSON 名称后加组号，组 0 的汇总结果用于统计。融合采用 `--deployment-mode in_process`。模拟双端融合每组仅映射一张物理卡并传 `--device 0`。同机融合和模拟双端独立每组传 `--device 0,1`。部分不重叠卡组并行执行，带宽仅供复查。

16:29:58 复查 `npu-smi info`，3、4、6、7 号物理卡均为 OK 且无运行进程。

### A5 各方向完整带宽

<details>
<summary>A5 同机独立，双卡 · 38 个测点（GB/s）</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.287 | 0.287 |
| 512 B | 0.573 | 0.574 |
| 1 KiB | 1.146 | 1.147 |
| 2 KiB | 2.297 | 2.290 |
| 4 KiB | 4.580 | 4.549 |
| 8 KiB | 9.064 | 9.052 |
| 16 KiB | 18.027 | 17.932 |
| 32 KiB | 35.318 | 26.173 |
| 64 KiB | 39.503 | 28.568 |
| 128 KiB | 41.856 | 29.978 |
| 256 KiB | 43.228 | 30.666 |
| 512 KiB | 44.212 | 31.179 |
| 1 MiB | 44.590 | 31.415 |
| 2 MiB | 45.504 | 31.831 |
| 4 MiB | 45.942 | 32.021 |
| 8 MiB | 46.227 | 32.134 |
| 16 MiB | 46.434 | 32.221 |
| 32 MiB | 46.367 | 32.200 |
| 64 MiB | 46.422 | 32.263 |

`stdefault.json` 的 SHA-256 为 `9682e76286b19a7a562515c1b5da1c325922417e3b53cf11d871b538001192a9`。

</details>

<details>
<summary>A5 模拟双端独立，每端双卡 · 38 个测点（GB/s）</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.286 | 0.285 |
| 512 B | 0.574 | 0.571 |
| 1 KiB | 1.145 | 1.143 |
| 2 KiB | 2.291 | 2.282 |
| 4 KiB | 4.573 | 4.549 |
| 8 KiB | 9.103 | 9.026 |
| 16 KiB | 18.045 | 17.588 |
| 32 KiB | 35.322 | 26.715 |
| 64 KiB | 39.959 | 28.705 |
| 128 KiB | 42.207 | 29.862 |
| 256 KiB | 43.594 | 30.489 |
| 512 KiB | 44.208 | 30.825 |
| 1 MiB | 44.557 | 30.930 |
| 2 MiB | 45.356 | 31.347 |
| 4 MiB | 45.825 | 31.549 |
| 8 MiB | 46.033 | 31.707 |
| 16 MiB | 46.162 | 31.736 |
| 32 MiB | 46.160 | 31.681 |
| 64 MiB | 46.244 | 31.809 |

`cdef4link0.json` 的 SHA-256 为 `7b44c47382a632dbd369e0791e2a74a7ea1c3257843acfebeb43b1875423829f`。

</details>

<details>
<summary>A5 同机融合 · 152 个测点（GB/s）</summary>

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.288 | 0.287 | 0.288 | 0.286 | 0.286 | 0.285 | 0.287 | 0.286 |
| 512 B | 0.577 | 0.573 | 0.576 | 0.572 | 0.571 | 0.567 | 0.572 | 0.568 |
| 1 KiB | 1.154 | 1.147 | 1.154 | 1.145 | 1.148 | 1.142 | 1.146 | 1.145 |
| 2 KiB | 2.305 | 2.290 | 2.302 | 2.285 | 2.288 | 2.248 | 2.292 | 2.282 |
| 4 KiB | 4.578 | 4.560 | 4.581 | 4.549 | 4.564 | 4.543 | 4.582 | 4.535 |
| 8 KiB | 9.157 | 9.114 | 9.115 | 9.068 | 9.118 | 9.087 | 9.123 | 9.065 |
| 16 KiB | 18.133 | 18.043 | 18.066 | 17.961 | 18.106 | 16.635 | 18.118 | 17.954 |
| 32 KiB | 35.700 | 35.216 | 24.760 | 23.771 | 35.593 | 29.510 | 35.168 | 28.122 |
| 64 KiB | 44.453 | 38.995 | 26.487 | 25.591 | 44.419 | 31.996 | 39.033 | 30.679 |
| 128 KiB | 47.066 | 41.254 | 27.381 | 25.797 | 47.011 | 33.267 | 41.563 | 31.983 |
| 256 KiB | 48.499 | 42.543 | 27.925 | 26.024 | 48.417 | 34.053 | 42.554 | 32.665 |
| 512 KiB | 49.163 | 43.055 | 28.216 | 27.172 | 49.079 | 34.484 | 43.049 | 33.050 |
| 1 MiB | 49.086 | 43.021 | 28.318 | 27.278 | 49.581 | 34.585 | 43.458 | 33.033 |
| 2 MiB | 50.629 | 44.132 | 28.652 | 27.673 | 50.595 | 35.255 | 44.317 | 33.752 |
| 4 MiB | 51.229 | 44.456 | 28.754 | 27.254 | 51.216 | 35.376 | 44.202 | 33.903 |
| 8 MiB | 51.529 | 44.801 | 28.948 | 27.979 | 51.451 | 35.320 | 44.992 | 34.058 |
| 16 MiB | 51.675 | 44.981 | 28.998 | 27.988 | 51.632 | 35.540 | 45.323 | 34.206 |
| 32 MiB | 51.755 | 44.886 | 28.716 | 27.990 | 51.697 | 35.405 | 45.281 | 34.260 |
| 64 MiB | 51.809 | 45.538 | 28.713 | 28.007 | 51.758 | 35.595 | 45.720 | 34.172 |

`ip67.json` 的 SHA-256 为 `e548d14f663d361f8898f6e1493622ac6b85ec2d2a465932fc6c5410d6a90fa8`。

</details>

<details>
<summary>A5 模拟双端融合 · 152 个测点（GB/s）</summary>

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.287 | 0.284 | 0.288 | 0.285 | 0.287 | 0.286 | 0.286 | 0.285 |
| 512 B | 0.574 | 0.572 | 0.576 | 0.571 | 0.573 | 0.572 | 0.566 | 0.571 |
| 1 KiB | 1.148 | 1.146 | 1.150 | 1.142 | 1.148 | 1.139 | 1.146 | 1.139 |
| 2 KiB | 2.296 | 2.290 | 2.299 | 2.279 | 2.263 | 2.254 | 2.265 | 2.256 |
| 4 KiB | 4.589 | 4.573 | 4.584 | 4.545 | 4.526 | 4.482 | 4.515 | 4.502 |
| 8 KiB | 9.133 | 9.092 | 9.125 | 9.044 | 8.989 | 8.931 | 8.971 | 8.934 |
| 16 KiB | 18.174 | 18.010 | 18.002 | 17.837 | 18.054 | 17.857 | 17.964 | 17.928 |
| 32 KiB | 35.329 | 34.859 | 23.939 | 22.986 | 34.606 | 30.062 | 34.696 | 29.074 |
| 64 KiB | 44.200 | 39.983 | 25.713 | 24.896 | 44.214 | 32.973 | 39.272 | 32.117 |
| 128 KiB | 46.804 | 42.402 | 26.717 | 26.498 | 46.460 | 34.273 | 41.437 | 33.468 |
| 256 KiB | 48.272 | 43.760 | 27.257 | 27.014 | 48.360 | 35.096 | 42.840 | 34.409 |
| 512 KiB | 49.040 | 44.469 | 27.428 | 26.788 | 49.201 | 35.571 | 43.487 | 34.763 |
| 1 MiB | 49.530 | 44.815 | 27.635 | 27.609 | 49.550 | 35.716 | 43.762 | 34.924 |
| 2 MiB | 50.590 | 45.642 | 27.943 | 27.154 | 50.667 | 36.323 | 44.756 | 35.510 |
| 4 MiB | 51.069 | 46.089 | 28.124 | 28.100 | 51.221 | 36.601 | 45.014 | 35.795 |
| 8 MiB | 51.458 | 46.412 | 28.245 | 28.097 | 51.567 | 36.792 | 45.323 | 35.985 |
| 16 MiB | 51.612 | 46.416 | 28.281 | 28.250 | 51.721 | 36.871 | 45.343 | 36.116 |
| 32 MiB | 51.640 | 46.480 | 28.298 | 28.330 | 51.624 | 36.929 | 45.562 | 36.107 |
| 64 MiB | 51.708 | 46.501 | 28.324 | 27.624 | 51.875 | 36.971 | 45.610 | 36.150 |

`cip670.json` 的 SHA-256 为 `69e945321727418c66431fc8da7bce2ecb4d6838d26f358128315a6c094a7a35`。

</details>

<details>
<summary>A5 融合本地读写 · 38 个测点（GB/s）</summary>

| 块大小 | LD2LH | LH2LD |
|---|---:|---:|
| 256 B | 0.073 | 0.080 |
| 512 B | 0.137 | 0.150 |
| 1 KiB | 0.341 | 0.304 |
| 2 KiB | 0.632 | 0.609 |
| 4 KiB | 0.973 | 1.325 |
| 8 KiB | 1.932 | 2.285 |
| 16 KiB | 3.798 | 4.517 |
| 32 KiB | 7.782 | 9.011 |
| 64 KiB | 14.759 | 17.902 |
| 128 KiB | 26.219 | 26.533 |
| 256 KiB | 32.988 | 34.251 |
| 512 KiB | 39.262 | 39.742 |
| 1 MiB | 43.470 | 44.048 |
| 2 MiB | 46.396 | 46.430 |
| 4 MiB | 47.213 | 47.536 |
| 8 MiB | 48.242 | 48.365 |
| 16 MiB | 48.121 | 48.813 |
| 32 MiB | 49.634 | 49.624 |
| 64 MiB | 49.649 | 49.730 |

`local34.json` 的 SHA-256 为 `d7c2355f160b9f0729822d774a0b92fd4026060104982e4544db72d8c01ee928`。

</details>

---

## A2 · Device RDMA · [7661a5bd](https://gitcode.com/Ascend/memfabric_hybrid/commit/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30)

**同机双卡与真实跨机均已建链并完成读写校验。** 默认大页建池成功，未设置 `MF_HOST_SHM_USE_MEMFD=0`。独立部署 76/76，融合部署 342/342，共 418/418 个方向与块大小组合通过。Provider 退出时仍有设备引用未归还，详见下文。

| 场景 | 主机与物理卡 | 拷贝校验 | 64 MiB 写入 / 读取（GB/s） |
|---|---|---:|---:|
| 同机独立 | 143 的 2、3 号卡 | 38/38 | 10.789 / 11.880 |
| 真实跨机独立 | 150 和 143 各 7 号卡 | 38/38 | 21.353 / 22.536 |
| 同机融合 | 143 的 2、3 号卡 | 152/152 | 20.553 / 21.656 |
| 真实跨机融合 | 150 和 143 各 7 号卡 | 152/152 | 20.874 / 22.022 |
| 融合本地读写 | 143 的 2、3 号卡 | 38/38 | 10.727 / 12.059 |

写入和读取分别为 D2rH、rH2D，本地组为 LD2LH、LH2LD。独立部署的 all 提供两个方向，融合部署的 all 提供 8 个对端方向，另补测两个本地方向。每方向 19 档，全量扫描的所有参与端均返回 0。已核对汇总 JSON 的源码提交、机型、协议、部署模式、预热及拷贝次数、测点数、唯一性和正有限带宽。两次 1 MiB 路径诊断不计入 418 个测点。

**覆盖边界**　两台不同的 A2 服务器分别记为 150 和 143。150 的 3、4 号卡已有其他任务，1、5 号卡虽未列出进程，但设备枚举返回驱动错误 87（RESOURCE_OCCUPIED）。143 的 6 号卡健康状态为 Critical。所有这些卡均未用于 benchmark。跨机使用两台机器各一张 7 号卡，共两个 Provider、两个 Proxy。[BM 说明](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/README.md#L89) 支持 A2 每端一张卡。未覆盖 150 本机双卡或跨机每端双卡。每次启动前检查 npu-smi 及设备视图，结束后 150 的 7 号和 143 的 2、3、7 号均为 OK 且无运行进程。

### 同机 Provider 和 Proxy 的数据路径

在 143 的 `same_st.log` 中，三个进程的节点身份均为 127.0.0.1。Provider rank 0 为两个物理设备分别注册 4 GiB 主机内存，Proxy 各自注册 128 MiB HBM。[RegisterMr](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.cpp#L434) 与 [CreateAiQp](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.cpp#L587) 均有成功记录。

| 日志时间 | 事件 |
|---|---|
| 05:53:41.247026 | Provider PID 2377952 通过默认 memfd 建池 4294967296 B |
| 05:53:41.321375 | Proxy rank 1（PID 2377956）与 Provider rank 0 双方均记录 link established，selectedPhy=2，remotePhy=2 |
| 05:53:41.369372 | Proxy rank 2（PID 2377957）与 Provider rank 0 双方均记录 link established，selectedPhy=3，remotePhy=3 |

A2 的同机 Device RDMA 能使用相同物理卡号的端点。这里有三项数据路径证据。

1. [Provider 控制端](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L454) 在完成内存区域确认和保存队列对后记录建链成功，[Proxy](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L522) 在保存直连状态后记录成功。两个 rank 对的记录都能双向对应。
2. 1 MiB 诊断 `tracepair.log` 中，两个 Proxy 各执行两个方向，每方向 10 批，每批 128 块。40 条 `BatchDataCopy` 均为 `localGroups=0, remoteGroups=1`。[远端组策略](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/entity/hybm_entity_default.cpp#L1398) 排除 HOST_SHM，[操作选择](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L484) 移除该操作。全量测试的小块日志也记录了 [SubmitAicpuBatch](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L778) 的分批提交。256 B 对应 524288 块，超过单次队列容量 8152，按容量分批是预期行为。
3. 复查 `tracemap.log` 运行期间的 `/proc/<pid>/maps`，`mapcheck.log` 显示 Provider PID 2446787 有一条池文件映射，Proxy PID 2446788 和 2446789 均为零。由此确认 memfd 用于 Provider 分配内存池，Proxy 走 RDMA 访问。

### 两台 A2 的跨机证据

两端运行相同的 `cross_st` 命令，通过 150 的真实地址建立配置存储，未设置模拟分组。两端分别完成 4 GiB DRAM 和 128 MiB HBM 注册，且每个 Proxy 都创建两个 AI QP。

| 访问路径 | Proxy 端日志时间 | Provider 端日志时间 |
|---|---|---|
| 150 rank 1 → 143 rank 2 | 150 05:53:12.151859 | 143 05:55:25.433819 |
| 143 rank 3 → 150 rank 0 | 143 05:55:25.121411 | 150 05:53:11.839516 |
| 150 rank 1 → 150 rank 0 | 150 05:53:11.891822 | 150 05:53:11.891827 |
| 143 rank 3 → 143 rank 2 | 143 05:55:25.477340 | 143 05:55:25.477339 |

两条跨机链路在双方 `cross_st.log` 中均有 RDMA link established。两侧的 AICPU 批量提交分别指向对端 rank 2 和 0。跨机统计使用 150 的汇总 JSON，143 的控制台带宽不重复计数。143 的主机时间比 150 快约一天零两分钟，实验环境的日志使用 UTC。表中保留原始时间，150 为 12 月 30 日，143 为 12 月 31 日，按 rank 和进程对应事件，不能直接相减计算延迟。

### 退出时的设备引用

143 的同机双卡独立部署退出时，Provider 报告剩余 6 个引用。跨机时两台机器的 Provider 各剩 1 个。此错误发生在清理阶段，未改变测试退出码。

同机诊断的 CANN plog 显示，Provider 主线程 2371020 成功绑定逻辑设备的顺序为 0、0、1、0、1、0、1。控制线程 2375152 分别归还了自身绑定的 0 和 1。主线程在 05:53:31.314974 归还一次 0，记录 `remain: 3`，紧接着全局剩余 6。[设备引用计数](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/under_api/vendor/ascend/ascend_api_impl.cpp#L253) 随实际成功绑定递增，RDMA 的[设备打开](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.cpp#L275)和[内存注册](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.cpp#L402)等路径都会设置设备，而 [hybm_uninit](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/hybm_entry.cpp#L138) 只归还一次初始化设备。建议由持有线程按设备配对释放，并检查退出时的计数。当前证据表明 uninit 时引用不平衡，未发现进程结束后卡仍被本轮占用。

### 环境与复现

两端均为 Ascend 910B3、驱动 26.3.0.b071、CANN 9.2.1、Python 3.12.16、GCC 11.4.0、MemFabric Hybrid 1.6.0。两端各自编译和安装，源码与私有安装目录位于 `/home/sxy/pr1949-7661a5b-a2-1230`，在隔离环境内映射为 `/home/sxy`。基准启动前，150 的空闲大页为 66560 个 2 MiB，143 为 118 个 512 MiB。未更改系统大页池或时钟。

| 节点 | 切分支 | 开始构建 | 开始 run 安装 | 完成 kernel 检查 |
|---|---|---|---|---|
| 150 | 13:45:28 | 13:46:02 | 13:46:44 | 13:47:20 |
| 143 | 13:47:39 | 13:48:18 | 13:49:00 | 13:49:34 |

两台机器各自按下列顺序执行。私有 CANN 的 conf、var 和 opp/vendors 位于安装目录，实验时只读挂载本次安装的算子。下方命令中的设备号是隔离环境内的逻辑编号。

```bash
cd /home/sxy/src
git switch -c codex/pr1949-a2-1230 7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30
source /usr/local/Ascend/cann-9.2.1/set_env.sh
export MF_BUILD_JOBS=24
bash script/build_and_pack_run.sh
P=/home/sxy/install
python3 -m venv --system-site-packages "$P/venv"
source "$P/venv/bin/activate"
export PIP_NO_INDEX=1 PIP_NO_DEPS=1
bash output/memfabric_hybrid-1.6.0_linux_aarch64.run --install-path="$P"
source "$P/memfabric_hybrid/set_env.sh"
export ASCEND_HOME_PATH="$P/cann" ASCEND_TOOLKIT_HOME="$P/cann"
export ASCEND_AICPU_PATH="$P/cann" ASCEND_OPP_PATH="$P/cann/opp"
TORCH_DEVICE_BACKEND_AUTOLOAD=0 mfcli kernel install --soc-version A2
mfcli kernel info
export ASCEND_OPP_PATH=/usr/local/Ascend/cann-9.2.1/opp
export ASCEND_RT_VISIBLE_DEVICES="$DEV" MEMFABRIC_PROVIDER_PORT=$((PORT+2))
mfcli benchmark --device "$DEV" --direction "$DIR" --block-size 256B:64M \
  --warmup-count 5 --copy-count 5 --deployment-mode "$MODE" \
  --ip "tcp://$HOST:$PORT" --protocol device_rdma --log 1 --result "/home/sxy/$LABEL.json"
```

| LABEL | DEV | DIR | MODE | HOST | PORT |
|---|---|---|---|---|---:|
| same_st | 0,1 | all | standalone | 127.0.0.1 | 39205 |
| same_ip | 0,1 | all | in_process | 127.0.0.1 | 39215 |
| same_local | 0,1 | local | in_process | 127.0.0.1 | 39219 |
| cross_st | 0 | all | standalone | 150 主机地址 | 39223 |
| cross_ip | 0 | all | in_process | 150 主机地址 | 39210 |

同机诊断使用 1M、日志级别 0 及 `ASCEND_GLOBAL_LOG_LEVEL=1`，端口分别为 39201 和 39229。部分同机和跨机测试在不同卡组上并行，带宽仅供复查。测试期间新增 [5b34047e](https://gitcode.com/Ascend/memfabric_hybrid/commit/5b34047e843f2c61f34964c50c49701da07b0400)，6 个变更文件去除空白后均与实测提交一致。本轮没有重新构建该格式化提交。

### A2 各方向完整带宽

<details>
<summary>A2 同机独立 · 38 个测点（GB/s）</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.615 | 0.629 |
| 512 B | 1.251 | 1.288 |
| 1 KiB | 2.527 | 2.584 |
| 2 KiB | 4.862 | 4.800 |
| 4 KiB | 6.405 | 7.946 |
| 8 KiB | 8.486 | 8.729 |
| 16 KiB | 9.200 | 10.184 |
| 32 KiB | 10.524 | 10.876 |
| 64 KiB | 10.142 | 11.377 |
| 128 KiB | 10.685 | 11.669 |
| 256 KiB | 10.674 | 11.714 |
| 512 KiB | 10.601 | 11.810 |
| 1 MiB | 10.777 | 11.982 |
| 2 MiB | 10.443 | 12.050 |
| 4 MiB | 10.560 | 11.951 |
| 8 MiB | 10.741 | 11.964 |
| 16 MiB | 10.716 | 12.051 |
| 32 MiB | 10.579 | 12.077 |
| 64 MiB | 10.789 | 11.880 |

`same_st.json` 的 SHA-256 为 `ef62737fa431136dffd12178f4ef67cbb8484481730667cbd4e20edbeee54929`。

</details>

<details>
<summary>A2 真实跨机独立 · 38 个测点（GB/s）</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.622 | 0.613 |
| 512 B | 1.272 | 1.232 |
| 1 KiB | 2.558 | 2.480 |
| 2 KiB | 4.873 | 5.066 |
| 4 KiB | 8.635 | 8.551 |
| 8 KiB | 12.559 | 12.449 |
| 16 KiB | 15.883 | 16.034 |
| 32 KiB | 18.269 | 18.993 |
| 64 KiB | 19.774 | 20.525 |
| 128 KiB | 20.564 | 21.402 |
| 256 KiB | 20.877 | 22.063 |
| 512 KiB | 21.165 | 22.321 |
| 1 MiB | 21.005 | 22.262 |
| 2 MiB | 21.280 | 22.370 |
| 4 MiB | 21.344 | 22.515 |
| 8 MiB | 21.378 | 22.503 |
| 16 MiB | 21.367 | 22.411 |
| 32 MiB | 21.415 | 22.510 |
| 64 MiB | 21.353 | 22.536 |

`cross_st.json` 的 SHA-256 为 `c6e8d2ad55a808d5b093638ae136d389e5965e755edbc400b81b95ea292c382d`。

</details>

<details>
<summary>A2 同机融合 · 152 个测点（GB/s）</summary>

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.668 | 0.658 | 0.683 | 0.680 | 0.678 | 0.672 | 0.707 | 0.697 |
| 512 B | 1.344 | 1.326 | 1.380 | 1.373 | 1.359 | 1.347 | 1.277 | 1.392 |
| 1 KiB | 2.710 | 2.694 | 2.766 | 2.756 | 2.745 | 2.701 | 2.805 | 2.825 |
| 2 KiB | 5.475 | 5.346 | 5.507 | 5.369 | 5.845 | 5.398 | 5.484 | 5.409 |
| 4 KiB | 9.521 | 8.985 | 9.470 | 9.261 | 9.436 | 9.120 | 9.306 | 9.188 |
| 8 KiB | 13.816 | 12.669 | 13.634 | 12.833 | 13.629 | 13.021 | 12.952 | 12.839 |
| 16 KiB | 17.539 | 15.742 | 17.227 | 15.924 | 17.394 | 16.346 | 15.773 | 15.900 |
| 32 KiB | 20.378 | 17.990 | 19.817 | 18.159 | 20.313 | 19.252 | 18.218 | 18.012 |
| 64 KiB | 22.038 | 19.297 | 21.144 | 19.155 | 21.999 | 20.599 | 19.430 | 19.274 |
| 128 KiB | 22.972 | 20.064 | 22.126 | 19.970 | 22.946 | 21.454 | 19.932 | 19.964 |
| 256 KiB | 23.445 | 20.249 | 22.507 | 20.210 | 23.444 | 21.485 | 20.274 | 20.163 |
| 512 KiB | 23.725 | 20.676 | 22.861 | 20.275 | 23.715 | 21.853 | 20.578 | 20.394 |
| 1 MiB | 23.790 | 20.643 | 23.060 | 20.547 | 23.834 | 21.839 | 20.646 | 20.399 |
| 2 MiB | 23.870 | 20.596 | 23.128 | 20.732 | 23.939 | 22.165 | 20.796 | 20.704 |
| 4 MiB | 23.974 | 20.789 | 22.955 | 20.718 | 23.948 | 22.319 | 20.798 | 20.503 |
| 8 MiB | 24.006 | 20.879 | 23.170 | 20.624 | 23.982 | 22.223 | 20.746 | 20.692 |
| 16 MiB | 23.887 | 20.730 | 23.213 | 20.771 | 24.003 | 21.919 | 20.485 | 20.762 |
| 32 MiB | 23.991 | 20.869 | 23.171 | 20.652 | 24.003 | 22.343 | 20.767 | 20.737 |
| 64 MiB | 23.999 | 20.553 | 23.233 | 20.652 | 24.018 | 21.656 | 20.806 | 20.734 |

`same_ip.json` 的 SHA-256 为 `33ed2c44bc67b2f28fcf07bd4ef4e857366b2e69f36201f1c79b354f9fc109d4`。

</details>

<details>
<summary>A2 真实跨机融合 · 152 个测点（GB/s）</summary>

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.679 | 0.677 | 0.699 | 0.705 | 0.642 | 0.612 | 0.643 | 0.655 |
| 512 B | 1.372 | 1.368 | 1.422 | 1.414 | 1.275 | 1.281 | 1.347 | 1.307 |
| 1 KiB | 2.767 | 2.770 | 2.872 | 2.844 | 2.606 | 2.317 | 2.687 | 2.600 |
| 2 KiB | 5.571 | 5.428 | 5.695 | 5.629 | 5.241 | 5.094 | 4.693 | 5.249 |
| 4 KiB | 9.639 | 9.075 | 9.675 | 9.287 | 9.047 | 8.843 | 9.129 | 8.916 |
| 8 KiB | 13.832 | 12.690 | 13.687 | 12.949 | 13.027 | 12.642 | 12.796 | 12.615 |
| 16 KiB | 17.534 | 15.718 | 17.276 | 15.802 | 16.894 | 16.203 | 15.792 | 15.775 |
| 32 KiB | 20.244 | 17.964 | 19.827 | 17.904 | 20.041 | 18.556 | 17.863 | 18.012 |
| 64 KiB | 21.921 | 19.299 | 21.349 | 19.297 | 21.850 | 20.376 | 18.977 | 19.337 |
| 128 KiB | 22.872 | 19.997 | 22.170 | 19.977 | 22.860 | 21.188 | 20.024 | 20.061 |
| 256 KiB | 23.386 | 20.456 | 22.612 | 20.341 | 23.404 | 21.739 | 20.277 | 20.388 |
| 512 KiB | 23.634 | 20.656 | 22.852 | 20.409 | 23.677 | 22.031 | 20.613 | 20.584 |
| 1 MiB | 23.769 | 20.755 | 22.914 | 20.634 | 23.768 | 21.791 | 20.688 | 20.720 |
| 2 MiB | 23.818 | 20.814 | 23.013 | 20.708 | 23.853 | 22.037 | 20.690 | 20.778 |
| 4 MiB | 23.888 | 20.758 | 23.051 | 20.617 | 23.617 | 22.237 | 20.713 | 20.821 |
| 8 MiB | 23.928 | 20.829 | 23.094 | 20.734 | 23.904 | 22.313 | 20.811 | 20.710 |
| 16 MiB | 23.937 | 20.857 | 23.145 | 20.618 | 23.908 | 22.108 | 20.823 | 20.564 |
| 32 MiB | 23.914 | 20.879 | 23.133 | 20.700 | 23.922 | 22.264 | 20.823 | 20.720 |
| 64 MiB | 23.945 | 20.874 | 23.108 | 20.724 | 23.916 | 22.022 | 20.830 | 20.836 |

`cross_ip.json` 的 SHA-256 为 `514336dd1872746b556629adfa38cd4677a7c9c635fa13813e550e9c160edb2e`。

</details>

<details>
<summary>A2 融合本地读写 · 38 个测点（GB/s）</summary>

| 块大小 | LD2LH | LH2LD |
|---|---:|---:|
| 256 B | 0.069 | 0.067 |
| 512 B | 0.134 | 0.133 |
| 1 KiB | 0.273 | 0.269 |
| 2 KiB | 0.623 | 0.548 |
| 4 KiB | 1.225 | 1.095 |
| 8 KiB | 2.403 | 2.224 |
| 16 KiB | 4.751 | 4.429 |
| 32 KiB | 8.105 | 8.378 |
| 64 KiB | 9.631 | 10.862 |
| 128 KiB | 9.885 | 11.195 |
| 256 KiB | 10.236 | 11.907 |
| 512 KiB | 10.645 | 11.970 |
| 1 MiB | 10.673 | 12.021 |
| 2 MiB | 10.673 | 12.039 |
| 4 MiB | 10.542 | 12.226 |
| 8 MiB | 10.712 | 12.025 |
| 16 MiB | 10.761 | 12.010 |
| 32 MiB | 10.709 | 12.064 |
| 64 MiB | 10.727 | 12.059 |

`same_local.json` 的 SHA-256 为 `bdd33fde01687a9166c6ce4cda51b1c0d5e012e68bfb240cdaf511564dac1569`。

</details>
