# A5 standalone KV transfer 双向临时链路测试报告

测试时间为 2026-12-08 20:07–20:09（UTC+8）。测试分支为 `kv_trans`，提交为 `9333c225e8e51c5e2e8c9ee55171e9cce7574c5c`，标题为 `feat(transport): batch standalone provider G2G migration writes`。测试前以远端 `refs/heads/kv_trans` 核对完整提交号。

## 结论

两个逻辑节点各运行 1 个 Provider 和 2 个 Proxy，共 6 个进程。四个 Proxy 完成本节点 Provider 的基线读写后，A→B 与 B→A 两条临时链路并发建立并同时保持有效。两个 Provider 并发发起 G2G 批量拷贝，每方向 32,761 项，两个目的端逐字节检查均为 0 错误。

关掉 A→B 后，A→B 返回 `SMEM_NOT_CONNECTED (-2014)`，B 的目标区没有被写入。B→A 沿用原链路拷贝，数据正确。重建 A→B 后再次拷贝，B 校验通过。随后关闭 B→A、保留重建的 A→B，B→A 同样返回 `-2014`，A 的目标区保持原样。单条 Provider 临时链只授予一个方向的拷贝能力。双向拷贝需要分别建立两条链。

## 环境与拓扑

| 项目 | 实测配置 |
| --- | --- |
| 主机 | `server-191`（`141.61.133.129`），aarch64，Ascend950PR，驱动及 `npu-smi` 为 `26.3.0.b060` |
| 测试容器 | `sxy-a5-kv-bidi-9333c225-129-topology`，宿主网络，宿主驱动和固件只读挂载 |
| vLLM Ascend 镜像 | 该主机缓存中较新的 A5 镜像 `nightly-ci-main-a5-openeuler-cann9.3.0_20261203200000-20261207-r246` |
| 镜像 ID | `sha256:8ef3ed64eede4930c5c6ac47c298551278aa97030aba537f2c701dc2de675f12` |
| 工具链 | openEuler 24.03 LTS-SP4，CANN 9.3.0.P253，GCC 12.3.1，CMake 4.5.1，Python 3.12.13 |
| SDK 与数据面 | MemFabric Hybrid 1.5.0，RELEASE/NPU/Python ON，A5 AICPU 算子已安装。Provider 使用 `HOST_SHM` 和 `DEVICE_URMA`，64 MiB DRAM 池，设备传输日志显示 `UBC_CTP` |

| 节点 | Provider | Proxy 1 | Proxy 2 | 节点身份及配置存储入口 |
| --- | --- | --- | --- | --- |
| A | rank 0，物理 NPU 2 | rank 2，物理 NPU 4 | rank 3，物理 NPU 5 | IPv4 回环 `127.0.0.1`，`tcp://127.0.0.1:48742` |
| B | rank 1，物理 NPU 3 | rank 4，物理 NPU 6 | rank 5，物理 NPU 7 | IPv6 回环 `::1`，`tcp://[::1]:48746` |

两个逻辑节点共用一台物理机。B 的 IPv6 回环转发让它接入同一个 TCP 配置存储，保留独立节点身份。节点 A 和 B 的共享内存标识后缀分别为 `9e4424324790fc25` 和 `bdaacd7fe0b2c0e5`。rank 2、3 将 A 识别为本地、B 识别为远端，rank 4、5 的识别相反。转发只用于配置存储，Provider 迁移走实际设备 URMA。本轮使用该镜像中的 C++ SDK 探针，覆盖单物理机上两个逻辑节点的 MemFabric 数据面。独立物理节点互联和 vLLM 推理端到端尚未覆盖。

建容器前于 20:07:58、探针启动前于 20:08:04 两次核对 `npu-smi info`，物理 NPU 2–7 均无运行进程。这六张卡显示电压传感器读数告警，设备初始化和传输均成功。卡 0 为 Critical、卡 1 有 UB 链路告警，两张均未分配给探针。每个进程仅可见 1 张逻辑卡，且 ACL 查询返回的物理卡号与分配一致。六个进程退出、测试容器停止后再次查询，所有卡均无运行进程。

