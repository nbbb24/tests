# A5 standalone Proxy 单机模拟与双机实测报告

## 测试概览

两轮均使用 PR #1867 的 `a29ad6671bf8feaf1da17b587b1f707f4dd7246c`，在 Ascend 950DT 上验证 A5 standalone Proxy 拷贝。每组向目标 Provider 写入并读回 64 KiB。跨节点用例额外由目标 Provider 和目标节点的 Proxy 逐字节复核，全部零失配。 [PR #1867](https://gitcode.com/Ascend/memfabric_hybrid/pull/1867/diffs)

| 场景 | 主机与拓扑 | 节点区分方式 | 同机 Proxy | 跨节点 Proxy |
| --- | --- | --- | ---: | ---: |
| 单机模拟跨机 | `.87`，三个逻辑节点，3 个 Provider、4 个 Proxy（1+1+2） | `TEST_MF_STANDALONE_NODE_GROUP=0/1/2` | 4/4 | 8/8 |
| 双机实测 | `.86` + `.87`，每台 1 个 Provider、2 个 Proxy | 两台机的真实 IP，共用 `.86` 上的 TCP Store | 4/4 | 4/4（两个方向各两组） |

单机模拟还对原有 Provider 路径做了回归，32,761 项双目标 batch 和两次单条拷贝均通过。文末保留之前在 Ascend 950PR 上的 Provider 复测记录。

## PR #1867 补测｜.78 单机三 Provider 全方向

2026-12-10 08:42（UTC+8）在 `192.168.45.78` 的 Ascend 950DT 上复测 PR #1867 head `a29ad6671bf8feaf1da17b587b1f707f4dd7246c`。复用同一提交已构建的 aarch64 安装包，SHA-256 为 `df98a6dcd3951ab20e640cb2b55ff18baba439c4894590fe737ba135d27e6fd2`。SDK 安装后在私有 CANN 9.2.1 覆盖层执行 `mfcli kernel install --soc-version A5`，核对 AICPU 为 `installed`。因为 .78 没有 Git，PR 引用由控制机核对，.78 按安装包哈希和安装后的 SDK 提交验收。

| 逻辑节点 | 节点组 | Provider rank / 物理 NPU | Proxy rank / 物理 NPU |
| --- | ---: | --- | --- |
| A | 0 | 0 / 2 | 3 / 5 |
| B | 1 | 1 / 3 | 4 / 6 |
| C | 2 | 2 / 4 | 5 / 7、6 / 1 |

每个 rank 使用独立物理卡，启动前逐张确认空闲，启动后通过 ACL 核对可见物理卡。七个 rank 共用 `tcp://127.0.0.1:48942` 的 Store，按 `TEST_MF_STANDALONE_NODE_GROUP=0/1/2` 产生三个节点身份，启用 `TEST_MF_TRANSPORT_FULL_MESH=1` 和 16 MiB URMA 中转区。

### Provider 每对单条和 batch

Provider 的六个有向 URMA 链路均在拷贝前就绪。每个数据方向各测一次源端发起的 64 KiB 单条推送、目标端发起的 64 KiB 单条拉取，以及源端发起的一次 32,761 项单目标 batch。18 次 API 均返回 0。每次单条校验 66,560 字节，包含首尾保护区。每次 batch 写入 10,483,328 字节有效载荷，逐字节检查 16,774,656 字节，涵盖载荷、每槽未写区域、头尾保护区，全部零失配。

| 数据方向 | 单条推送 | 单条拉取 | batch | 三种用例的接收端 FNV-1a 64 位摘要 |
| --- | --- | --- | --- | --- |
| A → B | 通过 | 通过 | 通过 | `e144dff593d91532`、`21301018f46592b3`、`701f5664aef6f631` |
| A → C | 通过 | 通过 | 通过 | `e144dff593d91532`、`21301018f46592b3`、`701f5664aef6f631` |
| B → A | 通过 | 通过 | 通过 | `d7c7f26b021ddf56`、`bd5cce030c68d31a`、`369a6dd822bde26b` |
| B → C | 通过 | 通过 | 通过 | `d7c7f26b021ddf56`、`bd5cce030c68d31a`、`369a6dd822bde26b` |
| C → A | 通过 | 通过 | 通过 | `c58f19691045f797`、`7bdc6857632a28cd`、`3dbfdfe5cade79d1` |
| C → B | 通过 | 通过 | 通过 | `c58f19691045f797`、`7bdc6857632a28cd`、`3dbfdfe5cade79d1` |

