# A5 standalone Provider 间按需建链与数据迁移

- **日期** 2026-12-08
- **状态** 设计提案，已完成源码核对
- **基线** Ascend/memfabric_hybrid 源仓 `master`，`892a9b6fd0deac9d182b9e3e01239bad1cfa7565`
- **相关 Issue / PR** 尚未关联

## 1. 概述

为 A5 standalone 的两个 DRAM Provider 增加按需迁移通道。上层通过 Config Store 指定源和目的 rank，Store 使用 Join 缓存定位两端，通过现有 rank 控制连接下发命令。源 Provider 主动建立 URMA 通道，按上层指定的池内范围写入目的 Provider，完成后显式关链。

**Join 已缓存控制监听地址和池描述。** 服务端可直接读取目标 rank 的缓存并下发，通常无需再跑一轮 GroupManager 元数据交换。**URMA 仍需执行现有握手。** 设备端点、目的池 MR 和完成标记描述符由所选设备在 `HELLO / OFFER` 阶段提供。

**临时链由传输层会话持有，Config Store 仅跟踪迁移请求。** 复用现有 rank 控制连接发命令，迁移连接单独确认就绪、失败和清理。默认 Join 链路、心跳、故障回调与恢复策略避免承担迁移语义。

## 2. 用例与约束

| 场景 | 首版行为 |
| --- | --- |
| 正常迁移 | 同一个 Store/BM 组内两个已 ACTIVE 的 A5 `HOST_SHM + DEVICE_URMA` Provider。由 `srcRank` 发起一次有向写入，按需关链。 |
| 数据范围 | 源进程提交源池偏移、目的池偏移和字节数。首版使用一张可达设备和一条通道。上层决定块划分、源范围何时可读及目的范围何时可对业务发布。 |
| 重复调用 | 一个有向 rank 对同时只持有一个迁移会话。建立、使用或清理中的重复创建返回忙。清理完成后可再次创建。 |
| 失败处理 | 返回明确的失败阶段。迁移可由上层重新发起，数据写入不自动重放。未确认完成的目的范围由上层处理。 |
| 兼容性 | 首版验证 TCP Config Store。HA/etcd 的 leader 转发、换届清理和混部验收单独完成后再开放。A2/A3、跨 Store、普通 BM、自动切换业务元数据由原有流程负责。 |

## 3. 现有代码与判断

### 3.1 Join 缓存了什么

| 位置 | 已核实的内容 |
| --- | --- |
| `SmemBmEntry::Join` | `baseInfo` 拷贝 `entityInfo_`，`externalInfo` 拷贝各条 `sliceInfos_`，同时上报角色。 |
| `MemEntityDefault::ExportEntityExchangeInfo` | Provider 分支将 `providerServer_->GetControlUrl()` 写入 `EntityExportInfo::nic`。常规 transport 分支才填写 `transportPrivateData`。此处的 `nic` 是 URMA Provider 的 TCP 控制监听地址。 |
| `HybmConnBasedSegment::Export` | Provider 导出的 `HostExportInfo` 带 `rankId`、`gva`、`size`、节点 `identity` 和 `HYBM_DRAM_PROVIDER` 类型。Provider 的池条目 `phyDevId` 为 0。 |
| `TcpConfigStore::Join / SendLinkStateResponse` | 客户端保存本地 `localRankInfo_`，用于查询响应回传自己的描述。它没有全组 peer 描述缓存。 |
| `SmemGroupManagerServer::CheckIn` | 服务端按 rank 存放 `rankBase_ / rankExternal_ / rankRole_`。`providerRanks_` 用 `HybmIsHostProviderSlice` 从 slice 识别 standalone 的池提供者，比仅看 `rankRole_` 更具体。 |
| `ImportEntityExchangeInfo / HybmConnBasedSegment::Import` | 收到 ADD 后，HYBM 可以把实体描述保存在 `importedRanks_`。Provider 的 DRAM Import 分支直接标记 `IgnoredProxy` 并返回，连其他 Provider 的 DRAM slice 也走这条路径。Proxy 构建的 `importedProviders_` 因此不能用作 Provider 侧迁移目录。 |

