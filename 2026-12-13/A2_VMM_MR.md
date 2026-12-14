# A2 上 Host VMM 共享池的 RDMA 直注册排查

**2026-12-14 实测** · Ascend 910B3，物理卡 4，HDK 26.3.0.b071，Firmware 9.2.0.3.202，CANN 9.2.1。

**结论**　Provider 创建和 Proxy 导入的 Host VMM 内存都能读写，但两端向 HCOMM/HCCP 的 `RaRegisterMr` 提交 Host UVA 时都返回 `128102`。首个可定位的设备错误是 `devmm_svm_check_addr_valid` 找不到该地址的虚拟内存区域（VMA）。当前证据无法区分是还需要额外的地址映射，还是设备驱动缺少支持。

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
