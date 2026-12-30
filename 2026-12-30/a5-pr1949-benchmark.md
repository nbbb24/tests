# PR #1949 · A5 Device URMA 与 A2 Device RDMA 验证

2026-12-30 · [PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · [上一轮完整报告](https://github.com/nbbb24/tests/blob/7bf2b2a0fa67bcf78ebb9480b25edeeaf7dfdf00/2026-12-30/a5-pr1949-benchmark.md)

## A5 · Device URMA · [5a77c83c](https://gitcode.com/Ascend/memfabric_hybrid/commit/5a77c83c2744660548459680112501e004b9c660)

**同机双卡确认通过 Device URMA 建链和读写。** 物理 3、4 号卡交叉建链，两个 Proxy 都没有映射 Provider 的共享内存文件。独立部署 76/76、融合部署 342/342，共 418/418 个拷贝测点通过。定向单测 162/162 通过。

本机没有预留大页，默认配置建池失败。独立部署成功的场景均使用 `MF_HOST_SHM_USE_MEMFD=0`。Provider 退出时仍有 2 个设备引用未归还。独立部署按每端双卡验收。A5 双端为单机模拟，未验证两台 A5 的真实网络。下方 A2 结果沿用 7661a5bd 的实测数据。

| 场景 | 通过测点 | 64 MiB 写入 / 读取（GB/s） |
|---|---:|---:|
| 同机独立，双卡 | 38/38 | 46.102 / 24.159 |
| 模拟双端独立，每端双卡 | 38/38 | 41.757 / 24.159 |
| 同机融合 | 152/152 | 46.519 / 36.168 |
| 模拟双端融合 | 152/152 | 46.401 / 34.858 |
| 融合本地读写 | 38/38 | 49.587 / 49.929 |

每个方向 19 档。独立部署的 all 覆盖 D2rH 和 rH2D，融合部署的 all 覆盖 8 个对端方向，另以 local 补测 LD2LH、LH2LD。表中写入和读取分别采用 D2rH、rH2D，本地组采用 LD2LH、LH2LD。完整扫描要求所有参与端均返回 0，汇总 JSON 的提交、协议、配置及测点集合一致，带宽为正且有限。默认建池检查和 2 MiB 单独诊断不计入 418 个测点。

双端模拟中，`cfile4link0.log` 和 `cfile4link1.log` 显示四个 Proxy（rank 1、2、4、5）分别与两个 Provider（rank 0、3）建链，并各自导入两份 4 GiB 内存。

### 同机双卡的建链和拷贝证据

`stfilelink.log` 中三方节点身份均为 127.0.0.1，协议为 UBC_CTP。15:06:49，两个 Proxy 为 peer 0 各创建一个通道，Provider 为 peer 1 和 2 分别创建通道。四次 [Prepare](https://gitcode.com/Ascend/memfabric_hybrid/blob/5a77c83c2744660548459680112501e004b9c660/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1988) 均成功。两个 Proxy 随后分别[导入 4 GiB 内存](https://gitcode.com/Ascend/memfabric_hybrid/blob/5a77c83c2744660548459680112501e004b9c660/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1920)并更新成功。

| 角色 | PID | 物理卡 | 对端 rank | 进程映射的池文件 |
|---|---:|---|---|---|
| Provider rank 0 | 3777483 | 3、4 | 1、2 | 4 GiB |
| Proxy rank 1 | 3777484 | 3 | 0 | 无 |
| Proxy rank 2 | 3777485 | 4 | 0 | 无 |

`pool-maps.log` 记录了 15:06:49 从本轮三个进程 `/proc/<pid>/maps` 读取的结果。仅 Provider 映射了 `/dev/shm/memfabric_hybrid_provider_*`，这是 [Provider 分配内存池](https://gitcode.com/Ascend/memfabric_hybrid/blob/5a77c83c2744660548459680112501e004b9c660/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L175) 的步骤。两侧 Proxy 都没有映射该文件。

另以相同卡组、2 MiB 块、`--log 0` 和 `ASCEND_GLOBAL_LOG_LEVEL=1` 采集 `tracepair.log` 以及 `plog/tracepair/debug/plog/`。按 HCCL 的 `AicpuTsUrmaChannel::ParseInputParam` 和 `end recv Finish Msg` 核对实际物理卡。

| 角色 | PID | 物理卡连接方向 | 收到 Finish 的时间 |
|---|---:|---|---|
| Proxy rank 1 | 3787046 | 3 → 4 | 15:07:43.571800 |
| Proxy rank 2 | 3787048 | 4 → 3 | 15:07:44.900893 |
| Provider rank 0 | 3787044 | 4 → 3 | 15:07:43.684774 |
| Provider rank 0 | 3787044 | 3 → 4 | 15:07:45.103570 |

两个 Proxy 每方向各 10 批，每批 64 块。全部 40 条 `BatchDataCopy` 记录均为 `localGroups=0, remoteGroups=1`。[BatchCopyData](https://gitcode.com/Ascend/memfabric_hybrid/blob/5a77c83c2744660548459680112501e004b9c660/src/hybm/csrc/entity/hybm_entity_default.cpp#L1430) 设置远端组策略为 EXCLUDE，[GetPrioritedDataOperators](https://gitcode.com/Ascend/memfabric_hybrid/blob/5a77c83c2744660548459680112501e004b9c660/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L484) 移除 HOST_SHM。这里的 remote 指传输分组，进程仍在同一台机器上。诊断未出现 Proxy 映射本地池或回退 ACL 的记录。

### 定向单测

独立源码副本按项目锁定版本初始化 GoogleTest 和 MockCPP。使用 DEBUG、BUILD_UT=ON、BUILD_OPEN_ABI=ON、BUILD_HCOM=OFF、BUILD_PYTHON=OFF，测试环境只用模拟驱动。以下 162 个用例全部通过，完整结果保存在测试目录的 `unit/results.xml`。

| 测试套件 | 通过 | 覆盖重点 |
|---|---:|---|
| DeviceUrmaTransportManagerTest | 123 | 同卡过滤、端点注册失败回滚、设备内核提交和同步 |
| MultiDeviceTransportManagerTest | 17 | 多卡传输和内存注册 |
| HybmEntityDefaultTest | 14 | URMA、Proxy 地址判定与 SHM 选择 |
| HybmConnBasedSegmentTest | 8 | URMA 注册、显式 SHM 配置与映射生命周期 |

实机的 [端点匹配](https://gitcode.com/Ascend/memfabric_hybrid/blob/5a77c83c2744660548459680112501e004b9c660/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L324) 在 15:07:42 记录了四次 `match count=0`，涉及 localId 3 和 4。该拓扑先在端点解析时排除了无自环的候选，最终建立交叉连接。单测 `StandaloneSkipsSamePhysicalDeviceOnSameNode` 使用可以解析的同卡端点，直接命中 [CanConnectPeerLocked](https://gitcode.com/Ascend/memfabric_hybrid/blob/5a77c83c2744660548459680112501e004b9c660/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L844) 的同卡过滤条件，日志第 855 行告警与预期一致。

```bash
./test_memfabric --gtest_filter='DeviceUrmaTransportManagerTest.*:HybmEntityDefaultTest.*Urma*:HybmEntityDefaultTest.ProxyExcludesShm*:HybmConnBasedSegmentTest.*Urma*:HybmConnBasedSegmentTest.StandaloneSameNodeTransportHonorsExplicitShm:HybmConnBasedSegmentTest.RemoteProviderVaRegistrationFollowsImportLifetime:MultiDeviceTransportManagerTest.*'
```

### 默认建池与退出清理

- 主机 2 MiB 大页的总数和空闲数均为 0。单个 4 GiB Provider 池需要 2048 个大页。15:06:27.882448，`defaultlink.log` 首先记录 [CreateProviderMemfd](https://gitcode.com/Ascend/memfabric_hybrid/blob/5a77c83c2744660548459680112501e004b9c660/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1628) 映射 4294967296 B 失败，errno 12。此时还没有执行建链和拷贝。未更改系统大页池。设置 `MF_HOST_SHM_USE_MEMFD=0` 后通过文件建池，传输协议保持 Device URMA。
- 15:07:21.240186 的同机扫描和 15:07:49.728185 的 2 MiB 诊断均在 Provider 退出时记录剩余设备引用 2。CANN plog 显示后者主线程 3787044 依次成功绑定逻辑设备 0、0、1，清理时只归还一次设备 0，记录 `remain: 1`。[引用计数](https://gitcode.com/Ascend/memfabric_hybrid/blob/5a77c83c2744660548459680112501e004b9c660/src/hybm/csrc/under_api/vendor/ascend/ascend_api_impl.cpp#L253) 随实际绑定增加，[hybm_uninit](https://gitcode.com/Ascend/memfabric_hybrid/blob/5a77c83c2744660548459680112501e004b9c660/src/hybm/csrc/hybm_entry.cpp#L138) 只执行一次 ResetDevice。需按设备和持有线程配对归还。模拟双端的两个 Provider 也分别在 15:09:40 和 15:09:42 报告剩余 2 个引用。该错误未改变本轮 benchmark 的退出码。

### A5 复现步骤

单台 Ascend 950DT，驱动 26.3.0.b050、CANN 9.3.0.P253、Python 3.12.13、GCC 12.3.1、MemFabric Hybrid 1.6.0。采用新源码副本和独立安装目录。15:05:07 切分支，15:05:09–15:05:42 构建，15:05:46 完成 run 安装，15:06:12 完成 kernel 安装和检查。VERSION 与汇总 JSON 的提交号均与 PR 一致。下列命令使用工作目录内的私有 CANN 配置和算子目录。

```bash
W=/home/sxy/pr1949-5a77c83-link1230
P="$W/install"
cd "$W/src"
git switch -c codex/pr1949-link-1230 5a77c83c2744660548459680112501e004b9c660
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

每次启动前用 `npu-smi info` 核对物理卡为 OK 且无运行进程。每组只映射选中的物理设备，在独立挂载命名空间中只读挂载本次安装的 vendors，使用独立的 12 GiB tmpfs。以下同机独立部署命令中的 0、1 对应物理 3、4。

```bash
export ASCEND_OPP_PATH=/usr/local/Ascend/cann/opp
export ASCEND_RT_VISIBLE_DEVICES=0,1 MEMFABRIC_PROVIDER_PORT=40110
export MF_HOST_SHM_USE_MEMFD=0 MF_GROUP_JOIN_MAX_TIMEOUT=45
mfcli benchmark --device 0,1 --deployment-mode standalone --direction all \
  --block-size 256B:64M --warmup-count 5 --copy-count 5 --log 1 \
  --ip tcp://127.0.0.1:40108 --result "$W/stfilelink.json"
```

| 日志前缀 | 端口 | 物理卡 | 场景 |
|---|---:|---|---|
| defaultlink | 40104 | 3、4 | 独立，默认建池，不设置两个 MF 变量 |
| stfilelink | 40108 | 3、4 | 同机独立，文件建池 |
| tracepair | 40112 | 3、4 | 同机独立，2 MiB 调试 |
| cfile4link | 40120 | 3、4 与 6、7 | 双端独立，文件建池 |
| ip67 | 40150 | 6、7 | 同机融合 |
| cip67 | 40154 | 6 与 7 | 双端融合 |
| local34 | 40158 | 3、4 | 融合本地，direction local |

双端分别传入 `--group 0` 和 `--group 1`。独立部署双端另设置 `TEST_MF_STANDALONE_NODE_GROUP` 为相应组号。双端日志和 JSON 名称后加组号，组 0 的汇总结果用于统计。融合采用 `--deployment-mode in_process`。部分不重叠卡组并行执行，带宽仅供复查。

15:12:11 复查 `npu-smi info`，3、4、6、7 号物理卡均为 OK 且无运行进程。

### A5 各方向完整带宽

<details>
<summary>A5 同机独立，双卡 · 38 个测点（GB/s）</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.287 | 0.284 |
| 512 B | 0.574 | 0.574 |
| 1 KiB | 1.149 | 1.146 |
| 2 KiB | 2.291 | 2.290 |
| 4 KiB | 4.566 | 4.559 |
| 8 KiB | 9.132 | 9.085 |
| 16 KiB | 18.018 | 17.659 |
| 32 KiB | 33.876 | 20.460 |
| 64 KiB | 38.304 | 21.828 |
| 128 KiB | 41.228 | 22.752 |
| 256 KiB | 42.363 | 23.215 |
| 512 KiB | 43.591 | 23.503 |
| 1 MiB | 44.288 | 23.614 |
| 2 MiB | 44.896 | 23.909 |
| 4 MiB | 45.379 | 24.079 |
| 8 MiB | 45.470 | 24.133 |
| 16 MiB | 45.965 | 24.115 |
| 32 MiB | 46.051 | 24.176 |
| 64 MiB | 46.102 | 24.159 |

`stfilelink.json` 的 SHA-256 为 `535785c7bd93efdb30095991635333a269f34c7664ca052ce7268aedd539ffc1`。

</details>

<details>
<summary>A5 模拟双端独立，每端双卡 · 38 个测点（GB/s）</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.286 | 0.286 |
| 512 B | 0.572 | 0.574 |
| 1 KiB | 1.146 | 1.147 |
| 2 KiB | 2.290 | 2.286 |
| 4 KiB | 4.561 | 4.551 |
| 8 KiB | 9.106 | 9.041 |
| 16 KiB | 18.022 | 17.871 |
| 32 KiB | 33.060 | 21.081 |
| 64 KiB | 36.895 | 22.342 |
| 128 KiB | 38.701 | 23.021 |
| 256 KiB | 39.653 | 23.391 |
| 512 KiB | 40.087 | 23.644 |
| 1 MiB | 40.403 | 23.718 |
| 2 MiB | 40.994 | 23.950 |
| 4 MiB | 41.412 | 24.056 |
| 8 MiB | 41.606 | 24.089 |
| 16 MiB | 41.781 | 24.153 |
| 32 MiB | 41.780 | 24.185 |
| 64 MiB | 41.757 | 24.159 |

`cfile4link0.json` 的 SHA-256 为 `145d986b55df0b5e76f0eb10139883c479d85838b9cddd6d394d6028877ff7b7`。

</details>

<details>
<summary>A5 同机融合 · 152 个测点（GB/s）</summary>

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.286 | 0.286 | 0.287 | 0.285 | 0.286 | 0.285 | 0.286 | 0.284 |
| 512 B | 0.574 | 0.571 | 0.574 | 0.568 | 0.570 | 0.566 | 0.570 | 0.569 |
| 1 KiB | 1.133 | 1.126 | 1.133 | 1.124 | 1.146 | 1.140 | 1.141 | 1.138 |
| 2 KiB | 2.268 | 2.251 | 2.262 | 2.246 | 2.279 | 2.264 | 2.282 | 2.265 |
| 4 KiB | 4.573 | 4.552 | 4.557 | 4.523 | 4.547 | 4.514 | 4.543 | 4.524 |
| 8 KiB | 9.106 | 9.053 | 9.028 | 8.986 | 9.063 | 9.034 | 9.066 | 9.019 |
| 16 KiB | 18.031 | 17.864 | 17.861 | 17.655 | 18.035 | 17.874 | 17.960 | 17.883 |
| 32 KiB | 35.220 | 35.104 | 21.842 | 21.392 | 35.370 | 29.925 | 35.101 | 29.320 |
| 64 KiB | 44.196 | 40.152 | 23.072 | 22.744 | 44.326 | 32.436 | 39.897 | 32.002 |
| 128 KiB | 46.800 | 42.471 | 23.787 | 23.520 | 46.891 | 33.858 | 42.386 | 33.650 |
| 256 KiB | 48.302 | 43.729 | 24.195 | 23.933 | 48.368 | 34.610 | 43.729 | 34.479 |
| 512 KiB | 49.054 | 44.381 | 24.406 | 24.116 | 49.200 | 34.993 | 44.384 | 34.851 |
| 1 MiB | 49.388 | 44.662 | 24.472 | 24.215 | 49.577 | 35.161 | 44.731 | 35.120 |
| 2 MiB | 50.441 | 45.549 | 24.772 | 24.503 | 50.659 | 35.761 | 45.640 | 35.626 |
| 4 MiB | 50.972 | 46.020 | 25.007 | 24.619 | 51.238 | 36.079 | 46.097 | 35.895 |
| 8 MiB | 51.309 | 46.265 | 25.004 | 24.675 | 51.568 | 36.245 | 46.291 | 36.008 |
| 16 MiB | 51.402 | 46.476 | 24.850 | 24.711 | 51.664 | 36.314 | 46.447 | 36.170 |
| 32 MiB | 51.420 | 46.455 | 25.163 | 24.758 | 51.733 | 36.039 | 46.493 | 36.180 |
| 64 MiB | 51.611 | 46.519 | 24.956 | 25.233 | 51.800 | 36.168 | 46.488 | 36.247 |

`ip67.json` 的 SHA-256 为 `130f338e4079828a84b5fe8ae882bf9a024bd20c17a656cd7b5b11a94c75d297`。

</details>

<details>
<summary>A5 模拟双端融合 · 152 个测点（GB/s）</summary>

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.288 | 0.286 | 0.287 | 0.285 | 0.287 | 0.286 | 0.287 | 0.285 |
| 512 B | 0.578 | 0.573 | 0.576 | 0.573 | 0.568 | 0.567 | 0.572 | 0.567 |
| 1 KiB | 1.152 | 1.151 | 1.154 | 1.146 | 1.148 | 1.140 | 1.145 | 1.138 |
| 2 KiB | 2.305 | 2.300 | 2.302 | 2.289 | 2.286 | 2.267 | 2.278 | 2.263 |
| 4 KiB | 4.598 | 4.583 | 4.585 | 4.564 | 4.560 | 4.520 | 4.543 | 4.453 |
| 8 KiB | 9.177 | 9.134 | 9.120 | 9.032 | 9.110 | 9.043 | 9.087 | 9.044 |
| 16 KiB | 18.113 | 18.061 | 17.980 | 17.869 | 18.050 | 17.876 | 17.989 | 17.871 |
| 32 KiB | 35.359 | 35.027 | 24.104 | 23.904 | 35.282 | 29.198 | 35.145 | 28.679 |
| 64 KiB | 44.072 | 40.056 | 26.062 | 25.733 | 44.358 | 31.446 | 39.016 | 31.157 |
| 128 KiB | 46.500 | 42.362 | 27.086 | 26.720 | 46.857 | 32.962 | 41.234 | 32.635 |
| 256 KiB | 47.883 | 43.706 | 26.692 | 27.258 | 48.471 | 33.641 | 42.330 | 33.441 |
| 512 KiB | 49.121 | 44.404 | 27.873 | 27.400 | 49.047 | 34.021 | 43.066 | 33.669 |
| 1 MiB | 49.150 | 44.742 | 27.866 | 27.611 | 49.528 | 33.797 | 43.408 | 34.025 |
| 2 MiB | 50.658 | 45.620 | 28.202 | 27.915 | 50.600 | 34.770 | 43.977 | 34.502 |
| 4 MiB | 51.095 | 46.058 | 28.269 | 28.111 | 51.150 | 34.856 | 44.628 | 34.798 |
| 8 MiB | 51.446 | 46.323 | 28.408 | 28.242 | 51.519 | 35.173 | 44.851 | 34.854 |
| 16 MiB | 51.732 | 46.081 | 28.435 | 28.269 | 51.664 | 34.849 | 45.035 | 34.963 |
| 32 MiB | 51.627 | 46.453 | 28.441 | 28.241 | 51.774 | 34.722 | 45.110 | 35.111 |
| 64 MiB | 51.798 | 46.401 | 28.488 | 28.259 | 51.814 | 34.858 | 45.161 | 35.131 |

`cip670.json` 的 SHA-256 为 `e228a394523f307764240a8c649f82fa1b3cad7501faebd3c66a6d296203cb55`。

</details>

<details>
<summary>A5 融合本地读写 · 38 个测点（GB/s）</summary>

| 块大小 | LD2LH | LH2LD |
|---|---:|---:|
| 256 B | 0.077 | 0.077 |
| 512 B | 0.143 | 0.156 |
| 1 KiB | 0.313 | 0.298 |
| 2 KiB | 0.626 | 0.599 |
| 4 KiB | 1.146 | 1.175 |
| 8 KiB | 2.280 | 2.404 |
| 16 KiB | 4.869 | 4.468 |
| 32 KiB | 9.548 | 9.954 |
| 64 KiB | 16.822 | 18.615 |
| 128 KiB | 26.326 | 26.449 |
| 256 KiB | 33.765 | 34.183 |
| 512 KiB | 40.048 | 40.142 |
| 1 MiB | 43.878 | 43.758 |
| 2 MiB | 46.356 | 46.565 |
| 4 MiB | 48.299 | 48.143 |
| 8 MiB | 47.817 | 48.367 |
| 16 MiB | 48.617 | 48.906 |
| 32 MiB | 49.801 | 49.829 |
| 64 MiB | 49.587 | 49.929 |

`local34.json` 的 SHA-256 为 `904f826cf67f475cecf6ae9fec5c5f66e60301e55aacc65b53a89cdbe761e193`。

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
