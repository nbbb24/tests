# A5 standalone KV transfer 实测报告

复测日期为 2026-12-08，时间均为北京时间（UTC+8）。GitCode `nbbb24/memfabric_hybrid` 的 `kv_trans` 分支在复测前后均指向 `f0c247b10436275112dbc67243c4dd5e2d841204`（`fix(transport): route standalone provider G2G over migration links`）。[实测提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/f0c247b10436275112dbc67243c4dd5e2d841204)

## 结果

**A5 standalone Provider 间临时 URMA 链路上的 G2G 拷贝通过。** Proxy 向 A 写入并读回一组 64 KiB 数据，随后 A→B 建立临时链路，A 发起同步 G2G 拷贝。关链前，B 从本地 DRAM 独立读出目标，65,536 字节全部匹配，FNV-1a 64 位校验值为 `8fd32149804bc567`。三个 rank 正常退出，实验总退出码为 0。

| 验证项 | 上一提交 `a99428c9` | 本轮 `f0c247b1` |
| --- | --- | --- |
| Proxy 写 A、读回，A 本地独立检查 | 写、读返回 0，逐字节一致 | 写、读返回 0，逐字节一致 |
| 创建 A→B 临时链路 | 返回 0，`link=1` | 返回 0，`link=1`，A、B 均记录临时 channel |
| A 发起 `SMEMB_COPY_G2G` | `SMEM_GVA_NOT_FOUND (-2017)` | 返回 0 |
| B 在关链前验证目标 | 65,536 字节均为预填值，65,275 字节不匹配 | 0 字节不匹配，校验值与 A 相同 |
| 关闭临时链路并退出 | 关链和三个 rank 退出成功 | 关链和三个 rank 退出成功，实验总退出码为 0 |

## 环境、设备与构建

- 同一台 aarch64 主机，8 张 Ascend950DT，宿主机驱动与 `npu-smi` 为 `26.3.0.b070`。复用前一轮专门创建的测试容器 `sxy-a5-kv-a99428c9-ummu`（`118b768d671e`），以便比较同一镜像、硬件和拓扑下的结果。镜像为 vLLM Ascend A5 nightly `nightly-ci-main-a5-openeuler-cann9.3.0_20261203200000-20261205-r228`，ID 为 `sha256:25cdfc19e13a8e3e7c7cbf9138fca0a005dbd93b2b7ef1149ceff8f9e85a4ff0`。容器内为 openEuler 24.03 LTS-SP4、CANN 9.3.0.P253、GCC 12.3.1、CMake 4.5.1、Python 3.12.13。
- 容器根文件系统只读，驱动、固件只读挂载。计算设备只映射 0、1、2 号，以及 A5 所需管理和传输设备，包含前一轮为启动修复确认必需的 UMMU 设备映射。18:48:44 在启动探针前用宿主机 `npu-smi info` 再次确认三张卡均为 `OK` 且无运行进程。NPU 4 显示 `Critical`，未使用。
- 构建、安装、私有 CANN overlay、临时文件和实验日志均位于 `/home/sxy/a5-kv-transfer-a99428c9-container`。本轮为安装和测试建立独立的 CANN overlay 写层，安装、运行探针时使用同一写层。

| 时间 | 实际执行与验证 |
| --- | --- |
| 18:47:01 | 先切换 `kv_trans` 并快进至远端提交，然后在容器内核对分支和完整 SHA，再执行 `bash script/build_and_pack_run.sh`。环境变量 `MF_BUILD_JOBS=8`。 |
| 18:48:04 | 构建和打包完成。CMake/Ninja，`RELEASE`，`XPU_TYPE=NPU`，`BUILD_PYTHON=ON`，`BUILD_OPEN_ABI=OFF`，`BUILD_TEST=OFF`。 |
| 18:48:21 | 执行 `bash output/memfabric_hybrid-1.5.0_linux_aarch64.run --install --install-path="$p/sdk-f0c247b1"`，其中 `p` 为上述实验目录。SDK 与 Python wheel 安装成功，`version.info` 的 `CommitId` 匹配本轮完整 SHA。 |
| 18:48:22–18:48:29 | 安装完成后执行 `mfcli kernel install --soc-version A5` 和 `mfcli kernel info`。确认 HYBM AICPU 包 `cann-hybm-compat.tar.gz`、算子 JSON、版本文件和 `ascend_package_load.ini` 均存在。Copy Extend 已安装。私有 venv 缺少 torch/torch_npu，AccOffload 跳过，本轮使用 C BM API 探针。 |
| 18:48:29 后 | 用同一份 `probe.cc` 重新链接；`ldd` 确认 `libmf_smem.so` 和 `libmf_hybm_core.so` 均来自 `sdk-f0c247b1`。 |
| 18:48:44–18:48:45 | 空闲卡检查通过后才放行探针，开始基线和迁移实验。 |

