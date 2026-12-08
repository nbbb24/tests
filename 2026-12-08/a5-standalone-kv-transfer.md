# A5 standalone KV transfer 验证报告

## 结果

在同一台 Ascend950DT 主机上，用两个私有网络命名空间模拟节点 A、B。每个节点运行 **1 个 provider 和 2 个 proxy**，六个 rank 全程设置 `TEST_MF_TRANSPORT_FULL_MESH=1`。在指定提交 `87eee5963a773a9fc0245f56d8c6a5208fe1469e` 上依次执行了以下三步。 [GitCode 提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/87eee5963a773a9fc0245f56d8c6a5208fe1469e?ref=kv_trans)

| 阶段 | 结果 |
| --- | --- |
| 本节点两个 proxy 经本地 provider 池交换数据 | **4/4 通过**。两节点各测两个方向，写入返回 0，provider 本地读和接收 proxy 读逐字节一致。 |
| proxy 跨模拟节点写入对侧 provider | **4/4 通过**。A → B、B → A 各两组，四条 proxy → 异节点 provider 的 UBC_CTP 会话均建链成功。四次设备侧写入返回 0，目标 provider 与接收 proxy 均逐字节校验通过。 |
| provider A → B 临时建链并拷贝 | **失败**。目标 B 在 ARM 阶段返回 `BM_NOT_SUPPORTED`，store 对调用方返回 `-1`、link ID 为 0。未创建迁移通道，成功建链后的拷贝和关闭未执行。失败后单独发出的 G2G 负对照返回 `-2017`，目标数据保持全量 `0xA5`。 |

## 环境与部署顺序

执行时间为 2026-12-09 凌晨，以下时间均为 UTC+8。

- 单台 aarch64 主机，openEuler 24.03 LTS-SP3，glibc 2.38，Ascend950DT，`npu-smi info` 头部版本 25.6.rc3.1，CANN 9.2.1。构建使用 GCC 12.3.1、CMake 3.27.9、Python 3.11.6、pybind11 2.13.6，wrapper 默认 RELEASE、NPU、Python ON。
- 切换 `kv_trans` 后验证完整 SHA，再以隔离的构建依赖运行仓库 wrapper。00:13:42 构建成功，包名 `memfabric_hybrid-1.5.0_linux_aarch64.run`，大小 10,866,106 字节，SHA-256 为 `c096400c222ae3f24813cd97d87261f3e6d5a9d47c238cd4419bb916b555245f`。
- 00:15:50 用本次 .run 安装到实验目录，已安装的 `version.info` 再次核对完整提交号。00:15:53 运行 `mfcli kernel install --soc-version A5`，其后的 `mfcli kernel info` 确认 HYBM AICPU 状态为 `installed`，Copy Extend 已安装。AccOffload 扩展因私有 venv 没有 torch/torch_npu 被安装器跳过。本探针调用 BM C API。
- 私有 SDK、CANN overlay 写层、探针和日志均在 `/home/sxy/a5-kv-transfer-87eee5963` 下。临时目录、共享内存和系统日志路径通过私有 mount namespace 重定向。原提交的源码文件在实验后仍无已跟踪修改。
- 六张卡先一起通过 `npu-smi info` 检查。启动每个 rank 之前都重新运行 `npu-smi info`，只在该卡报无运行进程时启动。使用物理卡 2–7，未对卡 0、1 运行测试进程。00:17:15 实验结束，六个 rank 均正常离组且进程退出码为 0。探针总退出码为 1，对应第三阶段失败。退出后重新确认卡 2–7 均无运行进程。

~~~bash
git switch kv_trans
git rev-parse HEAD
export TEST_MF_TRANSPORT_FULL_MESH=1
bash script/build_and_pack_run.sh
bash output/memfabric_hybrid-1.5.0_linux_aarch64.run --install \
  --install-path=/home/sxy/a5-kv-transfer-87eee5963/sdk
mfcli kernel install --soc-version A5
mfcli kernel info
# 然后编译探针、复查目标卡并启动隔离拓扑。
~~~

## 六进程拓扑

