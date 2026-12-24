# A2 上 memfabric_hybrid PR #1949 的 BM 拷贝验证

[GitCode PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · `refac` · [`a8365f07`](https://gitcode.com/Ascend/memfabric_hybrid/commit/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a) · 2026-12-25（北京时间）

## 结论

**A2 同机和真实跨机的拷贝校验全部通过，独立部署的退出清理有缺陷。** 四个主场景共 380/380 个测点通过。交换跨机发起端、融合本地读写和单卡独立部署再通过 228/228 个测点。所有完成的扫描均返回 0，但独立部署每次退出都出现 `hybm_uninit` 的设备引用未归零错误。

**常驻进程会累积未归还的引用。** 在同一进程内只创建和销毁双卡 Provider，连续三轮后 HyBM 记录的未释放引用为 **6 → 12 → 18**。即使在初始化时显式声明 Provider，仍为 **5 → 10 → 15**。复现不需要 Proxy、跨机通信或拷贝。测试进程退出后，使用过的三张物理卡均已空闲。没有证据表明进程结束后仍占卡。

### 主场景

| 场景 | 卡及进程布局 | 方向 × 块大小 | 校验通过 | 退出码 | 退出时剩余引用 |
|---|---|---:|---:|---|---|
| 同机融合 | B 的物理 4、5，各一个 rank | 8 × 19 | 152/152 | 0 | 未见报错 |
| 同机独立 | B 的 1 个 Provider 和 2 个 Proxy，物理 4、5 | 2 × 19 | 38/38 | 0 | Provider 剩 6 |
| 跨机融合 | A、B 各用物理 5，A 是组 0 | 8 × 19 | 152/152 | 0、0 | 未见报错 |
| 跨机独立 | A、B 各用物理 5，各 1 个 Provider 和 1 个 Proxy | 2 × 19 | 38/38 | 0、0 | 两端 Provider 各剩 1 |

- `--direction all` 的范围由 [benchmark/common/params.py](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/common/params.py) 决定。融合覆盖 4 写、4 读。独立的 `_STANDALONE_PHASES` 仅包含 `D2rH` 和 `rH2D`，其他 6 项不在该 CLI 的独立模式范围内。此结论限于 A2 的 BM `device_rdma`，未验证 URMA、Trans 或独立 Provider 间的直接 G2G API。
- 融合由组 0 发起写、组 1 发起读。补测将 B 换成组 0，**152/152**，两端返回 0。独立跨机由两端 Proxy 轮流发起每个方向，访问对端 Provider。两组均在不同物理主机上运行。
- B 上另跑 `--direction local`，同一 rank 的 `LD2LH` 和 `LH2LD` 共 **38/38**。A 上只有一张空闲卡，另跑单卡独立 **38/38**，退出时剩 1 个引用。
- 同一方向与块大小的多个发起端合并成一个测点。以上合计 **608/608**，未重复统计组 1 的输出，也未计入启动失败、调试复跑和生命周期实验。每个 JSON 均逐项核对提交、A2、协议、部署模式、预热与计时次数、有效批量、完整坐标集合、无重复项及带宽为有限正数。

### 64 MiB 块的发起端平均带宽（GB/s）

`D` 表示 NPU HBM，`H` 表示主机 DRAM，`r` 表示对端。左侧为数据源，右侧为目的。表中横线表示该模式不提供此方向。数据用来核实传输是否完成，未做性能回归判定。

| 方向 | 同机融合 | 跨机融合 A 为组 0 | 跨机融合 B 为组 0 | 同机独立 | 跨机独立 | 单卡独立 |
|---|---:|---:|---:|---:|---:|---:|
| D2rD | 23.913 | 23.914 | 23.974 | — | — | — |
| D2rH | 20.918 | 23.928 | 23.989 | 27.713 | 22.835 | 22.175 |
| H2rD | 23.236 | 22.845 | 23.654 | — | — | — |
| H2rH | 17.519 | 22.961 | 23.728 | — | — | — |
| rD2D | 24.019 | 23.926 | 23.931 | — | — | — |
| rH2D | 22.359 | 22.452 | 23.917 | 24.047 | 23.247 | 23.057 |
| rD2H | 20.745 | 20.545 | 20.646 | — | — | — |
| rH2H | 17.713 | 20.728 | 20.502 | — | — | — |

融合本地补测在 64 MiB 下，`LD2LH` 为 10.535 GB/s，`LH2LD` 为 11.978 GB/s。完整 19 档数值和原始 JSON 摘要见文末。

## 独立部署退出错误的根因

**Provider 主线程多次成功绑定设备，最后只归还初始化设备的一次引用。** 基线代码中已有这段不对称的释放逻辑。对比 PR 与其合入的 [master 提交 `207e0749`](https://gitcode.com/Ascend/memfabric_hybrid/commit/207e07494fe56e4f14f14d0da431177d4f608d11)，下列引用记账、退出和 RDMA Provider 文件没有差异。[提交 `3d6bc7e2`](https://gitcode.com/Ascend/memfabric_hybrid/commit/3d6bc7e2c0f308a92c4be0f6adc5f54b06b1026f) 将退出时的 `ResetOwnedDevices()` 改成了 `ResetDevice(initedDeviceId)`。本次 A2 实机运行的是 PR，基线归属依据源码历史，未另跑 master。

### 从日志到调用路径

1. `benchmark/bm/rank.py` 的 `BmRank._initialize_bm` 以非空 Store 地址和默认 `cfg.flags=0` 初始化。此时 `smem_bm.cpp:106–115,162–163` 已进入 HyBM。Provider 角色到创建池时才按 DRAM 配置确定。主线程在 `hybm_gva.cpp:84` 绑定逻辑设备 0，创建 DRAM 段时 `hybm_mem_segment.cpp:183,406` 又强制绑定一次。
2. 双卡场景下，`RdmaProviderControlServer` 逐卡打开设备、注册内存并在停止时清理。对应 `rdma_provider_control_server.cpp:69–80,110–119,208–236` 和 `rdma_provider_device.cpp:275,402,442`。切换设备又产生 5 次有效绑定。非强制请求命中当前设备时直接返回，未增加计数。
3. [`AscendApiImpl::SetDevice`](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/under_api/vendor/ascend/ascend_api_impl.cpp) 在实际调用成功后同时累加线程和全局计数。[`hybm_uninit`](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/hybm_entry.cpp) 第 140–146 行仅归还一次，紧接着检查全局计数并清理动态库。此时主线程尚未退出，清理又会置空 reset 函数指针，无法依赖后续线程局部对象析构补齐。
4. `hybm_uninit` 返回 `void`，仅记录 ERROR。独立 Provider 在 `bm/rank.py::cleanup_provider` 显式执行 `bm.uninitialize()`，Python 未收到失败。融合和 Proxy 的 `bm/pairwise.py::run_rank` 报告完结果后调用 `os._exit`。因此融合未见错误只说明这条 benchmark 路径未报错，不能证明显式反初始化无缺陷。

| 1 MiB 详细日志复跑 | Provider 主线程成功 SetDevice 序列 | 主线程 ResetDevice | 结果 |
|---|---|---|---|
| A 单卡，TID 1128740 | 0、0 | 设备 0 一次，remain 1 | 总计剩 1 |
| B 双卡，TID 430613 | 0、0、1、0、1、0、1 | 设备 0 一次，remain 3 | 设备 0、1 各剩 3 |

两轮都用 `ASCEND_GLOBAL_LOG_LEVEL=1` 和 `--log 0`。序列按 CANN plog 中对应主线程的 `successfully execute aclrtSetDevice` 统计。B 的工作线程 432356 在 17:34:22 已将两张卡的线程计数分别归零，主线程 17:34:24 才报剩 6。下方是 B 的 `trace143.log` 摘录，保留日志原始时间。

```text
17:34:22.721467  ~DeviceRefLedger  aclrtResetDevice deviceId: 0 tid: 432356 remain: 0
17:34:22.721521  ~DeviceRefLedger  aclrtResetDevice deviceId: 1 tid: 432356 remain: 0
17:34:24.732998  ResetDevice       aclrtResetDevice deviceId: 0 tid: 430613 remain: 3
17:34:24.733012  hybm_uninit       hybm uninit finished with outstanding device refs: 6, tid: 430613
```

### 无拷贝对照

每组使用独立 Python 进程，`mf.initialize()` 一次，同一主线程重复三轮 `bm.initialize → bm.create2 → destroy → bm.uninitialize`。只创建 Provider，`world_size=1`、4 GiB DRAM、HBM 为 0、`DEVICE_RDMA`、`STANDALONE`，不加入数据组，不发起传输。只改变 `bm.initialize` 的 `BmConfig.flags`，`create2.flags` 保持 0。

| 选卡 | 初始化标志 | 第 1 轮 | 第 2 轮 | 第 3 轮 |
|---|---|---:|---:|---:|
| A 单卡 | 默认 0 | 1 | 1 | 1 |
| A 单卡 | `SMEM_BM_FLAG_PROVIDER`（4096） | 0 | 0 | 0 |
| B 双卡 | 默认 0 | 6 | 12 | 18 |
| B 双卡 | `SMEM_BM_FLAG_PROVIDER`（4096） | 5 | 10 | 15 |

单卡默认后两轮已在设备 0 上，非强制绑定直接返回，三轮共 4 次实际绑定。双卡默认每轮 7 次，声明 Provider 后跳过单设备 GVA 初始化，仍有 6 次。**仅补标志不能解决多卡问题。**

建议在最后一次反初始化时、清理 ACL 函数指针前，由持有引用的线程逐设备配对归还 HyBM 自己取得的引用，保留调用方既有绑定。回归应同时核对每次 Reset 的返回值及三轮后计数均为 0。当前实现在 Reset 失败时也会扣减计数。本轮未修改 PR 源码。

## 环境与复现

A、B 分别对应任务中按顺序提供的第一、第二台主机。A 为 openEuler 24.03 LTS-SP4，B 为 openEuler 20.03 LTS-SP4。两端均为 Ascend 910B3、驱动 26.3.0.b071、CANN 9.2.1。使用相同的 aarch64 编译环境，GCC 11.4.0、Python 3.12.16、pybind11 3.1.0、Torch 2.10.0+cpu、torch_npu 2.10.0.post7、MemFabric Hybrid 1.6.0。两机时钟相差约一天零两分钟，目录日期按控制端北京时间确定。日志按机器、轮次、PID 和线程核对，未调整系统时钟。

### 选卡与部署顺序

每轮前以 `npu-smi info` 检查健康状态和进程列表。两机物理 3 均忙，A 的 4 也忙，B 的 6 为 Critical。仅使用 A 的 5 和 B 的 4、5。B 沿用空闲 benchmark 容器已有的物理 4、5 映射，容器中原有进程只有 sleep。无进程被停止，无卡被重置。最终 `after.npu` 显示三卡均为 OK 且无运行进程。

| 场景 | 物理卡 | 运行环境中的设备号 | `ASCEND_RT_VISIBLE_DEVICES` | `--device` |
|---|---|---|---|---|
| A 单卡和跨机 | 5 | 0 | 0 | 0 |
| B 同机 | 4、5 | 0、1 | 0,1 | 0,1 |
| B 跨机 | 5 | 1 | 1 | 0 |

表中映射只适用于本次隔离环境。直接在宿主机运行前需按实际空闲卡重新映射。B 的双卡日志确认 `user=0 → phy=4`、`user=1 → phy=5`，跨机两侧 HCCP 日志均为 `phyId(5)`。

两端从相同 PR 快照分别构建。工作目录均为 `/home/sxy/pr1949-a2-a8365f0-1225`，在隔离环境内映射为 `/home/sxy`。系统和驱动文件只读，临时目录、日志、wheel、私有 CANN 配置和算子目录均在工作目录下。以下在已映射的环境中执行，`$CANN` 是原版 CANN 根目录，`$P/cann` 使用私有 conf、var 和 opp/vendors，其余组件复用只读安装。

```bash
cd /home/sxy/src
git switch codex/pr1949-a2-validation
test "$(git rev-parse HEAD)" = a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a
CANN=/usr/local/Ascend/cann-9.2.1
source "$CANN/set_env.sh"
export MF_BUILD_JOBS=24
bash script/build_and_pack_run.sh

P=/home/sxy/install
python3 -m venv --system-site-packages "$P/venv"
source "$P/venv/bin/activate"
export PIP_NO_DEPS=1 PIP_NO_INDEX=1 PIP_DISABLE_PIP_VERSION_CHECK=1
bash output/memfabric_hybrid-1.6.0_linux_aarch64.run --install-path="$P"
source "$P/memfabric_hybrid/set_env.sh"
export ASCEND_HOME_PATH="$P/cann" ASCEND_TOOLKIT_HOME="$P/cann"
export ASCEND_AICPU_PATH="$P/cann" ASCEND_OPP_PATH="$P/cann/opp"
TORCH_DEVICE_BACKEND_AUTOLOAD=0 mfcli kernel install --soc-version A2
mfcli kernel info
```

两端 `mfcli kernel info` 均显示 AICPU 状态为 installed，AccOffload 和 Copy Extend 均已安装。实验用全新进程，恢复 Torch 后端自动加载。保留私有 CANN 配置，将私有 `opp/vendors` 只读映射到原版 OPP 的同名目录，`ASCEND_OPP_PATH` 指回内置算子所在的原始目录。

### Benchmark 命令

`VISIBLE` 和 `DEV` 分别取选卡表的最后两列，其他变量按下表设置。跨机两端运行相同的模式、方向、Store 地址和端口，`STORE` 取组 0 的可达 IPv4。组 0 写完整 JSON。端口已分别检查，`PORT+1` 用于同步，`PORT+2` 留给独立 Provider。

```bash
export ASCEND_RT_VISIBLE_DEVICES="$VISIBLE"
export ASCEND_OPP_PATH="$CANN/opp"
export MEMFABRIC_PROVIDER_PORT=$((PORT+2))
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
mfcli benchmark --device "$DEV" --direction "$DIR" --block-size 256B:64M \
  --warmup-count 5 --copy-count 5 --deployment-mode "$MODE" \
  --ip "tcp://$STORE:$PORT" --result "/home/sxy/$LABEL.json"
```

| LABEL | 主机 | MODE | DIR | STORE | PORT |
|---|---|---|---|---|---:|
| `same_ip3` | B | in_process | all | 127.0.0.1 | 39148 |
| `same_st` | B | standalone | all | 127.0.0.1 | 39156 |
| `cross_ip` | A、B | in_process | all | A | 39160 |
| `cross_st` | A、B | standalone | all | A | 39164 |
| `reverse_ip` | A、B | in_process | all | B | 39184 |
| `same_local` | B | in_process | local | 127.0.0.1 | 39172 |
| `solo_st` | A | standalone | all | 127.0.0.1 | 39152 |

原命令的 `--copy-count` 未附数值，采用该提交 `cli.py:304` 的默认值 5。每个测点预热 5 次、计时 5 次。块大小从 256 B 到 64 MiB 逐次翻倍，每批默认 128 MiB，批量从 524288 降到 2。协议自动识别为 `device_rdma`，未强制切换 HCOMM 或修改系统大页配置。

`benchmark/bm/pairwise.py` 在预热后重填目标缓冲区，计时结束后写方向回读、读方向直接逐字节核对。`common/runtime.py` 校验发起 rank、对端、方向及块大小是否完整，`common/output.py` 对发起端带宽取算术平均。带宽按每个发起端的字节数除以纳秒数计，单位为十进制 GB/s。没有将两个发起端的带宽加总。

### 启动失败和其他日志

| 阶段 | 证据与处置 |
|---|---|
| 首次配置 | 系统 Python 3.10 缺少 pybind11。切换到镜像 Python 3.12.16 后重新从切分支开始，`build312.log` 记录正确提交，两个 run 包均安装成功。 |
| 安装内核 | `env_utils.py::get_torch_abi_flag` 要求子进程标准输出严格为 0 或 1。两端 `abi.stdout` 在 1 后附有驱动获取控制台日志级别失败的告警，触发 `check_torch_abi`。仅安装阶段关闭 Torch 后端自动加载，`abi-clean.stdout` 只含 1，重新执行安装和检查成功。 |
| 首次识别设备 | B 的 `same_ip.log` 报 `soc=None`。ACL 探针返回 507899，驱动 87，内核记录 `Conflict open udevid`，空闲的 4、5 已分配给已有命名空间。A 的初始隔离探针出现 `dev_num=8; node_dev_num=1`。B 使用现有分配，A 仅呈现选定设备节点后，ACL 分别识别出 2 张、1 张 910B3。 |
| 初始化工作缓冲区 | B 的 `same_ip2.log` 在 `torch.zeros` 报 `aclnnInplaceZero` 361001，plog 显示 `ZerosLike` 的 tiling 注册缺失。调整 OPP 路径和私有 vendors 挂载后，`same_ip3` 完成 152 个测点。未单独拆分这两个路径因素。 |
| 独立 RDMA 建链 | `rdma_provider_device.cpp:288–340` 在没有现成 handle 时先探测接口。首次 `RaGetIfnum` 报接口版本 0，双卡第 2 张还出现 HDC session 为空和 -22。详细 plog 随后显示 `RaInit(hdcType=18)` 并重查，`trace143.log` 证实两张卡均 Open 成功并注册 4 GiB DRAM。该探测失败已恢复。 |
| 日志和名称解析 | A 的驱动共享日志读取报 `get hostname file context failed`，两侧 c10d 出现主机名反查告警。隔离根目录中 hostname、hosts 和 resolv.conf 均为空文件。Store 使用数字地址，双向实测完成。未改宿主机配置。 |

原始证据保留在两台主机的工作目录。按上表 LABEL 查找 `.npu`、`.log`、`.time`、`.exit` 和组 0 的 `.json`，CANN 日志位于 `ascend/<LABEL>/`。单卡和双卡的详细复跑分别为 `trace150`、`trace143`。无拷贝对照为 `control0`、`control4096`，同进程三轮为 `repeat0`、`repeat4096`。公开报告不包含登录凭据、内网地址或其他用户的进程信息。

## 全量测点（GB/s）

下表来自各次完整扫描的原始 JSON，显示到小数点后三位。校验使用未舍入数值。

<details>
<summary>同机融合 · 152 个测点</summary>

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.643 | 0.645 | 0.693 | 0.686 | 0.682 | 0.680 | 0.713 | 0.688 |
| 512 B | 1.321 | 1.300 | 1.393 | 1.385 | 1.365 | 1.333 | 1.417 | 1.397 |
| 1 KiB | 2.663 | 2.648 | 2.815 | 2.701 | 2.766 | 2.685 | 2.805 | 2.745 |
| 2 KiB | 5.289 | 5.375 | 5.648 | 5.330 | 5.528 | 5.389 | 5.687 | 5.270 |
| 4 KiB | 9.565 | 9.029 | 9.549 | 8.594 | 9.485 | 9.114 | 9.444 | 8.432 |
| 8 KiB | 13.843 | 12.648 | 13.906 | 11.594 | 13.674 | 12.914 | 12.875 | 11.451 |
| 16 KiB | 17.577 | 15.788 | 17.387 | 13.839 | 17.386 | 16.344 | 16.115 | 13.855 |
| 32 KiB | 20.360 | 18.011 | 19.971 | 15.643 | 20.302 | 18.834 | 18.166 | 15.610 |
| 64 KiB | 22.038 | 19.194 | 21.528 | 16.529 | 22.064 | 20.502 | 18.996 | 16.595 |
| 128 KiB | 22.777 | 19.930 | 22.166 | 16.959 | 22.875 | 21.377 | 20.172 | 17.144 |
| 256 KiB | 23.384 | 20.464 | 22.793 | 17.222 | 23.476 | 21.753 | 20.296 | 17.120 |
| 512 KiB | 23.641 | 20.539 | 23.023 | 17.306 | 23.720 | 22.054 | 20.641 | 17.414 |
| 1 MiB | 23.865 | 20.674 | 23.117 | 17.375 | 23.860 | 22.082 | 20.614 | 17.579 |
| 2 MiB | 23.944 | 20.859 | 23.121 | 17.331 | 23.929 | 22.265 | 20.732 | 17.464 |
| 4 MiB | 23.969 | 20.727 | 23.225 | 17.244 | 23.925 | 22.236 | 20.841 | 17.602 |
| 8 MiB | 24.015 | 20.829 | 22.886 | 17.349 | 23.982 | 22.218 | 20.731 | 17.419 |
| 16 MiB | 24.026 | 20.730 | 23.290 | 17.557 | 24.013 | 22.331 | 20.827 | 17.553 |
| 32 MiB | 24.025 | 20.911 | 23.274 | 17.551 | 24.010 | 22.370 | 20.882 | 17.636 |
| 64 MiB | 23.913 | 20.918 | 23.236 | 17.519 | 24.019 | 22.359 | 20.745 | 17.713 |

结果文件为 `same_ip3.json`，SHA-256 为 `9669bfd0850d5340fbd4f5039825b309a5ae30c4a2c5480546530c43893e1ec9`。

</details>

<details>
<summary>同机独立 · 38 个测点</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.659 | 0.623 |
| 512 B | 1.337 | 1.224 |
| 1 KiB | 2.745 | 2.722 |
| 2 KiB | 5.590 | 5.456 |
| 4 KiB | 10.173 | 9.442 |
| 8 KiB | 15.147 | 14.046 |
| 16 KiB | 19.638 | 17.561 |
| 32 KiB | 23.225 | 20.075 |
| 64 KiB | 25.162 | 22.290 |
| 128 KiB | 26.302 | 22.978 |
| 256 KiB | 26.972 | 23.171 |
| 512 KiB | 27.391 | 23.670 |
| 1 MiB | 27.474 | 24.006 |
| 2 MiB | 27.322 | 24.056 |
| 4 MiB | 27.694 | 24.061 |
| 8 MiB | 27.287 | 23.942 |
| 16 MiB | 27.615 | 24.071 |
| 32 MiB | 27.192 | 23.611 |
| 64 MiB | 27.713 | 24.047 |

结果文件为 `same_st.json`，SHA-256 为 `bd22a1c1ab269f2262b80b33ed8a2d84b6dc874f80f59f26909a51be49ee1673`。

</details>

<details>
<summary>跨机融合 A 为组 0 · 152 个测点</summary>

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.565 | 0.666 | 0.679 | 0.688 | 0.626 | 0.543 | 0.634 | 0.619 |
| 512 B | 1.333 | 1.352 | 1.401 | 1.394 | 1.256 | 1.167 | 1.256 | 1.174 |
| 1 KiB | 2.759 | 2.747 | 2.860 | 2.840 | 2.481 | 2.325 | 2.700 | 2.236 |
| 2 KiB | 5.571 | 5.518 | 5.651 | 5.644 | 4.775 | 4.803 | 5.021 | 4.824 |
| 4 KiB | 9.501 | 9.604 | 9.789 | 9.693 | 8.810 | 8.418 | 8.451 | 8.855 |
| 8 KiB | 13.782 | 13.581 | 13.739 | 13.708 | 12.903 | 12.213 | 12.323 | 11.981 |
| 16 KiB | 17.490 | 17.466 | 17.154 | 17.074 | 16.431 | 16.241 | 15.722 | 15.078 |
| 32 KiB | 20.190 | 20.209 | 19.591 | 19.710 | 19.286 | 18.866 | 17.754 | 17.775 |
| 64 KiB | 21.944 | 21.923 | 21.152 | 21.204 | 21.885 | 20.499 | 19.076 | 19.058 |
| 128 KiB | 22.875 | 22.907 | 21.920 | 21.911 | 22.827 | 21.425 | 19.782 | 19.872 |
| 256 KiB | 23.380 | 23.406 | 22.379 | 22.439 | 23.122 | 21.926 | 20.206 | 20.306 |
| 512 KiB | 23.599 | 23.666 | 22.665 | 22.555 | 23.655 | 21.949 | 20.291 | 20.416 |
| 1 MiB | 23.787 | 23.790 | 22.556 | 22.927 | 23.620 | 22.159 | 20.251 | 20.139 |
| 2 MiB | 23.856 | 23.829 | 22.714 | 22.756 | 23.824 | 22.345 | 20.712 | 20.376 |
| 4 MiB | 23.897 | 23.915 | 22.825 | 22.971 | 23.817 | 22.401 | 20.614 | 20.584 |
| 8 MiB | 23.919 | 23.792 | 22.834 | 22.910 | 23.656 | 22.222 | 20.747 | 20.464 |
| 16 MiB | 23.882 | 23.901 | 22.762 | 22.794 | 23.520 | 22.381 | 20.797 | 20.604 |
| 32 MiB | 23.928 | 23.919 | 22.776 | 22.941 | 23.911 | 21.276 | 20.791 | 20.750 |
| 64 MiB | 23.914 | 23.928 | 22.845 | 22.961 | 23.926 | 22.452 | 20.545 | 20.728 |

结果文件为 `cross_ip.json`，SHA-256 为 `0a96e8f7640f6ec07b04b98abc3889d05c294e9a902ff62dff0a4a088aab0aff`。

</details>

<details>
<summary>跨机独立 · 38 个测点</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.650 | 0.614 |
| 512 B | 1.242 | 1.253 |
| 1 KiB | 2.549 | 2.357 |
| 2 KiB | 5.404 | 4.866 |
| 4 KiB | 9.291 | 8.626 |
| 8 KiB | 13.359 | 12.783 |
| 16 KiB | 16.816 | 16.481 |
| 32 KiB | 19.502 | 19.537 |
| 64 KiB | 21.084 | 21.153 |
| 128 KiB | 21.815 | 22.246 |
| 256 KiB | 22.148 | 22.624 |
| 512 KiB | 22.530 | 22.946 |
| 1 MiB | 22.669 | 23.124 |
| 2 MiB | 22.806 | 23.169 |
| 4 MiB | 22.850 | 23.184 |
| 8 MiB | 22.777 | 22.541 |
| 16 MiB | 22.876 | 23.235 |
| 32 MiB | 22.709 | 23.067 |
| 64 MiB | 22.835 | 23.247 |

结果文件为 `cross_st.json`，SHA-256 为 `7b9c9859e36865cf0e84b8c9e4699c9d08e3e03e0d0ab0564432c3871b58fc85`。

</details>

<details>
<summary>跨机融合 B 为组 0 · 152 个测点</summary>

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.604 | 0.621 | 0.673 | 0.681 | 0.590 | 0.637 | 0.668 | 0.662 |
| 512 B | 1.322 | 1.348 | 1.364 | 1.360 | 1.286 | 1.258 | 1.326 | 1.327 |
| 1 KiB | 2.607 | 2.477 | 2.686 | 2.697 | 2.642 | 2.584 | 2.730 | 2.707 |
| 2 KiB | 5.504 | 5.325 | 5.352 | 5.486 | 5.193 | 5.165 | 5.128 | 5.226 |
| 4 KiB | 9.557 | 9.498 | 9.141 | 9.558 | 9.096 | 8.932 | 9.026 | 8.771 |
| 8 KiB | 13.498 | 13.913 | 13.283 | 13.502 | 13.323 | 13.198 | 12.806 | 12.402 |
| 16 KiB | 17.420 | 17.074 | 17.278 | 17.499 | 17.103 | 17.024 | 15.810 | 15.062 |
| 32 KiB | 20.348 | 19.411 | 20.117 | 20.130 | 20.108 | 19.942 | 18.027 | 17.771 |
| 64 KiB | 22.043 | 21.824 | 21.787 | 21.774 | 21.421 | 21.747 | 19.132 | 19.196 |
| 128 KiB | 22.859 | 22.901 | 22.647 | 22.657 | 22.803 | 22.824 | 19.988 | 19.842 |
| 256 KiB | 23.328 | 23.210 | 23.176 | 22.982 | 23.367 | 23.348 | 20.287 | 20.130 |
| 512 KiB | 23.589 | 23.317 | 23.640 | 23.576 | 23.646 | 23.631 | 20.493 | 20.375 |
| 1 MiB | 23.714 | 23.723 | 23.626 | 23.615 | 23.784 | 23.780 | 20.600 | 20.373 |
| 2 MiB | 23.898 | 23.909 | 23.617 | 23.674 | 23.800 | 23.625 | 20.493 | 20.639 |
| 4 MiB | 23.959 | 23.893 | 23.576 | 23.593 | 23.805 | 23.882 | 20.621 | 20.664 |
| 8 MiB | 23.914 | 23.865 | 23.422 | 23.675 | 23.795 | 23.919 | 20.646 | 20.680 |
| 16 MiB | 23.982 | 23.791 | 23.627 | 23.794 | 23.880 | 23.922 | 20.427 | 20.433 |
| 32 MiB | 23.542 | 23.690 | 23.651 | 23.737 | 23.829 | 23.539 | 20.396 | 20.552 |
| 64 MiB | 23.974 | 23.989 | 23.654 | 23.728 | 23.931 | 23.917 | 20.646 | 20.502 |

结果文件为 `reverse_ip.json`，SHA-256 为 `f8cefa83a33bd2bdfcaa11f0ee99f5cde15496b728d47c837c8dbe52904e1f34`。

</details>

<details>
<summary>同机本地 · 38 个测点</summary>

| 块大小 | LD2LH | LH2LD |
|---|---:|---:|
| 256 B | 0.075 | 0.079 |
| 512 B | 0.146 | 0.144 |
| 1 KiB | 0.272 | 0.273 |
| 2 KiB | 0.597 | 0.562 |
| 4 KiB | 1.201 | 1.202 |
| 8 KiB | 2.387 | 2.381 |
| 16 KiB | 4.758 | 4.403 |
| 32 KiB | 8.107 | 8.070 |
| 64 KiB | 9.204 | 10.914 |
| 128 KiB | 10.621 | 11.318 |
| 256 KiB | 10.455 | 11.838 |
| 512 KiB | 10.439 | 11.979 |
| 1 MiB | 10.707 | 12.087 |
| 2 MiB | 10.635 | 11.939 |
| 4 MiB | 10.663 | 11.997 |
| 8 MiB | 10.734 | 12.067 |
| 16 MiB | 10.735 | 12.061 |
| 32 MiB | 10.756 | 12.122 |
| 64 MiB | 10.535 | 11.978 |

结果文件为 `same_local.json`，SHA-256 为 `618f0834bc26b24c5bfbf6c80200358adf4cda428eaa1856db263883322650f6`。

</details>

<details>
<summary>单卡独立 · 38 个测点</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.641 | 0.651 |
| 512 B | 1.313 | 1.315 |
| 1 KiB | 2.665 | 2.700 |
| 2 KiB | 5.499 | 5.556 |
| 4 KiB | 9.409 | 9.502 |
| 8 KiB | 13.205 | 13.593 |
| 16 KiB | 16.765 | 17.252 |
| 32 KiB | 19.063 | 19.826 |
| 64 KiB | 20.566 | 21.294 |
| 128 KiB | 21.227 | 22.161 |
| 256 KiB | 21.686 | 22.636 |
| 512 KiB | 21.637 | 22.795 |
| 1 MiB | 22.060 | 22.987 |
| 2 MiB | 22.082 | 23.020 |
| 4 MiB | 22.144 | 23.088 |
| 8 MiB | 22.224 | 23.033 |
| 16 MiB | 22.199 | 23.091 |
| 32 MiB | 22.238 | 23.040 |
| 64 MiB | 22.175 | 23.057 |

结果文件为 `solo_st.json`，SHA-256 为 `9985d3af30a0fcaca381703af12af314405624726f6446c4ceb4cbff4b57880c`。

</details>
