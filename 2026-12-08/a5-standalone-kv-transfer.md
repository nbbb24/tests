# A5 standalone KV transfer 实测报告

实验日期为 2026-12-08，时间均为北京时间（UTC+8）。验证分支为 `kv_trans`，提交为 `a99428c91807592483153381b5b23d1c88b3dde1`（`fix(transport): admit A5 providers and isolate migration cleanup`）。[GitCode 提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/a99428c91807592483153381b5b23d1c88b3dde1?ref=kv_trans)

## 结论

**基线拷贝通过，provider 间临时建链和关链通过，链路存续期间的 KV 数据拷贝失败。** Proxy 向 provider A 写入并读回同一组 64 KiB 数据，proxy 读回与 A 本地读出均逐字节匹配。随后 A→B 临时 URMA 链路建立成功，两端均记录了 rank 0 与 rank 1 的连接。A 在链路存续期间调用 `smem_bm_copy(..., SMEMB_COPY_G2G, 0)`，返回 `SMEM_GVA_NOT_FOUND (-2017)`。B 的目标 65,536 字节全部仍为预填的 `0xA5`。本次端到端结果为失败。

| 阶段 | 实测结果 | 判定 |
| --- | --- | --- |
| Proxy → A 写入，A → proxy 读回，A 本地独立检查 | `H2GH=0`，`GH2H=0`，两处均为 0 字节不匹配 | 通过 |
| A → B 临时建链 | `create_link=0`，`link=1`，两端均记录 Hcomm channel 建立 | 通过 |
| 链路存续期间 A → B 拷贝 | `G2G=-2017`，B 仍有 65,536 字节为 `0xA5`，与预期数据 65,275 字节不匹配 | 失败 |
| 关闭临时链路并退出 | `close_link=0`，A、B 均销毁临时 channel，三个 rank 的 `leave` 与进程退出码均为 0 | 通过 |

## 环境与构建安装

- 单台 aarch64 主机，8 张 Ascend950DT。宿主机驱动和 `npu-smi` 为 `26.3.0.b070`。
- 新建容器使用已缓存的 vLLM Ascend A5 nightly，标签为 `nightly-ci-main-a5-openeuler-cann9.3.0_20261203200000-20261205-r228`，镜像创建于 2026-12-05。镜像 ID 为 `sha256:25cdfc19e13a8e3e7c7cbf9138fca0a005dbd93b2b7ef1149ceff8f9e85a4ff0`。容器内为 openEuler 24.03 LTS-SP4、CANN `9.3.0.P253`、GCC 12.3.1、CMake 4.5.1、Python 3.12.13。
- 正式实验容器为 `sxy-a5-kv-a99428c9-ummu`（`118b768d671e`）。只映射 NPU 0、1、2 的计算设备，以及 A5 必需的管理与传输设备。17:37:44 宿主机 `npu-smi info` 确认三张卡为 `OK` 且无运行进程后，才启动探针。NPU 4 显示 `Critical`，全程未映射或使用。
- 容器根文件系统只读，驱动和固件只读挂载，私有 CANN overlay、SDK、venv、探针、日志及临时文件都放在 `/home/sxy/a5-kv-transfer-a99428c9-container`。CANN overlay 在容器的私有 mount namespace 内生效。两个模拟节点使用容器内私有网络命名空间和一对 veth，卡和 CANN 安装均未借用其他容器。

正式容器的命令按以下顺序执行。安装和运行探针时均挂入同一个私有 CANN overlay 的写层。

```bash
p=/home/sxy/a5-kv-transfer-a99428c9-container
cd "$p/src"
git switch kv_trans
git rev-parse HEAD
source /usr/local/Ascend/ascend-toolkit/set_env.sh
export MF_BUILD_JOBS=12
bash script/build_and_pack_run.sh

# 在私有 CANN mount namespace 中安装及配置算子
source "$p/venv-ummu/bin/activate"
bash output/memfabric_hybrid-1.5.0_linux_aarch64.run   --install --install-path="$p/sdk-ummu"
mfcli kernel install --soc-version A5
mfcli kernel info
```