源代码。 [BM Join][bm-join] · [实体导出][entity-export] · [池导出与导入][segment] · [客户端 Join][tcp-join] · [客户端查询响应][tcp-query] · [GM CheckIn][gm-join] · [Provider slice 识别][gm-role] · [实体导入][entity-import]

普通退组和控制断连会清理对应 rank 缓存。恢复时，非周期查询响应可回填 `rankBase_ / rankExternal_ / rankRole_`，etcd 路径可从持久化恢复这些字段，再查询 rank。`MarkRankReconnected` 可以先把 rank 标为 ACTIVE，故新接口须同时确认**当前已建立的控制连接、完整的 Provider 描述和参与端实际就绪**。恢复中的描述不完整时，返回可重试状态，待现有回填完成后再建链。接收端复用 HYBM 的实体及池描述解析与校验，Store 仅下发目标的缓存副本。

源代码。 [清理][gm-reset] · [重连登记][gm-mark] · [描述回填][gm-recover] · [etcd 恢复][etcd-recover] · [控制路由][store-send]

### 3.2 现有 CONNECTED 表示什么

Join 时 `ShouldLink` 会排除 Proxy–Proxy，并检查已知拓扑和共同传输层。允许的 rank 对在 `links_` 里按两个方向进入 `EXCHANGING → EXCHANGED → CONNECTING → CONNECTED`。常规路径下发 `ADD_TO_WHITELIST`，BM 导入实体和 slice。随后 `ESTABLISH_CONNECTION` 调 `hybm_mmap` 和 `hybm_transport_connect`。现有 standalone Provider 初始化只创建 `UrmaProviderControlServer`，`transportManager_` 为空，故 `MemEntityDefault::ConnectTransport` 直接返回成功。某个 Provider–Provider 对即使在 GM 中显示 CONNECTED，也没有据此建立可发起写入的物理通道。实际 Proxy–Provider 通道由 Proxy 连接 Provider 的监听 socket 来建立。

源代码。 [拓扑判定][gm-should] · [打包白名单][gm-pack] · [ACK 状态推进][gm-ack] · [BM 回调][bm-connect] · [Provider 初始化][entity-init] · [ConnectTransport][entity-connect] · [URMA 主动握手][urma-active]

### 3.3 三处链路状态及其所有者

| 现有结构 | 用途 | 迁移设计 |
| --- | --- | --- |
| `AccStoreServer::rankLinks_ / linkRankMap_` | ACC 控制连接与 rank 的双向索引。`SendControlToRank` 通过它发命令。控制断开会触发心跳/存活名单、外部 broken handler 和 GM 断链处理。 | 仅作为命令与 ACK 的路由、发送者身份和连接代次依据。迁移 TCP socket 与 HCOMM channel 无须注册到这里。 |
| `SmemGroupManagerServer::links_ / transitions_ / activeLinks_` | 常驻链路矩阵。参与 Join 晋升、断链查询、`RetryIdleLinks` 和 etcd Flush/Recover。 | 迁移状态放在 Store 内按活跃请求计数的小表。使用单独的迁移 ACK，不送入普通 `OnControlAck`。 |
| `UrmaProxyTransportManager::links_ / UrmaProviderControlServer::sessions_ / DeviceUrmaTransportManager::remoteRanks_` | 持有 socket、选卡、通道、远端 MR 和 drain 所需状态。 | 源端独立的迁移实例复用主动状态；目的端可复用被动会话容器，给会话标注迁移用途。GM 状态查询排除迁移会话，Stop/清理仍能枚举到它。 |

普通查询使用 `MemEntityDefault::QueryDataLinkStates` 和 Provider 的 `GetPeerRanks/GetConnectedProtocols`。如果把同一个迁移 rank 直接混入周期查询，迁移会话的方向性、主动关链和 socket 关闭可能被解释成常驻链断开，随后进入 `RetryIdleLinks`。如果塞进 ACC 控制索引，临时链关闭会误触发 rank 的断连路径。隔离 GM 视图后，常驻链仍按原有机制恢复。迁移会话通过控制断连、Provider socket 状态和显式关链回收，失败交还上层。

