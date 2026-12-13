# A2 / A5 单机 Standalone 从 256 B 到 32 MiB 的对比

测试日期为 2026-12-12（UTC+8）。源仓 `master@267e7de5cf59898030a876dee7ac18eadf48f5b5` 和当前 `A5_standalone@144ae37232e8911121a78180a4d90bea8967dd1c` 均从对应提交独立构建。

| 平台 | master 写 / 读 | 当前分支写 / 读 |
| --- | --- | --- |
| A2 | 18/18、18/18 | 18/18、18/18 |
| A5 | 18/18、18/18 | 0/18、6/18 |

每组数字为数据校验通过数 / 总测点数。A5 的两版均请求建立本地 URMA 链路，EID 查询失败后实际测到 ACL 回退路径。本轮只测同机。

## 实现

`A5_standalone@144ae372` 在现有 `HybmConnBasedSegment` 内新增 VMM 池的申请、导入和释放分支。`UsesProviderVmm()` 只在 Ascend 950、`STANDALONE` 且数据操作类型恰为 `host_shm:device_urma` 时启用，要求 GVA V4。Provider、Proxy、节点判定和传输注册仍用现有 Conn 架构，整个变更使用原有 segment 类型。Standalone 的 `device_urma` 由 `SmemBmValidateDataOp` 补上 `host_shm` 位，因此下面的 A5 benchmark 命中 VMM 分支。

| 阶段 | 实现 | 对应源码 |
| --- | --- | --- |
| Provider 申请和发布池 | 用 `HalMemCreate` 申请 Host DDR 大页，预留 VA、映射并赋予 CPU 读写权限。`HalMemExport` 导出共享句柄，在现有 `HostExportInfo` 后追加带版本和池大小的 `ProviderVmmInfo`。Provider URMA 服务对池设置 Device 访问权限，并通过 `RegisterMappedHostMemory` 注册整池。 | `HybmConnBasedSegment::CreateProviderVmmPool`、`HybmConnBasedSegment::Export`、`UrmaProviderDevice::RegisterMemory` |
| 同机 Proxy 导入 | 校验描述和 GVA 范围，用 `HalMemImport` 导入句柄并映射到本进程，为池建立 `GVA → HVA`，此时仅授予 CPU 权限。 | `HybmConnBasedSegment::ImportProviderVmm`、`MapProviderVmmPool` |
| Proxy 显式注册和释放 | 第一次显式注册池内子区间时为该 Proxy 的 NPU 开启 VMM 池的 Device 访问，添加该子区间的 VA 记录。实体层把子区间交给现有 `RegisterMemoryRegion`，由 URMA transport 调用 `HcommMemReg`。退出时先注销活动子区间，再解除池映射和释放句柄。 | `HybmConnBasedSegment::RegisterMemory`、`MemEntityDefault::RegisterLocalMemory`、`UnmapLocalProviderRegionAsReserved` |
| 远端 Proxy | 记录远端 Provider 元数据，访问由现有 Device URMA 路由。VMM CPU 映射只对同机 Provider 执行。 | `HybmConnBasedSegment::ImportProviderVmm`、`GetAddressScope` |

共享池、控制通道和数据通道是三个层面。A5 Proxy 通过 Conn 加入并映射同机池。批量 Host ↔ Device 走同机路径时，`TryLocalUrmaBatch` 可尝试本地 URMA，建链失败时走 ACL 回退。本轮记录到了 EID 查询失败和回退日志。A2 未触发 VMM 条件，本轮纯 `device_rdma` 的同机传输按 `IsSameNodeRdmaPath()` 也走 Device RDMA，Provider 仍使用原有池实现。早期 A2 功能探针显式配置 `host_shm:device_rdma`，同机因此覆盖 SHM 路由。

相对测试基线变更集中在 9 个文件，增加 381 行、删除 28 行，含回归用例。以下早期功能探针和单测使用 `c4211aefa`，它与扫点使用的 `144ae372` 源码树相同，已用 `git diff --exit-code c4211aefa 144ae372` 核对。

## 功能验证

