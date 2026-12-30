# A5 · PR #1949 同机 Provider 与 Proxy 建链复测

2026-12-30 北京时间 · [PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · [c3aaac95](https://gitcode.com/Ascend/memfabric_hybrid/commit/c3aaac950b34419dd2c4602e9c895c2a07ad863c)

**同机双卡确认走 Device URMA 建链和读写，没有走 HOST_SHM 拷贝。** 在本机绕过大页不足后，物理 4、5 号卡上 D2rH 和 rH2D 共 38/38 个测点校验通过。单卡同机仍尝试建链，但选不到可以连接本卡的端点，无法进入拷贝。默认建池也仍受大页限制。整体未全通过。

## 同机双卡的直接证据

`stfilelink.log` 中三个进程的节点身份相同，均为 127.0.0.1，未设置双端模拟的节点分组变量。A5 自动选择 `device_urma`，三方数据操作类型均为 256，协议为 UBC_CTP。每一方均有传输层成功记录。

| 角色 | PID | 物理卡 | 11:29:31 建链和内存导入 | 同一秒进程的池文件映射 |
|---|---:|---|---|---|
| Provider rank 0 | 2083845 | 4、5 | 向 peer 2、1 各创建 1 个通道，均 Prepare 成功 | 映射了 4 GiB |
| Proxy rank 1 | 2083846 | 4 | peer 0 创建 1 个通道，Prepare 成功，导入 4 GiB 并更新成功 | 无 |
| Proxy rank 2 | 2083847 | 5 | peer 0 创建 1 个通道，Prepare 成功，导入 4 GiB 并更新成功 | 无 |

摘录按 PID 对齐，省略地址和线程号。

```text
11:29:31.036795  2083847  device_urma created channels, peer=0 channels=1
11:29:31.037145  2083847  ImportRemoteMemKeysLocked imported mem, peer: 0 ... size: 4294967296
11:29:31.038857  2083845  device_urma created channels, peer=2 channels=1
11:29:31.039818  2083846  device_urma created channels, peer=0 channels=1
11:29:31.040354  2083846  ImportRemoteMemKeysLocked imported mem, peer: 0 ... size: 4294967296
11:29:31.045540  2083845  device_urma created channels, peer=1 channels=1
```

**如何解释日志里的 shm**　[ReserveMemorySpace](https://gitcode.com/Ascend/memfabric_hybrid/blob/c3aaac950b34419dd2c4602e9c895c2a07ad863c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L174) 在 Provider 侧仍调用 MapProviderShm 建池。运行中读取本轮三个进程的 `/proc/<pid>/maps`，结果保存为 `pool-maps.log`。仅 Provider 映射了 `/dev/shm/memfabric_hybrid_provider_*`。两个 Proxy 都没有映射这个文件，日志也没有出现上轮的 `proxy mapped local provider shm` 和 `local copy degrades to acl`。用文件分配内存池和 Proxy 通过共享映射访问该池是两个独立步骤。

### HCCL 和实际拷贝路径

另用 `tracepair.log` 在相同 4、5 号卡上重跑 2 MiB，打开 `--log 0` 和 `ASCEND_GLOBAL_LOG_LEVEL=1`。11:30:22 的 `plog/tracepair/debug/plog/` 记录了 HcommChannelCreate 的 AICPU 引擎以及 `AicpuTsUrmaChannel::ParseInputParam` 的物理卡对。

| 进程 | 本端物理卡 → 对端物理卡 | HcommChannelCreate 完成次数 |
|---|---|---:|
| Provider 2091082 | 4 → 5、5 → 4 | 2 |
| Proxy 2091083 | 4 → 5 | 1 |
| Proxy 2091084 | 5 → 4 | 1 |

例如 11:30:25.447644，Proxy 2091084 的 `ub_mem_transport.cc:711` 完成 Finish 消息接收，`rank[5], rmtRank[4]`，协议 UB_CTP。这里是物理卡号。应用层对应 Proxy rank 2 与 Provider rank 0。

两个 Proxy 的 `BatchCopyData` 在两个方向各记录 10 批，每批 64 块。40 条记录全部为 `localGroups=0, remoteGroups=1`。写入及读取校验通过，结果为 27.631 和 20.642 GB/s。此诊断不重复计入完整扫描。

## 同一提交的验证结果

| 场景 | 完整扫描 | 64 MiB 写 / 读（GB/s） |
|---|---:|---:|
| 同机独立，双卡 | 38/38 | 43.192 / 27.952 |
| 双端独立，每端双卡 | 38/38 | 44.660 / 27.871 |
| 同机融合 | 152/152 | 46.629 / 36.501 |
| 模拟双端融合 | 152/152 | 46.441 / 36.987 |
| 融合本地读写 | 38/38 | 49.873 / 49.871 |
| 同机独立，双卡默认建池 | 分配大页失败 | 未开始 |
| 同机独立，单卡文件建池 | 不能连接本卡 | 未开始 |
| 双端独立，每端单卡文件建池 | 本端选卡失败 | 未开始 |

独立部署成功项均设置了 `MF_HOST_SHM_USE_MEMFD=0`。完整扫描按方向和块大小计数，要求所有端正常退出并核验结果矩阵。融合 `all` 有 8 个对端方向，独立 `all` 有 D2rH 和 rH2D 两个方向，另补测融合本地的 LD2LH、LH2LD。上表写入和读取分别采用 D2rH、rH2D，本地组采用 LD2LH、LH2LD。

### 双端模拟的对照

- 每端双卡时，`cfile4link0.log` 的 Proxy rank 1、2 和 `cfile4link1.log` 的 Proxy rank 4、5 均分别向 Provider rank 0、3 创建通道并导入各自的 4 GiB 内存。两组都返回 0，两个 Provider 退出时各有 2 个设备引用未归还。
- 每端单卡时，`cfilelink1.log` 11:36:09.880999 的 rank 3 确实为另一组的 Provider rank 0 创建了通道。然而 11:36:09.873484 和 11:36:10.669600 两组各自的本端选卡均失败，分别为 rank 1 的物理卡 4 和 rank 3 的物理卡 5。两组均在入组失败后返回 1。只看一条跨组通道创建日志会误判同机结果。

### 源码如何选择路径

1. [SmemBmValidateDataOp](https://gitcode.com/Ascend/memfabric_hybrid/blob/c3aaac950b34419dd2c4602e9c895c2a07ad863c/src/smem/csrc/smem_bm/smem_bm.cpp#L455) 不再自动为独立部署的 Device URMA 增加 HOST_SHM 位。[ShouldSkipSameNodeShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/c3aaac950b34419dd2c4602e9c895c2a07ad863c/src/hybm/csrc/mm/hybm_conn_based_segment.h#L157) 对本轮未显式指定 HOST_SHM 的同机 Device URMA 返回 true。同机对端因此也进入了传输准备流程。
2. [PreparePeerChannelsLocked](https://gitcode.com/Ascend/memfabric_hybrid/blob/c3aaac950b34419dd2c4602e9c895c2a07ad863c/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1948) 选择可连接的 Provider 端点，再由 [CreatePeerChannelsLocked](https://gitcode.com/Ascend/memfabric_hybrid/blob/c3aaac950b34419dd2c4602e9c895c2a07ad863c/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2052) 创建 Hcomm 通道。准备通道和导入内存是两个阶段，首次 Prepare 打印的 `imports: 0` 后还有内存导入和更新记录。
3. [BatchCopyData](https://gitcode.com/Ascend/memfabric_hybrid/blob/c3aaac950b34419dd2c4602e9c895c2a07ad863c/src/hybm/csrc/entity/hybm_entity_default.cpp#L1398) 将远端组的策略设为 `HostShmPolicy::EXCLUDE`。[GetPrioritedDataOperators](https://gitcode.com/Ascend/memfabric_hybrid/blob/c3aaac950b34419dd2c4602e9c895c2a07ad863c/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L484) 按该策略删除 HOST_SHM 操作。分组名 remote 在这里表示传输路径，不代表使用了两台物理机。

### 为什么单卡建不起来

本机使用 UBC_CTP。单卡时，Provider 只有一张候选卡，Proxy 也用同一卡。对端发布的端点中没有匹配本卡的自环端点。[ParsePrivateDataToEndpointDesc](https://gitcode.com/Ascend/memfabric_hybrid/blob/c3aaac950b34419dd2c4602e9c895c2a07ad863c/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L285) 在严格匹配下要求恰有一个 `remoteId == localId` 或通配端点。[CanConnectPeerLocked](https://gitcode.com/Ascend/memfabric_hybrid/blob/c3aaac950b34419dd2c4602e9c895c2a07ad863c/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L805) 拒绝不匹配的候选，[SelectProviderCard](https://gitcode.com/Ascend/memfabric_hybrid/blob/c3aaac950b34419dd2c4602e9c895c2a07ad863c/src/hybm/csrc/transport/common/card_selector.cpp#L48) 先检查可连接性，之后才考虑同物理 ID 优先。候选为空时返回 `BM_NOT_CONNECTED`。后续 join 失败由此触发，延长等待时间无法增加端点。

若要求同机一定走 Device URMA，本机应为每组提供至少两张相互可达的卡。单卡建议在入组前明确提示缺少可用的自环端点。若产品还要求支持同卡，需单独确定自环支持或显式启用 SHM 的策略。

### 默认建池、单卡和退出清理

- `defaultlink.log` 11:29:10.413361，Provider 在 [CreateProviderMemfd](https://gitcode.com/Ascend/memfabric_hybrid/blob/c3aaac950b34419dd2c4602e9c895c2a07ad863c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1606) 首先出现 4 GiB mmap 失败，errno 12。主机 2 MiB 大页总数和空闲数均为 0，建池需要 2048 页。没有修改系统大页池。其余独立部署测试改用文件建池，设置 `MF_HOST_SHM_USE_MEMFD=0` 并使用私有 tmpfs。
- `solofilelink.log` 的 Provider 2094779 与 Proxy 2094780 均用物理 4 号卡。11:30:49.693809 起两侧先后记录 `match count=0 localId=4`、`no compatible provider card, initiatorRank=1 phyId=4` 及 `prepare transport failed ... ret=-101`。单卡已能建池，随后在选卡阶段失败，无读写测点。
- `stfilelink.log` 11:30:02.895980 与 `tracepair.log` 11:30:30.715450 都在 Provider 退出时报告剩余设备引用 2。后者主线程 2091082 在 CANN plog 中成功绑定逻辑设备 0、0、1，退出阶段只归还一次设备 0，日志为 `remain: 1`。[引用计数](https://gitcode.com/Ascend/memfabric_hybrid/blob/c3aaac950b34419dd2c4602e9c895c2a07ad863c/src/hybm/csrc/under_api/vendor/ascend/ascend_api_impl.cpp#L253) 随成功绑定增加，[hybm_uninit](https://gitcode.com/Ascend/memfabric_hybrid/blob/c3aaac950b34419dd2c4602e9c895c2a07ad863c/src/hybm/csrc/hybm_entry.cpp#L138) 只调用一次 ResetDevice。需按成功绑定次数和设备配对归还。该错误未改变拷贝校验及进程返回码。

## 复现方式

环境为单台 Ascend 950DT，驱动 26.3.0.b050、CANN 9.3.0.P253、MemFabric Hybrid 1.6.0。使用新目录 `/home/sxy/pr1949-c3aaac9-link1230`。11:27:32 切到新分支，11:27:52–11:28:25 构建，11:28:29 完成 run 包安装，11:28:55 完成 kernel 安装和检查。VERSION 和结果 JSON 中的版本均核对到本次提交。11:37:07 复查物理卡 4–7 全部为 OK，均无运行进程。测试前逐组检查 `npu-smi info` 的健康状态及进程。每个运行环境只映射所选物理卡。

以下命令在与下方历史记录相同的私有 Python、CANN 和 tmpfs 环境中执行，安装目录和算子为本次独立副本。

```bash
W=/home/sxy/pr1949-c3aaac9-link1230
P="$W/install"
cd "$W/src"
git switch -c codex/pr1949-link-1230 c3aaac950b34419dd2c4602e9c895c2a07ad863c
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

同机双卡实验将私有 vendors 只读映射到 CANN 的 OPP 目录，物理 4、5 映射为环境内的 0、1。

```bash
export ASCEND_OPP_PATH=/usr/local/Ascend/cann/opp
export ASCEND_RT_VISIBLE_DEVICES=0,1 MEMFABRIC_PROVIDER_PORT=39810
export MF_HOST_SHM_USE_MEMFD=0 MF_GROUP_JOIN_MAX_TIMEOUT=45
mfcli benchmark --device 0,1 --deployment-mode standalone --direction all \
  --block-size 256B:64M --warmup-count 5 --copy-count 5 --log 1 \
  --ip tcp://127.0.0.1:39808 --result "$W/stfilelink.json"
```

默认组不设置上述两个 MF 变量。模拟双端沿用历史记录的分组参数和不同进程组，独立部署每端以 `TEST_MF_STANDALONE_NODE_GROUP` 划分节点身份。所有端都在同一台 A5 上，未覆盖真实跨机网络。独立部署和融合部署使用不同卡组，部分时段并行。带宽仅用于复查。

| 日志前缀 | 端口 | 物理卡分组 | 说明 |
|---|---:|---|---|
| defaultlink | 39804 | 4、5 | 同机独立，默认建池 |
| stfilelink | 39808 | 4、5 | 同机独立，文件建池 |
| tracepair | 39812 | 4、5 | 同机独立，2 MiB 调试 |
| solofilelink | 39816 | 4 | 同机独立，单卡 |
| cfile4link | 39820 | 4、5 与 6、7 | 双端独立，每端双卡 |
| cfilelink | 39824 | 4 与 5 | 双端独立，每端单卡 |
| ip67 | 39850 | 6、7 | 同机融合 |
| cip67 | 39854 | 6 与 7 | 双端融合 |
| local67 | 39858 | 6、7 | 融合本地读写 |

同日先取得的 `0b41bd61` 与本次 `c3aaac95` 的 Git tree 都为 `7ef2e26facff73cc96b6858dc2036d6c6016cbd0`。前者也在 6、7 号卡上验证了同机双卡通过、只暴露 6 号卡时选卡失败。上表及下方数据只统计重新构建后的 `c3aaac95`。

## 本次完整扫描的带宽

<details>
<summary>同机独立，双卡 · 38 个测点（GB/s）</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.287 | 0.287 |
| 512 B | 0.573 | 0.573 |
| 1 KiB | 1.135 | 1.136 |
| 2 KiB | 2.287 | 2.280 |
| 4 KiB | 4.585 | 4.572 |
| 8 KiB | 9.082 | 9.019 |
| 16 KiB | 17.908 | 17.871 |
| 32 KiB | 32.362 | 23.291 |
| 64 KiB | 36.564 | 25.109 |
| 128 KiB | 38.906 | 26.200 |
| 256 KiB | 40.540 | 26.802 |
| 512 KiB | 41.228 | 27.242 |
| 1 MiB | 41.663 | 27.381 |
| 2 MiB | 42.397 | 27.710 |
| 4 MiB | 42.552 | 27.820 |
| 8 MiB | 42.826 | 27.955 |
| 16 MiB | 43.168 | 27.993 |
| 32 MiB | 42.939 | 28.004 |
| 64 MiB | 43.192 | 27.952 |

`stfilelink.json` 的 SHA-256 为 `6fd1b268d42e8fd48d19c1e1552327e152a37f0588b5eaa9f12594e4c573e11f`。

</details>

<details>
<summary>双端独立，每端双卡 · 38 个测点（GB/s）</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.287 | 0.285 |
| 512 B | 0.574 | 0.572 |
| 1 KiB | 1.142 | 1.140 |
| 2 KiB | 2.282 | 2.270 |
| 4 KiB | 4.566 | 4.528 |
| 8 KiB | 9.042 | 8.974 |
| 16 KiB | 17.948 | 17.835 |
| 32 KiB | 34.561 | 23.845 |
| 64 KiB | 38.673 | 25.457 |
| 128 KiB | 40.968 | 26.347 |
| 256 KiB | 42.027 | 26.852 |
| 512 KiB | 42.726 | 27.082 |
| 1 MiB | 43.067 | 27.217 |
| 2 MiB | 43.838 | 27.538 |
| 4 MiB | 44.251 | 27.677 |
| 8 MiB | 44.431 | 27.802 |
| 16 MiB | 44.491 | 27.823 |
| 32 MiB | 44.668 | 27.840 |
| 64 MiB | 44.660 | 27.871 |

`cfile4link0.json` 的 SHA-256 为 `cd90089d63780e22a37702a63c2b6d109e798bca7bb9c2c065af61cae831e8c7`。

</details>

<details>
<summary>同机融合 · 152 个测点（GB/s）</summary>

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.285 | 0.287 | 0.287 | 0.286 | 0.286 | 0.283 | 0.286 | 0.284 |
| 512 B | 0.577 | 0.573 | 0.575 | 0.573 | 0.574 | 0.570 | 0.571 | 0.570 |
| 1 KiB | 1.154 | 1.141 | 1.151 | 1.145 | 1.149 | 1.141 | 1.146 | 1.142 |
| 2 KiB | 2.302 | 2.295 | 2.302 | 2.287 | 2.296 | 2.280 | 2.284 | 2.271 |
| 4 KiB | 4.594 | 4.573 | 4.574 | 4.560 | 4.580 | 4.523 | 4.569 | 4.536 |
| 8 KiB | 9.144 | 9.123 | 9.109 | 9.054 | 9.108 | 9.055 | 9.108 | 9.031 |
| 16 KiB | 18.139 | 18.009 | 17.945 | 17.840 | 18.081 | 17.826 | 17.963 | 17.833 |
| 32 KiB | 35.625 | 35.339 | 21.540 | 21.012 | 35.238 | 30.032 | 35.354 | 29.159 |
| 64 KiB | 44.372 | 40.238 | 22.635 | 22.486 | 44.173 | 32.509 | 40.000 | 32.190 |
| 128 KiB | 46.965 | 42.574 | 23.451 | 23.230 | 46.001 | 34.037 | 42.461 | 33.780 |
| 256 KiB | 48.403 | 43.783 | 23.829 | 23.803 | 48.459 | 34.766 | 43.766 | 34.630 |
| 512 KiB | 49.231 | 44.455 | 24.076 | 23.876 | 49.177 | 35.229 | 44.419 | 35.121 |
| 1 MiB | 49.552 | 44.773 | 24.140 | 23.957 | 49.527 | 35.443 | 44.746 | 35.404 |
| 2 MiB | 50.622 | 45.630 | 24.460 | 24.184 | 50.547 | 35.881 | 45.568 | 35.859 |
| 4 MiB | 51.115 | 46.076 | 24.499 | 24.300 | 51.118 | 36.185 | 46.045 | 36.055 |
| 8 MiB | 51.473 | 46.343 | 24.598 | 24.376 | 51.470 | 36.383 | 46.242 | 36.339 |
| 16 MiB | 51.665 | 46.501 | 24.655 | 24.478 | 51.624 | 36.411 | 46.372 | 36.462 |
| 32 MiB | 51.757 | 46.583 | 24.785 | 24.517 | 51.461 | 36.411 | 46.493 | 36.424 |
| 64 MiB | 51.715 | 46.629 | 24.646 | 24.499 | 51.719 | 36.501 | 46.579 | 36.448 |

`ip67.json` 的 SHA-256 为 `ac3aff2cdf720224ee2c62102dfeb7a90b3dd8e9e603818ced24cf9ce689d567`。

</details>

<details>
<summary>模拟双端融合 · 152 个测点（GB/s）</summary>

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.289 | 0.287 | 0.289 | 0.286 | 0.285 | 0.282 | 0.285 | 0.284 |
| 512 B | 0.576 | 0.575 | 0.577 | 0.573 | 0.574 | 0.571 | 0.571 | 0.571 |
| 1 KiB | 1.154 | 1.143 | 1.154 | 1.142 | 1.151 | 1.140 | 1.147 | 1.138 |
| 2 KiB | 2.278 | 2.260 | 2.295 | 2.276 | 2.297 | 2.281 | 2.283 | 2.281 |
| 4 KiB | 4.586 | 4.499 | 4.471 | 4.562 | 4.584 | 4.564 | 4.573 | 4.559 |
| 8 KiB | 9.154 | 8.957 | 9.127 | 9.049 | 9.119 | 9.076 | 9.117 | 9.054 |
| 16 KiB | 18.062 | 17.976 | 17.923 | 17.465 | 17.989 | 17.807 | 18.048 | 17.912 |
| 32 KiB | 35.417 | 35.056 | 24.238 | 22.847 | 35.345 | 30.386 | 35.052 | 29.556 |
| 64 KiB | 44.376 | 40.085 | 25.876 | 25.617 | 44.115 | 32.865 | 39.797 | 32.146 |
| 128 KiB | 46.894 | 42.444 | 26.739 | 26.582 | 46.979 | 34.419 | 42.329 | 33.723 |
| 256 KiB | 48.303 | 43.642 | 27.236 | 27.088 | 48.413 | 35.231 | 43.639 | 34.565 |
| 512 KiB | 49.082 | 44.413 | 27.519 | 27.385 | 49.170 | 35.593 | 43.533 | 34.968 |
| 1 MiB | 49.514 | 44.737 | 27.620 | 27.430 | 49.547 | 35.786 | 44.731 | 35.218 |
| 2 MiB | 50.548 | 45.622 | 27.890 | 27.800 | 50.675 | 36.385 | 45.620 | 35.772 |
| 4 MiB | 51.155 | 46.074 | 28.030 | 27.928 | 51.127 | 36.633 | 45.971 | 35.974 |
| 8 MiB | 51.236 | 46.328 | 28.003 | 28.097 | 51.359 | 36.883 | 46.275 | 36.286 |
| 16 MiB | 50.992 | 46.432 | 28.120 | 28.131 | 51.552 | 36.889 | 46.434 | 36.394 |
| 32 MiB | 51.267 | 46.042 | 28.211 | 27.965 | 51.557 | 36.914 | 46.523 | 36.311 |
| 64 MiB | 51.323 | 46.441 | 28.218 | 28.201 | 51.757 | 36.987 | 46.450 | 36.464 |

`cip670.json` 的 SHA-256 为 `6c0ea3502a0bea172170f61003b84cd2f3e8899695bd5b7452636b270f949d64`。

</details>

<details>
<summary>融合本地读写 · 38 个测点（GB/s）</summary>

| 块大小 | LD2LH | LH2LD |
|---|---:|---:|
| 256 B | 0.072 | 0.082 |
| 512 B | 0.161 | 0.151 |
| 1 KiB | 0.291 | 0.299 |
| 2 KiB | 0.618 | 0.593 |
| 4 KiB | 1.414 | 1.188 |
| 8 KiB | 2.824 | 2.368 |
| 16 KiB | 4.602 | 4.721 |
| 32 KiB | 9.770 | 9.410 |
| 64 KiB | 17.082 | 18.466 |
| 128 KiB | 26.266 | 26.817 |
| 256 KiB | 33.929 | 34.341 |
| 512 KiB | 40.074 | 40.303 |
| 1 MiB | 43.876 | 44.049 |
| 2 MiB | 46.808 | 47.041 |
| 4 MiB | 47.343 | 47.861 |
| 8 MiB | 48.746 | 47.974 |
| 16 MiB | 48.588 | 48.615 |
| 32 MiB | 49.785 | 49.752 |
| 64 MiB | 49.873 | 49.871 |

`local67.json` 的 SHA-256 为 `d4ff416de7ed371e856c26927b030774f1947ed6959569d2def5556186eb7716`。

</details>

---

<details>

<summary>历史对照 · 2db3ab57 · 以下结果仅适用于本次改动之前的版本</summary>

## 旧版 2db3ab57 验证记录

2026-12-30 · [PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · [2db3ab57](https://gitcode.com/Ascend/memfabric_hybrid/commit/2db3ab5797f2ba27ae21e81d50d090f73b0c0562) · [上轮 aab316f5](../2026-12-28/a5-pr1949-benchmark.md)

**按本机默认配置验收，整体未通过。** 融合部署全部通过。独立部署在同机双卡和模拟双端各一卡时均无法创建 Provider 内存池，未进入拷贝。设置 `MF_HOST_SHM_USE_MEMFD=0` 并使用私有 tmpfs 后，独立部署四种布局的读写校验全部通过。

**旧版 2db3ab57 当时通过共享映射避开了单卡选卡问题。** 该提交比 aab316f5 多 23 个提交。同机单卡和模拟双端各一卡从入组失败变为各通过 38 个测点。以下两点仍需处理。

- 同机独立的本地 URMA 加速因 EID 查询失败回退到 ACL。
- 独立部署的 Provider 退出时仍有未归还的设备引用。单卡剩 1，双卡剩 2。进程退出后复查 4、5、6、7 号卡均为 OK 且无运行进程。

## 完成的扫描

| 场景 | 配置 | 拷贝校验 | 64 MiB 写 / 读（GB/s） | 退出时设备引用 |
|---|---|---:|---:|---|
| 同机融合 | 默认 | 152/152 | 46.567 / 36.365 | 未见报错 |
| 模拟双端融合 | 默认 | 152/152 | 46.564 / 37.164 | 未见报错 |
| 融合本地读写 | 默认 | 38/38 | 49.819 / 49.611 | 未见报错 |
| 同机单卡独立 | 文件映射 | 38/38 | 48.917 / 33.826 | 剩 1 |
| 同机双卡独立 | 文件映射 | 38/38 | 39.274 / 33.188 | 剩 2 |
| 模拟双端独立，每端单卡 | 文件映射 | 38/38 | 46.064 / 26.870 | 各剩 1 |
| 模拟双端独立，每端双卡 | 文件映射 | 38/38 | 38.027 / 24.054 | 各剩 2 |

共 494 个方向与块大小组合，其中默认融合 342 个、调整配置后的独立部署 152 个。**两次默认独立部署失败单列，不计入 494 个测点。** 所有完成扫描的参与进程均返回 0。表中写、读为 D2rH、rH2D，融合本地为 LD2LH、LH2LD。融合 `all` 覆盖 8 个对端方向，独立 `all` 只提供 D2rH 和 rH2D。融合的本地两方向通过 `--direction local` 单独补测。

本轮只使用一台 A5。双端使用不同的物理卡和进程组模拟跨机。未测试真实跨机链路。

## 失败原因与上轮对照

### 默认独立部署在建池时失败

本机 `HugePages_Total=0`、`HugePages_Free=0`、`Hugepagesize=2048 kB`。普通可用内存约 1.36 TiB。单个 Provider 创建 4 GiB DRAM 池需要 2048 个这种大页。未调整系统大页池。

| 日志 | 北京时间 | Provider | 最先失败的调用 |
|---|---|---|---|
| `st.log` | 11:04:33 | rank 0 | `CreateProviderMemfd` 映射 4294967296 B，errno 12 |
| `cdef0.log` | 11:04:50 | rank 0 | 同上 |
| `cdef1.log` | 11:04:51 | rank 2 | 同上 |

[MapProviderShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1626) 默认读取 `MF_HOST_SHM_USE_MEMFD=1`，调用 [CreateHugeMemfd](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/common/hybm_host_shm_util.cpp#L105) 创建 `MFD_HUGETLB` 文件，随后 [CreateProviderMemfd](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1593) 在第 1606 行记录 mmap 返回的 ENOMEM。创建失败后直接退出，没有自动改用普通页。其后的 `bm.create2` 和 Proxy 的 `peer failed` 由此触发。各参与端退出码均为 1，尚未执行方向校验。

对照将独立部署各端的 `MF_HOST_SHM_USE_MEMFD` 设为 0，保留同样的私有 tmpfs。此时走文件共享内存分支，使用 `/dev/shm`。建议在启动前核算每个 Provider 的大页需求，缺页时明确给出配置提示。

### 同机共享内存对端已跳过 URMA 选卡

上轮关闭 memfd 以后，单卡同机及双端各一卡都在入组时出现 `no compatible provider card`。本轮以同样的 4、5 号卡复测，双端中两组 Provider/Proxy 各共用一张物理卡，节点身份分别为 127.0.0.1 和 127.0.0.2，日志 `cfile0.log`、`cfile1.log` 显示两端均完成入组并正常退出。

[455d7fe5](https://gitcode.com/Ascend/memfabric_hybrid/commit/455d7fe529434ca40465836beee6a2bf08b7c036) 调整了同机对端处理。当前 [ImportEntityExchangeInfo](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/entity/hybm_entity_default.cpp#L973) 按节点身份标记 `localShmPeer`，[CanPrepareTransportPeer](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/entity/hybm_entity_default.cpp#L932) 跳过这些对端，导入内存时 [第 1696 行](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/entity/hybm_entity_default.cpp#L1696) 也跳过同机传输密钥。这样本地 Proxy 可以直接使用共享内存，无需通过没有自环的 UBC_CTP 拓扑向本卡建链。最新提交还将远端的 [Proxy 选卡](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1957) 移入 Device URMA。

单卡对照 `solofile.log` 中，11:06:17–18 的 Provider 和 Proxy 均为物理 4，11:06:22 Proxy 已映射本地 Provider 共享内存。故本轮可以把上次的选卡故障与大页不足分别判断。

### 同机独立拷贝触发 ACL 回退

`solofile.log` 11:07:00，物理卡 4 的 Proxy 进程 1892858 在 `dcmi_eid_list` 阶段收到 −8005，随后打印 `local copy degrades to acl`。因为项目允许回退，拷贝校验通过不能证明同机 URMA 加速已经可用。

[TryLocalUrmaBatch](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1056) 在每批 64–65536 块时尝试本地 URMA，按本轮 128 MiB 一批，对应 2 KiB 至 2 MiB。[GetDevices](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/transport/hybm_urma_eid_query.cpp#L293) 在任一设备索引的 EID 列表查询失败时返回错误。`eid_count=32` 是输入容量，不能据此认定取到了 32 个 EID。[HybmLocalCopyWrapper::Init](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/common/hybm_local_copy_wrapper.cpp#L38) 记录告警并保留回退路径，随后 [HostComposeDataOp](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L320) 走 HOST_SHM 的 [BatchCopyRegisteredAsync](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/data_operation/host/hybm_data_op_host_shm.cpp#L201)。

在物理 4、5 上单独加载 `libdcmi.so`，不加载 MemFabric。两卡的 `dcmiv2_get_urma_device_cnt` 均返回 4。逐个调用 `dcmiv2_get_eid_list_by_urma_dev_index`，索引 0、1、2 各自返回 1、1、8 个 EID，索引 3 均返回 −8005。复现记录在 `dcmi.log`。这将错误定位到 DCMI 接口，驱动内部的具体失败原因尚未确认。

`trace64.log` 是单独的 2 MiB 对照（端口 39542，每批 64 块，预热及计时各 5 次）。11:10:06 两个 Proxy 的 plog 均记录 DSMI opcode 0x63f、错误码 7，随后两侧均记录回退 ACL。D2rH、rH2D 带宽分别为 35.265、29.388 GB/s。此诊断不计入全量扫描。建议先确认该 HDK 上索引 3 的 EID 是否可查，再验证实际加速路径。

### 独立部署退出时仍有设备引用残留

双卡诊断的 Provider 主线程 1923457 在 CANN plog 中三次成功绑定设备，依次为 0、0、1。对应 [GVA 初始化](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/driver/hybm_gva.cpp#L84)、[内存段强制绑定](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/mm/hybm_mem_segment.cpp#L410) 及 [URMA 打开设备](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L854)。工作线程 1924326 的调用未计入主线程。

`trace64.log` 于 11:10:08 记录 `SmemBmEntry::Uninitialize complete`。11:10:10 主线程归还一次设备 0，`remain: 1`，随即记录全局剩 2。[TrackDeviceRef](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/under_api/vendor/ascend/ascend_api_impl.cpp#L253) 对实际成功的绑定逐次增加引用，但 [hybm_uninit](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/hybm_entry.cpp#L138) 在清理动态库之前只执行一次 `ResetDevice(initedDeviceId)`。函数返回 void，日志中的 ERROR 不改变 benchmark 退出码。

建议在卸载动态库前由持有引用的线程配对归还本库取得的每个设备引用。回归时同时检查拷贝校验、每次 reset 的返回值和最终引用数。

## 环境与复现方法

- 2026-12-30（北京时间），单机 Ascend 950DT，ACL 识别为 `Ascend950DT_9572`。openEuler 24.03 LTS-SP4 aarch64，驱动 26.3.0.b050，CANN 9.3.0.P253，GCC 12.3.1，Python 3.12.13，pybind11 3.1.0，MemFabric Hybrid 1.6.0。
- 新目录 `/home/sxy/pr1949-2db3ab5-1230`。只读复用上轮的 Python 和 CANN 基础环境，新建源码副本、安装目录和虚拟环境。日志、临时目录和私有算子都在 `/home/sxy` 下。每次运行用独立挂载命名空间，`/dev/shm` 映射到工作目录内上限 12 GiB 的私有 tmpfs。
- 11:02:30 已切分支。构建从 11:02:51 到 11:03:24，run 包安装于 11:03:28 完成，11:03:55 完成 kernel 安装和检查。安装包 VERSION 的 Git 字段和 PR 提交号一致。AICPU 状态为 installed，AccOffload 和 Copy Extend 均已安装。
- 每次启动前通过 `npu-smi info` 检查目标卡为 OK 且无其他进程。融合部署使用物理 6、7，独立部署先使用 4、5，四卡用例等两组都结束后再运行。两组曾并行运行，带宽供复查，不作性能回归判断。双端模拟在同一台机器内运行两个独立的 mfcli 进程组，使用不同的物理卡和共享内存目录。未验证两台 A5 的网络或交换机。

### 构建和安装

以下命令在隔离环境内执行。私有 CANN 根目录复用只读基础组件，`conf`、`var` 和 `opp/vendors` 使用本次工作目录的私有副本。

```bash
W=/home/sxy/pr1949-2db3ab5-1230
cd "$W/src"
git switch -c codex/pr1949-a5-validation-1230 2db3ab5797f2ba27ae21e81d50d090f73b0c0562
source /usr/local/Ascend/cann/set_env.sh
export MF_BUILD_JOBS=24
bash script/build_and_pack_run.sh
P="$W/install"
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

### 扫描参数

实验时将私有 vendors 只读映射到 CANN 的 OPP 目录。每组设备视图中只映射选定的物理卡。双卡组的 `DEV=0,1`，单卡组的 `DEV=0`。以下逻辑卡号依赖此隔离映射。

```bash
export ASCEND_OPP_PATH=/usr/local/Ascend/cann/opp
export ASCEND_RT_VISIBLE_DEVICES="$DEV"
export MEMFABRIC_PROVIDER_PORT=$((PORT+2+GROUP_ID))
mfcli benchmark --device "$DEV" --direction "$DIR" --block-size 256B:64M \
  --warmup-count 5 --copy-count 5 --deployment-mode "$MODE" \
  --ip "tcp://127.0.0.1:$PORT" "${GROUP_ARGS[@]}" "${LOG_ARGS[@]}" \
  --result "$W/$LABEL.json"
```

- 单机 `GROUP_ID=0` 且 `GROUP_ARGS=()`。双端同时执行，两端分别用 `GROUP_ID=0` 和 `1`、`GROUP_ARGS=(--group "$GROUP_ID")`。独立双端还设置 `TEST_MF_STANDALONE_NODE_GROUP=$GROUP_ID`，让 [SmemBmFillNodeIdentity](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/smem/csrc/smem_bm/smem_bm.cpp#L444) 分出两个节点身份。数据仍在单台 A5 内传输。
- 默认组不设 `MF_HOST_SHM_USE_MEMFD`，`LOG_ARGS=()`。文件映射组设置 `MF_HOST_SHM_USE_MEMFD=0`、`MF_GROUP_JOIN_MAX_TIMEOUT=45` 和 `LOG_ARGS=(--log 1)`。诊断另用 `--log 0`。
- 沿用前轮 `--copy-count 5`。每档预热 5 批、计时 5 批，每批目标 128 MiB，块大小逐次翻倍共 19 档。按场景、方向和块大小统计，要求所有参与端退出码为 0。核验汇总 JSON 的提交、机型、协议、参数和测点集合，排除重复、缺失及非正或非有限带宽。数据正确性由 [BM benchmark](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/bm/pairwise.py) 在预热后覆写测试缓冲区、写后回读并检查错误字节。

| 日志标签 | 端口 | 布局 | 模式 | 方向 | 共享内存 |
|---|---:|---|---|---|---|
| ip67 | 39510 | 同机 6、7 | in_process | all | 默认 |
| cip67 | 39514 | 组 0 用 6，组 1 用 7 | in_process | all | 默认 |
| local67 | 39518 | 同机 6、7 | in_process | local | 默认 |
| st | 39522 | 同机 4、5 | standalone | all | 默认 |
| cdef | 39526 | 组 0 用 4，组 1 用 5 | standalone | all | 默认 |
| cfile | 39530 | 组 0 用 4，组 1 用 5 | standalone | all | 文件 |
| solofile | 39534 | 同机 4 | standalone | all | 文件 |
| stfile | 39538 | 同机 4、5 | standalone | all | 文件 |
| cfile4 | 39546 | 组 0 用 4、5，组 1 用 6、7 | standalone | all | 文件 |

双端日志标签末尾另加组号。组 0 汇总所有 rank，组 1 本地结果不重复计数。独立部署每组一个提供主机内存的 Provider，每张卡一个 Proxy。每组单卡时，Provider 和 Proxy 均使用该卡。

## 全量带宽与结果摘要

<details>
<summary>同机融合 · 152 个测点（GB/s）</summary>

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.284 | 0.285 | 0.286 | 0.284 | 0.287 | 0.285 | 0.287 | 0.284 |
| 512 B | 0.567 | 0.566 | 0.568 | 0.564 | 0.574 | 0.571 | 0.573 | 0.570 |
| 1 KiB | 1.140 | 1.143 | 1.147 | 1.137 | 1.147 | 1.140 | 1.146 | 1.139 |
| 2 KiB | 2.275 | 2.281 | 2.294 | 2.278 | 2.262 | 2.244 | 2.259 | 2.255 |
| 4 KiB | 4.540 | 4.547 | 4.567 | 4.527 | 4.519 | 4.462 | 4.501 | 4.493 |
| 8 KiB | 9.081 | 9.056 | 9.076 | 8.977 | 9.090 | 9.045 | 9.097 | 9.044 |
| 16 KiB | 18.024 | 17.891 | 17.961 | 17.655 | 18.016 | 17.895 | 17.978 | 17.893 |
| 32 KiB | 35.054 | 35.035 | 24.293 | 21.201 | 35.500 | 30.014 | 35.019 | 29.591 |
| 64 KiB | 44.043 | 40.178 | 25.882 | 22.665 | 44.163 | 32.489 | 38.777 | 32.168 |
| 128 KiB | 46.634 | 42.474 | 26.791 | 23.838 | 43.911 | 33.776 | 41.152 | 33.715 |
| 256 KiB | 48.207 | 43.645 | 27.299 | 24.145 | 48.446 | 34.645 | 42.473 | 34.530 |
| 512 KiB | 48.880 | 44.378 | 27.435 | 24.977 | 48.744 | 35.049 | 43.062 | 34.930 |
| 1 MiB | 49.130 | 44.589 | 27.690 | 24.590 | 49.222 | 35.366 | 43.488 | 35.279 |
| 2 MiB | 50.401 | 45.536 | 27.973 | 24.748 | 50.413 | 35.790 | 43.994 | 35.831 |
| 4 MiB | 50.945 | 46.042 | 28.203 | 24.883 | 50.872 | 36.082 | 44.396 | 36.022 |
| 8 MiB | 51.290 | 46.193 | 28.259 | 24.936 | 51.128 | 36.253 | 44.898 | 36.259 |
| 16 MiB | 51.485 | 46.429 | 28.318 | 24.613 | 51.348 | 36.408 | 44.854 | 36.336 |
| 32 MiB | 51.542 | 46.460 | 24.842 | 24.906 | 51.415 | 36.327 | 45.091 | 36.379 |
| 64 MiB | 51.613 | 46.567 | 25.648 | 24.967 | 51.205 | 36.365 | 45.128 | 36.383 |

`ip67.json` 的 SHA-256 为 `6feda26a8eda1cbce89c7125e881df49fa4b50a0b92a771c428a57b920129888`。

</details>

<details>
<summary>模拟双端融合 · 152 个测点（GB/s）</summary>

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.284 | 0.284 | 0.287 | 0.285 | 0.279 | 0.277 | 0.281 | 0.279 |
| 512 B | 0.571 | 0.573 | 0.574 | 0.569 | 0.558 | 0.555 | 0.563 | 0.561 |
| 1 KiB | 1.144 | 1.145 | 1.146 | 1.136 | 1.117 | 1.107 | 1.123 | 1.119 |
| 2 KiB | 2.288 | 2.271 | 2.285 | 2.277 | 2.223 | 2.208 | 2.251 | 2.241 |
| 4 KiB | 4.528 | 4.570 | 4.564 | 4.512 | 4.447 | 4.377 | 4.473 | 4.459 |
| 8 KiB | 9.051 | 9.021 | 9.032 | 8.936 | 8.797 | 8.789 | 8.916 | 8.895 |
| 16 KiB | 18.076 | 17.955 | 17.856 | 17.606 | 17.490 | 17.478 | 17.773 | 17.747 |
| 32 KiB | 35.379 | 34.973 | 24.585 | 23.716 | 34.166 | 30.244 | 33.655 | 29.336 |
| 64 KiB | 44.193 | 40.284 | 26.339 | 25.323 | 44.062 | 32.847 | 39.110 | 31.925 |
| 128 KiB | 46.723 | 42.502 | 27.234 | 26.351 | 46.685 | 34.346 | 41.615 | 33.469 |
| 256 KiB | 48.203 | 43.779 | 27.750 | 26.828 | 48.225 | 35.093 | 42.986 | 34.290 |
| 512 KiB | 48.798 | 44.407 | 27.997 | 27.105 | 48.971 | 35.714 | 43.527 | 34.807 |
| 1 MiB | 49.330 | 44.764 | 28.132 | 27.209 | 49.315 | 35.940 | 43.961 | 34.955 |
| 2 MiB | 50.514 | 45.628 | 28.447 | 27.536 | 50.499 | 36.547 | 44.223 | 35.349 |
| 4 MiB | 51.054 | 46.060 | 28.625 | 28.566 | 51.086 | 36.954 | 44.979 | 35.654 |
| 8 MiB | 51.391 | 46.373 | 28.704 | 27.789 | 51.470 | 37.096 | 45.232 | 35.862 |
| 16 MiB | 51.559 | 46.492 | 28.808 | 27.819 | 51.567 | 37.158 | 45.374 | 35.905 |
| 32 MiB | 51.602 | 46.494 | 28.830 | 28.732 | 51.549 | 37.097 | 45.445 | 36.060 |
| 64 MiB | 51.631 | 46.564 | 28.868 | 27.810 | 51.741 | 37.164 | 45.776 | 36.066 |

`cip670.json` 的 SHA-256 为 `267b14f59896f17a31badedd96863ed5d3a3ff19f742353fef365dab5b9c5045`。

</details>

<details>
<summary>融合本地读写 · 38 个测点（GB/s）</summary>

| 块大小 | LD2LH | LH2LD |
|---|---:|---:|
| 256 B | 0.071 | 0.074 |
| 512 B | 0.129 | 0.156 |
| 1 KiB | 0.274 | 0.315 |
| 2 KiB | 0.660 | 0.632 |
| 4 KiB | 1.170 | 1.266 |
| 8 KiB | 2.455 | 2.544 |
| 16 KiB | 4.792 | 5.109 |
| 32 KiB | 8.883 | 10.150 |
| 64 KiB | 16.000 | 18.462 |
| 128 KiB | 26.060 | 26.837 |
| 256 KiB | 33.058 | 34.476 |
| 512 KiB | 40.189 | 39.712 |
| 1 MiB | 43.686 | 44.166 |
| 2 MiB | 46.616 | 46.922 |
| 4 MiB | 47.683 | 47.806 |
| 8 MiB | 48.185 | 47.649 |
| 16 MiB | 48.583 | 48.498 |
| 32 MiB | 49.623 | 49.771 |
| 64 MiB | 49.819 | 49.611 |

`local67.json` 的 SHA-256 为 `a5dc6a9d8563f89d7a756e9cabd4cb9c0e01173767c706b661139e0caa37fcdb`。

</details>

<details>
<summary>同机单卡独立 · 38 个测点（GB/s）</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.061 | 0.067 |
| 512 B | 0.134 | 0.134 |
| 1 KiB | 0.270 | 0.269 |
| 2 KiB | 0.539 | 0.537 |
| 4 KiB | 1.077 | 1.069 |
| 8 KiB | 2.151 | 2.134 |
| 16 KiB | 4.295 | 4.279 |
| 32 KiB | 8.454 | 8.501 |
| 64 KiB | 14.970 | 14.541 |
| 128 KiB | 23.918 | 20.189 |
| 256 KiB | 32.273 | 25.196 |
| 512 KiB | 38.601 | 28.821 |
| 1 MiB | 43.303 | 31.067 |
| 2 MiB | 44.763 | 32.040 |
| 4 MiB | 47.353 | 33.034 |
| 8 MiB | 48.227 | 33.369 |
| 16 MiB | 48.954 | 33.626 |
| 32 MiB | 49.695 | 33.987 |
| 64 MiB | 48.917 | 33.826 |

`solofile.json` 的 SHA-256 为 `c6f6bca6432f3362f15e4f6fb6f54b1ef2a24c6de2ddaa28f6a17af8cc6b37b1`。

</details>

<details>
<summary>同机双卡独立 · 38 个测点（GB/s）</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.063 | 0.065 |
| 512 B | 0.133 | 0.125 |
| 1 KiB | 0.255 | 0.247 |
| 2 KiB | 0.511 | 0.514 |
| 4 KiB | 1.011 | 1.012 |
| 8 KiB | 2.023 | 2.014 |
| 16 KiB | 4.037 | 4.010 |
| 32 KiB | 7.604 | 8.005 |
| 64 KiB | 14.666 | 14.045 |
| 128 KiB | 23.050 | 19.622 |
| 256 KiB | 28.251 | 24.257 |
| 512 KiB | 32.983 | 28.009 |
| 1 MiB | 36.783 | 30.251 |
| 2 MiB | 37.905 | 31.577 |
| 4 MiB | 38.416 | 32.169 |
| 8 MiB | 38.805 | 32.287 |
| 16 MiB | 38.783 | 32.250 |
| 32 MiB | 39.251 | 32.941 |
| 64 MiB | 39.274 | 33.188 |

`stfile.json` 的 SHA-256 为 `040a9bcfba3002e0c6be96d9c8636eeddade76a5b866958d81a13006b1dbe3e6`。

</details>

<details>
<summary>模拟双端独立，每端单卡 · 38 个测点（GB/s）</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.286 | 0.285 |
| 512 B | 0.575 | 0.573 |
| 1 KiB | 1.143 | 1.137 |
| 2 KiB | 2.288 | 2.278 |
| 4 KiB | 4.561 | 4.561 |
| 8 KiB | 9.058 | 9.013 |
| 16 KiB | 17.965 | 17.825 |
| 32 KiB | 35.168 | 22.928 |
| 64 KiB | 39.426 | 24.542 |
| 128 KiB | 42.016 | 25.407 |
| 256 KiB | 43.206 | 25.841 |
| 512 KiB | 43.920 | 26.149 |
| 1 MiB | 44.318 | 26.153 |
| 2 MiB | 45.131 | 26.390 |
| 4 MiB | 45.543 | 26.638 |
| 8 MiB | 45.682 | 26.742 |
| 16 MiB | 45.999 | 26.642 |
| 32 MiB | 46.037 | 26.747 |
| 64 MiB | 46.064 | 26.870 |

`cfile0.json` 的 SHA-256 为 `c47921f97ec83ac7d02a7f9f8afa360ce6b4847902cf28b20ab1b7dcc98693f9`。

</details>

<details>
<summary>模拟双端独立，每端双卡 · 38 个测点（GB/s）</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.286 | 0.286 |
| 512 B | 0.569 | 0.570 |
| 1 KiB | 1.142 | 1.142 |
| 2 KiB | 2.282 | 2.276 |
| 4 KiB | 4.509 | 4.532 |
| 8 KiB | 9.085 | 9.047 |
| 16 KiB | 18.030 | 17.860 |
| 32 KiB | 31.686 | 21.006 |
| 64 KiB | 34.422 | 22.254 |
| 128 KiB | 35.383 | 22.961 |
| 256 KiB | 36.304 | 23.345 |
| 512 KiB | 36.784 | 23.518 |
| 1 MiB | 36.808 | 23.573 |
| 2 MiB | 37.515 | 23.787 |
| 4 MiB | 37.628 | 23.941 |
| 8 MiB | 37.701 | 24.020 |
| 16 MiB | 37.940 | 24.098 |
| 32 MiB | 37.891 | 24.024 |
| 64 MiB | 38.027 | 24.054 |

`cfile40.json` 的 SHA-256 为 `bfb1e51e768ef209db1fabf6f302349925ebf76d48e96e0653adf0aa1d65ef67`。

</details>

</details>