源代码。 [ACC 注册与断连][store-ranks] · [断连通知 GM][store-broken] · [Join 晋升和补链][gm-promote] · [周期查询处理][gm-query] · [状态持久化][store-persist] · [HYBM 查询][entity-query] · [Provider 会话与 Stop][urma-stop]

## 4. 建议方案

### 4.1 控制面接口

首版从现有 Config Store 服务端句柄进入。`smem_config_store_create_server()` 已提供按 Store 定位的句柄。C API 转到 TCP Store 的 `AccStoreServer`，复用 `SendControlToRank`、`SmemMessage` 打包和客户端控制分派。GM 提供一个锁内读取两端状态及缓存的入口。读取快照与发送分开，等待 ACK 时释放 Store/GM 锁。上层若运行在独立进程，需要通过其编排服务把请求交给持有句柄的进程；现有 public C 头文件未提供通用 Config Store 客户端句柄。

源代码。 [Config Store 公共头文件][store-api] · [服务端句柄实现][store-api-impl] · [Store 控制消息入口][store-handler] · [客户端控制消息入口][tcp-handler]

下面是拟议 API，名称和参数待评审。

```c
typedef uint64_t smem_migration_link_t;

int32_t smem_config_store_create_link(smem_config_store_t store, uint32_t src_rank,
                                     uint32_t dst_rank, uint32_t timeout_ms,
                                     smem_migration_link_t *link);
int32_t smem_config_store_close_link(smem_config_store_t store,
                                    smem_migration_link_t link, uint32_t timeout_ms);

int32_t smem_bm_migrate_copy(smem_bm_t src, smem_migration_link_t link,
                            uint64_t src_offset, uint64_t dst_offset, uint64_t size);
```

| 接口 | 参数与完成语义 |
| --- | --- |
| `create_link` | 两个 rank 来自同一 Store/BM 组、互异，且参与端均为已就绪的 A5 standalone URMA Provider。`timeout_ms` 为正数，覆盖下发和握手。只有目的端 armed 且源端收到 URMA ACK 并发布 ready 后才返回 `SMEM_OK` 和非零句柄。它不做数据复制。 |
| `migrate_copy` | 在源 Provider 进程持有本地 BM 句柄，使用这条迁移链，把两个池的字节偏移和非零长度传入。同步返回传输完成或失败。句柄只在所属 Store、本次会话及源 BM 实体有效。 |
| `close_link` | 停止接收新写入并等待传输排空，按同一 ID 回收两端会话。已完成清理的旧句柄返回不存在。超时须继续追踪清理状态，句柄不得用来启动新复制。 |

返回类别沿用现有 SMEM 错误码族，覆盖参数错误、rank 不存在/暂未就绪、能力不支持、忙、超时和建链/清理失败。未发布的句柄为 0。协议中传递独立的迁移 ID，ACK 至少关联 ID、发送 rank、处理阶段和实际控制连接。Store 调用线程等待，ACC 接收回调只验包和投递；长握手、传输和 drain 不占用现有成员管理 dispatcher 的串行工作线程。

### 4.2 从建链到关链

```mermaid
sequenceDiagram
    participant App as 上层编排
    participant Store as Config Store
    participant GM as GroupManager
    participant Src as 源 Provider
    participant Dst as 目的 Provider
    App->>Store: create_link(srcRank, dstRank)
    Store->>GM: 读取两端 ACTIVE、角色及 Join 缓存
    GM-->>Store: 返回 rank 快照
    Store->>Dst: ARM(id, srcRank, deadline)
    Dst-->>Store: ARM ACK
    Store->>Src: CONNECT(id, dstRank, 目的控制地址和池描述)
    Src->>Dst: MIGRATION_HELLO(id, srcRank, 设备端点)
    Dst-->>Src: OFFER(端点、MR、完成标记、池范围)
    Note over Src,Dst: 两端复用 Prepare / WaitRankReady
    Src->>Dst: READY
    Dst-->>Src: ACK
    Src-->>Store: CONNECT ACK
    Store-->>App: 返回迁移句柄
    App->>Src: migrate_copy(link, srcOffset, dstOffset, size)
    Src->>Dst: URMA 写入并等待完成
    Src-->>App: 传输结果
    App->>Store: close_link(link)
    Store->>Src: CLOSE(id)
    Src->>Dst: 排空后发送 QUIESCED 并释放源端通道
    Src-->>Store: 源端清理结果
    Store->>Dst: DISARM / REMOVE(id)
    Dst-->>Store: 目的端清理结果
    Store-->>App: 两端回收结果
```

