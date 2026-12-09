# A5 standalone 三逻辑节点 Provider 批量与单条拷贝验证

## 结果

**通过。** 2026-12-09，Provider C 在三逻辑节点、3 个 Provider、`1+1+2` 个 Proxy 的拓扑中只调用一次 `smem_bm_copy_batch`，同批向 A、B 提交 32,761 个描述符。接口返回 `0`（`SMEM_OK`），两个接收端各自逐字节校验，均为 0 个不匹配字节。相同提交和拓扑下，补测 C→A 64 KiB、C→B 128 KiB 两次独立的 `smem_bm_copy`，各调用一次，均返回 `SMEM_OK`。两个目标端的载荷和首尾保护区均为 0 个不匹配字节。

本轮验证 fork 的 `provider_link_master`，提交 `a687b80c5d5a8e1bdd60af8fcc3b0fbba89a3da1`（`feat(hybm): support single provider peer copies`）。测试前后查询的远端分支 HEAD、实际构建的源码 HEAD 和已安装 SDK 的 `version.info` 一致。[GitCode 提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/a687b80c5d5a8e1bdd60af8fcc3b0fbba89a3da1?ref=provider_link_master)

## 环境与空闲卡

在一台 Ascend 950DT 主机上模拟 3 个 A5 standalone 逻辑节点。七个角色各自运行在独立进程，通过同一 TCP config store 入组。Provider 使用 64 MiB Host DRAM，数据操作类型为 `HOST_SHM | DEVICE_URMA`。探针未启用测试用的 full-mesh 环境开关。

| 逻辑节点 | Provider rank / 物理 NPU | Proxy rank / 物理 NPU | NodeIdentity 的 localIp / metaIp |
| --- | --- | --- | --- |
| A | 0 / 0 | 3 / 3 | `127.0.0.1` / `127.0.0.1` |
| B | 1 / 1 | 4 / 5 | `::1` / `::1` |
| C | 2 / 2 | 5 / 6，6 / 7 | `127.0.0.1` / `127.0.0.2` |

宿主驱动版本为 `26.3.0.b070`。测试容器用 vLLM Ascend A5 nightly 镜像 `nightly-ci-main-a5-openeuler-cann9.3.0_20261203200000-20261205-r228`，镜像 ID `sha256:25cdfc19e13a8e3e7c7cbf9138fca0a005dbd93b2b7ef1149ceff8f9e85a4ff0`，容器内 CANN 为 `9.3.0.P253`。批量用例的探针源码与编排脚本 SHA-256 分别为 `dee4b5ee473de66a4280ad2524da9b2a714f269c2d630631479f0e7f905ba627` 和 `7acf03e35e985100d43e854c6e13c5549769260d4bdeb02720e59381c8c31712`。

15:45:53 首次运行 `npu-smi info`，确认 NPU 0、1、2、3、5、6、7 健康且无运行进程。15:47:19 创建容器前和 15:47:28 启动探针前再次检查这七张卡，均健康空闲。卡 4 为 `Critical`，未映射。时间均为北京时间（UTC+08:00）。

单条用例开始前，15:52:47 的 `npu-smi info` 显示这七张卡均无运行进程，健康栏为 `Warning`。首次启动检查暂停。对 NPU 0、1、2 查询当前告警及实时端口状态，查到事件码 `81B18603`（`UB_PORT`，端口从 up 变为 down）。三个 Provider 所用卡的 die 1 端口 0–8 均实时报告 `UP`，die 0 的 1–8 报告 `DOWN`。15:54:32 重启容器前及 15:54:51 启动探针前再次确认七张卡均空闲，且唯一告警代码仍为 `81B18603`。四个 Proxy 的基线通过且 C→A、C→B 均实测自动建链后，才发出单条拷贝请求。

## 构建与安装顺序

1. 执行 `git switch provider_link_master`，核对源码 HEAD 为指定提交。
2. 15:46:14 执行 `MF_BUILD_JOBS=12 bash script/build_and_pack_run.sh`，采用默认 RELEASE、NPU 和 Python ON。安装包 `output/memfabric_hybrid-1.5.0_linux_aarch64.run` 的 SHA-256 为 `8a42737da6645112dd3d69c654571947697ac397ca209359b946973f613025ed`。
3. 15:47:02 运行 `bash output/memfabric_hybrid-1.5.0_linux_aarch64.run`，安装到本轮专用 SDK 路径。核对已安装 SDK 的 `version.info`，并在隔离 venv 安装本次构建的 wheel。15:47:07 完成。
4. 15:47:21 执行 `mfcli kernel install --soc-version A5`，随后执行 `mfcli kernel info`，确认 HYBM AICPU 为 `state: installed`。隔离 venv 缺少 `torch/torch_npu`，安装器跳过 `AccOffload`。本轮走 C++ SDK 的 URMA 数据路径。用 `ldd` 确认探针加载了本次安装的 `libmf_smem.so`、`libmf_hybm_core.so` 和镜像里的 `libascendcl.so` 后运行用例。

