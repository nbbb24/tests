# A2 上 Host VMM 共享池的 RDMA 直注册排查

**2026-12-14 实测** · Ascend 910B3，物理卡 4，HDK 26.3.0.b071，Firmware 9.2.0.3.202，CANN 9.2.1。

## 结论

**A2 上，Host VMM 的设备授权成功了，但 RDMA 注册时找不到覆盖该地址的 VMA。** 对同一个 `0x70000000000`，`halMemSetAccess` 返回 0，Device 权限变为 `0x3`。随后 `RaRegisterMr` 返回 `128102`。Device 日志最早明确报错的是 `devmm_svm_check_addr_valid:364` 的 `Can not find vma`。Provider、Proxy 各打印 134 条 VMA，覆盖该地址的条目均为 0。普通内存对照前后都注册成功。

**为什么授权成功仍会查不到？** A2 的 PCIe Host UVA 映射走 SVSP（设备影子地址空间），RDMA 注册却先查进程的普通 VMA 表。此次地址在表里找不到，校验函数直接报错返回，未回退查询 SVSP。同一进程授权前后，Device 权限从 `0x0` 变为 `0x3`，但查表打印的 134 条区间逐项相同。这个结论由[同进程对照和 Device 模块分析](#同进程对照与-device-模块证据)共同支持，范围限于本机 b071 的这条路径。HCCS 只做代码对比。

| 证据 | 可以确认的事实 |
|---|---|
| [Host 进程映射](#host-映射何时出现) | `aclrtSetDevice` 后，Host 已有覆盖 7–8 TiB 的 VMA。 |
| [设备侧查表](#设备侧查找的地址表) | Device 打印的两组各 67 条记录都在 16–32 TiB 内，未覆盖 7 TiB。 |
| [PCIe 与 HCCS 流程和代码](#pcie-与-hccs-如何登记-host-uva) | Host 与 Agent 分别维护段表。Agent 的追加条件可以解释为什么两端记录可能不同。 |
| [注册日志](#setaccess-模式的原始实测) | 失败从 Device 地址校验传到 Peer Memory、hns3 和 HCCP。 |

以下三组对照中，默认地址组只观测到 `Acquire error`，上述 VMA 结论仅适用于两组明确打印 `Can not find vma` 的 Host UVA 实验。

## 地址预留与设备授权对照

在同一张 A2 卡上分别改变 `halMemAddressReserve` 的 flag 和是否调用 `halMemSetAccess`。三组均使用 CPU 完成 64 KiB 跨进程读写校验，随后直接注册 2 MiB。未执行 ACL 拷贝、建链或网络传输。下表地址为本次实际返回值。

| 接口与参数 | 默认地址，尝试授权 | Host UVA，跳过授权 | Host UVA，正常授权 |
|---|---|---|---|
| `halMemCreate` · Provider | 2 MiB，Host，返回 0 | 2 MiB，Host，返回 0 | 2 MiB，Host，返回 0 |
| `halMemImportFromShareableHandleV2` · Proxy | 0 | 0 | 0 |
| `halMemAddressReserve` · flag | **`0x0`** | **`0x400`** | **`0x400`** |
| 预留长度、对齐、指定地址 | 1 GiB、0、NULL | 1 GiB、0、NULL | 1 GiB、0、NULL |
| 预留返回值 | 0 | 0 | 0 |
| 返回 VA，也是 MR 起始地址 | `0x12c180000000` | `0x70000000000` | `0x70000000000` |
| `halMemMap` · 长度、偏移、flag | 2 MiB、0、0 | 2 MiB、0、0 | 2 MiB、0、0 |
| 映射返回值 | 0 | 0 | 0 |
| `halMemGetAccess` · 初始 Host / Device | `0x3 / 0x0` | `0x3 / 0x0` | `0x3 / 0x0` |
| `halMemSetAccess` · Device 读写，count=1 | **65534，继续注册** | 未调用 | **0** |
| 注册前 Device 权限 | `0x0` | `0x0` | `0x3` |
| `RaRegisterMr` · 长度、access | 2 MiB、7 | 2 MiB、7 | 2 MiB、7 |
| Provider 注册返回值 | **128102** | **128102** | **128102** |
| Proxy 注册返回值 | **128102** | **128102** | **128102** |
| 两端普通内存注册（前 / 后） | 0 / 0 | 0 / 0 | 0 / 0 |

三组的 `halMemCreate` 均使用 `page=1`、`memory=1`、`flag=0`。普通内存对照使用匿名 `mmap`，经 `halHostRegister(flag=3, deviceId=4)` 得到 DVA `0x6ffffc00000`，按相同长度和权限注册。两端各做一次前置和后置对照，共 12 次，全部成功。

| 日志位置 | 默认地址，尝试授权 | Host UVA，跳过授权 | Host UVA，正常授权 |
|---|---|---|---|
| `devmm_svm_check_addr_valid:364` | 未观察到该行 | Can not find vma | Can not find vma |
| `devmm_check_addr_valid:87` | Acquire error | Acquire error | Acquire error |
| `svm_peer_mem_acquire:173` | acquire err | acquire err | acquire err |
| `hns3` 获取 umem | -14 | -14 | -14 |
| `RaHdcTypicalMrReg:845` | -13 | -13 | -13 |

默认地址组最早观察到的是 `Acquire error`。缺少 VMA 报错不足以证明该组已通过 VMA 校验，也不能据此认定三组根因相同。

**参数范围**　[HDK 头文件](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/pkg_inc/ascend_hal_define.h#L837) 定义了 `MEM_RSV_TYPE_HOST_UVA = 1 << 10 = 0x400`。本次未测 `DEVICE_SHARE`（`0x100`）和 `REMOTE_MAP`（`0x200`）。[公开驱动参数校验](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/ascend_hal/svm/v2/devmm/devmm_svm.c#L6238) 要求这两种模式指定地址，且不能与 Host UVA 组合。

**复现范围**　上述对照临时调整了 Demo 的执行流程，授权失败后仍尝试注册。下方原脚本的 `setaccess` 模式会检查授权并进行 ACL 拷贝，`hostregister` 模式会尝试转换地址。两种模式都不能直接复现全部三组对照。

## 7–8 TiB 的 Host 映射和设备侧的 134 个 VMA

在 A2 物理卡 4 上复测 `HOST_UVA + halMemSetAccess`。以下分别核对 Host 进程的 Linux 虚拟内存区域（VMA）和设备侧 RDMA 校验时实际查找的 VMA 表。两张表的用途和覆盖范围不同。

### 地址范围与源码对照

以下区间左闭右开，单位为 TiB。链接固定到公开驱动 `abcc7d1f`。地址宏按本次 A2 非 ASAN 配置解释，实际分支以实机 HDK 26.3.0.b071 为准。**只有 [16, 24) 是普通 SVM 基础窗口**，[24, 32) 由本机的双页表偏移推得。两者都不能当作全部 MR 的合法地址集合。

| 地址或区间 | 源码和计算依据 |
|---|---|
| `0x6ffffc00000` | 普通页 [halHostRegister 的 V2 模式](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/pkg_inc/ascend_hal_define.h#L927) 本次返回的 DVA，低于 7 TiB 起点 4 MiB。驱动[记录映射返回的 dst_va](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/master/pmaster/svm_master_remote_map.c#L483)。这个数值不是固定地址边界。 |
| [7, 8) | [DEVMM_DEFAULT_HOST_UVA_START](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/command/ioctl/svm_define.h#L94) = `0x70000000000`，[DEVMM_HOST_PIN_SIZE](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/command/ioctl/svm_define.h#L112) = `0x10000000000`。[驱动按互联类型选择起点](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/master/pmaster/msg/svm_device_msg_client.c#L126)，[范围判断](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/command/ioctl/svm_define.h#L317) 要求 VA 小于结束地址。 |
| [8, 9) | 同一配置下，HCCS 分支使用 [DEVMM_HCCS_HOST_UVA_START](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/command/ioctl/svm_define.h#L95) = `0x80000000000`，长度同为 1 TiB。这是源码分支，本次 PCIe 实验未使用。 |
| [16, 24) | [DEVMM_SVM_MEM_START](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/command/ioctl/svm_define.h#L98) = `0x100000000000`。[DEVMM_SVM_MEM_SIZE](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/command/ioctl/svm_define.h#L114) = (1ULL << 37) × [64 个物理设备槽位](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/command/ioctl/svm_define.h#L57) = 8 TiB。[基础区间判断](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/command/ioctl/svm_define.h#L312) 和 [Host 初始化参数](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/master/comm/svm_master_mem_mng.c#L140) 均使用这两个宏。 |
| [16, 18) 内的 DVPP 条目 | [DVPP 宏](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/command/ioctl/svm_define.h#L145) 和 [逐设备区间判断](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/common/svm_mmu_notifier.c#L95)。每槽预留 32 GiB，表内每条仅覆盖 16 GiB。 |
| [18, 18.25) 与 [18.25, 18.75) | [只读区和设备只读区定义](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/command/ioctl/svm_define.h#L153)。前者为 64 × 4 GiB，后者为 64 × 8 GiB。 |
| [18.75, 24) | [DEVMM_NORMAL_ADDR_START 与 SIZE](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/command/ioctl/svm_define.h#L168)。起点为 `0x12c000000000`。默认预留返回的 `0x12c180000000` 比起点高 6 GiB，落在第 66 条。 |
| [24, 32) | [偏移查询枚举](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/pkg_inc/ascend_hal_define.h#L958)、[HAL 查询实现](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/ascend_hal/svm/v2/devmm/devmm_svm.c#L3308)、[减去偏移再校验的逻辑](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/common/svm_mmu_notifier.c#L183)。本机查询值为 8 TiB，逐条比对也得到 8 TiB。此处 `0x80000000000` 是偏移量，和 HCCS 的地址起点含义不同。 |

**地址如何进入校验。** [公开版 devmm_get_addr_type](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/common/svm_mem_query.c#L23) 在普通 SVM 基础窗口外还会[查动态地址树](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/common/svm_dynamic_addr.c#L205)。[页大小查询](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/common/svm_mem_query.c#L181) 与[地址校验](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/common/svm_mem_query.c#L55) 都按分类分流。进入静态 VMA 查找时，[匹配条件](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/common/svm_mem_mng.c#L89) 为 `vm_start <= vaddr && vaddr < vm_end`。设备侧 134 条记录来自本次日志，公开的 Host 初始化函数不能证明设备端具体创建过程。

实机 b071 的 `/usr/local/Ascend/driver/kernel/svmdrv/common/svm_mem_query.c:35–42` 比上述公开版本多出 Host UVA 分类。下面摘录进程查找成功时的关键判断，省略外围代码。

```c
struct devmm_svm_heap *heap = devmm_get_heap_by_va(svm_proc, addr);
*addr_flag = ((heap != NULL) && (heap != svm_proc->host_pin_heap))
    ? DEVMM_SVM_ADDR : DEVMM_SHM_ADDR;
```

[按 VA 查堆](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/common/devmm_common.c#L510) 优先选有效索引堆，未命中才回退到默认堆。[两类堆的注释](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/common/devmm_dev.c#L920) 区分 `SUB_RESERVE_TYPE` 和 `SUB_HOST_TYPE`。[VMM 映射的范围校验](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/master/comm/svm_master_mem_map.c#L398) 要求前者。

### Host 映射何时出现

在探针进程内逐步读取 `/proc/self/maps`。在 `aclInit`、`halGetHostID`、`drvDeviceGetIndexByPhyId` 后均未发现 7–8 TiB 映射。调用 `aclrtSetDevice` 后首次出现以下条目，Provider 和 Proxy 在预留、映射及授权后也都能看到它。

```text
70000000000-80000000000 rw-s 00000000 00:d6 63 /dev/davinci_manager
```

这里预留了 1 TiB 虚拟地址空间。本次只创建 2 MiB 物理内存。驱动的 [devmm_set_host_uva_range](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/master/pmaster/msg/svm_device_msg_client.c#L116) 把 Host UVA 作为独立区间追加到 `mmap_para.segs[]`，并把起始地址发给设备。HAL 在 [devmm_svm_map](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/ascend_hal/svm/v2/common/devmm_svm_init.c#L296) 中逐段调用 [mmap](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/ascend_hal/svm/v2/common/devmm_svm_init.c#L168)，Linux 内核创建 VMA，驱动再[保存 VMA 指针](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/common/svm_module_ops.c#L162)。发送起始地址并不能证明设备侧也创建了相同的 VMA。

### 设备侧查找的地址表

探针没有直接调用 `find_vma`。两次 MR 注册失败时，[devmm_find_vma_proc](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/common/svm_mem_mng.c#L105) 自动打印了查找表。按设备侧 `hccp_ra` 线程分组，Proxy、Provider 各有 134 个不同索引，均为 0–133，无缺号。两张表中与 `[7, 8) TiB` 相交的条目均为 **0**。

| 与驱动常量对应的分区 | 第一组索引 | 第一组范围（TiB，右端不含） | 第二组索引 | 第二组范围（TiB，右端不含） | 每组条目 |
|---|---:|---|---:|---|---|
| DVPP | 0–63 | [16, 18) 内分布 | 67–130 | [24, 26) 内分布 | 64 × 16 GiB，步长 32 GiB |
| 只读 | 64 | [18, 18.25) | 131 | [26, 26.25) | 1 × 256 GiB |
| 设备只读 | 65 | [18.25, 18.75) | 132 | [26.25, 26.75) | 1 × 512 GiB |
| 普通区 | 66 | [18.75, 24) | 133 | [26.75, 32) | 1 × 5376 GiB |

- [驱动地址定义](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/command/ioctl/svm_define.h#L94) 将普通 SVM 基址设为 16 TiB，单组跨度为 128 GiB × 64 = 8 TiB。[分区大小](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/command/ioctl/svm_define.h#L145) 与这次日志一致。每组 67 条，两组共 134 条。DVPP 各段之间有间隙，实际合计覆盖 **14 TiB**。
- 对每一个索引 i（0–66），第 i+67 条的起止地址都比第 i 条高 8 TiB。实机 `halMemCtl(CTRL_TYPE_GET_DOUBLE_PGTABLE_OFFSET)` 返回 0，输出 `0x80000000000`（8 TiB）。这与[双页表偏移校验](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/common/svm_mmu_notifier.c#L183) 一致。尚未取得设备端生成这 134 条记录的函数实现。
- 默认 flag 的 VA `0x12c180000000` 落在第 66 条内，仍注册失败。地址落入区间本身不足以保证 MR 成功。

### 为什么 ACL 能拷贝，Host UVA 仍注册失败

实机驱动报告 `support_mem_host_uva=1`。b071 的 `svmdrv/pmaster/svm_vmm_access_master.c` 第 673 行要求非 HCCS 的 D2H 授权使用 Host UVA，第 411 行对 PCIe 的 Host UVA 调用 `svm_vmm_access_dma_map_d2h`，再调用 `svm_vmm_access_va_map_remote`。本次 Proxy 的 64 KiB H2D、D2H 均通过。MR 直注册则在设备侧查找 `0x70000000000` 时失败。现有证据不能区分设备侧应补建 VMA，还是应走单独的地址校验路径。

### PCIe 与 HCCS 如何登记 Host UVA

**本次报错发生在 A2 的 PCIe 路径。** Host 进程有覆盖 7–8 TiB 的 VMA，Device 在注册 MR 时查到的 134 条记录却都不覆盖这个区间。要解释这个差异，需要分开看地址空间初始化和随后发起的 MR 注册。HCCS 仅作源码对照，未实测其注册结果。

#### SVM 和 UVA 是同一级概念吗

**SVM 管内存，UVA 描述地址。** 昇腾驱动的 [SVM（Shared Virtual Memory，共享虚拟内存）](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/ascend_hal/svm/README.md#L5) 是负责内存申请、映射、查询和共享的模块。UVA（Unified Virtual Address，统一虚拟地址）让 Host 和 Device 可以用相同的地址值引用一块内存。两侧仍可分别建立映射，权限也可以不同。

文中有两个容易混淆的用法。说 **SVM 模块** 时，指整套内存管理逻辑。说 **普通 SVM 区间** 时，特指本机的 16–24 TiB 基础窗口。只有在比较地址区间时，才把普通 SVM 窗口和 Host UVA 窗口并排列出。[驱动的范围判断](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/command/ioctl/svm_define.h#L331) 同时考虑这两个区间。

```c
static inline bool devmm_va_is_in_svm_range(unsigned long long va)
{
    return devmm_is_in_mapped_range(va) || devmm_is_in_host_pin_range(va);
}
```

例如 `0x70000000000` 落在 PCIe Host UVA 窗口中。它能通过上面的范围判断，接下来仍要检查具体进程的映射记录。

**PCIe 有普通 VMA 表，缺的是表中覆盖这段 Host UVA 的条目。** 两种互联方式都使用 `svm_proc` 管理进程信息。下表只比较 Device 侧，Host 进程自己还有一份独立的映射记录。

##### Device 侧 svm_proc 树状结构

```text
HCCS                          PCIe
svm_proc                      svm_proc
├── vma[]                     ├── vma[]
│   ├── 普通 SVM              │   ├── 普通 SVM
│   └── Host UVA              │   └── 其他普通 VMA
│                             │
└── mm                        └── mm
                                  └── SVSP
                                      └── Host UVA
```

左侧展示 HCCS 静态区间校验通过后的登记路径。右侧展示本次 A2 的 PCIe 路径，MR 查询的是上方的 `vma[]`，Host UVA 映射在下方的 SVSP 中。

| Device 侧记录 | HCCS（源码对照） | PCIe（本次 A2） |
|---|---|---|
| `svm_proc->vma[]` 与 `vma_num` | 维护普通 VMA 指针和条目数 | 同样维护，实测 134 条 |
| 这张表中的 Host UVA | 8–9 TiB 加入静态段表，校验成功后登记 | 134 条中有 **0 条**覆盖 7–8 TiB |
| `svm_proc->mm` | 指向普通进程地址空间 | 同样指向普通进程地址空间，可通过 `svm_svsp_of_mm()` 取得关联的影子空间 |

在本机 Device 的 `svm.ko` 中，`svm_svsp_bind_core` 调用 `mm_alloc` 创建影子地址空间，`svm_svsp_of_mm` 读回保存的指针。`drv_devmm.ko` 中的 `devmm_get_mem_side` 会先取影子空间再调用 `find_vma`。本次 MR 校验走的是另一条路径，普通表未命中后就返回了。此处依据模块静态分析，未直接读取运行中进程的影子页表。

#### 普通 VMA 与 SVSP 的区别

理解这次失败，先分清**地址在哪个空间建立映射**，以及 **MR 校验去哪里查地址**。VMA 是描述一段虚拟地址范围的内核对象，SVSP 是供设备使用的影子地址空间。下表比较的是普通进程地址空间中的 VMA 登记流程与 SVSP 映射流程。两者可以在同一个进程中并存。

| 对比项 | 普通进程地址空间中的 VMA | SVSP 影子地址空间 |
|---|---|---|
| 管理什么 | Linux 用 VMA 描述一段地址的起止边界和权限。驱动用 `svm_proc->vma[]` 保存选定区域的指针。 | 设备通过 SMMU 使用的地址映射。PASID 标识对应的进程地址空间。 |
| 初始化时做什么 | 按 `mmap_para.segs[i]` 给出的地址和长度，在进程 `mm_struct` 中查找并校验已有 VMA，成功后保存到 `svm_proc->vma[i]`。 | `svm_svsp_mmap` 按 PASID 预留虚拟区间。A2 PCIe 在此预留 7–8 TiB，实际池仅使用其中一部分。 |
| Host UVA 如何处理 | HCCS 的 Agent 分支将 8–9 TiB 加入静态段表，后续登记取决于校验结果。 | PCIe 的 Agent 跳过该追加步骤。授权时，Device 的映射分支通过 `svm_svsp_remap_range` 建立映射。 |
| 本次 MR 如何查找 | `devmm_find_vma_proc` 遍历已登记的区间，判断 `vm_start <= VA < vm_end`。 | 本次校验在普通 VMA 未命中后直接返回，没有转到 SVSP 继续查找。 |

**用同一个地址看两条路径。** A2 上的 `0x70000000000` 在 Host 的 `/proc/self/maps` 中可见。Device 授权时处理的是 SVSP 映射，Device 注册 MR 时先检查普通 VMA。授权前后都查不到该地址，因此即使权限已变为可读写，注册仍失败。

```mermaid
flowchart TD
    subgraph Init["Device 进程初始化 · 两种 Host UVA 处理方式"]
        H["HCCS · 8–9 TiB（代码对照）"] --> S["加入普通静态段表 mmap_para.segs"]
        S --> V["校验成功后保存 VMA 指针"]
        P["PCIe · 7–8 TiB（本次 A2）"] --> T["跳过该段表追加，调用 svm_svsp_mmap"]
    end
    T --> A["A2 授权 · halMemSetAccess"]
    A --> X["svm_svsp_remap_range 更新影子映射"]
    X --> B["设备权限 0x0 → 0x3"]
    B --> R["A2 注册 · RaRegisterMr 提交同一 UVA"]
    R --> C["devmm_find_vma_proc 查普通 VMA 表"]
    C --> F["134 条记录均未覆盖该地址"]
    F --> E["第 364 行报错，未回退查询 SVSP"]
    E --> Z["跳过地址转换，RaRegisterMr 返回 128102"]
```

图中 HCCS 路径止于初始化，未对其 MR 结果作推断。PCIe 的权限、查表和报错来自实测，内部函数调用由[设备模块分析](#同进程对照与-device-模块证据)核对。以下 Agent 文件路径相对于 `/usr/local/Ascend/driver/kernel/svm_agent_host/host/`。

#### 两个分支的代码证据

2026-12-15 复核实机安装包，驱动为 `26.3.0.b071`，固件为 `9.2.0.3.202`。下面摘录同一版本的关键行，省略锁和日志。

**1. 哪个区间会进入 Agent 的静态段表？** `comm_agent/comm/agentmm_channel.c:188–198` 的外层条件只匹配 HCCS 的 8 TiB 起点。PCIe 的 7 TiB 起点不满足该条件。

```c
if (va == DEVMM_HCCS_HOST_UVA_START) {
    // ...
    if (inited_flag == 0) {
        devmm_svm->mmap_para.segs[devmm_svm->mmap_para.seg_num].va = va;
        devmm_svm->mmap_para.segs[devmm_svm->mmap_para.seg_num].size = DEVMM_HOST_PIN_SIZE;
        devmm_svm->mmap_para.seg_num++;
        // ...
    }
    // ...
}
```

**2. 哪个分支会继续初始化 SVSP？** `comm_agent/comm/agentmm_proc_info.c:1250–1263` 在非仿真构建下遇到 HCCS 就返回。PCIe 则把 PASID 交给后续线程。第 1336–1341 行还用 `#ifndef HOST_AGENT` 限定了调用位置。

```c
svm_proc->ssid = svm_get_pasid(svm_proc->devpid, dev_init_process_para->process_id.devid);
// ...
if (DEVMM_HOST_PIN_START == DEVMM_HCCS_HOST_UVA_START) {
#ifndef EMU_ST
    return 0;
#endif
}
task.pasid = svm_proc->ssid;
```

**3. 怎样确认登记和查找的是哪张表？** 以下三行按执行阶段摘录，分别来自 `comm/common/svm_module_ops.c:152,187` 和 `/usr/local/Ascend/driver/kernel/svmdrv/common/svm_mem_mng.c:98`。

```c
// 按段起点在当前进程的 mm 中查找
vma = devmm_find_vma_from_mm(ka_task_get_current_mm(), va);
// 通过标记和范围校验后，保存到调用者传入的 svm_proc->vma
svm_vma[seg_id] = vma;
// 查表时要求地址落在某个已登记区间内
(vaddr >= ka_mm_get_vm_start(vma[index])) && (vaddr < ka_mm_get_vm_end(vma[index]))
```

**区分同名函数。** 实机 `svmdrv/pmaster/svm_master_query.c:53` 是 Host 实现。Device 的同名函数没有随附 C 源码，下文改用设备软件包内的 `drv_devmm.ko` 核对。

#### 从预留区间到 VMA 指针

Host 和 Agent 各自管理地址区间。Host 会把 PCIe 的 7 TiB 起点写进本侧的段表并发送给设备。Agent 的 `comm_agent/comm/agentmm_channel.c:186–198,237` 则只在收到 HCCS 起点时，通过该分支把 Host UVA 追加到本侧段表。PCIe 仍会维护普通 SVM 的 VMA 表。

| 阶段 | 数据结构与操作 |
|---|---|
| 列出要预留的区间 | `mmap_para.segs[i]` 记录第 i 段的起始地址和长度。 |
| 查找已有的 VMA | `comm_agent/comm/agentmm_proc_info.c:1353` 将 `svm_proc->vma` 传给 [devmm_check_and_set_svm_static_reserve_vma](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/common/svm_module_ops.c#L162)。函数按段起点在当前进程的 `mm_struct` 中查找 VMA，校验 SVM 标记和完整起止边界。 |
| 保存指针 | `comm/common/svm_module_ops.c:168–190` 中的 `svm_vma[i] = vma` 把已有 VMA 的指针写入同一索引。此处不分配物理内存。Host PIN 区间校验失败时允许跳过，因此段表有记录也不保证登记成功。 |

#### PCIe 的影子地址空间

[openEuler 的 Ascend 内核补丁](https://mailweb.openeuler.org/archives/list/kernel@openeuler.org/thread/3FULNC3YLX6FBYSK6QP2IYNBBYELIRXR/?sort=thread) 将 SVSP 定义为进程影子虚拟地址空间，供设备通过 SMMU 做地址转换。它允许设备使用与 CPU 普通进程页表隔离的映射。该补丁说明设计原理，实机接口以 b071 为准。

在 `comm_agent/comm/agentmm_proc_info.c:1237–1284` 的 `#ifndef HOST_AGENT` 分支中，驱动获取标识地址空间的 PASID。HCCS 跳过下面的调用，PCIe 通过内核线程执行它。

```c
task->ret = svm_svsp_mmap(DEVMM_HOST_PIN_START, DEVMM_HOST_PIN_SIZE, task->pasid, PROT_READ);
```

这里请求的是从 7 TiB 开始、长度为 1 TiB 的虚拟区间。它发生在进程初始化阶段。随后应用调用 `halMemSetAccess` 时，Host 驱动通过 `DEVMM_VMM_ACCESS_VA_MAP_ID` 发送原始 VA、长度、访问类型和物理地址段（`svmdrv/pmaster/svm_vmm_access_master.c:103–117`）。授权成功只能说明这次请求成功，不能据此推断设备的普通 VMA 表新增了条目。

### 同进程对照与 Device 模块证据

**复测条件。** 2026-12-15 在 A2 空闲物理卡 0 上使用 CANN 9.2.1。先复现默认 `setaccess` 模式，再对内存中的脚本副本做配对实验。与文首卡 4 的 2 MiB 实验分开统计。本轮共享池 512 MiB，MR 注册首段 2 MiB，起点 `0x70000000000`。在原脚本的 `stage("VMM | halMemSetAccess")` 之前额外执行一次 `register_pair(hal, logic.value, va)`，保留授权后的原调用。设备日志过滤条件扩大到全部 `vma` 行。两次注册各自初始化 RA，进程和池保持不变。Proxy 在授权后还通过了 64 KiB 的 H2D、D2H 校验。

| 角色和设备日志中的 hostpid | Device 权限 | hccp_ra 进程号 | 普通 MR 前 / 后 | VMM MR | VMA 条数 | 与 7–8 TiB 相交 |
|---|---|---|---|---:|---:|---:|
| Proxy 3460828 | 0x0 | 18605 | 0 / 0 | 128102 | 134 | 0 |
| Proxy 3460828 | 0x3 | 18628 | 0 / 0 | 128102 | 134 | 0 |
| Provider 3460773 | 0x0 | 18815 | 0 / 0 | 128102 | 134 | 0 |
| Provider 3460773 | 0x3 | 18843 | 0 / 0 | 128102 | 134 | 0 |

按每次打印的 `idx` 对齐 `(vm_start, vm_end)`，四组记录逐项相等。以整数构成字典 `d[idx] = (start, end)`，四组 `sha256(str(sorted(d.items())).encode()).hexdigest()[:12]` 均为 `a4d82a29f2b6`。这说明授权前后 MR 查询到的区间没有变化，无法仅凭这张表判断影子页表内容。

```text
[Proxy] halMemSetAccess OK, device=0x3
[Proxy] VMM-HOST-UVA RaRegisterMr addr=0x70000000000 bytes=2097152 ret=128102 MR=False
[devmm_find_vma_proc 114] <hccp_ra:18628,18633> Find vma info. (vaddr=0x70000000000; vma_num=134)
[devmm_svm_check_addr_valid 364] <hccp_ra:18628,18633> Can not find vma. (addr=0x70000000000; hostpid=3460828; devid=0; vfid=0)
```

**Device 模块。** 从实机 `/usr/local/Ascend/driver/device/ascend_910b_device_sw.bin` 的 gzip/CPIO 内容中只读解析 `var/drv_devmm.ko`（1,201,477 字节），用 `nm` 和 `objdump -dr` 核对符号、分支和调用重定位。模块 SHA-256 为 `2dbbb9e50e44bbe963adebd52f0d127a78a2ca925b278122a06ca305eace9e23`。配套 `ascend_910b_device_sw.img` 的内核配置为 `CONFIG_SVSP=y`。以下是模块内偏移，仅适用于此版本。

| 阶段 | 静态调用与分支 |
|---|---|
| 处理授权 | `svm_vmm_access_va_map_msg_handle.part.0` 在 `0x50288` 调用 `devmm_is_pcie_connect`，PCIe 分支在 `0x50374–0x50398` 检查 Host UVA 起点和 1 TiB 上界。区间内的映射在 `0x50400` 调用 `devmm_remote_map_iova_page`，后者在 `0x2d688` 调用 `svm_svsp_remap_range`。 |
| 校验 MR | `devmm_svm_check_addr_valid` 先查进程、堆和长度，再调 `devmm_find_vma`。后者在 `0x5518–0x5520` 和 `0x5590–0x55a4` 判断 Host UVA 范围，命中后转到 `0x54d8`，在 `0x54ec` 调用 `devmm_find_vma_proc`。 |
| 查表失败 | `0x317d4` 在返回指针为空时跳到错误处理，绕过 `0x317e8` 的地址转换。错误分支打印行号 364，释放引用，返回内部错误 `-99`。这条失败分支没有再次查询 SVSP。上层分别观察到 hns3 的 `-14`、HCCP 的 `-13` 和 RA 的 `128102`，各层错误码含义不同。 |

关键指令摘录，省略无关指令。寄存器 `x0` 保存 VMA 查找返回值，`cbz` 在值为 0 时跳转。

```asm
317d0  bl   devmm_find_vma
317d4  cbz  x0, 3194c
317e8  bl   devmm_get_va_to_pa
...
319a0  mov  w3, #0x16c       // 364，与设备日志一致
319ac  bl   _printk
319d4  bl   devmm_svm_proc_and_heap_put
319d8  mov  w19, #0xffffff9d // -99
319dc  b    317fc
```

**结论范围。** 日志直接证明 MR 查表未命中，安装包模块解释了为什么失败后没有再查 SVSP。未对运行中的内核插桩或读取影子页表，未验证 HCCS 注册，也无法据此判断厂商是否承诺支持这条路径。即使通过 VMA 校验，后续地址转换和 RDMA 数据传输仍需单独验证。

## 普通 DVA 为什么能在 16–32 TiB 之外注册

**16–32 TiB 是这次 SVM 校验打印的表的外边界，不能把它当成所有 RDMA 地址的白名单。** 普通内存的 DVA 距 7 TiB 起点低 4 MiB，注册长度为 2 MiB，整段都在 Host UVA 区间之外。

### DevMM 如何选择 SHM 或 SVM 校验

DevMM 是昇腾驱动中负责设备内存管理的模块。这里的 SHM 和 SVM 是 `devmm_get_addr_type` 返回的两种地址类别。普通匿名页也可以映射为 SHM 类别，跨进程共享的 VMM 内存也可以归入 SVM 类别。判断依据是驱动为地址建立的映射和堆记录。

下图实线表示本次观察到的结果或 b071 源码明确的处理步骤。虚线表示普通 DVA 注册成功时推断的分支。

```mermaid
flowchart TD
    A["普通内存 mmap"] --> B["halHostRegister，flag=3"]
    B --> C["建立 SHM 映射，返回 DVA 0x6ffffc00000"]
    C --> D["RaRegisterMr → devmm_get_addr_type"]
    D -.-> E["动态地址树未命中 → DEVMM_SHM_ADDR"]
    E -.-> F["devmm_shm_check_addr_valid（推断）"]
    F -.-> G["实测注册成功，ret=0"]

    H["Host VMM：halMemCreate"] --> I["halMemAddressReserve，flag=0x400"]
    I --> J["独立预留堆 → halMemMap → halMemSetAccess"]
    J --> K["RaRegisterMr，VA 0x70000000000"]
    K --> L["devmm_get_addr_type：有效索引堆与默认堆不同"]
    L --> M["DEVMM_SVM_ADDR → devmm_svm_check_addr_valid"]
    M --> N["134 个 VMA 均未覆盖 7–8 TiB"]
    N --> O["Can not find vma，注册返回 128102"]
```

### 同一个 DVA，撤销映射再恢复

在物理卡 4 的两个进程内分别保留同一块 2 MiB 匿名内存。每次 MR 成功后先注销 MR，再改变 Host 到 Device 的映射。三次都向 `RaRegisterMr` 提交相同的 DVA 和长度，只验证注册，不建链、不搬运数据。此实验临时调整了探针，仓库脚本默认不执行撤销后的负向测试。

| 映射状态 | DVA | Proxy | Provider |
|---|---|---:|---:|
| `halHostRegister` 建立映射 | `0x6ffffc00000` | 0 | 0 |
| `halHostUnregisterEx` 撤销映射 | `0x6ffffc00000` | 128102 | 128102 |
| 重新执行 `halHostRegister` | `0x6ffffc00000` | 0 | 0 |

同一轮 Proxy 设备日志摘录如下，Provider 也出现相同的两类报错。

```text
20:56:27.155.226  devmm_shm_get_page_size:181     Dev_va or size is invalid. (dev_va=0x6ffffc00000; size=2097152)
20:56:27.155.250  svm_peer_mem_acquire:155        addr=0x6ffffc00000, size=2097152 err.
20:56:27.156.570  devmm_svm_check_addr_valid:364  Can not find vma. (addr=0x70000000000 ...)
```

前两行来自撤销映射后的普通 DVA，第三行来自 VMM。普通 DVA 在查询页大小时已失败。b071 的 `devmm_get_mem_page_size` 和 `devmm_check_addr_valid` 都用 `devmm_get_addr_type` 分流。日志直接证明了撤销后走 SHM 页大小查询，尚未直接记录有效映射注册成功时的校验函数。

### 为什么 VMM 的 heap 与默认 host_pin_heap 不同

以下路径相对于实机 b071 的 `/usr/local/Ascend/driver/kernel/svmdrv/`。这里的 heap 是驱动管理一段地址的对象，比较的是对象指针，两个对象的起始地址可以相同。

1. `common/svm_proc_mng.c:276–310` 独立分配默认堆 `host_pin_heap`，覆盖整个 Host UVA 区间，子类型为 `SUB_HOST_TYPE`（0x2）。
2. `common/devmm_common.c:569–582, 663–693` 在启用新的 Host UVA 堆时单独分配对象并写入 `host_pin_heaps[idx]`。本次 VA 等于区间起点，索引为 0。`pmaster/comm/devmm_proc_info.c:2089–2098` 将索引、类型、子类型、大小和 `is_host_pin` 传给堆更新广播。
3. `common/devmm_dev.c:1085–1099` 和 `common/devmm_common.c:521–532` 优先返回有效的索引堆，找不到才回退到默认堆。`pmaster/comm/svm_master_mem_map.c:408, 500, 609` 要求映射所用堆的子类型为 `SUB_RESERVE_TYPE`（0x5）。本次 `halMemMap` 成功，说明 Host 侧通过了该检查。
4. `common/svm_mem_query.c:35–42` 对 Host UVA 检查 `heap != NULL && heap != svm_proc->host_pin_heap`。条件成立时归入 `DEVMM_SVM_ADDR`。设备日志确认进入 SVM 校验，未直接读取设备内核的堆指针。

**普通内存有自己的映射记录。** 实机 `ascend_hal_define.h:861–862` 将 3 定义为 `HOST_MEM_MAP_DEV_PCIE_TH`，别名 `HOST_MEM_MAP_DEV_V2`。公开 HAL 的 [devmm_host_register_mem](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/ascend_hal/svm/v2/devmm/devmm_svm.c#L4479) 按条件进行 DMA 注册和远端映射。Host 驱动有[按 DVA 查询 SHM 映射节点](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/master/pmaster/svm_master_remote_map.c#L218)及[向设备发送映射信息](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/master/pmaster/svm_master_remote_map.c#L403)的实现。此处 SHM 指驱动映射类别，与 MemFabric 的 `host_shm` 配置名含义不同。

**分类依据和证据边界。** 以实机 `/usr/local/Ascend/driver/kernel/svmdrv/` 为根目录，`common/svm_mem_query.c:30–88` 先分类，再分别调用 `devmm_svm_check_addr_valid` 或 `devmm_shm_check_addr_valid`。`common/svm_dynamic_addr.c:204` 查动态地址树，`common/devmm_common.c:521` 查 Host UVA 对应的 heap。公开 master 的 [devmm_get_addr_type](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/common/svm_mem_query.c#L23) 缺少实机 b071 的 Host UVA 专门分支。不能据此断言给 VMA 表加一项就能解决问题。

## 在 A2 容器内复现

进入已挂载 NPU 和驱动的容器，切换到 [a2_vmm_mr_container.sh](./a2_vmm_mr_container.sh) 所在目录。需要 CANN、HCCP、Python 3、`timeout` 和 `npu-smi`。先在宿主机确认物理卡空闲，再将命令中的 0 换成该卡号。脚本还会在容器内检查卡状态。

```bash
bash a2_vmm_mr_container.sh 0 --mode hostregister --plog --logs
```

`hostregister` 是诊断实验。HDK 接口文档明确不支持向 `halHostRegister` 传入 VMM 地址。脚本跳过设备授权和 ACL 拷贝，尝试对已映射的 VMM 地址调用 `halHostRegister`，只有成功获取非空 DVA 才用它注册 MR。此前 A2 实测两端均返回 `65534`，DVA 为空，跳过了 VMM 的 MR 注册。

复现下文的 Host UVA 直注册实验时使用默认的 `setaccess` 模式。

```bash
bash a2_vmm_mr_container.sh 0 --mode setaccess --plog --logs
```

两种模式都会在 VMM 测试前后注册普通内存作对照。可省略日志选项。`--plog` 将进程日志输出到终端，`--logs` 在退出码为 2 或 5 且卡仍空闲时调用 `msnpureport` 提取设备日志，需要相应工具和权限。设备时区默认 UTC+8，可用 `DEVICE_TZ` 调整。

| 退出码 | 含义 |
|---|---|
| 0 | 两个进程注册成功，未建 QP 或测试网络传输。 |
| 2 | VMM 的 `RaRegisterMr` 失败。 |
| 4 | 卡忙、不可见或状态不符合要求，未启动测试。 |
| 5 | 至少一个进程的 `halHostRegister` 未返回有效 DVA。 |
| 其他 | 检查环境、数据校验和清理阶段的首个报错。 |

## setaccess 模式的原始实测

1. Provider 用 `halMemCreate` 创建 2 MiB Host 内存，用 `halMemAddressReserve(MEM_RSV_TYPE_HOST_UVA)` 预留地址并 `halMemMap`，写入数据后通过管道传递导出的共享句柄。
2. Proxy 用 `halMemImportFromShareableHandleV2` 导入并映射，先由 CPU 校验。两端初始权限均为 Host `0x3`、Device `0x0`。显式调用 `halMemSetAccess` 后 Device 变为 `0x3`。Proxy 通过 ACL 校验 64 KiB H2D 和 D2H，Provider 读回 Proxy 改写的数据。
3. 两个进程分别在同一 RDMA 设备句柄下按表中顺序调用 `RaRegisterMr`。普通内存用 `halHostRegister` 返回的设备地址，VMM 直接用映射得到的 Host UVA。每次均注册 2 MiB，成功立即注销。普通内存仅作对照，未参与中转。

| 进程 | 普通内存（前） | VMM Host UVA | 普通内存（后） |
|---|---:|---:|---:|
| Proxy | 0 | **128102** | 0 |
| Provider | 0 | **128102** | 0 |

两次失败均能在设备日志中找到相同地址。以下摘录来自第一次，地址和进程号随运行变化。

```text
[Proxy] VMM-HOST-UVA RaRegisterMr addr=0x70000000000 bytes=2097152 ret=128102 MR=False
17:25:35.730.409  devmm_svm_check_addr_valid:364  Can not find vma. (addr=0x70000000000 ...)
17:25:35.730.417  devmm_check_addr_valid:87       Acquire error. (... addr=0x70000000000; size=2097152)
17:25:35.730.424  svm_peer_mem_acquire:173        acquire err ... addr=0x70000000000
17:25:35.730.433  hns3                            failed to get umem, ret = -14
```

## 从源码看失败位置

| 步骤 | 源码与行为 |
|---|---|
| Host 发起注册 | [RaRegisterMr](https://gitcode.com/cann/hcomm/blob/6c49ad0787f27886533f3a6b97817f404e52baca/src/base_comm/resources/hccp/rdma_agent/client/ra_rdma.c#L68) 分发到 [RaHdcTypicalMrReg](https://gitcode.com/cann/hcomm/blob/6c49ad0787f27886533f3a6b97817f404e52baca/src/base_comm/resources/hccp/rdma_agent/hdc/ra_hdc_rdma.c#L835)，直接赋值 `mrRegData.txData.mrRegAttr.addr = info->addr`。 |
| Device 接收 | [RaRsTypicalMrReg](https://gitcode.com/cann/hcomm/blob/6c49ad0787f27886533f3a6b97817f404e52baca/src/base_comm/resources/hccp/rdma_agent/adapter/ra_adp.c#L686) 取出相同地址、长度和访问权限。 |
| 调用 RDMA provider | [RsInitTypicalMrCb](https://gitcode.com/cann/hcomm/blob/6c49ad0787f27886533f3a6b97817f404e52baca/src/base_comm/resources/hccp/rdma_service/rs_rdma.c#L775) 经 [RsDrvExpMrReg](https://gitcode.com/cann/hcomm/blob/6c49ad0787f27886533f3a6b97817f404e52baca/src/base_comm/resources/hccp/rdma_service/rs_drv_rdma.c#L539) 调用动态加载的 [ibv_exp_reg_mr](https://gitcode.com/cann/hcomm/blob/6c49ad0787f27886533f3a6b97817f404e52baca/src/base_comm/resources/hccp/rdma_service/dl_ibverbs_function.c#L379)。返回 NULL 时 HCCP 统一返回 `-EACCES`（-13），单看该错误无法判定是设备授权失败。 |
| 设备校验地址 | [公开驱动的 devmm_check_addr_valid](https://gitcode.com/cann/driver/blob/abcc7d1f10fbfab67d4229f917b3cf9fc6ee8328/src/sdk_driver/svm/v2/common/svm_mem_query.c#L65) 在 SVM 地址校验失败后记录 `Acquire error` 并返回 false。此处供对照，b071 设备实际失败行号见上方日志。 |

对比 [v9.2.1](https://gitcode.com/cann/hcomm/blob/v9.2.1/src/base_comm/resources/hccp/rdma_service/rs_rdma.c#L774)、[9.3.0](https://gitcode.com/cann/hcomm/blob/6c49ad0787f27886533f3a6b97817f404e52baca/src/base_comm/resources/hccp/rdma_service/rs_rdma.c#L775) 和 [master](https://gitcode.com/cann/hcomm/blob/d1aa96009ab5f5373e94364459389b6e24679dfc/src/base_comm/resources/hccp/rdma_service/rs_rdma.c#L775)，`RaRegisterMr`、`RaHdcTypicalMrReg`、`RsInitTypicalMrCb`、`RsDrvExpMrReg`、`RsIbvExpRegMr` 五个函数体一致。未见新增 Host UVA 转换，也未见 HCOMM 主动拒绝 VMM。**9.3.0 仅核对源码，尚未实测**，配套 RDMA provider 和驱动仍可能改变结果。
