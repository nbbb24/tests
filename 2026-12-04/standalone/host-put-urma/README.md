# A5 单机两卡 MemCache HOST PUT 超时排查

## 背景

复现用例在同一台 Ascend950DT 上启动 MemCache 客户端和远端内存池，各用一张卡。数据协议是 `device_urma`，设备侧实际选择 `UBC_CTP`。原始命令设置 `TEST_MF_TRANSPORT_FULL_MESH=1`。客户端的本地池大小为 0，PUT 目标是另一张卡对应的 8 GiB HOST DRAM 池。

| 组件 | 复现环境 |
| --- | --- |
| CANN | 9.2.1 |
| 容器默认 MemFabric Python 包与 CANN 目录中的 AICPU 算子包 | 1.3.0，算子包提交 `9dc22e2a` |
| 复现脚本显式加载的 MemFabric 用户态 SDK | 1.5.0，提交 `e898e431` |
| 复现脚本显式加载的 MemCache SDK | Python 包 1.5.0.dev20261130，原生库启动日志为 1.5.0 |

两个进程的 `/proc/<pid>/maps` 都指向复现脚本通过 `LD_LIBRARY_PATH` 选中的 SDK。所有 DEBUG 对照沿用容器原装的 1.3.0 AICPU 算子包。

## 问题

两端建链完成，客户端导入远端内存键和完成标记，64 MiB HOST 源缓冲区注册成功。首批 PUT 一共 4 MiB，包含 4 条 1 MiB 写请求。提交后 NPU Runtime 的 stream 59 等待完成通知 60 秒，返回 `107020`。四个键全部失败，该轮未执行 GET。

```text
device_urma registerMem success, addr: 0x340000000000 len: 67108864
HcommBatchTransferOnThread ... transferDescNum[4]
HybmBatchTransfer success, rankNum=1 totalListNum=4
Task run timeout ... stream_id=59 ... task_type=14(NOTIFY_WAIT)
wait timeout occurred during task execution ... timeout=60s
device_urma batch notify synchronize failed, rankNum: 1 waitRet: 0 syncRet: 107020
RuntimeError: HOST PUT result=[False, False, False, False]
```

`waitRet=0` 表示等待任务已入队。AICPU DEBUG 日志确认四条 WRITE、channel fence 和 marker READ 均已提交，`HybmBatchTransfer success` 表示提交阶段完成。

## 原因与证据

**故障收敛到 MemFabric Offload 共享 VMM HOST 缓冲区在当前 UBC_CTP 数据路径上的完成阶段。** 原始缓冲区的 HVA 和 DVA 都是 `0x340000000000`。将同一块 VMM 内存在建链前注册后，64 MiB 的 MR 已出现在 AICPU 的 `locBufferMap` 中，首批 PUT 仍超时。按原顺序只将分配方式换成普通 HOST DDR 后，传输与校验通过。设备日志仍缺少能与首批 WQE 对应的 UB 硬件 CQE 错误码，具体是地址转换、访问检查还是后续完成链路的问题仍待判定。

| 对照 | 实测结果 |
| --- | --- |
| 原始 VMM HOST，full mesh 开启与未设置 | 两组均在首批 PUT 报 `107020` |
| 原始 VMM HOST，私有挂载中加载与用户态 SDK 同提交的 1.5.0 AICPU 包 | 两张卡装载成功，HOST PUT 仍报 `107020` |
| 原始 VMM HOST，建链后调用 `HcommChannelUpdateMemInfo` | 两端返回 0，AICPU 表仍使用原来的两条记录，HOST PUT 超时 |
| 原始 VMM HOST，建链前注册 | AICPU 表已有该 64 MiB MR，HOST PUT 仍超时 |
| 同时注册 HOST 和 HBM，只测试 HBM 源 | 4 MiB、64 MiB PUT/GET 与数据校验各通过 6 轮 |
| 原启动顺序，只换 `halMemAlloc` 普通 HOST DDR | HOST 和 HBM 的 4 MiB、64 MiB PUT/GET 与数据校验均各通过 6 轮，`probe_exit=0`，`halMemFree` 返回 0 |

原始 DEBUG 跑次中，HCOMM 找不到源地址时回退到一个 4 字节的通道条目。通过的普通 HOST DDR 对照也出现了同样的回退告警。建链前注册让 VMM 路径消除了该告警，故障仍能复现。

## 方案

