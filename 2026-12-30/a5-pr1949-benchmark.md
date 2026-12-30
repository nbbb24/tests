# A5 · PR #1949 同机 Provider 与 Proxy 建链验证

2026-12-30 北京时间 · [PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · [7661a5bd](https://gitcode.com/Ascend/memfabric_hybrid/commit/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30) · [前次报告及历史数据](https://github.com/nbbb24/tests/blob/0770ff45875786d12bff5f2b038e874a015f006b/2026-12-30/a5-pr1949-benchmark.md)

**同机双卡建链和读写通过。** Proxy 3 → Provider 4、Proxy 4 → Provider 3 使用 Device URMA。两侧已完成通道握手，两个 Proxy 均通过传输层导入 Provider 内存，未通过 HOST_SHM 映射拷贝。这里的 3 和 4 是物理卡号。

独立部署按每端双卡验收。同机与双端模拟合计，独立部署 76/76，融合部署 342/342，共 418/418 个拷贝测点通过。单卡不在验收范围，本轮未运行，也不作为失败项。主机没有预留大页，默认建池的环境检查失败。下列独立部署的拷贝结果使用 `MF_HOST_SHM_USE_MEMFD=0`。Provider 退出时仍有设备引用未归还。双端均在单机内模拟，未验证真实跨机网络。

## 拷贝校验结果

| 场景 | 通过测点 | 64 MiB 写入 / 读取（GB/s） |
|---|---:|---:|
| 同机独立，双卡 | 38/38 | 39.037 / 24.282 |
| 模拟双端独立，每端双卡 | 38/38 | 41.461 / 26.413 |
| 同机融合 | 152/152 | 45.560 / 35.885 |
| 模拟双端融合 | 152/152 | 46.593 / 34.987 |
| 融合本地读写 | 38/38 | 49.810 / 49.854 |

统计以方向和块大小为单位。每组要求所有参与端返回 0，汇总 JSON 与本次提交、协议、部署模式、预热和拷贝次数一致，19 档数据无重复、无缺失，带宽为正且有限。独立部署的 all 提供 D2rH 和 rH2D，融合的 all 提供 8 个对端方向。本地补测 LD2LH、LH2LD。写入和读取分别采用 D2rH、rH2D，本地组采用 LD2LH、LH2LD。默认建池检查和 2 MiB 单独诊断不计入测点。

两组独立部署在双端模拟中各使用一个 Provider、两个 Proxy。日志 `cfile4link0.log` 和 `cfile4link1.log` 显示，四个 Proxy（rank 1、2、4、5）均各自导入了本端和对端 Provider（rank 0、3）的两份内存。两个 Provider 在 12:00:54 退出时各剩 2 个设备引用。

## 同机传输路径

### 通道和内存导入

`stfilelink.log` 中，三个进程的节点身份均为 127.0.0.1，未设置模拟分组变量。协议为 UBC_CTP。11:58:08 三方分别记录了 [通道创建](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2061) 和 Prepare 成功，两个 Proxy 均在 [导入内存](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1893) 后完成 UpdateRankOptions。

| 角色 | PID | 物理卡 | 传输对象 | 11:58:09 池文件映射 |
|---|---:|---|---|---|
| Provider rank 0 | 2303953 | 3、4 | 为 peer 1、2 分别创建通道 | 4 GiB |
| Proxy rank 1 | 2303954 | 3 | peer 0，导入 4294967296 B | 无 |
| Proxy rank 2 | 2303955 | 4 | peer 0，导入 4294967296 B | 无 |

`pool-maps.log` 记录了运行期间从这三个进程的 `/proc/<pid>/maps` 读取的结果。只有 Provider 映射了 `/dev/shm/memfabric_hybrid_provider_*`。这是 [Provider 的建池步骤](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L174)。两个 Proxy 均未映射池文件，也没有打印 `proxy mapped local provider shm` 或 `local copy degrades to acl`。

### 物理卡和拷贝分组

相同布局加 `--log 0` 和 `ASCEND_GLOBAL_LOG_LEVEL=1` 单独验证 2 MiB。下表由 `plog/tracepair/debug/plog/` 中的 HCCL `AicpuTsUrmaChannel::ParseInputParam` 和 `ub_mem_transport.cc:711` 的 `end recv Finish Msg` 配对得到。

| 角色 | PID | 本端 → 对端物理卡 | 收到 Finish 的时间 |
|---|---:|---|---|
| Proxy rank 1 | 2311975 | 3 → 4 | 11:59:04.196002 |
| Proxy rank 2 | 2311976 | 4 → 3 | 11:59:05.525667 |
| Provider rank 0 | 2311974 | 4 → 3 | 11:59:04.308649 |
| Provider rank 0 | 2311974 | 3 → 4 | 11:59:05.728211 |

`tracepair.log` 中两个 Proxy 在两个方向各有 10 批，每批 64 块。40 条 `BatchDataCopy` 全部为 `localGroups=0, remoteGroups=1`。[BatchCopyData](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/entity/hybm_entity_default.cpp#L1398) 为 remote 组设置 `HostShmPolicy::EXCLUDE`，[GetPrioritedDataOperators](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L484) 据此移除 HOST_SHM。这里的 remote 表示传输分组，进程仍在同一台主机上。

## 新增的同卡过滤是否生效

实机结果和新增分支覆盖需要分开判断。[CanConnectPeerLocked](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L806) 先解析对端端点，解析成功后才检查独立部署的节点和物理卡号。在节点身份有效且匹配时，新逻辑拒绝相同的物理卡。

- **实机**　11:59:02.763945–.764099，Provider 和两个 Proxy 的端点解析共出现 4 次 `match count=0`，涉及 localId 3、4。该拓扑没有可匹配的同卡自环端点。双卡最终选中交叉端点，调试日志没有出现新增的 `Skip Device URMA connection` 告警。因此实机确认了交叉建链，但不能单凭这次选卡证明新增条件触发。
- **定向单测**　使用 [StandaloneSkipsSamePhysicalDeviceOnSameNode](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5545) 的原始用例和两个数据构造辅助函数，在独立目录用项目锁定的 GoogleTest 和本次 RELEASE 静态库编译。仅运行这一个用例。输入包含可以解析的端点，因此可以直接命中新条件。旧库和新库使用相同的用例与头文件。

| 链接的 libmf_hybm_core.a | 同节点、同卡、独立部署 | 结果 |
|---|---|---|
| c3aaac95 | 返回 true，期望 false | 旧版对照失败，见 `unit/control.log` |
| 7661a5bd | 返回 false，命中第 819 行跳过告警 | 1/1 通过，见 `unit/test.log` |

其余断言覆盖融合模式、同节点不同卡、不同服务器、不同超节点和无效节点标识。均保持可连接。

## 建池环境和退出清理

**默认建池缺少大页。** `defaultlink.log` 11:57:48.153403 的首错来自 [CreateProviderMemfd](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1606)。映射 4294967296 字节失败，errno 12。主机 `HugePages_Total=0`、`HugePages_Free=0`、`Hugepagesize=2048 kB`。默认每个 Provider 的 4 GiB 池需要 2048 个这种大页，失败发生在建链之前。未调整系统大页。对照将 `MF_HOST_SHM_USE_MEMFD` 设为 0，使用工作目录内的私有 tmpfs 建池，保留自动的 Device URMA 协议选择。

**Provider 退出时有 2 个未归还的设备引用。** 同机完整扫描在 11:58:42.488811 记录该错误。2 MiB 对照的 CANN plog 显示，主线程 2311974 成功绑定设备 0、0、1。11:59:10.830721 归还一次设备 0，记录 `remain: 1`，随后 `hybm_uninit` 报告仍有 2 个引用。[TrackDeviceRef](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/under_api/vendor/ascend/ascend_api_impl.cpp#L253) 随实际绑定递增，[hybm_uninit](https://gitcode.com/Ascend/memfabric_hybrid/blob/7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30/src/hybm/csrc/hybm_entry.cpp#L138) 在清理时只调用一次 ResetDevice。需要核对每次绑定的归属并逐一归还。此错误不改变 benchmark 的校验结果和退出码。

## 复现步骤

单台 Ascend 950DT，驱动 26.3.0.b050、CANN 9.3.0.P253、Python 3.12.13、GCC 12.3.1、MemFabric Hybrid 1.6.0。采用新源码副本和独立安装目录。11:56:25 切分支，11:56:26–11:57:00 构建，11:57:03 完成 run 安装，11:57:29 完成 kernel 安装和检查。VERSION 与汇总 JSON 的提交号均与 PR 一致。下列命令使用工作目录内的私有 CANN 配置和算子目录。

```bash
W=/home/sxy/pr1949-7661a5b-link1230
P="$W/install"
cd "$W/src"
git switch -c codex/pr1949-link-1230 7661a5bdbc2d1ae191a935a931a8d8c1a0cf9d30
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
export ASCEND_RT_VISIBLE_DEVICES=0,1 MEMFABRIC_PROVIDER_PORT=39910
export MF_HOST_SHM_USE_MEMFD=0 MF_GROUP_JOIN_MAX_TIMEOUT=45
mfcli benchmark --device 0,1 --deployment-mode standalone --direction all \
  --block-size 256B:64M --warmup-count 5 --copy-count 5 --log 1 \
  --ip tcp://127.0.0.1:39908 --result "$W/stfilelink.json"
```

| 日志前缀 | 端口 | 物理卡 | 场景 |
|---|---:|---|---|
| defaultlink | 39904 | 3、4 | 独立，默认建池，不设置两个 MF 变量 |
| stfilelink | 39908 | 3、4 | 同机独立，文件建池 |
| tracepair | 39912 | 3、4 | 同机独立，2 MiB 调试 |
| cfile4link | 39920 | 3、4 与 6、7 | 双端独立，文件建池 |
| ip67 | 39950 | 6、7 | 同机融合 |
| cip67 | 39954 | 6 与 7 | 双端融合 |
| local34 | 39958 | 3、4 | 融合本地，direction local |

双端分别传入 `--group 0` 和 `--group 1`。独立部署双端另设置 `TEST_MF_STANDALONE_NODE_GROUP` 为相应组号。双端日志和 JSON 名称后加组号，组 0 的汇总结果用于统计。融合采用 `--deployment-mode in_process`。部分不重叠卡组并行执行，带宽仅供复查。

12:03:15 复查 `npu-smi info`，物理 3、4、6、7 号卡均为 OK 且无运行进程。

## 完整扫描带宽

<details>
<summary>同机独立，双卡 · 38 个测点（GB/s）</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.285 | 0.285 |
| 512 B | 0.563 | 0.573 |
| 1 KiB | 1.139 | 1.144 |
| 2 KiB | 2.292 | 2.286 |
| 4 KiB | 4.569 | 4.560 |
| 8 KiB | 9.087 | 9.055 |
| 16 KiB | 17.930 | 17.252 |
| 32 KiB | 29.790 | 20.583 |
| 64 KiB | 33.162 | 22.131 |
| 128 KiB | 35.529 | 22.902 |
| 256 KiB | 36.813 | 23.559 |
| 512 KiB | 37.453 | 23.780 |
| 1 MiB | 37.731 | 23.972 |
| 2 MiB | 38.402 | 24.316 |
| 4 MiB | 38.691 | 24.249 |
| 8 MiB | 38.794 | 24.422 |
| 16 MiB | 38.968 | 24.288 |
| 32 MiB | 38.953 | 24.119 |
| 64 MiB | 39.037 | 24.282 |

`stfilelink.json` 的 SHA-256 为 `d358f5ba116c21908982f0525879e9a7418f7588c1e4a67791fe951367cc0c63`。

</details>

<details>
<summary>模拟双端独立，每端双卡 · 38 个测点（GB/s）</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.286 | 0.287 |
| 512 B | 0.571 | 0.571 |
| 1 KiB | 1.144 | 1.146 |
| 2 KiB | 2.288 | 2.290 |
| 4 KiB | 4.561 | 4.537 |
| 8 KiB | 9.095 | 9.021 |
| 16 KiB | 18.078 | 17.782 |
| 32 KiB | 33.027 | 22.728 |
| 64 KiB | 36.465 | 24.226 |
| 128 KiB | 38.381 | 25.049 |
| 256 KiB | 39.427 | 25.481 |
| 512 KiB | 39.899 | 25.707 |
| 1 MiB | 40.241 | 25.833 |
| 2 MiB | 40.920 | 26.089 |
| 4 MiB | 41.174 | 26.238 |
| 8 MiB | 41.441 | 26.329 |
| 16 MiB | 41.537 | 26.394 |
| 32 MiB | 41.569 | 26.392 |
| 64 MiB | 41.461 | 26.413 |

`cfile4link0.json` 的 SHA-256 为 `74e19a5f5a6fc1d4c93c787d4851b3c871c5426acc454dee47c357dafbfb5b53`。

</details>

<details>
<summary>同机融合 · 152 个测点（GB/s）</summary>

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.288 | 0.285 | 0.288 | 0.287 | 0.286 | 0.284 | 0.285 | 0.284 |
| 512 B | 0.577 | 0.569 | 0.577 | 0.574 | 0.566 | 0.564 | 0.564 | 0.562 |
| 1 KiB | 1.153 | 1.133 | 1.153 | 1.148 | 1.145 | 1.142 | 1.145 | 1.140 |
| 2 KiB | 2.306 | 2.293 | 2.304 | 2.289 | 2.267 | 2.260 | 2.267 | 2.254 |
| 4 KiB | 4.585 | 4.542 | 4.578 | 4.555 | 4.531 | 4.510 | 4.533 | 4.496 |
| 8 KiB | 9.167 | 9.107 | 9.131 | 9.089 | 9.126 | 9.049 | 9.099 | 8.999 |
| 16 KiB | 18.187 | 18.025 | 18.070 | 17.949 | 18.101 | 17.790 | 18.011 | 17.791 |
| 32 KiB | 35.568 | 34.949 | 24.236 | 23.536 | 35.315 | 29.812 | 35.339 | 28.781 |
| 64 KiB | 44.353 | 39.392 | 25.913 | 25.429 | 44.422 | 32.285 | 40.035 | 31.400 |
| 128 KiB | 46.973 | 41.641 | 26.811 | 26.392 | 47.029 | 33.678 | 42.399 | 32.832 |
| 256 KiB | 48.317 | 42.518 | 27.315 | 26.360 | 48.453 | 34.165 | 43.667 | 33.575 |
| 512 KiB | 49.247 | 43.501 | 27.620 | 27.024 | 49.124 | 34.446 | 44.327 | 34.054 |
| 1 MiB | 49.598 | 43.890 | 27.689 | 26.775 | 49.563 | 34.914 | 44.653 | 34.264 |
| 2 MiB | 50.713 | 44.647 | 27.868 | 27.616 | 50.648 | 35.811 | 45.350 | 34.741 |
| 4 MiB | 51.211 | 45.037 | 28.066 | 27.212 | 51.186 | 35.759 | 45.935 | 35.015 |
| 8 MiB | 50.849 | 45.440 | 28.199 | 27.928 | 51.543 | 36.299 | 46.228 | 35.130 |
| 16 MiB | 51.287 | 45.432 | 28.260 | 27.364 | 51.284 | 36.388 | 46.449 | 35.216 |
| 32 MiB | 51.435 | 45.585 | 28.160 | 28.005 | 51.649 | 36.222 | 46.421 | 35.258 |
| 64 MiB | 51.606 | 45.560 | 28.197 | 27.933 | 51.568 | 35.885 | 46.365 | 35.274 |

`ip67.json` 的 SHA-256 为 `54f2c26845ccc6848a15f6f84a4a979fcd5b6dc11a68067a5812f046934a723f`。

</details>

<details>
<summary>模拟双端融合 · 152 个测点（GB/s）</summary>

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.286 | 0.287 | 0.289 | 0.285 | 0.286 | 0.286 | 0.287 | 0.286 |
| 512 B | 0.569 | 0.565 | 0.572 | 0.567 | 0.575 | 0.572 | 0.575 | 0.572 |
| 1 KiB | 1.154 | 1.144 | 1.152 | 1.146 | 1.150 | 1.146 | 1.147 | 1.144 |
| 2 KiB | 2.308 | 2.293 | 2.310 | 2.278 | 2.297 | 2.288 | 2.292 | 2.283 |
| 4 KiB | 4.601 | 4.572 | 4.590 | 4.568 | 4.582 | 4.567 | 4.586 | 4.555 |
| 8 KiB | 9.163 | 9.112 | 9.114 | 9.068 | 9.132 | 9.079 | 9.099 | 9.042 |
| 16 KiB | 17.972 | 17.739 | 17.746 | 17.588 | 18.117 | 17.887 | 18.080 | 17.896 |
| 32 KiB | 35.785 | 35.367 | 24.300 | 23.354 | 35.592 | 28.933 | 35.383 | 28.295 |
| 64 KiB | 44.456 | 40.300 | 25.936 | 25.628 | 44.518 | 31.371 | 40.235 | 30.854 |
| 128 KiB | 47.145 | 42.637 | 26.864 | 26.495 | 47.025 | 32.772 | 42.594 | 32.343 |
| 256 KiB | 48.571 | 43.857 | 27.288 | 27.066 | 48.545 | 33.429 | 43.884 | 33.048 |
| 512 KiB | 49.340 | 44.511 | 27.581 | 27.366 | 49.229 | 33.766 | 44.444 | 33.460 |
| 1 MiB | 49.535 | 44.774 | 27.714 | 27.545 | 49.592 | 33.920 | 44.835 | 33.676 |
| 2 MiB | 50.665 | 45.706 | 28.018 | 27.840 | 50.748 | 34.423 | 45.674 | 34.172 |
| 4 MiB | 51.174 | 46.155 | 28.154 | 27.957 | 51.276 | 34.726 | 46.110 | 34.424 |
| 8 MiB | 51.568 | 46.454 | 28.267 | 28.150 | 51.560 | 34.875 | 46.362 | 34.547 |
| 16 MiB | 51.774 | 46.497 | 28.340 | 28.063 | 51.769 | 34.938 | 46.437 | 34.585 |
| 32 MiB | 51.651 | 46.538 | 28.215 | 28.219 | 51.775 | 35.000 | 46.452 | 34.649 |
| 64 MiB | 51.867 | 46.593 | 28.367 | 28.217 | 51.850 | 34.987 | 46.529 | 34.685 |

`cip670.json` 的 SHA-256 为 `7080d6c57e31c96098038b68eaf18c3f5046840ba8ddd0f899aa79160d759ad8`。

</details>

<details>
<summary>融合本地读写 · 38 个测点（GB/s）</summary>

| 块大小 | LD2LH | LH2LD |
|---|---:|---:|
| 256 B | 0.076 | 0.081 |
| 512 B | 0.162 | 0.155 |
| 1 KiB | 0.270 | 0.289 |
| 2 KiB | 0.472 | 0.657 |
| 4 KiB | 0.929 | 1.317 |
| 8 KiB | 1.853 | 2.642 |
| 16 KiB | 3.737 | 4.608 |
| 32 KiB | 7.459 | 9.486 |
| 64 KiB | 14.274 | 18.140 |
| 128 KiB | 25.698 | 26.409 |
| 256 KiB | 33.006 | 34.286 |
| 512 KiB | 39.451 | 40.028 |
| 1 MiB | 44.075 | 44.087 |
| 2 MiB | 46.755 | 46.651 |
| 4 MiB | 47.372 | 47.507 |
| 8 MiB | 48.001 | 48.195 |
| 16 MiB | 48.609 | 48.233 |
| 32 MiB | 49.718 | 49.614 |
| 64 MiB | 49.810 | 49.854 |

`local34.json` 的 SHA-256 为 `e34dc2d317884bef52ea7e7d054006f93a6674dd880019dae7db4fb19a9ac40b`。

</details>