1. **取得快照。** 先验证两个 rank 范围、不同、ACTIVE、`providerRanks_` 命中和缓存完整，再确认两端目前有已建立的 ACC 控制连接。GM 用现有 `rankBase_ / rankExternal_` 填充目标 `RankFullInfo`。HYBM 读取其中的控制 URL 和池描述，复用实体/池的解析代码。续用旧 rank 数字的连接不能继承旧迁移 ID。
2. **目的端预备。** `ARM` 仅在本地确实启动了 URMA Provider 服务时成功，为指定的源 rank、迁移 ID 和截止时间登记一次性接入。在现有 Provider 控制协议上增加显式迁移 HELLO 类型，沿用其余帧和版本 1 普通帧的编码。目的端在选卡、导出 MR/完成标记前比对待接入项。现有普通 HELLO 保持原流程。首版无需改 Join 线格式。旧端不支持新控制命令时，处理成不支持或等待超时，撤回已 ARM 的项。
3. **源端拨号。** 为源 Provider 按需打开一个带主动生命周期的 URMA 实例，复用 `UrmaProviderDevice` 和 `UrmaProxyTransportManager` 的 active 连接流程，复用 `ParseUrl/ConnectToHost`、`ValidPoolOffer`、`Prepare`、`WaitRankReady` 和 `READY/ACK`。源端恢复选中设备的 ACL context，并用 `UrmaProviderDevice::RegisterMemory` 的映射和注册路径准备本地池。目的端继续从其已注册的被动设备中选择 `CanConnectPeer` 的卡。首版允许上层部署固定一张兼容卡，不能协商时返回不可达。现有监听服务与被动实例同时工作。
4. **传输。** 源端校验会话 Ready、所属 BM 实体和两侧范围。使用防溢出的范围判断，例如 `offset <= poolSize && len <= poolSize - offset`。本地地址使用已注册的池 HVA 加偏移，由 transport 修正为 device VA。远端地址使用主动实例导入 MR 时采用的逻辑基址加偏移，和 `UpdateMemoryKey` 的基址一致。首版可直接以验证后的 `OFFER.gvaBase` 为逻辑基址。约束可复制的目标范围同时落在 Join 公布的逻辑 slice 与本次 OFFER 确认的池内，避免把 backing 的额外容量视为应用数据。复用同步 `WriteRemote`（内部 `WriteRemoteAsync + Synchronize`）或等价的受控提交路径。迁移数据只走 URMA。
5. **回收。** 正常关闭先停止源端新提交，走 `BeginRankDrain / IsRankDrained / QUIESCED / RemoveRanks`，再让目的端执行按 ID 的删除并回 ACK。目的先退出时可用现有 `DRAIN` 通知源端。相同的清理逻辑也用于握手回滚、超时和退组。错误结果不授权重用仍有在途 I/O 的会话或 backing。仍依赖源池的迁移实例应与池一同保留至安全释放，参照实体当前的资源保留路径。

实际复用入口。 [主动握手与地址处理][urma-active] · [目的握手][urma-passive] · [设备 Context 与注册][urma-device] · [HCOMM channel 角色][urma-role] · [写入及完成][urma-io] · [主动关链][urma-close] · [目的关链][urma-cleanup] · [实体资源保留][entity-release]

### 4.3 复用范围与改动落点

