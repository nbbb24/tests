# A5 standalone Provider 迁移实现说明

- **日期** 2026-12-08
- **实现版本** GitCode `nbbb24/memfabric_hybrid` 的 `kv_trans`，提交 [`9333c225`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c?ref=kv_trans)
- **代码基线** Ascend/memfabric_hybrid `master`，`892a9b6fd0deac9d182b9e3e01239bad1cfa7565`
- **关联设计** [A5 standalone Provider 间按需建链与数据迁移](a5-standalone-provider-migration-design.md)

## 1. 迁移范围和调用方式

应用使用 TCP Config Store 为两个活跃的 A5 standalone DRAM Provider 建立一条有方向的临时链路。以下以源 Provider A 向目标 Provider B 写入为例。Store 协调会话的创建和回收，A 的 BM 实体通过 URMA 把数据写进 B 的 DRAM 池。单笔和批量拷贝都同步返回。

```c
typedef uint64_t smem_migration_link_t;

int32_t smem_config_store_create_link(smem_config_store_t store, uint32_t src_rank,
                                    uint32_t dst_rank, uint32_t timeout_ms,
                                    smem_migration_link_t *link);

int32_t smem_bm_copy(smem_bm_t handle, smem_copy_params_t *params,
                     smem_bm_copy_type_t t, uint32_t flags);

int32_t smem_bm_copy_batch(smem_bm_t handle, smem_batch_copy_params_t *params,
                           smem_bm_copy_type_t t, uint32_t flags);

int32_t smem_config_store_close_link(smem_config_store_t store, smem_migration_link_t link,
                                   uint32_t timeout_ms);
```

| 调用 | 参数和结果 |
| --- | --- |
| `smem_config_store_create_link` | 传入本地运行的 TCP Store 服务端句柄、不同的源和目标 rank、非零毫秒超时及输出指针。目标准入和 URMA 握手都成功后，返回 `SMEM_OK` 和非零句柄。失败时输出保持为 `0`。 |
| `smem_bm_copy` | 传 A 的 BM handle。`params` 包含 A 的源池 GVA、B 的目标池 GVA 和字节数。迁移调用使用 `SMEMB_COPY_G2G`、`flags = 0`，`stream` 可置空。 |
| `smem_bm_copy_batch` | 同样传 A 的 BM handle、`SMEMB_COPY_G2G` 和 `flags = 0`。`params` 提供 `sources[]`、`destinations[]`、`dataSizes[]` 及 `batchSize`，同一下标组成一个写入条目。调用方提供两端池内的地址和范围。 |
| `smem_config_store_close_link` | 传创建时的 Store 句柄、迁移句柄和非零毫秒超时。两端关闭成功后句柄失效。关闭失败或超时后，仍有效的句柄可重试。rank 离组或其控制连接断开会取消关联迁移。 |