## 构建与部署

1. 从默认 TLS 校验下确认的远端引用准备 Git bundle。测试主机直连 GitCode 超时，由 bundle 导入相同提交。19:53:59 先执行 `git switch -c kv_trans --track origin/kv_trans`，核对分支和 SHA 后才开始构建。
2. 执行 `MF_BUILD_JOBS=12 bash script/build_and_pack_run.sh`。使用默认 RELEASE、NPU、Python ON。产物为 `output/memfabric_hybrid-1.5.0_linux_aarch64.run`，大小 10,927,546 字节，SHA-256 为 `af3a2967b5d03a223343757ed2f1e2cff4c723b438b57b5a3cb0c5fc1aba3444`。
3. 19:55:12 执行 `bash output/memfabric_hybrid-1.5.0_linux_aarch64.run`，将 SDK 安装到 `/mnt/share/sxy/a5-standalone-kv-bidi-20261208/sdk`，核对安装目录的 `version.info`。
4. 执行 `mfcli kernel install --soc-version A5` 和 `mfcli kernel info`。最终测试容器挂载同一份已验明的 SDK，在容器私有 CANN overlay 中重新安装 A5 算子，20:07:12 确认 `state: installed`。`ldd` 确认探针加载本轮 SDK 的 `libmf_smem.so`、`libmf_hybm_core.so` 和镜像 CANN 的 `libascendcl.so`。Python venv 未安装 torch/torch_npu，AccOffload 跳过，本轮 C++ SMEM 设备拷贝不调用它。
5. 20:08:09 启动探针。6 个进程均完成初始化、创建与 join 后，再做 Proxy 基线和 Provider 临时链验证。测试用宿主机文件位于 `/mnt/share/sxy/a5-standalone-kv-bidi-20261208`。

## 四个 Proxy 的基线读写

每个 Proxy 在临时链建立前向本节点 Provider 写入一份 64 KiB 数据，再读回逐字节校验。调用方向分别为 `SMEMB_COPY_H2GH` 和 `SMEMB_COPY_GH2H`。Provider 另从本地池中的相应区间读取并逐字节核对。两端 FNV-1a 64 位摘要一致。

| Proxy → Provider | 写返回 / 读返回 | Proxy 不匹配字节 / Provider 不匹配字节 | 两端摘要 |
| --- | --- | --- | --- |
| rank 2 → rank 0 | 0 / 0 | 0 / 0 | `99ee8817ec09cc9d` |
| rank 3 → rank 0 | 0 / 0 | 0 / 0 | `32226c786c4cc3ee` |
| rank 4 → rank 1 | 0 / 0 | 0 / 0 | `548a60e8d0ad64ca` |
| rank 5 → rank 1 | 0 / 0 | 0 / 0 | `510982f9b524383e` |

## 方向互相独立的并发建链与批量拷贝

rank 0 的两个线程等待同一个 `CLOCK_MONOTONIC` 启动时刻后，从同一个配置存储句柄分别发起 `smem_config_store_create_link(0, 1, …)` 和 `smem_config_store_create_link(1, 0, …)`。两次调用的入口差为 11.970 µs，重叠 561.352 ms。两个调用均返回 0，分别得到 A→B 的 ID 3 和 B→A 的 ID 1。两条链在首批迁移前均已建成。

让两个 Provider 以相同的单调时钟期限各发起一次 `smem_bm_copy_batch`（`SMEMB_COPY_G2G`）。两次调用的入口差为 7.830 µs，重叠 781.487 ms。A→B 调用耗时 782.418 ms，B→A 为 781.487 ms。这些时间来自同机 host API 的进入及返回点，用于证明调用并发。

