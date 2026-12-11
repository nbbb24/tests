# A2 独立部署回归记录

日期为 2026-12-11。源码为 `A5_standalone@33e266ea8c30a24d6218ff51e7d1d4fc40b5758c`。本次目标是验证 A2 的现有 `host_shm:device_rdma` 路径。该提交的 HAL VMM 共享池入口仅对 A5 `host_shm:device_urma` 启用。 [源码分支](https://gitcode.com/nbbb24/memfabric_hybrid/tree/A5_standalone)

## 环境与结果

| 节点 | 环境 | 结果 |
| --- | --- | --- |
| .150 | 910B3，驱动及 npu-smi 26.2.rc1.b020，CANN 9.2.1，aarch64，GCC 11.4，Python 3.12.16，`quay.io/ascend/vllm-ascend:v0.30.0` | DEBUG 构建、私有安装和 A2 算子安装通过。卡对 2/3 和 4/5 的同机回归进程均在 ACL 初始化退出。 |
| .143 | 910B3，npu-smi 26.2.rc1.b020 | 多次复查均有进程占用 0–7 号卡，6 号卡显示 `Critical`。双机用例未启动。 |

测试使用自建 `vllm-sxy` 容器，源码与包位于容器内存盘。镜像 ID 为 `sha256:74224d25260decde6abdd26c6ebc383faadbaf792115631bdbe966793742c4db`。每轮启动前执行 `npu-smi info`，要求选定卡健康且进程表为空。切换到 4/5 号卡前也用 `fuser` 检查了对应的设备节点。

## 复现条件

```bash
MF_BUILD_JOBS=4 bash script/build_and_pack_run.sh --build_mode DEBUG
TORCH_DEVICE_BACKEND_AUTOLOAD=0 mfcli kernel install --soc-version A2
```

同机对照设计为两个进程，分别担任 Provider 和 Proxy。Proxy 本地 DRAM 为 0，Provider 共享池为 2 MiB，使用 `host_shm:device_rdma`、56 位 GVA、`MF_HYBM_RDMA_USE_HCOMM=0` 和 loopback TCP store。用例计划逐字节比对 64 KiB 的同机池可见性、H2G 写入和 G2H 读回；三项数据校验均未执行到。

| 尝试 | 选卡 | 首错 | 两端退出码 |
| --- | --- | --- | --- |
| 首次同机 | 2/3 | `aclInit 507899`，驱动 `EL0020` 指向设备 2 | 1 / 1 |
| 原卡对重试 | 2/3 | 同一个 `EL0020` | 1 / 1 |
| 更换卡对 | 4/5 | `aclInit 507899`，驱动 `EL0020` 指向设备 4 | 1 / 1 |
| `docker exec --privileged` 单进程对照 | 4 | 同一个 `EL0020` | 1 |

## 失败证据

```text
RuntimeError: ... NPU function error: aclInit, error code is 507899
Resource_Busy(EL0020): Device 4 is occupied by multiple containers.
Get device cnt failed, retCode=0x7020010
```

复现所需的用户态调用只有 `torch.npu.set_device(0)`，发生在 `mf.initialize()` 之前。运行 `npu-smi info -t device-share -i 4 -c 0` 读到 `Device-share Status: False`。证据确认 ACL 被驱动的跨容器设备占用检查拒绝，当前材料不足以确认驱动登记的具体占用方。宿主机设备共享设置保持现状。A2 的 BM、SHM 和 Device RDMA 数据面均未进入，以上结果用于说明实机验证阻塞。
