# A5 上 memfabric_hybrid PR #1949 正常拷贝验证

2026-12-28（北京时间） · [PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · [aab316f5](https://gitcode.com/Ascend/memfabric_hybrid/commit/aab316f5170e139b4aeab9059d64125ffa3abd5b) · [上一版 cb9b8a6d 的完整报告](https://github.com/nbbb24/tests/blob/1b8b370639ef021c73dad1ee73c295d65c63715f/2026-12-24/a5-pr1949-benchmark.md)

**单卡融合部署的两个本地方向通过，单卡独立部署在 URMA 选卡阶段受阻。** 本轮只测正常路径，未注入故障。双卡和跨机没有获得有效测点，暂不能判定两种部署全方向通过。

## 真机结果

| 场景 | 范围 | 结果 |
|---|---|---|
| 单卡融合部署 | LD2LH、LH2LD，各 19 档 | 38/38，进程正常退出。结果文件的源码版本、方向、块大小和计数匹配，带宽均为有限正数 |
| 单卡独立部署 | D2rH、rH2D | Provider 与 Proxy 入组时反复出现 `no compatible provider card`，返回 `-101`。未进入拷贝，不能按两个方向分别计失败 |
| 同机双卡、双组模拟跨机、真实跨机 | 两种部署的 all | 主机出现业务占卡，其他候选设备在 ACL 初始化时报容器占用 `EL0020`，未获得结果 |
| 两个 Provider 间 G2G | 单次及批量推送、拉取 | 无可用卡对，未验证真机数据一致性。下文的路由测试只覆盖软件逻辑 |

融合部署单卡带宽（GB/s），仅供核对本轮功能测试。固定每批 2 块，不能与自动批量的历史性能直接比较。

| 块大小 | LD2LH | LH2LD |
|---|---:|---:|
| 256 B | 0.0164 | 0.0181 |
| 64 KiB | 5.525 | 4.716 |
| 1 MiB | 32.295 | 32.000 |
| 64 MiB | 49.781 | 49.834 |

## 单卡独立部署为什么停在建链

**现场证据**。启动前设备健康、无进程，利用率为零。首错为 [SelectProviderCard](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp#L48) 无可用候选，随后 Prepare、ImportPeerEntities 和白名单交换失败。重试期间有业务进程进入同一卡，随即停止本次测试容器，确认测试进程已退出。退出码 137 来自人工停止。没有观察到本次正常退出时的设备引用计数。

**拓扑和源码分析**。实测环境为 16 卡全互连。驱动拓扑中有 120 条 PEER2PEER 边，每个端点各有 15 个其他邻居，自连接为 0。

1. 普通 BM 场景使用这类拓扑的默认 UBC_CTP 路径时，[OpenEndpointResourcesLocked](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L736) 按对端构建多个端点。[拓扑映射](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.cpp#L492) 只收集与本端相连的另一端编号。
2. [CanConnectPeer](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L814) 要求双方各有唯一匹配的端点。同卡 Provider 和 Proxy 的本地编号相同，拓扑没有指向自身的端点。即使物理卡号相同，也必须先通过连通性检查。
3. 这能解释当前选卡失败。尚未完成同机异卡对照，不能外推到所有 A5 机型或断言是本轮提交引入。建议先用两张独占空闲卡复测。如果要支持单卡，需为同卡访问选择经过验证的本地路径。若仅支持异卡，建议在启动前明确提示拓扑限制，避免持续重试。

## 正常释放与 Provider 路由

使用同一提交的独立 DEBUG 测试副本，关闭 HCOM、RDMA 和 UB 构建选项，执行筛选后的原仓库用例。未修改产品实现或测试断言，未跑全量 UT。

| 定向测试 | 通过 | 跳过 | 失败 |
|---|---:|---:|---:|
| 内存池、切片释放、映射注销 | 5 | 1 | 0 |
| Provider 间双向选卡、批量同步、注册及导入 | 9 | 0 | 0 |

- 本轮修改断言的 `ReleaseRegisteredHostMemory_UnregistersDeviceForProviderAndProxy` 和 `ReleaseProviderPoolAndProxyDeviceSlice_DoesNotUnregisterHost` 均通过。`ProviderPoolExportsConfiguredBackingAndReleasesResources` 因无空闲大页跳过。
- 相对 cb9b8a6d，产品改动只涉及 [FreeMemory 与 ReleaseSliceMemory](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L546)。此前 master 也复现过设备引用未归零。本轮池大小与注销用例通过，仍需单独核实正常退组后的设备引用。
- [BuildUrmaProviderBatch](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1381) 仍要求源地址属于本地池、目的地址属于远端池。两个 Provider 可以各自向对端推送，但由接收端发起的批量拉取仍不满足该条件。此处为源码核对，未计作新版真机结果。

## 复现步骤

A5，CANN 9.3.0.P253。按以下顺序在独立目录构建和安装。无预留大页，独立部署使用命名共享文件，未测默认大页 memfd。

```bash
git switch -c codex/pr1949-aab316f5 aab316f5170e139b4aeab9059d64125ffa3abd5b
bash script/build_and_pack_run.sh
bash output/memfabric_hybrid-*.run --install --install-path="$SDK"
mfcli kernel install --soc-version A5
mfcli kernel info
```

每组运行前用 `npu-smi info` 复查设备健康、利用率、内存及进程，并检查设备文件占用。以下逻辑卡 0 仅映射到已确认空闲的物理卡。运行测试时使用上述安装版本的环境。

```bash
export MF_HOST_SHM_USE_MEMFD=0
export MF_QP_READY_CHECK_TIMEOUT_BASE=25
args=(--protocol device_urma --device 0 --block-size 256B:64M --batch-size 2
      --warmup-count 5 --copy-count 5 --ip tcp://127.0.0.1:38421)
mfcli benchmark bm "${args[@]}" --deployment-mode in_process --direction local --result fl.json
mfcli benchmark bm "${args[@]}" --deployment-mode standalone --direction all --result ss.json
```