每方向 32,761 个描述符，按 512 B 步距放置，长度以 128/256/384/512 B 循环，共拷贝 10,483,328 B。源区和目标区起始偏移各为 1 MiB 和 24 MiB。每次测试先用 `0xa5` 初始化目标区，再由目的 Provider 核对整个 16,773,632 B，包括应写入的载荷和应保持的槽内尾部。两个方向使用不同数据模式，关链后的成功拷贝与重建后的拷贝再次生成数据。32,761 项覆盖源码中分片逻辑的 4 个完整 8,190 项分片和 1 项尾片。 [迁移批处理实现](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L471) [HCOMM 描述符上限](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/under_api/vendor/ascend/dl_hcomm_api.h#L48)

| 阶段 | 迁移方向或操作 | 返回码 | 目的区不匹配字节 | 目的区摘要及状态 |
| --- | --- | --- | --- | --- |
| 双链并发拷贝 | A→B，ID 3 | 0 | 0 | `4c61e8c1c7797be8` |
| 双链并发拷贝 | B→A，ID 1 | 0 | 0 | `b178597e3699f794` |
| 仅关闭 A→B | 关 ID 3，再发起 A→B | 关链 0，拷贝 -2014 | 0 | `726d487114a21d25`，B 全区仍为 `0xa5` |
| 验证反向保留 | B→A，沿用原 ID 1 | 0 | 0 | `2cfa236e61f9485b`，A 收到新数据 |
| 重建 A→B | 新 ID 9，原反向 ID 1 仍在 | 建链 0，拷贝 0 | 0 | `6437ffac018417fb`，B 收到新数据 |
| 仅关闭 B→A | 关 ID 1，保留 ID 9，再发起 B→A | 关链 0，拷贝 -2014 | 0 | `726d487114a21d25`，A 全区仍为 `0xa5` |
| 清理 | 关闭 ID 9 | 0 | — | rank 0–5 全部退出码 0，`EXPERIMENT_STATUS 0` |

## 源码分析与故障定位

- **为什么单条链只支持单方向。** TCP 配置存储 `CreateLink` 用有序的 `(srcRank, dstRank)` 去重，为每条迁移分配独立 ID，随后向目的端发 `ARM`、向源端发 `CONNECT`。`CloseLink` 按该 ID 向对应源和目的端下发 `CLOSE_SOURCE` 与 `CLOSE_TARGET`。因此同一对 Provider 有两条独立的发起能力，关闭一个 ID 不会回收反向的 ID。 [建链与关链实现](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2188)
- **关链后为何返回 -2014。** Provider 的 `CopyMigration` 检查本端发起迁移所需的 `migrationClient_`。关掉对应方向后，复测命中 `URMA migration source has no active link, rank=0 count=32761`，返回 `BM_NOT_CONNECTED`，由 SMEM 批量接口映射为 `SMEM_NOT_CONNECTED`。另一方向继续正常传输，并且重建得到新 ID 后正向恢复。最终复测在这些路径上没有发现代码缺陷。 [Provider 迁移检查](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L406) [SMEM 批量返回值映射](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L565) [公共返回码定义](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/include/host/smem.h#L49)
- **复测准备阶段的设备初始化问题。** 独立网络命名空间里枚举到 0 个 URMA endpoint，宿主网络能枚举 26 个。故障日志先出现 `dms_get_ub_dev_info ret=14 num=0`，再出现 CANN `507033` 和 ACL 默认上下文创建失败，流程停在设备和 Provider DRAM 初始化。新容器使用宿主网络后设备初始化恢复。
- **同机节点身份冲突。** 两个 Provider 最初选择同一个回环身份，推导出相同的共享内存标识，`flock` 报错 `errno=11`。B 改用独立 IPv6 回环入口后获得不同的共享内存标识，四个 Proxy 均按预期识别本地和远端 Provider。另一次六进程启动时，早先自建测试容器仍在运行且设备映射重叠，ACL 报 `507899`、可见卡数量为 0。停止该自建容器后，最终测试容器六个进程均通过物理卡号核对。这些错误均发生在临时建链前。

最终日志位于 `/mnt/share/sxy/a5-standalone-kv-bidi-20261208/logs/run129-bidi-two-nodes-four-proxies-exclusive-console.log`。同名前缀的 `npu-pre-start.log`、`npu-pre-probe.log` 和 `npu-after.log` 记录了卡占用核对。
