# A5 上 memfabric_hybrid PR #1949 正常拷贝验证

2026-12-29（北京时间） · [PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · [本轮 2a14bbcd](https://gitcode.com/Ascend/memfabric_hybrid/commit/2a14bbcd9b6fc101403748860f1216cbe9b49946) · [上一轮 aab316f5](https://github.com/nbbb24/tests/blob/817b9c795b097be5301c8304bb50c402ad4112b8/2026-12-24/a5-pr1949-benchmark.md)

**融合部署的本地、同机双卡、模拟跨机和真实跨机均通过。独立部署尚不能判定全通过。** 独立部署每组两卡的双组拷贝跑通，但退出时仍有设备引用。每组单卡无法选卡，单组双卡建链超时。两个 Provider 之间的批量拉取在模拟与真实跨机都被拒绝。只验证正常操作，未注入故障。

## Benchmark 实测

每个方向取 256 B 至 64 MiB 的 19 个二次幂大小。计数按主组 JSON 的方向与块大小去重，不把对端同步输出再算一次。通过项已核对源码提交、运行参数、进程返回值、测点完整性和带宽为有限正数。独立部署的 `all` 在本配置只展开为 D2rH、rH2D，Provider G2G 另测。

| 模式 | 场景 | 测点 | 结果 |
|---|---|---:|---|
| 融合 | 单卡本地 | 两台各 38/38 | LD2LH、LH2LD |
| 融合 | 同机双卡 | 152/152 | 8 方向，进程返回 0。收尾时出现其他业务，仅作功能证据 |
| 融合 | 同机两组各一卡 | 152/152 | 8 方向，双方返回 0 |
| 融合 | 真实两机各一卡 | 152/152 | 8 方向，双方返回 0 |
| 独立 | 单组单卡、同机两组各一卡 | 未进入拷贝 | Prepare 反复返回 -101，中止测试 |
| 独立 | 单组双卡 | 未进入拷贝 | Provider 等待本机 Proxy，ConnectRank 返回 -7 |
| 独立 | 同机两组各两卡 | 38/38 | 双方返回 0，各报剩余 2 个设备引用 |
| 独立 | 真实两机各两卡 | 两轮各 38/38 | 双方返回 0，各报剩余 2 个设备引用 |

### 64 MiB 带宽（GB/s）

| 融合部署 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 模拟跨机 | 51.665 | 46.612 | 24.225 | 24.020 | 51.442 | 42.406 | 38.005 | 39.471 |
| 真实跨机 | 46.672 | 46.576 | 23.265 | 23.233 | 46.684 | 35.986 | 38.132 | 35.992 |

独立部署主组 D2rH、rH2D 在模拟跨机分别为 41.082、27.261，真实跨机第二轮分别为 41.137、23.922。本轮固定每批 2 块，数据用于功能核验，不作为性能基线。

## 故障定位与修复建议

### 1. 单组双卡建链回归定位到 f86bf3e5

相同卡对与 benchmark 参数，各版本分别切分支、构建、安装及检查内核。单组为 1 个 Provider 和 2 个 Proxy。

| 提交 | 单组双卡 | 真实两机各两卡 |
|---|---|---|
| [588cd1f7](https://gitcode.com/Ascend/memfabric_hybrid/commit/588cd1f7655080d7260c741baacb334a82507c91) | 38/38，退出剩余 2 个引用 | 38/38，两端各剩 2 个引用 |
| [f86bf3e5](https://gitcode.com/Ascend/memfabric_hybrid/commit/f86bf3e5d8bd892cbadcd9965bdbd0295fef9e0c) | 等待 rank 1 超时，-7 | 未测 |
| 2a14bbcd | 同样超时，换一对卡也复现 | 38/38，两端各剩 2 个引用 |

相邻两个版本的产品差异仅在 [ConnectTransportRanks](https://gitcode.com/Ascend/memfabric_hybrid/blob/2a14bbcd9b6fc101403748860f1216cbe9b49946/src/hybm/csrc/entity/hybm_entity_default.cpp#L892)。旧逻辑在 `localShmUrmaEnabled_` 为真时保留本机连接，新逻辑让 Proxy 总是跳过本机 Provider。[A5 的独立 URMA Proxy](https://gitcode.com/Ascend/memfabric_hybrid/blob/2a14bbcd9b6fc101403748860f1216cbe9b49946/src/hybm/csrc/entity/hybm_entity_default.cpp#L2005) 满足前述条件。最新版详细日志中，rank 1 和 2 的 OnEstablishConnection 均返回成功，rank 0 仍在等待 rank 1，约 25.1 秒后 HcommChannelGetStatus 超时并重试。另一对卡连续出现 9 次超时。测试达到外层时限后退出，未生成拷贝数据。

**建议**先恢复这一场景的双端建链条件，并保留对无关 peer 的过滤。若设计要求本地纯共享内存访问，需让两端对是否准备和等待通道作出一致判断。增加同机真实 Provider + Proxy 联合测试，覆盖两端实际进入 Ready 的情况。目前只验证了原始提交，未把建议作为补丁结论。

### 2. 每组单卡在 Prepare 阶段失败

[ImportForTransport](https://gitcode.com/Ascend/memfabric_hybrid/blob/2a14bbcd9b6fc101403748860f1216cbe9b49946/src/hybm/csrc/entity/hybm_entity_default.cpp#L1762) 先执行 Prepare，返回 -101，尚未执行上述 ConnectRank 跳过逻辑。[选卡器](https://gitcode.com/Ascend/memfabric_hybrid/blob/2a14bbcd9b6fc101403748860f1216cbe9b49946/src/hybm/csrc/transport/common/urma_card_selector.cpp#L49) 先检查连通性，再比较物理卡号。[CanConnectPeer](https://gitcode.com/Ascend/memfabric_hybrid/blob/2a14bbcd9b6fc101403748860f1216cbe9b49946/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L815) 要求双方有唯一匹配端点。此前核对的 16 卡全互连拓扑没有自连接。单卡环境中本机 Proxy 与 Provider 同卡，无其他候选，日志反复出现 `no compatible provider card`。上一轮也有相同报错。建议为已映射且不需要本机 URMA 通道的同卡访问提供双端一致的本地路径，或提前明确提示拓扑限制。仅延长等待无法产生候选卡。

### 3. 两个 Provider 之间的 G2G

同一节点身份下，命名共享池按[节点身份生成路径](https://gitcode.com/Ascend/memfabric_hybrid/blob/2a14bbcd9b6fc101403748860f1216cbe9b49946/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L836)，第二个 Provider 锁定同名文件失败（errno 11）。隔离共享文件后，[HasSameNodeProvider](https://gitcode.com/Ascend/memfabric_hybrid/blob/2a14bbcd9b6fc101403748860f1216cbe9b49946/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L186) 仍拒绝同节点重复 Provider，Join 返回 -402。以下分别使用同机不同模拟节点身份，以及真实双机，不将模拟计作同一节点。

| 发起方式 | 同机模拟双节点 | 真实双机 |
|---|---:|---:|
| 单次推送 | 38/38 | 38/38 |
| 单次拉取 | 38/38 | 38/38 |
| 批量推送 | 38/38 | 38/38 |
| 批量拉取 | 0/38 | 0/38 |
| 合计 | 114/152 | 114/152 |

每组启动一个独立部署 Provider，固定 rank 0 和 1，4 GiB DRAM，DEVICE_URMA，启用 56 位 GVA。通过 BM Python 接口用 HOST 类型取得两端池地址，分别由源端推送和目的端拉取。每种发起方式覆盖两个方向各 19 档。单次一块，批量两块。每档两轮随机数据，每轮连续复制 5 次后逐字节检查，并检查前后各 64 B 保护区。失败项在首次返回错误时停止该档。两侧日志按同一用例合并。

两种环境的批量拉取均在第 0 项返回 `BM_INVALID_PARAM (-2)`。每种环境检查了 76 个目标块，内容未变，保护区完整。[BuildUrmaProviderBatch](https://gitcode.com/Ascend/memfabric_hybrid/blob/2a14bbcd9b6fc101403748860f1216cbe9b49946/src/hybm/csrc/entity/hybm_entity_default.cpp#L1378) 要求源位于本地池且目的属于远端，拉取恰好相反。建议复用[单次拷贝的方向判定](https://gitcode.com/Ascend/memfabric_hybrid/blob/2a14bbcd9b6fc101403748860f1216cbe9b49946/src/hybm/csrc/entity/hybm_entity_default.cpp#L1240)，按实际远端和读写方向组织批次，校验两端完整范围，再派发读或写。若接口只支持推送，应明确文档及错误提示。

### 4. 退出后设备引用未归零

**此前的 [master 207e0749 对照记录](https://github.com/nbbb24/tests/blob/1b8b370639ef021c73dad1ee73c295d65c63715f/2026-12-24/a5-pr1949-benchmark.md) 已复现，不能归因于 PR #1949 首次引入。** 本次未重跑 master。最新版独立部署每组两卡跑完后每端剩 2 个引用。G2G 显式依次 leave、destroy、uninitialize 后两端各剩 1 个。成功的 benchmark 同样出现该日志，排除了必须先有批量拉取错误这一前提。

[设备引用计数](https://gitcode.com/Ascend/memfabric_hybrid/blob/2a14bbcd9b6fc101403748860f1216cbe9b49946/src/hybm/csrc/under_api/vendor/ascend/ascend_api_impl.cpp#L253) 按线程和设备登记，[hybm_uninit](https://gitcode.com/Ascend/memfabric_hybrid/blob/2a14bbcd9b6fc101403748860f1216cbe9b49946/src/hybm/csrc/hybm_entry.cpp#L138) 对初始设备执行一次 ResetDevice 后检查全局计数。日志中的未归零指库内记账，不能直接推断进程退出后仍占卡。建议在设备相关资源释放后，由持有线程按设备归还本库取得的引用，增加同进程连续初始化、退组、反初始化后计数为零的断言。

## 复现参数与覆盖范围

各版本依次切换分支、执行 build_and_pack_run.sh、用生成的 run 包安装、执行 mfcli kernel install 与 info，再开始 benchmark。测试使用 PR 原始代码，未改产品及仓库测试断言。仅使用健康空闲卡，未覆盖默认大页匿名文件路径。

- BM 共用参数为 `--protocol device_urma --block-size 256B:64M --batch-size 2 --warmup-count 5 --copy-count 5`。
- 融合部署使用 `--deployment-mode in_process`，单卡本地使用 `--direction local`，双卡与双组使用 `--direction all`。
- 独立部署使用 `--deployment-mode standalone --direction all`，每组分别验证单卡和双卡。模拟时将两组分配到不同卡并区分节点身份，真实双机使用各自的真实节点身份。
- 定向 C++ 测试覆盖实体 6 项、内存段与释放 6 项、组合传输 6 项、多设备传输 7 项，共 25/25 通过。Python benchmark 方向、布局、结果回放 3/3 通过。未跑全量 UT。
