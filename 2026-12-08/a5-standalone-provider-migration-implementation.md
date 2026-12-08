# A5 standalone Provider 临时链路与拷贝实现

- **代码版本** `kv_trans` [`7c6df1129`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/7c6df11292b75c1d184f96bdd5cb169f24be1ae2?ref=kv_trans)，已包含关链重试优化、临时链路改名和批量 ACL context 恢复。
- **代码基线** Ascend/memfabric_hybrid `master`，`892a9b6fd0deac9d182b9e3e01239bad1cfa7565`。
- **关联设计** [A5 standalone Provider 间按需建链与数据迁移](a5-standalone-provider-migration-design.md)。

## 1. 调用方式与使用范围

这套接口提供 **按需建链、通过链路拷贝、用完关链**。KV 迁移是使用场景之一。当前实现要求两个 rank 都是活跃的 A5 standalone DRAM Provider，BM 侧使用 `HOST_SHM + DEVICE_URMA`。以下用 A 表示源 Provider，B 表示目标 Provider。

| 谁调用 | 公开接口 | 传什么 |
| --- | --- | --- |
| 持有本地 TCP Config Store 服务端句柄的代码 | `smem_config_store_create_link(store, A, B, timeout_ms, &link)` | 两个不同的 rank、毫秒超时和输出指针。Store 等目的端准入和源端握手均成功后返回 `SMEM_OK`，并写出非零句柄。失败时输出为 `0`。 |
| 源 Provider A | `smem_bm_copy(src_bm, &params, SMEMB_COPY_G2G, 0)` | A 的 BM handle、A 池内的源 GVA、B 池内的目标 GVA 和字节数。 |
| 源 Provider A | `smem_bm_copy_batch(src_bm, &params, SMEMB_COPY_G2G, 0)` | A 的 BM handle 和一组 `sources[]`、`destinations[]`、`dataSizes[]`，用 `batchSize` 指定条目数。同一下标对应一次写入。 |
| 持有同一 Store 句柄的代码 | `smem_config_store_close_link(store, link, timeout_ms)` | 创建时返回的句柄和毫秒超时。两端清理成功后句柄失效。关链失败且句柄仍有效时可重试。 |

