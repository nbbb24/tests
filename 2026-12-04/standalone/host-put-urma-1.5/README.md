# MemFabric 1.5.0 · VMM Host PUT 超时排查

## 结论

失败发生在 `MemcacheBackend.put()` 的首批 4 MiB。客户端的源是 HiSparse Offload 共享 VMM Host 内存，目的端是 MemCache 的 BM Host DRAM 池，传输走设备侧 UB_CTP。本卡拷贝引擎可从这块 VMM 读取相同字节。直接以该地址发起设备侧 WRITE 时，远端没有收到数据。

原脚本中的 `HcommMemReg` 和 AICPU 任务提交均返回成功，随后 Runtime 的 `NOTIFY_WAIT` 达到 60 秒上限，PUT 返回 `107020`。使用 HIXL 绕开 MemFabric 传输实现后，独立试验在 WRITE 下发约 12 ms 后捕获到设备侧 STARS CQE 异常 `0x50102`。这是对数据传输阶段的独立验证。

## 单文件复现

[bm_offload_host_put.py](bm_offload_host_put.py) 直接使用 MemFabric 1.5 的 Offload 和 BM Python API。卡 0 通过 Offload 分配 64 MiB 的源缓冲区，卡 1 建 BM Host DRAM 池。脚本调用一次 `copy_data_batch(..., H2G)`，提交四段各 1 MiB 的 WRITE，然后在接收端逐段比对字节。

在已配置 MemFabric 1.5 SDK、CANN、`torch_npu` 和两张可用 NPU 的环境中，从本目录运行：

```bash
python bm_offload_host_put.py
python bm_offload_host_put.py --source ddr
```

第一条默认使用 Offload VMM，复现环境中预期打印 `BM_PUT_END rc=107020` 和 `unchanged=True`，退出码为 `1`。第二条使用普通 HAL Host DDR 作为通过对照，预期返回 `0`，四段字节均相同。

## 复现环境与调用链

两张 Ascend 950DT 上分别启动 MemCache 客户端和内存池。客户端在卡 0，目标池在卡 1。原脚本配置 `device_urma` 和 `TEST_MF_TRANSPORT_FULL_MESH=1`，设备日志确认实际协议为 `UBC_CTP`。取证时设置 `ASCEND_GLOBAL_LOG_LEVEL=0` 和 `HCCL_DEBUG_CONFIG=task,resource`。

```python
from vllm_ascend.hisparse.host_pool import allocate_mapped_host

MiB = 1024**2
host = allocate_mapped_host((64 * MiB,), torch.uint8, memfabric=True)

backend.register_buffer([
    BufferDescriptor(
        address=host.data_ptr(),
        size_bytes=host.numel() * host.element_size(),
        memory_location=MemoryLocation.HOST,
    ),
])

# 首批 4 个 key 各指向一个 1 MiB 的连续片段。
ptrs = [[host.data_ptr() + i * MiB] for i in range(4)]
sizes = [[MiB] for _ in range(4)]
backend.put(keys, ptrs, sizes, memory_location=MemoryLocation.HOST)
# 内部调用 store.batch_put_from_layers(keys, ptrs, sizes, MmcDirect.COPY_H2G.value)
```

以上摘录只保留失败的 HOST 批次。原探针还注册了 HBM 控制缓冲区，但首批 HOST PUT 失败后退出，该轮未执行 GET。

| 角色 | 内存来源与接口 | 形状和大小 |
| --- | --- | --- |
| 源 | `allocate_mapped_host(..., memfabric=True)` 选择 Offload `Scene.SHARED`，`arena.empty()` 从共享 VMM 池取内存，`arena.get_dva()` 查询设备地址。CPU tensor 是这段内存的视图。 | `torch.uint8`，shape 为 `(67108864,)`，总计 64 MiB。首批使用前 4 MiB，`ptrs` 和 `sizes` 均为 4 × 1。 |
| 目的端 | MemCache 从卡 1 的 BM Host DRAM 池为每个 key 分配一段区域。实际拷贝由 BM 交给 MemFabric `device_urma`。 | BM 池为 8 GiB。目标由字节地址和长度描述，每个 key 1 MiB。 |