| 层 | 增量 |
| --- | --- |
| Config Store / GM | 新增 C API 及 Store 内迁移请求表。新增 ARM、CONNECT、CLOSE/REMOVE 和处理结果控制消息。通过已存在的 `rankLinks_` 发送。GM 仅提供 rank 快照，保持成员状态机路径独立。 |
| BM / HYBM | 在现有 BM 组回调处将迁移命令交给对应 Provider 实体，在生命周期内运行该实体的迁移任务。暴露源端池内 copy 入口，迁移 transport 单独持有。避免将它安装到常规 `transportManager_`，以免常规 import/copy 走 Proxy 路由。 |
| URMA | 在现有主动握手函数加迁移用途参数并共享 OFFER 检查，目的侧复用现有监听、选卡和被动注册。主动和被动实例各自持有 transport 角色。目的侧按用途和 ID 匹配和关闭。普通 link-state 查询及普通 whitelist REMOVE 只处理原有会话。Stop 和控制断连清理显式覆盖迁移会话，避免普通按 rank 删除命令关掉后创建的迁移链。 |
| 退出与恢复 | `Leave / OnLinkBroken` 给迁移表发取消，复用 ACC 的 rank 身份，清理工作异步执行。BM 重连接清理显式处理迁移实例与目的端接入项。Provider 的 Stop 在关闭卡和池前覆盖迁移出入站会话。两端控制连接断开后使该连接代次创建的会话失效，即使 Store 的 CLOSE 发不到也会尝试 drain。 |

直接重用普通 ADD/ESTABLISH 回调无法让源 Provider 成为发起端，而且普通 REMOVE 会移除实体和地址映射。仅复用请求分派、主动握手及传输资源管理，可以保留现有常驻链的状态机和触发条件。

`passive_` 同时决定 standalone HCOMM socket 角色、主动 kernel/notify 初始化和 I/O 准入。为共享 Provider 卡直接翻转该标志会影响正在服务的 Proxy 通道。首版复用主动实现并独立持有实例，A5 验证同进程内同卡的主动 endpoint/池注册和被动实例是否可共存。如果重复映射失败，先验证能否复用同一设备已有的 host→device 映射并只增加主动 transport 所需的注册。当前代码仅证明既有主动/被动分开可用，共存仍需上机确认。

源代码。 [主动/被动初始化][urma-device] · [HCOMM channel 角色][urma-role] · [被动 I/O 限制][urma-io] · [BM 重连清理][bm-reconnect]

### 4.4 可靠性、兼容性和观测

- `CreateLink` 超时、目的 ARM 后源失败或 ACK 丢失时，将请求标记为关闭并回收两端。过期或者连接代次变化后的 ACK 不推进状态。同一有向对在清理完成后才能重试。
- Provider 进程退出、ACC 断链和 Store 切换触发迁移取消。Provider 侧通过 ARM 到期、控制连接断开和迁移 socket 断开触发本地回收，覆盖 Store 无法发送清理命令的情况。重连清理须显式遍历迁移状态，现有 `RemoveAllImported` 只按导入记录枚举 rank。迁移请求不进入 etcd 持久化，leader 换届后由上层重新发起。
- 已发布的源端通道可因间接故障失效。复制入口检查会话状态，发送失败或同步失败由上层处理。有部分块写入时，上层决定是否重传该范围并负责最终切换。普通链路沿用现有状态查询、重试和存活名单机制。
- 日志关联 Store、迁移 ID、源/目的 rank、操作阶段、所选设备和错误码。记录握手、复制完成及 drain 耗时。避免打印 MR key、接入凭据及池数据。ARM 与 HELLO 匹配用于限定迁移接入，传输网络仍依赖现有集群的信任域。首版未改变已有 Proxy 控制协议的认证语义。
- 迁移快照、命令和表项仅在按需调用时创建。建链性能记录 P50/P99；传输记录不同块大小的吞吐及完成延迟，同时压测现有 Proxy 流量、Join、心跳和故障恢复。当前没有 A5 实测数值。