### Proxy 同组和异组

同组 4/4、模拟跨机 8/8。四个 Proxy 分别验证本组 Provider 和另外两个组的 Provider。每组写入和读回 64 KiB，目标 Provider 逐字节复核。异组从日志确认走远端 URMA，再由目标组 Proxy 读回，三处均零失配。

运行结束七个 rank 均返回 0，控制器输出 `EXPERIMENT_STATUS 0`。08:43:13 的测试后快照显示八张卡无运行进程。日志在 .78 的 `/home/sxy/a5-pr1867-all-pairs-20261210-a29ad667/logs/`，控制台为 `experiment.log`，逐 rank 日志和前后设备快照在 `all-pairs-20261210-084238-413534/`。实测脚本的 SHA-256 为 `46963f184096b456960574dc008e25faa9d37f3b0a4e5245a022d1a46d92854b`。

```bash
bash /home/sxy/a5-pr1867-all-pairs-20261210-a29ad667/a5-all-pairs-env.sh test
```

## PR #1867 完整复测｜双机 Provider 与 Proxy

2026-12-09 23:29（UTC+8）使用 PR #1867 的最新提交 `a29ad6671bf8feaf1da17b587b1f707f4dd7246c`。两机沿用同一 SHA-256 的 SDK 安装包和各自已确认 `installed` 的 A5 AICPU 环境。待 .86 原有任务释放设备后，两机各使用本机 NPU 2/3/4，分别运行 1 个 Provider 和 2 个 Proxy。A 为 .86、Provider rank 0；B 为 .87、Provider rank 1。TCP Store 在 .86，使用两机真实本地 IP 区分节点，打开 full mesh 和 16 MiB URMA 中转区。

### Provider G2G 双向结果

两端在 Join 阶段都观察到出向 URMA 链路成功。源端按数据方向和用例生成不同载荷，目标端预填 `0xa5`。每组单条执行一次 `smem_bm_copy(..., SMEMB_COPY_G2G, 0)`，推送由源 Provider 调用、拉取由目标 Provider 调用。每组 batch 则由源 Provider 仅执行一次 `smem_bm_copy_batch(..., SMEMB_COPY_G2G, 0)`。

| 数据方向 | 用例 | 调用方 | 描述符 | 载荷字节 | 校验总字节 | API 返回 | 载荷 / 未写区失配 | 载荷 FNV-1a 64 位 |
| --- | --- | --- | ---: | ---: | ---: | ---: | --- | --- |
| A→B | 单条推送 | A | 1 | 65,536 | 66,560 | 0 | 0 / 0 | `e144dff593d91532` |
| A→B | 单条拉取 | B | 1 | 65,536 | 66,560 | 0 | 0 / 0 | `21301018f46592b3` |
| A→B | batch 推送 | A | 32,761 | 10,483,328 | 16,774,656 | 0 | 0 / 0 | `701f5664aef6f631` |
| B→A | 单条推送 | B | 1 | 65,536 | 66,560 | 0 | 0 / 0 | `d7c7f26b021ddf56` |
| B→A | 单条拉取 | A | 1 | 65,536 | 66,560 | 0 | 0 / 0 | `bd5cce030c68d31a` |
| B→A | batch 推送 | B | 32,761 | 10,483,328 | 16,774,656 | 0 | 0 / 0 | `369a6dd822bde26b` |

每批用 512 字节槽交替写入 128、256、384、512 字节，按源码的 8,190 描述符上限覆盖四个满片和一项尾片。接收端对每个字节复核，包括每槽预留部分和头尾各 512 字节保护区。单条也校验头尾保护区。

### 同一轮 Proxy 回归与复现

| 场景 | 来源 | 测试结果 |
| --- | --- | --- |
| 同机 Proxy | A 的 rank 2/3、B 的 rank 4/5 分别写入并读回同机 Provider | 4/4；每组 64 KiB，源 Proxy 和 Provider 逐字节零失配 |
| 双机 Proxy | rank 2/3 指向 B，rank 4/5 指向 A | 4/4；每组 64 KiB，源 Proxy 远端读回、目标 Provider 和目标 Proxy 复核均零失配 |