Offload 建池时按 1 GiB 对齐保留和分配，驱动日志记录 `halMemAddressReserve`、`halMemCreate`、`halMemMap`、`halMemSetAccess`。用于注册和传输的源缓冲区仍是上表的 64 MiB。该轮缓冲区的 HVA 和 DVA 数值都是 `0x340000000000`。池侧初始化日志记录 BM Host DRAM 的实际容量和映射基址，池内第一段的 HVA 和 DVA 均为 `0x100001400000`。

## 首批四条 WRITE

以下是原复现进程中 AICPU 打印的 WQE 虚拟地址，供对应这次实验的日志。目的地址是传输端使用的远端虚拟地址。

| WRITE | `src`（卡 0，Offload VMM） | `dst`（卡 1，BM Host DRAM） | 长度 |
| --- | --- | --- | --- |
| 0 | `0x340000000000` | `0x100001400000` | `0x100000` |
| 1 | `0x340000100000` | `0x100001500000` | `0x100000` |
| 2 | `0x340000200000` | `0x100001600000` | `0x100000` |
| 3 | `0x340000300000` | `0x100001700000` | `0x100000` |

设备日志记录 4 条 WRITE，opcode 为 3。随后提交 fence 和用于完成通知的 marker READ，opcode 为 6。`HybmBatchTransfer success` 表示任务提交成功。接收端诊断在 PUT 前保存四段快照，并在 PUT 等待期间多次读取，四段均与 PUT 前快照一致。原探针最后记录 `waitRet: 0 syncRet: 107020` 和 `HOST PUT result=[False, False, False, False]`。其中 `waitRet: 0` 是等待任务入队成功，`syncRet` 是流同步结果。

## 对照试验与设备证据

| 对照 | 实测结果 |
| --- | --- |
| 原 MemCache，VMM Host 直传 | `HcommMemReg` 成功，AICPU 下发 4 条 WRITE，目的段未改变，Runtime 等待通知超时。 |
| VMM 在建链前注册 | AICPU 的 `locBufferMap` 中已有该 64 MiB MR，地址查找成功，WRITE 仍超时。 |
| 原 MemCache，普通 HAL Host DDR | 使用相同协议和远端 BM 池。PUT、GET 和逐字节比对通过，目的段实际更新。 |
| 从同一 VMM 源经 `aclrtMemcpy` 先拷到本卡 HBM | 4 MiB 本卡拷贝字节一致。以 HBM 为源发起 PUT，随后 GET 和逐字节比对通过。 |
| HIXL `ub_ctp:device`，普通 `aclrtMallocHost` DDR | `halHostRegister` 返回 `0`，4 MiB WRITE 返回 `0`，接收端字节校验通过。 |
| 同一 HIXL 模式，把 VMM 按 `MEM_HOST` 注册 | `aclrtHostRegister(ACL_HOST_REGISTER_MAPPED)` 调用 `halHostRegister`。驱动在 `svm_register.c:886` 报 `Addr cap is not support register`，返回 `8`，输出设备地址为 `0`，HIXL 返回 `507899`。 |
| 同一 HIXL 连接先写 HBM，再将 VMM 按 `MEM_DEVICE` 注册并写入 | HBM WRITE 成功。VMM 的 HCCP MR 注册成功，设备侧从 `locBufferMap` 找到源区间。WRITE 下发约 12 ms 后，设备侧收到 CQE `0x50102`，HIXL 返回 `507001`，目的端保留上一笔 HBM 数据。 |

HIXL 对照关闭了中转缓冲池（`BufferPool=0:0`）。按 `MEM_DEVICE` 申报 VMM 仅用于绕过 HOST 注册分支，观察同一地址进入设备队列后的结果。HIXL 设备日志的关键字段如下。该轮目的端为了做 HBM 对照，使用了 HBM 缓冲区，目的地址与原 MemCache 的 BM DRAM 地址不同。

```text
RsUbCtxLmemReg: addr:0x340000000000, len[0x4000000] ... register success
BuildLocRmaBufferLite: addr[0x340000000000], size[0x100000]
DumpWqeContent: type[Write] opcode[3] locAddr[0x0000340000000000] length[1048576]
CheckExceptionCqe: devId[0], streamId[1024], taskId[32768], errorCode[0x50102], errorType[0x1]
HixlTaskExceptionCallback: expandType=STARS, sqeType=9, statusMerged=2, starsErrcode=1
rtStreamSynchronizeWithTimeout: ErrCode=507001
```

