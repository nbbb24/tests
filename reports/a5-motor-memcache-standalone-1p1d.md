# Ascend A5 上 Motor + MemCache standalone 的普通 UB 1P1D 部署分析

## 结论

- **跨机 `PEER2NET` 已在一套环境通过标准 Docker 入口完成首轮 KV 回读。** 在两台 A5 的 Device UB 环境中，P、D 各有一个独立 LocalService，以纯 `device_urma` 加入同一个池。原生日志显示，每台机器的引擎 proxy 与本机 LocalService 实际打开了不同的物理卡。首次 417-token 请求完成推理，三个完整 KV 块已提交并留存，从目标池所在节点的对端 NPU 按原 key 回读，字节 SHA-256 全部相符。本轮复现需要准备实际可用的 A5 容器设备、Motor 原生库和 A5 kernel。跨机的 P0 单独重启持久性仍是证据不足。
- **跨机 `PEER2PEER` 的 1.5.0 复测在 KV 池就绪阶段失败。** 独立 HIXL 数据探针正常，两端的 MemFabric proxy 导入各自同卡 provider 的端点描述符时都返回 `match count=0`。417 和 170 两个独立冷池均未送出推理请求。
- **单机 P、D 各占一张卡时，P0 的 proxy 仍可能和同卡的独立 provider 建 UB 通道。** Motor 按文档启动 standalone LocalService。纯 `device_urma` 为不同 MemFabric rank 建链，即使它们绑定同一张卡。失败样本里的同卡通道已经建成，首个可证实故障出现在 KV 写入后的设备同步阶段，返回 `107020`，对应块未提交。
- **单机部署已通过一套实测配置。** P、D 分别绑卡，共用一个独立 LocalService，缓存使用 `host_shm:device_urma`，P/D 引擎的 Mooncake/HIXL 使用显式互配的 `PEER2PEER` EID。独立空池的 417 和 170 token 均完成推理，且只重启 P0 后，D0 在再次推理前按原 key 回读到同样的 KV。该配置通过手动编排验证。当前锁定版 Motor 的标准 standalone 入口需要增加对应配置和生命周期支持。

## 运行范围和版本

本报告限定 A5、1P1D、普通 UB。P/D 分离推理使用 Mooncake/HIXL，KV 池使用 MemCache/MemFabric。两者各有独立的端点选择与建链过程。Full Mesh 未运行。公开证据中的节点使用别名，各表中的 rank 只在各自独立池内有效。

| 组件 | 实测锁定版本 |
| --- | --- |
| Motor | `460b09b744740c2df980c47e20ec1583a2f045cd` |
| MemCache 官方 master | `13e9ac1267b3180a99dfb93ce4d703b4aea072ec`，主跨机和单机成功样本的构建标签为 `b211` |
| MemFabric Hybrid 官方 master | `6cf7c51b116f8f797ed21af49afe41467d75f600`，wheel `1.5.0+b657` |
| 运行栈 | 主跨机 CANN P257，vLLM Ascend `0.19.1rc2.dev4263+gc8832bffa`。单机成功 CANN P253，vLLM Ascend `0.19.1rc2.dev4364+gd610a1b53` |
| 模型与负载 | Qwen3-0.6B，实测中文输入 417 与 170 prompt tokens。块大小 128 tokens，完整块 14,680,064 字节 |