源代码。 [现有断连回调][store-ranks] · [重连清理实现][entity-remove] · [传输层单 rank drain][urma-remove] · [现有帧编码][urma-codec]

## 5. 验证与实施顺序

| 步骤 | 验收 |
| --- | --- |
| 1. A5 先验证传输 | 两个 Provider 加一个原有 Proxy，验证同卡或部署固定卡并行使用主动与被动资源。真实传输校验目的池数据，验证同一个 rank 对连续建/拆两次，既有 Proxy 读写贯穿全过程。记录设备/HCOMM/CANN 版本和拓扑。 |
| 2. 补控制面 UT | 以 `test_group_manager.cpp` 和 `test_tcp_config_store_server.cpp` 为起点。覆盖缓存命中、未回填、角色/范围不符、重复请求、过期 ACK、rank 退出重入、临时链关闭不修改常驻矩阵或触发外部 broken handler。 |
| 3. 补 URMA UT/ST | 以 `provider_urma_path_test.cpp` 为起点。覆盖目的 ARM 拒绝、无兼容端点、MR/OFFER 异常、源握手失败、在途传输时关链、目的重启、清理失败后重试、关闭迁移时普通 Proxy 会话继续传输，以及池首尾和越界检查。 |
| 4. 做混部和恢复回归 | 混合版本的旧 Join/Proxy 通路继续可用，新接口失败可诊断。注入控制断链和心跳超时，验证常驻恢复路径没有变化。HA 增量开放前再针对 leader 切换验证迁移失效及两端资源回收。 |

本次为设计和静态源码核对，未执行 UT、ST 或 A5 硬件验证。现有 Provider URMA 用例已覆盖真实控制 socket 握手配合 transport mock、同 rank 重入及存量会话延续、非法 OFFER 和清理失败重试，可沿用其测试结构。 [GM UT][test-gm] · [URMA UT][test-urma]

## 6. 待确认项

1. **上层调用位置。** 本稿建议由持有 Config Store 服务端句柄的编排进程开关链，源 Provider 进程执行范围复制。若实际调用方只能访问 Store 客户端，需加入 requester→Store 控制请求并确定调用授权。
2. **A5 多角色资源共存。** 上机确认同卡额外主动 endpoint、host mapping／MR、HCOMM channel 和 notify 资源。首版卡选择由部署约束，按拓扑自动多卡选择留待数据验证后确定。
3. **上层迁移完成语义。** 由业务确定写入期间如何冻结或校验源数据、何时提交目标元数据、复制失败后如何处理已写范围。首版以同步块传输完成为边界。
4. **发布范围。** 若首个落地点要求 etcd/HA，需要在同一阶段补 leader delegate 与换届 ST；TCP 和 HA 的参与端消息可复用。

## 附录：基线关键代码节选

### A. Join 缓存由服务端写入

```cpp
        rankBase_[info.rankId] = info.baseInfo;
        rankExternal_[info.rankId] = info.externalInfo;
        UpdateProviderRankLocked(info.rankId);
        // 角色必须先于建链循环写入：ShouldLink 会同时读本 rank 与对端 rank 的角色和拓扑。
        rankRole_[info.rankId] = info.role;
        pendingLinkQueries_.erase(info.rankId);

        states_[info.rankId] = RANK_CHECKED_IN;
        aliveRanks_.insert(info.rankId);
```

[基线源码][gm-join]

### B. Provider 广播 TCP 控制 URL，常规 transport 才导出 private data

```cpp
    if (providerServer_ != nullptr) {
        const auto &url = providerServer_->GetControlUrl();
        if (url.size() >= sizeof(exportInfo.nic)) {
            BM_LOG_ERROR("provider control url(" << url << ") too long.");
            return BM_ERROR;
        }
        std::copy_n(url.c_str(), url.size(), exportInfo.nic);
        BM_LOG_DEBUG("provider control url:" << url);
    } else if (transportManager_ != nullptr) {
        auto &nic = transportManager_->GetNic();
        if (nic.size() >= sizeof(exportInfo.nic)) {
            BM_LOG_ERROR("transport get nic(" << nic << ") too long.");
            return BM_ERROR;
        }
        size_t copyLen = std::min(nic.size(), sizeof(exportInfo.nic));
        std::copy_n(nic.c_str(), copyLen, exportInfo.nic);
        const auto privateData = transportManager_->GetPrivateData();
        exportInfo.transportPrivateData = privateData;
        BM_LOG_DEBUG("transport get nic:" << nic << ", ip: " << privateData.ip);
```

