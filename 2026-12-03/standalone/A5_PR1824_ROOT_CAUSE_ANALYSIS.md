# 上游 PR !1824（HAL VMM 共享分离部署 DRAM 池）A5 实机故障根因分析

- **分析日期**：2026-12-03（Asia/Shanghai）
- **分析基线**：
  - 上游 PR [!1824](https://gitcode.com/Ascend/memfabric_hybrid/pull/1824) 变更范围：`599e4912..1c316f43`（`cc937349` → `88fc8880` → `57b45e48` → `9cc59fb2` → `1c316f43`）
  - 合并验证提交：`969b67db52bf58cdd80a964019fda2f243888fb2`（Parent 1：`1c316f43`，Parent 2：`feat/benchmark-standalone` `9cf44153`）
  - 实测与日志证据来源：
    - 完整实测记录：[A5_PR1824_VMM_VERIFY.md](A5_PR1824_VMM_VERIFY.md)
    - 任务主记录：[README.md](README.md)
    - 本机未入库原始日志：`mf_automation/pr1824-a5-20261203/`（`a5-45-107` / `a5-45-118`）与 `mf_automation/pr1824-a5-54-66-20261203/privileged/`（`a5-141-54` ↔ `a5-141-66`，含 `54-driver-logs.tgz` / `66-driver-logs.tgz`）

---

## 1. 核心总结

在三类不同 Ascend A5 实机（Atlas 850E/1825 `a5-45-107` Driver `25.6.0`、A5-server `a5-45-118`、Atlas 950 SuperPoD `a5-141-54` ↔ `a5-141-66` Driver `25.6.rc3`）上，PR `!1824` 均一致复现三大回归，且在 `a5-45-107` 同容器单变量 A/B 对照中已 100% 证明不含 PR `!1824` 的纯 `9cf44153` 全部通过（`DEVICE_URMA 2M` 达 `45.143 / 44.490 GB/s`、`HOST_SHM 64K` 达 `1.643 / 1.560 GB/s`、`2M` 达 `9.598 / 8.675 GB/s`）。

**本质原因**：
- 既有可用的 `default` 融合模式（`HybmConnBasedSegment::MapSlice`）及 PR `!1824` 之前的 `standalone`（`hybm_conn_based_provider.cpp`）均采用 **`mmap`（`/dev/hugepages` 或 `/dev/shm`）+ `HalHostRegister(HOST_MEM_MAP_DEV)`** 分配并映射普通 Host DRAM；
- PR `!1824` **首次**将 **HAL VMM（`HalMemCreate + HalMemAddressReserve + HalMemMap`）分配在 SVM 地址空间（`0x124000000000`）的共享池**直接接入 `HostDataOpHostShm`（`aclrtMemcpyBatch`）与 `DeviceUrmaTransportManager`（`HcommMemReg`），且 PR 作者仅执行了 mock 单元测试、未在真实 Ascend 硬件上验证，导致 **Host 共享内存路径**与 **URMA 远端路径**同时触发 HAL VMM 语义不兼容问题。

---

## 2. 故障一：单机 `HOST_SHM` `2K:64M` 240s 超时与 `64K` 吞吐暴跌（已实锤）

### 2.1 实机 Runtime `plog` 直接证据

从 `a5-141-54` 抓取的 `54-driver-logs.tgz` 中，`plog-3526`（`64K` 用例）与 `plog-3957`（`2M` 用例）在**每一次 `BatchDataCopy` 调用**时都打出完全一致的 Ascend Runtime 报错：

```text
[ERROR] RUNTIME(3526,python3.12): [memory_common.cc:136] CheckMemCpyAttr:
  Checking memory copy attributes failed. Parameter dst is invalid.
  Reason: The input memory type MEMORY_LOC_HOST(0) and the actual memory type MEMORY_LOC_DEVICE(1) do not match,
  or the input device ID (device_id=0) and the actual device ID (device_id=0) do not match. ErrorCode=EE1017.
[ERROR] RUNTIME(3526,python3.12): [api_impl_memory.cc:455] MemcpyBatch: Failed to verify 0th memory pair attributes. retCode=0x7110001.
[ERROR] RUNTIME(3526,python3.12): [api_c_memory.cc:489] rtsMemcpyBatch: ErrCode=107000, desc=[invalid value], InnerCode=0x7110001
```

（`rH2D` 方向同样在 `memory_common.cc:151` 报 `Parameter src is invalid ... MEMORY_LOC_HOST(0) and the actual memory type MEMORY_LOC_DEVICE(1) do not match`。）

### 2.2 完整因果链

1. **VMM 池地址落入 SVM/Device 地址类型**：PR `!1824` 在 `src/hybm/csrc/mm/hybm_vmm_based_provider.cpp:21-41`（`MapProviderPool`）与 `:158-165`（`ImportHostProvider`）调用 `HalMemAddressReserve` + `HalMemMap`，映射出的共享池地址为 SVM 虚拟地址（实测 `0x124000000000`）。Ascend Runtime 的 `CheckMemCpyAttr` 将该地址归类为 **`MEMORY_LOC_DEVICE(1)`**，而非普通 `mmap` Host 内存的 `MEMORY_LOC_HOST(0)`。
2. **`HostDataOpHostShm` 仍按旧 Host 语义构造批量拷贝属性**：`src/hybm/csrc/data_operation/host/hybm_data_op_host_shm.cpp:124-144`（`BatchDataCopyLocalBatch`）把该池地址固定标记为 `ACL_MEM_LOCATION_TYPE_HOST (0)`，导致 **100% 的 `aclrtMemcpyBatch` 调用在首元素即被 Runtime 拒绝返回 `ErrCode=107000 (EE1017)`**。
3. **静默退化为同步逐块 `aclrtMemcpy` 循环**：`BatchCopyDeviceToHost`（`:146-163`）与 `BatchCopyHostToDevice`（`:165-182`）在 `BatchDataCopyLocalBatch` 返回非 `BM_OK` 后未打错，直接退化为 `for (i = 0; i < batchSize; ++i)` 逐块调用同步 `aclrtMemcpy`：
   - `2K`（`batchSize = 65536`）退化为每轮 65,536 次同步 `aclrtMemcpy`，直接触发 240s 超时（`rc=124`）；
   - `64K`（`batchSize = 2048`）退化为 2,048 次同步单块拷贝，放大了每次调用的开销与下节权限异常带来的极端降速。

---

## 3. 故障二：单机 `HOST_SHM` `2M` 数据错乱（`wrong_bytes = 88~91 MB`）与 `64K rH2D 0.020 GB/s`（极高置信度主因）

### 3.1 源码缺陷定位

在 `src/hybm/csrc/mm/hybm_vmm_based_provider.cpp:158-174`（`HybmConnBasedSegment::ImportHostProvider`）中，Proxy 导入本机 Provider 的 VMM 池后**仅设置了 Host 侧访问权限，遗漏了 Device 侧权限**：

```cpp
ret = DlHalApi::HalMemImport(MEM_HANDLE_TYPE_NONE, &shareHandle, logicDeviceId_, &handle);
ret = MapProviderPool(handle, pool.size);

// 仅授权 MEM_HOST_SIDE，未授权 {logicDeviceId_, MEM_DEV_SIDE}！
drv_mem_access_desc access{MEM_ACCESS_TYPE_READWRITE, {0, MEM_HOST_SIDE}, {}};
ret = DlHalApi::HalMemSetAccess(localShmBase_, localShmSize_, &access, 1);
if (ret == BM_OK) {
    const auto va = reinterpret_cast<uint64_t>(localShmBase_) + (info.gva - gvaBase);
    ret = HybmVaManager::GetInstance().AddVaInfo({info.gva, va, va, info.size, HYBM_MEM_TYPE_HOST}, false,
                                                 AddressOwnership::Imported);
}
```

- Proxy 只有在用户显式把池内地址传给 `RegisterMemory()` 时才会惰性补设 `MEM_DEV_SIDE`（`src/hybm/csrc/mm/hybm_conn_based_segment.cpp:723-732`，`if (IsHostProxy() && !proxyPoolDeviceAccessible_)`）；
- 而在本机 `HOST_SHM` 数据面（Proxy 将本地 HBM 通过 `L2G` / `G2L` 拷贝至本机 Provider GVA）中，根本不会对 Provider 池调用 `RegisterMemory()`，因此 **`proxyPoolDeviceAccessible_` 始终为 `false`**，本地 NPU（`logicDeviceId_`）对该导入的 VMM 内存**没有 Device 侧读写权限**。

### 3.2 同仓库既有硬件实测经验印证

本仓库 `src/hybm/csrc/mm/hybm_asymmetric_mem_segment.cpp:1161-1167` 已有完全一致的 A5 硬件踩坑记录：

```cpp
// 授权本地设备对导入内存的读写权限：A5 上 import 映射默认无写权限，
// SDMA 写会被硬件静默丢弃（实测 ret=0 但数据未落地），须显式 SetAccess
struct drv_mem_access_desc accessDesc[1] = {};
accessDesc[0].location.side = MEM_DEV_SIDE;
accessDesc[0].location.id = logicDeviceId_;
accessDesc[0].type = MEM_ACCESS_TYPE_READWRITE;
ret = DlHalApi::HalMemSetAccess(reinterpret_cast<void *>(lva), info.size, accessDesc, 1);
```

### 3.3 现象吻合度

- **`2M D2rH` 非确定性严重数据错乱**：`benchmark/bm/pairwise.py:111-127` 在计时写入前先用 `0xA5` poison 目标槽，再执行 `D2rH` 写入，随后 `rH2D` 读回校验。由于 `ImportHostProvider` 缺少 `MEM_DEV_SIDE` 写权限，退化到单块 `aclrtMemcpy` 后写入未可靠落地，导致三台不同 A5 节点反复出现约 65%–68% 字节错误（`a5-45-107`: `88,362,805`、`a5-45-118`: `88,375,310`、`a5-141-54`: `91,138,815` / `134,217,728` 字节，偶发一次全过呈非确定性）。
- **`64K rH2D` 暴跌至 `0.016–0.020 GB/s`**：`rH2D` 每次都将一个被 Runtime 识别为 `MEMORY_LOC_DEVICE` 且缺少 `MEM_DEV_SIDE` 权限的 VMM 地址作为 `ACL_MEMCPY_HOST_TO_DEVICE` 源地址逐块同步拷贝 2,048 次，单次退化开销高达 ~3 ms，总带宽跌至 `~0.02 GB/s`（比纯 `/dev/shm` 的 `1.560 GB/s` 慢近 80–100 倍）。

---

## 4. 故障三：跨机 / 跨容器 `DEVICE_URMA` 全档位 `syncRet=107020`（源码差异明确，待单变量实机定案）

### 4.1 实机 `plog` 与 HYBM 日志证据

- 控制面均成功：`HcommMemReg` 返回成功（`addr: 0x124000000000, len: 4294967296`），`RsUbCtxJettyCreate` / `RsUbCtxJettyImport` 与 `URMA provider link established` 全部成功。
- 数据面首个 `D2rH` warmup 即超时：`plog-5245` 明确指向 Proxy 端 AICPU stream 上的 `NOTIFY_WAIT` 满 60 秒超时：
  ```text
  [ERROR] RUNTIME(5245,python3.12): Task run timeout, stream_id=57, pos=3, task_sn=14,
    task_type=14(NOTIFY_WAIT), errType=0x4(task timeout), sqSwStatus=0x105.
  [ERROR] RUNTIME(5245,python3.12): Notify wait execution failed, device_id=1, stream_id=57, notify_id=0
  [ERROR] RUNTIME(5245,python3.12): rtStreamSynchronize: ErrCode=107020, desc=[task timeout]
  ```
- 含义：远端 URMA 写（Proxy HBM → 远端 Provider DRAM VMM 池）发起后，数据写完成并触发尾包 Notify 的硬件链路未完成，导致等待 `notify_id=0` 的 `NOTIFY_WAIT` 永久挂起直至 60s 超时。

### 4.2 纯 `9cf44153`（通过，45 GB/s）vs PR `!1824`（100% `107020`）逐项对比

| 环节 | 纯 `9cf44153`（实测通过） | PR `!1824` `969b67db`（实测 `107020`） |
| --- | --- | --- |
| Provider 内存分配 | `mmap`（`/dev/hugepages` 或 `/dev/shm`，得到 CPU VA 如 `0x360000000000`）+ 逐页 touch 提交物理页 | `HalMemCreate({MEM_HOST_SIDE, 0, 0, MEM_HUGE_PAGE_TYPE, MEM_DDR_TYPE, 0})` + `HalMemAddressReserve(..., flag=0)` + `HalMemMap`（直接得到 SVM VA `0x124000000000`，无 touch、无 `MEM_HOST_SIDE` SetAccess） |
| Provider 导出方式 | 文件路径 + `(dev, ino)` | `HalMemExport(handle, MEM_HANDLE_TYPE_NONE, 0, &shareHandle)` + `SHR_HANDLE_ATTR_NO_WLIST_IN_SERVER` |
| Provider 设备侧映射（`urma_provider_device.cpp:69-81`） | `HalHostRegister(hostAddr, size, HOST_MEM_MAP_DEV, logicId_, &mapped_)`（pin 物理页并建立设备映射 `mapped_ = 0x124000000000`） | **删除 `HalHostRegister`**，改为 `HalMemSetAccess(hostAddr, size, {logicId_, MEM_DEV_SIDE}, 1)`，直接把 `mr.addr = 0x124000000000` 传入 `RegisterMappedHostMemory` |
| `HcommMemReg` 注册类型（`hybm_urma_common.cpp:112-121`） | `REG_MR_FLAG_DRAM` → `ToHcommMem()` 固定转为 **`COMM_MEM_TYPE_HOST`** | 仍传 `REG_MR_FLAG_DRAM` → `ToHcommMem()` 仍转为 **`COMM_MEM_TYPE_HOST`** |

### 4.3 两个高优先级候选根因（待实机单变量实验确认）

1. **候选根因 A：`HcommMemReg` 内存类型与 HAL VMM 内存属性不匹配**
   - `plog-3526` 已证明 A5 底层驱动/Runtime 将 `HalMemCreate + HalMemMap` 的地址 `0x124000000000` 归类为 **`DEVICE` 内存**，而非 `HalHostRegister` 路径的 `HOST` 内存。
   - `UrmaProviderDevice::RegisterMemory` 仍通过 `REG_MR_FLAG_DRAM` 走 `ToHcommMem()` 传 **`COMM_MEM_TYPE_HOST`** 给 `HcommMemReg`。控制面注册虽返回 0，但 UMMU / URMA seg token 或硬件地址转换可能与 VMM 内存不兼容，导致远端 Jetty 写请求无法完成、后续 Notify 永不触发。
2. **候选根因 B：VMM 虚拟地址保留标志（`flag=0`）与导出类型（`MEM_HANDLE_TYPE_NONE`）不满足远端访问约束**
   - 同仓库既有可用的 `HybmVmmBasedSegment`（`hybm_vmm_based_segment.cpp:93, 317`）在 `HalMemAddressReserve` 传 **`MEM_RSV_TYPE_REMOTE_MAP`**（`hybm_asymmetric_mem_segment.cpp:1046` 还针对新驱动探测 `MEM_RSV_TYPE_REMOTE_MAP` / `1(HUGE)`）并在需要远端/跨卡访问时使用 `MEM_HANDLE_TYPE_FABRIC`。
   - PR `!1824` 在 `hybm_vmm_based_provider.cpp:25, 55` 写死了 `flag = 0` 和 `MEM_HANDLE_TYPE_NONE`，且 `CreateProviderPool()` 未设 `MEM_HOST_SIDE` 也未触页，可能导致该 VMM 区域在 URMA 远端 DMA 时无法正确建立/解析远端访问页表。

---

## 5. 附带现象说明：`a5-141-54` 的 `signal 9`（`SIGKILL`）

在 `a5-141-54` ↔ `a5-141-66` 复测中，除上述三类 PR `!1824` 回归外，`a5-141-54` 在跨机 `standalone 2K`/`64K` 及 **4 卡融合模式 `default`（跑至 `64K`）** 时均出现 `54` 侧 worker 进程被 `SIGKILL` 杀掉。鉴于同构建 4 卡 `default` 在 `a5-45-107` 16/16 全通，且 `54` 节点期间存在外部 `sglangschedul` 与卡 0 外部进程频繁启停，该 `signal 9` 高度疑似 `54` 节点外部环境/运维脚本/资源回收干扰，**与 PR `!1824` 代码缺陷属于独立现象**（未最终确认，不与代码 bug 混为一谈）。

---

## 6. 建议的单变量验证与修复顺序

在空闲 A5 节点（如 `a5-45-107`）上按以下顺序做最小单变量实验即可逐一闭环：

1. **验证修复 1（`HOST_SHM` `wrong_bytes` + `64K rH2D` 暴跌）**：
   - 在 `hybm_vmm_based_provider.cpp` 的 `ImportHostProvider()` 中，将 `HalMemSetAccess` 从仅 `{0, MEM_HOST_SIDE}` 改为同时授权 `{0, MEM_HOST_SIDE}` **和 `{logicDeviceId_, MEM_DEV_SIDE}`**（并置 `proxyPoolDeviceAccessible_ = true`）。
   - 验证目标：`2M` `D2rH` `wrong_bytes` 归零。
2. **验证修复 2（`HOST_SHM` `aclrtMemcpyBatch EE1017` 与 `2K:64M` 超时）**：
   - 在 `hybm_data_op_host_shm.cpp` 的 `BatchDataCopyLocalBatch()` 中，对 HAL VMM 池地址（Runtime 识别为 `MEMORY_LOC_DEVICE`）使用匹配的 `aclrtMemLocation` 属性（或 `ACL_MEMCPY_DEVICE_TO_DEVICE` / 正确 `deviceLoc`），确认 `plog` 不再报 `EE1017 / 107000` 且 `2K:64M` 16 档全通、带宽恢复正常。
3. **验证修复 3（`DEVICE_URMA` 跨容器/跨机 `syncRet=107020`）**：
   - 单变量 A：将 `UrmaProviderDevice::RegisterMemory` 注册给 `HcommMemReg` 的 `HcommCommMem.type` 改为 `COMM_MEM_TYPE_DEVICE`（测试 VMM 池是否必须以 Device 类型注进 HCOMM）；
   - 单变量 B：将 `MapProviderPool()` 的 `HalMemAddressReserve` `flag` 改为 `MEM_RSV_TYPE_REMOTE_MAP`（或按 `hybm_asymmetric_mem_segment.cpp` 候选探测）并测试是否需 `MEM_HANDLE_TYPE_FABRIC` / 预触页；
   - 对比复测 `2K` / `64K` / `2M` 与全量 `2K:64M`，确认 `107020` 消除且带宽追平融合模式。