1. **17:36:42–17:37:30**，切换并确认提交后运行构建 wrapper。CMake/Ninja、`RELEASE`、`XPU_TYPE=NPU`、`BUILD_PYTHON=ON`、`BUILD_OPEN_ABI=OFF`、`BUILD_TEST=OFF`。安装包 10,917,306 字节，SHA-256 为 `ec16b3bd8abe6dba9c39c1168e908868cd4d6c9ee60be43bd4877606af671295`。
2. **17:37:33**，执行 `.run`，SDK 和 Python wheel 安装成功。SDK `version.info` 与运行时 HYBM 日志均报告提交 `a99428c91807592483153381b5b23d1c88b3dde1`。
3. **17:37:35–17:37:42**，执行 `mfcli kernel install --soc-version A5`，随后用 `mfcli kernel info` 核对 HYBM AICPU 包、算子 JSON、版本文件及 `ascend_package_load.ini` 条目均存在。Copy Extend 已安装。私有 venv 缺少 torch/torch_npu，AccOffload 跳过。本次 C BM 探针直接调用 SDK。
4. **17:37:44**，空闲卡检查通过后启动三个进程，此后才执行基线、临时建链和迁移拷贝。运行时报告 `UBC_CTP`，三个进程均正常完成 join。

## 拓扑和数据

在一台物理主机上用两个私有网络命名空间模拟 A、B。用 C BM API 模拟 KV 数据读写和迁移。

| Rank | 角色 | NPU | 私有地址 | 本地 DRAM |
| --- | --- | --- | --- | --- |
| 0 | Provider A，TCP config store owner | 0 | `192.0.2.1`，provider 控制端口 `18743` | 64 MiB |
| 1 | Provider B | 1 | `192.0.2.2`，provider 控制端口 `18743` | 64 MiB |
| 2 | Proxy | 2 | `192.0.2.1`，BM 配置端口 `18744` | 0 |

所有 rank 使用 `tcp://192.0.2.1:18742`、固定 rank、world size 3、动态加入、`HOST_SHM | DEVICE_URMA`、56 位 GVA、`TEST_MF_TRANSPORT_FULL_MESH=1`，无本地 HBM 池。每个进程独立设置 `ASCEND_RT_VISIBLE_DEVICES`，进程内逻辑设备为 0。探针在 BM 初始化前确认可见设备数为 1，逻辑设备 0 映射到表中对应的物理卡。

输入块为 65,536 字节，字节 `i` 的值为 `(17*i + 3*(i >> 8) + 59) % 251`。预期 FNV-1a 64 位校验为 `8fd32149804bc567`。A 的源地址为 `0x100000000000000`（slot 0）。B 池起始 GVA 为 `0x100000004000000`，目标地址为 `0x100000004080000`（slot 8，偏移 `0x80000`）。B 进程通过本地映射独立预填并检查目标，预填的 65,536 字节均为 `0xA5`，FNV-1a 为 `fc760f1799472325`。预期数据自身恰有 261 个 `0xA5`，全哨兵页与预期数据的差异因此为 65,275 字节。

## 操作顺序与日志

| 发令时间 | Rank | 操作及记录 |
| --- | --- | --- |
| 17:38:12.302 | 2 | 用 `SMEMB_COPY_H2GH` 将一组输入写到 A，再用 `SMEMB_COPY_GH2H` 将同组数据读回。写、读均返回 0，字节不匹配数 0，FNV-1a 为 `8fd32149804bc567`。 |
| 17:38:12.453 | 0 | 用 `smem_bm_gva_to_va(..., SMEM_MEM_TYPE_LOCAL_HOST, ...)` 获得 A 的本地池地址，独立检查 slot 0。字节不匹配数 0，FNV-1a 与输入相同。 |
| 17:38:12.604 | 1 | 同样用本地池映射预填 B 的 slot 8，确认完整哨兵页。 |
| 17:38:12.755 | 0 | `smem_config_store_create_link(store, 0, 1, 30000, &link)`。B 接纳 A，两端建 channel，返回 0，`link=1`。 |
| 17:38:13.812 | 0 | 对 A 的 slot 0 到 B 的 slot 8 发起 65,536 字节 `SMEMB_COPY_G2G`，失败码 `-2017`。 |
| 17:38:13.963 | 1 | 在关链前由 B 本地读取目标，仍为完整的 `0xA5`，FNV-1a 仍为 `fc760f1799472325`。 |
| 17:38:14.114 | 0 | `smem_config_store_close_link(store, 1, 30000)` 返回 0，A 与 B 均记录销毁对应的 channel。 |

