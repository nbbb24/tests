# A5 standalone KV transfer 实测报告

复测日期为 2026-12-08，时间均为北京时间（UTC+8）。

## 最新远端提交复测（`9333c225`）

2026-12-08 复测前后，远端 `kv_trans` 均指向 `9333c225e8e51c5e2e8c9ee55171e9cce7574c5c`，提交标题为 `feat(transport): batch standalone provider G2G migration writes`。**原有单条 G2G 关链、重连和反向行为复测通过，新增批量 G2G 路径通过 3 项和跨分批上限的 8191 项数据校验。** 两个 API 在没有对应方向的链时均返回 `SMEM_NOT_CONNECTED (-2014)`，接收端哨兵数据保持原值。[本轮实测提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c)

### 构建与实测环境

沿用下文的 Ascend950DT 单机双网络命名空间拓扑、vLLM Ascend A5 容器及 rank 0/A、rank 1/B、rank 2/Proxy 的卡绑定。19:34:19 启动容器前、19:36:14 编译探针前、19:36:17 放行实测前，宿主机 `npu-smi info` 均显示 NPU 0、1、2 健康且没有运行进程。NPU 4 为 `Critical`，本轮使用的设备为 NPU 0、1、2。

| 时间 | 操作 |
| --- | --- |
| 19:34:20 | `kv_trans` 已快进到远端 SHA。在容器内核对分支和完整 SHA 后，以 `MF_BUILD_JOBS=8` 执行 `bash script/build_and_pack_run.sh`。 |
| 19:35:23 | RELEASE/aarch64/NPU 构建打包完成，`BUILD_PYTHON=ON`、`BUILD_TEST=OFF`。安装包大小 10,927,546 字节，SHA-256 为 `c1447cea0c0c483568f47fae1e49406cc27add076a8fffa991e3f7c2fd708079`。 |
| 19:35:25 | 执行 `bash output/memfabric_hybrid-1.5.0_linux_aarch64.run --install --install-path="$p/sdk-9333c225"`（`p` 为实验目录）。安装后 `version.info` 匹配实测 SHA。 |
| 19:35:27–19:35:34 | 执行 `mfcli kernel install --soc-version A5`，再执行 `mfcli kernel info`。确认 A5 HYBM AICPU 包、加载配置、版本文件和 Copy Extend。运行时使用相同的私有 CANN overlay。 |
| 19:36:17 | `ldd` 确认 SMEM 和 HYBM 均加载自新 SDK，最后一次空闲检查通过后才放行探针。 |

### 返回码与数据结果

单条用例沿用前一轮的 65,536 字节校验方式。新增批量用例使用 `smem_bm_copy_batch(bm, &args, SMEMB_COPY_G2G, 0)`。源和目标分别从各自 Provider DRAM 池的 1 MiB 和 8 MiB 偏移起步，每项独占一个 512 字节槽，传输长度按 128、256、384、512 字节循环。目标在发送前整片填为 `0xA5`。每个数据字节的预期值为 `(19*entry+23*offset+(offset>>5)+31*sourceRank+43)%251`，接收端逐字节校验数据和每项未写入的槽尾。下表批量 FNV-1a 64 位值覆盖整个目标槽区间。

| 时间 | 操作 | 返回值及接收端证据 |
| --- | --- | --- |
| 19:36:25.118–19:36:27.688 | Proxy 写 A、读回并由 A 独立检查。建立 A→B 链 `1`，首次单条拷贝并关链 | 写、读、迁移、关链均返回 0。接收端 0 差异，FNV-1a 为 `8fd32149804bc567`。 |
| 19:36:27.991–19:36:28.597 | A→B 关链后在同一进程内发起单条和 3 项批量 | 两个调用均返回 `-2014`。B 的单条目标 65,536 字节、批量目标 1536 字节全部仍为 `0xA5`。 |
| 19:36:29.656–19:36:31.021 | 重建 A→B 链 `6`，连续发起单条、3 项批量及 8191 项批量 | 三次拷贝均返回 0。单条 FNV-1a 为 `0759cb18ef02ee02`。3 项写入 768 字节，FNV-1a 为 `a77b8d95e1f25737`。8191 项写入 2,620,928 字节，覆盖检查 4,193,792 字节，FNV-1a 为 `b5ab522ff4c25b8d`。三次均为 0 差异。 |
| 19:36:31.324–19:36:31.933 | 仅 A→B 链 `6` 存在时，从 B 发起 B→A 单条和 3 项批量 | 两次均返回 `-2014`。A 的单条和批量目标保持全量哨兵。 |
| 19:36:32.539–19:36:34.812 | 关闭链 `6`，单独建立 B→A 链 `11`。由 B 发起单条和 3 项批量后关链 | 建链、两次拷贝和关链均返回 0。A 校验均为 0 差异。单条 FNV-1a 为 `195085dcffa3192f`，3 项批量为 `30fc2fa33bf58042`。 |