安装包 `memfabric_hybrid-1.5.0_linux_aarch64.run` 为 10,917,306 字节，SHA-256 为 `9d4f93a0858483788bee73c013f1245e0aabb5182d0f9774d9fabf5ab6cc288e`。

## 拓扑、数据与操作

在一台物理主机上用两套私有网络命名空间及一对 veth 模拟 A、B。A 同时运行 TCP config store。所有 rank 使用 `tcp://192.0.2.1:18742`，固定 rank，world size 为 3，动态加入，`HOST_SHM | DEVICE_URMA`，56 位 GVA，`TEST_MF_TRANSPORT_FULL_MESH=1`，无本地 HBM 池。每个进程单独设置 `ASCEND_RT_VISIBLE_DEVICES`，探针确认可见设备数为 1 且逻辑卡映射正确。

| Rank | 角色 | 物理 NPU | 控制地址 | 本地 DRAM |
| --- | --- | --- | --- | --- |
| 0 | Provider A、TCP config store owner | 0 | `192.0.2.1:18743` | 64 MiB |
| 1 | Provider B | 1 | `192.0.2.2:18743` | 64 MiB |
| 2 | Proxy | 2 | `192.0.2.1:18744` | 0 |

源块共 65,536 字节，字节 `i` 为 `(17*i+3*(i>>8)+59)%251`。A 的源 GVA 为 `0x100000000000000`（slot 0）。B 池基址为 `0x100000004000000`，目标为 `0x100000004080000`（slot 8，偏移 `0x80000`）。B 通过自己的本地映射预填及读取目标；源数据中本来就有 261 个 `0xA5`，因此从全哨兵页变为有效载荷后，哨兵计数为 261。

| 操作 | 源码入口或检查方法 | 证据 |
| --- | --- | --- |
| 18:49:06.126 开始基线 | Proxy 用 `SMEMB_COPY_H2GH` 写 A，再用 `SMEMB_COPY_GH2H` 读回同一组数据 | `write=0 read=0 mismatches=0`，A 本地读出也为 0 差异，校验均为 `8fd32149804bc567` |
| 18:49:06.429 预填 B | B 从本地映射填充整个目标块 | 全部 65,536 字节为 `0xA5`，校验 `fc760f1799472325` |
| 18:49:06.580 发起临时建链 | `smem_config_store_create_link(store, 0, 1, 30000, &link)` | A、B 分别于 18:49:07.618522 和 18:49:07.618302 确认链路建立，`rc=0 link=1` |
| 18:49:07.637 发起迁移 | A 调用 `smem_bm_copy(bm, &args, SMEMB_COPY_G2G, 0)` | 18:49:07.789 探针记录 `rc=0` |
| 18:49:07.789 校验 B | B 本地逐字节比较，校验发生在关链前 | 18:49:07.940 记录 `mismatches=0 sentinel_bytes=261 fnv64=8fd32149804bc567` |
| 18:49:07.940 发起关链 | `smem_config_store_close_link(store, link, 30000)` | 18:49:07.942 前后 A、B 均执行对应的 `HcommChannelDestroy`，18:49:08.394 探针记录 `rc=0` |
| 18:49:36.602 完成 | 三个 rank 执行 `smem_bm_leave` 并退出 | 所有 leave 和进程退出码均为 0，`EXPERIMENT_STATUS 0` |