| 验证项 | 操作和判定条件 | 结果 |
| --- | --- | --- |
| 定向单测 | aarch64 DEBUG，mock CANN/驱动，覆盖 Conn segment、Provider URMA、Standalone 节点分组和 segment 管理。VMM 用例检查导入时只有 CPU 地址、显式注册开启 Device 权限、活动注册期间拒绝拆池。 | 98 项通过。见 [单测记录](./A2_SHM_RDMA_FUNCTIONAL.md#定向单测)。 |
| A5 同机导入与显式注册 | Provider 建 8 MiB 池并写入 `0xA5`。Proxy 检查 `LOCAL`、能通过 HVA 读相同初值、池内地址在注册前查不到 DVA。随后显式注册并注销偏移 2 MiB 的 2 MiB 子区间，核对该地址的 `HcommMemReg` 日志。 | CPU 读取 64 KiB 零差异，子区间注册及注销均返回 0。 |
| A5 同机 CPU 数据 | Proxy 调用 `H2G`、`G2H`，分别在 Provider 和 Proxy 端比较 64 KiB 确定性数据。 | 双向零差异，两个进程均以 0 退出。 |
| A5 模拟跨机 Device URMA | 同一物理机用两张实际 NPU，将 Provider 和 Proxy 的 `TEST_MF_STANDALONE_NODE_GROUP` 分别设为 `0`、`1`。确认 `REMOTE`，Proxy 查不到远端池 HVA。预留 64 MiB URMA swap，分别执行 64 KiB `L2G` 和 `G2L`。 | 双向零差异，两个进程均以 0 退出。见 [A5 实机日志及配置](./A5_VMM_URMA_FUNCTIONAL.md)。 |
| A2 对照 | 早期功能探针用 `host_shm:device_rdma` 分别验证 `LOCAL` 和模拟 `REMOTE`，检查映射和 64 KiB CPU 读写。本轮用纯 `device_rdma` 对 master 和分支做同机读写扫点。 | 功能探针双向零差异。本轮两版各 18 档读写全过。见 [A2 功能记录](./A2_SHM_RDMA_FUNCTIONAL.md)。 |

模拟跨机验证了实际 Device URMA 的远端路由。真实双物理机和同机 URMA 成功建链后的读写与带宽仍待实测。

## 条件与复现

- A2（`.150`）为 Ascend910B3，驱动 `26.3.0.b071`，CANN `9.2.1`，`--protocol device_rdma`，用宿主物理卡 4（容器逻辑卡 0）。A5（`.35`）为 Ascend950DT_9572，驱动 `26.3.0.b050`，CANN `9.1.0`，`--protocol device_urma`，用物理卡 0。
- 每次单独启动一个同机 Provider 和一个 Proxy。写方向为 Device → Provider DRAM（`D2rH`），读方向为 Provider DRAM → Device（`rH2D`）。这里的“读”“写”均以 Proxy 为视角。
- 18 个块大小按 2 倍递增，固定 batch 64、正式拷贝 5 次、预热 2 次。按 256 B–1 MiB 和 2–32 MiB 两组执行，遇到校验失败时单独归档失败点并继续其余尺寸。32 MiB 每批有效载荷为 2 GiB。
- 均用 `MF_BUILD_JOBS=4 bash script/build_and_pack_run.sh --build_mode DEBUG` 独立构建，使用镜像原生 CANN `opp`。A5 仅在临时容器安装 `mfcli kernel install --soc-version A5`。
- A2 测试配置为 `MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0 MF_HYBM_ENABLE_4K_PAGE=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=64`。A5 为 `ASCEND_RT_VISIBLE_DEVICES=0 MF_HYBM_URMA_SWAP_SPACE_SIZE=64`。两边均开独立 loopback store，Provider 端口为 `PORT+7`。
- A2 原版 benchmark 有启动竞态，源仓小块读时 Proxy 曾在 Provider 完成加入前执行 `seed Provider slice`，收到 `Global registration not found (-2017)`。在两版的临时 benchmark 中加入一次同样的就绪等待。Provider 在初始化成功后发布就绪，Proxy 在初始化前等待。受影响测点已复测。等待位于预热和计时之前，数据路径及校验逻辑保持原样。

```bash
# PROTOCOL 为 device_rdma 或 device_urma，PORT 取未占用的端口。
# DIRECTION 分别取 write 和 read，SIZES 分别取下列两组。
# 256,512,1024,2048,4096,8192,16384,32768,65536,131072,262144,524288,1048576
# 2097152,4194304,8388608,16777216,33554432
MEMFABRIC_PROVIDER_PORT="$((PORT + 7))" mfcli benchmark bm \
  --deployment-mode standalone --protocol "$PROTOCOL" --device 0 \
  --direction "$DIRECTION" --ip "tcp://127.0.0.1:$PORT" \
  --nic "tcp://127.0.0.1:$((PORT + 2))" --block-size "$SIZES" \
  --batch-size 64 --copy-count 5 --warmup-count 2 --log 1 \
  --result "$RAM_RESULT"
```

### 校验顺序

1. Provider 加入后启动 Proxy，等待池和工作缓冲区就绪。每档、每个方向使用同一份确定性数据和 64 个块地址。
2. 写入 `D2rH` 从 Device 填充源数据并预热。正式计时前用 `0xA5` 覆盖 Provider 目标区，正式批量写后用单次 `G2L` 读回 Device，再逐字节比对。哨兵用于识别只保留预热结果或目标区未写入的情况。
3. 读取 `rH2D` 在正式拷贝前由标量 `L2G` 把 Device 数据预填到 Provider 池，然后用 `0xA5` 覆盖 Device 目标区。预热结束后再次覆盖目标区，正式批量读后对目标逐字节比对。
4. 通过标准是退出码 0，结果 JSON 包含对应方向和块大小，逐字节对照为零差异。失败则记录首错和 `wrong_bytes`，之后补齐该组余下的尺寸。两个方向分开执行，避免一次写失败中断读测试。

## 带宽结果

单位为十进制 GB/s，来自 `mfcli` JSON 的 `bandwidth_gbps`。通过逐字节校验的点才记录带宽。

### A2

| 块大小 | master 写 | 当前分支写 | master 读 | 当前分支读 |
| --- | ---: | ---: | ---: | ---: |
| 256 B | 0.0154 | 0.0157 | 0.0152 | 0.0160 |
| 512 B | 0.0336 | 0.0326 | 0.0305 | 0.0322 |
| 1 KiB | 0.0669 | 0.0661 | 0.0602 | 0.0665 |
| 2 KiB | 0.1333 | 0.1314 | 0.1211 | 0.1315 |
| 4 KiB | 0.2678 | 0.2637 | 0.2380 | 0.2593 |
| 8 KiB | 0.5331 | 0.5258 | 0.4913 | 0.5238 |
| 16 KiB | 1.084 | 1.052 | 0.9587 | 1.086 |
| 32 KiB | 2.123 | 2.140 | 1.928 | 2.093 |
| 64 KiB | 4.081 | 4.136 | 3.786 | 4.139 |
| 128 KiB | 8.057 | 7.985 | 7.579 | 8.292 |
| 256 KiB | 14.062 | 14.105 | 15.394 | 15.179 |
| 512 KiB | 17.340 | 17.151 | 18.170 | 18.472 |
| 1 MiB | 19.124 | 19.008 | 19.884 | 20.409 |
| 2 MiB | 19.874 | 20.017 | 21.688 | 21.864 |
| 4 MiB | 20.601 | 20.675 | 22.313 | 22.430 |
| 8 MiB | 20.958 | 20.971 | 22.630 | 22.756 |
| 16 MiB | 21.128 | 21.113 | 22.677 | 22.794 |
| 32 MiB | 21.205 | 21.206 | 22.794 | 22.858 |

A2 大块读取首轮先测 master，随后测当前分支。表中 2–32 MiB 读使用换序复测的数据。32 MiB 首轮为 25.473 / 22.797 GB/s（master / 分支），换序后为 22.794 / 22.858 GB/s。首轮差距在换序后未复现。

### A5

| 块大小 | master 写 | 当前分支写 | master 读 | 当前分支读 |
| --- | ---: | ---: | ---: | ---: |
| 256 B | 0.0412 | 校验失败 | 0.0399 | 0.0431 |
| 512 B | 0.0872 | 校验失败 | 0.0865 | 0.0935 |
| 1 KiB | 0.1845 | 校验失败 | 0.1795 | 0.1818 |
| 2 KiB | 0.3626 | 校验失败 | 0.3613 | 0.3670 |
| 4 KiB | 0.7050 | 校验失败 | 0.7101 | 0.7566 |
| 8 KiB | 1.454 | 校验失败 | 1.455 | 1.585 |
| 16 KiB | 2.849 | 校验失败 | 2.851 | 校验失败 |
| 32 KiB | 5.641 | 校验失败 | 5.777 | 校验失败 |
| 64 KiB | 10.050 | 校验失败 | 10.660 | 校验失败 |
| 128 KiB | 15.330 | 校验失败 | 12.690 | 校验失败 |
| 256 KiB | 22.425 | 校验失败 | 15.688 | 校验失败 |
| 512 KiB | 28.495 | 校验失败 | 18.687 | 校验失败 |
| 1 MiB | 33.126 | 校验失败 | 21.177 | 校验失败 |
| 2 MiB | 26.972 | 校验失败 | 22.356 | 校验失败 |
| 4 MiB | 33.042 | 校验失败 | 22.766 | 校验失败 |
| 8 MiB | 38.768 | 校验失败 | 23.228 | 校验失败 |
| 16 MiB | 40.214 | 校验失败 | 23.372 | 校验失败 |
| 32 MiB | 42.649 | 校验失败 | 23.510 | 校验失败 |

## A5 失败证据

- 主板 43 的本地 URMA 使用 `UBC_CTP`。master 和当前分支均在 `getEidList_` 查询 NPU 0 的 URMA 设备索引 3 时收到 `-8005`，随后记录 `urma link init failed, local copy degrades to acl`。本机 ACL 回退路径覆盖了上表的 A5 测点。URMA 成功建链时的性能与正确性待实测。
- 两个方向均进入数据校验。批量拷贝在返回错误时会直接退出，此处写入在标量读回时发现内容不符，读取在检查 Device 目标缓冲区时发现内容不符。已有的 ACL 探针在相同环境中复现过对 VMM 池的同步 D2H 拷贝正确、异步 D2H 和 stream 同步均返回 0 但目的地址保留哨兵。该证据对应写方向。[上一轮直接 ACL 探针](./A2_A5_MFCLI_BENCHMARK.md)
- 32 MiB 写的首轮退出码为 137。私有容器 `memory.peak=25769824256`，`memory.events` 记录 `oom_kill=3`，宿主日志记录 `Memory cgroup out of memory`。只将临时容器上限从 24 GiB 调到 48 GiB 后，同参数复测进入校验，仍有 1,576,774,019 / 2,147,483,648 字节不一致。32 MiB 读也进入逐字节校验并失败。
- 16 KiB 读回单独复测。在原批量校验失败后，用相同池地址和 Device 目标执行一次等长（1 MiB）标量 `G2L`，标量读返回 0，但仍有 691,622 字节不一致，与同轮批量读的差异数相同。随后在独立诊断中，在 `seed Provider slice` 的 Device → VMM 调用已返回 0 后、任何 H2D 前，用 `G2H` 把 VMM 源读到 CPU，已经有 690,314 / 1,048,576 字节错误。改用 CPU 的 `H2G` 重写同一个池区间，CPU 复读零差异，原来的批量读也通过。16 KiB 读失败已定位到 benchmark 的 Device → VMM 预填阶段。改过预填的诊断结果记录于此，表中保留原测试失败。

| 方向 | 块大小 | 错误字节 / 本批载荷 |
| --- | --- | ---: |
| `D2rH` | 256 B | 16,247 / 16,384 |
| `D2rH` | 512 B | 32,495 / 32,768 |
| `D2rH` | 1 KiB | 64,990 / 65,536 |
| `D2rH` | 2 KiB | 129,980 / 131,072 |
| `D2rH` | 4 KiB | 259,959 / 262,144 |
| `D2rH` | 8 KiB | 519,919 / 524,288 |
| `D2rH` | 16 KiB | 690,323 / 1,048,576 |
| `D2rH` | 32 KiB | 1,380,623 / 2,097,152 |
| `D2rH` | 64 KiB | 3,477,776 / 4,194,304 |
| `D2rH` | 128 KiB | 5,522,662 / 8,388,608 |
| `D2rH` | 256 KiB | 11,236,418 / 16,777,216 |
| `D2rH` | 512 KiB | 22,466,336 / 33,554,432 |
| `D2rH` | 1 MiB | 45,462,179 / 67,108,864 |
| `D2rH` | 2 MiB | 94,049,443 / 134,217,728 |
| `D2rH` | 4 MiB | 218,878,832 / 268,435,456 |
| `D2rH` | 8 MiB | 409,460,404 / 536,870,912 |
| `D2rH` | 16 MiB | 853,680,151 / 1,073,741,824 |
| `D2rH` | 32 MiB | 1,576,774,019 / 2,147,483,648 |
| `rH2D` | 16 KiB | 691,622 / 1,048,576 |
| `rH2D` | 32 KiB | 1,380,662 / 2,097,152 |
| `rH2D` | 64 KiB | 2,761,277 / 4,194,304 |
| `rH2D` | 128 KiB | 5,522,647 / 8,388,608 |
| `rH2D` | 256 KiB | 11,394,627 / 16,777,216 |
| `rH2D` | 512 KiB | 23,022,864 / 33,554,432 |
| `rH2D` | 1 MiB | 50,631,581 / 67,108,864 |
| `rH2D` | 2 MiB | 91,373,758 / 134,217,728 |
| `rH2D` | 4 MiB | 209,454,723 / 268,435,456 |
| `rH2D` | 8 MiB | 402,357,677 / 536,870,912 |
| `rH2D` | 16 MiB | 854,227,121 / 1,073,741,824 |
| `rH2D` | 32 MiB | 1,565,283,578 / 2,147,483,648 |

### 驱动和 CANN 配套证据

2026-12-12 的只读复查中，A5 `.35` 的 NPU 0 通过 `npu-smi info -t board -i 0` 报告宿主驱动 `26.3.0.b050`、固件 `9.2.0.200.211` 和 `Compatibility: OK`。测试容器内 CANN 为 `9.1.0`。板卡字段来自宿主，导入 VMM 后执行 ACL 拷贝的具体配套关系仍待核实。[昇腾版本配套查询](https://www.hiascend.com/en-sg/developer/download/compatibility)

- **本地 URMA 建链。** 首错在 `hybm_urma_eid_query.cpp` 的 `dcmi_eid_list` 阶段，NPU 0 的 URMA 设备索引 3 查询返回 `nativeCode=-8005`。随后 `hybm_local_copy_wrapper.cpp` 记录 `urma link init failed, local copy degrades to acl`。两版表现一致。950 的 DCMI 文档将 `-8005` 定义为内部错误，具体触发条件待定位。[950 DCMI 返回码](https://gitcode.com/cann/driver/blob/999c25d7406900c7c55e747bbc59a8817f8d5650/docs/zh/Ascend_950_DCMI_API/Ascend_950_DCMI_API/return_codes.md)
- **ACL 回退的数据正确性。** 当前分支的批量 D2H 在 `hybm_data_op_host_shm.cpp` 通过 `BatchCopyRegisteredAsync` 调用 ACL 异步拷贝。独立探针已经复现 ACL 和 stream 同步返回成功、VMM 目的区仍保留哨兵。16 KiB × 64 的读对照确认错误在计时前的 Device → VMM 预填阶段。现有实测都使用同一套驱动和 CANN，版本因素仍缺对照。待验证项是保持宿主驱动、卡和 VMM 探针一致，用配套 CANN 镜像分别复测 EID 查询和同步、异步 D2H。

## 清理

每次运行前检查目标 NPU 的进程和打开句柄。A2 的 `vllm-sxy` 已恢复为退出状态、原内存限制和默认 256 MiB `/dev/shm`。A5 只读复用原容器镜像，独立 tmpfs 中的验证容器和 Docker/containerd 已停止并删除，宿主原 `vllm-sxy` 保持退出。测试结果及运行日志保存在测试期间使用的 tmpfs，报告提交至本仓库。源码分支未因本次测试改动。