[基线源码][entity-export]

### C. Provider 侧常规 ConnectTransport 提前返回

```cpp
int32_t MemEntityDefault::ConnectTransport(const uint32_t *ranks, uint32_t count, uint32_t flags) noexcept
{
    (void)flags;
    if (!initialized_) {
        BM_LOG_ERROR("the object is not initialized");
        return BM_NOT_INITIALIZED;
    }
    if (transportManager_ == nullptr || (options_.bmDataOpType & HYBM_DOP_TYPE_AIV_SDMA)) {
        return BM_OK;
    }
```

[基线源码][entity-connect]

### D. 源端从 OFFER 导入远端池 key 并等待 HCOMM ready

```cpp
        if (ret == BM_OK) {
            device_->Transport().UpdateMemoryKey(offer.memoryKey, reinterpret_cast<void *>(localBase));
            HybmTransPrepareOptions prepare;
            prepare.options[rank].privateData = offer.privateData;
            prepare.options[rank].memKeys.push_back(offer.memoryKey);
            prepared = true;
            ret = device_->Transport().Prepare(prepare, offer.channelPort);
        }
        if (ret == BM_OK)
            ret = device_->Transport().WaitRankReady(rank, std::chrono::duration_cast<std::chrono::milliseconds>(
                                                               deadline - std::chrono::steady_clock::now()));
```

[基线源码][urma-active]

[bm-join]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L282-L316
[entity-export]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/entity/hybm_entity_default.cpp#L563-L609
[segment]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L276-L381
[tcp-join]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L176-L198
[tcp-query]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L1265-L1283
[gm-join]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L190-L269
[gm-role]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1378-L1386
[entity-import]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/entity/hybm_entity_default.cpp#L974-L1005
[gm-reset]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L336-L395
[gm-mark]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L308-L334
[gm-recover]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L480-L562
[etcd-recover]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/etcd_state_store.cpp#L456-L516
[store-send]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2149-L2168
[gm-should]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L418-L454
[gm-pack]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1014-L1075
[gm-ack]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L877-L959
[bm-connect]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L835-L978
[entity-init]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/entity/hybm_entity_default.cpp#L1802-L1843
[entity-connect]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/entity/hybm_entity_default.cpp#L899-L928
[urma-active]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L188-L293
[store-ranks]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L367-L477
[store-broken]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L524-L542
[gm-promote]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L649-L739
[gm-query]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L480-L524
[store-persist]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L75-L89
[entity-query]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/entity/hybm_entity_default.cpp#L1944-L1973
[urma-stop]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L326-L394
[store-api]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/include/host/smem_config_store_api.h#L37-L100
[store-api-impl]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/smem_config_store_api.cpp#L23-L69
[store-handler]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2119-L2147
[tcp-handler]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L1327-L1351
[urma-passive]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L146-L274
[urma-device]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp#L32-L83
[urma-role]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1999-L2120
[urma-io]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2438-L2500
[urma-close]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L295-L397
[urma-cleanup]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L275-L325
[entity-release]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/entity/hybm_entity_default.cpp#L2058-L2085
[bm-reconnect]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/smem/csrc/smem_bm/smem_reconnect_manager.cpp#L23-L74
[entity-remove]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/entity/hybm_entity_default.cpp#L1224-L1249
[urma-remove]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2266-L2310
[urma-codec]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp#L46-L147
[test-gm]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/test/ut/testcase/smem/store/test_group_manager.cpp#L625-L710
[test-urma]: https://gitcode.com/Ascend/memfabric_hybrid/blob/892a9b6fd0deac9d182b9e3e01239bad1cfa7565/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L242-L386