临时发起方复用 `UrmaProxyTransportManager`，所以 URMA 日志将 A 写成 `proxyRank=0`。真实基线 Proxy 是 rank 2，临时链路的两端是 rank 0 和 rank 1。

## 上一版故障与本轮修复

上一提交 `a99428c9` 中，A 的源 GVA 已登记在本进程的 `HybmVaManager`，临时客户端也成功导入了 B 的 URMA 内存描述。两份记录服务于不同路径。通用 `hybm_data_copy` 从 A 的 `HybmVaManager` 查询 B 的目标 GVA。目标区间只存在于临时连接的 URMA 导入记录中，通用入口因此在派发前返回 `-2017`。A5 standalone Provider 同时会跳过普通 `dataOperator_` 的创建，所以单独补地址登记也无法让旧拷贝路径走到临时客户端。[历史故障的完整证据](https://github.com/nbbb24/tests/blob/7abc4052b48bab06f36c87c59992f187bc1be3e4/2026-12-08/a5-standalone-kv-transfer.md#失败定位)

这次提交补齐了从拷贝 API 到临时链路的路径：

1. `SmemBmEntry::DataCopy` 对支持迁移的 Provider 的显式 `SMEMB_COPY_G2G` 和 `flags=0` 调用 `HybmCopyProviderMigration`，进入 `MemEntityDefault::CopyProviderMigration`。该调用使用 Provider 迁移入口，避开旧路径所依赖的通用地址表和普通算子。[SMEM 派发](https://gitcode.com/nbbb24/memfabric_hybrid/blob/f0c247b10436275112dbc67243c4dd5e2d841204/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L533) · [HYBM 迁移入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/f0c247b10436275112dbc67243c4dd5e2d841204/src/hybm/csrc/entity/hybm_entity_default.cpp#L590)
2. `UrmaProviderControlServer::ConnectMigrationPeer` 将 A 池已映射的 DRAM 注册给临时客户端。`CopyMigration` 校验源区间，并把 A 的源 GVA 按池内偏移转换成本地地址。[本地池注册和转换](https://gitcode.com/nbbb24/memfabric_hybrid/blob/f0c247b10436275112dbc67243c4dd5e2d841204/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L406)
3. `UrmaProxyTransportManager::WriteMigration` 用建链时收到的对端池 GVA 基址和大小选出已就绪的目标链路，检查完整目标范围，再调用 `WriteRemote` 同步等待完成。B 的本地数据校验验证了这条路径的实际写入结果。[目标选路和写入](https://gitcode.com/nbbb24/memfabric_hybrid/blob/f0c247b10436275112dbc67243c4dd5e2d841204/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L468) · [C API 约定](https://gitcode.com/nbbb24/memfabric_hybrid/blob/f0c247b10436275112dbc67243c4dd5e2d841204/docs/zh/wiki/user_guide/api/bm_c_api.md#L426)

复测日志仍有两端的 `provider does not create a data operator.`，同时 G2G 与数据校验已经通过。这与新增的迁移专用派发路径一致。

## 本轮留存与覆盖范围

在实验目录下，构建、安装与动态库检查记录为 `logs/build-f0c247b1.log`、`logs/deploy-f0c247b1.log`、`logs/probe-link-f0c247b1.log`。实验总日志为 `logs/run-f0c247b1-console.log`，分 rank 日志为 `logs/run-f0c247b1/rank{0,1,2}.log`。对应设备快照为 `logs/npu-pre-run-f0c247b1.log` 与 `logs/npu-post-run-f0c247b1.log`。安装及探针脚本为 `deploy-f0c247b1.sh`、`run-probe-f0c247b1.sh`、`run-probe.py` 和 `probe.cc`。

测试容器已停止。18:50:03 宿主机复查 NPU 0、1、2 均无运行进程。MemFabric 源码工作区保持干净。本轮验证范围是单物理主机、双网络命名空间、单向迁移和一个 64 KiB 数据块。没有执行双物理机、vLLM 服务联调、边界输入、并发迁移、吞吐测试或 UT。
