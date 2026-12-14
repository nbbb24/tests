# A2 上 Host VMM 共享池的 RDMA 直注册排查

**2026-12-14 实测** · Ascend 910B3，物理卡 4，HDK 26.3.0.b071，Firmware 9.2.0.3.202，CANN 9.2.1。

**结论**　Provider 创建和 Proxy 导入的 Host VMM 内存都能读写，但两端向 HCOMM/HCCP 的 `RaRegisterMr` 提交 Host UVA 时都返回 `128102`。首个可定位的设备错误是 `devmm_svm_check_addr_valid` 找不到该地址的虚拟内存区域（VMA）。当前证据无法区分是还需要额外的地址映射，还是设备驱动缺少支持。

## 一键复现

在 A2 **宿主机**以 root 运行 [a2_vmm_mr.sh](./a2_vmm_mr.sh)。把 4 换成已确认空闲的物理卡号。需要 Docker、本地镜像 `quay.io/ascend/vllm-ascend:v0.30.0`、`npu-smi`、`fuser` 和 `flock`。

```bash
bash a2_vmm_mr.sh 4 --logs
echo "exit=$?"
```

脚本检查卡状态及占用，只映射所选计算卡，在临时容器内直接调用 HAL、ACL 和 HCCP，无需编译 MemFabric。可省略 `--logs`。加上它会在复现失败且卡仍空闲时，用宿主机 Python 3 和 `msnpureport` 提取本次设备日志，临时目录在内存中，退出时清理。换版本时同时指定 `IMAGE` 和镜像内的 `CANN_ENV`，核对输出的 `RA library` 路径。

| 退出码 | 如何判断 |
|---|---|
| 0 | 两个进程的普通内存和 VMM 均注册成功。未建 QP，未测试网络传输。 |
| 2 | 普通内存前后两次注册均成功，至少一个进程的 VMM 注册失败。对照下方日志判断是否同一问题。 |
| 4 | 卡忙、已锁定或状态不符合要求，未开始测试。 |
| 其他 | 查看第一个报错，不能据此判定 VMM 不支持。 |

## 测了什么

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