另一次 backing 对照里，CPU 对 VMM 地址写入一个字节，内部 backing 地址立即读到相同变化。试图将 backing 地址直接作为 MemCache 注册入口时，`DrvMemGetAttribute` 返回 `8`，因此该对照仅验证两侧共享同一份数据。

## MemFabric 代码分析

| 代码位置 | 本次行为 |
| --- | --- |
| `src/hybm/csrc/mm/hybm_vmm_based_segment.cpp:186`，`MallocFromHost` / `MapMemBySetAccess` | 通过 HAL 创建 Host VMM backing，映射到保留的虚拟地址，并授予设备读写访问。直接用本卡拷贝已验证该映射可读。 |
| `src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp:1598`，`RegisterMemoryRegionLocked` | 用 VA 管理器转换或已有的 DVA 注册 `HcommMemReg`。本次 DVA 为 `0x340000000000`。HCOMM 注册成功后记录对应区域。 |
| 同文件第 2549 行，`ResolveLocalAddressLocked`；第 2611 行，`BuildTransferDesc` | 检查源区间，使用注册 DVA 加偏移，将长度、远端目的地址、本地源地址填入 WRITE 描述符。实际 WQE 与预期的源、目的和长度逐项一致。 |
| `src/hybm/ops/hybm_kernel/hybm_batch_transfer.cc`，`MultiRankTransferWithBatch` / `TransferRank` | 调用 `HcommBatchTransferOnThread`，接着处理 fence 与 marker。 |
| `src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp:3299`，`SynchronizePreSubmittedNotifiesLocked` | 在 Runtime 流上入队等待通知并执行同步。原复现由该等待路径返回 `107020`。 |

**软件缺口在于传输能力判定和异步错误回传。** 当前路径将设备可读的 VMM DVA 和注册成功作为提交 WRITE 的依据，缺少针对 Device UB_CTP DMA 源的能力判定。设备队列上的失败也没有在这次 PUT 中及时传回调用方。HIXL 对照记录了异常回调写入错误标志并通知 TSFW 的过程，因此调用方收到的是设备异常。 [HIXL 数据面异常上报机制](https://gitcode.com/cann/hixl/issues/453)

宿主机隔离 trace 抓到了 UB 管理队列事件，但未捕获与此次地址对应的 UMMU fault 或 RAS 记录。设备证据能定位到 STARS 错误 CQE 和合并状态。现有日志没有足以解码 `0x50102` 的更底层 syndrome，无法区分 UMMU 页表、访问权限和其他设备侧拒绝。

## 处置方案

- **替换复现用源缓冲区。** 普通 HAL Host DDR 已验证可走同一 Device UB_CTP 路径，PUT、GET 和字节校验通过。实际 HiSparse 需要共享池语义，替换分配方式前应核对调用方的共享和地址需求。
- **保留 Offload 共享 VMM 池。** 已验证先在本卡复制到 HBM，再以 HBM 为源做 PUT。该方案保留 VMM 池的使用方式，增加一次本地拷贝。
- **修复 MemFabric。** 注册或选择传输路径时识别 Host VMM 映射。对当前端点无法直传的地址，选择已验证的中转路径或尽早返回明确错误。将设备 CQE 异常传回等待方，使调用方可以区分设备传输失败和完成通知超时。

## 日志索引

路径相对于复现日志根目录。容器里的取证只留存日志。

| 对照 | 日志 |
| --- | --- |
| 原 MemCache HOST PUT | `mf-host-put-replay.t7vPWR/device_urma-remote-sdk15-mf-host-1/client.log`、同目录下的 `pool.log` 和 `debug/device-0/device-19569_20261204171631907.log` |
| 远端内存快照 | `mf-host-put-replay.ijnIv1`（VMM）和 `mf-host-put-replay.CnBrOY`（普通 DDR） |
| 同一 VMM 数据经 HBM 中转 | `mf-host-put-replay.N9lrYn/device_urma-remote-sdk15-mf-host-1/client.log` |
| HIXL，HOST 注册 | `mf-hixl-write-logs.WwSqE1/debug/plog/plog-20814_20261204172517049.log`，第 22269 行 |
| HIXL，DEVICE WRITE CQE | `mf-hixl-write-logs.FUyAdk/debug/device-0/device-21472_20261204172859447.log`，第 16253 行；同次的 `client.log` 和 `server.log` 可比对两轮数据结果。 |