同一 SDK 用于单条补测。重启同一隔离容器后，15:54:43 在容器的 CANN 写时复制层重新执行 `mfcli kernel install --soc-version A5` 并确认 `state: installed`。编译单条用例探针并用 `ldd` 核对实际加载库。单条探针源码 `single-probe.cc` 和编排脚本 `run-single.py` 的 SHA-256 分别为 `37c726a961cd90bc25b39ece7b720f741c0ac6cbe0496d96eb5b97d7262e1ea9` 和 `ce7fdd11d63009b9dd5ff7941d27bc37650183d6c0480476ed30ca6e2dee8fb0`。

## 入组、基线与自动建链

ACL 显示七个进程各只见一张卡，物理 ID 与拓扑表相符。四个 Proxy 的 12 条归属判定全部符合预期，所属 Provider 为 `LOCAL`，其余为 `REMOTE`。四个 Proxy 分别对所属 Provider 做 64 KiB 的 `H2GH` 写入和 `GH2H` 读回。全部读写返回 0，Proxy 和 Provider 的独立校验均为 0 个不匹配字节。

探针未调用手动建链接口。批量用例的三份 Provider 日志中观察到六个方向的 `URMA proxy link established`。日志中的 `proxyRank` 在这里表示发起端 Provider rank。

| 自动建链方向 | 原始 SDK 日志时间 |
| --- | --- |
| C → A | 15:47:46.633020 |
| A → C | 15:47:46.675774 |
| C → B | 15:47:46.867151 |
| A → B | 15:47:46.904071 |
| B → C | 15:47:47.072880 |
| B → A | 15:47:47.236286 |

## 单次批量拷贝与两端逐字节校验

A、B 分别把目标区域预填 `0xa5` 并逐字节确认。C 将 32,761 个描述符交错放入同一批，偶数索引指向 A，奇数索引指向 B。每项载荷为 128、256、384 或 512 字节。15:47:48.387 探针发出唯一一次 `smem_bm_copy_batch(bm, &args, SMEMB_COPY_G2G, 0)`，接口内计时 `975464 µs`。A、B 各自校验载荷、512 字节槽内部的未使用尾部和接收区首尾保护槽。

| 数据方向 | 描述符 | 有效载荷（字节） | 实际校验（字节） | 不匹配（字节） | 接收区 FNV-1a 64 |
| --- | ---: | ---: | ---: | ---: | --- |
| C → A | 16,381 | 5,241,728 | 8,388,096 | 0 | `6ed2aa7d8fb0be0a` |
| C → B | 16,380 | 5,241,600 | 8,387,584 | 0 | `fa3f6a4e790c207b` |

```text
AUTO_LINKS_OBSERVED source=2 destinations=0,1 manual_link_calls=0
PROBE copy_once rank=2 rc=0 calls=1 entries=32761 a_entries=16381 b_entries=16380 a_bytes=5241728 b_bytes=5241600 elapsed_us=975464
PROBE verify rank=0 entries=16381 checked_bytes=8388096 mismatches=0 fnv64=6ed2aa7d8fb0be0a
PROBE verify rank=1 entries=16380 checked_bytes=8387584 mismatches=0 fnv64=fa3f6a4e790c207b
BATCH_VERIFIED source=2 destinations=0,1 api_calls=1
```

## 两次独立的单条拷贝与目标端校验

单条用例重启七个进程，重新确认各进程只可见分配到的物理 NPU、12 条归属判定及四个 Proxy 的 64 KiB 基线。15:55:17.752 探针观察到 C→A、C→B 的 URMA 链路均已自动建立，手动建链调用为 0。

A、B 分别以 `0xa5` 预填接收区和首尾各 512 字节保护区。C 为 A 和 B 准备不同模式的源数据，在两条链上顺序各调用一次 `smem_bm_copy(bm, &args, SMEMB_COPY_G2G, 0)`。A 收到数据后立即逐字节校验，同时确认此时 B 的预填区域全部保持 `0xa5`。随后向 B 拷贝并逐字节校验，再次校验 A，确认 A 保持第一次校验的数据和哈希。单条用例的 `smem_bm_copy_batch` 调用次数为 0。

