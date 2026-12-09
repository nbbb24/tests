# A5 standalone 三逻辑节点单次 batchcopy 验证

## 2026-12-09 最新复测 · `0a2cf4c3`

**通过。** `provider_link_master` 从 `d7a60374` 更新到 `0a2cf4c366996d5352dfeb16260efb5ebc27d59a`（`feat(hybm): route provider batches over join links`）。用同一套三节点探针复测，Provider C 只调用一次 `smem_bm_copy_batch`，同批写入 A 和 B，接口返回 `0`（`SMEM_OK`）。两个接收端独立逐字节核对，均为 0 个不匹配字节。实验前后读取的远端分支引用与实际构建、安装的 SDK 一致。[GitCode 提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/0a2cf4c366996d5352dfeb16260efb5ebc27d59a?ref=provider_link_master)

### 空闲卡与构建顺序

- 15:20:27 首次执行 `npu-smi info`，确认 NPU 0、1、2、3、5、6、7 状态为 `OK`，没有运行进程。NPU 4 状态为 `Critical`，未映射。15:21:50 创建测试容器前和 15:21:59 启动探针前再次核对这七张卡均健康空闲。时间均为北京时间。
- 复用同一台 Ascend 950DT、同一 vLLM Ascend A5 nightly 镜像 `nightly-ci-main-a5-openeuler-cann9.3.0_20261203200000-20261205-r228`，CANN `9.3.0.P253`，宿主驱动 `26.3.0.b070`。探针和编排脚本与上一轮逐文件复用。
- 先执行 `git switch provider_link_master` 并核对 HEAD。15:20:47 开始执行 `MF_BUILD_JOBS=12 bash script/build_and_pack_run.sh`，默认 RELEASE、NPU、Python ON。15:21:35 使用 `bash output/memfabric_hybrid-1.5.0_linux_aarch64.run` 安装到本轮专用 SDK 路径。安装包 SHA-256 为 `4d66320be852d1fd48bfb94e021c1173b7fed18cc8843b874fa96e6255912080`。15:21:39 完成安装及隔离 venv 的 wheel 安装，SDK 的 `version.info` 提交号为 `0a2cf4c366996d5352dfeb16260efb5ebc27d59a`。
- 15:21:52 执行 `mfcli kernel install --soc-version A5`，`mfcli kernel info` 显示 HYBM AICPU 为 `state: installed`。缺少 `torch/torch_npu` 的隔离 venv 跳过 `AccOffload`，本轮数据走 C++ SDK 的 URMA 路径。用 `ldd` 核对探针链接本轮的 `libmf_smem.so`、`libmf_hybm_core.so` 及镜像的 `libascendcl.so` 后启动用例。

### 拓扑、基线与自动建链

单机模拟 3 个 A5 standalone 逻辑节点。A 的 Provider 为 rank 0 / NPU 0，Proxy 为 rank 3 / NPU 3。B 的 Provider 为 rank 1 / NPU 1，Proxy 为 rank 4 / NPU 5。C 的 Provider 为 rank 2 / NPU 2，两个 Proxy 分别为 rank 5 / NPU 6 和 rank 6 / NPU 7。七个进程各仅见各自的一张卡。四个 Proxy 对所属 Provider 的 `LOCAL` 判定和对其余两端的 `REMOTE` 判定共 12 项通过。四组各 64 KiB 的 `H2GH` 写入和 `GH2H` 读回均返回 0，Proxy 和所属 Provider 的内容比较均为 0 个不匹配字节。

自动建链由入组触发，手动建链 API 调用次数为 0。按原始 SDK 日志时间，六条方向记录为 C→A（15:22:17.482305）、A→C（15:22:17.537493）、C→B（15:22:17.679620）、B→C（15:22:17.691147）、A→B（15:22:17.727305）、B→A（15:22:17.854764）。数据用例覆盖 C→A、C→B 两个方向。

### 单次 batchcopy 与两端数据校验

A 和 B 各自将接收区填为 `0xa5` 并逐字节确认。C 构造 32,761 个描述符，每项 128、256、384 或 512 字节，偶数项写 A、奇数项写 B。15:22:18.984 探针下发唯一一次 `smem_bm_copy_batch(bm, &args, SMEMB_COPY_G2G, 0)`，接口内计时 `898935 µs`。返回后，两个接收端分别核对有效载荷、512 字节槽的未用尾部和首尾保护槽。