`smem_temporary_link_t` 是 `uint64_t`，旧名 `smem_migration_link_t` 是兼容别名。句柄由 Store 的实例内递增计数器分配，`0` 用于无效句柄或普通会话。调用方应将句柄和该 Store 实例绑定保存，Store 重启后丢弃旧句柄。拷贝使用 A 的 BM handle 和目标 GVA 选链，`link` 留给关链。 [公开声明](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/include/host/smem_config_store_api.h#L102) · [类型定义](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/include/host/smem_config_store_def.h#L20) · [ID 计数器](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.h#L171)

仓库提供的是这些独立入口。Store 收到 `CONNECT` 成功回执后返回句柄，MemCache 侧的业务调度随后要在 **A 上显式调用拷贝**，传入实际要搬的数据范围。Store 和 A 分进程时，由业务调度通知 A。单笔和批量接口均同步返回。实测探针把 Store 放在 A 的进程，跨方向拷贝由各自的源 Provider 发起。 [建链完成点](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2218) · [BM C API](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/docs/zh/wiki/user_guide/api/bm_c_api.md#L426)

## 2. 两端初始化和入组

1. `SmemBmEntry::Initialize()` 根据本地池配置推导 Provider 角色并安装组回调。`MemEntityDefault::InitTransManager()` 创建 `UrmaProviderControlServer`。DRAM 池地址就绪后，`RegisterMemory()` 登记本地 Host VA、GVA 基址和大小，随后启动控制服务。 [BM 初始化](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L140) · [Provider 初始化](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1839) · [注册池](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L77)
2. `ExportEntityExchangeInfo()` 把本端 Provider 控制地址写进实体描述的 `nic` 字段。入组时，`Join()` 将实体描述作为 `baseInfo`、内存 slice 作为 `externalInfo` 一起上报，并设置 `supportsTemporaryLinks`。该能力也随链路状态响应上报，供重连后恢复。 [导出实体](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/entity/hybm_entity_default.cpp#L603) · [BM 入组](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L282) · [链路状态上报](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L528)
3. Store 记录 rank 的实体描述和能力。`GetTemporaryLinkTarget()` 确认两端已进入 `ACTIVE`、都有 DRAM Provider slice、都有实体描述并声明临时链路能力，然后复制 B 的 `rankBase_`。这就是后面 `CONNECT` 携带的 `destination`。 [目标查询](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L191)

## 3. 从 `create_link()` 跟到 URMA 握手

```mermaid
sequenceDiagram
    participant S as TCP Config Store
    participant A as 源 Provider A
    participant B as 目标 Provider B
    S->>B: ARM，登记 A 和临时链路 ID
    B-->>S: ARM 回执
    S->>A: CONNECT，携带 B 的实体描述
    A->>B: TEMPORARY_LINK_HELLO
    B-->>A: OFFER，提供池 GVA、大小和内存 key
    A->>B: READY
    B-->>A: URMA 握手 ACK
    A-->>S: CONNECT 成功回执
    Note over S,A: create_link 返回后，业务显式调用 A 的 BM 拷贝接口
    A->>B: G2G URMA 写入
```

### 3.1 Store 先等 B 准入，再让 A 主动连接

`smem_config_store_create_link() → TcpConfigStore::CreateLink() → AccStoreServer::CreateLink()`。Store 检查两端控制连接及同方向重复建链，随后创建 `temporaryLinks_` 记录，保存两端的原 TCP 连接 ID。`RunTemporaryLinkCommand()` 先发 `ARM` 给 B，成功后再发 `CONNECT` 给 A。两步共用调用的截止时刻，每步分配独立的请求 ID。等待 ACK 时通过条件变量释放 Store 锁。 [Store 建链](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2188) · [发送和等待](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2263)

TCP Store 的控制消息使用 `CONTROL_TEMPORARY_LINK` 和 `CONTROL_TEMPORARY_LINK_ACK`，编号仍为 `13` 和 `14`。`TemporaryLinkCommand` 保存操作、链路 ID、两个 rank、超时与结果标记。只有 `CONNECT` 命令携带 B 的实体描述。 [操作和消息编号](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/config_store/smem_group_manager_def.h#L137) · [编码](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L457)

### 3.2 两端用同一个回调进入本地 Provider

```text
TcpConfigStore::ReceiveResponseHandler()
  → TcpConfigStore::HandleTemporaryLink()
  → EnqueueTemporaryLink()

RunTemporaryLinkJobs()
  → SmemBmEntry 注册的回调
  → HybmHandleProviderLink()
  → MemEntityDefault::HandleProviderLink()
  → UrmaProviderControlServer::HandleTemporaryLink()
```

接收线程校验目标 rank 后交给独立 worker。worker 检查原连接是否仍建立，然后执行本端回调。B 执行 `ARM` 时，回调参数 `peer` 是 A。A 执行 `CONNECT` 时，`peer` 是 B。`HybmHandleProviderLink()` 根据本地 `entity` 句柄找到实体。 [收包和回执](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L1106) · [工作线程](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L144) · [BM 回调](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L799) · [HYBM 入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/hybm_big_mem_entry.cpp#L270)

- **B 的 `ARM`。** 控制服务检查接入状态、期限和占用情况，再把 `{id, deadline}` 放到 `temporaryLinkAdmissions_[A]`。这一步给后续 HELLO 留下准入记录。
- **A 的 `CONNECT`。** `ReadEntityExportInfo()` 解码 B 的实体描述。调用方验证格式、目标 rank 和 `nic` 的字符串边界，再从 `info.nic` 取得 B 对外公布的 IP 和端口。`return provider->HandleTemporaryLink(...)` 调用的是 A 本地的 Provider 控制对象。 [实体解析与分派](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/entity/hybm_entity_default.cpp#L562) · [Provider 命令分派](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L379)

### 3.3 A 拨号，B 给出 DRAM 池和访问 key

1. A 的 `ConnectTemporaryPeer()` 在第一张配置给 Provider 的卡上按需打开主动 `UrmaProxyTransportManager`。它借用该卡的既有 Host DRAM 设备映射，再把 A 的源池注册到这个主动 manager。
2. `ConnectRank()` 连接 B 的控制地址，发 `TEMPORARY_LINK_HELLO`。B 用 A 的 rank 找准入，匹配链路 ID 和期限，选择兼容设备后消费准入。
3. B 的 `OFFER` 是握手中的资源描述，包含 B 的 **DRAM 池 GVA、大小、MR key 和 URMA 端点描述**。A 用这些信息准备远端内存和通道。A 等本端通道就绪后发 `READY(status=BM_OK)`。B 确认本端通道和 A 的 `READY` 都成功，再回握手 `ACK`。A 得到成功 ACK 后保存 B 的池范围，标记本地链路 ready。
4. A 的握手结果沿 HYBM 栈返回给 SMEM worker。`job.reply(ret)` 把结果编码为 `CONTROL_TEMPORARY_LINK_ACK`，通过接收命令的 Store TCP 连接回送。Store 按链路 ID、请求 ID、操作、两端 rank 和原连接 ID 匹配回执，最后写出句柄。**B 到 A 的 ACK 对应 URMA 握手，A 到 Store 的 ACK 对应 CONNECT 命令。** [A 创建主动端](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L441) · [A 拨号](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L208) · [B 接入](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L147) · [Store 匹配回执](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2317)

## 4. 拷贝如何走到临时链路

```text
smem_bm_copy() 或 smem_bm_copy_batch()
  → SmemBmEntry::DataCopy() 或 DataCopyBatch()
  → SmemBmEntry::CopyViaTemporaryLink()
  → HybmCopyViaTemporaryLink()
  → MemEntityDefault::CopyViaTemporaryLink()
  → UrmaProviderControlServer::CopyViaTemporaryLink()
  → UrmaProxyTransportManager::WriteViaTemporaryLink()
    → DeviceUrmaTransportManager::WriteBatchViaTemporaryLinkAsync()
    → DeviceUrmaTransportManager::SynchronizeRanks()
```

**分流条件。** 调用必须显式指定 `SMEMB_COPY_G2G`，且发起方的 BM 实体符合 Provider 和 `HOST_SHM + DEVICE_URMA` 条件。临时链路分支要求 `flags = 0`。单笔拷贝包装成一个条目的批量参数。 [单笔分流](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L523) · [批量分流](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L643)

**地址与选链。** Provider 控制层先验证整批源地址都在 A 的本地池内，按 `本地池 Host VA 基址 + (源 GVA - 本地池 GVA 基址)` 得到源 Host VA。主动 manager 再用每条目标 GVA 匹配 ready 的临时链，校验完整范围和涉及的 peer。设备侧通过 `ResolveLocalAddressLocked()` 将源 Host VA 换算成已注册的设备地址，通过 `ResolveRemoteAddressLocked()` 将目标 GVA 换算成导入视图里的地址。 [源池检查](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L415) · [选链](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L515) · [两端设备地址解析](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2555)

**提交与同步。** `WriteViaTemporaryLink()` 按上限 **8190** 条拆批。每批用转换后的地址组装 HCOMM WRITE 描述符，按目标 rank 提交，调用 `SynchronizeRanks()` 等本批完成后再推进下一批。所有批次完成才返回成功。中途报错时，已完成的数据可能对 B 可见。 [分批和同步](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L471) · [设备提交](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3026) · [描述符上限](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/under_api/vendor/ascend/dl_hcomm_api.h#L48)

### 4.1 为什么保留 `WriteBatchViaTemporaryLinkAsync()`

A 的 `HybmVaManager` 记录 A 自己的池。standalone Provider 在普通组导入和映射时会跳过对端池。`CONNECT` 负责取得 B 的控制地址，随后 URMA 握手才从 `OFFER` 得到 B 的 GVA 和 MR key，并把 B 的池导入**当前 URMA manager 的 `RemoteRegistration`**。普通 VA 表和这份导入记录分别由不同路径维护。 [本地 VA 注册](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L191) · [Provider 的普通导入](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L341) · [URMA 导入记录](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1941)

直接走原 `TransferRemoteBatchAsync()` 有两处需要适配：

1. 普通路径遇到远端 GVA 会先查 `HybmVaManager`。如果 B 的池只有临时链的 URMA 导入记录，会先返回 `BM_GVA_NOT_FOUND`。临时链路写入可以直接用已选链路的 MR 解析目标。
2. 普通路径把本地未注册条目放进 `unregisteredGroups` 供上层 fallback，并可先提交同一分片里的其他条目。临时链路路径要求所有源条目已注册，发现未注册会在提交该分片前返回 `BM_INVALID_PARAM`。 [普通地址解析](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2669) · [普通批量入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2996)

保留的专用代码负责**按临时链的规则准备已注册的写入**。实际复用了 `ResolveLocalAddressLocked()`、`ResolveRemoteAddressLocked()`、`BuildTransferDesc()`、`FlattenMultiRankDescriptorsLocked()`、`LaunchMultiRankBatchLocked()` 和 `SynchronizeRanks()`。描述符展开、设备 kernel 提交和完成通知继续走原批量后端。 [专用入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3026) · [共用提交](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2939) · [共用同步](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3440)

## 5. 关闭、重试和 context 管理

1. **先源后目标。** `CloseLink()` 先给 A 发 `CLOSE_SOURCE`，A 按 peer 和链路 ID 找到出站链，排空并关闭。还有其他出站链时只移除这个 peer，最后一条关闭后释放主动 manager。然后 Store 给 B 发 `CLOSE_TARGET`，B 用 `RemoveTemporaryRank()` 清理匹配的准入或会话。两端 ACK 成功后删除 Store 记录。 [Store 关链](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2234) · [源端清理](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L483)
2. **成功进度可复用。** Store 收到匹配的成功 ACK 就记录 `sourceClosed` 或 `targetClosed`。若源端已确认、目标端失败或超时，重试只向目标发令。若源端的 ACK 未得到确认，也会继续重试源端。关链命令的剩余时间用于端点排空等待。 [发令及进度记录](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2263) · [重试用例](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/test/ut/testcase/smem/store/test_tcp_config_store_server.cpp#L360)
3. **批量和单会话共用 `RemoveSimpleRank()`。** 普通 `RemoveRanks()` 继续更新 rank 移除代次、按列表依次处理，并用 ID `0` 匹配普通会话。它在循环外保存 ACL context，整批结束后恢复。临时入口 `RemoveTemporaryRank()` 管理单次调用的 context，再调用同一个 `RemoveSimpleRank()`。清理时仍需切换到该会话所属设备的 context。 [普通和临时入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L300)
4. **会话存活与匹配分别校验。** `RemoveSimpleRank()` 从表里复制 `shared_ptr<Session>`，释放表锁后仍能持有会话。拿到单会话 `cleanupMutex` 后再检查表中是否还是同一个对象。随后按需要发送 `DRAIN`，等待 `QUIESCED` 或会话结束，再释放设备传输资源并关闭 socket。会话线程退出时也可调用临时入口，双方共用清理锁。 [单会话实现](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L327)
5. **失败和断链回收。** 创建失败、rank 离组或断开控制连接时，Store 标记取消，向仍可能持有资源的端点发关闭命令，并由巡检补发待确认的清理。客户端检测到 Store 断线时丢弃待执行的旧命令，并排入本地 `RESET`。普通 peer 枚举和移除按 ID `0` 筛选。Provider 停机先关闭借用第一张卡映射的主动 manager，清理成功后才释放设备。 [Store 回滚](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2355) · [端点 RESET](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L133) · [Provider 停机](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L580)

扩容的 `ADD_SLICES` 广播会在 Group Manager 锁内记录目标列表，释放锁后再走 Store 发送路径，避免与 `CreateLink()` 查询组状态时形成相反的锁顺序。 [锁外广播](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L298) · [建链查组状态](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2188)

## 6. 验证范围

- 当前源码差异通过 `git diff --check`。改名涉及的生产 C++ 文件通过 Linux 目标交叉编译，并验证了旧类型和公开函数声明的兼容性。Store 的消息和建拆链单测文件通过交叉编译。URMA 和 BM 的三个单测文件受原有 GCC 专用 mock 转换限制，未通过 Clang 交叉编译。
- 关链进度的本地模拟 ACK 冒烟覆盖源端失败、目标端失败和目标端超时。最新 Provider 清理文件通过 Linux 目标交叉编译。清理冒烟使用当前函数和模拟设备，验证普通列表仅保存一次 context、临时会话隔离和失败后继续清理后续 rank。
- [A5 实测报告](a5-standalone-kv-transfer.md)记录了 `7c6df1129` 在单台 Ascend950DT 主机、两个逻辑节点、两个 Provider 和四个 Proxy 上的验证。本地与跨逻辑节点的 Proxy 基线各为 4/4 通过。Provider 双方向并发各写入 32,761 项，两个目标区逐字节检查均为零差异。
- 同一轮实测单独关闭并重建 B → A，重建后再次完成 32,761 项写入且逐字节一致。关链后的反向写入返回 `SMEM_NOT_CONNECTED`，目标预填字节保持原值。A → B 同期持续可写。实测拓扑、构建产物和日志入口详见 [A5 测试报告](a5-standalone-kv-transfer.md)。
- 原首版记录了控制消息编解码冒烟和部分交叉编译通过。本次文档更新沿用已记录的 A5 实测与本地检查结果，完整仓库 UT 尚无执行记录。

当前的回归入口包括 [Store 建拆与重试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/test/ut/testcase/smem/store/test_tcp_config_store_server.cpp#L288)、[Provider 临时链路与普通 Proxy 共存](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L389)、[拆批上限](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L457)、[设备批量写入](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L4460) 和 [BM 入口分流](https://gitcode.com/nbbb24/memfabric_hybrid/blob/7c6df11292b75c1d184f96bdd5cb169f24be1ae2/test/ut/testcase/smem/smem_bm_entry_test.cpp#L655)。Linux 环境可用 `bash script/run_ut.sh --fast TemporaryLink` 执行相关用例，aarch64 按仓库说明设置 `MF_UT_BUILD_TYPE=DEBUG`。
