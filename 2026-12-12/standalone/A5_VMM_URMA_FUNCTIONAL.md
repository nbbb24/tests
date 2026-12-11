# A5 Standalone VMM / Device URMA 实机验证

验证日期为 2026-12-12（UTC+8）。代码为 `A5_standalone@c4211aefa8c645f73ac31ca71adbf06f531bfdda`。测试机为 `.35`，两端使用物理卡 0、1（Ascend950DT，`Ascend950DT_9572`）。驱动 `26.3.0.b050`，固件 `9.2.0.200.211`，镜像文件系统来自 `quay.io/ascend/vllm-ascend:v0.23.0-a5`，CANN `9.1.0`，Python `3.12.13`，GCC `11.4.0`。

## 结果

| 场景 | 结果 | 证据 |
| --- | --- | --- |
| 同机 VMM 导入 | 通过 | `verdict=LOCAL`，Proxy 有 HVA，注册前查询 DVA 返回空，CPU 读共享页 `0/65536` 字节差异 |
| Proxy 显式注册池内缓冲区 | 通过 | 注册和注销 2 MiB 子区间均返回 0，日志显示该地址的 `HcommMemReg` 成功，Provider 8 MiB 池也已完成 URMA 注册 |
| 同机双向数据 | 通过 | `H2G`、`G2H` 均返回 0，两端校验均为 `0/65536` 字节差异 |
| 模拟跨机 Device URMA | 通过 | `verdict=REMOTE`，Proxy 无 Provider 池 HVA，`L2G`、`G2L` 均返回 0，两端校验均为 `0/65536` 字节差异 |

最终同机和模拟跨机运行中，Provider 与 Proxy 进程均以 0 退出。

## 可复现配置

- 使用 `MF_BUILD_JOBS=4 bash script/build_and_pack_run.sh --build_mode DEBUG` 构建提交，在容器内存盘的独立 venv 和 CANN 配置副本中安装 1.5.0 及 `mfcli kernel install --soc-version A5`。
- 配置 `host_shm:device_urma`、`BmDeploymentMode.STANDALONE` 和 56 位 GVA。Provider 的 DRAM 池为 8 MiB，Proxy 提供 0 字节。两个进程分别设置 `ASCEND_RT_VISIBLE_DEVICES=0` 和 `1`。每个进程只见一张卡，`torch.npu.set_device` 和 `bm.initialize` 使用的逻辑设备号均为 `0`，rank 由 `BmConfig.rank_id` 指定。
- Provider 先加入并以 CPU 填入 `0xA5`，随后启动 Proxy 的 BM 初始化。同机直接读取导入 HVA 并检查注册前 DVA 为空，再显式注册池内偏移 2 MiB 处的 2 MiB 缓冲区。完成双向传输后注销此缓冲区。
- 模拟跨机将两端 `TEST_MF_STANDALONE_NODE_GROUP` 分别设为 0 和 1，并设置 `MF_HYBM_URMA_SWAP_SPACE_SIZE=64`（MiB）。使用两个独立的 NPU 张量作为 `L2G` 的源缓冲区和 `G2L` 的目标缓冲区。目标缓冲区初值来自 CPU 到 NPU 的拷贝。最后让 Proxy 在 Provider 仍在线时完成销毁。
- 每次传输 65,536 字节。写入数据第 `i` 个字节为 `(31*i + 7) % 256`，读回数据为 `(17*i + 71) % 256`。接收方读取完整缓冲区并逐字节比较。

## 最终日志证据

