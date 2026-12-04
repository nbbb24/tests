# MemFabric 1.3.0 单机两卡 HOST 注册失败排查

## 背景

本次在 Ascend950DT 上用两张卡启动 MemCache 客户端和远端内存池。客户端使用卡 0，远端池使用卡 1。配置为 `device_urma`，日志确认设备协议为 `UBC_CTP`。两轮均设置 `TEST_MF_TRANSPORT_FULL_MESH=1`，只有 HOST 源缓冲区的分配方式不同。

| 组件 | 此次复跑实际版本 |
| --- | --- |
| MemFabric Python 包和原生库 | 1.3.0，原生库提交 `9dc22e2a` |
| MemCache Python 包 | 1.3.0 |
| CANN 和已安装的 AICPU 算子包 | CANN 9.2.1，MemFabric AICPU 算子包 1.3.0 |

原复现入口通过 `REPLAY_SDK_DIR` 覆盖了容器默认库目录。此前记录的 `107020 / NOTIFY_WAIT` 来自该入口加载另一套 SDK 的诊断运行。本文的环境、失败位置和对照结果均来自重新指定容器默认 1.3.0 安装后的复跑。

## 问题

客户端和内存池均成功启动并选择 `UBC_CTP`。Offload 共享 VMM 池分配和映射完成，客户端拿到 64 MiB HOST 源缓冲区，其 HVA 和 DVA 都是 `0x340000000000`。

在 `backend.register_buffer()` 期间，驱动拒绝注册这段地址，HAL 返回 `8`，最终探针以 `1` 退出。该轮在进入 PUT/GET 循环之前终止。

```text
MEMFABRIC_HOST hva=0x340000000000 dva=0x340000000000
[halHostRegister] HostRegister enter ... size=67108864; flag=0x3; devid=0
[svm_register_svm_to_peer_para_check] <errno:22, 8> Addr cap is not support register.
[halHostRegister] HostRegister exit. (ret=8; ... dst_ptr=0x0; ...)
[RegisterMemCommon] RegisterMemory failed, size: 67108864 addr: 0x340000000000 ret: 8
RuntimeError: HiSparse MemCache buffer registration failed: size=67108864, result=-1.
```

## 原因

**1.3.0 的外部 HOST 注册路径对这块已经由 Offload 映射的共享 VMM 地址调用了 `halHostRegister(..., HOST_MEM_MAP_DEV)`。驱动的地址能力检查拒绝该地址，未返回可供本次注册使用的设备映射。** DEBUG plog 同时记录了之前成功的 `halMemMap`、`halMemSetAccess`，以及稍后失败的 `halHostRegister`。

1. [probe-vmm.py](probe-vmm.py) 调用 vLLM Ascend 的 `allocate_mapped_host(..., memfabric=True)`。
2. `vllm_ascend/hisparse/host_pool.py` 选择 Offload `Scene.SHARED`，用 `arena.initialize()` 建池，用 `arena.empty()` 取缓冲区，用 `arena.get_dva()` 查询设备地址。这里的 `arena.empty` 从 Offload 池取内存并用 `torch.frombuffer()` 包装。
3. 随后探针通过 `MemcacheBackend.register_buffer()` 把同一地址交给 MemCache。1.3.0 的 `HybmConnBasedSegment::RegisterMemory()` 调用 `MemSegment::RegisterMemCommon()`。该函数为使用 `DEVICE_URMA` 的 HOST 地址调用 `DlHalApi::HalHostRegister(..., HOST_MEM_MAP_DEV, ...)`，收到 `8` 后返回。

以 1.3.0 提交 `9dc22e2a` 为准，相关代码在 `src/hybm/csrc/mm/hybm_conn_based_segment.cpp:517` 和 `src/hybm/csrc/mm/hybm_mem_segment.cpp:133`。驱动首错在客户端 DEBUG plog 的 `svm_register.c:886`。

## 方案与验证

**复现用例可用普通 HOST DDR。** [probe-hal.py](probe-hal.py) 使用 `halMemAlloc(MEM_HOST | MEM_TYPE_DDR | MEM_PAGE_NORMAL)`，再用 `torch.frombuffer()` 创建 CPU tensor。注册、`MemoryLocation.HOST`、PUT/GET 和协议设置沿用原测试。关闭 MemCache backend 后调用 `halMemFree`。

| MemFabric / MemCache 均为 1.3.0 | HOST 源 | HBM 源 | 退出码 |
| --- | --- | --- | --- |
| Offload 共享 VMM HOST | 注册返回 8，未进入 PUT/GET | 未进入测试 | 1 |
| `halMemAlloc` 普通 HOST DDR | 4 MiB、64 MiB 的 PUT、GET 和逐字节校验各通过 6 轮 | 两种大小各通过 6 轮 | 0 |

普通 HOST DDR 验证的是 MemCache 传输。正式 HiSparse 还依赖共享池、跨进程共享和 NPU 虚拟地址，替换分配器前需要验证这些用途。若要让 1.3.0 继续使用原共享池，代码修复应检查如何在注册层复用已有的 VMM 映射及其所有权，并验证该映射能用于 UBC_CTP。本文未修改 MemFabric 实现。

## 复跑

[run-comparison.sh](run-comparison.sh) 复用原实验目录中的 `run.sh` 和 `reproduce-host-put.sh`。它先检查容器默认安装的 MemFabric、MemCache 都为 1.3.0，再在临时入口中把 `REPLAY_SDK_DIR` 指向这套安装的 site-packages。两轮需串行使用同一对卡和端口。

```bash
CASE_DIR=/path/to/original-reproducer
bash run-comparison.sh "$CASE_DIR" vmm
bash run-comparison.sh "$CASE_DIR" hal
git diff --no-index probe-vmm.py probe-hal.py
```

入口默认设置 `ASCEND_GLOBAL_LOG_LEVEL=0`。核对客户端和池侧的 `PROBE_ENV` 与原生库启动日志，预期均为 1.3.0。VMM 失败跑次看 `client.log` 和客户端的 `debug/plog/`。HAL 跑次看四组 `checked_samples=6`、`HAL_HOST_FREE ret=0` 和 `probe_exit=0`。

相关的独立部署双机实验见 [A5 独立部署性能定位与复测](../A5独立部署性能定位与复测.md)。
