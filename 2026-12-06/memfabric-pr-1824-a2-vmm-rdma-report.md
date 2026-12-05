# MemFabric Hybrid PR 1824 · A2 VMM Provider 与 RDMA 验证报告

验证日期为 2026-12-06。审查和实验均基于 [PR 1824](https://gitcode.com/Ascend/memfabric_hybrid/pull/1824) 的 `5abeecada1acd52d45fc4c51c4a0a9cf4323a389`。发布报告前通过 Git 远端确认 PR head 仍是该提交。

## 结论

- **PR 1824 当前没有实现 VMM Provider 的中转方案。** 原生独立部署会尝试直接注册 Provider 的 VMM DRAM。仓库已有 `DataOpDeviceRDMA` 交换区，但独立部署的 Provider 注册流程依然把 VMM 池本身交给 `RdmaProviderDevice::RegisterMemory`。设置 `MF_HYBM_RDMA_SWAP_SPACE_SIZE` 不会切换这条流程。
- **直接 Device RDMA 在本次 A2 环境止于设备映射和 MR 注册。** `HalMemMap` 能建立 Host 映射。给 NPU 设置读写权限返回 `65534`，跳过授权后直接调用 `RaRegisterMR` 返回 `128102`。此时 Provider 尚未对外发布可用的 MR。
- **VMM Provider 的同机和双机读写已有通过的方案。** 同机由 Proxy 导入同一批 VMM 物理页，使用普通 ACL 拷贝。双机实验用 Host RoCE 注册两端的普通 DRAM 中转区，数据最终仍读自或写入 Provider 的 VMM 池。双机中转使用隔离的 `mfcli benchmark` 实验适配器，需另行集成到 PR 才能成为产品能力。

## PR 1824 的现有路径

| 位置 | 当前行为 |
| --- | --- |
| `HybmConnBasedSegment::UsesVmmProviderPool` | `HOST_SHM + DEVICE_RDMA` 的 Provider / Proxy 组合启用 VMM 池 |
| `HybmConnBasedSegment::CreateProviderPool` | 使用 `MEM_HOST_SIDE + MEM_HUGE_PAGE_TYPE + MEM_DDR_TYPE` 分配 Host DRAM，预留并映射 VA，再导出共享句柄 |
| `MemEntityDefault::ReserveMemorySpace` | 直接把 Provider 池的 Host VA、长度和 GVA 基址给 `providerServer_->RegisterMemory`。注册失败会让初始化返回错误 |
| `RdmaProviderDevice::RegisterMemory` | 固定选择 `MrMapping::VmmAccess`。先对同一 VA 调 `HalMemSetAccess(MEM_DEV_SIDE, READWRITE)`，再将这个 VA 填进 `HccpMrInfo.addr` 调 `RaRegisterMR` |
| `RdmaProxyTransportManager` | Proxy 使用 Provider 发布的设备地址基址和 `rkey`。按 GVA 槽内偏移计算远端地址，发起实际 RDMA |

上述路径需要 Provider 的同一个 VA 能在设备侧用于 MR 注册。PR 中的 `MrMapping::HostRegister` 分支可以为普通 Host 内存取得设备地址，但 VMM Provider 没有使用该分支。公开 HAL 接口也明确排除了对 VMM VA 调用 `halHostRegister`。 [HAL 接口说明](https://gitcode.com/cann/driver/blob/master/pkg_inc/ascend_hal_base.h#L2612)

`HOST_SHM` 与 Host RDMA 的组合在该提交的参数检查中也会被拒绝。因此，双机实验适配器的 Host RoCE 路径和 PR 自带的 `HOST_SHM + DEVICE_RDMA` 是两套实现。

## 直接注册为什么失败

### 设备侧路径

1. Provider VMM handle 持有 DRAM 物理页。`HalMemMap` 建立进程的 Host VA 映射。实测 `HalMemGetAccess` 对 Host 返回权限 `0x3`，对 NPU 返回 `0x0`。
2. `HalMemSetAccess` 尝试让指定 NPU 使用该 VMM VA。公开驱动源码对 Host 所有的 VMM 页建立设备映射时检查 HCCS 能力，缺少该能力会返回 `-EOPNOTSUPP`。这个分支和本次 PCIe A2 的返回值相符。 [驱动的 VMM 访问能力检查](https://gitcode.com/cann/driver/blob/master/src/sdk_driver/svm/v2/master/pmaster/svm_vmm_access_master.c#L457)
3. 跳过 `HalMemSetAccess` 后，应用依然只有 Host VA。把它直接传给 HCCP，`RaRegisterMR` 失败。默认 VA、普通页、大页、NUMA 变体和 `HOST_UVA` 均未获得 NPU 访问权限。另一个实验用 `REMOTE_MAP` 成功预留固定 VA 并映射，Device RDMA 注册结果仍相同。

对应原始日志摘录，已省略进程号、地址和时间：

```text
location=host get_access_ret=0 flags=0x3
location=device get_access_ret=0 flags=0x0
Fixed remote VMM experiment ... flags=512 reserve result=0
RDMA provider HalMemSetAccess failed ... ret=65534
provider RaRegisterMR failed ... ret=128102
RaHdcTypicalMrReg ... ra hdc message process failed ret(-13)
```

普通 DRAM 的对照给出了可用路径。同一环境下，A2 AICPU + RDMA offload 先用 `memfd_create` / `mmap` 创建 Host 池，再用 `HalHostRegister` 得到设备地址并注册 MR。两张卡都从对方的池读回 256 B，逐字节校验成功。在此环境里，ACL 和 HCCP 能操作各自支持的地址，出现差异的是 VMM 页的设备映射与注册方式。

### Host 网卡直接注册路径

Host RNIC 使用常规 `ibv_reg_mr` 时也有独立的限制。对同一网卡和同样大小的内存，普通匿名内存能注册，VMM Host VA 返回 `EFAULT`。VMM 映射在 `/proc/self/smaps` 中带 `VM_IO | VM_PFNMAP`；Linux 常规 RDMA 注册通过 `pin_user_pages_fast` 固定用户页，页表检查会拒绝这类 VMA。 [Linux RDMA 注册实现](https://github.com/torvalds/linux/blob/v6.6/drivers/infiniband/core/umem.c#L200) · [Linux VMA 检查](https://github.com/torvalds/linux/blob/v6.6/mm/gup.c#L969)

Host VMM 共享句柄可以在同机按 Host ID 导入。尝试用 NPU device ID 导入返回 `8`，`FABRIC` 和 `POSIX` 导出也没有提供可用的 RDMA 注册入口。当前 Driver 和 CANN 均缺少 Host VMM 的 DMA-BUF 导出接口。较新的 CANN 增加了 `ACL_DEV_ATTR_HOST_ALLOC_DMA_BUF_SUPPORTED`。如果将来底软对目标内存报告支持，仍需实际验证导出的 FD 是否能供目标 RNIC 注册。 [CANN DMA-BUF 接口](https://gitcode.com/cann/runtime/pull/6075)

## 为什么同机 ACL 能用

同机 Proxy 用 Host ID 导入共享句柄，在自己的进程里建立 Host VA，映射 Provider 的同一批 DRAM 物理页。`D2rH`、`rH2D` 分别按 ACL 的 D2H、H2D 语义传入该地址。公开驱动的拷贝实现可以从 Host 进程页表取得物理页，再为搬运设备建立 DMA 地址。这个路径无需先把原始 Host VA 加进 NPU 的设备地址转换上下文。 [驱动拷贝时的 DMA 地址构造](https://gitcode.com/cann/driver/blob/master/src/sdk_driver/svm/v2/master/pmaster/devmm_proc_mem_copy.c#L2013)

实机直接调用 `drvMemcpy`，在设备权限仍为 `0x0` 时完成了双向 64 KiB 校验。普通 ACL 的 `D2rH`、`rH2D`、`H2rH`、`rH2H` 各通过了 `256B:64M` 的 19 档测试。用同一个 Host VA 直接填 AICPU SDMA 描述符，以及强制走 D2D SDMA 的对照均失败。由此可区分 Host 地址上的普通拷贝和同一虚拟地址的设备侧直访。

同机通过的实验版本使用 Host ID 导入与 Host 语义的 ACL 路径，并隔离了 Provider 直接 MR 初始化。原始 PR 的默认组合仍会在前述 MR 初始化步骤遇到阻塞。

## 双机中转怎么做

实验以双机 A2 为目标。一台以空闲 NPU 的 HBM 做 Proxy。另一台不打开 NPU，通过 HAL VMM 分配并映射 Provider DRAM。两端各分配普通 Host DRAM 中转区，并在 Host RNIC 上独立注册 MR。

```text
写入 D2rH
Proxy HBM → ACL D2H → Proxy 注册中转区
  → Host RoCE RDMA WRITE → Provider 注册中转区 → CPU memcpy → Provider VMM 池

读回 rH2D
Provider VMM 池 → CPU memcpy → Provider 注册中转区
  → Host RoCE RDMA WRITE → Proxy 注册中转区 → ACL H2D → Proxy HBM
```

读方向由 Proxy 发控制请求，Provider 把指定区间从 VMM 池拷入中转区，再主动用反向 RDMA WRITE 回传。TCP 传递控制信息，数据载荷经 RoCE 传输。写方向在 RDMA 完成之后把数据提交到 VMM 池，然后由 Provider 逐字节校验。读方向由 Proxy 对目标 HBM 内容校验。

IPv6 链路本地 GID 上双向通过。`256B:64M` 的 19 档每方向全部通过。单边 RDMA READ 另做过复测，用 1 KiB 分段通过到 32 MiB，64 MiB 仍有 `local protection error`。双向 WRITE 的完整结果和这项 READ 限制应分别理解。

## 性能与验证范围

实验使用 Ascend 910B3、CANN 9.2.1 和驱动 26.2.rc1.b020。板卡工具上报驱动和固件兼容状态为 `NOK`。直接注册失败的结论限定在已验证的软件和硬件组合。参与运行的 NPU 均在启动前通过健康和空闲检查。双机融合组需要 Provider 侧可用的 NPU，该节点当时没有健康空闲卡，因此缺测。

性能实验用 `256B:64M`、每批 1 块、预热 2 次、测量 5 次，两个方向均校验数据。单位为 GB/s，每格按 `D2rH / rH2D` 排列。

| 块大小 | 同机融合 `device_rdma` | 同机独立 VMM + ACL | 双机独立 VMM + Host RoCE |
| --- | ---: | ---: | ---: |
| 64 KiB | 0.710 / 0.653 | 0.246 / 0.260 | 0.068 / 0.060 |
| 2 MiB | 11.714 / 10.796 | 5.489 / 5.993 | 0.112 / 0.112 |
| 64 MiB | 23.645 / 23.597 | 15.864 / 23.343 | 0.112 / 0.112 |

双机列计入中转与控制往返。64 MiB 时仅计 RDMA 提交到完成是 0.119 / 0.119 GB/s。两端实际使用的 Host RoCE 口为 1 Gb/s，0.119 GB/s 约为线速的 95%。单机融合、单机独立和双机独立使用的传输路径各有差异，表中数值是实际部署组合的测量，适用于判断该环境下的可用路径和瓶颈。原始日志和 JSON 保存在实验工作区，本报告引用脱敏后的关键输出。

## 建议如何改 PR

保留 VMM 作为 Provider 的数据池。针对当前 A2 独立部署，如果需要把已验证的中转路径纳入产品代码，可以从 **Host RoCE + 普通 Host MR** 开始。它可以在 Provider 不打开 NPU 的情况下工作。如果产品要求沿用 **Device RDMA**，可以在 Provider 添加预注册 HBM 中转区，局部通过 ACL 在 HBM 与 VMM DRAM 间搬运。该方案需要 Provider 侧 NPU，目前尚无真实双机验证。

两种中转方案都需要在 Provider 协议中体现数据提交语义：

1. 启动时分别维护 VMM 池和中转 MR 的地址、容量、偏移及生命周期。发布的是中转区的 RDMA 描述符，逻辑地址仍对应 VMM 池。
2. 读请求到达后，先把对应 VMM 区间准备到中转区，再发送数据或发布可读状态。写操作在 RDMA 完成后将中转区提交到 VMM 池，再报告逻辑写成功。
3. 按请求管理中转区占用。取消、超时、失败或并发写入都应遵循同一套释放和提交顺序，避免中转区覆盖尚未完成的请求。
4. 同机仍可使用导入后的 Host 映射与 ACL。直连模式则需要确认设备映射或 Host DMA-BUF 导出、MR 注册和双向数据校验都成功。

现有 `MF_HYBM_RDMA_SWAP_SPACE_SIZE` 可以参考其注册和资源管理代码。独立部署还需要 Provider 侧的中转描述符、请求与完成协议，才能把对端接收或写入的中转数据落实到 VMM 池。
