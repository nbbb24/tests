# PR 1919 在 Ascend 960 上的 device_urma 八方向验证

**结论为阻塞，未达到全方向通过条件。** 2026 年 12 月 15 日在单机两卡上四次执行 `--direction all`，再按对端内存类型将八个方向拆成两组启动。8 个方向、152 个计划组合中，进入计时并完成校验的为 **0**。没有可报告的 GB/s，也没有发生已证实的数据比对错误。各轮 benchmark 都停在首个方向的预热之前。远端 DRAM 的阻断点是主机内存注册，远端 HBM 的阻断点是双端建链。

| 北京时间 | 代码 | 测试及日志 | 退出码 | 最早阻断阶段 |
| --- | --- | --- | ---: | --- |
| 17:29:20–17:31:42 | `0676894d` | all，`all.log` | 1 | 自编 AICPU 包缺少签名头，设备打开失败 |
| 17:40:47–17:42:45 | `1d8a61c0` | all，`all2.log` | 1 | 签名包加载成功，两端 4 GiB 主机内存注册失败 |
| 17:43:41–17:45:09 | `1d8a61c0` | all，`all3.log` | 1 | 去掉进程锁页上限后仍在同一阶段失败 |
| 17:45:46–17:49:17 | `1d8a61c0` | 纯 HBM 集成用例，`hbm.log` | 1 | 双向建链未就绪，1 失败、3 跳过 |
| 17:55:22–17:57:49 | `b6356b33` | all，`all4.log` | 1 | 卡 0 再报 UB Decoder 地址转换失败 |
| 17:58:03–17:58:26 | 直接调用驱动 | 两卡、两种大小、两种映射 | 0 | 脚本完成，8 次注册各返回 7，8 次均有 Decoder 错误 |
| 17:58:34–18:03:34 | `b6356b33` | 远端 HBM 四方向，`device.log` | 124 | 两端注册成功，通道连续两轮等待超时，外层到时退出 |
| 18:03:42–18:06:02 | `b6356b33` | 远端 DRAM 四方向，`host.log` | 1 | rank 0 再次报 Decoder 错误，rank 1 等待配置服务后退出 |

下文的命令日志位于 `mf-sxy` 容器的 `/home/sxy/*.log`，驱动与运行日志位于 `/home/sxy/ascend/log/` 下的 `debug` 和 `run` 子目录。报告只引用定位所需的日志片段。

## 测试对象与环境