| 方向 | 发起时间 | 载荷（字节） | 返回码 | 接口内计时（µs） | 含保护区校验（字节） | 载荷 / 保护区不匹配（字节） | 接收区 FNV-1a 64 |
| --- | --- | ---: | --- | ---: | ---: | --- | --- |
| C → A | 15:55:18.054 | 65,536 | `0 (SMEM_OK)` | 114,546 | 66,560 | 0 / 0 | `4894e6a0d34c5d33` |
| C → B | 15:55:18.456 | 131,072 | `0 (SMEM_OK)` | 197 | 132,096 | 0 / 0 | `3133703917fabaf7` |

```text
AUTO_LINKS_OBSERVED source=2 destinations=0,1 manual_link_calls=0
PROBE single_copy rank=2 dst=0 rc=0 peer_calls=1 bytes=65536 elapsed_us=114546
PROBE single_verify rank=0 checked_bytes=66560 payload_mismatches=0 guard_mismatches=0 fnv64=4894e6a0d34c5d33
PROBE single_check_fill rank=1 checked_bytes=132096 payload_mismatches=0 guard_mismatches=0 fnv64=de981c0e3f60b725
PROBE single_copy rank=2 dst=1 rc=0 peer_calls=1 bytes=131072 elapsed_us=197
PROBE single_verify rank=1 checked_bytes=132096 payload_mismatches=0 guard_mismatches=0 fnv64=3133703917fabaf7
PROBE single_verify rank=0 checked_bytes=66560 payload_mismatches=0 guard_mismatches=0 fnv64=4894e6a0d34c5d33
SINGLE_VERIFIED source=2 destinations=0,1 api_calls=2 batch_calls=0
```

## 本次覆盖的代码路径

两个用例均使用无外部 stream、flags 为 0 的全局 Host 到全局 Host 写入。批量路径由 `smem_bm_copy_batch` 进入。`MemEntityDefault::BatchCopyData` 通过 `UsesProviderPeerCopy` 分派到 `BatchCopyProviderPeers`，为每项解析对端 rank，经 `RegisterProviderPeerPool` 注册 C 的源内存，再交给 `providerPeerClient_->WriteProviderBatch`。对应 `src/hybm/csrc/entity/hybm_entity_default.cpp:1356、1461–1462、1555–1607`。传输端按目标 rank 归组，在入组时建立的 URMA 链路上分片提交并等待对应 rank 完成。对应 `src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp:487–555`。单条路径由 `smem_bm_copy` 进入 `MemEntityDefault::CopyData`，命中 `UsesProviderPeerCopy` 后进入 `CopyProviderPeer`。源地址在 C 的本地池内，SDK 注册 C 的本地池并把本地源地址和对端 GVA 提交给 `WriteRemote`。传输层异步提交写请求，随后对目标 rank 执行 `Synchronize(rank)`，调用返回后由目标进程直接校验本地内存。对应 `hybm_entity_default.cpp:1356–1375、1410–1446` 和 `urma_proxy_transport_manager.cpp:444–461`。

## 收尾与原始日志

批量用例的七个进程均以 0 退出。15:48:55.416 记录 `EXPERIMENT_STATUS 0`，随后停止本轮测试容器。容器状态为 `exited`，停止记录码 143，`OOMKilled=false`。七份角色日志均无 `ERROR` 级记录。15:48:55 再查 `npu-smi info`，本轮使用的七张卡均无残留进程。

单条用例的七个进程也均以 0 退出。C 的退出记录确认 `batch_calls=0 single_a_calls=1 single_b_calls=1`。15:56:16.656 记录 `EXPERIMENT_STATUS 0`，容器随后停止，记录为 `exited 143 false`（`OOMKilled=false`）。七份角色日志均无 `ERROR` 级记录。收尾的 `npu-smi info` 显示七张测试卡均已释放，UB 端口告警仍在。

原始日志在 `/home/sxy/a5-provider-link-master-a687b80c-20261209/logs/`。构建与 SDK 安装见 `build-install.log`，算子与动态库见 `three-nodes-one-batch-kernel-probe.log`，运行及数据校验见 `three-nodes-one-batch-console.log`，各进程日志在 `three-nodes-one-batch/`。卡状态见三份 `three-nodes-one-batch-npu-*.log`。单条用例的运行及校验见 `three-nodes-single-console.log` 和 `three-nodes-single/`，算子和动态库见 `three-nodes-single-kernel-probe.log`，卡状态见 `three-nodes-single-npu-*.log`。