| 模拟节点 | 控制面 IP | 角色 | Rank | 物理卡 | 本地 BM DRAM |
| --- | --- | --- | ---: | ---: | ---: |
| A | 192.0.2.1 | Provider A、TCP store 所在进程 | 0 | 2 | 64 MiB |
| A | 192.0.2.1 | Proxy A0 | 2 | 3 | 0 |
| A | 192.0.2.1 | Proxy A1 | 3 | 4 | 0 |
| B | 192.0.2.2 | Provider B | 1 | 5 | 64 MiB |
| B | 192.0.2.2 | Proxy B0 | 4 | 6 | 0 |
| B | 192.0.2.2 | Proxy B1 | 5 | 7 | 0 |

两个命名空间通过私有 veth 互通。使用 `tcp://192.0.2.1:18742`、固定 rank、world size 6、动态加入。provider 控制面在各自地址的 18743 端口监听。每个进程的 `ASCEND_RT_VISIBLE_DEVICES` 只含表中自己的卡，进程内 logic device 为 0。所有 rank 的 BM 类型为 `HOST_SHM | DEVICE_URMA`，不贡献 HBM。启动日志逐个确认六个进程收到 `full_mesh=1`、识别为 UBC_CTP、OpenDevice 成功并完成 join。节点 A 和 B 分别建立并注册各自的 DRAM 池，GVA 分别为 `0x360000000000` 和 `0x360004000000`。

`device_urma_transport_manager.cpp:743` 在默认 BM 场景的 UBC_CTP 路径读取该开关；开启后走 `BuildLocalEndpointsDescLocked`，调用 `GetPeer2PeerEids` 生成端点。普通跨节点传输的四组成功结果是在这套配置下测得。跨节点指两个模拟节点，物理设备仍在同一台主机。

## 数据校验

每组传 65,536 字节，使用不同 slot 和 seed。偏移 i 的字节为 `(17*i + 3*(i>>8) + seed) % 251`。provider 以本地 CPU 地址独立检查全部字节，接收 proxy 再调用 `SMEMB_COPY_GH2H` 读取同一 slot，逐字节检查结果。FNV-1a 64 用于对应日志。

同节点用 `SMEMB_COPY_H2GH`，发送 proxy 从本地 Host 缓冲区写自己的 provider 池，再由该节点另一 proxy 读回。跨节点从发送 proxy 的 HBM 写对端 provider 的 DRAM，源 HBM 由 `aclrtMalloc` 分配，先填入 payload，再由 `smem_bm_register_user_mem` 注册，调用 `SMEMB_COPY_L2GH`，然后注销并释放。远端节点的 proxy 通过本地共享池读回。四组跨节点写入中，分配、填充、注册、拷贝、注销、释放均返回 0。

| 阶段 | 写入 rank → 池 rank → 读回 rank | Slot | Seed | 两次读回的 FNV-1a 64 |
| --- | --- | ---: | ---: | --- |
| 同节点 A | 2 → 0 → 3 | 0 | 59 | `8fd32149804bc567` |
| 同节点 A | 3 → 0 → 2 | 1 | 63 | `20f06d77cd5b0521` |
| 同节点 B | 4 → 1 → 5 | 0 | 67 | `92045440b26844a1` |
| 同节点 B | 5 → 1 → 4 | 1 | 71 | `14fe1c4b738afda5` |
| A → B | 2 → 1 → 4 | 2 | 79 | `5b7101502168a1be` |
| A → B | 3 → 1 → 5 | 3 | 83 | `8f3b74a748647243` |
| B → A | 4 → 0 → 2 | 2 | 89 | `53a07cc9a4aed219` |
| B → A | 5 → 0 → 3 | 3 | 97 | `3963414ca0f657ec` |

00:16:20.313–00:16:24.670，provider 和 proxy 两端分别记录了 rank 2 → 1、3 → 1、4 → 0、5 → 0 的 `URMA ... link established`。接下来的探针输出以 `phase=same_node failed=0`、`phase=cross_node failed=0`、`phase=provider_migration` 明确标记三阶段顺序。

## Provider 临时建链失败原因