| 方向 | 描述符 | 有效载荷（字节） | 实际校验（字节） | 不匹配（字节） | 接收区 FNV-1a 64 |
| --- | ---: | ---: | ---: | ---: | --- |
| C → A | 16,381 | 5,241,728 | 8,388,096 | 0 | `6ed2aa7d8fb0be0a` |
| C → B | 16,380 | 5,241,600 | 8,387,584 | 0 | `fa3f6a4e790c207b` |

```text
AUTO_LINKS_OBSERVED source=2 destinations=0,1 manual_link_calls=0
PROBE copy_once rank=2 rc=0 calls=1 entries=32761 a_entries=16381 b_entries=16380 a_bytes=5241728 b_bytes=5241600 elapsed_us=898935
PROBE verify rank=0 entries=16381 checked_bytes=8388096 mismatches=0 fnv64=6ed2aa7d8fb0be0a
PROBE verify rank=1 entries=16380 checked_bytes=8387584 mismatches=0 fnv64=fa3f6a4e790c207b
BATCH_VERIFIED source=2 destinations=0,1 api_calls=1
```

### 与上一轮失败的代码对照

上一轮在 `BatchCopyData` 走到 `dataOperator_ == nullptr` 时返回 `-1`。新提交的 C 进程在初始化阶段仍记录 `provider does not create a data operator.`。本轮的同步 `GLOBAL_HOST_TO_GLOBAL_HOST` 请求在判空前由新增分支分派到 `BatchCopyProviderPeers`（`src/hybm/csrc/entity/hybm_entity_default.cpp:1409–1416、1504–1546`）。该函数将 C 的源 GVA 转换到已映射的 Host DRAM，按描述符解析远端 Provider，并将源内存注册给 `providerPeerClient_`。

`UrmaProxyTransportManager::WriteProviderBatch`（`src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp:487–555`）检查每个目的范围和入组时建立的链路，按目的 rank 归组，分片提交 URMA 写并等待对应 rank 完成。源码的单片上限为 8,190 项，这一批的 32,761 项覆盖四个满片和一个尾项。外层 SMEM API 调用仍只有一次。两端数据校验通过，证实这次调用完成了上一轮缺失的 Provider 数据拷贝路径。

### 收尾与原始日志

七个角色进程均以 0 退出，15:23:16.723 记录 `EXPERIMENT_STATUS 0`。测试随后停止保活容器，容器状态为 `exited`，退出记录码 143，`OOMKilled=false`。七份进程日志中没有 `ERROR` 级记录。15:23:16 复查 `npu-smi info`，确认本轮使用的七张卡无残留进程。

原始日志位于 `/home/sxy/a5-provider-link-master-0a2cf4c3-20261209/logs/`。构建与安装见 `build-install.log`，算子及动态库见 `three-nodes-one-batch-kernel-probe.log`，过程和读回见 `three-nodes-one-batch-console.log`，各进程 SDK 日志在 `three-nodes-one-batch/`。卡状态见同目录下三份 `three-nodes-one-batch-npu-*.log`。

## 同日上一轮验证 · `d7a60374`

### 上一轮结果

**Provider 自动建链通过，单次跨两个 Provider 的批量拷贝失败。** 2026-12-09 在一台 Ascend 950DT 上运行 3 个 Provider 和 4 个 Proxy，A/B/C 各配 1/1/2 个 Proxy。四个 Proxy 的基线读写全部通过。入组时观察到 6 个方向的 Provider URMA 链路建立。Provider C 用一次 `smem_bm_copy_batch` 同时向 A 和 B 提交 32,761 个描述符，接口返回 `-1`（`SMEM_ERROR`）。A 和 B 独立读回的结果均与预填数据一致，两个接收端都未收到本次载荷。

本次验证 fork 的 `provider_link_master`，提交 `d7a603745ab68e6541f8529d1eb433126efb514d`（`feat(hybm): connect URMA providers during group join`）。实验前后核对的远端分支引用、实际构建的源码 HEAD 和已安装 SDK 的 `version.info` 均对应此提交。[GitCode 提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/d7a603745ab68e6541f8529d1eb433126efb514d?ref=provider_link_master)

### 环境与拓扑

| 逻辑节点 | Provider rank / 物理 NPU | Proxy rank / 物理 NPU | NodeIdentity 的 localIp / metaIp |
| --- | --- | --- | --- |
| A | 0 / 0 | 3 / 3 | `127.0.0.1` / `127.0.0.1` |
| B | 1 / 1 | 4 / 5 | `::1` / `::1` |
| C | 2 / 2 | 5 / 6，6 / 7 | `127.0.0.1` / `127.0.0.2` |