控制器输出 `PROVIDER_G2G_RESULT push=2 pull=2 batch=2 entries_per_batch=32761` 和 `EXPERIMENT_STATUS 0`。六个 rank 退出码都是 0，23:30:17 前两机均确认本轮使用的 NPU 2/3/4 已释放。两台机的独立日志为 .86 的 `logs/run-20261209-232934-230083/` 和 .87 的 `logs/run-20261209-232937-062819/`，均在 `/home/sxy/a5-pr1867-dual-20261209-a29ad667` 下。已验证脚本的 SHA-256 为 `ae31fff34a4a21cc42b001e1f35381b32203230b87c2092d781211361c417e42`。 [双机复测脚本](a5_dual_host_proxy_retest.py) · [逐行实现说明](a5-standalone-provider-join-link-implementation.md)

```bash
python3 a5_dual_host_proxy_retest.py --hosts 192.168.45.86 192.168.45.87 \
  --cards-a 2 3 4 --cards-b 2 3 4
```

## MindIE Motor 与官方 MemCache 的 A5 standalone 迁移尝试

| 组件 | 提交和环境 |
| --- | --- |
| MindIE Motor | 官方 `master` `5d2a14e32e573ee67bb525581873b7ca24734965` |
| MemCache | 官方 `master` `4555c221255372ebe5343f51cfa8fdf6fbfaeedc`，用固定第三方依赖源码构建，Release、DRAM 路径 |
| MemFabric | PR #1867 `a29ad6671bf8feaf1da17b587b1f707f4dd7246c`，A5 CANN 9.2.1 |
| MemCache 安装包 SHA-256 | `e0d341015451b5e64600fcaf3c14ede6fa08470ebbee988c05cf6da948d052a4` |

### 原版 Motor 实际启动结果