```text
verdict=LOCAL
same_pool_HVA=yes pre_register_DVA=no
proxy CPU sees imported pool mismatched=0/65536
device_urma registerMem success, addr: 0x124000200000 len: 2097152
proxy pool subrange register ret=0
proxy H2G ret=0
proxy G2H ret=0
proxy pool subrange unregister ret=0
RESULT mode=same provider=0 proxy=0

verdict=REMOTE
remote_pool_HVA=no
proxy URMA L2G ret=0
proxy URMA G2L ret=0
provider CPU verified PUT mismatched=0/65536 sha256=ef4636928161808e87035fa51983821677527ccd9661991c5d0126a778b2268a
proxy device buffer verified GET mismatched=0/65536 sha256=b124d9bf96470fe85036a6c6a3fe3468b58ba0b592a59e04dd8bbe0a48d927ce
RESULT mode=cross provider=0 proxy=0
```

## 阻塞、根因与证据

1. **原容器启动失败。** 宿主 Docker 的根分区 1.5 TB、可用块为 0、使用率 100%，inode 使用率 12%。`docker start vllm-sxy` 在 `/var/lib/docker/rootfs/overlayfs/` 创建目录时返回 `ENOSPC`。本地 `docker save` 获得的归档只有 12 KiB，包含 manifest 但缺少实际的配置 blob 和镜像层。用原容器的已展开镜像层在独立挂载命名空间只读合并，并流式导入独立内存盘 Docker。Docker、containerd 和应用构建都使用私有 tmpfs，临时容器只映射卡 0、1。
2. **ACL 初始化失败。** `aclInit=0`，`aclrtGetDeviceCount=0 visible=1`，但 `aclrtSetDevice=507033`。Ascend plog 首错是 `urma get device list failed`，随后 `dms_get_ub_dev_info failed (ret=14; num=0)`、`drvHdcSessionConnect failed` 和 `TsdOpen failed`。跟踪显示挂载的驱动访问 `/usr/local/Ascend/driver/lib64/driver/urma` 时返回 `ENOENT`，该路径指向容器原本缺失的 `/usr/lib64/urma`。仅向临时容器补入宿主已有 URMA provider 插件，动态链接日志显示 `liburma-udma.so` 和 `liburma_ubagg.so.0` 已初始化，同一 ACL 探针恢复 `aclrtSetDevice=0`。
3. **显式逻辑设备号。** 早期脚本把 Proxy rank 1 作为 `bm.initialize` 的设备参数。在只可见一张卡时，这导致 `RtGetLogicDevIdByUserDevId failed, deviceId: 1 logicDeviceId: -1`。使用进程内逻辑设备号 0 后，同机和模拟跨机均成功加入。
4. **跨机测试缓冲区。** 未显式注册的 NPU 源缓冲区走 `DataOpDeviceURMA::SafePut`，默认 URMA swap 为 0 时返回 `urmaSwapMemoryAllocator_ is not initialized`。按 `hybm_data_op_device_urma.cpp` 中读取的 `MF_HYBM_URMA_SWAP_SPACE_SIZE` 配置为 64 MiB 后，`L2G` 返回 0 且 Provider 逐字节校验通过。接下来的测试脚本 `zero_()` 触发 `aclnnInplaceZero` 的 tiling 缺失（561103）。最终用独立的读回张量，保持同一 MemFabric 二进制，`G2L` 同样通过。
5. **并发退出日志。** 前一轮同机在双方同时销毁时，服务端向已开始退出的 Provider 发出 `REMWLST`，异步回调记了一条 `RmvWhiteList FAIL`，随后 `CloseDevice success`。最终改用 Proxy 先销毁、Provider 在 Proxy 确认后销毁的顺序复测，两组均记录 `CloseDevice success`，未再见该日志。

## 范围与清理

模拟跨机用真实 A5 卡和 Device URMA 通道，两端位于同一物理主机。真实双机链路待验证。

每次测试前使用 `npu-smi info` 和 `fuser` 核对卡 0、1，空闲后才执行。结束后仅停止临时容器和私有 Docker/containerd，删除专属于本次验证的 tmpfs 目录。原 `vllm-sxy` 保持退出状态，复查两张卡均为 `OK` 且无运行进程。分支和宿主配置未改动。