- 本次是单机上的三逻辑节点模拟。七个角色各自运行在独立进程，ACL 确认每个进程仅见一张卡且物理 ID 符合上表。七个进程共用一个 TCP config store，通过 loopback 地址区分节点。四个 Proxy 对各自节点的 Provider 均判为 `LOCAL`，对其他两个均判为 `REMOTE`，12 项符合预期。
- 每个 Provider 配置 64 MiB Host DRAM，数据操作类型为 `HOST_SHM | DEVICE_URMA`，探针未启用测试用的 full-mesh 环境开关。
- 使用 vLLM Ascend A5 nightly 镜像 `nightly-ci-main-a5-openeuler-cann9.3.0_20261203200000-20261205-r228`，镜像 ID `sha256:25cdfc19e13a8e3e7c7cbf9138fca0a005dbd93b2b7ef1149ceff8f9e85a4ff0`。容器内 CANN 为 `9.3.0.P253`，宿主驱动为 `26.3.0.b070`。
- 首次检查在 14:47:13，创建容器前 14:49:23、启动探针前 14:49:32 再次运行 `npu-smi info`。NPU 0、1、2、3、5、6、7 健康且无运行进程，测试只映射这七张卡。NPU 4 状态为 `Critical`，本次未映射。

以下时间均为北京时间（UTC+08:00）。

### 构建、安装与基线

1. 执行 `git switch provider_link_master`，核对源码 HEAD 为指定提交。
2. 14:48:01 在测试工作目录执行 `MF_BUILD_JOBS=12 bash script/build_and_pack_run.sh`，采用默认 RELEASE、NPU、Python ON。产物为 `output/memfabric_hybrid-1.5.0_linux_aarch64.run`，SHA-256 为 `06c7f609e4504fd937232a93731b80ffba1d7acaf39ab3abdbfdc46d2efaa492`。
3. 14:48:49 用 `bash output/memfabric_hybrid-1.5.0_linux_aarch64.run` 启动安装，目标为测试目录下的 SDK 路径。核对 `version.info` 中的提交号，并将本次构建的 wheel 安装到隔离 venv。
4. 14:49:25 执行 `mfcli kernel install --soc-version A5`，随后用 `mfcli kernel info` 确认 HYBM AICPU 为 `state: installed`。隔离 venv 缺少 `torch/torch_npu`，安装器跳过 `AccOffload`。本用例走 C++ SDK 的 URMA 路径。用 `ldd` 确认探针加载本次安装的 `libmf_smem.so`、`libmf_hybm_core.so` 及容器的 `libascendcl.so`。
5. 启动探针并等待七个角色入组。四个 Proxy 各向所属 Provider 做 64 KiB 的 `H2GH` 写入和 `GH2H` 读回，读写返回码均为 0。Proxy 与相应 Provider 的独立核对均为 0 个不匹配字节。四组 FNV-1a 64 分别为 `32226c786c4cc3ee`、`548a60e8d0ad64ca`、`510982f9b524383e`、`319d0bed52c546d5`。

### Provider 自动建链

未调用手动建链接口。以下六条记录来自三份 Provider 进程日志中的 `URMA proxy link established`。该日志源自 `UrmaProxyTransportManager::ConnectRank`。在这里 `proxyRank` 是发起端 Provider 的 rank，`providerRank` 是其目的 Provider rank。

| 方向 | 日志时间 | 发起 rank | 目的 rank |
| --- | --- | ---: | ---: |
| B → A | 14:49:50.058243 | 1 | 0 |
| A → B | 14:49:50.078663 | 0 | 1 |
| B → C | 14:49:50.272054 | 1 | 2 |
| A → C | 14:49:50.298838 | 0 | 2 |
| C → B | 14:49:50.796131 | 2 | 1 |
| C → A | 14:49:50.966103 | 2 | 0 |

本用例的数据拷贝仅由 C 发起，方向为 C → A 和 C → B。

### 单次批量拷贝与数据校验

A 和 B 先用 `0xa5` 填满接收区并逐字节确认。C 构造 32,761 个描述符，每项长度循环取 128、256、384 或 512 字节，偶数项指向 A，奇数项指向 B。两个目标交错放进同一份参数。14:49:52.144 发出唯一的 `smem_bm_copy_batch(bm, &args, SMEMB_COPY_G2G, 0)` 请求，接口耗时 `194490 µs`，返回 `-1`。随后由 A 和 B 各自核对有效载荷、512 字节槽内的未使用尾部，以及整段首尾各一个 512 字节保护槽。