新版 `SmemBmEntry::DataCopy` 将单条迁移包装为一项描述符，`DataCopyBatch` 直接传入描述符数组，两者进入 `CopyProviderMigration`。`WriteMigration` 先解析目标并确认链路可用，再按 `HCOMM_BATCH_TRANSFER_MAX_DESC_NUM=8190` 切分并同步，所以 8191 项用例覆盖 8190＋1 的边界。切分大小依据源码核对，数据结果由 B 的本地逐字节校验确认。[SMEM 派发](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L533) · [URMA 提交和同步](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L471) · [描述符上限](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/under_api/vendor/ascend/dl_hcomm_api.h#L48)

方向规则与前一提交一致。19:36:27.840312 和 19:36:28.294857，A 在关链后分别以 `count=1`、`count=3` 命中 `CopyMigration` 的 `URMA migration source has no active link`。19:36:31.173564 和 19:36:31.629780，B 在只有 A→B 链时命中同一个分支。源 Provider 缺少对应的出站迁移客户端，SMEM 将 `BM_NOT_CONNECTED` 映射为 `-2014`。这四条日志和目标未发生写入的结果符合当前实现。[源端链路检查](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L406)

### 退出、日志和覆盖范围

19:36:59，三个 rank 均已以 0 退出，实验总退出码为 0。测试容器已停止。19:37:09 宿主机复查时，NPU 0、1、2 均为 `OK`，无运行进程。

远端实验目录为 `/home/sxy/a5-kv-transfer-a99428c9-container`。构建、安装和探针链接记录分别为 `logs/build-9333c225.log`、`logs/deploy-9333c225.log`、`logs/probe-link-run-9333c225.log`。完整控制台为 `logs/run-9333c225-console.log`，三端日志为 `logs/run-9333c225/rank0.log`、`rank1.log`、`rank2.log`。启动及释放记录见 `logs/npu-before-build-9333c225.log`、`logs/npu-before-probe-run-9333c225.log`、`logs/npu-pre-run-9333c225.log` 和 `logs/npu-post-run-9333c225.log`。探针源码为 `probe-9333c225.cc`，启动和调度脚本为 `run-probe-9333c225.sh` 和 `run-probe-9333c225.py`。

本轮覆盖单台 A5 主机上的独立 Provider 进程，以及按顺序建立的两条方向链。未测两条链同时建立时的并发传输、跨物理机、批内中途失败、性能或全量 UT。

## 首次修复复测（`f0c247b1`）

首次修复复测和下文同版本补测使用 GitCode `nbbb24/memfabric_hybrid` 的 `kv_trans` 提交 `f0c247b10436275112dbc67243c4dd5e2d841204`（`fix(transport): route standalone provider G2G over migration links`）。[首次修复实测提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/f0c247b10436275112dbc67243c4dd5e2d841204)

**A5 standalone Provider 间临时 URMA 链路上的 G2G 拷贝通过。** Proxy 向 A 写入并读回一组 64 KiB 数据，随后 A→B 建立临时链路，A 发起同步 G2G 拷贝。关链前，B 从本地 DRAM 独立读出目标，65,536 字节全部匹配，FNV-1a 64 位校验值为 `8fd32149804bc567`。三个 rank 正常退出，实验总退出码为 0。

**同版本补测**。关链后立即发起的 A→B 返回 `SMEM_NOT_CONNECTED (-2014)`，B 目标块保持全量哨兵。A→B 重新建链后完整写入一组新数据。临时迁移链按源、目标方向建立，B 在仅有 A→B 链时发起的反向拷贝也返回 `-2014`。单独建立 B→A 链后，B→A 写入成功，A 逐字节校验通过。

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

## 补测：关链后拷贝、重连与反向拷贝

19:00:49 启动容器前检查宿主机设备，19:00:53 放行探针前用 `npu-smi info` 复查。两次均确认 NPU 0、1、2 为 `OK` 且无运行进程。本轮沿用前文拓扑及完成构建、安装和 A5 算子部署的 `f0c247b1` SDK。测试前读取 `version.info`，执行 `mfcli kernel info`，并通过 `ldd` 确认探针加载同一 SDK 的 SMEM 与 HYBM 库。远端分支与安装包的提交一致。

每次拷贝均为同步 `smem_bm_copy(bm, &args, SMEMB_COPY_G2G, 0)`，长度 65,536 字节。首次 A→B 使用 Proxy 写入 A slot 0 的基线数据。断链与重连使用相同的源和目标，源为 A slot 1（`0x100000000010000`），目标为 B slot 8（`0x100000004080000`）。两次 B→A 尝试共用 B slot 2（`0x100000004020000`）与 A slot 8（`0x100000000080000`）。新负载字节 `i` 取 `(17*i+3*(i>>8)+59+29*k)%251`，重连时 `k=1`，反向拷贝时 `k=2`。探针在各自源端校验写入的数据，在接收端通过本进程的本地映射比较每个字节。

| 时间 | 操作和方向 | 返回值及接收端证据 |
| --- | --- | --- |
| 19:01:03.447–19:01:04.354 | A→B 链 `1` 上完成首次拷贝，然后关闭该链 | 拷贝、关链均返回 0，B 逐字节校验 0 差异，FNV-1a 64 位为 `8fd32149804bc567` |
| 19:01:04.354–19:01:04.808 | B 重新填充目标；A 在关链返回后发起拷贝 | `SMEM_NOT_CONNECTED (-2014)`；B 的 65,536 字节均为 `0xA5`，校验值前后均为 `fc760f1799472325` |
| 19:01:04.808–19:01:06.321 | config store 再次用 `create_link(store, 0, 1, 30000, &link)` 建链，A 用与断链测试相同的地址重试 | 新链 `6`，建链与拷贝均返回 0；B 逐字节校验 0 差异，FNV-1a 64 位为 `0759cb18ef02ee02` |
| 19:01:06.321–19:01:06.777 | 链 `6` 仍开着；A 预填目标后由 B 发起 B→A 拷贝 | `SMEM_NOT_CONNECTED (-2014)`；A 的目标仍全部为 `0xA5`，前后校验值均为 `fc760f1799472325` |
| 19:01:06.777–19:01:09.351 | 关闭链 `6`，以 `create_link(store, 1, 0, 30000, &link)` 新建 B→A。B 使用同一组地址重试，A 校验后关闭反向链 | 新链 `11`，两次关链、反向建链及拷贝均返回 0；A 逐字节校验 0 差异，FNV-1a 64 位为 `195085dcffa3192f` |

双端日志解释了两个 `-2014`。A→B 链 `1` 在两端调用 `HcommChannelDestroy` 后，A 的 `CopyMigration` 于 19:01:04.505624 记录 `URMA migration source has no active link, rank=0`。链 `6` 就绪时，B 的反向调用于 19:01:06.473884 记录同样的错误，`rank=1`。配置存储在 `dstRank` 上执行 `ARM`，在 `srcRank` 上执行 `CONNECT`；后者创建发起写入所用的 `migrationClient_`。因此 A→B 只给 A 配置出站写入路径。最后一条出站链关闭时，源端回收客户端；源端缺少客户端时，`CopyMigration` 返回 `BM_NOT_CONNECTED`，由 `SmemBmEntry::DataCopy` 映射为公开的 `SMEM_NOT_CONNECTED`。两种拒绝均符合当前实现，两个接收端的哨兵校验也确认失败调用没有改写目标。[控制命令和关链顺序](https://gitcode.com/nbbb24/memfabric_hybrid/blob/f0c247b10436275112dbc67243c4dd5e2d841204/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2188) · [源端建链、拷贝和回收](https://gitcode.com/nbbb24/memfabric_hybrid/blob/f0c247b10436275112dbc67243c4dd5e2d841204/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L406) · [公开返回码映射](https://gitcode.com/nbbb24/memfabric_hybrid/blob/f0c247b10436275112dbc67243c4dd5e2d841204/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L533)

三条链均成功关闭，三个 rank 均以 0 退出，19:01:39.848 记录 `EXPERIMENT_STATUS 0`。测试容器停止后，19:01:50 复查 NPU 0、1、2，均为 `OK` 且无运行进程。

本轮新增日志相对于实验目录分别为 `logs/run-f0c247b1-lifecycle-console.log`、`logs/run-f0c247b1-lifecycle/rank{0,1,2}.log`、`logs/probe-link-run-f0c247b1-lifecycle.log`，以及 `logs/npu-{before-container,pre,post}-run-f0c247b1-lifecycle.log`。探针源和运行入口为 `probe-lifecycle.cc`、`run-probe-lifecycle.py` 和 `run-probe-lifecycle.sh`。

## 日志与覆盖范围

在实验目录下，构建、安装与动态库检查记录为 `logs/build-f0c247b1.log`、`logs/deploy-f0c247b1.log`、`logs/probe-link-f0c247b1.log`。实验总日志为 `logs/run-f0c247b1-console.log`，分 rank 日志为 `logs/run-f0c247b1/rank{0,1,2}.log`。对应设备快照为 `logs/npu-pre-run-f0c247b1.log` 与 `logs/npu-post-run-f0c247b1.log`。安装及探针脚本为 `deploy-f0c247b1.sh`、`run-probe-f0c247b1.sh`、`run-probe.py` 和 `probe.cc`。

测试容器已停止。18:50:03 宿主机复查 NPU 0、1、2 均无运行进程。MemFabric 源码工作区保持干净。验证范围为单物理主机、双网络命名空间，同一进程生命周期内按顺序切换迁移链，每次拷贝一个 64 KiB 数据块。双物理机、正反两条链同时打开、并发迁移、vLLM 服务联调、边界输入、吞吐与 UT 均未包含在本次实测中。
