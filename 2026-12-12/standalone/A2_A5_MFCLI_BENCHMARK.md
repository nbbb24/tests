# A2 / A5 `mfcli benchmark bm` Standalone 实测

验证日期为 2026-12-12（UTC+8）。两边均以原版 `mfcli benchmark bm` 执行单机 Standalone 冒烟，启动一个 Provider 和一个 Proxy。分支运行二进制来自 `A5_standalone@c4211aefa8c645f73ac31ca71adbf06f531bfdda`。

| 平台和版本 | 协议 | `D2rH` 写入 | `rH2D` 读回 |
| --- | --- | --- | --- |
| A2 `.150`，`A5_standalone` | `device_rdma` | 通过，0.111879 GB/s | 通过，0.155688 GB/s |
| A5 `.35`，`A5_standalone` | `device_urma` | 校验失败，64,990 / 65,536 字节不一致 | 单独运行通过，0.051297 GB/s |
| A5 `.35`，源仓 `master@267e7de5cf59898030a876dee7ac18eadf48f5b5` | `device_urma` | 通过，0.048500 GB/s | 通过，0.446461 GB/s |

带宽为 64 KiB 单块、batch 1、2 次拷贝、0 次预热的冒烟结果。成功运行均生成 JSON 并以退出码 0 结束。A5 分支双向命令在首个 `D2rH` 阶段退出 1，`rH2D` 用 `--direction read` 单独运行。测试覆盖同机；实机跨节点 benchmark 未执行。

## 配置与复现

- A2 使用 Ascend910B3，宿主卡 4、5 映射到验证容器的逻辑卡 0、1，驱动 `26.3.0.b071`，CANN `9.2.1`。A5 使用 Ascend950DT，物理卡 0、1，驱动 `26.3.0.b050`，CANN `9.1.0`。两边 benchmark 都用 `--device 0`，Provider 的最低 DRAM 池为 4 GiB。
- `mfcli benchmark bm --deployment-mode standalone --protocol <device_rdma|device_urma> --device 0 --block-size 64K --batch-size 1 --copy-count 2 --warmup-count 0`。测试使用 loopback store 和独立端口，结果 JSON 与日志写到容器 tmpfs。A2 使用原生 Device RDMA；A5 设置 `MF_HYBM_URMA_SWAP_SPACE_SIZE=64`。
- 首轮两边都卡在 `torch.zeros` / `zero_()` 对应的 `aclnnInplaceZero`。切回镜像的原生 CANN `opp` 目录后，独立的 `torch.zeros` 和 `zero_()` 探针均通过。A5 的 Device URMA 随后报告原生 `opp` 内缺少 `libcann_hybm_kernel.json`。在 A5 临时容器的原生 CANN 目录执行 `mfcli kernel install --soc-version A5` 后，同一分支二进制成功建链并进入数据阶段。
- A2 容器原 `/dev/shm` 为 256 MiB，本轮在其独立挂载命名空间临时扩为 6 GiB。A5 主机根分区仍满，复用上次的私有 Docker/containerd 内存盘方案，使用原镜像只读快照和 URMA provider 插件。

## A5 同机批量写入定位

分支的 Provider 成功注册 4 GiB VMM 池，Proxy 判定 `LOCAL` 并成功注册工作缓冲区。`D2rH` 调用阶段未报告失败，后续逐字节校验记录 `wrong_bytes=64990`。benchmark 的 `0xA5` 哨兵与其预期数据恰有 546 个字节相同，差异数与完整保留哨兵一致。

在同一机器上用 8 MiB VMM 池复现，并分别直接读取 Provider 和 Proxy 的 CPU 视图。64 KiB 标量 `L2G`、标量 `G2L` 和批量 `G2L` 均为零差异。批量 `L2G` 返回 0，目的区仍全部是 `0xA5`。对池内 2 MiB 子区间显式注册后，批量写入仍复现。

进一步直接调用 ACL，同一进程、同类 VMM 地址上的 `aclrtMemcpy` 同步 D2H 写入正确。`aclrtMemcpyAsync` 和 `aclrtSynchronizeStream` 均返回 0，但目的区仍保留全部哨兵字节，显式注册前后结果一致。分支同机批量写入在 `hybm_data_op_host_shm.cpp` 的 `BatchCopyDeviceToHost` 经由 `registeredHostShm` 进入 `BatchCopyRegisteredAsync`，会使用上述 ACL 异步路径。源仓 master 同条件通过双向 benchmark。

```text
before_batch_write ret=0
DATA Provider_before_batch_write wrong=65280/65536 poison=65536/65536
before_acl_sync_d2h ret=0
DATA RAW_before_acl_sync_d2h wrong=0/65536
before_acl_async_d2h ret=0
before_acl_stream_sync ret=0
DATA RAW_before_acl_async_d2h wrong=65280/65536 poison=65536/65536
after_acl_async_d2h ret=0
after_acl_stream_sync ret=0
DATA RAW_after_acl_async_d2h wrong=65280/65536 poison=65536/65536
```

## 提交与清理

本地 `A5_standalone` 已整理为 `144ae37232e8911121a78180a4d90bea8967dd1c`，父提交为最新源仓 master `267e7de5cf59898030a876dee7ac18eadf48f5b5`。`git diff c4211aefa 144ae372` 为空。测试二进制按实际构建的 `c4211aefa` 记录。

每次运行前检查目标卡无运行进程和打开句柄。A2 原测试容器恢复退出状态，默认 `/dev/shm` 仍为 256 MiB。A5 临时 Docker/containerd 与内存盘已删除，原容器仍处于退出状态。四张目标卡在收尾复查中均为空闲。