在 .87 的真实 A5 主机直接执行原版 Motor 的 `LocalService.prepare()`，传入 `Ascend950` 和 `local_service_mode=standalone`。2026-12-09 23:37:33（UTC+8）的运行日志显示，Motor 将模式改回 `inprocess`。随后 `should_launch()` 返回 `False`，调用 `pull()` 未拉起独立 LocalService。官方 Motor 的准入规则只保留 A3 的 standalone 模式；MemCache 的迁移需要能够识别独立 LocalService 的存储 rank。日志见 .87 的 `/home/sxy/a5-motor-migration-20261209/logs/motor-official-gate.log`。 [官方 Motor 的模式判断](https://gitcode.com/Ascend/MindIE-Motor/blob/5d2a14e32e573ee67bb525581873b7ca24734965/motor/node_manager/core/services/memcache/lifecycle.py#L175)

为验证底层路径，仅在测试副本中把 `Ascend950` 加到该分支的允许项。在同一台 A5 主机重新运行，Motor 保留了 standalone 并写入 Provider 的 drain 标签。官方 MemCache master 的 MetaService 随后实际启动，REST 容量接口返回 `data_source_ready=true`、`degraded=false`。Python wheel 中的 `libmf_smem.so`、`libmf_hybm_core.so` 与已安装 PR SDK 的 SHA-256 均一致。

### .87 单机两逻辑节点的实际迁移

在 .87 上用 **两个独立 LocalService 进程** 模拟迁移源和目标，各自使用 1 GiB DRAM 池和独占的空闲 NPU。源为 `a5-lab-0`、rank 0、NPU 2，目标为 `a5-lab-1`、rank 1、NPU 4；测试客户端分别使用 NPU 3 和 5。两份 Worker 实际加载的 SMEM/HYBM 库经进程映射和哈希确认，均与 PR SDK 一致。节点身份用 `TEST_MF_STANDALONE_NODE_GROUP=0/1` 区分，使用真实 A5 URMA 数据路径。

1. 用官方 MemCache Python API 写入 4 个确定性测试键，按元数据确认每个键唯一副本位于 rank 0，再逐字节读回。
2. 通过 Motor 原有的 `MemcacheMigration.submit_directed_drain()` 发起对 `a5-lab-1` 的定向迁移，MetaService 返回 `512fe5ad-8d32-f67c-01ad-383a8d98d1b1`。
3. drain 进入 `done`，Motor 状态为 `migration_completed`。成功 4/4，迁移 4 个 blob、524,288 字节，失败、跳过、OOM、取消均为 0。
4. 从目标侧客户端查询四个键，确认唯一副本均在 rank 1。逐字节读回均零失配，对应 SHA-256 与迁移前一致。控制器输出 `MOTOR_MEMCACHE_DRAIN_PASS`，随后关闭两个本轮 LocalService 和 MetaService。

| 测试键尾号 | 字节 | 迁移前后 SHA-256 |
| ---: | ---: | --- |
| 0 | 65,536 | `80470cf2be0966f6e43785df2cdc0c7ef242b1232e362b43e1f507c2b4719be4` |
| 1 | 65,536 | `6287396a7f02b34c065b31fdab1ce13c27fd62a64e2a53b720b54cbf53d4e35d` |
| 2 | 131,072 | `b3e27e2858abbe804a91559c33ec3900e2a720df7dc9a988d1ce604299f488e7` |
| 3 | 262,144 | `7585d2a089327764454e0dc8c96fb3f9139830cbcabcd4b7e46013f6a3f1927f` |

首轮探针把 SMEM 底层的 `H2GH` 方向号直接传给 MemCache Python `put_from`，公共入口拒绝该参数。改用公开 API 默认的 `H2G/G2H` 后迁移通过。通过轮日志在 .87 的 `/home/sxy/a5-motor-migration-20261209/logs/drain-20261209-235208-ec030fd570fd/`，包含 `drain-terminal.json`、迁移前后的 `seed-0.log` 和 `read-1.log`。本轮覆盖 Motor 的 LocalService 与定向 drain 控制路径、MemCache 实际搬运和目的池校验。载荷由探针生成，模型推理中的前缀命中仍需另测。

### .86 → .87 双物理机 drain

2026-12-10 00:06（UTC+8）用上述相同提交和 Motor 测试副本，在 `.86` 和 `.87` **各启动一个** standalone LocalService，分别是源 rank 0 和目标 rank 1，均使用各自主机的 NPU 2。两个进程均加载经 SHA-256 验证的 PR 库。Store 在 `.86`，两个 Provider 的 `localIp` 分别为 `192.168.45.86`、`192.168.45.87`，各自的出向 URMA 链路均建立。节点身份取物理网络地址。

源端把 4 个测试键固定放在 rank 0 并逐字节读回。Motor 提交的 drain ID 为 `e22cbaf0-147a-4065-e5b6-15e38e50e06d`。MetaService 返回 `done` 和 `migration_completed`，记录成功 4/4、迁移 4 个 blob、524,288 字节，失败、OOM、跳过和取消均为 0。随后确认源 LocalService 已停止。目标 Proxy 在启动前发现 `.87` 的 NPU 3 已被 vLLM 占用，按占卡保护中止，因此这一轮的目标读回和逐字节复核待验证。

日志位于两机的 `/home/sxy/a5-motor-migration-20261209` 下。源端为 `logs/dual-drain-0-20261210-000536-ebe137e227cb/`，终态在 `drain-terminal.json`。目标端为 `logs/dual-drain-1-20261210-000603-ebe137e227cb/`。本轮属于定量测试对象迁移，模型推理的真实前缀复用待验证。

## PR #1867 补测｜单机模拟跨机 Proxy

2026-12-09 在 `192.168.45.87`（Ascend 950DT）检出 PR head `a29ad6671bf8feaf1da17b587b1f707f4dd7246c`，与测试前后的 GitCode PR head 一致。按切分支、`MF_BUILD_JOBS=8 bash script/build_and_pack_run.sh`、执行 `.run` 安装 SDK、`mfcli kernel install --soc-version A5` 的顺序部署。CANN 版本为 9.2.1，SDK 的 `version.info` 与 PR head 一致，`mfcli kernel info` 显示 AICPU `state: installed`。CANN 算子写入测试专用的覆盖层。安装包 SHA-256 为 `df98a6dcd3951ab20e640cb2b55ff18baba439c4894590fe737ba135d27e6fd2`。 [PR #1867](https://gitcode.com/Ascend/memfabric_hybrid/pull/1867/diffs)

### 拓扑与运行方式

七个 rank 都在同一台物理机上，使用同一个 TCP Store `tcp://127.0.0.1:48942`。按进程设置 `TEST_MF_STANDALONE_NODE_GROUP=0/1/2`。日志确认三组 `localIp` 分别为 `127.0.0.1`、`127.0.0.2`、`127.0.0.3`，`metaIp` 均为 `127.0.0.1`。四个 Proxy 均把本组 Provider 识别为 `LOCAL`，另外两个识别为 `REMOTE`。启用 `TEST_MF_TRANSPORT_FULL_MESH=1`。

| 逻辑节点 | 节点组 | Provider rank / 物理卡 | Proxy rank / 物理卡 |
| --- | ---: | --- | --- |
| A | 0 | 0 / 2 | 3 / 5 |
| B | 1 | 1 / 3 | 4 / 6 |
| C | 2 | 2 / 4 | 5 / 7、6 / 1 |

试验前检查七张卡均为空闲且健康状态 `OK`，SIO TX/RX 错误计数均为 0。每个 rank 启动前重新确认对应卡为空闲，启动后通过 ACL 核对逻辑设备 0 对应表中的物理卡。每个 Provider 使用 64 MiB DRAM 池。

### 测试结果

- **同节点 Proxy 4/4 通过。** 四个 Proxy 各向同组 Provider 写入 64 KiB 并读回，Provider 也在本地内存上逐字节复核。
- **模拟跨机 Proxy 8/8 通过。** 每个源 Proxy 与两个异组 Provider 的 URMA 链路均在写入前建立。源 Proxy 对远端池各执行一次 `SMEMB_COPY_H2GH` 和一次 `SMEMB_COPY_GH2H`，每组 64 KiB。源 Proxy 读回、目标 Provider 直接检查、目标节点的本地 Proxy 读回共三处校验，全部零失配，FNV-1a 摘要一致。
- **原有 Provider 用例通过。** C 自动建立 C→A、C→B 两条出站链路。一次 `smem_bm_copy_batch` 提交 32,761 项，A/B 分别接收 16,381 / 16,380 项。随后 C 分别向 A、B 单条写入 64 KiB、128 KiB。三次 API 均返回 0，A/B 校验的载荷、槽尾和保护区均为零失配。
- **退场通过。** 22:47:20（UTC+8）七个 rank 的退出码均为 0，控制器输出 `EXPERIMENT_STATUS 0`。22:47:22 检查确认七张测试卡无运行进程。

| 源 Proxy rank | 远端 Provider rank | 目标节点复核 Proxy rank | 两个目标的 FNV-1a 64 位摘要 |
| ---: | --- | --- | --- |
| 3 | 1、2 | 4、5 | `32226c786c4cc3ee` |
| 4 | 0、2 | 3、5 | `548a60e8d0ad64ca` |
| 5 | 0、1 | 3、4 | `510982f9b524383e` |
| 6 | 0、1 | 3、4 | `319d0bed52c546d5` |

### 首轮失败与复现

首轮同节点校验通过，Proxy rank 3 到异组 Provider rank 1 也已建立 URMA 链路，但第一笔 `SMEMB_COPY_H2GH` 返回 `-1`。rank 3 的首条错误来自 `SafePut()`，记录 `urmaSwapMemoryAllocator_ is not initialized, swap space size: 0`。现有 demo 使用未预注册的主机缓冲区，远端路径需要 URMA 中转区。测试进程设置 `MF_HYBM_URMA_SWAP_SPACE_SIZE=16`（MiB）后重跑，八组均通过。 [PR 版本的中转区初始化](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L64) · [SafePut 错误路径](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a29ad6671bf8feaf1da17b587b1f707f4dd7246c/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L827)

沿用本目录的 demo，新增跨机阶段并保留原有 Provider 批量和单条用例。在原测试机执行下面的命令。启动器进入私有挂载 namespace、挂载已安装算子的 CANN 覆盖层，随后执行 Python 的 `--installed-work` 入口。 [a5_provider_link_retest.py](a5_provider_link_retest.py)

```bash
bash /home/sxy/a5-pr1867-proxy-a29ad667-cmm5X9/run-cross-proxy.sh
```

该工作目录下的 `logs/setup.log`、`logs/build.log` 和 `logs/kernel-info.log` 记录构建与部署，`logs/experiment-no-swap.log` 记录首轮错误，`logs/experiment.log` 和 `logs/probes-20261209-224614-718298/` 记录通过轮次的控制台与逐 rank 日志。实测 Python SHA-256 为 `cfa304d2dac25a8a9fcd13b82c515cd77d1759319f06e11cfae47410cef31a14`。

## PR #1867 补测｜.86 与 .87 双机 Proxy

**双机 Proxy 4/4、同机基线 4/4 通过。** 2026-12-09 在 `192.168.45.86`、`192.168.45.87` 两台 Ascend 950DT 上各运行一个逻辑节点。PR head 为 `a29ad6671bf8feaf1da17b587b1f707f4dd7246c`。两台机检出同一提交，使用前一轮在 .87 构建的同一个 aarch64 `.run`，分别安装 SDK 并执行 `mfcli kernel install --soc-version A5`。两边都使用 CANN 9.2.1，AICPU 状态均为 `installed`。安装包 SHA-256 为 `df98a6dcd3951ab20e640cb2b55ff18baba439c4894590fe737ba135d27e6fd2`。 [PR #1867](https://gitcode.com/Ascend/memfabric_hybrid/pull/1867/diffs)

| 主机 | 节点 | Provider rank / 物理卡 | Proxy rank / 物理卡 |
| --- | --- | --- | --- |
| `192.168.45.86` | A | 0 / 2 | 2 / 3、3 / 4 |
| `192.168.45.87` | B | 1 / 2 | 4 / 3、5 / 4 |

TCP Store 绑定在 `192.168.45.86:48942`。两机分别用各自的真实主机 IP 作为节点 `localIp`，共用 `.86` 的 Store `metaIp`。本轮未使用 `TEST_MF_STANDALONE_NODE_GROUP` 改写节点身份。测试进程设置 `TEST_MF_TRANSPORT_FULL_MESH=1`、`MF_HYBM_URMA_SWAP_SPACE_SIZE=16`，为未预注册的主机缓冲区提供 16 MiB 中转区。各 rank 启动前复核所用卡为空闲，启动后由 ACL 验证只看见预期的一张物理卡。

先校验四个 Proxy 各向本机 Provider 写入并读回 64 KiB。随后每个 Proxy 向对端 Provider 执行 `SMEMB_COPY_H2GH` 写入和 `SMEMB_COPY_GH2H` 读回。源端日志将对端 Provider 识别为 `REMOTE`，并报告 URMA 链路建立，数据面日志显示 `UBC_CTP`。下表每行均完成源 Proxy 读回、目标 Provider 本地检查、目标 Proxy 读回三次逐字节复核，各次失配数均为 0，摘要一致。

| 方向 | 源 Proxy rank | 目标 Provider rank | 复核 Proxy rank | 载荷 | FNV-1a 64 位 |
| --- | ---: | ---: | ---: | ---: | --- |
| .86 → .87 | 2 | 1 | 4 | 65,536 字节 | `99ee8817ec09cc9d` |
| .86 → .87 | 3 | 1 | 4 | 65,536 字节 | `32226c786c4cc3ee` |
| .87 → .86 | 4 | 0 | 2 | 65,536 字节 | `548a60e8d0ad64ca` |
| .87 → .86 | 5 | 0 | 2 | 65,536 字节 | `510982f9b524383e` |

首轮在数据测试前退出，因为控制器错误地预期 B 的 `metaIp` 等于 B 的主机 IP。两端实际共用 .86 的 Store，修正断言后重跑。通过轮控制器输出 `LOCAL_PROXY_RESULT passed=4`、`CROSS_PROXY_RESULT passed=4` 和 `EXPERIMENT_STATUS 0`。六个 rank 退出码均为 0，两机的测试后快照均显示八张卡无运行进程。

在能通过 SSH 密钥访问两台已部署主机的控制机执行：

```bash
python3 a5_dual_host_proxy_retest.py --hosts 192.168.45.86 192.168.45.87
```

两机工作目录均为 `/home/sxy/a5-pr1867-dual-20261209-a29ad667`。复现时把两个脚本和同 SHA-256 的 `.run` 放到两机该目录，分别执行 `bash a5-dual-env.sh setup`，再从控制机运行 Python。通过轮详细日志在 .86 的 `logs/run-20261209-230949-145658/` 和 .87 的 `logs/run-20261209-230951-838407/`，含逐 rank 输出和前后两份 NPU 快照。 [双机 Python demo](a5_dual_host_proxy_retest.py) · [环境启动脚本](a5-dual-env.sh)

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