使用 `TORCH_DEVICE_BACKEND_AUTOLOAD=0 mfcli kernel install --soc-version A5`。先核验命令退出 0、运行容器能看到 A5 kernel 包中的 `libcann_hybm_kernel.so` 和 `libcann_hybm_kernel.json`，再按锁定版仓库方法编译安装 MemCache，并检查运行时绑定到本轮构建的 MemFabric。不同节点实测镜像和驱动栈有差异，版本信息限定结果的适用范围。 [Motor MemCache 部署说明](https://gitcode.com/Ascend/MindIE-Motor/blob/460b09b744740c2df980c47e20ec1583a2f045cd/docs/zh/user_guide/features/inference_scheduling/kv_cache_store/memcache.md) · [MemCache 构建文档](https://gitcode.com/Ascend/memcache/blob/13e9ac1267b3180a99dfb93ce4d703b4aea072ec/docs/zh/install_run.md)

## 跨机怎样沿用原命令

实测 A/B 的部署参数为 P 卡 1、D 卡 6。原生 `OpenDevice` 显示，A 上 P0 proxy 打开物理卡 0（拓扑 ID 8），provider 打开卡 1（ID 9）。B 上 D0 proxy 打开卡 0（ID 0），provider 打开卡 6（ID 6）。拓扑分别有 8↔9 和 0↔6 的物理边。普通 UB 日志记录 P0 和 D0 均成功连上本机 provider。这组证据覆盖实际分卡运行的首轮请求。使用同一个 MetaService 和配置存储。Motor 用 `mode=combined`、`backend=memcache`、`local_service_mode=standalone`。worker 和 provider 的 `ock.mmc.local_service.protocol` 都是 `device_urma`。worker DRAM 为 0，每个 provider DRAM 为 1 GiB，HBM 为 0，关闭 storage。NodeManager 侧保留 `ASCEND_LOCAL_COMM_RES='{"version":"1.3"}'`。这个配置选择 Device UB 传输，校验检查协议、资源描述与池配置，单机和跨机走同一个校验入口。跨机 HIXL 的实际端点类型是 `PEER2NET`。 [Motor standalone 校验](https://gitcode.com/Ascend/MindIE-Motor/blob/460b09b744740c2df980c47e20ec1583a2f045cd/motor/node_manager/core/services/memcache/standalone.py#L42)

先通过同一个部署入口启动协调、控制和 KV store 角色，再在所选节点上各运行一份命令，`ROLE` 分别是 `prefill` 和 `decode`。设备、IP、接口和端口来自实测环境。普通 UB 的环境项应同时落实到实际容器进程。

```bash
export ASCEND_GLOBAL_LOG_LEVEL=0
unset HCOMM_AICPU_TASK_CACHE_ENABLE TEST_MF_TRANSPORT_FULL_MESH

python3 examples/deployer/docker_deploy.py --create --config_dir "$CFG" \
  --container-name "$NAME" --role "$ROLE" --devices "$CARD"

python3 examples/deployer/docker_deploy.py --start --config_dir "$CFG" \
  --role "$ROLE" --pod-ip "$NODE_IP" --nic-name "$UB_IFACE" \
  --instance-name "$INSTANCE" --coordinator-ip "$CONTROL_IP" \
  --controller-ip "$CONTROL_IP" --kv-store-ip "$STORE_IP" \
  --node-manager-port "$NM_PORT" --base-port "$ENGINE_BASE_PORT" \
  --kv-port "$KV_PORT" --data-parallel-rpc-port "$DP_RPC_PORT"
```

本轮最初的容器设备访问遇到 ACL busy。成功环境使用测试容器的 `runc`、特权设备访问和选中设备的 `ASCEND_RT_VISIBLE_DEVICES`，去掉了角色容器的 `ASCEND_RUNTIME_OPTIONS=NODRV`，补齐了镜像缺少的 Motor 原生 Rust 库，并装入上述 MemFabric、MemCache 和取证代码。命令与部署入口沿用原方案。镜像的设备访问和依赖需要在各目标节点先就绪，基础镜像原样启动在本轮没有得到验证。

### 跨机首次写入与回读

417-token 请求触发 P0 的三次完整块写入，`batch_put_from_layers` 返回 0。D0 完成同一请求的 KV 交接并给出推理响应。原生 HIXL 参数中有四个交接描述符，含请求尾部，池中按原 key 留存的是三个完整块。总容量 2 GiB，已用 42 MiB。写端与对端的摘要逐块一致，表中用块哈希的前 12 位标识 key。

| key 中块哈希的前 12 位 | 目标物理池段 | 实际远端读端 | 一致的 SHA-256 |
| --- | --- | --- | --- |
| `ef00cad810e3` | 节点 A，provider rank 1 | 节点 B，D0 rank 2 | `f8c326258f580f178eeb74ba1f3eadcf840378178c74fb63aae6dcf54b9316a0` |
| `9bd1962a169d` | 节点 B，provider rank 0 | 节点 A，独立 NPU 读探针 rank 4 | `68a4c40111c1030e6b5b2fc54ebdbaaf27921f0b59a6587dc36498dd009aec6a` |
| `5d87f8a3b906` | 节点 B，provider rank 0 | 节点 A，独立 NPU 读探针 rank 4 | `7a5714bf53b1759538b4bdfa6477db78b746d3328f93a4d8c8dd08c55ee659d5` |

Motor 的 P0 重启操作成功更换引擎进程，EngineCore PID 从 534 变为 3157。随后两个角色容器先收到 Docker TERM，约 10 秒后被 KILL，均以 137 退出，Docker 未记录 OOM。两个独立 LocalService 也随容器退出，无法在要求的进程存活条件下执行重启后原 key 回读。Docker 停止的触发者未证实。170-token 对照在独立空池启动阶段再度遇到容器退出，请求未提交。另一对 A5 节点在标准入口冷启动时也未完成验证，其中一侧记录同卡监听端点端口冲突，`HcommChannelCreate` 返回 4。P、D 跨机布置仍保留各节点上的本地 provider/proxy 关系。A/B 成功样本也有一块写入 P0 所在节点的 provider 池段，随后从 B 读回。

原始跨机节点对也有一次纯 `device_urma` 的 417-token 试验，P0 rank 2 对两个目标 rank 的批次出现 `syncRet=107020`。那个批次同时包含本机和对端池段，现有归档无法将该错误收窄到某一条链。该节点对的 170-token 独立空池已完成一次向 D 侧池段的写入及推理响应，仍缺对端原 key 字节回读和独立重启验证。


### 跨机 PEER2PEER 复测

在另一套 CANN 9.3.0 环境中，按实机 `atlas_850_2.json` 显式双向配置 P/D 的 HIXL `PEER2PEER` 端点。独立探针从对端 NPU 读回 64 KiB，SHA-256 与写端一致。基础镜像中的 MemFabric 和 MemCache 1.3.0 仅用于启动对照，正式冷池使用同表所列提交构建的 MemFabric `1.5.0+b657` 和 MemCache `1.5.0+b131`，并核验了容器内 A5 kernel 和进程的动态库映射。

运行时 Motor 3.3.0 在 950DT 上将标准入口的 standalone 强制切换为 inprocess。为复测指定拓扑，直接使用这个版本的 Motor LocalService worker，在两个节点各起一个 provider，并以独立的 vLLM proxy 使用纯 `device_urma`。每台机器的 proxy 与 provider **实际打开同一张物理卡**，两轮的 MemFabric 都选择 `UBC_CTP`。两个 provider 均为 ACTIVE，共 4 GiB 容量、实际占用为零，池中没有模型 key。两次冷启动均出现以下顺序。

| 角色 | MemFabric proxy → 本机 provider | 首个可证实中断 |
| --- | --- | --- |
| P0 | rank 3 → rank 0 | 导入本机 provider 的端点时返回 `ParsePrivateDataToEndpointDesc match count=0`，随即撤销此前已为跨机 provider rank 1 创建的通道 |
| D0 | rank 2 → rank 1 | 导入本机 provider 的端点时返回 `ParsePrivateDataToEndpointDesc match count=0` |

锁定版 Device URMA 在 UBC CTP 路径按物理对端 ID 导出端点。在 standalone 解析端点时要求 `remoteId` 匹配本机卡拓扑 ID 或通配值，并且只命中一个候选。成功样本中，拓扑按 8↔9 和 0↔6 为分卡的 proxy/provider 提供匹配端点。这个复测的实机拓扑缺少同一拓扑 ID 到自身的边，同卡的两个进程未匹配到端点。D 侧的 provider 日志也先于 D proxy 记录了同一检查失败。由于控制面条件未满足，417 和 170 两个独立空池都没有进入推理、写入和重启回读。该故障点与上面的 `PEER2NET` 成功样本以及下面单机已建链后才发生的写同步错误均可区分。 [MemFabric Device URMA 端点匹配](https://gitcode.com/Ascend/memfabric_hybrid/blob/6cf7c51b116f8f797ed21af49afe41467d75f600/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L293)

## 单机为什么会出现同卡建链

Motor 的 standalone 让有 DRAM 的 LocalService 由 NodeManager 作为独立进程管理。引擎中的 AscendStore 以 DRAM 为 0 的客户端配置初始化，取得自己的 MemFabric rank，然后加入同一个池。独立 LocalService 也取得自己的 rank 并发布实际池段。MemFabric Device URMA 在准备对端时通过 `peerRank == rankId_` 跳过自身 rank。同卡上的独立 provider rank 仍是可选对端，因而会在纯 `device_urma` 路径上尝试建立通道。 [Motor standalone 生命周期](https://gitcode.com/Ascend/MindIE-Motor/blob/460b09b744740c2df980c47e20ec1583a2f045cd/motor/node_manager/core/services/memcache/lifecycle.py#L124) · [MemFabric Device URMA transport](https://gitcode.com/Ascend/memfabric_hybrid/blob/6cf7c51b116f8f797ed21af49afe41467d75f600/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp)

单机纯 `device_urma` 样本中，P0 在物理卡 2，D0 在物理卡 3。共享的独立 LocalService 在卡 2，日志记录 `PID 651, rank 0`。P0 KV worker `PID 1401, rank 2` 调用 `HcommChannelCreate` 时明确选 `peerRank: 0`。同一通道的 session 指向 PID 651，成功日志明确记录 `localDev=2 peerDev=2`。这条实际通道连的是 P0 的 proxy 和与它同卡的 provider。只保留一个 LocalService 并继续使用纯 `device_urma` 时，这条通道依然存在。

两个冷池分别成功分配 3 块和 1 块。写入时 `WaitAndResetNotify` 提交返回 `waitRet:0`，随后 `SynchronizePreSubmittedNotifiesLocked` 的 `SynchronizeStream` 返回 `syncRet=107020`。417 与 170 两次均无块提交，池仍可见且占用为 0，D0 按原 key 读返回 `-3007`。这轮证据定位到设备同步和写完成回执，底层导致回执未完成的机制未证实。现有证据不足以判定 A5 驱动通用不支持同卡建链，或把故障归因于某个 HAL 文件。

## 单机怎样部署

### 已实测可用的配置

1. 两个引擎继续各占一张卡。启动一个独立 LocalService，给实际 provider 配置 2 GiB DRAM，P/D 客户端的 DRAM 各设为 0。三者用同一个池和配置存储，缓存传输统一设置为 `host_shm:device_urma`。测试在同一个容器中运行，P/D 看见同一个 `/dev/shm` 池导出对象；分容器编排也需要保障该导出可见、能发现同一个本地 provider。
2. 同机池段走 `HOST_SHM`。混合传输的 `MemEntityDefault::ConnectTransport` 会跳过已识别的本地 provider。实际写入和读回日志为 `localGroups=1 remoteGroups=0`，采集到的 MemFabric 原生建链日志没有出现单机纯 URMA 样本里的本地 provider 通道。 [MemFabric hybrid entity 实现](https://gitcode.com/Ascend/memfabric_hybrid/blob/6cf7c51b116f8f797ed21af49afe41467d75f600/src/hybm/csrc/entity/hybm_entity_default.cpp)
3. 给 P/D 的引擎进程分别注入互配的 `ASCEND_LOCAL_COMM_RES`。从实机 `atlas_850_2.json` 和两张卡的端点信息解析各自的 `PEER2PEER` EID、网络实例和端点 placement。P 的 `comm_id` 填本端 EID，`dst_eid` 填 D 的 EID，D 对调两项。下面是 P 的 JSON 结构，使用时替换为实机值。 [HIXL C++ API](https://gitcode.com/cann/hixl/blob/f3ff50d5f1d87038b86517da8ab327eac2bcc1d7/docs/zh/api/cpp/HIXL-interface.md)

```json
{
  "version": "1.3",
  "net_instance_id": "superpod_0",
  "endpoint_list": [
    {
      "protocol": "ub_ctp",
      "comm_id": "<P_EID_32_HEX>",
      "placement": "device",
      "dst_eid": "<D_EID_32_HEX>"
    }
  ]
}
```

手动编排保留标准 MetaService 和配置存储。其后单独启动 `MMC_LOCAL_CONFIG_PATH="$PROVIDER_CONF" python3 -m motor.node_manager.core.services.memcache.worker "$RANK_FILE"`，再启动配置了 `MultiConnector` 的两个 vLLM 引擎，启用 Mooncake 和 AscendStore。重启时仅替换 P0 vLLM。

### Mooncake 超时的原因

换用共享内存后，缓存写入与引擎重启后的原 key 回读已经能成功，早期请求仍卡在 Mooncake/HIXL 的 P→D 路径。仅传 `atlas_850_2.json` 路径的那次，原生日志仍显示解析 `atlas_850_1.json`，端点没有 `dst_eid`，`PEER2PEER` 候选为零，选中了 `PEER2NET`。D 侧 `WaitChannelConnected` 等待约 33 秒后返回 `103901`。外层超时调到 90 秒也未恢复。这两个拓扑文件在实测卡对上列出同一条物理边和端口，文件名差异不足以解释失败。可复现的配置差异是显式提供双向端点，HIXL 随即选中 `PEER2PEER` 和 `DIRECT UB_D2D`，传输恢复。

### 单机验证结果

| 独立冷池 | P→D 传输 | 只重启 P0 后的原 key 验证 |
| --- | --- | --- |
| 170 tokens，1 个完整块 | 约 1.271 s，D 推理完成 | EngineCore PID 919→3302。LocalService PID 343 / rank 0 与 D rank 2 不变。D 回读 1 块，摘要相同，2 GiB 总容量及 14 MiB 占用可见 |
| 417 tokens，3 个完整块 | 约 1.456 s，D 推理完成 | EngineCore PID 935→2904。LocalService PID 343 / rank 0 与 D rank 2 不变。D 回读 3 块，摘要全部相同，2 GiB 总容量及 42 MiB 占用可见 |

417-token 的原 key 标识及重启前后相同的 SHA-256 如下。回读发生在重发同一前缀之前。

| key 中块哈希的前 12 位 | 一致的 SHA-256 |
| --- | --- |
| `33c15cf6c03e` | `b384fa9157e65caff4c6b9be24484dab892ec665bb1458b60734d1b5a768f76c` |
| `9b87e96b2efc` | `59ed522c660e0b9cf4d87d7912db8cfa2b19b27f9b6e6300a7709e4f5befee59` |
| `1bbfbd575396` | `abf22c8c1848a60ec82372f68c517387778d7cc0c017f6958120e1ce6a69beca` |

### 接回 Motor 标准入口需要的改动

1. 给单机 standalone 增加明确配置。仅在 P、D 确认位于同一物理主机、共用同一 DRAM 池和 SHM 导出、worker/provider 协议一致时，允许 `host_shm:device_urma`。当前 `standalone.py` 会校验两份配置均为纯 `device_urma`，并拒绝 NodeManager 环境里的 `endpoint_list`。跨机配置可以继续通过原有校验。 [Motor standalone 校验](https://gitcode.com/Ascend/MindIE-Motor/blob/460b09b744740c2df980c47e20ec1583a2f045cd/motor/node_manager/core/services/memcache/standalone.py#L42)
2. 让两个角色引用一个由单一节点级所有者管理的 LocalService。所有者负责创建、退出和故障恢复；另一个角色等待同一个 provider 就绪，只启动自己的引擎。把引擎重启和 LocalService 生命周期分开，保留 provider PID、启动时间、rank 和元数据。 [Motor standalone 生命周期](https://gitcode.com/Ascend/MindIE-Motor/blob/460b09b744740c2df980c47e20ec1583a2f045cd/motor/node_manager/core/services/memcache/lifecycle.py#L124)
3. 在原生引擎启动层按角色注入完整的 HIXL 端点资源。在启动前校验同一个网络实例、实机卡号对应的 EID，以及 P/D 双向 `dst_eid`。NodeManager 和 provider 保留自己的资源配置。通过两套独立空池复验本地池 `HOST_SHM`、P/D `DIRECT UB_D2D`，再验证 P0 独立重启后的完整块和容量。 [Motor 原生引擎启动](https://gitcode.com/Ascend/MindIE-Motor/blob/460b09b744740c2df980c47e20ec1583a2f045cd/motor/node_manager/core/services/native_engine/service.py#L202)

这三项是对当前 Motor 的实现建议，尚未作为 Motor 代码变更实施或在标准入口复测。单机已验证的是等价的显式编排。

## 判定与取证位置

| 场景 | 417 token | 170 token | 最早可证实的故障或取证缺口 |
| --- | --- | --- | --- |
| 跨机 A/B，Motor 标准入口，纯 `device_urma`，本机 proxy/provider 实际分卡 | 证据不足 | 阻塞 | 417 首轮端到端推理和对端三块摘要已通过。P 引擎独立重启后，Docker 停止角色容器，丢失 LocalService 存活前提。170 冷池未送请求 |
| 跨机 `PEER2PEER`，独立 LocalService，MemFabric 和 MemCache 1.5.0 | 失败 | 失败 | 两个冷池都在 proxy 导入各自同卡 provider 端点时命中 0 项，未发送请求 |
| 原始跨机节点对，纯 `device_urma` | 失败 | 证据不足 | 417 在 P0 rank 2 写回执同步时返回 `107020`。170 写入并推理成功，缺少原 key 字节回读及重启后的验证 |
| 跨机 C/D，Motor 标准入口，纯 `device_urma` | 失败 | 阻塞 | D 侧 `HcommChannelCreate` 同卡监听端点冲突，P 侧引擎初始化退出。170 未获得所需空闲卡 |
| 单机 U，一个 provider，纯 `device_urma` | 失败 | 失败 | P proxy rank 2 → provider rank 0 同卡通道建成，写入在 `syncRet=107020` 中断 |
| 单机 S，一个 provider，`host_shm:device_urma`，显式 `PEER2PEER` | 通过 | 通过 | D 在仅 P0 重启后按原 key 读取完整块，逐块摘要相同 |

用于复核的证据保留在本地实验归档。跨机以 `bind/data/trace-417/p0-write.jsonl`、`p-remote-before-result.json`、`d0-before.json`、重启前后快照和 Docker events 为主。单机纯 URMA 的 `cases/ub417-one-provider/p-engine.initial.log` 第 946～952 行记录建链，第 2997 行记录写完成同步失败；`cases/ub170-one-provider/p-engine.initial.log` 第 2453 行记录同阶段失败。共享内存与 HIXL 证据保存在 `topo8502-170`、`peer2peer-170hex` 和 `peer2peer-417hex` 用例中。仅指定 topo 路径的原生超时位于 `slog/topo8502-170/engine/debug/plog/plog-928_20261206020258101.log` 第 108875 行，D0 rank 2。通过样本的块级证据见 `evidence/verified-results.jsonl`。公开报告省略了主机地址、实际 EID 和原始日志。