1. **复现探针已验证的绕行**。用驱动 `halMemAlloc(MEM_HOST | MEM_TYPE_DDR | MEM_PAGE_NORMAL)` 分配 64 MiB 普通 HOST DDR，再用 `torch.frombuffer()` 创建 CPU tensor。保留 `MemoryLocation.HOST`、`backend.register_buffer()`、`device_urma` 和 PUT/GET 逻辑。先关闭 backend，再调用 `halMemFree`。
2. **正式 HiSparse 仍需验证共享池语义**。HiSparse 依赖 Offload 的共享池和设备地址。若要保留共享池，可验证传输前暂存到 HBM 再走 DEVICE PUT 的集成路径。上述实验已经验证 HBM PUT/GET，暂存集成和性能尚未验证。
3. **永久修复的定位点**。使用本地 HOST WQE 的源 VA、jetty 和任务编号关联 HCOMM/HCCP 的硬件完成记录，确认共享 VMM 地址所需的 UBC_CTP 注册和映射条件。当前证据支持该路径的兼容性问题，尚未落实到具体驱动检查或 MemFabric 代码缺陷。

`memfabric=False` 会走另一条分支，调用 `torch.empty(..., pin_memory=True)` 和 `aclrtHostRegister(..., MAPPED)`。这条分支在原环境的历史实验里于 MemCache 注册阶段返回 12。此次通过的代码使用的是 `halMemAlloc`。

## 代码与调用链

| 层次 | 代码位置与行为 |
| --- | --- |
| 原始调用者 | [probe-vmm.py](probe-vmm.py) 的 `run()` 调用 `allocate_mapped_host(..., memfabric=True)`，随后将 HOST 以及 DEVICE 缓冲区传给 `backend.register_buffer()` |
| vLLM Ascend HiSparse | `vllm_ascend/hisparse/host_pool.py` 的 `allocate_mapped_host()` 配置 `OffloadConfig.scene = Scene.SHARED`，调用 `arena.initialize()` 建 1 GiB 池，再用 `arena.empty()` 取 64 MiB，用 `arena.get_dva()` 取 NPU 虚拟地址 |
| MemFabric Offload Python | `src/smem/python/memfabric_hybrid/memfabric_hybrid/mf_acc_offload.py` 的 `_empty()` 通过 `allocator.malloc()` 取池内存，用 `torch.frombuffer()` 包装。这里的 `pin_memory` 参数只出现在接口签名中 |
| MemFabric HYBM 内存 | `src/acc_offload/csrc/acc_offload_shared_dram_entry.cpp` 的 `AllocAndExportHostSlices()` 调用 `hybm_alloc_local_memory(..., HYBM_MEM_TYPE_HOST, ...)`。在 `src/hybm/csrc/mm/hybm_vmm_based_segment.cpp` 中，`AllocLocalMemory()` 和 `MapMemBySetAccess()` 负责 `halMemAddressReserve`、`halMemCreate`、`halMemMap` 与 `halMemSetAccess` 所在路径 |
| MemCache PUT | `vllm_ascend/distributed/kv_transfer/kv_pool/ascend_store/backend/memcache_backend.py` 的 `put()` 将 HOST 源转换成 `COPY_H2G`，调用 `batch_put_from_layers()` |
| MemFabric Device URMA | `src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp` 中的 `RegisterMemoryRegionLocked()` 注册 MR，`ResolveMultiRankIoLocked()` 生成描述符，`LaunchDeviceKernelBatch()` 提交 AICPU 算子，`SynchronizePreSubmittedNotifiesLocked()` 等待完成。AICPU 提交逻辑位于 `src/hybm/ops/hybm_kernel/hybm_batch_transfer.cc` |
| 通过的对照 | [probe-hal.py](probe-hal.py) 保留注册和传输调用，仅替换 HOST 分配、释放以及地址日志 |

Pinned host 描述主机页锁定。上述 VMM HOST 描述 MemFabric Offload 的 Host DRAM 分配与映射方式。两者的名称本身都不能推出缓冲区可用于当前 UBC_CTP 路径。

## 复跑

[run-comparison.sh](run-comparison.sh) 复用原实验环境里的启动脚本和已准备好的 MemFabric、MemCache 与 vLLM SDK。传入原始复现目录，它应包含 `run.sh` 和 `reproduce-host-put.sh`。启动脚本所需的 SDK、CANN 环境和源代码目录应已按原实验配置。两组命令使用同一对 NPU 和同一套端口，依次运行。

```bash
CASE_DIR=/path/to/original-reproducer
bash run-comparison.sh "$CASE_DIR" vmm
bash run-comparison.sh "$CASE_DIR" hal
git diff --no-index probe-vmm.py probe-hal.py
```

入口会创建临时探针目录并默认开启 `ASCEND_GLOBAL_LOG_LEVEL=0`。原启动脚本会打印新的结果目录。对照成功以 `client.log` 中四组 `checked_samples=6` 及 `probe_exit=0` 为准。失败时结合客户端日志、`debug/plog/` 和客户端对应的 `debug/device-0/`。关键对照记录为原始 DEBUG `7YjNu0`、建链前注册 `ITeBMi`、普通 HOST DDR `0mjDJi`。

相关的独立部署双机 FABRIC 实验见 [A5 独立部署性能定位与复测](../A5独立部署性能定位与复测.md)。
