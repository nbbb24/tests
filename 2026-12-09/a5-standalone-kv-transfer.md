# A5 standalone 三逻辑节点 Provider 拷贝复测

## 结论

**批量拷贝和两次单条拷贝均通过。** 2026-12-09 18:38:56 查询远端分支后，在 `141.61.133.129` 复测 GitCode fork 的 `provider_link_master`，锁定提交 `dc31649223b2f77fc4fc9c492eed15db720e8e9a`（`refactor(hybm): dispatch copies through the URMA provider`）。同一台 A5 主机上运行了 3 个 Provider 和 4 个 Proxy，按 A/B/C 的 `1+1+2` 分配 Proxy。C 到 A、B 的两条 Provider 链路均自动建立。C 先执行一次 `smem_bm_copy_batch` 向两个 Provider 发送共 32,761 个描述符，再分别执行一次 `smem_bm_copy`。A、B 各自做逐字节校验，载荷、槽尾和保护区均为零失配。[GitCode 提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/dc31649223b2f77fc4fc9c492eed15db720e8e9a?ref=provider_link_master)

## 环境与设备

| 项目 | 实际配置 |
| --- | --- |
| 主机 | `141.61.133.129`，Ascend 950PR，`npu-smi 26.3.0.b060` |
| vLLM Ascend A5 镜像 | `nightly-ci-main-a5-openeuler-cann9.3.0_20261203200000-20261207-r246` |
| 镜像 ID | `sha256:8ef3ed64eede4930c5c6ac47c298551278aa97030aba537f2c701dc2de675f12` |
| 编译、运行 | GCC 12.3.1，CMake + Ninja，Release / NPU / Python ON，`MF_BUILD_JOBS=6`，CANN `9.3.0.P253` |
| 测试容器 | `sxy-a5-dc316492-184127-single-batch`，只读根文件系统、独立 1 GiB `/dev/shm`，驱动和固件只读挂载 |
| 工作目录 | `/home/sxy/a5-provider-link-master-dc316492-129-20261209-183922-l60G5m`，本地 ext4 |

检出前（18:39:22）、启动容器前（18:41:19）和启动测试进程前（18:41:35）均运行 `npu-smi info`，确认 2–7 号卡无运行进程。后两次检查的 SIO TX/RX 错误计数均为 0。2–7 号卡的 `Warning` 明细仅含 `8F19A017` 至 `8F19A021`，均为 `AO / Power` 电压传感数据转换失败。`npu-smi info` 中 0 号卡为 `Critical`，1 号卡为 `Warning`。测试容器只挂载 2–7 号卡。所有时间均为北京时间（UTC+08:00）。

## 构建到运行的顺序

| 顺序 | 时间 | 执行与结果 |
| ---: | --- | --- |
| 1 | 18:39:26 | 切换到 `provider_link_master` 并核对完整 SHA。源文件无本地修改 |
| 2 | 18:39:56 | `MF_BUILD_JOBS=6 bash script/build_and_pack_run.sh`，生成 `output/memfabric_hybrid-1.5.0_linux_aarch64.run` |
| 3 | 18:41:15–18:41:18 | `bash output/memfabric_hybrid-1.5.0_linux_aarch64.run --install --install-path="$MF_WORK/sdk"` 安装至本轮工作目录的 `sdk` 子目录，`version.info` 的 `CommitId` 与检出的 HEAD 一致 |
| 4 | 18:41:27 | `mfcli kernel install --soc-version A5`，随后 `mfcli kernel info` 确认 AICPU `state: installed`，Extend 已安装。可选 AccOffload 因 `torch/torch_npu` 无法导入而跳过 |
| 5 | 18:41:44–18:42:51 | 运行 7 个 C++ 探针进程，均返回 0，测试控制器输出 `EXPERIMENT_STATUS 0` |

安装包 SHA-256 为 `4482311fb59b3fcd86756f311fed7aa921fcaa1d885146b0740ee3949afd0559`。在安装算子后编译探针，`ldd` 确认 `libmf_smem.so` 和 `libmf_hybm_core.so` 均来自本轮安装目录。`single-probe.cc` 和 `run.py` 的 SHA-256 分别为 `37c726a961cd90bc25b39ece7b720f741c0ac6cbe0496d96eb5b97d7262e1ea9` 和 `2d9a410668c0d9deb3311333925bb93b6b6fd4acd28f1f0c52c22aff500829fd`。

## 拓扑、基线与建链

| 逻辑节点 | Provider rank / 物理 NPU | Proxy rank / 物理 NPU | 本地 IP / 元数据 IP |
| --- | --- | --- | --- |
| A | 0 / 2 | 3 / 5 | `127.0.0.1 / 127.0.0.1` |
| B | 1 / 3 | 4 / 6 | `::1 / ::1` |
| C | 2 / 4 | 5 / 7、6 / 7 | `127.0.0.1 / 127.0.0.2` |