| 接收端 | 描述符数 | 载荷字节 | 实际校验字节 | 不匹配字节 | 预填和拷贝后 FNV-1a 64 |
| --- | ---: | ---: | ---: | ---: | --- |
| A | 16,381 | 5,241,728 | 8,388,096 | 5,220,828 | `4f9af232579fd925` |
| B | 16,380 | 5,241,600 | 8,387,584 | 5,220,725 | `f19b9a62beed8f25` |

按探针生成规则重算，若目的端保持全部为 `0xa5`，预期不匹配数正好为 A 的 5,220,828 和 B 的 5,220,725。实测计数吻合，两个区域的校验和也与预填后相同。

```text
AUTO_LINKS_OBSERVED source=2 destinations=0,1 manual_link_calls=0
PROBE copy_once rank=2 rc=-1 calls=1 entries=32761 a_entries=16381 b_entries=16380 a_bytes=5241728 b_bytes=5241600 elapsed_us=194490
PROBE verify rank=0 entries=16381 checked_bytes=8388096 mismatches=5220828 fnv64=4f9af232579fd925
PROBE verify rank=1 entries=16380 checked_bytes=8387584 mismatches=5220725 fnv64=f19b9a62beed8f25
EXPERIMENT_STATUS 1
```

### 失败原因

**代码缺口在 Provider 侧的批量拷贝入口。** 入组路径已创建并连接 Provider 的 URMA 客户端 `providerPeerClient_`，而 Provider 的 `dataOperator_` 仍为空，`BatchCopyData` 也没有把 Provider 的拷贝请求交给该客户端。已建链路因此没有承载本次批量数据。

1. 在指定提交的 `src/hybm/csrc/entity/hybm_entity_default.cpp:916–1018`，`ConnectTransport` 对 Provider 调用 `ConnectProviderPeers`，由 `providerPeerClient_->Prepare` 和 `ConnectRank` 建立对端链路。该成员用于建链、连通性查询和退出清理。批量拷贝路径没有引用该成员。
2. 同文件 `InitDataOperator` 的第 1998–2002 行判断同时配置 `HOST_SHM`、设备传输模式且 `hostVASpace > 0` 时，记录 `provider does not create a data operator.`，随后直接返回 `BM_OK`。C 在 14:49:49.542146 打出了这条日志。
3. `SmemBmEntry::DataCopyBatch`（`src/smem/csrc/smem_bm/smem_bm_entry.cpp:632–645`）将这次显式 `G2G` 请求传给 `hybm_data_batch_copy`。后者完成参数检查后调用 `MemEntityDefault::BatchCopyData`。C 在 14:49:52.146789 到达该函数第 1411 行的判空分支，返回 `BM_ERROR`。在此之前没有分组或提交任何描述符，SMEM 层透传为 `-1`。
4. `src/hybm/csrc/hybm_data_op_entry.cpp:262–266` 在收到失败返回后才调用 `DiagnoseBatchCopyAddresses`。随后的 `Global registration not found` 和 `GLOBAL_HOST_TO_INVALID` 来自该诊断。C 的首条错误与紧随其后的两条地址诊断摘录如下。

```text
14:49:52.146789 ERROR [hybm_entity_default.cpp:1411 BatchCopyData] Data copy failed, dataOperator_ is null.
14:49:52.146844 ERROR [hybm_data_op_entry.cpp:32 CheckGlobalCopyRegistrations] Global registration not found
14:49:52.146855 ERROR [hybm_data_op_entry.cpp:221 DiagnoseBatchCopyAddresses] copyRet: -1 index: 0 batchSize: 32761 direction: GLOBAL_HOST_TO_GLOBAL_HOST addressType: GLOBAL_HOST_TO_INVALID
```

### 收尾与原始日志

七个角色进程均以 0 退出。测试驱动因接口和数据校验失败返回 1，随后停止自己的容器。容器状态为 `exited`，记录码 143，`OOMKilled=false`。14:50:52 再次运行 `npu-smi info`，确认使用的七张卡均无残留进程。

原始日志在 `/home/sxy/a5-provider-link-master-d7a60374-20261209/logs/`。构建和安装见 `build-install.log`，算子及探针环境见 `three-nodes-one-batch-kernel-probe.log`，运行时序和校验见 `three-nodes-one-batch-console.log`，各 rank 的 SDK 日志在 `three-nodes-one-batch/`，首条拷贝错误在该目录的 `rank2.log`。NPU 检查见 `three-nodes-one-batch-npu-pre-container.log`、`three-nodes-one-batch-npu-pre-probe.log` 和 `three-nodes-one-batch-npu-after.log`。
