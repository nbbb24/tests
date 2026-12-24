# A5 上 memfabric_hybrid PR #1949 的 BM 拷贝验证

[GitCode PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · 分支 `refac` · [`a8365f07`](https://gitcode.com/Ascend/memfabric_hybrid/commit/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a) · 2026-12-24 至 12-25（北京时间）

## 结论

**在 1–4 卡上，两种部署的适用方向都通过了拷贝校验。本次环境下独立部署需要调整共享内存配置，退出阶段仍有错误。** 首轮为同机及双组模拟，12 月 25 日补测两台 A5 各一张卡。不能据此判定默认配置、全部设备或完整资源生命周期均已通过。

- **设备引用问题在 master 已存在。** 同参单卡、双卡分别残留 1、2。仅修复当前线程的引用释放后均归零。每端两卡、显式设置 Provider 标志时，原 PR 同进程三轮剩余 1 → 2 → 3，修复后为 0 → 0 → 0。
- **真实跨机原版 PR** 的融合 `mfcli` 152/152、独立 `mfcli` 38/38、独立 Provider G2G 152/152。独立两项均在退出时每端剩 1 个引用。master 模拟 1+1 的 G2G 另有 38 个批量拉取失败，PR 均通过。
- **普通页匿名 memfd 可行。** 同机一个 Provider 和两个 Proxy 的读写 38/38 通过。相同节点标识下第二个 Provider 的 JOIN 被拒绝（-402），不能靠匿名文件解除该限制。普通页与引用修复分别验证，两个实验副本均未合入 PR。

### 首轮同机与双组模拟

| 场景 | 方向数 × 块大小档数 | 通过测点 | mfcli 退出码 | 退出时 HYBM 错误 |
|---|---:|---:|---|---|
| 融合同机对端 | 8 × 19 | 152/152 | 0 | 未见 |
| 融合双组模拟 | 8 × 19 | 152/152 | 两端均为 0 | 未见 |
| 融合本地补测 | 2 × 19 | 38/38 | 0 | 未见 |
| 独立同机 | 2 × 19 | 38/38 | 0 | Provider 剩 4 个引用 |
| 独立双组模拟 | 2 × 19 | 38/38 | 两端均为 0 | 两个 Provider 各剩 2 个引用 |

首轮主测试共 418 个测点，其中 `--direction all` 为 380 个，另有 38 个本地方向测点。独立部署额外用 0–5 卡跑完 38 个同机测点，合计 456 个。单卡和双卡诊断不计入。以上只统计完成的扫描，首次启动、默认大页和含 0 卡建链失败均单独记录在下文。

### 64 MiB 块的发起端平均带宽（GB/s）

| 方向 | 融合同机 | 融合双组 | 独立同机 | 独立双组 |
|---|---:|---:|---:|---:|
| D2rD | 235.256 | 233.384 | — | — |
| D2rH | 45.948 | 46.167 | 34.798 | 42.047 |
| H2rD | 35.555 | 45.697 | — | — |
| H2rH | 33.937 | 45.924 | — | — |
| rD2D | 235.904 | 238.364 | — | — |
| rH2D | 46.287 | 46.305 | 28.433 | 41.547 |
| rD2H | 46.284 | 37.486 | — | — |
| rH2H | 45.214 | 37.898 | — | — |
| LD2LH | 49.666 | — | — | — |
| LH2LD | 49.679 | — | — | — |

“—”表示该部署或拓扑不适用。独立同机由 4 个 Proxy 同时访问 1 个 Provider，双组模拟每轮由 2 个 Proxy 访问对组 Provider。并发度和实际数据路径均有差异，不宜将带宽差值解读为物理跨机的性能增益。

## 环境与执行顺序

- 2026-12-24 23:43（北京时间）开始构建，23:44 首次执行 kernel 安装，23:46 在主机网络容器内再次确认安装。单台 A5，Ascend 950PR，aarch64，`npu-smi` 26.3.0.b060，CANN 9.3.0.P253，GCC 12.3.1，Python 3.12.13，torch 2.13.0+cpu，torch-npu 2.13.0.post1。
- `npu-smi info` 只列出 0–6，`info -m` 对应芯片物理 ID 1–7。下文卡号均按前者。7 张卡初查无进程，健康状态均为 Warning，有电源传感器数据转换告警，SIO 收发错误计数均为 0。每轮启动前复查进程、利用率和显存占用。卡号 6 未纳入偶数配对，未见卡号 7。链路可用性另用 UB 探测验证。
- 采用 CMake、RELEASE、NPU、Python ON、旧 C++ ABI。在独立工作目录中切到 PR 源分支，未改 PR 源码。只读容器内使用独立 venv、SDK 和 CANN 写层。安装包 SHA-256 为 `b9b635c42388ab315203de19b9f75c76d1df0476f173d91a82f3809cca897279`。SDK 的 `version.info` 中 CommitId 与 PR 一致。安装器提示镜像预装的 vllm-ascend 和 memcache-hybrid 对旧版本有依赖，首轮仅运行新环境内的 mfcli，未验证这些上层应用。

以下为关键命令。假定 PR 对象已导入，`W` 是独立工作目录，容器已提供 NPU 设备、驱动和 CANN，运行阶段使用主机网络、36 GiB 私有共享内存及容器内独立的 CANN 写层。

```bash
git switch -c refac a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a
git rev-parse HEAD
export ASCEND_HOME_PATH=/usr/local/Ascend/cann
MF_BUILD_JOBS=32 bash script/build_and_pack_run.sh
python3 -m venv --system-site-packages "$W/venv"
export PATH="$W/venv/bin:$PATH"
bash output/memfabric_hybrid-1.6.0_linux_aarch64.run --install --install-path="$W/sdk"
cat "$W/sdk/memfabric_hybrid/latest/version.info"
export LD_LIBRARY_PATH="$W/sdk/memfabric_hybrid/latest/aarch64-linux/lib64:$ASCEND_HOME_PATH/lib64:$LD_LIBRARY_PATH"
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=2
mfcli kernel install --soc-version A5
mfcli kernel info
```

确认 AICPU、AccOffload、Extend 均已安装后才执行 benchmark。切换运行容器网络后，沿用同一构建和安装产物，再次执行 kernel 安装与检查。

## 测试范围和复现

在 `mfcli benchmark bm` 中，`D` 表示设备 HBM，`H` 表示主机 DRAM，`r` 指对端池，`L` 指当前 rank。按该提交的 `benchmark/common/params.py:45–61,149–168`，融合部署的 `all` 覆盖 4 写、4 读，另用 `local` 补测两个本地方向。独立部署只开放 Proxy 与 Provider DRAM 间的 `D2rH` 和 `rH2D`，其余方向不适用。

| 场景 | NPU 和 rank 分配 | 数据流 |
|---|---|---|
| 融合同机 | 1–4 卡，单组，4 个工作 rank | 0 ↔ 2、1 ↔ 3，前半组发起写，后半组发起读 |
| 融合双组 | 1、2 卡为组 0，3、4 卡为组 1，两个独立启动命令 | 配对同上，组 0 输出全局矩阵，组 1 发起 4 个读方向 |
| 融合本地 | 1–4 卡，同一 rank 内 | 每张卡访问自己的池，两个方向均由 4 个 rank 发起 |
| 独立同机 | 1–4 卡，另测 0–5 卡 | 所有 Proxy 访问本组 Provider 0 |
| 独立双组 | 每组 1 个 Provider 和 2 个 Proxy | 两组轮流发起，rank 1、2 访问 Provider 3，rank 4、5 访问 Provider 0，两个方向均测两轮 |

两组共享回环地址上的 store 和同步端口。融合部署用 `--group` 将发起端和对端分开，两组仍在同一物理主机。独立部署另设置 `TEST_MF_STANDALONE_NODE_GROUP`，使 `smem_bm.cpp:431–467` 和 `smem_hybm_helper.h:47` 为两组生成不同节点标识，影响 `hybm_conn_based_segment.cpp` 中的同机共享内存判定。两组日志分别确认 rank 0–2 和 3–5 的组号。四卡和六卡同机的 10 份 Proxy 跟踪均出现 `TP_HYBM_HOST_SHM_COPY`，双组的 4 份 Proxy 跟踪均出现 `TP_HYBM_URMA_REMOTE_IO_WRITE` 和 `TP_HYBM_URMA_REMOTE_IO_READ`。建链期间有重试，随后两端正常完成。该模拟能覆盖组间配对及独立部署的远端访问分支，不能验证两台服务器的物理网络、跨主机带宽或故障恢复。

以下按场景排列。每轮先用 `npu-smi info` 复查空闲，确认端口及其后一端口可用。以下命令在同一 SDK 环境中分轮执行，双组命令需同时启动。设备号按可见列表重新编号。每轮使用独立结果名。实际运行还为每条 mfcli 命令加了 `timeout -k 15 900`。

```bash
bench() {
  local mode=$1 direction=$2 port=$3
  shift 3
  mfcli benchmark bm --protocol device_urma --deployment-mode "$mode" \
    --direction "$direction" --block-size 256B:64M --warmup-count 5 --copy-count 5 \
    --ip "tcp://127.0.0.1:$port" "$@"
}

export ASCEND_RT_VISIBLE_DEVICES=1,2,3,4
bench in_process all 41942 --device 0-3 --result f2.json
bench in_process local 41948 --device 0-3 --result fl.json
MF_HOST_SHM_USE_MEMFD=0 bench standalone all 41940 --device 0-3 --result s3.json
ASCEND_RT_VISIBLE_DEVICES=0,1,2,3,4,5 MF_HOST_SHM_USE_MEMFD=0 \
  bench standalone all 41940 --device 0-5 --result s2.json

(
  export MF_QP_READY_CHECK_TIMEOUT_BASE=25
  ASCEND_RT_VISIBLE_DEVICES=1,2 bench in_process all 41946 --device 0-1 --group 0 --result fx.json &
  a=$!
  ASCEND_RT_VISIBLE_DEVICES=3,4 bench in_process all 41946 --device 0-1 --group 1 &
  b=$!
  ra=0; rb=0; wait "$a" || ra=$?; wait "$b" || rb=$?
  test "$ra" = 0 && test "$rb" = 0
)
(
  export MF_HOST_SHM_USE_MEMFD=0
  ASCEND_RT_VISIBLE_DEVICES=1,2 TEST_MF_STANDALONE_NODE_GROUP=0 \
    bench standalone all 41944 --log 2 --device 0-1 --group 0 --result sx.json &
  a=$!
  ASCEND_RT_VISIBLE_DEVICES=3,4 TEST_MF_STANDALONE_NODE_GROUP=1 \
    bench standalone all 41944 --log 2 --device 0-1 --group 1 &
  b=$!
  ra=0; rb=0; wait "$a" || ra=$?; wait "$b" || rb=$?
  test "$ra" = 0 && test "$rb" = 0
)
```

- 每个方向按 2 倍步进取 19 档，自动批次每次传 128 MiB，256 B 对应 524288 块，64 MiB 对应 2 块。每档预热 5 次、正式拷贝 5 次。融合双组额外设置了建链等待参数，独立双组打开 WARN 和 TRACE 日志。
- `benchmark/common/pairwise.py:47–86` 在计时后逐项校验，`benchmark/bm/pairwise.py:109–130` 在预热后覆盖目标或接收区，写方向还会回读比对，字节不一致即抛错。带宽仅统计正式拷贝，按 `benchmark/common/output.py:110–121` 对发起端求算术平均，单位为十进制 GB/s。表中每个测点代表一个方向和块大小的组合，不能当作整机总吞吐。单次扫描用于功能验证，未做多次重复或性能回归判定。

## 问题定位与对照

### 1. 初次设备初始化失败

隔离网络容器中存在 `/dev/uburma` 设备节点，但 `urma_admin show` 没有设备条目。23:45:39 的 plog 先报 `urma_get_device_by_eid: urma get device list failed`，继而 `hdc_urma_init` 获取 UB 设备失败（ret=14，num=0），UB 上下文创建失败，最终出现 `TsdOpen failed` 和 `SetDevice 507033`。切到主机网络后可见 26 条 ACTIVE EID 记录，设备初始化通过。只读镜像下的 snapshot 目录报错 errno=30 在后续成功初始化时仍存在，不能据此解释此次失败。

### 2. 独立部署默认大页路径失败

主机网络下，23:47:02 首个错误为 `TryMapMemfd: cannot map memfd memfabric_hybrid_provider_0 size=4294967296 hugepage=1 errno=12`。随后 Provider rank 0 创建 BM handle 失败，其余 rank 报 peer failed，尚未执行拷贝。

- `/proc/meminfo` 中 Hugepagesize 为 2048 KiB，HugePages_Total、HugePages_Free 和大页超配上限均为 0。每个 Provider 最少申请 4 GiB，按此页大小需 2048 页，双 Provider 共需 4096 页。缩小块大小不会降低 4 GiB 下限。
- `src/hybm/csrc/mm/hybm_conn_based_segment.cpp:1359–1370` 默认选择大页 memfd，映射失败直接返回。`src/hybm/csrc/common/hybm_host_shm_util.cpp:238–253` 在 mmap 失败处打印 errno。这里没有自动重试普通页。
- 同一安装包和同一组卡仅在独立部署进程中设置 `MF_HOST_SHM_USE_MEMFD=0`，在无预留大页的环境走容器私有 `/dev/shm`。复测观察到约 4.1 GiB 共享内存占用并进入拷贝。未更改宿主机大页设置。若要求默认方式通过，需在具备足够大页的环境重测。

### 3. 融合部署六卡建链超时（0–5 卡）

23:48:57 起 rank 0 在 60001 端口监听，rank 1 向其发起连接。HCCL 日志持续为 `link_ready[0] socket_ok[0] connecting[1]`。23:50:37–38，`hcomm_api_wrapper.cpp:431 WaitForChannelsReady` 报超时（100100 ms）。rank 0 等待 1，rank 1–5 均等待 0，随后 `ConnectRank` 返回 -7。记录错误后终止了仍在等待的本轮命令。

在 HCOMM 日志对应的 EID 上用 `hccn_tool -t -ub_ping -i <逻辑卡号> -src_eid <源> -dst_eid <目的> -cnt 3 -interval 200` 逐对探测。下表为每个有向卡对收到的包数，每对发 3 包。

| 源卡 ↓ / 目的卡 → | 0 | 1 | 2 | 3 | 4 | 5 |
|---|---:|---:|---:|---:|---:|---:|
| 0 | — | 0 | 0 | 0 | 0 | 0 |
| 1 | 0 | — | 3 | 3 | 3 | 3 |
| 2 | 0 | 3 | — | 3 | 3 | 3 |
| 3 | 0 | 3 | 3 | — | 3 | 3 |
| 4 | 0 | 3 | 3 | 3 | — | 3 |
| 5 | 0 | 3 | 3 | 3 | 3 | — |

涉及 0 卡的 10 条有向路径合计 0/30，其余路径 60/60。`hccn_tool -g -dev_info -i 0` 显示 UDie 0 的 1–8 号 UB 光口均 DOWN。可定位到 0 卡所选 UB 平面与其他卡不通，无法仅凭这些记录判断光模块、布线或交换侧的具体故障。移除 0 卡并选用 1–4 卡后，同一包和同一测试参数的同机建链成功。建议恢复该平面的双向可达性后再跑含 0 卡的融合测试。未更改设备或网络配置。

### 4. 独立部署 Provider 退出时设备引用未归零

所有拷贝结束后出现 `hybm uninit finished with outstanding device refs`。双组的组 0 在 23:57:56.883365 打印 `aclrtResetDevice deviceId: 0 ... remain: 1`，14 微秒后打印进程总剩余引用数 2。该 ERROR 出现在 Provider 清理阶段，独立于数据校验。仅检查退出码无法暴露此问题。

| 对照 | 每个 Provider 的可见卡数 | 每个 Provider 退出时的剩余引用 |
|---|---:|---:|
| 同机六卡 | 6 | 6 |
| 同机四卡 | 4 | 4 |
| 双组模拟 | 2 | 2、2 |
| 双卡诊断，1 MiB | 2 | 2 |
| 单卡诊断，1 MiB | 1 | 1 |

**根因是 Provider 初始化取得的设备引用与反初始化归还的引用数量不匹配。** 诊断复用同一安装包、普通页、两个方向和 5 次预热及拷贝，改用 `--block-size 1M --log 0` 和 `ASCEND_GLOBAL_LOG_LEVEL=1`。双卡设置可见卡 1、2 和 `--device 0-1`，单卡设置可见卡 1 和 `--device 0`。设备日志的 deviceId 为进程内编号。

将 Provider 主线程的 ASCENDCL 成功日志和 HYBM 归还记录按线程号对齐，得到以下序列。两个诊断命令都返回 0，均通过两个方向的拷贝校验。

| 对照 | 主线程成功调用 aclrtSetDevice 的设备序列 | HYBM 退出前 ResetDevice | 检查时未归还 |
|---|---|---|---|
| 单卡 | 0、0 | 00:05:45 归还设备 0 一次，remain=1 | 1 |
| 双卡 | 0、0、1 | 00:05:21 归还设备 0 一次，remain=1 | 2 |

双卡主线程在 00:05:06.195940 记录 `hybm_init_hbm_gva` 选中设备 0，00:05:07.685465 和 00:05:07.690103 两次设置设备 0 成功，00:05:09.505059 设置设备 1 成功。传输层已打印 `CloseDevice success`，但这些关闭动作未将 HYBM 的引用计数归零。对应源码路径如下。

1. `benchmark/bm/rank.py:102–127` 先以 Provider 的设备索引 0 调用 `bm.initialize`，初始化配置未显式传入 Provider 标志，随后才用 `create2` 指定独立部署。`smem_bm.cpp:106–123,162–163` 在有 store URL 时先初始化 HYBM，只有 Provider 标志会请求跳过单设备初始化。`driver/hybm_gva.cpp:69–84` 走常规路径时设置设备 0。
2. `mm/hybm_mem_segment.cpp:183,395–406` 初始化内存段时还会强制设置设备。`multi_device_transport_manager.cpp:142–181` 遍历可见卡，`device_urma_transport_manager.cpp:866` 在独立部署中设置对应设备。`ascend_api_impl.cpp:230–257` 对实际成功的 SetDevice 逐次增加线程和进程引用计数，非强制且当前设备相同时直接返回。
3. `MultiDeviceTransportManager::CloseDevice` 切换上下文关闭各卡资源，`DeviceUrmaTransportManager::CloseDevice` 没有逐卡配对 ResetDevice。`hybm_entry.cpp:137–146` 仅对 `initedDeviceId` 归还一次引用，随后检查进程计数，记录 ERROR 并清理库。该函数返回 void，`benchmark/bm/pairwise.py:178–188` 仍能发布成功结果。线程局部引用表的析构晚于这次检查，不能保证此处已清零。

建议按线程和设备记录本次实际取得的引用，在关闭关联资源后、卸载运行库前配对释放。回归时在同一进程重复初始化、建池和销毁，检查引用回到初值，并核实调用方已有的设备上下文不受影响。首轮未修改代码，后续独立副本的建销实验见第 5 节。12 月 25 日 00:06 停止并移除测试容器后，`npu-smi info` 显示 0–6 卡利用率均为 0，均无运行进程。

### 5. master 对照与设备引用修复（12 月 25 日）

**#1949 之前已经能复现。** 拉取上游后，`master` 为 [207e0749](https://gitcode.com/Ascend/memfabric_hybrid/commit/207e07494fe56e4f14f14d0da431177d4f608d11)，也是与 PR 的共同基点。`git rev-list --left-right --count 207e0749...a8365f07` 为 `0 26`。对比这两个提交，`hybm_entry.cpp`、`ascend_api_impl.cpp`、`hybm_mem_segment.cpp` 和 `hybm_gva.cpp` 无差异。进一步对 master 的 `hybm_entry.cpp:140` 执行 `git blame`，并核对 [3d6bc7e2 的差异](https://gitcode.com/Ascend/memfabric_hybrid/commit/3d6bc7e2c0f308a92c4be0f6adc5f54b06b1026f)。12 月 21 日这次改动将 `ResetOwnedDevices()` 替换为 `ResetDevice(initedDeviceId)`，并将逐卡归还移到线程局部对象析构。退出检查在析构之前执行。该提交是现有单次归还逻辑的源码来源，未对它及其父提交逐一做实机二分。

在同一台 A5、相同 CANN 和容器镜像中，分别切换到 master、PR，两个实验副本也分别从 PR 的原始提交切出。每个版本在独立目录按上文顺序构建、安装 run 包、执行 `mfcli kernel install --soc-version A5` 和 `mfcli kernel info`，再做硬件测试。实验副本只改各自要验证的逻辑，未提交产品代码。master 首次运行容器缺少 UMMU 设备映射，plog 在 SetDevice 507033 前报映射检查及 token 分配失败。补齐容器内的 `/dev/ummu/tid`、`/dev/iommu` 映射后重新安装检查 kernel，以下对照均已进入拷贝。

| 代码 | 同机独立部署，1 MiB | Provider 主线程成功 SetDevice | 成功 ResetDevice（按设备计） | 退出检查剩余 |
|---|---|---|---|---:|
| master | 单卡，2/2 | 0、0 | 0 × 1 | 1 |
| PR | 单卡，2/2 | 0、0 | 0 × 1 | 1 |
| master | 双卡，2/2 | 0、0、1 | 0 × 1 | 2 |
| PR | 双卡，2/2 | 0、0、1 | 0 × 1 | 2 |
| PR 仅修引用 | 单卡，2/2 | 0、0 | 0 × 2 | 0 |
| PR 仅修引用 | 双卡，2/2 | 0、0、1 | 0 × 2、1 × 1 | 0 |

master 的双卡、单卡在 00:35:44 和 00:36:06 分别报剩余 2、1。master 在 `urma_provider_control_server.cpp:51–54` 遍历卡，经 `urma_provider_device.cpp:38–41` 进入 `device_urma_transport_manager.cpp:827–839`。PR 改用 `MultiDeviceTransportManager` 遍历，各卡仍会按需 SetDevice。两版最终都只 Reset 初始化设备一次。

**只改角色标志不够。** 两版直接调用 BM 时，在 Provider 的 `bm.initialize` 前设置 `cfg.flags |= 1 << 12`（`SMEM_BM_FLAG_PROVIDER`），可跳过单设备 GVA 初始化。每个 Provider 可见一张卡时，退出剩余从 1 降到 0，两张卡时从 2 降到 1。建议给 benchmark 显式传递 Provider 标志，并用具名常量。多卡仍需修生命周期。

**仅修改设备引用释放的实验。** 在 `codex/diag-refs` 保留原来的角色配置和共享内存逻辑，设置 `MF_HOST_SHM_USE_MEMFD=0`。将 Ascend 的 `DeviceRefLedger` 析构逻辑提取为可重复调用的 `Release()`，由析构及 `ReleaseCurrentThreadDeviceRefs()` 共用。在最后一次 `hybm_uninit` 中，先释放通知、缓冲和流，再用这个接口替换单次 `ResetDevice(initedDeviceId)`，然后检查进程总计数并卸载库。释放范围限定为本库在当前线程实际取得且尚未归还的引用，不按卡数盲目 Reset，也不直接清零总数。

```diff
     HybmStreamManager::ExplicitDestroyAllThreadHybmStream();
-    VendorApi::Api()->ResetDevice(initedDeviceId);
+    VendorApi::Api()->ReleaseCurrentThreadDeviceRefs();
     auto outstanding = VendorApi::Api()->OutstandingDeviceRefs();
```

每个 Provider 保持原进程，连续三轮 BM 初始化、创建、入组、1 MiB G2G、退组、销毁及反初始化。每轮 8 个组合各执行 1 次。下列每种配置均为两端一致，每轮 8/8。表内 0 由归还成功日志、每卡剩余及非零检查共同核对。第一次带标志的修复版 2+2 探针因同步端口处于 TIME_WAIT 未启动，另选端口后完整重跑。

| 每个 Provider 的配置 | PR 原版三轮剩余 | 仅修引用三轮剩余 |
|---|---|---|
| 单卡，默认 | 1 → 1 → 1 | 0 → 0 → 0 |
| 单卡，设 Provider 标志 | 0 → 0 → 0 | 未测 |
| 双卡，默认 | 未做三轮 | 0 → 0 → 0 |
| 双卡，设 Provider 标志 | **1 → 2 → 3** | **0 → 0 → 0** |

- 单、双卡 `mfcli` 退出均为 0。双卡 01:02:15.833 连续两次归还设备 0，依次剩 1、0，01:02:26.418 归还设备 1 后剩 0。最后一次调用耗时约 10.6 秒，期间有运行时 `GetTaskInfo: taskId is invalid` 告警。此次验证不承诺退出时延。融合部署双卡补测 1 MiB 的 8 个方向全部通过。
- aarch64 DEBUG 定向 UT 通过 20/20，包括新增的重复绑定与多设备归还、保留调用方已有绑定、二次初始化失败不影响首次引用。隔离环境无法拉取 HCOM 依赖，关闭 HCOM/RDMA 后另有 `compose_transport_manager_test.cpp` 的 `COMPOSE_HOST_RDMA` 编译错误，故仅在独立 UT 副本编译 `hybm_thread_device_test.cpp` 的两组测试，未完成全量 UT。
- 已证明特定多卡配置中，同进程计数会累积。进程退出后的永久泄漏没有证据。正式修复仍应保证其他持有引用的线程在卸载前自行释放，并单独核查初始化失败回滚。现有账本在 Reset 失败时也会扣减计数，回归必须同时检查实际调用结果，不能只看总数。

### 6. Provider 之间的 Host G2G

`mfcli benchmark bm --direction all` 没有独立部署 Provider ↔ Provider 这一项。另起两个 Python BM 进程，使用同一 TCP store，各自注册为 Provider，无 Proxy。以下 1+1 代表两端各独占一张卡，2+2 代表各两张卡。模拟两组时分别设置 `TEST_MF_STANDALONE_NODE_GROUP=0/1`，真实跨机时取消这个变量。

| 版本与拓扑 | 单次推送 | 单次拉取 | 批量推送 | 批量拉取 | 合计通过 | 每端退出剩余引用 |
|---|---:|---:|---:|---:|---:|---:|
| master，模拟 1+1 | 38 | 38 | 38 | 0 | 114/152 | 1 |
| PR，模拟 1+1 | 38 | 38 | 38 | 38 | 152/152 | 1 |
| PR，模拟 2+2 | 38 | 38 | 38 | 38 | 152/152 | 2 |
| PR，真实跨机 1+1 | 38 | 38 | 38 | 38 | 152/152 | 1 |
| 仅改普通页 memfd，模拟 1+1 | 38 | 38 | 38 | 38 | 152/152 | 1 |
| 仅修引用，模拟 2+2 | 38 | 38 | 38 | 38 | 152/152 | 0 |

每种操作都测 0 → 1、1 → 0，源端发起为推送，目的端发起为拉取。每个方向 256 B 到 64 MiB 共 19 档。批量使用两个相互独立的区间，起点为 1 MiB、97 MiB。每档预热 5 次、正式 5 次，两阶段分别写入新随机源数据和按位取反的目标数据，前后各放 64 字节哨兵。阶段结束同步后，两端逐字节检查源、目标和哨兵。任一调用返回错误即判该点失败。两端共同完成一个测点，只计一次。PR 模拟 2+2 时 rank 0 有一条 32 KiB 批量推送记录与 DEBUG 行交错，按对端完整明细和两端 `TOTAL 152 0` 复核。此表记录功能校验，未测 G2G 带宽。

复现时各端先 `mf.initialize()`，在 `bm.BmConfig` 中设 `rank_id`、`auto_ranking=False`、`start_store=(rank == 0)`，以 `bm.initialize(url, 2, 0, cfg)` 初始化。下列为关键调用，两个 rank 都创建和加入，拷贝只由当轮发起端调用，`src`、`dst` 为 rank 编号。退出时按 rank 1、0 顺序 leave，随后 destroy、uninitialize。

```python
h = bm.create2(id=0, local_dram_size=4 << 30, max_dram_size=4 << 30,
               local_hbm_size=0, max_hbm_size=0, data_op_type=bm.BmDataOpType.DEVICE_URMA,
               enable_56bits_gva=True, flags=0, deployment_mode=bm.BmDeploymentMode.STANDALONE)
h.join()
g = [h.peer_rank_ptr(i, bm.BmMemType.HOST) for i in range(2)]
local_va = h.gva_to_va(g[rank], bm.BmMemType.LOCAL_HOST)
s = [g[src] + off for off in (1 << 20, 97 << 20)]
d = [g[dst] + off for off in (1 << 20, 97 << 20)]
if batch:
    rc = h.copy_data_batch(s, d, [n, n], 2, bm.BmCopyType.G2G, 0)
else:
    rc = h.copy_data(s[0], d[0], n, bm.BmCopyType.G2G, 0)
```

**master 的 38 个失败全部是批量拉取。** 首次失败在 00:37:42.980468，256 B，`BatchDataCopy` 报 `invalid URMA provider copy range`，返回 -2。master 的 `urma_provider_control_server.cpp:492–507` 对单次拷贝接受源或目的在本端，但 `:534–538` 的批量校验只接受本地源写远端。拉取在发起传输前就被拒绝。PR 的 `hybm_data_op_device_urma.cpp:364–392,708–759` 和 `multi_device_transport_manager.cpp:771–813` 支持两个方向。日志包含 `role=provider`、`CopyGH2GH` 和批量 `localGroups=0, remoteGroups=1`。

**两个模拟节点共用同一张物理卡另测失败。** 1 MiB 的 8 个组合全部失败，两端 JOIN 后首个故障为 00:45:04 的 `NOTIFY_WAIT` 任务超时（60 秒）。`SynchronizePreSubmittedNotifiesLocked` 记录 `waitRet=0, syncRet=107020`，随后注册内存失败。改成两端各一张卡可通过。已定位到通知同步环节，现有证据不足以判断共卡时超时的底层原因。这一项不与单 Provider 单卡、两卡模拟或物理跨机混算。

### 7. 能否改用匿名文件

**可以用普通页匿名 memfd。它能解决这里的大页分配和命名文件锁冲突，但同一节点的第二个 Provider 仍无法入组。** 这里要在独立进程之间共享内存，采用带文件描述符的 `memfd_create` 加共享映射，保留原有 Proxy 获取 fd 的机制。

| 同机两进程，未覆盖节点标识 | 首个阻断点 | 结果 |
|---|---|---|
| 原版 PR，默认大页 memfd | 4 GiB 映射返回 ENOMEM（12） | 未建成池 |
| master 和 PR，禁用 memfd，普通页命名文件 | 已有共享池锁定失败，errno=11 | 未进入拷贝 |
| PR 仅改普通页 memfd | 两份池均建成，第二个 Provider 被 TCP store 拒绝，返回 -402 | 未进入拷贝 |

1. 两台机器预留大页数均为 0。在单机用同一名字单独创建两个普通页 memfd，4 GiB 共享映射得到不同 inode，首尾写入后读回互不影响。该探针只触及首尾，实际数据通路另测。master 的 `hybm_conn_based_provider.cpp:790–828` 使用 `MFD_HUGETLB`。PR 虽已有 `CreateNormalMemfd`，但 `MapProviderShm` 默认要求大页，`MF_HYBM_ENABLE_4K_PAGE` 不会改变这里的选择。
2. 在 `codex/diag-anon` 仅把 `hybm_conn_based_segment.cpp` 的 Provider 调用改成 `HostShmPool::TryMapMemfd(name, localVirtualBase_, options_.size, interleave, false)`，并让 `useHugetlbfs_ = false`，保持 `MF_HOST_SHM_USE_MEMFD=1`。同节点 00:48:23.518539 报 `same node provider conflict, rank=1 rejected, existing provider rank=0`。两版 `smem_group_manager_server.cpp:185–203` 的 `HasSameNodeProvider` 按 nodeKey 检查唯一性，PR 在 `smem_tcp_config_store_server.cpp:1966` 的 JOIN 路径拒绝第二个 Provider。更换名字或匿名化都不会改变该检查。
3. 两个模拟节点各用一张卡时，进程映射显示两份独立的 `rw-s /memfd:memfabric_hybrid_provider_… (deleted)`，Host G2G 152/152。同机采用一个 Provider 和两个 Proxy，1 MiB 读写 2/2。两个 Proxy 的 `MapLocalProviderShmInternal` 均映射 `/proc/275/fd/189`（inode 89122）。全量重跑时三个进程的 `/proc/<pid>/maps` 指向同一个 4 GiB `/memfd:memfabric_hybrid_provider_0 (deleted)`，设备号 00:01，inode 68708。全量扫描中，`D2rH`、`rH2D` 共 38/38 通过，64 MiB 分别为 35.631、28.624 GB/s。退出码为 0，Provider 仍剩 2 个引用。两轮高日志量诊断中途停止，未计入结果。完整扫描用 `ASCEND_GLOBAL_LOG_LEVEL=3` 和 `--log 2`，可见卡为 1、2，`--device 0-1`，预热和拷贝次数与首轮一致。`aproxy3.json` 的 SHA-256 为 `0beb4629578255058dae21eed7ee72e4fabc9d42fde836e0d77a58d77c3e67fc`。
4. 建议将普通页 memfd 作为明确可选策略，或在允许降级且大页不足时回退，同时准确记录实际页类型。若要支持同一节点多个 Provider，还需定义 Proxy 到 Provider 的选择和路由规则。此次未关闭入组检查，也未更改主机大页配置。

### 8. 两台 A5 实机各一张卡

PR 原版分别在两台主机切换到相同提交并按规定顺序构建安装。第二台主机最初有其他任务，待卡空闲并复核后才运行 kernel 和实验。组 0 用主机 A 的 3 卡，组 1 用主机 B 的 1 卡，两个容器内都只向测试进程暴露一张逻辑设备 0。单卡映射容器内照搬宿主机编号，首次导致可见设备下标越界，修正设备可见范围后重测。两端通过主机网络使用相同的 TCP 地址，不设模拟节点标识。

| 原版测试 | 全局 rank | 校验通过 | 两端退出码 | 退出检查 |
|---|---:|---:|---|---|
| 融合 `mfcli` | 2 | 152/152 | 0、0 | 未见引用错误 |
| 独立 `mfcli` | 4 | 38/38 | 0、0 | 每个 Provider 剩 1 |
| 独立 Provider G2G | 2 | 152/152 | 0、0 | 每个 Provider 剩 1 |

两台机器各自设置 `GROUP` 为 0、1，`STORE_HOST` 指向组 0 的可达地址。分别执行两轮，`MODE=standalone` 时用 42203，`MODE=in_process` 时用 42207。两端同时启动，组 0 保存全局矩阵。

```bash
unset TEST_MF_STANDALONE_NODE_GROUP
export MF_HOST_SHM_USE_MEMFD=0 MF_QP_READY_CHECK_TIMEOUT_BASE=25
result=()
if [ "$GROUP" = 0 ]; then result=(--result "$MODE.json"); fi
mfcli benchmark bm --protocol device_urma --deployment-mode "$MODE" \
  --device 0 --group "$GROUP" --ip "tcp://$STORE_HOST:$PORT" \
  --direction all --block-size 256B:64M --warmup-count 5 --copy-count 5 --log 2 "${result[@]}"
```

组 0 与组 1 的 G2G 明细各有 152 条，排序后 SHA-256 相同（`c93b349fe23ebca08ad7ed7809efe602c2b5566a16c4c81180cedda418844d2f`），两端均记录 `TOTAL 152 0` 和 `CLEANED`。跨机完成后已停止两端的测试容器。01:11:51 最后的同机匿名文件容器也已停止，`npu-smi info` 复查未见测试进程。以上跨机测试仅验证两台机器所选卡之间的连接，未覆盖全部卡对、真实跨机 master 或两个实验副本的真实跨机运行。

### 补测版本记录

| 版本 | run 包 SHA-256 |
|---|---|
| PR，跨机组 1 独立构建 | `7059b2ad71735ad743c2b78cb1e81164181c3085b9244948aa468cb7e9d7f739` |
| master，207e0749 | `ab4699754b93924e41f209543935a1eab8298b885b9fe006c63f66fd32ee2ac1` |
| PR 仅改普通页 memfd | `2f031294ed569473cb001aef396bea6e8be260f376d9fe98e732b66605691530` |
| PR 仅改引用释放 | `ba27753118b29ea103c587c3fea100430ce206b31e4b30537953ab10308cb6de` |

## 完整带宽矩阵（GB/s）

### 融合部署 · 同机对端（1–4 卡）

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 256 B | 0.275 | 0.273 | 0.276 | 0.274 | 0.287 | 0.285 | 0.287 | 0.285 |
| 512 B | 0.544 | 0.542 | 0.545 | 0.540 | 0.576 | 0.571 | 0.577 | 0.570 |
| 1 KiB | 1.092 | 1.069 | 1.086 | 1.087 | 1.147 | 1.142 | 1.153 | 1.141 |
| 2 KiB | 2.201 | 2.190 | 2.206 | 2.189 | 2.305 | 2.261 | 2.271 | 2.244 |
| 4 KiB | 4.389 | 4.376 | 4.392 | 4.359 | 4.579 | 4.561 | 4.544 | 4.547 |
| 8 KiB | 8.759 | 8.724 | 8.733 | 8.652 | 9.148 | 9.063 | 9.075 | 9.037 |
| 16 KiB | 17.240 | 17.133 | 17.094 | 16.960 | 18.156 | 17.865 | 17.794 | 17.744 |
| 32 KiB | 34.073 | 33.401 | 27.566 | 26.500 | 35.969 | 33.617 | 33.161 | 32.321 |
| 64 KiB | 65.682 | 38.249 | 30.812 | 29.308 | 68.487 | 38.425 | 38.117 | 37.420 |
| 128 KiB | 120.143 | 41.257 | 32.240 | 31.819 | 125.394 | 41.443 | 41.411 | 40.450 |
| 256 KiB | 167.905 | 42.774 | 33.417 | 32.446 | 174.826 | 43.124 | 43.087 | 42.621 |
| 512 KiB | 187.194 | 43.758 | 34.600 | 33.147 | 189.611 | 43.984 | 43.988 | 43.044 |
| 1 MiB | 193.302 | 44.216 | 34.884 | 33.156 | 196.899 | 44.415 | 44.401 | 43.479 |
| 2 MiB | 212.000 | 45.088 | 35.389 | 33.632 | 215.876 | 45.394 | 45.366 | 44.248 |
| 4 MiB | 219.244 | 45.532 | 35.250 | 34.016 | 230.945 | 45.783 | 45.702 | 44.716 |
| 8 MiB | 227.980 | 45.883 | 35.553 | 34.102 | 235.451 | 46.077 | 46.015 | 45.210 |
| 16 MiB | 229.054 | 45.899 | 35.192 | 34.130 | 238.969 | 46.129 | 46.017 | 45.018 |
| 32 MiB | 227.428 | 45.739 | 35.623 | 34.234 | 238.173 | 46.159 | 46.193 | 45.091 |
| 64 MiB | 235.256 | 45.948 | 35.555 | 33.937 | 235.904 | 46.287 | 46.284 | 45.214 |

### 融合部署 · 双组模拟（1、2 卡和 3、4 卡）

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 256 B | 0.277 | 0.275 | 0.277 | 0.274 | 0.287 | 0.285 | 0.286 | 0.285 |
| 512 B | 0.564 | 0.550 | 0.553 | 0.559 | 0.576 | 0.573 | 0.576 | 0.572 |
| 1 KiB | 1.107 | 1.097 | 1.106 | 1.097 | 1.162 | 1.146 | 1.152 | 1.143 |
| 2 KiB | 2.199 | 2.185 | 2.201 | 2.195 | 2.287 | 2.283 | 2.290 | 2.274 |
| 4 KiB | 4.412 | 4.374 | 4.406 | 4.446 | 4.577 | 4.525 | 4.576 | 4.526 |
| 8 KiB | 8.844 | 8.702 | 8.754 | 8.876 | 9.141 | 9.042 | 9.019 | 9.051 |
| 16 KiB | 17.310 | 17.169 | 17.286 | 17.479 | 18.092 | 17.874 | 18.022 | 17.856 |
| 32 KiB | 34.859 | 33.490 | 33.006 | 32.751 | 35.855 | 33.528 | 29.723 | 29.172 |
| 64 KiB | 66.871 | 38.319 | 37.942 | 37.702 | 68.610 | 38.342 | 33.006 | 32.869 |
| 128 KiB | 120.326 | 41.280 | 40.795 | 40.496 | 124.871 | 41.531 | 34.699 | 34.886 |
| 256 KiB | 172.575 | 42.986 | 42.618 | 42.649 | 178.693 | 43.228 | 35.887 | 36.004 |
| 512 KiB | 188.168 | 43.900 | 43.854 | 43.726 | 191.116 | 44.178 | 36.324 | 36.518 |
| 1 MiB | 195.929 | 44.322 | 44.155 | 44.154 | 200.853 | 44.542 | 36.731 | 36.609 |
| 2 MiB | 208.287 | 45.223 | 44.912 | 45.144 | 215.410 | 45.393 | 37.196 | 37.331 |
| 4 MiB | 226.349 | 45.692 | 45.143 | 45.498 | 229.215 | 45.878 | 37.497 | 37.339 |
| 8 MiB | 224.709 | 45.980 | 45.713 | 45.702 | 235.319 | 46.068 | 37.413 | 37.706 |
| 16 MiB | 227.209 | 46.097 | 45.500 | 45.841 | 232.731 | 46.186 | 37.873 | 37.521 |
| 32 MiB | 235.735 | 46.077 | 45.581 | 45.750 | 235.024 | 46.335 | 37.486 | 37.510 |
| 64 MiB | 233.384 | 46.167 | 45.697 | 45.924 | 238.364 | 46.305 | 37.486 | 37.898 |

### 融合部署 · 本地（1–4 卡）

| 块大小 | LD2LH | LH2LD |
| --- | ---: | ---: |
| 256 B | 0.051 | 0.058 |
| 512 B | 0.104 | 0.116 |
| 1 KiB | 0.202 | 0.219 |
| 2 KiB | 0.423 | 0.434 |
| 4 KiB | 0.830 | 0.876 |
| 8 KiB | 1.683 | 1.818 |
| 16 KiB | 3.239 | 3.585 |
| 32 KiB | 6.483 | 7.302 |
| 64 KiB | 13.089 | 14.430 |
| 128 KiB | 24.100 | 26.127 |
| 256 KiB | 33.030 | 33.589 |
| 512 KiB | 39.482 | 40.058 |
| 1 MiB | 43.632 | 43.622 |
| 2 MiB | 46.208 | 46.384 |
| 4 MiB | 47.498 | 47.429 |
| 8 MiB | 48.012 | 48.298 |
| 16 MiB | 48.516 | 48.646 |
| 32 MiB | 49.594 | 49.540 |
| 64 MiB | 49.666 | 49.679 |

### 独立部署 · 同机和双组模拟

| 块大小 | 同机四卡 D2rH | 同机四卡 rH2D | 双组 D2rH | 双组 rH2D | 同机六卡 D2rH | 同机六卡 rH2D |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 256 B | 0.051 | 0.052 | 0.280 | 0.279 | 0.051 | 0.053 |
| 512 B | 0.102 | 0.103 | 0.559 | 0.559 | 0.106 | 0.104 |
| 1 KiB | 0.216 | 0.201 | 1.114 | 1.113 | 0.210 | 0.214 |
| 2 KiB | 2.137 | 2.108 | 2.225 | 2.214 | 2.125 | 2.081 |
| 4 KiB | 4.245 | 4.181 | 4.460 | 4.485 | 4.220 | 4.153 |
| 8 KiB | 8.379 | 8.198 | 8.905 | 8.812 | 8.345 | 8.203 |
| 16 KiB | 17.070 | 16.639 | 17.593 | 17.334 | 16.867 | 16.302 |
| 32 KiB | 30.152 | 24.774 | 31.497 | 31.051 | 23.593 | 22.449 |
| 64 KiB | 32.540 | 26.246 | 35.655 | 35.073 | 25.208 | 24.795 |
| 128 KiB | 33.660 | 27.417 | 38.047 | 37.630 | 25.403 | 25.052 |
| 256 KiB | 34.193 | 27.704 | 39.560 | 39.026 | 26.050 | 25.399 |
| 512 KiB | 34.467 | 27.919 | 40.291 | 39.879 | 28.776 | 25.680 |
| 1 MiB | 33.970 | 28.364 | 40.584 | 40.125 | 24.998 | 25.822 |
| 2 MiB | 34.874 | 28.393 | 41.317 | 41.020 | 27.054 | 26.460 |
| 4 MiB | 34.340 | 28.511 | 41.605 | 41.174 | 25.756 | 25.987 |
| 8 MiB | 35.037 | 28.460 | 41.974 | 41.522 | 25.964 | 25.914 |
| 16 MiB | 34.461 | 28.556 | 42.099 | 41.532 | 27.298 | 26.680 |
| 32 MiB | 34.778 | 28.659 | 42.118 | 41.208 | 25.907 | 26.764 |
| 64 MiB | 34.798 | 28.433 | 42.047 | 41.547 | 26.705 | 26.762 |

### 两台 A5 实机 · 每台一张卡

前八列是融合部署，最后两列是独立部署，均为组 0 汇总结果。

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H | 独立 D2rH | 独立 rH2D |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.288 | 0.288 | 0.289 | 0.287 | 0.274 | 0.272 | 0.273 | 0.272 | 0.279 | 0.278 |
| 512 B | 0.571 | 0.567 | 0.570 | 0.566 | 0.553 | 0.548 | 0.550 | 0.545 | 0.557 | 0.556 |
| 1 KiB | 1.137 | 1.131 | 1.133 | 1.124 | 1.104 | 1.092 | 1.104 | 1.094 | 1.123 | 1.105 |
| 2 KiB | 2.303 | 2.292 | 2.299 | 2.286 | 2.214 | 2.193 | 2.196 | 2.193 | 2.214 | 2.213 |
| 4 KiB | 4.601 | 4.570 | 4.559 | 4.559 | 4.405 | 4.359 | 4.387 | 4.365 | 4.441 | 4.389 |
| 8 KiB | 9.150 | 9.078 | 9.112 | 9.049 | 8.752 | 8.668 | 8.697 | 8.682 | 8.789 | 8.660 |
| 16 KiB | 18.128 | 17.964 | 18.051 | 17.910 | 17.243 | 17.068 | 17.203 | 17.118 | 17.449 | 17.235 |
| 32 KiB | 35.953 | 33.520 | 32.904 | 32.057 | 34.308 | 33.524 | 33.399 | 32.512 | 32.890 | 31.690 |
| 64 KiB | 69.147 | 38.300 | 37.670 | 37.344 | 65.422 | 38.341 | 38.220 | 37.522 | 37.766 | 36.232 |
| 128 KiB | 125.211 | 41.356 | 40.989 | 40.542 | 118.483 | 41.320 | 41.377 | 40.770 | 40.919 | 39.083 |
| 256 KiB | 169.865 | 42.995 | 42.867 | 42.483 | 172.974 | 42.833 | 42.959 | 42.583 | 42.622 | 40.853 |
| 512 KiB | 187.401 | 43.838 | 43.713 | 43.431 | 189.438 | 43.955 | 43.876 | 43.597 | 43.551 | 41.185 |
| 1 MiB | 193.736 | 44.335 | 44.243 | 44.005 | 194.557 | 44.160 | 44.273 | 44.288 | 44.005 | 42.322 |
| 2 MiB | 211.172 | 45.173 | 44.979 | 44.791 | 214.556 | 45.072 | 45.183 | 45.130 | 44.909 | 43.632 |
| 4 MiB | 224.155 | 45.451 | 45.533 | 45.283 | 226.161 | 45.482 | 45.392 | 45.605 | 45.470 | 43.206 |
| 8 MiB | 225.425 | 45.854 | 45.690 | 45.641 | 231.098 | 45.793 | 45.848 | 45.493 | 45.812 | 43.233 |
| 16 MiB | 228.023 | 46.040 | 45.749 | 45.544 | 236.292 | 45.756 | 46.042 | 45.786 | 45.988 | 43.087 |
| 32 MiB | 232.028 | 45.957 | 45.838 | 45.757 | 241.229 | 45.830 | 45.899 | 45.899 | 45.967 | 43.920 |
| 64 MiB | 234.767 | 46.085 | 45.956 | 45.670 | 237.829 | 44.361 | 46.039 | 45.922 | 46.131 | 43.901 |

## 结果校验记录

对每份结果核对了源码提交、A5 标识、模式、协议、预热和拷贝次数、方向集合、19 档块大小和批次。方向与块大小的组合无缺失、无重复，所有带宽均为有限正数。下列 SHA-256 对应测试目录中的原始 JSON，表格保留三位小数。时间为北京时间。

| 结果 | 生成时间 | 全局 / 每组 rank 数 | 测点 | SHA-256 |
|---|---|---:|---:|---|
| f2.json | 12-25 00:02:32 | 4 / 4 | 152 | `0a005f9ec2e6ac278c74061281b4ae1e90fb5475382e1d656a4f5c4e867117f2` |
| fx.json | 12-24 23:56:32 | 4 / 2 | 152 | `29888e3571b17f771ef12651dc03a48e067768af42ad2531fd2ca3c9b9894cb7` |
| fl.json | 12-25 00:00:29 | 4 / 4 | 38 | `fcaefbaf9f994ac7b62e43dec433a243e38fe5fd85781c13e2338b9d667fb340` |
| s3.json | 12-25 00:04:49 | 5 / 5 | 38 | `6371b7963dbf263ac1d7b663918e2002b6eb40224c73dade6a34ef7324c5a140` |
| sx.json | 12-24 23:57:57 | 6 / 3 | 38 | `1d84afdea098dbb0125373cc99fc97585f16cf0ff5d4584f98721bcfaed87c6f` |
| s2.json | 12-24 23:54:31 | 7 / 7 | 38 | `b3f340c2398f1810d3b1c0a601f795b619acadf13c15efa55dcdfd7a85620e7a` |
| xstand.json | 12-25 00:56:29 | 4 / 2 | 38 | `5016013fc7f5c008ef7abface7b164bdefd15c674970822e3aee3a4e537e8f15` |
| xfuse.json | 12-25 01:00:31 | 2 / 1 | 152 | `427d2781a1f80042ea5b950a3392408187823e5f3baa7fa5b9a3501937a9ac54` |