C 的两个 Proxy 是独立进程、独立 rank，共用物理 NPU 7。三个 Provider 各注册 64 MiB 的 host 内存池。每个 rank 在启动时用 ACL 核对只看见一张卡，且物理卡号与表中映射相符。四个 Proxy 均将本节点 Provider 标记为 `LOCAL`，另外两个标记为 `REMOTE`。四个 Proxy 各向归属 Provider 写入 65,536 字节并读回，Provider 也直接从本地池复核。各组读写返回 0，失配 0，Proxy 与 Provider 的 FNV-1a 64 位摘要相同。按 Proxy rank 3、4、5、6 的顺序，摘要为 `32226c786c4cc3ee`、`548a60e8d0ad64ca`、`510982f9b524383e`、`319d0bed52c546d5`。

C 在导入远端 Provider 时自动建立 URMA 链路。`rank2.log` 在 18:41:49.311236 记录到 A 的 `providerRank=0 proxyRank=2 selectedPhy=2`，在 18:41:49.164591 记录到 B 的 `providerRank=1 proxyRank=2 selectedPhy=3`。这里日志里的 `proxyRank=2` 是 C Provider 作为 URMA 连接发起方的 rank。两条链路在数据拷贝发出前均已建立，测试脚本记录 `AUTO_LINKS_OBSERVED source=2 destinations=0,1 manual_link_calls=0`。本轮是单台物理服务器上的三逻辑节点验证。

## 本次提交覆盖的代码路径

当前提交把 URMA Provider 的数据拷贝交由 `UrmaProviderControlServer` 执行。`MemEntityDefault` 通过 `UrmaProviderCopyOptions` 传入本地内存段、远端连接客户端、stream 和 flags。本轮两个 API 均使用同步 G2G 路径。单条写入由 `DataCopy` 校验内存范围并经 `WriteRemote` 发送。`BatchDataCopy` 校验源地址在本地池、目的地址在已导入的远端池，再按源和目标 rank 分组。每 8,190 条描述符切成一段，由 `TransferRemoteBatchAsync` 提交后调用 `SynchronizeRanks`。本轮 32,761 条描述符按该上限分为四个满段和一个仅有 1 条描述符的尾段，最后一条写入 A。A、B 均在 API 返回后校验各自的完整接收区。[GitCode 提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/dc31649223b2f77fc4fc9c492eed15db720e8e9a?ref=provider_link_master)

## 跨 Provider 批量与单条拷贝

### C 一次 batchcopy 同时写入 A、B

C 仅调用一次 `smem_bm_copy_batch(bm, &args, SMEMB_COPY_G2G, 0)`，按描述符索引奇偶交错指定目标 A、B。各项载荷为 128、256、384 或 512 字节，目标槽步长为 512 字节。A、B 预填 `0xa5`，分别校验各槽有效载荷、未写入的槽尾和接收区首尾各 512 字节的保护区。接口返回 `0`，日志单次测量为 `46,730 µs`。

| 目标 | 描述符 | 载荷字节 | 逐字节校验范围 | 失配 | 接收区 FNV-1a 64 位摘要 |
| --- | ---: | ---: | ---: | ---: | --- |
| A | 16,381 | 5,241,728 | 8,388,096 字节 | 0 | `6ed2aa7d8fb0be0a` |
| B | 16,380 | 5,241,600 | 8,387,584 字节 | 0 | `fa3f6a4e790c207b` |

### C 分别对 A、B 做一次单条 copy

批量测试结束后在独立接收区执行单条测试。每次调用 `smem_bm_copy(bm, &args, SMEMB_COPY_G2G, 0)`，目标端逐字节验证载荷和首尾各 512 字节的保护区。

| 顺序 | 传输 | API 返回 | 载荷字节 | 逐字节校验范围 | 载荷 / 保护区失配 | 接收区 FNV-1a 64 位摘要 | 单次耗时 |
| ---: | --- | ---: | ---: | ---: | --- | --- | ---: |
| 1 | C→A | 0 | 65,536 | 66,560 字节 | 0 / 0 | `4894e6a0d34c5d33` | 150 µs |
| 2 | C→B | 0 | 131,072 | 132,096 字节 | 0 / 0 | `3133703917fabaf7` | 134 µs |

C→A 后先逐字节确认 B 的接收区仍为预填值，摘要保持 `de981c0e3f60b725`。C→B 后再次逐字节验证 A，摘要保持 `4894e6a0d34c5d33`，载荷和保护区失配仍为 0。C 退出时的计数为 `batch_calls=1 single_a_calls=1 single_b_calls=1`。表中时间来自单次调用日志。

## 日志与资源释放

- `logs/build-install.log` 记录构建及安装，`logs/kernel-probe-shm1g.log`、`logs/kernel-info.log` 和 `logs/probe-ldd.log` 记录算子状态和动态链接库。
- `logs/npu-pre-build.log`、`logs/npu-pre-container-shm1g.log` 和 `logs/npu-pre-probe-shm1g.log` 记录卡检查。`logs/console-shm1g.log` 与 `logs/three-nodes-batch-single-184143/rank{0..6}.log` 记录拓扑、建链、拷贝校验和进程退出。
- 18:42:51 七个探针均以 `0` 退出，控制器记录 `EXPERIMENT_STATUS 0`。停止容器保活进程后，Docker 显示 `exited 137`、`OOMKilled=false`。18:42:54 的 `logs/npu-after-shm1g.log` 确认八张卡均无运行进程。