| 项目 | 记录 |
| --- | --- |
| 测试日 | 2026-12-15。下文时间均为北京时间 UTC+8，容器内 mfcli 和主机侧 plog 记录 UTC，设备侧日志已是北京时间 |
| 上游 | [Ascend/memfabric_hybrid PR 1919](https://gitcode.com/Ascend/memfabric_hybrid/pull/1919)，基于 [master 快照 cc6b0cfc](https://gitcode.com/Ascend/memfabric_hybrid/commit/cc6b0cfc1e337b2767f2149c5c5a244fd59e36c7) |
| PR 头提交 | `6f63ffe1dcfdd3521c7fc815725e0a95984b80d3` |
| 测试代码 | [nbbb24/memfabric_hybrid · codex/pr1919-urma](https://gitcode.com/nbbb24/memfabric_hybrid/tree/codex/pr1919-urma) |
| 系统 | openEuler 24.03 LTS-SP4，aarch64，驱动 26.6.0.b011，CANN 9.3.0 |
| 工具链 | GCC 12.3.1，CMake 4.4.4，Python 3.12.16，MemFabric Hybrid 1.5.0，Release，NPU |
| 测试模式 | 单机双 rank，BM，进程内内存池，显式指定 `device_urma`。配置存储 `tcp://127.0.0.1:12050`，本地监听 `tcp://0.0.0.0:10005` |
| 设备 | Ascend960DT。按容器 `npu-smi` 和 mfcli 编号使用 0、2，取消 `ASCEND_RT_VISIBLE_DEVICES` 重映射。`SetDeviceBaseInfo` 确认 rank 0 的逻辑卡 0 对应物理 ID 4，rank 1 的逻辑卡 2 对应物理 ID 6。物理 ID 4 不能直接当作该容器的 `--device 4` 使用 |

### 为什么更换设备编号

初次 `npu-smi info` 只列出 0–3，3 有在运行的任务，4 不可见，1 也有任务。0、2 的进程表为空，利用率均为 0%，HBM 占用分别为 4728 和 4724 MiB，容量均为 184320 MiB。每次启动前再次逐卡查询进程，任何一张查询失败或未明确返回空闲都停止启动。没有清理其他进程，也没有复位设备。

初查设备健康列为 Alarm。0、2 的 `current-fault-event` 均可见 `0x81af8000`，级别 2。健康查询曾超时。下文按实际失败栈判断因果，保留该环境限制，本次未产生可用带宽数据。

### 代码合入与适配

容器无法直接解析 GitCode 域名，先在可联网端从上游获取 master 和 `refs/merge-requests/1919/head`，通过 Git bundle 在容器内克隆同一组 Git 对象。配置 `upstream` 为 Ascend 源仓，`origin` 为 nbbb24 fork。以下是有网络时等价的取码步骤。

```bash
cd /home/sxy
git clone -o upstream https://gitcode.com/Ascend/memfabric_hybrid.git
cd memfabric_hybrid
git remote add origin https://gitcode.com/nbbb24/memfabric_hybrid.git
git fetch upstream refs/merge-requests/1919/head:refs/remotes/upstream/pr-1919
git switch -c codex/pr1919-urma cc6b0cfc1e337b2767f2149c5c5a244fd59e36c7
git cherry-pick -x 18045384 d9ab1aa1 89d170e6 6f63ffe1
```

| PR 原提交 | 测试分支提交 | 变更 |
| --- | --- | --- |
| `18045384` | `39febccb` | A6 识别与 URMA 集成用例 |
| `d9ab1aa1` | `09e99387` | Atlas 860 驱动识别与纯 HBM 池路径 |
| `89d170e6` | `4f51dc2d` | 简化主板识别与内存扫描逻辑 |
| `6f63ffe1` | `0676894d` | 区分 950 和 960，共用适用的传输路径 |

仅 `device_rdma_hcomm_transport_manager.cpp` 的初始化片段发生冲突。保留 PR 的 `IsAscend950Or960(VendorApi::Api()->GetSocName())` 对 `hostRocePath_` 的赋值和 master 的 `ResolveRoceChannelConfig()`，再继续 cherry-pick。此次跑的是 URMA，未单独测试 RDMA。

首轮安装显示 `found ascend env is none`。`script/run_pkg_maker/install.sh` 的 `get_ascend_version` 缺少 960 的裸型号过滤项及 A6 分支。[1d8a61c0](https://gitcode.com/nbbb24/memfabric_hybrid/commit/1d8a61c0977eb9a30020ef6ed1dc12f91c94b0f1) 补上这两处。该变量只影响安装阶段的展示，无法解决下文的设备验签问题。执行 `bash -n script/run_pkg_maker/install.sh`、`git diff --check` 和 `python3 -B test/python/test_env_utils_soc.py` 均通过，Python 共 2 项。另用 5 组字符串单测安装函数，带前缀和裸型号的 960DT_968B7 均得到 A6，Ascend950、910B3、Ascend910 依次得到 A5、A2、A3。真实安装和实测使用机器上的 npu-smi。

## 如何判断一个方向通过

`all` 包含以下八项。D 表示设备 HBM，H 表示主机 DRAM，r 标在远端。rank 0 在卡 0，rank 1 在卡 2。

| 方向 | 发起方 | 数据源 → 目的地 | 校验完成 | 拆分测试阻断点 |
| --- | --- | --- | ---: | --- |
| D2rD | rank 0 写 | rank 0 HBM → rank 1 HBM | 0/19 | HBM 注册后建链 |
| D2rH | rank 0 写 | rank 0 HBM → rank 1 DRAM | 0/19 | DRAM 注册 |
| H2rD | rank 0 写 | rank 0 DRAM → rank 1 HBM | 0/19 | HBM 注册后建链 |
| H2rH | rank 0 写 | rank 0 DRAM → rank 1 DRAM | 0/19 | DRAM 注册 |
| rD2D | rank 1 读 | rank 0 HBM → rank 1 HBM | 0/19 | HBM 注册后建链 |
| rH2D | rank 1 读 | rank 0 DRAM → rank 1 HBM | 0/19 | DRAM 注册 |
| rD2H | rank 1 读 | rank 0 HBM → rank 1 DRAM | 0/19 | HBM 注册后建链 |
| rH2H | rank 1 读 | rank 0 DRAM → rank 1 DRAM | 0/19 | DRAM 注册 |

例如 D2rH 和 rD2H 的有效数据都从 rank 0 的 HBM 到 rank 1 的 DRAM。前者由 rank 0 发起写，后者由 rank 1 发起读。这里的“全方向”按 CLI 的八个操作定义，不包含互换两卡角色的第二套拓扑。

- `--copy-count` 原命令未给数值，取该版本 `cli.py` 默认值 5 并显式传入。每个方向从 256 B 到 64 MiB 按 2 倍递增，共 19 档，合计 152 个组合。
- `benchmark/common/params.py` 按每批 128 MiB 自动计算块数。每项预热 5 批，再计时 5 批。每项计时数据量 640 MiB，完整一轮为 95 GiB，预热、填充与读回另计。
- `benchmark/bm/pairwise.py` 中的 `_Case` 使用确定性数据。读用例先在源端写入预期内容。预热后写用例把远端目标改填为 `0xA5`，读用例改填本地目标，避免直接拿预热结果通过校验。
- `benchmark/common/pairwise.py` 先同步两端，再用 `time.monotonic_ns()` 包住五次 `copy_data_batch`，按总字节除以耗时纳秒得到十进制 GB/s。带宽包含批量提交开销，不含准备、预热、两端屏障和校验。
- 任一批返回非零都会报错。五批结束后整块校验一次，写方向先读回，读方向直接检查本地数据。只要 `wrong_bytes` 非零就抛出异常，校验后两端同步才进入下一项。结果反映每项结束时的数据一致性，没有逐批做独立比对。

## 首轮为何在第一笔拷贝前退出

首轮代码为 `0676894d`。17:22:54–17:23:23 完成构建，运行包 SHA-256 为 `24a29c45ad26ab19473417aa5e722ac12b0f452f6f308badef39c6d42c77501d`。安装完成后，17:28:20–17:28:45 执行 `mfcli kernel install` 和 `mfcli kernel info`，状态为 installed。17:29:20–17:31:42 首次全方向命令退出码为 1，没有产生可用的传输结果。

| 证据 | 观察 | 解释 |
| --- | --- | --- |
| `build.log:476` | `SignaTrust client is unavailable, skip signing: directory does not exist: /opt/signaturst` | `script/kernel/hybm/build.sh` 调用 `script/signtool/sign.sh`，缺少签名客户端时跳过签名，仍能生成 run 包 |
| `plog-2988_20261215093054152.log:1,27` | 17:30:53.976585 设备 2 报包校验码比较失败，17:31:34.927109 出现 `cms verify failed` | 校验码不同触发装载检查，随后验签失败 |
| `plog-2987_20261215093054350.log:1` | 17:30:54.348069 设备 0，TDT `package_loader.cpp:516 ReportSinkPkgRspError`，`Package has no header and verifyFlag is not [Close], verifyFlag [Huawei or Community]` | 设备要求带签名头的 `cann-hybm-compat.tar.gz`。本地首轮产物为普通 gzip，23771 字节 |
| `all.log:34,51` | `TsdOpen` 失败 → `DeviceRetain 0x7020009` → `ExchangeDevice ERR00100` | 两个 rank 都在 `benchmark/bm/rank.py` 调用 `torch.npu.set_device` 时退出，尚未建池，也没有执行方向用例 |

`mfcli kernel info` 能确认文件已落盘，设备首次打开时才会验证签名。不能据此把首轮记成某个方向的拷贝失败。

### 解决办法和版本边界

保留设备原有验签策略。本机系统 Python 自带的 1.3.0 算子来自 `9dc22e2a`，其批量传输参数缺少 `notify_id` 和 `require_drain`，未用于测试。改用[昇腾官方 nightly 仓库](https://ascend.devcloud.huaweicloud.com/pypi/nightly/memfabric-hybrid/) 的 [memfabric_hybrid-1.5.0.dev20261214-cp312-cp312-manylinux_2_27_aarch64.manylinux_2_28_aarch64.whl](https://ascend.devcloud.huaweicloud.com/pypi/nightly/memfabric-hybrid/memfabric_hybrid-1.5.0.dev20261214-cp312-cp312-manylinux_2_27_aarch64.manylinux_2_28_aarch64.whl)。

- wheel 的 SHA-256 为 `0d02848f759ff2410e55a0cf87d40049a0557c75e719b4bb27439d8bd83639dc`。只提取 `memfabric_hybrid/_kernel/hybm/` 目录下的算子包、版本文件和用于比对的 JSON。
- 签名包为 53703 字节，SHA-256 为 `47fe7f74dc7a3969690fc3c0de02d2cfe9b65e662385d20f35749ee4d3b0677e`。对应版本 `1.5.0.dev20261214`，源码 `c4484f0ec43642f42eadad306d2a64654bdbc7b5`。
- 与测试分支比较，`hybm_batch_transfer.h/.cc` 中批量接口与实现仅有注释差异，`HcommBatchTransferDesc` 布局相同。`libcann_hybm_kernel.json` 逐字节一致，SHA-256 为 `f17bc5a27e491f310a8403885611b6f840253997e73b2f60b874398fdee2ba5f`。PR 没有修改 `src/hybm/ops/hybm_kernel`。
- 仅在私有挂载空间内把签名包和配套版本文件绑定到虚拟环境的同名位置，随后执行 `mfcli kernel install`。主机侧库、Python、mfcli 和扩展构建脚本仍取自本次 run 包。该组合的结果不能证明未签名的原始 run 包能在此机器上独立运行。

## 复现步骤

用 fork 已推送的分支和配套签名文件复现。下列命令假定已有配置好的仓库且能访问 origin。离线机器用 Git bundle 同步到相同提交后可省略 fetch 和 merge。工作目录为 `/home/sxy`，镜像已提供 CANN 环境、PyTorch、torch_npu、pybind11 和构建工具。先把上文 nightly wheel 中列出的三个文件放在 `/home/sxy/signed-hybm/`。代码和构建产物均保留在该工作目录内。下列命令要求容器能建立私有挂载空间。overlay 的写层使 `mfcli kernel` 写入的 CANN 路径只对本次挂载可见，重新进入容器复测时也要挂载相同的写层。

```bash
set -eo pipefail
export HOME=/home/sxy TMPDIR=/home/sxy TEMP=/home/sxy TMP=/home/sxy PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
cd /home/sxy
cd memfabric_hybrid
export ASCEND_PROCESS_LOG_PATH=/home/sxy/ascend/log ASCEND_CACHE_PATH=/home/sxy/.cache/ascend
git fetch origin refs/heads/codex/pr1919-urma:refs/remotes/origin/codex/pr1919-urma
git switch codex/pr1919-urma
git merge --ff-only origin/codex/pr1919-urma
test "$(git rev-parse HEAD)" = "b6356b33a8896c3cacdaf13bcf28361c00fe079b"
mkdir -p "$HOME"/{tmp,varlog,cann-upper,cann-work}
export TMPDIR=$HOME/tmp TEMP=$HOME/tmp TMP=$HOME/tmp
unshare --mount --propagation private bash -se <<'INNER'
set -eo pipefail
mount --bind "$HOME/tmp" /tmp
mount --bind "$HOME/varlog" /var/log
mount -t overlay overlay -o lowerdir="$ASCEND_HOME_PATH",upperdir="$HOME/cann-upper",workdir="$HOME/cann-work" "$ASCEND_HOME_PATH"

export MF_BUILD_JOBS=24
bash script/build_and_pack_run.sh
if [ ! -x "$HOME/venv/bin/python3" ]; then
    python3 -m venv --system-site-packages "$HOME/venv"
fi
source "$HOME/venv/bin/activate"
export PIP_NO_INDEX=1 PIP_NO_DEPS=1
bash output/memfabric_hybrid-1.5.0_linux_aarch64.run --install-path=/home/sxy/mf-install
source "$HOME/mf-install/memfabric_hybrid/set_env.sh"
unset ASCEND_RT_VISIBLE_DEVICES
export OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1 PYTHONUNBUFFERED=1
ulimit -c 0

payload="$HOME/venv/lib/python3.12/site-packages/memfabric_hybrid/_kernel/hybm"
cmp "$HOME/signed-hybm/libcann_hybm_kernel.json" "$payload/libcann_hybm_kernel.json"
echo "47fe7f74dc7a3969690fc3c0de02d2cfe9b65e662385d20f35749ee4d3b0677e  $HOME/signed-hybm/cann-hybm-compat.tar.gz" | sha256sum -c -
for f in cann-hybm-compat.tar.gz cann_hybm_kernel_version; do
    mount --bind "$HOME/signed-hybm/$f" "$payload/$f"
done
mfcli kernel install
mfcli kernel info

cd "$HOME"
date -Is
for i in 0 2; do
    usage=$(timeout 30 npu-smi info -t proc-mem -i "$i")
    echo "$usage"
    grep -Fq 'No process in device.' <<<"$usage" || { echo "NPU $i is not confirmed idle"; exit 76; }
done
timeout -k 20 900 mfcli benchmark --device 0,2 --protocol device_urma \
    --direction all --block-size 256B:64M --warmup-count 5 --copy-count 5
INNER
```

第二轮 17:34:57 切回测试分支后开始构建，17:35:25 生成 run 包，SHA-256 为 `944384ffb8d29223903dc65d69564d50663ca42f593ffdc4bc6900340b08ad70`。17:39:37 安装结束，实际识别为 `A6`。17:39:46–17:40:10 完成内核安装与检查。确认 CANN 写层中签名包的 SHA-256 与输入一致，AccOffload 和 Copy Extend 均在虚拟环境内安装成功。

17:40:10 卡 0 出现占用 258 MiB 的进程，空闲检查停止在 benchmark 之前。17:40:23 宿主机仍有占用。17:40:30、34、38 三次查询两卡均无进程，17:40:46 容器内再次确认空闲，17:40:47 启动命令。

## DRAM 池创建失败的定位

第二次全方向命令于 17:40:47–17:42:45 执行，返回 1。此时两端已越过验签。主机侧 `run/plog/plog-7957_20261215094122560.log` 在 17:41:32.529595、`plog-7956_20261215094122560.log` 在 17:42:17.660479 分别记录 `package_loader.cpp:508 load package:cann-hybm-compat.tar.gz to device:2/0 success`（分别为卡 2、卡 0）。

| 层次 | 证据和含义 |
| --- | --- |
| 设备驱动 | `debug/device-0/device-7956_20261215094240345.log:37–39`，17:42:40.915497，`UB memory address conversion failed because the UB Decoder configuration is abnormal`。返回 `-22`，`udevid=0`，`mem_id=0`，`offset=0x240000000`，`server_id=0x3ff`。随后 `Smm pa get failed` 返回 `-28`，`Split map failed` 的目标长度为 `0x100000000` |
| 主机驱动 | `debug/plog/plog-7956_20261215094242783.log:9–11`，`svm_smm_remote_map` 返回 14，`svm_register_user_malloc_to_peer` 的大小为 4294967296，设备号 0 |
| HYBM | `all2.log:34–49`，两个 rank 分别在 17:42:42、17:42:44 报 `register host va failed, ret:7`。对应 `hybm_conn_based_segment.cpp:656–660` 的 `MapSlice` 对已映射区域调用 `HalHostRegister(mapped, size, HOST_MEM_MAP_DEV, logicDeviceId_, &dva)` |
| SMEM 和 Python | `AllocLocalMemory` → `smem_bm_entry.cpp:123 AllocDramMem` → `smem_bm_create2` → `benchmark/bm/rank.py` 抛出 `create bm handle failed`。各 rank 需要注册 4 GiB。任意方向都要先通过共享的池初始化 |

这里的数字来自不同层次的返回码，不能直接把 `ret:7` 或 `-28` 翻译成主机内存不足。卡 0 有 Decoder 明确报错，第二轮卡 2 有相同的上层注册错误。对卡 2 的底层原因应按其独立日志判断。

### 排除锁页上限

失败后主机的 MemFree 约 380033900 kB，空闲 2 MiB 大页 8192 个，1 GiB 大页为 0。进程的 `ulimit -l` 默认 65536 KiB，明显小于单个池。17:43:41–17:45:09 仅在第三次测试的 shell 内执行 `ulimit -l unlimited`，原全方向命令追加 `--log 1`，两端仍报同一个注册错误，返回 1。放宽锁页上限未能解决问题，未修改系统级 limits 或大页配置。

### 直接调用 HAL 排查大小和页类型

17:58:03–17:58:26，使用最终版环境，在新的 Python 进程中调用 `libascend_hal.so`。未导入 MemFabric，未运行 BM、配置存储、建链或对端拷贝逻辑。与代码保持相同的 `HOST_MEM_MAP_DEV=3`，逐卡注册进程自己的匿名映射。以下各列为 `halHostRegister` 的返回值。

| 设备 | 2 MiB 默认匿名映射 | 2 MiB 显式大页 | 128 MiB 默认匿名映射 | 128 MiB 显式大页 |
| --- | ---: | ---: | ---: | ---: |
| 0 | 7 | 7 | 7 | 7 |
| 2 | 7 | 7 | 7 | 7 |

所有映射都能建立和写入，8 次注册均失败。`debug/plog/plog-16138_20261215095816472.log` 中出现 8 次 `svm_smm_remote_map` 返回 14，记录的字节数分别为 2097152 和 134217728。`debug/device-0/device-16138_20261215095816092.log` 和 `debug/device-2/device-16138_20261215095824508.log` **各有 4 次**相同的 UB Decoder 地址转换错误，覆盖全部尝试。测试脚本本身退出 0 只表示完成采集。两卡在脱离 PR 后均能复现，单纯减小 DRAM 池、调整页类型或增大锁页上限无法解决当前错误。

<details>
<summary>独立复现场景的完整命令</summary>

进入与上文相同的私有挂载和已安装环境，在独立 shell 内执行。`0x40000` 对应 Linux 的 `MAP_HUGETLB`。默认映射没有显式指定页大小。

```bash
date -Is
for i in 0 2; do
    usage=$(timeout 30 npu-smi info -t proc-mem -i "$i")
    echo "$usage"
    grep -Fq 'No process in device.' <<<"$usage" || { echo "NPU $i is not confirmed idle"; exit 76; }
done
cd "$HOME"
ulimit -l unlimited
timeout -k 20 210 python3 -B - <<'PY'
import os, mmap, ctypes as c
import torch, torch_npu
lib = c.CDLL("libascend_hal.so")
reg, unreg = lib.halHostRegister, lib.halHostUnregisterEx
reg.argtypes = [c.c_void_p, c.c_uint64, c.c_uint32, c.c_uint32, c.POINTER(c.c_void_p)]
unreg.argtypes = [c.c_void_p, c.c_uint32, c.c_uint32]
print("probe pid", os.getpid())
for device in [0, 2]:
    torch.npu.set_device(device)
    torch.npu.synchronize()
    for mb, extra in [(2, 0), (2, 0x40000), (128, 0), (128, 0x40000)]:
        n = mb << 20
        flags = mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS | extra
        with mmap.mmap(-1, n, flags=flags) as mem:
            addr = c.addressof(c.c_char.from_buffer(mem))
            c.memset(addr, 0, n)
            dst = c.c_void_p()
            rc = reg(addr, n, 3, device, c.byref(dst))
            print("device", device, "MiB", mb, "hugetlb", bool(extra), "register", rc)
            if rc == 0:
                result = unreg(addr, device, 3)
                print("unregister", result)
                assert result == 0
PY
date -Is
```

</details>

## 跳过 DRAM 建池后还会失败吗

### 使用 PR 自带用例分离 HBM 路径

在第二次安装的同一写层与虚拟环境中，从源码根目录执行以下命令。先按复现步骤逐卡确认空闲。第一次把多值 `--bm-devices` 放在文件名之前，pytest 参数解析返回 4，未启动设备用例。将路径前置后执行如下。

```bash
timeout -k 20 540 python3 -m pytest -p no:cacheprovider -v -s test/integration/bm/copy_data/test_copy_data_01[01].py test/integration/bm/copy_data_batch/test_copy_data_batch_01[01].py --bm-chip A6 --bm-protocol device_urma --bm-devices 0 2
```

17:45:46–17:49:17，pytest 耗时 210.31 秒，退出码 1。`test_copy_data_010.py::TestCopyData010::test_copy_d2gd` 在准备阶段失败。根据 `test/integration/bm/conftest.py` 的 `_skip_after_failure`，后续 `test_copy_gd2d`、`test_batch_copy_d2gd`、`test_batch_copy_gd2d` 被跳过。没有任何一项进入有效拷贝校验。

1. 两个 rank 的上限均为 HBM 1073741824 字节、DRAM 0 字节。主板 ID 为 35（`0x23`），选择 `UBC_CTP`。读取 `/etc/hccl_rootinfo.json` 和 `/home/tools/hccl/atlas_860_1.json`，匹配物理 ID 4、6，均选到 PEER2NET EID。两端的池内存注册 `HcommMemReg` 都返回成功。本机命中的是 `MAIN_BOARD_ID_SERVER_TYPE1`，没有实际覆盖新增的 `MAIN_BOARD_ID_SERVER_860`（`0x423`）分支。
2. 设备侧的 `hccp_service.bin` 报 `liburma` 查询设备属性失败。可在 `debug/device-0/device-8592_20261215094614908.log` 和 `debug/device-2/device-8593_20261215094602285.log` 搜索 `urma_query_device`。见到 `ioctl cmd=40 errno=1`、读取 `udmac0d1e3/port0/state` 等属性返回 `errno=1`、`RsUbFillInfoByEidList` 失败、`devEidInfoCb is not initialized`。主机侧 `debug/plog/plog-859{2,3}_*.log` 的 `RaGetDevEidInfoNum` 返回 -11，HCCL 记录 128101 与 `hcclRet -> 19`。这些早期错误之后仍有注册成功日志，不能仅据此认定其中一条就是最终超时的唯一原因。
3. 17:46:19 两端已分别调用 `RaSocketListenStart`、`RaSocketBatchConnectAsync`，端口 60001。主机侧 `run/plog/plog-859{2,3}_20261215094548343.log` 的 `channel_process.cc:467` 持续显示 `link_ready[0] socket_ok[0] connecting[1] abnormal[0] total[1]`。17:46:39 起 `hbm.log` 中两个方向均反复出现 `link degrade to IDLE after 10 retries`，截至 17:49:04 仍未就绪。
4. 测试框架默认准备时限 180 秒，到期时报 `BM ready deadline exceeded`、`BrokenBarrierError`。清理阶段两个测试子进程退出码均为 -15，框架确认其退出。屏障异常出现在等待就绪超时前后，没有证据表明数据拷贝已提交。

### 让 mfcli 单独验证远端 HBM

原实现 `BenchmarkParams.dram_size` 无条件保留至少 4 GiB，即使所有目标池都在对端 HBM，仍会先触发一次与目标无关的 DRAM 注册。对照 `_hbm_size`、`bm/rank.py::_create_pool` 及 `bm/pairwise.py::_Case` 后，在 [b6356b33](https://gitcode.com/nbbb24/memfabric_hybrid/commit/b6356b33a8896c3cacdaf13bcf28361c00fe079b) 限定 BM、`device_urma`、所有 `phase.peer_mem == "device"` 时返回 0，并同步 README。H2rD、rD2H 仍会用本地主机缓冲区，跳过的仅是对端可寻址 DRAM 池。

对 `build_params` 直接构造输入并断言容量与 19 档块大小，8 组通过。下表单位为 GiB。这里只验证参数生成，未运行完整的 C++ UT 套件。

| 协议 | 方向和模式 | DRAM | HBM |
| --- | --- | ---: | ---: |
| device_urma | D2rD,rD2D | 0 | 1 |
| device_urma | H2rD,rD2H | 0 | 1 |
| device_urma | D2rH,H2rH,rH2D,rH2H | 4 | 0 |
| device_urma | D2rD,rH2D | 4 | 1 |
| device_urma | all | 4 | 1 |
| device_urma | all，standalone | 4 | 0 |
| device_rdma | D2rD | 4 | 1 |
| host_shm | all | 4 | 0 |

## 最终分支复测

第三次构建和安装使用 [b6356b33](https://gitcode.com/nbbb24/memfabric_hybrid/commit/b6356b33a8896c3cacdaf13bcf28361c00fe079b)。17:50:18 在测试分支上执行 `git switch codex/pr1919-urma`，确认已在目标分支，随后开始构建。17:50:47 生成 run 包，SHA-256 为 `895aad7d48607ee761261466c9f9011545610e9325a3cbb914141d5b78070f39`。17:54:58 完成安装，识别为 A6。17:54:58–17:55:22 执行 kernel 安装及检查，两项扩展成功，签名包的 SHA-256 与第二轮一致。运行日志中 `smem_init` 和 `hybm_init` 都打印本次提交号。

### 全方向

17:55:22–17:57:49，按上文调整后的设备号和计数启动 `all`，退出码 1。17:57:16.569567，卡 0 的 `debug/device-0/device-15886_20261215095715079.log` 再次出现 UB Decoder 错误。17:57:18，`debug/plog/plog-15886_20261215095718365.log` 记录 4 GiB 注册失败。`all4.log` 显示 rank 0 建池失败后，rank 1 在收尾时退出 -15。本轮不把 rank 1 计作独立注册失败。随后进行上文 HAL 对照测试。

### 按对端池类型拆分

以下两段在同一套已安装环境中分开执行，每次启动前重新检查两卡空闲。按远端池分组是为了不让 DRAM 初始化失败掩盖 HBM 路径。每个命令都先完成公共初始化才能开始所选的第一项。

```bash
cd "$HOME"
date -Is
for i in 0 2; do
    usage=$(timeout 30 npu-smi info -t proc-mem -i "$i")
    echo "$usage"
    grep -Fq 'No process in device.' <<<"$usage" || { echo "NPU $i is not confirmed idle"; exit 76; }
done
timeout -k 20 300 mfcli benchmark --device 0,2 --protocol device_urma --direction D2rD,rD2D,H2rD,rD2H --block-size 256B:64M --warmup-count 5 --copy-count 5 --log 1
```

```bash
cd "$HOME"
date -Is
for i in 0 2; do
    usage=$(timeout 30 npu-smi info -t proc-mem -i "$i")
    echo "$usage"
    grep -Fq 'No process in device.' <<<"$usage" || { echo "NPU $i is not confirmed idle"; exit 76; }
done
timeout -k 20 900 mfcli benchmark --device 0,2 --protocol device_urma --direction D2rH,H2rH,rH2D,rH2H --block-size 256B:64M --warmup-count 5 --copy-count 5 --log 1
```

**对端 HBM 组**。17:58:34 启动，`device.log` 实际顺序为 D2rD、H2rD、rD2D、rD2H。17:59:23.787941、17:59:24.211555 两端分别记录 `maxHBMSize: 1073741824, maxDRAMSize: 0`，均完成 HBM 注册。17:59:24.22 发起建链，17:59:44.25 首次双向降级。18:01:04.33，`hcomm_api_wrapper.cpp:431 WaitForChannelsReady` 记录 `HcommChannelGetStatus wait TIMEOUT`，每端有 1 个待就绪对端。底层状态可在 `run/plog/plog-17059_20261215095909178.log`、`plog-17060_20261215095909178.log` 查到。

18:02:44.435 再次超时，两个 rank 分别记录 `status: 1 poll_rounds: 988 timeout_ms: 100100 elapsed_ms: 100100`，随后 `ConnectRank` → `hybm_transport_connect` → `EstConn FAIL` 均返回 -7。两份 plog 分别有 248 和 247 条 `link_ready[0] socket_ok[0] connecting[1]`，均无 `link_ready[1]`。18:03:34 外层 300 秒诊断时限到达，`timeout` 返回 124。框架此前已实际经历两次约 100.1 秒的通道超时。未到达首个块大小的计时或校验。

**核查 EID**。活跃配置和 `/home/tools/hccl/hccl_rootinfo.json` 对物理 ID 4、6 的 EID 记录不同。程序通过 `ROOTINFO_PATH` 读取的是 `/etc/hccl_rootinfo.json`。两端设备侧 `RsUbCtxInit` 分别在 17:59:22、17:59:23 用当前 EID 返回 `init success`，rank 1 连接的对端地址和端口也与 rank 0 监听值相符。保留原配置。设备侧 `RsInitDevEidInfoCb` 仍然有 `RsUbGetDevEidInfoTotal unsuccessful`，枚举异常与指定地址初始化成功同时存在。

**核查端口**。容器内使用驱动工具 `/usr/local/Ascend/driver/tools/hccn_tool -g -dev_info -i 0` 和 `-i 2` 查询，两次命令都返回 0。每张卡列出 16 行 UB 端口，只有 UDie 1 的端口 2、18 为 UP，其余为 DOWN。当前拓扑文件的逻辑端口与该工具物理端口的对应关系未得到确认，不能从 DOWN 数量直接推出故障口。用逻辑标签 0/0 直接查询物理链路会报目标端口无效。该工具虽列出 `-g -ub_connect` 帮助，实机返回 Invalid command，未用它做连通性判定。

**对端 DRAM 组**。18:03:42–18:06:02，退出码 1。只有 rank 0 进入建池。按时间核对 `host.log` 和驱动日志，可分清两类报错。

- 18:05:29.817995，rank 1 首次连接本地配置服务失败（`host.log:47–54`），进入重试。18:05:30.158704，rank 0 才记录 `start store server success`，随即本端连接成功。这次启动时差可以解释首次连接失败。
- 18:05:31.319784，rank 0 记录 `maxHBMSize: 0, maxDRAMSize: 4294967296`。设备侧 `debug/device-0/device-18448_20261215100528269.log:37` 记录相同的 Decoder 异常，目标长度为 `0x100000000`。主机侧 `debug/plog/plog-18448_20261215100531409.log:9` 记录 `svm_smm_remote_map` 返回 14。两侧日志由设备进程号 12516 关联。
- 18:05:31.452767，`host.log:119–133` 的 `MapSlice` 返回注册错误 7，rank 0 退出。rank 1 仍在重试连接配置服务，18:06:01 被父进程终止，退出码 -15。该轮没有 rank 1 独立注册失败的证据。即使消除启动时差，前述两卡独立 HAL 实验仍能复现注册错误。
- 18:06:24，再次用 `npu-smi info -t proc-mem` 查询 0、2，两张卡均返回 `No process in device.`。

## 环境核对及恢复验收条件

- 宿主机只读查询 `npu-smi info -t spod-info -i 0` 和 `-i 2` 均报 Super Pod Size 65535、Super Pod ID 16383、Server Index 65535、Super Pod Type 0。两端 `InitLocalDeviceInfoLocked` 也读到 `server_id=65535`、`superpod id=16383`。在驱动报错中出现的 `server_id=0x3ff` 来自另一个字段，不能据此断言两者相等。[仓库 FAQ §4.1.1](https://gitcode.com/Ascend/memfabric_hybrid/blob/cc6b0cfc1e337b2767f2149c5c5a244fd59e36c7/docs/zh/wiki/FAQ/FAQ.md) 在 FM16 场景列过相似的未配置值。本次为 Atlas 860 拓扑，Super Pod Type 也不同，需要结合实际组网核实。未套用其他机型的配置。
- 宿主机上 `ub-pkg-mem`、`ub-pkg-urma`、`ub-pkg-virt` 服务均为 active (exited)。容器可见 `/dev/uburma` 与 `/dev/ummu/tid`，主机和容器可读取 `/sys/class/ubcore/udmac0d1e3/port0/state`，值为 4。这些检查无法证明设备侧 HCCP 有同样的访问能力，也无法证明 UB 地址映射正确。
- 驱动错误直接给出的检查项是确认灵衢软件包安装和在控制节点用 `gmsysview` 核对 UB Decoder。当前宿主机未找到该命令。需由维护方核对本机所属分区、服务器编号、主机内存地址窗口与控制节点下发状态，并对照物理设备 4、6 的实际 EID、端口与 rootinfo，检查设备侧 HCCP 的属性查询失败和两端连接状态。仅凭这一组日志无法确定两类故障是否同源。
- 远程操作限于 `/home/sxy` 下的测试文件与私有挂载。没有重置卡、改固件或验签策略、重启服务、改系统拓扑、放宽设备权限或修改控制节点。没有通过改成其他协议、忽略错误返回或跳过校验来计入通过。

恢复后先确认两张卡仍然空闲，按复现步骤重新构建和安装。先看小块主机内存能否注册和注销，再检查纯 HBM 建链是否出现 `link_ready[1]` 并通过读写校验，接着验证对端 DRAM 和混合方向。最后跑完整的 `all`，要求两端退出码为 0、八个方向各 19 档完整、每档校验通过，再按方向记录带宽。仅有端点创建成功或内核状态 installed 都不足以判定 PR 通过。