八组基线通过后，六个 rank 仍在组内。探针先在 provider B 校验独立目标 slot 8 为全量 `0xA5`，然后从 rank 0 所在的 TCP store 调用 `smem_config_store_create_link(store, 0, 1, 30000, &link)`。

~~~text
00:16:24.762415  rank 1  HandleProviderLink: migration link requires an A5 standalone URMA provider, rank=1 peer=0 id=1
00:16:24.763059  rank 0  RunMigrationCommand: migration command failed, id=1 op=0 rank=1 cancelled=0
                         MF_TEST open rc=-1 rank=0 id=0
00:16:24.763557  rank 0  CheckGlobalCopyRegistrations: Global registration not found: src=0x360000000000 dest=0x360004080000 direction=4
                         MF_TEST migrate rc=-2017 rank=0
                         MF_TEST verify rc=0 rank=1 pool=1 slot=8 matches=0 sentinel=1
~~~

1. `smem_tcp_config_store_server.cpp:2218` 的 `AccStoreServer::CreateLink` 先向目标 B 发 ARM（op=0），收到成功 ACK 才向 A 发 CONNECT。B 已正常加入，前面刚处理过来自两个异节点 proxy 的成功写入。store 收到 ARM 失败 ACK 后在 `RunMigrationCommand` 返回 `SM_ERROR`（-1），没有发 CONNECT。
2. `hybm_entity_default.cpp:567` 的 `MemEntityDefault::HandleProviderLink` 要求 `localShmUrmaEnabled_ == true` 且 provider 服务为 `UrmaProviderControlServer`。但 `hybm_entity_default.h:155` 将该标志默认置为 false。Standalone provider 的 `InitDataOperator` 在 `hybm_entity_default.cpp:1923` 提前返回，跳过第 1936 行的赋值。两个 provider 的初始化日志都记录了 `provider does not create a data operator.`。目标因此在资格检查返回 `BM_NOT_SUPPORTED`（-100），没有执行具体 ARM。FULL_MESH 改变 URMA 端点选择，这段资格检查仍读取未赋值的标志。
3. 建链失败后仅做一次负对照，从 A 的 slot 0 向 B 的 slot 8 调用普通 `smem_bm_copy(..., SMEMB_COPY_G2G, 0)`。`hybm_data_op_entry.cpp:32` 的 GVA 登记检查返回失败，`smem_bm_entry.cpp:547` 将其映射为 `SMEM_GVA_NOT_FOUND`（-2017）。B 的目标缓冲区前后 FNV-1a 都是 `fc760f1799472325`，且全部字节仍为 0xA5。该结果覆盖无迁移链路时的 G2G 行为；成功建链后的数据面还需要检查源池注册、远端 GVA 的导入及拷贝入口是否实际使用迁移 transport。

## 复现与日志

在 `/home/sxy/a5-kv-transfer-87eee5963/full-mesh` 下保留本轮文件。原始日志留在实验机，GitHub 只更新本报告。

| 文件 | 内容 |
| --- | --- |
| `build-console.log`、`install-exp.log` | 构建、包 SHA、安装版本、AICPU 状态和时间线 |
| `npu-pre.log`、`npu-pre-rank0.log` 至 `npu-pre-rank5.log`、`npu-post.log` | 全组启动前、逐 rank 启动前、实验收尾后的设备占用 |
| `experiment.log`、`rank0.log` 至 `rank5.log` | 六进程阶段、数据校验、双端建链、首错和清理退出 |
| `build.sh`、`install-exp.sh`、`topology.sh`、`probe.cc`、`probe.py` | 构建、安装、拓扑和探针 |

可在已完成构建的实验目录下运行 `unshare --mount --propagation private bash install-exp.sh 2 5 3 4 6 7`。脚本在私有 mount namespace 内安装 .run、运行 mfcli kernel，然后检查目标卡并在两个私有 network namespace 内运行探针。重新运行前需确认每张卡的可用性。

实际 `experiment.log` 的 SHA-256 为 `e21a47d498a4386ba4988a972f3a545c66e1f7d889b5d48247b37c6b0ceb2f7b`。