以下为两端日志摘录。临时连接复用 `UrmaProxyTransportManager` 发起连接，因此日志使用 `proxyRank=0` 字段。rank 0 在 BM 角色上仍是 provider A。rank 2 的基线连接在此前已建立。

```text
17:38:13.463960 [rank 1] Prepare HcommChannelCreate peerRank: 0, channelDesc.role: 1
17:38:13.480442 [rank 0] Prepare HcommChannelCreate peerRank: 1, channelDesc.role: 0
17:38:13.677211 [rank 1] URMA provider link established, providerRank=1 proxyRank=0 selectedPhy=1
17:38:13.677446 [rank 0] URMA proxy link established, providerRank=1 proxyRank=0 selectedPhy=1
17:38:13.812480 [rank 0] CheckGlobalCopyRegistrations: Global registration not found: src=0x100000000000000 dest=0x100000004080000 direction=4
17:38:14.115970 [rank 0] HcommChannelDestroy, peerRank: 1
17:38:14.116487 [rank 1] HcommChannelDestroy, peerRank: 0
```

## 失败定位

### 正式实验在迁移拷贝入口失败

1. 临时链路已建立。TCP store 的 `AccStoreServer::CreateLink` 先向 B 执行 `ARM`，再让 A 执行 `CONNECT`，两步成功后才返回非零链路 ID。两端看到本次 rank 对应的 Hcomm channel，和 `link=1` 相互印证。上一版报告中的旧提交 `87eee5963` 在 provider 资格检查处拒绝 ARM。本次提交的 `MemEntityDefault::HandleProviderLink` 用 `UrmaProviderControlServer` 判断 provider 类型，已经走过该检查。[TCP store 建链](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a99428c91807592483153381b5b23d1c88b3dde1/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2188) · [HYBM provider 入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a99428c91807592483153381b5b23d1c88b3dde1/src/hybm/csrc/entity/hybm_entity_default.cpp#L562)
2. **直接失败原因是 A 的 `HybmVaManager` 缺少 B 目标区间的 GVA 登记。** 17:38:11.703565，rank 0 的 `AddVaInfo success` 记录了源 GVA `0x100000000000000`、本地 HVA `0x360000000000` 和大小 `0x4000000`。该源登记在 17:38:31.178913 退出阶段才注销，覆盖了 17:38:13.812480 的拷贝。B 池基址 `0x100000004000000` 有 rank 1 的本地登记，也有 rank 2 的导入登记。rank 0 只记录了临时 URMA 客户端对该区间的 `ImportRemoteMemKeysLocked imported mem`。目标 `0x100000004080000` 正好位于已导入的 64 MiB 池内，偏移为 `0x80000`。URMA 导入把描述保存到连接的 `state.imports`，普通 G2G 在发送前查询的是进程内 `HybmVaManager::allocatedMap_`。校验日志只打印两个地址，结合源登记生命周期和两条导入路径，可以确定触发校验的是目标 GVA。拷贝在 `hybm_data_copy` 返回 `BM_GVA_NOT_FOUND`，SMEM 将其转换为 `SMEM_GVA_NOT_FOUND (-2017)`，因此请求在进入 `MemEntityDefault::CopyData` 前就退出，B 的 65,536 字节仍为原值。 [GVA 校验](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a99428c91807592483153381b5b23d1c88b3dde1/src/hybm/csrc/hybm_data_op_entry.cpp#L23) · [VA 表查询](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a99428c91807592483153381b5b23d1c88b3dde1/src/hybm/csrc/mm/hybm_va_manager.cpp#L268) · [URMA 内存描述导入](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a99428c91807592483153381b5b23d1c88b3dde1/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1985) · [SMEM 返回码映射](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a99428c91807592483153381b5b23d1c88b3dde1/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L548)
3. **端到端缺陷是迁移链路未接入 Provider 的拷贝路径。** `ConnectMigrationPeer` 为临时链路创建独立的 `migrationClient_`，完成 `OpenDevice`、`Prepare`、`ConnectRank`。该客户端的其余引用用于关闭、清理和检查生命周期，通用 G2G 路径没有把请求派发给它。两端初始化都记录 `provider does not create a data operator.`，对应 `InitDataOperator` 在 Provider 分支提前返回。按现有源码，即使单独补齐目标地址登记，普通 `CopyData` 仍依赖未创建的 `dataOperator_`，没有通往临时客户端的分支。需要将迁移地址解析及实际拷贝接到该客户端，链路关闭时回收对应状态。当前 `create_link` 的接口注释承诺建立临时 URMA 链路，本轮该操作符合约定。缺陷在于分支尚未实现本次所需的“建立临时链路后由 Provider 主动拷贝”的完整路径。以上是对 `a99428c9` 与已保存日志的复核，未修改源码或执行修复复测。 [临时客户端实现](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a99428c91807592483153381b5b23d1c88b3dde1/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L406) · [Provider 算子初始化](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a99428c91807592483153381b5b23d1c88b3dde1/src/hybm/csrc/entity/hybm_entity_default.cpp#L1912) · [普通拷贝派发](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a99428c91807592483153381b5b23d1c88b3dde1/src/hybm/csrc/entity/hybm_entity_default.cpp#L1309) · [建链接口约定](https://gitcode.com/nbbb24/memfabric_hybrid/blob/a99428c91807592483153381b5b23d1c88b3dde1/src/smem/include/host/smem_config_store_api.h#L102)

### 首次试跑的容器设备问题已排除

17:34 的首次实机试跑中，每个 rank 都能枚举到正确的物理卡，但设备启动失败。CANN 的首个相关错误为 `ummu_check_mapt_map: mapt_map is NULL`，之后依次是 UDMA 分配 TID 返回 `-22`、`drvHdcSessionConnect=-1`、`TsdOpen failed`、`rtSetDevice=507033 (device retain error)`。当时未执行基线或建链。正式容器补齐 `/dev/ummu/tid`、`/dev/hisi_soc_cache_mgmt`，并补充只读固件和 DCMI 挂载。使用同一镜像和同一源码提交，重新按顺序构建、安装、配置 A5 算子后，三个 rank 完成初始化和 join，基线端到端通过。正式实验的 `-2017` 发生于后续的 G2G 地址校验阶段。

## 复现文件与范围

服务器工作目录为 `/home/sxy/a5-kv-transfer-a99428c9-container`。同目录下 `probe.cc` 是 C BM 探针，`run-probe.py` 负责依次向三个进程发令并校验结果，`run-probe-ummu.sh` 创建私有网络和 CANN mount namespace 内的运行环境，`deploy-ummu.sh` 记录 SDK 与算子安装命令。构建与部署日志为 `logs/build-ummu.log`、`logs/deploy-ummu.log`。实验总日志为 `logs/run5-console.log`，分进程日志为 `logs/run5/rank{0,1,2}.log`，CANN 日志在同目录下各自的 `cann-rank*` 中。首次设备初始化错误在 `logs/run4`。复跑应在 `logs/<run>-ready-for-npu-check` 出现后，用宿主机 `npu-smi info` 确认 NPU 0、1、2 仍健康且没有其他进程，再写入同目录的 `<run>-npu-allowed` 启动信号。

17:38:39 三个探针进程均退出，本轮总状态码为 1（迁移失败）。两个本轮创建的容器均已停止。17:39:03 宿主机复查卡 0、1、2 均无运行进程。源码工作树没有已跟踪文件的修改。本轮覆盖单机双网络命名空间、一个 64 KiB 数据块、A→B 单向迁移。实际双物理机、vLLM 服务端联调、并发迁移与吞吐未在本轮运行。
