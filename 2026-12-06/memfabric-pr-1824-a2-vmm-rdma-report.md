# MemFabric Hybrid PR 1824 · A2 VMM Provider 验证报告

验证日期为 2026-12-06。上游基线为 `6cf7c51b1`，原 PR head 为 `5abeecada`，最终 PR head 为 `a38350dd7`。下方性能表使用 `b4e322595` 的原始测量值。 [PR 1824](https://gitcode.com/Ascend/memfabric_hybrid/pull/1824)

## PR 实现

Provider 的数据池由 `HalMemCreate(MEM_HOST_SIDE, MEM_DDR_TYPE)` 分配，经 `HalMemMap` 映射和共享句柄导出。实体识别、VMM 分配和 Proxy 建链继续使用原 PR 的入口。A2 的分支改在 Host VMM 导入、Host SHM 拷贝和独立 Device RDMA 的 MR 与传输处理。其他芯片继续使用现有直接注册路径。这次实机验证的硬件是 A2。

原 PR 与该 `master` 对齐后已有 17 个文件变更。最终 PR 相较该基线涉及 23 个文件，其中 18 个源码文件、5 个测试文件。此次 A2 修复在原 PR 的基础上改了 11 个源码文件和 1 个测试文件。最终提交复用了 `SubmitAicpuBatch` 内部已有的完成等待，移除了中转路径的重复调用。

| 路径 | 动作 |
| --- | --- |
| 同机独立 | Proxy 通过 `halGetHostID` 获取 Host ID，用它导入 Provider 共享句柄。映射后的地址按 Host 地址使用，省去 A2 的 `HalMemSetAccess`。`D2rH` 与 `rH2D` 用普通 ACL D2H 与 H2D，`H2rH` 与 `rH2H` 用 Host 拷贝。 |
| 独立 Device RDMA 写入 | Provider 分配普通匿名 DRAM，经 `HalHostRegister` 和 `RaRegisterMR` 注册，每个 Proxy rank 占用 2 MiB。Proxy 将 HBM 数据经 Device RDMA WRITE 送入中转区。完成后 Provider 用 CPU 拷到 VMM 池，再确认写入。 |
| 独立 Device RDMA 读回 | Proxy 发控制请求。Provider 从 VMM 池复制所请求区间到中转区并确认。Proxy 通过 Device RDMA READ 把数据送回外部 HBM。 |

跨节点分支的控制连接传输逻辑偏移、长度与完成状态。A2 使用握手版本 3，交换的 MR 地址指向中转区，逻辑范围仍对应 VMM 池。每段最长 2 MiB，大块会分段传输。写入完成包含 Provider 的 VMM 提交，因此该分支的异步入口也会等分段提交完成。融合模式和非 A2 的独立直连继续使用原有传输流程。A2 的 Provider 与 Proxy 应部署相同的修复版本。

`D2rD` 与 `rD2D` 在这里没有目标槽位。原 BM benchmark 的 `rD` 指 Peer 的 HBM 槽位，本次独立部署的远端目标是 Provider VMM DRAM。Proxy 的本地 HBM 由 benchmark 外部分配和注册，对应 `D2rH` 与 `rH2D` 的本地端。

## A2 为什么需要中转

- 原 PR 用 NPU device ID 导入 Host VMM 句柄，`HalMemImport` 返回 `8`。改用 Host ID 后能导入，`HalMemMap` 后 Host 访问权限为 `0x3`，NPU 访问权限为 `0x0`。
- 对映射后的 VMM VA 调用 `HalMemSetAccess(MEM_DEV_SIDE, READWRITE)` 返回 `65534`。跳过这一步，直接把 VA 注册给 HCCP，`RaRegisterMR` 返回 `128102`，HCCP 日志记录底层 `-13`。驱动的 Host VMM 设备映射路径有 HCCS 能力检查，与这台 PCIe A2 的现象相符。 [驱动 VMM 权限路径](https://gitcode.com/cann/driver/blob/master/src/sdk_driver/svm/v2/master/pmaster/svm_vmm_access_master.c#L457)
- 普通 D2H 和 H2D 可以由驱动根据 Host 页表找到 DRAM 物理页，再构建本次搬运的 DMA 地址。HBM 端使用本来的设备地址。实机 `drvMemcpy` 在 VMM VA 的 NPU 权限仍为 `0x0` 时通过了双向 64 KiB 校验。将同一 Host VA 放进 AICPU SDMA 或 D2D SDMA 的设备描述符时失败。 [驱动 DMA 地址构造](https://gitcode.com/cann/driver/blob/master/src/sdk_driver/svm/v2/master/pmaster/devmm_proc_mem_copy.c#L2013)
- Host RNIC 的常规 `ibv_reg_mr` 对同一 VMM VA 返回 `EFAULT`，对普通匿名内存成功。该 VMM VMA 带 `VM_IO | VM_PFNMAP`，Linux 常规固定用户页的路径会拒绝这类 VMA。公开 HAL 接口也明确排除了对 VMM VA 使用 `halHostRegister`。 [Linux RDMA 固页](https://github.com/torvalds/linux/blob/v6.6/drivers/infiniband/core/umem.c#L200) · [Linux VMA 检查](https://github.com/torvalds/linux/blob/v6.6/mm/gup.c#L969) · [HAL 接口](https://gitcode.com/cann/driver/blob/master/pkg_inc/ascend_hal_base.h#L2612)

## 实机结果

环境为 Ascend 910B3、CANN 9.2.1 和 HDK 26.2.rc1.b020。每组用 `256B:64M` 的 19 个块大小，每批 1 块，预热 2 次、测量 5 次。独立部署的写入由 Provider CPU 校验 VMM 池，读回由 Proxy 校验本地数据。所有参与运行的卡均在启动前确认健康且空闲。

| 部署和传输 | 校验结果 |
| --- | --- |
| 同机融合 `device_rdma` | `D2rH`、`rH2D` 各 19/19 |
| 同机独立 VMM + 普通 ACL | `D2rH`、`rH2D`、`H2rH`、`rH2H` 各 19/19 |
| 同机两卡强制走独立 Device RDMA | `D2rH`、`rH2D` 各 19/19。日志有 AICPU 发送器启用、普通 Host MR 注册、两端 RDMA 建链及 64 MiB Provider 校验。 |
| 双机独立 VMM + Host RoCE 实验 | `D2rH`、`rH2D` 各 19/19，Provider 未打开 NPU。 |
| 双机融合、双机独立 Device RDMA | 第二节点的健康卡都在使用，唯一空闲卡为 Critical。两组待实机测量。 |

下表单位为 GB/s，成对数值的顺序是 `D2rH / rH2D`。 [19 档完整结果](memfabric-pr-1824-a2-benchmark.csv)

| 块大小 | 同机融合 | 同机独立 ACL | 同机强制 Device RDMA | 双机 Host RoCE 实验 |
| --- | ---: | ---: | ---: | ---: |
| 64 KiB | 0.716 / 0.654 | 0.908 / 0.834 | 0.388 / 0.394 | 0.067 / 0.059 |
| 2 MiB | 11.365 / 11.246 | 10.932 / 11.377 | 5.352 / 5.032 | 0.112 / 0.112 |
| 64 MiB | 17.017 / 22.108 | 20.288 / 22.516 | 5.693 / 4.271 | 0.112 / 0.112 |

64 MiB 的同机 `H2rH / rH2H` 为 6.309 / 6.218 GB/s。双机列测的是两端 Host RNIC 的实验路径，数据经 Host RoCE WRITE 双向传输。64 MiB 仅计网卡传输为约 0.119 GB/s，使用的是 1 Gb/s 口。实验的单边 Host RoCE READ 用 1 KiB 分段可到 32 MiB，64 MiB 留有 `local protection error`。本轮双向 19 档用的是反向 WRITE 回传。

原始 stdout/stderr、JSON、退出码、打包与安装日志、运行前后卡况分别在两台机器的原始日志包中保留。公开 CSV 来自四组 JSON 的性能字段。

AArch64 DEBUG UT 共通过 72 个用例。Provider/RDMA 组 8 个，Host SHM、连接型内存段、Provider NUMA 和 HAL 组 64 个。新增用例覆盖 A2 中转读写的逻辑偏移与不同 Proxy rank 的中转区隔离。

最终提交 `a38350dd7` 重新打包、安装并安装 A2 kernel 后，复测同机独立 ACL 四个方向与同机强制独立 Device RDMA 两个方向，均通过 `256B:64M` 全部 19 档。72 个相关 UT 也在该提交上全部通过。

## 复现独立部署

### 1. 编译、安装、安装 A2 kernel

在需要跑原生 benchmark 的每个节点用同一 PR 源码和 CANN，使用独立安装目录。先用 `npu-smi info` 确认卡健康且空闲。安装 CANN 自定义算子时使用实验自己的 CANN 目录和 OPP 路径。

```bash
source "$CANN_HOME/set_env.sh"
bash script/build_and_pack_run.sh
bash output/memfabric_hybrid-*.run --install-path="$INSTALL_PREFIX"
source "$INSTALL_PREFIX/memfabric_hybrid/set_env.sh"
mfcli kernel install --soc-version A2
mfcli kernel info
```

当前 `mfcli benchmark bm` 命令行需要测试适配才能构造独立角色。适配将 group 0 设为 Proxy、group 1 设为 Provider，并在写入前清理 Provider 目标区，写完用 CPU 对实际 VMM 映射校验。它也将外部 HBM 缓冲的初始化改为本环境可用的方式。将补丁应用到隔离安装里的 Python 包。 [mfcli standalone 验证补丁](memfabric-pr-1824-standalone-mfcli.patch)

```bash
pkg=$(python3 -c 'import pathlib, memfabric_hybrid as mf; print(pathlib.Path(mf.__file__).parent)')
(cd "$pkg" && patch -p1 < "$BENCHMARK_PATCH")
```

直接用 BM API 时，两组调用 `bm.initialize` 加入同一个 store，指定不同 rank。两组均以 `HOST_SHM | DEVICE_RDMA` 调用 `bm.create2`，用相同的 `max_dram_size` 并启用 56-bit GVA。Provider 的 `local_dram_size` 设为实际池大小，Proxy 设为 0。Proxy 注册外部 HBM 缓冲，通过 Provider 的 DRAM 槽位 GVA 做拷贝。实验使用 1 GiB 的 Provider 池。

### 2. 同机

`ASCEND_RT_VISIBLE_DEVICES` 填两张已检查的物理卡，`--device 0,1` 使用对应的逻辑编号。同步服务使用 `--ip` 的端口加 1，Provider 控制端口单独选。

```bash
export ASCEND_RT_VISIBLE_DEVICES="$IDLE_CARD_1,$IDLE_CARD_2"
export MF_HYBM_RDMA_USE_HCOMM=0 MEMFABRIC_PROVIDER_PORT=28989
set -o pipefail
mfcli benchmark bm --protocol host_shm:device_rdma \
  --ip tcp://127.0.0.1:28982 --device 0,1 \
  --direction D2rH,rH2D,H2rH,rH2H --block-size 256B:64M \
  --batch-size 1 --warmup-count 2 --copy-count 5 --log=0 \
  --result same-host-standalone.json 2>&1 | tee same-host-standalone.log
```

同机融合对照使用 `--protocol device_rdma --direction D2rH,rH2D` 和另一组空闲端口，其他计时参数一致。

### 3. 双机原生 Device RDMA

两端各选一张健康空闲的卡。Proxy 运行 `--group 0` 并拥有配置服务 IP，Provider 运行 `--group 1`。双方的容器需能访问配置服务的两个 TCP 端口及 Provider 对外通告的 TCP 控制地址；设备 RDMA 网络也须可达。本次同机仿真和双机 Host RoCE 实验使用了 host 网络。每台先设置自己的 `ASCEND_RT_VISIBLE_DEVICES`，然后运行下列命令，`GROUP` 分别填 `0` 和 `1`。

```bash
export MF_HYBM_RDMA_USE_HCOMM=0 MEMFABRIC_PROVIDER_PORT=28989
set -o pipefail
mfcli benchmark bm --protocol host_shm:device_rdma \
  --ip "tcp://$PROXY_HOST:28982" --group "$GROUP" --device 0 \
  --direction D2rH,rH2D --block-size 256B:64M \
  --batch-size 1 --warmup-count 2 --copy-count 5 --log=0 \
  --result "dual-host-group-$GROUP.json" 2>&1 | tee "dual-host-group-$GROUP.log"
```

确认两端均以 0 退出。Provider 应记录 MR 注册、RDMA 建链和 `Provider CPU verified 67108864 bytes`。Proxy 应记录 RDMA 建链、读回校验完成及 19 档性能行。双机融合对照仍用相同的两组参数，将传输协议改为 `device_rdma`。

只有一台可用机器时，可在两卡上分别启动 `--group 0` 与 `--group 1`，让 Provider 的 BM store 连接通过另一个回环地址上的 TCP 转发到 Proxy store。具体做法是保持两组 benchmark `--ip` 为 `127.0.0.1:<端口>`，在 `127.0.0.2:<另一个端口>` 启动转发，仅将 Provider 的 `bm.initialize` 参数改为转发地址。它让同机识别选中远端分支，RDMA 载荷随后走两张 NPU 的设备网络。两端的建链日志和 Provider 校验行用于确认选中的路径。
