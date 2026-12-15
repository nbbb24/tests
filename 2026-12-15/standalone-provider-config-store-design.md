# BM 独立部署统一重构设计｜复用融合部署的 Config Store、Transport 与 DataOperator

**设计提案 · 2026-12-15**　基于 [Ascend/memfabric_hybrid master · e217ef3de](https://gitcode.com/Ascend/memfabric_hybrid/commit/e217ef3dee7308a3ff6579f1c843070e4f59a33b)（与最新 `upstream/master` `88af8fa72` 在 `src/hybm` 与 `src/smem/csrc` 源码完全一致）。本文给出将独立部署（Provider / Proxy）与融合部署**彻底整合为同一套代码**的目标架构、源码级核查结论、拟删文件清单与分阶段验收计划。文件删除均为拟议变更，尚未关联实施 PR 或 Issue。

---

## 1. 核心理念：能复用的全部复用，只保留最小真差异

此前独立部署在 `src/hybm/` 中并行维护了 **26 个专用源码文件（约 6,046 行）+ 3 个专属 UT 文件（约 1,214 行）**，并在 Entity、Transport、DataOperator、MM 段中侵入了大量 `providerServer_` / `providerPeerClient_` / `isProxy` / `standalone_` 分支。

逐层核对源码后，独立部署与融合部署之间**绝大部分能力完全相同**，真正不可消除的固有差异只有 3 条：
1. **角色容量差异**：零容量 Proxy 不贡献本地内存（`localDRAM == 0 && localHBM == 0`），Config Store 已有按容量推导 `PROXY/PROVIDER` 的链路剪枝，**直接复用**。
2. **单 Provider 进程多卡**：融合部署是 `1 进程 = 1 张 NPU`，独立部署允许一个 Provider 进程绑定本机多张 NPU 共享同一块 DRAM 池。
3. **同机 SHM + 跨机网络组合**：同机 Proxy 访问本地 Provider 共享内存池，跨机 Proxy 走网络传输。

**除了这 3 条真差异之外，控制面信息交换、传输层建链、数据面拷贝全部统一复用融合部署的同一套代码，不再新造独立部署专属的控制协议、握手 API 或拷贝旁路：**

```text
控制面    SMEM BM  ←──── 复用现有 Config Store（JOIN / ADD / ESTABLISH / REMOVE） ────→  SMEM BM
          （0 新增 ControlOp，0 新增 hybm_handshake_* 协议接口，稳态读写 0 Store 流量）
              │                                                                              │
资源与选卡 HYBM Entity（Export/Import 兼容扩展多卡列表 + 双端对称确定性选卡，算得同一对卡）   HYBM Entity
              │                                                                              │
拷贝层    HostComposeDataOp → DataOpDeviceRDMA / DataOpDeviceURMA / DataOpHostRdma / LocalCopy
          （Proxy 拷贝与 A2/A5 Provider 间 KV 迁移拷贝 100% 走同一套 DataOperator，消除 Entity 拷贝旁路）
              │                                                                              │
传输层    ComposeTransportManager（多卡 Provider 用极薄的多卡 TransportManager 适配器透明路由）
            ├── RdmaTransportManager + JoinableRanksQpManager（解除单卡硬编码后统一复用）
            ├── DeviceUrmaTransportManager（统一 rankId > peerRank 角色与收敛 standalone_ 分叉）
            └── HcomTransportManager（吸收 ExplicitConnect / ioGate_，融合与独立共用）
```

### 为什么不需要在 Config Store 新造一套 7 阶段握手协议？

上一版方案曾提议在 Config Store 新增 `CONTROL_TRANSPORT_HANDSHAKE` 的 7 阶段状态机（`HELLO / OFFER / READY / ACK / DRAIN / QUIESCED / ABORT`）和 6 个新 HYBM 握手 API。但重新核对两套旧控制服务源码后发现，**那套点对点握手并不是必需的**：

1. **RDMA 选卡本身就是纯确定性函数**：[`RdmaProviderControlServer::SelectDevice`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L291-L327) 逻辑仅为“活跃卡中优先选 `phyId == proxyPhyId`，否则按 `(proxyRank + offset) % activeCards.size()` 回退”。
2. **URMA 选卡与兼容性判断同样完全对称且确定**：[`DeviceUrmaTransportManager::CanConnectPeer`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L904-L916) 只检查双方 `privateData` 里的 `protocol` 一致和 `localIds` 交集，两端对称；[`UrmaProviderControlServer::SelectCard`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L224-L235) 也是“同 `phyId` 优先，否则按 `rank` 取模”；而且 [`PrepareOffer`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L254) 调用 `manager.Prepare(prepare)` 时甚至用的是默认 `channelPort = 0`，根本不需要动态协商端口。
3. **Host RDMA 本来就是 1 轮 `JOIN/ADD`**：Provider 只有 1 个 Host 端点和 1 份池 key，不需要二次握手。
4. **退组排空可复用现有 `CONTROL_REMOVE_FROM_WHITELIST / ACK`**：[`Checkout`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L369-L396) 本就会向所有已连 peer 发送 `REMOVE` 并回收 `REMOVE_ACK`，只需让 `Leave` 有界等待这轮已有的 `REMOVE_ACK`（对融合部署同样有益），无需另造 `DRAIN/QUIESCED` 协议。

因此：**Provider 在现有 `JOIN`（`baseInfo/externalInfo`）里直接携带本机健康可用卡列表（8 卡仅数 KB，远小于 `MAX_VALUE_SIZE = 64 MiB`），两端收到现有 `ADD` 后各自执行同一确定性选卡函数，算出完全相同的卡对，随即直接走融合的 `ESTABLISH → Prepare → ConnectRank`。**

---

## 2. 四层复用方案详解

### 2.1 交换信息：100% 复用 Config Store 现有 `JOIN → ADD → ESTABLISH → REMOVE`

#### 扩展现有交换结构（单卡完全兼容融合部署）
目前 [`ExportEntityExchangeInfo`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L573-L616) 仅导出 1 份 `(phyDevId, nic, transportPrivateData)`，切片仅导出 1 份 `SliceExportTransportKey`。将其做轻量向后兼容扩展：
- **单卡进程（融合部署、Proxy、Host RDMA、单卡 Provider）**：`extraCards` 为空（`extraCardCount == 0`），字节布局与融合部署完全一致；
- **多卡 Provider（N > 1 张可见 NPU）**：
  - 在 `JOIN` 前完成各卡 `OpenDevice` 与池注册（RDMA 通过 `RaRdevGetPortStatus` 仅纳入 `ACTIVE` 端口的卡）；
  - `EntityExportInfo` 尾部附带每张活跃卡的 `{phyDevId, nic, transportPrivateData}`（其中第 0 张复用主字段，其余 `N-1` 张作为追加列表）；
  - 池切片导出时附带每张活跃卡对应的 `{phyDevId, memKey}`（含该卡映射的 DVA、`rkey`、notify 地址/key）。

#### 双端对称确定性选卡纯函数（0 网络往返）
两端在收到现有 `ADD` 回调完成导入后，各自已同时持有本端与对端的活跃卡列表，直接调用同一个无状态纯函数 `SelectMatchedCards(localCards, localRank, remoteCards, remoteRank)`：

| 组合 | 选卡规则（两端独立计算，结果严格一致） | 建链方式 |
| --- | --- | --- |
| **1 卡 vs 1 卡**（融合部署 / Host RDMA / 单卡 Provider） | 直接 `(localCards[0], remoteCards[0])` | 融合原生 `Prepare + ConnectRank` |
| **1 卡 Proxy vs N 卡 Provider**（Device RDMA / URMA） | ① 若为 URMA，先用对称的 `CanConnectEndpoints(card.privateData, proxy.privateData)` 筛出候选集；RDMA 直接用 `activeCards`；<br>② 候选集中存在 `card.phyDevId == proxy.phyDevId` 则选它；<br>③ 否则取 `candidates[proxyRank % candidates.size()]`。 | Proxy 用选中的 Provider 卡描述 `Prepare`；Provider 在被选中的那张卡实例上用 Proxy 描述 `Prepare`；双方按融合 `ConnectRank` 建链 |
| **N 卡 Provider A vs M 卡 Provider B**（A2 Device RDMA + A5 Device URMA KV 迁移） | 取规范序 `(lowRank, highRank) = (min(A, B), max(A, B))`：<br>① **优先同平面（同 `phyDevId`）**：筛出双方都活跃且兼容（URMA 需满足 `CanConnectEndpoints`）的共同 `phyDevId` 集合 `common`，取 `common[(lowRank + highRank) % common.size()]`（确保 A2 同平面 RoCE 交换机可达且多对 Provider 迁移散列到不同卡，不挤占卡 0）；<br>② **无共同 `phyDevId` 时回退**：`lowRank` 取首张存在兼容对端卡的活跃卡 `cardLow`，`highRank` 从兼容候选集中取 `candidates[lowRank % candidates.size()]`。 | 双方在 `(cardLow, cardHigh)` 上建立**同一条双向通道**（Device RDMA 为融合 HCCP 全双工 RC QP，Device URMA 为融合 `rankId > peerRank` 双向 URMA channel），双方均可发起 G2G Push（写）/ Pull（读）迁移拷贝，彻底消除 `providerPeerClient_` 与重复双链 |

#### 动态故障卡与退组排空如何不引入重型状态机
1. **运行中单卡故障切换**：沿用 GM 现有[周期链路探测 `CONTROL_QUERY_LINK_STATE`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L507) 和重连机制。当 Provider 某张卡端口掉线导致链路降级或建链/IO 失败时，Provider 刷新 `activeCards[]` 并重新 `JOIN`（或利用成员状态更新），受影响 peer 自动按确定性选卡切到新卡重建——与融合部署故障恢复模型一致。
2. **优雅退组排空（复用现有 `REMOVE / REMOVE_ACK`，融合与独立共享）**：
   - `Leave` 发送现有 `CONTROL_LEAVE` → GM 向所有 `connectedPeers` 下发现有 `CONTROL_REMOVE_FROM_WHITELIST`；
   - 对端收到 `REMOVE` 后执行 `hybm_remove_imported` → `TransportManager::RemoveRanks`（**URMA 复用已有 [`BeginRankDrain / IsRankDrained`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L818)，RDMA/HCOM 在 `ioGate_` / `rankMutex_` 下等本端在途 IO 结束并撤销 QP/channel**），完成后回复现有 `CONTROL_REMOVE_FROM_WHITELIST_ACK`；
   - GM 收到所有 peer 的 `REMOVE_ACK` **或达到严格有界超时（默认 5s，防止慢节点/崩溃节点阻塞退组）** 后响应 `CONTROL_LEAVE`；退组端卸载前仍检查 [`CleanupComplete`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L244)，若硬件仍无法确认完全静止则由 `RetainUnreleasedTransport` 兜底保留映射。
3. **先修复 GM 拓扑解析 2 字节偏移缺陷**：
   - [HYBM 写入顺序](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L525)为 `magic, rankId, phyDevId, nic, layerCount`（[字节追加](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_ex_info_transfer.h#L183)），但 [GM 的 `ParseRankLinkMetadata`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L65) 在 `rankId` 后多读了一个 16 位 `role`（实际 `role` 在 [`PackJoin`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L362) 外层），导致 `layerCount` 从偏移 80 读成 `4,194,304` / `262,144` 而触发降级。同时 [`CheckIn`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L228) 首次 `ShouldLink` 前未调 `UpdateRankLinkInfoLocked`，且[同机掩码](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L41)需兼容无 `HOST_SHM` 的同机纯 RDMA 模式不被误剪。

---

### 2.2 建链层：三协议统一复用融合 `TransportManager`

#### 消除 `ProviderService`：用极薄的“多卡 `TransportManager` 适配器”统一对外接口
多卡 Provider 不再另建与 `TransportManager` 平行的 `ProviderService` / `*ProviderControlServer` 体系，而是提供一个轻量的 `MultiDeviceTransportManager : public TransportManager`（约 150~200 行，协议无关）：
- 内部持有 `vector<shared_ptr<TransportManager>> cards_`（每张可见卡一个标准的融合 `RdmaTransportManager` 或 `DeviceUrmaTransportManager`）与 `unordered_map<uint32_t, size_t> peerToCard_`；
- `RegisterMemoryRegion`：遍历各卡注册同一块 DRAM 池（收集每卡的 `memKey`）；
- `Prepare / ConnectRank / RemoveRanks / ReadRemote* / WriteRemote* / TransferRemoteBatchAsync / Synchronize / GetConnectedProtocols`：按 `peerToCard_[rankId]` 直接路由到对应单卡的融合 `TransportManager`；
- 对上层 `MemEntityDefault` 和 `HostComposeDataOp` 而言，**单卡与多卡完全透明，只存在唯一的 `transportManager_` 成员**，`providerServer_` 和 `providerPeerClient_` 彻底删除。

#### 各协议融合复用所需的最小改造

##### 1) Device RDMA → 统一复用 `RdmaTransportManager` + `JoinableRanksQpManager`（含 AICPU / HCOMM）
核对 [device_rdma_transport_manager.cpp](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp) 与 [joinable_ranks_qp_manager.cpp](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp)，复用融合 RDMA 前必须先解决 **8 处单卡硬编码 + 3 处边界适配 + 1 个硬前置验证**：

- **8 处进程级单卡硬编码改造**（否则同一进程打开第 2 张卡会直接串用第 0 张卡资源）：
  1. [`OpenDevice`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L93)：不再无条件调 `GetDevice(&userId)` 忽略参数，优先绑定 `options.deviceId` 并记录实例自己的 `userDeviceId_` / `logicDeviceId_`；
  2. [`OpenTsd`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L639)：`static bool tsdOpened` → 按 `deviceId` 的进程级受保护表 + 引用计数；
  3. [`RaInit`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L658)：`static bool raInitialized` → 按 `deviceId` 记录状态，取消每卡固定 `sleep_for(3s)` 串行等待（仅冲突重试时退避）；
  4. [`RetireDeviceIp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L685-L686)：`static bool deviceIpRetired / static in_addr retiredIp` → 按 `deviceId` 缓存各自 RoCE IP；
  5. [`RaRdevInit`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L731)：`static void *storedRdmaHandle` → 按 `deviceId` 共享 rdev 句柄，吸收“自有 vs 借用 HCCL rdev”的所有权释放规则（从而删除 `RdmaProviderDeviceContext` 及其 `friend` 声明）；
  6. [`notify_`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L68)：`static thread_local HybmStreamNotifyPtr notify_` → 按 `(managerInstance / logicDeviceId)` 隔离的线程本地缓存；
  7. [`RemoteIO`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L806)：`GetThreadHybmStream(HybmGetInitedLogicDeviceId())` → 改用当前实例自己的 `logicDeviceId_`；
  8. [`ConvertHccpMrInfo`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L918)：同一 `hostAddr` DRAM 池在多卡上映射出不同 `DVA`，不能写入全局单例 `HybmVaManager`；支持 `RegisterMemoryRegion` 传入本卡已映射 `dva`，由本卡 `registerMRS_` 独立保存 `hostVa → regAddress(DVA)`。
- **3 处融合边界补齐**：
  1. [`OpenDevice`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L82) 删除拒绝 `HYBM_DOP_TYPE_HOST_SHM` 的拦截（Compose 只向设备传输层传设备协议位）；
  2. [`WaitQpReady`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L363) 改为等待实际已 `Prepare` 的 peer 集合，不能因零容量 Proxy 的 `ranksMRs_` 为空而漏等；同时在同 rank 重建前清理旧 MR 与 notify（避免[同地址被跳过](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L958)）；
  3. 补齐 `RdmaTransportManager::GetConnectedProtocols` 实时查询（查询底层 QP 真实状态）；发布 NIC 前完成 RA 监听以确保回传实际端口（防止端口占用递增导致失配）；保留 AICPU 初始化失败回退 native 语义。
- **硬前置验证（Gate 0）**：[`JoinableRanksQpManager::FillHccpTag`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L965-L980) 目前在 BM 场景用固定 `BM_TAG`，但 RA 白名单按 `(remoteIp, tag)` 匹配（注释本身就说明 `TRANS` 场景因同 IP 多实例才拼入了 `serverIp:port`）。同机独立部署下 Proxy 与 Provider 可绑定同卡/同 IP，需将 `BM` 场景同样改为按 `(serverIp, serverPort)` 或 `(minRank, maxRank)` 构造唯一 tag，并在 **A2 真机完成同卡跨进程融合 HCCP 双向建链与读写 PoC**，通过后再启动旧 RDMA 代码删除。

##### 2) Device URMA → 统一复用 `DeviceUrmaTransportManager`
- **彻底统一主被动角色与端口**：去掉 [`BuildPeerChannelDesc`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2126-L2128) 中的 `standalone_ ? !passive_ : rankId_ > peerRank` 和动态 `channelPort` 分叉，融合与独立部署统一按 `rankId_ > peerRank` 决定 `CLIENT/SERVER`，使用融合原有端口逻辑；
- **收敛约 30 处 `if (standalone_)` 分支**：把 `BeginRankDrain / IsRankDrained`、`unregistering` 保护、异常不误删资源、多 endpoint 匹配沉淀为 `DeviceUrmaTransportManager` 的统一默认行为，删除 `EnableStandaloneLifecycle`、`standalone_`、`passive_`；
- **合并按卡生命周期**：将 `UrmaProviderDevice` 中“打开指定卡 + ACL 上下文切换与 HCCL 刷新 + 清理失败保护”直接并入 `DeviceUrmaTransportManager`（每实例持有本卡 `aclContext_` 并在进入设备调用时通过轻量 RAII guard 切换）。

##### 3) Host RDMA → 统一复用 `HcomTransportManager`
- 将 [`StandaloneHostRdmaTransportManager`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/host/standalone_host_rdma_transport_manager.cpp) 仅有的 4 处增强（`ReconnectMode::EXPLICIT` 连接策略、`ioGate_` 拷贝保护、`brokenChannels_` 延迟回收、`GetConnectedProtocols` 实时查询）直接合入 [`HcomTransportManager`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.h#L62)，删除 `StandaloneHostRdmaTransportManager`、`HostRdmaProviderService`、`isProxy` 分支以及 `DataOpHostRdma` 的 `dynamic_cast`。

---

### 2.3 拷贝层：100% 统一走融合 `DataOperator`

核对源码发现，Proxy 侧所有协议目前已经走 `HostComposeDataOp`，唯一绕开 `DataOperator` 的只有两处，本次一并收口：

1. **A2（Device RDMA）+ A5（Device URMA）Provider ↔ Provider KV 迁移统一收口进 `DataOperator`**：
   - 删除 [`InitDataOperator`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L2134-L2137) 中“Provider 不创建 `dataOperator_`”的跳过逻辑，以及 [`CopyData`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1455) / [`BatchCopyData`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1503) 中的 `if (auto *provider = GetUrmaProvider())` 旁路；
   - Provider 同样初始化 `HostComposeDataOp`（持有统一的 `transportManager_`），本地池 DRAM 在分配阶段已写入 [`HybmVaManager`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L230-L231)（`GVA → HVA`，`Local` 归属）并逐卡注册 MR：
     - **A2 Device RDMA 迁移**：直接复用 [`DataOpDeviceRDMA`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L403-L408) 已有的单笔 `CopyGH2GH`（`SafePut`/`SafeGet`）和批量 [`BatchCopyGH2GH → BatchCopyG2G`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L1555-L1582)，同时支持 Push（写）与 Pull（读），命中 `QueryHasRegistered` 走零拷贝直通（开启 AICPU 时自动复用 `DeviceRdmaAicpuTransportManager` 批量加速；显式开启 `MF_HYBM_RDMA_USE_HCOMM=1` 时注意同步满足或放宽纯已注册路径的 `MF_HYBM_RDMA_SWAP_SPACE_SIZE` 校验）；
     - **A5 Device URMA 迁移**：直接走 `HostComposeDataOp → DataOpDeviceURMA → MultiDeviceTransportManager → 对应卡 DeviceUrmaTransportManager`；
   - 更新 [`SmemBmEntry::CheckProviderCopy`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L487-L498)，从仅放行 `HYBM_DOP_TYPE_DEVICE_URMA` 扩展为放行 **`HYBM_DOP_TYPE_DEVICE_RDMA | HYBM_DOP_TYPE_DEVICE_URMA`** 的同步 `HYBM_GLOBAL_HOST_TO_GLOBAL_HOST` 单笔与批量拷贝（本轮暂不放开 Host RDMA Provider 间迁移，继续由入口拦截），不再在传输层或控制服务里另写 `DataCopy / BatchDataCopy / SubmitPeerBatch`。
2. **清理 DataOp 层的类型强转与 MM 段拷贝旁路**：
   - 删掉 [`hybm_data_op_device_urma.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L38) 中 `UsesProxy()` 与 `CopyWithSwap()` 对 `UrmaProxyTransportManager` 的 `dynamic_pointer_cast`，直接通过 `TransportManager` / `DeviceUrmaTransportManager::CurrentThreadPendingCount()` 保持未完成 IO 对中转缓冲区的生命周期持有；
   - 删掉 [`hybm_data_op_host_rdma.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L38) 中 `standaloneTransport_` 强转，改用 `HcomTransportManager` 统一加锁；
   - 将目前塞在 MM 段 [`hybm_conn_based_provider.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L272) 里、被 [`HostComposeDataOp::BatchDataCopyByGroup`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L301-L309) 回调的 `TryLocalUrmaBatch` 迁入 `DataOperator`（`HostComposeDataOp` / `HybmLocalCopyWrapper`），让 MM 段回归纯粹的内存管理职责。

---

### 2.4 内存段（MM）：共享内存池收敛复用 `HybmHostShmSegment` 能力

[`hybm_conn_based_provider.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_provider.cpp)（823 行）与 [`HybmHostShmSegment`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_host_shm_segment.h#L47) 重复实现了 `/dev/hugepages`、`/dev/shm` 与 `memfd_create(MFD_HUGETLB)`（`/proc/<pid>/fd/<fd>`）的共享内存建池与映射。收敛方式：
1. **抽取公共共享内存池工具 `HostShmPool`**：统一实现 memfd / hugetlbfs / `/dev/shm` 分配、NUMA 策略、对端打开与重启 inode 校验，供 `HybmHostShmSegment` 和“同机 SHM + 跨机网络”场景共用；
2. **统一“同机 SHM + 跨机网络”段语义**：当 `dataOpType` 包含 `HOST_SHM` 时，同机 rank 映射共享池、跨机 rank 记录远端 GVA 窗口，无需区分融合还是独立部署；去掉 `HYBM_DRAM_PROVIDER`、`ImportEntryKind::{ProviderPool, IgnoredProxy}`、`HybmIsHostProviderSlice`、`IsHostCombo / IsHostProvider / IsHostProxy`、`CopyGroupClassifyContext::hostProxy` 等双轨标记；
3. **分步落地以控制风险**：在阶段 1~4 完成控制面、Transport、DataOperator 统一并删除 25 个文件后，阶段 5 独立收敛 MM 段并删除 `hybm_conn_based_provider.cpp`（同步删掉无生产调用的死代码 `OpenProviderShmWithRetry`）。

---

## 3. 拟删文件全清单（26 个源码文件 + 3 个专属 UT 文件）

全仓 `src/hybm/` 下所有含 `proxy` / `provider` / `standalone` 的 26 个文件（约 6,046 行）全部纳入分阶段删除，**最终不保留任何独立部署平行的控制服务或 Proxy Transport**：

### 3.1 Device 控制面、Proxy Transport 与私有协议（15 个文件，~3,930 行）

| 文件 | 原职责 | 统一后的替代归属 |
| --- | --- | --- |
| [`rdma_proxy_transport_manager.{h,cpp}`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp) | DirectLink、注册表、AICPU 批量提交与同步 | 融合 `RdmaTransportManager` / `DeviceRdmaAicpuTransportManager` |
| [`urma_proxy_transport_manager.{h,cpp}`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp) | URMA 控制线程、Link 状态与转发读写 | 融合 `DeviceUrmaTransportManager` |
| [`rdma_provider_control_server.{h,cpp}`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp) | TCP 监听、选卡、手工交换 QP/MR | `JOIN/ADD` 扩展 + 确定性选卡 + `MultiDeviceTransportManager` |
| [`urma_provider_control_server.{h,cpp}`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp) | TCP 监听、选卡、排空线程、A5 G2G 拷贝 | `JOIN/ADD` 扩展 + `MultiDeviceTransportManager` + `DataOpDeviceURMA` |
| [`provider_control_io.{h,cpp}`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/common/provider_control_io.cpp) | 自建 TCP socket 建连/收发/URL 解析 | Config Store 现有通道 |
| [`rdma_provider_link.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_link.h) | RDMA 私有 TCP 握手帧与 TypicalQp 转换 | 融合 `JoinableRanksQpManager` 底层建链 |
| [`urma_provider_protocol.{h,cpp}`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp) | URMA 私有 6 类 TCP 消息编解码 | Config Store 现有 `JOIN/ADD/REMOVE` |
| [`rdma_provider_completion.{h,cpp}`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_completion.cpp) | 独立 fence read + notify 完成机制 | 融合 `RdmaTransportManager` 通知源与 `Synchronize` |

### 3.2 Device 专属设备封装（5 个文件，~1,080 行）

| 文件 | 原职责 | 合并去向 |
| --- | --- | --- |
| [`rdma_provider_device.{h,cpp}`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.cpp) | 按卡 HCCP rdev/MR 封装及手工 QP/WR 提交 | 按卡 rdev 共享与自有/借用释放语义并入 `RdmaTransportManager` |
| [`urma_provider_device.{h,cpp}`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp) | 单卡 `DeviceUrmaTransportManager` 包装与上下文切换 | 并入 `DeviceUrmaTransportManager` |
| [`provider_device_context.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/common/provider_device_context.h) | `UrmaProviderContext` / `RdmaProviderDeviceContext` | URMA 保留轻量 RAII guard 到内部头，RDMA 删除 `friend` 声明与独立上下文 |

### 3.3 Host RDMA 独立外壳与 `ProviderService` 抽象（5 个文件，~399 行）

| 文件 | 原职责 | 合并去向 |
| --- | --- | --- |
| [`standalone_host_rdma_transport_manager.{h,cpp}`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/host/standalone_host_rdma_transport_manager.cpp) | `HcomTransportManager` 薄子类（`EXPLICIT`、`ioGate_`、`brokenChannels_`） | 直接并入 `HcomTransportManager` |
| [`host_rdma_provider_service.{h,cpp}`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.cpp) | 包装 `StandaloneHostRdmaTransportManager` 适配 `ProviderService` | 统一复用 `ComposeTransportManager` + `HcomTransportManager` |
| [`provider_service.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/common/provider_service.h) | 独立于 `TransportManager` 的控制服务抽象 | 被 `MultiDeviceTransportManager : public TransportManager` 彻底替代 |

### 3.4 内存段重复实现（1 个文件，823 行）与专属 UT（3 个文件，~1,214 行）

- [`hybm_conn_based_provider.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_provider.cpp)：抽取公共 `HostShmPool` 复用 `HybmHostShmSegment`、迁出 `TryLocalUrmaBatch` 到 `DataOperator` 后删除。
- 专属 UT（迁移有效断言至融合测试集后删除）：
  - [`provider_rdma_path_test.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp)
  - [`rdma_provider_completion_test.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp)
  - [`provider_urma_path_test.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp)

---

## 4. 同步清理的公共模块残留与需保留部分

### 同步清理的侵入代码
- **Entity**：删除 [hybm_entity_default.{h,cpp}](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.h) 中的 `providerServer_`、`providerPeerClient_`、`InitProviderService`、`PrepareDeviceProviderLinks`、`ConnectProviderPeers`、`PrepareProviderPeerOptions`、`RemoveProviderRanks`、`QueryProviderLinkStates`、`ProviderReachTypes`、`ReleaseProviderTransport`、`GetUrmaProvider`、`ProviderCopyOptions`、`IsStandaloneRdmaOnly`、`IsStandaloneTransportPath`。
- **Compose & 公共结构**：删除 [compose_transport_manager.cpp](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L105) 的 3 处 `if (options.isProxy)` 工厂分支；删除 [hybm_transport_common.h](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/common/hybm_transport_common.h#L57) 中的 `TransportOptions::isProxy` 与 `TransportRankPrepareInfo::{isProvider, providerControlUrl, providerGvaBase}`。
- **底层符号与环境变量**：删除 [`LoadProviderSymbols`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.cpp#L71-L80) 中的 `RaGetQpAttr`、`RaTypicalQpModify`、`RaTypicalSendWr` 及其封装与测试桩，以及 [`rtRDMADBSend`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/under_api/vendor/ascend/ascend_api_impl.cpp#L114) 的专属封装（检查虚函数表兼容性）；下线 [`MEMFABRIC_PROVIDER_PORT`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/docs/zh/wiki/user_guide/basic_configuration/environment_variables.md#L13) 与旧 [20 个 RDMA proxy/provider 跟踪项](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/common/hybm_ptracer.h#L343)（有外部编号依赖时留占位）。

### 明确保留（不可误删）
- **Config Store 的 `PROXY / PROVIDER` 角色剪枝**：[`smem_group_manager_def.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/smem_group_manager_def.h#L32-L37) 和 [`smem_group_manager_server.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L418) 基于容量推导剪枝 Proxy↔Proxy 建链（TRANS 也共用），继续保留。
- **AICPU 共用算子与 RDMA 端口探测**：保留融合与独立共用的 `hybm_rdma_aicpu.{h,cc}`、`RaSendWrV2`、`RaQpConnectAsync` 与用于 `JOIN` 前健康卡筛选的 `RaRdevGetPortStatus`。
- **外部 API 兼容**：BM C / Python API 与部署参数不变；因 `EntityExportInfo` 扩展多卡尾部字段且下线旧 Control URL，新旧版本不混布，按组升级与按组回滚。

---

## 5. 分阶段实施顺序与验收门禁

每阶段以通过右栏门禁为进入下一阶段的条件；**未通过 Gate 0 不启动旧代码删除**。

| 阶段 | 实施内容 | 通过门禁 |
| --- | --- | --- |
| **Gate 0. 硬前置 PoC 与基线修复** | ① 修复 GM `ParseRankLinkMetadata` 2 字节偏移、`CheckIn` 拓扑更新与同机纯 RDMA 掩码；<br>② 解除 `RdmaTransportManager` 8 处单卡硬编码与 `WaitQpReady` 漏等；<br>③ 改造 `JoinableRanksQpManager::FillHccpTag` 支持同 IP 多 rank，在 A2 真机验证同卡跨进程融合 HCCP 建链。 | 真实导出字节跨模块往返测试通过；A2 单机同卡双进程融合 RDMA 双向建链（覆盖两种 rank 顺序与端口占用递增）、native/AICPU 读写与 notify 完成全部通过。 |
| **1. 整合 Host RDMA（先易后难，删 5 文件）** | 将 `ExplicitConnect`/`ioGate_`/`brokenChannels_`/`GetConnectedProtocols` 合入 `HcomTransportManager`；删除 `StandaloneHostRdmaTransportManager`、`HostRdmaProviderService`、DataOp 强转与 Host `isProxy` 分支。 | 融合与独立部署 Host RDMA（含 >4 GiB 切片、断链恢复、benchmark `host_rdma`）全量通过。 |
| **2. 统一交换格式、确定性选卡与优雅 `Leave`** | 扩展 `EntityExportInfo` / `SliceExportTransportKey` 可选多卡列表；实现两端对称的 `SelectMatchedCards`；实现薄层 `MultiDeviceTransportManager`；`Leave` 增加对现有 `REMOVE_ACK` 的有界等待（默认 5s）。 | 0 新增 `ControlOp`、0 新增握手 API；多卡 Provider 与单卡 Proxy、双多卡 Provider 均算出一致卡对；慢节点/崩溃退组在 5s 内完成不死锁。 |
| **3. 切换 Device RDMA 与 Device URMA（含 A2 + A5 KV 迁移）** | Provider 初始化 `HostComposeDataOp` 并接入 `MultiDeviceTransportManager`；URMA 统一 `rankId > peerRank` 角色并收敛 `standalone_` 分叉；放开 `CheckProviderCopy` 支持 Device RDMA + Device URMA 同步 G2G，A2/A5 Provider 间迁移统一走 `DataOpDeviceRDMA` / `DataOpDeviceURMA`，`TryLocalUrmaBatch` 迁入 `DataOperator`。 | A2 单机/多机纯 RDMA、`host_shm:device_rdma` 与 **A2 Provider ↔ Provider 双向 KV 迁移**（单笔/批量 Push/Pull、AICPU、同平面散列选卡），以及 A5 跨机 URMA 与 **A5 Provider ↔ Provider 双向迁移**（含双方同时退组、单卡端口故障重选）全部走融合 Transport 与 DataOperator 通过。 |
| **4. 删除 Device 旧代码（删 20 文件 + 3 UT）** | 删除第 3.1/3.2 节 20 个旧文件、清理 `provider_service.h`、`LoadProviderSymbols` 弃用符号、Entity/Compose/DataOp 残留分支并迁移 UT。 | 融合部署、独立部署（RDMA/URMA/Host RDMA）与 TRANS 全量回归通过；Provider 自建控制监听数 = 0；稳态读写 Store 流量增量 = 0。 |
| **5. 收敛内存段（删 `hybm_conn_based_provider.cpp`）** | 抽取 `HostShmPool` 复用 `HybmHostShmSegment` 能力，统一“同机 SHM + 跨机网络”段与地址分类，删除 `HYBM_DRAM_PROVIDER`、`ImportEntryKind` 双轨标记和 `hybm_conn_based_provider.cpp`。 | memfd、hugetlbfs、`/dev/shm` 回退、Provider 重启 inode 校验、同机+跨机混合批量拷贝全量通过。 |

### 验证命令与对照指标

同一硬件与并发条件下对照改造前后的：Join P50/P99、GM 消息量与 CPU 占用、重连耗时、线程与 FD 数量、单笔延迟与批量带宽，并校验数据一致性与完成顺序。

```bash
bash script/run_ut.sh --fast GroupManagerTest
bash script/run_ut.sh --fast JoinableRanksQpManagerTest
bash script/run_ut.sh --fast DeviceRdmaTransportManagerTest
bash script/run_ut.sh --fast DeviceUrmaTransportManagerTest
bash script/run_ut.sh --fast HcomTransportManagerTest
mfcli benchmark bm --deployment-mode standalone --protocol device_rdma --device 0
mfcli benchmark bm --deployment-mode standalone --protocol device_urma --ip "tcp://<A_IP>:12060" --device 0-2
mfcli benchmark bm --deployment-mode standalone --protocol host_rdma --ip "tcp://<A_IP>:12060"
```

### 尚待硬件确认项

1. **Gate 0（A2）**：修改 `FillHccpTag` 后，融合 HCCP `RaSocket` + `RaQpConnectAsync` 在同卡跨进程场景下能否稳定建链，以及解除 8 处单卡硬编码后单进程多卡 RDMA 并发稳定性。
2. **A2 Device RDMA 双向 KV 迁移**：双多卡 Provider 按同平面散列选卡共用单条全双工 RC QP，实测单笔/批量 G2G Push & Pull、AICPU 批量加速以及双方同时退组排空。
3. **A5 Device URMA 双向 KV 迁移**：双 Provider 在统一 `rankId > peerRank` 角色下共用单条双向 URMA channel 进行并发双向 G2G 拷贝与同时退组排空的实测表现。
4. **HCOMM RDMA 后端**：显式开启 HCOMM 时的多卡绑定、导出、就绪检查与 Provider 侧 swap 配置策略。