拷贝按目标 GVA 选链，迁移句柄用于 Store 关链。当前公开建链入口要求直接持有 `TcpConfigStore` 的服务端句柄。两端必须处于 `RANK_ACTIVE`、具有 DRAM Provider slice，并声明支持迁移。 [Store C API](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/include/host/smem_config_store_api.h#L102) · [BM C API](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/docs/zh/wiki/user_guide/api/bm_c_api.md#L426)

## 2. 初始化与入组

1. `SmemBmEntry::Initialize()` 按本 rank 的池配置推导角色，注册组回调并创建 HYBM 实体。`MemEntityDefault::InitTransManager()` 为 HOST_SHM + DEVICE_URMA 的 Provider 建立 `UrmaProviderControlServer`。预留 DRAM 地址空间时，Provider 通过 `RegisterMemory()` 注册池的 Host VA、GVA 基址和大小，再启动控制监听。 [BM 初始化](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L140) · [HYBM 传输初始化](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/entity/hybm_entity_default.cpp#L1838) · [Provider 注册](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L77)
2. `ExportEntityExchangeInfo()` 把本 rank 的 `GetControlUrl()` 写入实体描述的 `nic` 字段。对于 B，这个字段是 B 对外公布的控制服务 IP 和端口。`SmemBmEntry::Join()` 把实体描述放进 `baseInfo`，把内存 slice 放进 `externalInfo`，同时上报角色和 `supportsProviderMigration`。 [实体描述导出](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/entity/hybm_entity_default.cpp#L602) · [BM 入组](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L282)
3. Store 在 `CheckIn()` 保存 `rankBase_`、slice 和迁移能力。能力字段随 JOIN 和链路状态响应携带，恢复时可以由端点状态上报补回。`GetMigrationTarget()` 在创建迁移前读取两端状态和能力，返回 B 的 `rankBase_`。 [能力编码](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L363) · [Store 目标查询](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L191)

## 3. Store 发命令，Provider 执行

```mermaid
sequenceDiagram
    participant S as TCP Config Store
    participant A as 源 Provider A
    participant B as 目标 Provider B
    S->>B: ARM，登记源 rank 和迁移 ID
    B-->>S: ARM 回执
    S->>A: CONNECT，携带 B 的实体描述
    A->>B: MIGRATION_HELLO
    B-->>A: OFFER，返回池 GVA、大小和内存 key
    A->>B: READY
    B-->>A: URMA 握手 ACK
    A-->>S: CONNECT 回执
    A->>B: G2G URMA 写入
    S->>A: CLOSE_SOURCE
    A-->>S: 源端关闭回执
    S->>B: CLOSE_TARGET
    B-->>S: 目标端关闭回执
```

### 3.1 Store 两阶段编排

`smem_config_store_create_link() → TcpConfigStore::CreateLink() → AccStoreServer::CreateLink()`。Store 检查 TCP 控制连接和同方向的迁移是否已存在，然后查询目标描述，创建 `migrationLinks_` 记录并绑定两个 rank 的原始连接 ID。`RunMigrationCommand()` 先向 B 发 `ARM`，等回执成功后再向 A 发 `CONNECT`。每步分配独立请求 ID，两步共享一个调用截止时刻。条件变量等待期间释放 `storeMutex_`。

消息使用 `CONTROL_MIGRATION_LINK`。`TargetRank()` 把 `ARM` 和 `CLOSE_TARGET` 发给 B，把 `CONNECT` 和 `CLOSE_SOURCE` 发给 A。命令固定字段包括迁移 ID、源和目标 rank、剩余时间及失败标记。`CONNECT` 额外附上 B 的实体描述。Store 只接受与当前迁移 ID、源和目标 rank、TCP 连接 ID、请求 ID及操作相符的回执。 [状态机](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2188) · [消息编码](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L457) · [回执匹配](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2309)

### 3.2 端点收包、执行和回执

```text
TcpConfigStore::ReceiveResponseHandler()
  → TcpConfigStore::HandleMigrationLink()
  → EnqueueMigrationLink()

SmemGroupCommandAsyncDispatcher::RunMigrationJobs()
  → SmemBmEntry::RegisterAsyncCallbacks() 注册的迁移回调
  → HybmHandleProviderLink()
  → MemEntityDefault::HandleProviderLink()
  → UrmaProviderControlServer::HandleMigrationLink()
```

接收线程先校验命令格式与目标 rank，再排到独立 worker。worker 检查原连接是否仍建立，随后执行 BM 注册的回调。回调将 `destination` 字节包装成 `hybm_exchange_info`，根据收件人计算对端 rank，因此 B 执行 `ARM` 时的 `peer` 是 A，A 执行 `CONNECT` 时的 `peer` 是 B。`HybmHandleProviderLink()` 用句柄找到本地 HYBM 实体。

`MemEntityDefault::HandleProviderLink()` 校验本地确有 URMA Provider 控制服务，并检查迁移参数。仅在 `CONNECT` 时，复用已有的 `ReadEntityExportInfo()` 反序列化目标描述，核对 `magic`、目标 rank 及 `nic` 的有效字符串边界，再取 `url = info.nic`。最后一行 `return provider->HandleMigrationLink(...)` 调的就是**当前进程本地**的 Provider 控制对象。返回值沿栈回到 `RunMigrationJobs()`，再由 `job.reply(ret)` 沿原 Store 连接发出 `CONTROL_MIGRATION_LINK_ACK`。当前 ACK 把端点状态编码为成功或失败。 [收包和回执](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L1106) · [工作线程](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L144) · [BM 回调](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L798) · [HYBM 解析与分派](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/entity/hybm_entity_default.cpp#L562)

### 3.3 B 准入，A 拨号并导入 B 的池

1. B 的 `HandleMigrationLink(ARM)` 把 `{id, deadline}` 存入 `migrationAdmissions_[A]`。如果 B 已有该 peer 的会话、已有有效准入、服务停止接收或预算已到，则返回失败。B 登记成功并回 Store 后，Store 才通知 A。
2. A 的 `ConnectMigrationPeer()` 在第一张 Provider 设备上按需打开 `UrmaProxyTransportManager`。主动端复用第一张卡已有的 Host DRAM 映射，将 A 的源池注册到自己的传输实例。`Prepare()` 记录 B 的控制 URL，`ConnectRank(B, id, deadline)` 拨 B 的地址并发送 `MIGRATION_HELLO`。
3. B 的 `HandleClient()` 按 A 的 rank 查准入，核对迁移 ID 和有效期，选择兼容设备并消费准入。它发送 `OFFER`，内容含目标池 GVA、大小、内存 key、设备描述和通道端口。
4. A 校验 `OFFER`，按 B 的池 GVA 导入远端 key，准备并等待 URMA 通道就绪，然后发 `READY`。B 确认后回握手 `ACK`。A 将 B 的池基址和大小记在该链路上并置为 ready。随后 A 用独立的 Store 控制连接回 `CONNECT` 的 ACK。Store 收到它才写出迁移句柄。 [两端迁移操作](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L371) · [B 接入与握手](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L147) · [A 发起握手](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L208)

## 4. 源 Provider 执行 G2G 搬运

```text
smem_bm_copy() 或 smem_bm_copy_batch()
  → SmemBmEntry::DataCopy() 或 DataCopyBatch()
  → SmemBmEntry::CopyProviderMigration()
  → HybmCopyProviderMigration()
  → MemEntityDefault::CopyProviderMigration()
  → UrmaProviderControlServer::CopyMigration()
  → UrmaProxyTransportManager::WriteMigration()
    → DeviceUrmaTransportManager::WriteMigrationBatchAsync()
    → DeviceUrmaTransportManager::SynchronizeRanks()
```

- **入口分流。** 对声明支持迁移的 Provider，显式 `SMEMB_COPY_G2G` 走这条迁移路径，并校验 `flags == 0`。单笔拷贝包装成一个条目的批量参数，复用批量实现。 [BM 拷贝分流](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L523) · [BM 批量入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L642)
- **源地址转换。** `CopyMigration()` 检查整批源地址和长度都在 A 的 DRAM 池内，按 `hostAddr_ + (srcGva - gvaBase_)` 算出 A 进程的 Host VA。设备提交时再用源池的注册信息把 Host VA 转成设备映射地址。 [源池检查](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L406) · [设备地址解析](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2555)
- **目标选路与校验。** `ResolveMigrationRanks()` 根据每条目标 GVA 在 ready 的迁移链里找覆盖该地址的目标池，按长度复核完整范围。`WriteMigration()` 再检查涉及的 peer 都可用，设备侧用该 rank 的已导入内存视图解析远端写地址。目标没有可用链路时返回 `SMEM_NOT_CONNECTED`，跨出已定位池的范围返回参数错误。 [目标解析](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L515) · [远端地址转换](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2592)
- **批量提交与完成。** 每批最多 `HCOMM_BATCH_TRANSFER_MAX_DESC_NUM`（8190）条。设备侧按目标 rank 组织 HCOMM WRITE 描述符，加入各 rank 的完成通知并提交设备 kernel。每批用 `SynchronizeRanks()` 等待已提交的 rank，再推进到下一批。全部完成后 C API 返回成功。后续批次失败时，已完成的写入可能已对目标可见。 [分批及同步](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L471) · [WRITE 描述符和提交](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3026)

### 4.1 为什么保留 `WriteMigrationBatchAsync()`

普通批量拷贝和迁移写入共用 URMA 提交后端。迁移入口保留自己的地址解析和描述符组装，因为临时链的目标池由 URMA 握手导入，而且迁移要求本批所有源地址已注册。

| 信息 | 谁提供，存在哪里 |
| --- | --- |
| A 的本地池地址映射 | A 初始化 DRAM 时，通过 `HybmVaManager::AddVaInfo()` 登记自己的池。A 创建迁移主动端时，还会把本地池注册到 `migrationClient_` 的传输实例，用于把源 Host VA 解析成设备地址。 |
| B 的实体描述 | Store 随 `CONNECT` 发来 B 入组时的描述。`ReadEntityExportInfo()` 解码这份描述，`HandleProviderLink()` 校验格式和目标 rank，再取 `info.nic` 作为 B 的 TCP 控制地址。 |
| B 的远端 MR 和访问地址 | A 连上 B 后，从 `OFFER` 拿到 B 的池 GVA、大小和内存 key。A 通过 `Prepare()` 导入远端内存，形成当前 URMA manager 的 `RemoteRegistration` 记录。记录关联对端 rank、池的地址范围及导入视图，后续用它将目标 GVA 换算成 URMA 写入地址。 |

A 侧的 `HybmVaManager` 有本地池记录。standalone Provider 在普通入组的 `HybmConnBasedSegment::Import()` 和 `Mmap()` 会跳过远端池导入。迁移握手建立的是独立的 URMA 导入记录，它的有效期随迁移链。 [本地池地址登记](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L191) · [Provider 普通导入](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L341) · [CONNECT 实体描述解析](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/entity/hybm_entity_default.cpp#L562) · [OFFER 和 URMA 导入](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L253) · [远端注册记录](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1941)

直接调用原有 `TransferRemoteBatchAsync()` 有两处行为差异。

1. **目标 GVA 校验。** 普通批量路径遇到全局远端地址时，先通过 `HybmVaManager::TransformVa()` 检查目标 GVA，再查 URMA 导入表。只存在迁移链的导入记录时，普通路径会在前一步返回 `BM_GVA_NOT_FOUND`。为适配原入口而把临时池加入普通 VA 表，还需要维护关链、失败回滚和断线时的映射回收。
2. **源未注册时的处理。** 普通批量路径把该条目放进 `unregisteredGroups`，供上层 fallback，并可继续提交同一分片里已注册的条目。迁移入口要求源池已注册。发现未注册条目时，它在提交该分片前返回 `BM_INVALID_PARAM`。把这个检查放在普通批量调用返回之后，可能已经有同一分片的其他写入下发。 [普通批量地址解析](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2669) · [普通批量提交](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2996)

`WriteMigrationBatchAsync()` 在选链完成后，复用 `ResolveLocalAddressLocked()` 和 `ResolveRemoteAddressLocked()` 解析地址，按目标 rank 用 `BuildTransferDesc()` 组装 WRITE 描述符。随后复用 `FlattenMultiRankDescriptorsLocked()` 和 `LaunchMultiRankBatchLocked()` 展开按 rank 分组的描述符、准备完成通知并提交 kernel，调用方仍通过 `SynchronizeRanks()` 等待完成。保留这个入口的成本是迁移专用的描述符准备代码，收益是 URMA 注册和临时链生命周期可以一起维护，普通 batch copy 的 VA 查表和 fallback 语义也完整保留。 [迁移批量入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3026) · [共享提交与完成通知](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2939) · [逐批同步](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L493)

## 5. 关闭、超时与异常回收

1. **正常关闭。** `AccStoreServer::CloseLink()` 先发 `CLOSE_SOURCE`。A 按 peer 和迁移 ID 找到出站链，排空该 rank 的 I/O、送出 `QUIESCED` 并释放通道。最后一条出站链接关闭时一并释放主动 manager。随后 Store 发 `CLOSE_TARGET`，B 移除匹配的准入或会话。对仍在运行的会话，B 可发 `DRAIN` 并等到 `QUIESCED` 或会话结束，再释放传输资源。目标会话 worker 也会在连接结束后清理，后到的关闭命令可处理已经回收的会话。 [Store 关链](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2234) · [源端关闭](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L478) · [目标端关闭](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L319)
2. **超时与重试。** Store 对两步关闭使用同一个截止时刻，并把每步剩余时间送到端点。端点将它用于限制排空等待。Store 收到两端成功回执才从 `migrationLinks_` 删除句柄。返回超时时，已下发的关闭仍可能正在执行，原句柄有效时可重试。 [命令发送和等待](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2260) · [源端排空](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L341)
3. **创建失败或断链。** `AbortMigrationLocked()` 标记取消，并向可能仍持有资源的端点发关闭命令。巡检线程对未确认的一侧安排重试，确认两端完成后回收 Store 记录。rank 离组和控制连接断开会取消关联迁移。端点检测到 Store 断线时清除待执行的迁移命令，排入本地 `RESET`，用于清空准入和关闭迁移资源。 [Store 回滚](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2347) · [端点队列重置](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L133)
4. **与普通链路共存。** Store 的迁移状态保存在 `migrationLinks_`。Provider 按 `(peer, migrationId)` 处理迁移清理，普通组链路查询和普通 `RemoveRanks()` 只处理常驻会话。在源端主动实例借用网卡的 DRAM 映射期间，停机清理保留该映射所依赖的设备资源。 [普通会话筛选](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L534) · [Provider 停机](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L578)

## 6. 验证记录与 A5 验收

| 检查 | 结果 |
| --- | --- |
| 源码与差异检查 | 按 `9333c225` 核对控制路径、拷贝路径及相关用例。相对基线 `892a9b6f` 的 `git diff --check` 通过。 |
| 首版历史验证 | 原文记录在 Windows 临时环境通过控制消息编解码冒烟测试，并通过修改涉及的生产 C++ 文件与 TCP Store UT 的 Linux 目标交叉编译。URMA UT 的既有 GCC 专用 mock 写法未通过 Clang 交叉编译。仓库 UT 在 Windows 缺少 Linux `libboundscheck.so` 时停止，未进入用例执行。 |
| 当前版本 UT 与 A5 实机 | 本次文档更新未执行。 |

当前源码包含以下回归用例。

- `MigrationCreateAndCloseUseControlLinksWithoutChangingMembership` 覆盖 ACK 匹配、重复创建、超时回收和普通组状态隔离。 [Store UT](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/test/ut/testcase/smem/store/test_tcp_config_store_server.cpp#L288)
- `MigrationRequiresMatchingAdmissionAndLeavesProxyConnected` 覆盖迁移 ID 校验、实际迁移写路径的 mock 验证、关链后重建及普通 Proxy 共存。`MigrationBatchSplitsAtKernelLimit` 覆盖按描述符上限拆批。 [Provider UT](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L389)
- `MigrationBatchUsesImportedPoolAndSingleKernel` 覆盖注册源地址、导入目标地址与 WRITE 描述符。`ProviderMigrationG2GBatchUsesOneDispatch` 覆盖已有批量 BM API 的迁移路由。 [设备传输 UT](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L4460) · [BM UT](https://gitcode.com/nbbb24/memfabric_hybrid/blob/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c/test/ut/testcase/smem/smem_bm_entry_test.cpp#L655)

在仓库支持的 Linux 环境，可运行 `bash script/run_ut.sh --fast Migration`。aarch64 按仓库说明设置 `MF_UT_BUILD_TYPE=DEBUG`。A5 实机验收覆盖同机和跨机建链、单笔和跨批边界写入后的目标数据校验、普通 Proxy 并行读写、重复建拆，以及握手超时、Provider 退出和 Store 连接断开后的资源回收。
