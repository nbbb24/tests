# A5 上 memfabric_hybrid PR #1949 正常拷贝验证

2026-12-29（北京时间） · [PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · [实测 ca02e367](https://gitcode.com/Ascend/memfabric_hybrid/commit/ca02e367678b03e9fa9355b59fbfd297646fe20d) · [历史报告及真实双机记录 455d7fe5](https://github.com/nbbb24/tests/blob/79e038ebdf8f6f9aea20fd525ae90eaa515be69a/2026-12-24/a5-pr1949-benchmark.md)

**本机 Provider 与 Proxy 走 HOST_SHM，未创建本机 URMA 数据通道。** 本轮独立部署 304/304，融合部署 494/494，benchmark 合计 798/798 个测点。另测 Provider 间 G2G，单次推拉和批量推送通过，批量拉取 0/38。独立部署退出时仍报设备引用未归零，连续 3 轮重建都能拷贝。

本轮仅有一台空闲 A5 完成真卡实验。1+1 和 2+2 表示同机模拟的两组卡数。两次尝试真实双机时，一台候选机在初始化期间出现其他业务，监测脚本中止了本次测试，另一台在启动前已被占用。两次均未产生双机测点。历史双机数据未计入本轮。

## 本次选卡改动

相对 `f70f00ed`，本提交将 Proxy 选卡从 Compose 移至 [Device URMA](https://gitcode.com/Ascend/memfabric_hybrid/blob/ca02e367678b03e9fa9355b59fbfd297646fe20d/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L815)。[选卡逻辑](https://gitcode.com/Ascend/memfabric_hybrid/blob/ca02e367678b03e9fa9355b59fbfd297646fe20d/src/hybm/csrc/transport/common/card_selector.cpp#L48) 优先选择可连接且物理编号相同的卡。若没有相同编号，则按发起方 rank 对可用候选卡数量取模。准备连接和导入内存密钥时必须使用同一张卡。

- 新增的 `ProxyUsesSelectedCardForPrepareAndKeyUpdate` 用模拟对端卡 1、3 验证 Proxy 3 选择物理卡 3、准备连接并更新内存密钥，测试通过。
- 真卡 2+2 分别使用物理卡 0、1 和 2、3，两侧没有相同物理编号。完成两方向全部 19 档，未见缺少可用卡或未选卡错误。日志可确认建链的目标 rank，未直接打印每个请求最终选中的物理卡。

## 独立部署

每组一个 Provider，每卡一个 Proxy。`--direction all` 在此模式下展开为 D2rH、rH2D。带宽取主组 64 MiB 的 GB/s，剩余引用取各组 Provider 反初始化日志。

| 场景 | 共享内存 | 测点 | D2rH | rH2D | 剩余引用 |
|---|---|---:|---:|---:|---:|
| 单卡 | 命名 | 38/38 | 49.010 | 31.824 | 1 |
| 双卡 | 命名 | 38/38 | 39.593 | 31.115 | 2 |
| 八卡 | 命名 | 38/38 | 31.220 | 22.341 | 8 |
| 模拟 1+1 | 命名 | 38/38 | 46.082 | 42.288 | 各 1 |
| 模拟 2+2 | 命名 | 38/38 | 46.129 | 46.157 | 各 2 |
| 单卡 | 默认匿名 | 38/38 | 49.316 | 49.287 | 1 |
| 双卡 | 默认匿名 | 38/38 | 49.411 | 49.413 | 2 |
| 模拟 1+1 | 默认匿名 | 38/38 | 46.198 | 46.205 | 各 1 |

## 融合部署

单卡本地 LD2LH、LH2LD 通过 38/38，64 MiB 分别为 49.281、49.282 GB/s。下表使用 `--direction all`，列出主组 64 MiB 的带宽（GB/s）。

| 场景 | 测点 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 同机双卡 | 152/152 | 238.001 | 45.784 | 46.047 | 45.389 | 242.174 | 46.277 | 45.949 | 46.312 |
| 同机八卡 | 152/152 | 234.052 | 42.493 | 43.579 | 37.548 | 214.128 | 45.925 | 38.704 | 39.195 |
| 同机两组各一卡 | 152/152 | 234.195 | 46.052 | 39.788 | 40.249 | 234.751 | 46.010 | 45.257 | 44.526 |

融合八卡退出时有一条控制面错误。服务端准备向 rank 5 通知移除 rank 7，另一线程先记录 rank 5 断链，随后 [SendControlToRank](https://gitcode.com/Ascend/memfabric_hybrid/blob/ca02e367678b03e9fa9355b59fbfd297646fe20d/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2142) 查不到已建立的连接。该次测点完整、退出码为 0。建议退组通知失败时核对目标是否已离组，保留仍在组内成员的异常告警。

## 同机 Provider 和 Proxy 的路径

同机单组时，Provider 和 Proxy 通过 HOST_SHM 访问本机池。单卡、双卡、八卡使用命名共享内存时分别记录 1、2、8 次 `mapped provider shm`，三次测试的 `device_urma created channels`、`device_urma Prepare success` 和 `HcommChannelGetStatus` 都是 0 次。SMEM 控制面的连接回调不能单独作为 URMA 建链证据。

- 代码以 [IsSameNodeShmPath](https://gitcode.com/Ascend/memfabric_hybrid/blob/ca02e367678b03e9fa9355b59fbfd297646fe20d/src/hybm/csrc/entity/hybm_entity_default.cpp#L973) 识别同机共享内存对端，在[准备传输](https://gitcode.com/Ascend/memfabric_hybrid/blob/ca02e367678b03e9fa9355b59fbfd297646fe20d/src/hybm/csrc/entity/hybm_entity_default.cpp#L932)、[导入密钥](https://gitcode.com/Ascend/memfabric_hybrid/blob/ca02e367678b03e9fa9355b59fbfd297646fe20d/src/hybm/csrc/entity/hybm_entity_default.cpp#L1752)和[连接对端](https://gitcode.com/Ascend/memfabric_hybrid/blob/ca02e367678b03e9fa9355b59fbfd297646fe20d/src/hybm/csrc/entity/hybm_entity_default.cpp#L903)时跳过该对端。
- 同机模拟两组时，1+1 的 A 组仅向 rank 2、3 建链，B 组仅向 0、1 建链。2+2 的 A 组仅向 3、4、5 建链，B 组仅向 0、1、2 建链。各组本地仍分别映射 1、2 次共享内存。

## Provider 间 G2G

用同一台 A5 的两张卡运行两个 Provider，分别设置不同的模拟节点身份。每端使用 4 GiB DRAM 池。每种方式两个方向、每方向 19 档。单次一块，批量两块。每档两轮随机数据，每轮连续复制 5 次后逐字节校验，并检查前后各 64 B 保护区。遇错停止该档，按两端共同的用例编号去重。

| 发起方式 | 通过数 | 校验结果 |
|---|---:|---|
| 单次推送 | 38/38 | 数据和保护区正确 |
| 单次拉取 | 38/38 | 数据和保护区正确 |
| 批量推送 | 38/38 | 数据和保护区正确 |
| 批量拉取 | 0/38 | 两个方向均返回 −2，76 个目标块保持原值，保护区完整 |

合计 114/152。两端均完成清理，因存在失败项各返回 1。最小的 256 B 就在第 0 项触发 `invalid URMA provider batch range`。[BuildUrmaProviderBatch](https://gitcode.com/Ascend/memfabric_hybrid/blob/ca02e367678b03e9fa9355b59fbfd297646fe20d/src/hybm/csrc/entity/hybm_entity_default.cpp#L1404) 将源限定在本地池、目的限定在远端池，拉取的远端源地址不符合该检查，因此在下发前返回 `BM_INVALID_PARAM`。建议复用[单次拷贝的读写判定](https://gitcode.com/Ascend/memfabric_hybrid/blob/ca02e367678b03e9fa9355b59fbfd297646fe20d/src/hybm/csrc/entity/hybm_entity_default.cpp#L1266)，根据源和目的所在池选择读写方向，校验两端完整范围后按远端 rank 和方向分组下发。补充两端发起、跨多个块的真实数据校验。

## 退组、重建和设备引用

上一提交 `f70f00ed` 调整了独立部署 URMA 退组和关闭流程，本轮继续验证。另用同一对 Provider 进程连续执行 3 轮初始化、入组、双向推拉、退组、销毁及反初始化。每轮用 1 MiB 单块，两个方向分别由源端和目的端发起。两端 PID 各自保持不变，每轮 4/4，合计 12/12。两端每轮都记录 `CLEANED`，同时各报一次 `outstanding device refs: 1`。三轮日志计数均为 1，未见逐轮递增，不能据此认定引用已释放。

[此前 master 207e0749 对照](https://github.com/nbbb24/tests/blob/1b8b370639ef021c73dad1ee73c295d65c63715f/2026-12-24/a5-pr1949-benchmark.md) 已复现单卡剩 1、双卡剩 2，因此这项现象早于 PR #1949。历史独立修复副本双卡连续三轮归零。本轮未重跑 master 或合入修复。

双卡日志中，Provider 的设备 0 执行一次 `aclrtResetDevice` 后仍有 1 个引用，随后全局计数为 2。[SetDevice](https://gitcode.com/Ascend/memfabric_hybrid/blob/ca02e367678b03e9fa9355b59fbfd297646fe20d/src/hybm/csrc/under_api/vendor/ascend/ascend_api_impl.cpp#L230) 按线程和设备记账，[内存段强制切换设备](https://gitcode.com/Ascend/memfabric_hybrid/blob/ca02e367678b03e9fa9355b59fbfd297646fe20d/src/hybm/csrc/mm/hybm_mem_segment.cpp#L395) 会新增引用，而 [hybm_uninit](https://gitcode.com/Ascend/memfabric_hybrid/blob/ca02e367678b03e9fa9355b59fbfd297646fe20d/src/hybm/csrc/hybm_entry.cpp#L138) 对初始设备只执行一次 ResetDevice 就检查全局计数。日志未逐笔标明全部获取点。建议由取得引用的线程在释放相关资源后按设备归还本库持有的引用，并为每轮反初始化增加计数归零断言。

## 复测方法和范围

- 真卡环境为 Ascend950DT，驱动 26.3.0.b060，CANN 9.3.0.P253。新目录切换到 `ca02e367`，依次执行 `bash script/build_and_pack_run.sh`、`bash output/memfabric_hybrid-*.run --install --install-path="$W/sdk"`、`mfcli kernel install --soc-version A5`、`mfcli kernel info`。核对安装包提交后再实验。仅用空闲卡和临时容器，未改产品源码，未跑故障场景。
- 命名共享内存设置 `MF_HOST_SHM_USE_MEMFD=0`。匿名共享内存取消该变量，使用[默认大页 memfd](https://gitcode.com/Ascend/memfabric_hybrid/blob/ca02e367678b03e9fa9355b59fbfd297646fe20d/src/hybm/csrc/common/hybm_host_shm_util.cpp#L115)，日志记录 `/proc/<pid>/fd/<fd>` 映射。该机有预留大页，未验证无大页环境下的普通页回退。
- 公共命令为 `mfcli benchmark bm --log 0 --protocol device_urma --block-size 256B:64M --batch-size 2 --warmup-count 5 --copy-count 5`。按表设置 `--deployment-mode standalone` 或 `in_process`，每组 `--device 0`、`0-1` 或 `0-7`。融合单卡使用 `--direction local`，其余使用 `--direction all`。双组共用回环地址和端口，分别传 `--group 0` 和 `--group 1`。独立部署双组通过 `TEST_MF_STANDALONE_NODE_GROUP=0/1` 模拟不同节点。
- 核对退出码、主组 JSON 提交、参数、每方向 19 档完整性和正有限带宽。对端不重复计数。带宽用于验证功能，逐字节数据校验限于另测的 G2G。
- 无卡容器中以 DEBUG、HCOM 关闭、命名共享内存运行相关 C++ UT，29/29 通过。Python benchmark 的方向、布局、结果回放 3/3 通过。未执行全量 UT。
