# A5 standalone Provider 临时链路与拷贝实现

- **代码版本** `kv_trans` [`e6a92aeeb`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/e6a92aeeb7fd986a0e0e77d86a5f6b6b9062df40?ref=kv_trans)，2026-12-09（UTC+8）核对。该提交对 `893f4645c` 做格式整理，本文源码行号沿用这一功能快照。
- **代码基线** Ascend/memfabric_hybrid `master`，`892a9b6fd0deac9d182b9e3e01239bad1cfa7565`。
- **关联设计** [A5 standalone Provider 临时链路设计](a5-standalone-provider-migration-design.md)。

## 总体流程

![临时链路时序图。Store 先给 B 发 ARM，再给 A 发 CONNECT。A 和 B 握手完成后，业务在 A 显式调用 BM 拷贝，最后由 Store 依次关闭 A 的出站侧和 B 的入站侧。](./a5-standalone-provider-temporary-link-flow.png)

1. **建链。** 业务提交 `create_link(A, B)`。Store 先等 B 的 `ARM` 回执，再给 A 发 `CONNECT`。A 用 B 的控制地址连接，收到 B 的 `OFFER` 后导入目标内存描述并准备通道。A、B 完成 `READY/ACK` 后，A 向 Store 回报 `CONNECT` 成功，Store 返回临时链 ID。
2. **拷贝。** 业务在 A 上显式调用 `smem_bm_copy()` 或 `smem_bm_copy_batch()`，传 `SMEMB_COPY_G2G` 和 `flags=0`。A 按目标 GVA 找到临时链，复用设备层 `TransferRemoteBatchAsync()` 提交 URMA 写入，再等待本次提交完成。B 的 DRAM 池接收写入。
3. **关链。** 业务将临时链 ID 传给 `close_link()`。Store 先等 A 执行 `CLOSE_SOURCE` 排空并关闭出站侧，再让 B 执行 `CLOSE_TARGET` 清理入站侧。两侧成功后，Store 删除记录。常规关链超时后可以用同一 ID 重试尚未完成的一侧。

图中蓝色是业务与 Store 控制阶段，绿色是 A 和 B 之间的 Provider 控制握手，橙色是 BM 调用与 URMA 写入。其中 **B → A 的握手 `ACK`** 确认通道可用，**A → Store 的 `CONNECT` 回执** 决定建链接口何时返回。

## 1. 调用方式与使用范围

这套接口提供 **按需建链、通过链路拷贝、用完关链**。KV 迁移是使用场景之一。当前实现要求两个 rank 都是活跃的 A5 standalone DRAM Provider，BM 侧使用 `HOST_SHM + DEVICE_URMA`。以下用 A 表示源 Provider，B 表示目标 Provider。

| 谁调用 | 公开接口 | 传什么 |
| --- | --- | --- |
| 持有本地 TCP Config Store 服务端句柄的代码 | `smem_config_store_create_link(store, A, B, timeout_ms, &link)` | 两个不同的 rank、非零毫秒超时和输出指针。Store 等目的端准入和源端握手均成功后返回 `SMEM_OK`，并写出非零句柄。失败时输出为 `0`。 |
| 源 Provider A | `smem_bm_copy(src_bm, &params, SMEMB_COPY_G2G, 0)` | A 的 BM handle、A 池内的源 GVA、B 池内的目标 GVA 和字节数。 |
| 源 Provider A | `smem_bm_copy_batch(src_bm, &params, SMEMB_COPY_G2G, 0)` | A 的 BM handle 和一组 `sources[]`、`destinations[]`、`dataSizes[]`，用 `batchSize` 指定条目数。同一下标对应一次写入。 |
| 持有同一 Store 句柄的代码 | `smem_config_store_close_link(store, link, timeout_ms)` | 创建时返回的句柄和非零毫秒超时。两端清理成功后句柄失效。关链失败且句柄仍有效时可重试。 |

`smem_temporary_link_t` 是 `uint64_t`。句柄由 Store 的实例内递增计数器分配，`0` 用于无效句柄或普通会话。调用方应将句柄和该 Store 实例绑定保存，Store 重启后丢弃旧句柄。拷贝使用 A 的 BM handle 和目标 GVA 选链，`link` 留给关链。 [公开声明](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/include/host/smem_config_store_api.h#L102) · [类型定义](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/include/host/smem_config_store_def.h#L20) · [ID 计数器](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.h#L171)

仓库提供的是这些独立入口。Store 收到 `CONNECT` 成功回执后返回句柄，MemCache 侧的业务调度随后要在 **A 上显式调用拷贝**，传入实际要搬的数据范围。Store 和 A 分进程时，由业务调度通知 A。单笔和批量接口均同步返回。实测探针把 Store 放在 A 的进程，跨方向拷贝由各自的源 Provider 发起。 [建链完成点](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2218) · [BM 公开拷贝声明](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/include/host/smem_bm.h#L238)

## 2. 两端初始化和入组

1. `SmemBmEntry::Initialize()` 根据本地池配置推导 Provider 角色并安装组回调。`MemEntityDefault::InitTransManager()` 创建 `UrmaProviderControlServer`。DRAM 池地址就绪后，`RegisterMemory()` 登记本地 Host VA、GVA 基址和大小，随后启动控制服务。 [BM 初始化](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L140) · [Provider 初始化](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/entity/hybm_entity_default.cpp#L1845) · [注册池](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L77)
2. `ExportEntityExchangeInfo()` 把本端 Provider 控制地址写进实体描述的 `nic` 字段。入组时，`Join()` 将实体描述作为 `baseInfo`、内存 slice 作为 `externalInfo` 一起上报，并设置 `supportsTemporaryLinks`。该能力也随链路状态响应上报，供重连后恢复。 [导出实体](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/entity/hybm_entity_default.cpp#L593) · [BM 入组](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L282) · [链路状态上报](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L528)
3. Store 记录 rank 的实体描述和能力。`GetTemporaryLinkTarget()` 确认两端已进入 `ACTIVE`、都有 DRAM Provider slice、都有实体描述并声明临时链路能力，然后复制 B 的 `rankBase_`。这就是后面 `CONNECT` 携带的 `destination`。 [目标查询](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L191)

## 3. 从 `create_link()` 跟到 URMA 握手

```mermaid
sequenceDiagram
    participant U as 业务调用方
    participant S as TCP Config Store
    participant A as 源 Provider A
    participant B as 目标 Provider B
    U->>S: create_link(A, B, timeout)
    S->>B: ARM，登记 A 和临时链 ID
    B-->>S: CONTROL_TEMPORARY_LINK_ACK，ARM 成功
    S->>A: CONNECT，携带 B 的实体描述
    A->>B: TCP 连接与 TEMPORARY_LINK_HELLO
    Note right of B: 匹配 rank 和 ID，选兼容卡，准备通道
    B-->>A: OFFER，包含 B 的端点、GVA、大小、内存 key
    Note over A: 创建 A 侧通道，导入 B 的内存描述
    A->>B: READY，A 通道就绪
    B-->>A: Provider 握手 ACK，B 通道就绪
    A-->>S: CONTROL_TEMPORARY_LINK_ACK，CONNECT 成功
    S-->>U: 返回临时链 ID
```

### 3.1 Store 先等 B 准入，再让 A 主动连接

`smem_config_store_create_link() → TcpConfigStore::CreateLink() → AccStoreServer::CreateLink()`。Store 检查两端控制连接及同方向重复建链，随后创建 `temporaryLinks_` 记录，保存两端的原 TCP 连接 ID。`RunTemporaryLinkCommand()` 先发 `ARM` 给 B，成功后再发 `CONNECT` 给 A。两步共用调用的截止时刻，每步分配独立的请求 ID。等待 ACK 时通过条件变量释放 Store 锁。 [Store 建链](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2188) · [发送和等待](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2263)

每条临时链路是一个有向的 Provider 对。A → B 和 B → A 各有自己的 ID。A 可以同时拥有 A → B 和 A → C，BM 批量调用按目标 GVA 逐条选链。上层 KV 分片在哪个 vLLM rank 和 MemFabric 需要建多少条链是两个维度，后者由这些分片实际落到的源池和目标池归属决定。目标都落在同一个 B 的 Provider 池时，一条 A → B 链即可覆盖这批数据。 [有向查重和链路分配](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2199)

`rankLinks_` 保存 rank 到 Store 的现有 TCP 控制连接，Store 借它下发命令。临时链路本身由 Store 的 `temporaryLinks_` 和两端 URMA 对象管理。A 用 `outgoingTemporaryLinks_[B]` 记录出向 ID，并用独立主动 manager 的 `links_[B]` 保持连接和 B 的内存范围。B 用 `temporaryLinkAdmissions_[A]` 等待握手，准入消费后由带临时 ID 的 session 承接。此结构让普通 rank 的入组连接不必随临时链路关闭。 [控制连接与临时记录](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2192) · [Provider 状态](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h#L63)

调用的 `timeout_ms` 是一次 Store 创建或关闭操作的预算。Store 每发一道命令把剩余毫秒数交给端点。端点换算本地截止时间，继续用原有 URMA 控制协议的收发与排空函数。普通 Proxy 建链继续使用 `UrmaProviderDeadline()`。这样临时链路的 ARM 和 CONNECT 不会各拿一份完整预算，普通 Proxy 的默认行为也不受影响。 [剩余预算](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2263) · [URMA 共用握手](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L208)

TCP Store 的控制消息使用 `CONTROL_TEMPORARY_LINK` 和 `CONTROL_TEMPORARY_LINK_ACK`，编号仍为 `13` 和 `14`。`TemporaryLinkCommand` 保存操作、链路 ID、两个 rank、超时与结果标记。只有 `CONNECT` 命令携带 B 的实体描述。 [操作和消息编号](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/smem_group_manager_def.h#L137) · [编码](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L457)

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

接收线程校验目标 rank 后交给独立 worker。worker 检查原连接是否仍建立，然后执行本端回调。B 执行 `ARM` 时，回调参数 `peer` 是 A。A 执行 `CONNECT` 时，`peer` 是 B。`HybmHandleProviderLink()` 根据本地 `entity` 句柄找到实体。 [收包和回执](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L1106) · [工作线程](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L144) · [BM 回调](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L793) · [HYBM 入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/hybm_big_mem_entry.cpp#L269)

- **B 的 `ARM`。** 控制服务检查接入状态、期限和占用情况，再把 `{id, deadline}` 放到 `temporaryLinkAdmissions_[A]`。这一步给后续 HELLO 留下准入记录。
- **A 的 `CONNECT`。** `ReadEntityExportInfo()` 解码 B 的实体描述。调用方验证格式、目标 rank 和 `nic` 的字符串边界，再从 `info.nic` 取得 B 对外公布的 IP 和端口。`return provider->HandleTemporaryLink(...)` 调用的是 A 本地的 Provider 控制对象。 [实体解析与分派](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/entity/hybm_entity_default.cpp#L563) · [Provider 命令分派](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L381)

### 3.3 A 拨号，B 给出 DRAM 池和访问 key

1. A 的 `ConnectTemporaryPeer()` 在第一张配置给 Provider 的卡上按需打开主动 `UrmaProxyTransportManager`。它借用该卡的既有 Host DRAM 设备映射，再把 A 的源池注册到这个主动 manager。
2. `ConnectRank()` 连接 B 的控制地址，发 `TEMPORARY_LINK_HELLO`。B 用 A 的 rank 找准入，匹配链路 ID 和期限，选择兼容设备后消费准入。
3. B 的 `OFFER` 是握手中的资源描述，包含 B 的 **DRAM 池 GVA、大小、MR key 和 URMA 端点描述**。A 用这些信息准备远端内存和通道。A 等本端通道就绪后发 `READY(status=BM_OK)`。B 确认本端通道和 A 的 `READY` 都成功，再回握手 `ACK`。A 得到成功 ACK 后保存 B 的池范围，标记本地链路 ready。
4. A 的握手结果沿 HYBM 栈返回给 SMEM worker。`job.reply(ret)` 把结果编码为 `CONTROL_TEMPORARY_LINK_ACK`，通过接收命令的 Store TCP 连接回送。Store 按链路 ID、请求 ID、操作、两端 rank 和原连接 ID 匹配回执，最后写出句柄。**B 到 A 的 ACK 对应 URMA 握手，A 到 Store 的 ACK 对应 CONNECT 命令。** [A 创建主动端](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L443) · [A 拨号](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L208) · [B 接入](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L147) · [Store 匹配回执](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2317)

## 4. 统一的拷贝入口如何提交临时链路写入

```text
smem_bm_copy() 或 smem_bm_copy_batch()
  → SmemBmEntry::DataCopyBatch()（单笔先包装成一个条目）
  → hybm_data_batch_copy()
  → MemEntityDefault::BatchCopyData()
  → UrmaProviderControlServer::WriteViaTemporaryLink()
  → UrmaProxyTransportManager::WriteViaTemporaryLink()
    → DeviceUrmaTransportManager::TransferRemoteBatchAsync()
    → DeviceUrmaTransportManager::SynchronizeRanks()
```

### 4.1 为什么把分流移到 `BatchCopyData()`

`cfc9ca88a` 将 Provider 的单笔和批量拷贝统一到 HYBM 批拷贝入口。SMEM 在明确收到 Provider 的 `SMEMB_COPY_G2G` 时，把方向定为 `HYBM_GLOBAL_HOST_TO_GLOBAL_HOST`，因为业务传的是两个 DRAM 池的 GVA。单笔包装一条记录后也走 `DataCopyBatch()`。由 `hybm_data_batch_copy()` 统一检查批量参数，减少重复转发。 [SMEM 单笔转批量](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L523) · [SMEM 批量入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L629) · [HYBM 批量入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/hybm_data_op_entry.cpp#L230)

`MemEntityDefault::BatchCopyData()` 在 `SetThreadAclDevice()` 和通用 `dataOperator_` 判空之前匹配 **DRAM GVA 到 DRAM GVA、实际持有 URMA Provider 控制服务**。这个位置满足 standalone Provider 初始化时跳过通用 DataOperator 的约束。临时分支校验同步调用约定（`flags = 0`、传给 HYBM 的 stream 为空），再交给 Provider 控制对象。原转发层捕获的 `std::bad_alloc` 转移到这一分支，防止分配异常越过 `noexcept`，仍返回 `BM_MALLOC_FAILED`。SMEM 临时分支继续映射参数错误和断连错误。 [Entity 分流](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/entity/hybm_entity_default.cpp#L1324) · [Provider 初始化分支](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/entity/hybm_entity_default.cpp#L1927)

`UrmaProviderControlServer::WriteViaTemporaryLink()` 负责传输前的适配。Provider 和主动客户端都用 `WriteViaTemporaryLink()` 表达 A 主动写入，这条路径继续复用通用的 `hybm_data_batch_copy()` 和 `TransferRemoteBatchAsync()`。它持有 A 的本地池信息及主动 manager，锁住临时链路生命周期，校验整批源 GVA、非空目标和非零长度，再用 `源池 Host VA 基址 + (src_gva - 源池 GVA 基址)` 得到每笔源 HVA。从这一层往下，源已经是本地 HVA，目标依旧是 B 的 GVA，所以交给设备提交时使用 `HYBM_LOCAL_HOST_TO_GLOBAL_HOST`。 [源池检查与地址转换](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L417)

### 4.2 `OFFER` 的目标信息在两处使用

| 存放位置 | 内容 | 用在什么地方 |
| --- | --- | --- |
| A 的主动 manager 中 `links_[B]` | `temporaryLinkGvaBase`、`temporaryLinkPoolSize` 和 ready 状态 | `ResolveTemporaryLinkRanks()` 对每个 `dst_gva` 遍历已就绪链，先按起始地址找到 B，再用真实长度校验整段。在同一批里写 B、C 时，每笔得到独立的目标 rank。起始地址找不到就绪链时返回 `BM_NOT_CONNECTED`，在池内起步但整段越界时返回 `BM_INVALID_PARAM`。 |
| 设备 manager 中 `remoteRanks_[B].imports` | `RemoteRegistration` 的 GVA 基址、大小和 HCOMM 导入后的内存视图 | `ConnectRank()` 用 `OFFER.gvaBase` 更新 `OFFER.memoryKey` 的地址索引，再交给 `Prepare()`。设备通过 HCOMM 导入 key，提交时按 B 的 rank、`dst_gva` 和长度找到注册区间，将目标地址解析为 `view.addr + (dst_gva - registration.addr)`。 |

前者回答「这笔走哪个 peer」，后者回答「这个 peer 实际导入了哪段内存，设备该往哪个地址写」。普通 standalone Provider 的组内 DRAM 导入只解码描述，Provider 分支跳过远端池登记，因此临时 G2G 的远端依据是握手导入的注册记录。 [OFFER 导入及就绪状态](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L250) · [目标 GVA 选链](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L523) · [保存导入注册](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1941) · [按 rank 查注册区间](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1525) · [远端地址换算](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2592) · [Provider 的常规导入](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L343)

### 4.3 为什么可以共用 `TransferRemoteBatchAsync()`

`1a40a1e27` 将批量提交统一到 `TransferRemoteBatchAsync()`。`WriteViaTemporaryLink()` 完成整批选链和连通检查，然后按 **8190 个描述符**的设备上限切分。每片构造现有的 `RankGroupMap`，键为 `(A, 目标 rank)`，值为片内索引。用片内索引是因为传入的是切过的三组地址和长度数组。每片提交后同步实际提交的 `batchRanks`，完成后再推进下一片。 [构造分组并同步](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L471) · [描述符上限](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/under_api/vendor/ascend/dl_hcomm_api.h#L48)

| 底层规则 | 普通提交 | 临时链路提交及原因 |
| --- | --- | --- |
| 选择方式 | 既有入口转发为 `BatchMode::DEFAULT` | 只有 URMA 内部从 `WriteViaTemporaryLink()` 显式传入 `BatchMode::TEMPORARY_LINK`，让两条调用路径共用实现。 |
| 目标 GVA | 先用 `HybmVaManager` 检查全局地址，再查已导入注册 | 用已选目标 rank 的远端注册做权威检查，跳过普通 VA 表的额外查找。`ResolveRemoteAddressLocked()` 仍校验整段并完成地址转换。 |
| 未注册源地址 | 进入 `unregisteredGroups`，普通调用方可做 fallback | 返回 `BM_INVALID_PARAM`，且在 kernel 提交之前结束本片。否则同一片里的其他有效项可能已经写入。 |
| 方向和分组 | 共用的多 rank、读写和本地分组逻辑 | 临时模式要求每组是本地源写远端，避免误落入本地拷贝分组。 |

两种模式最终共用描述符生成、通道分组和 `LaunchMultiRankBatchLocked()`。临时链路模式只改变设备提交前的校验规则。整个调用同步完成，若后续分片失败，先前已完成的分片仍可能对 B 可见。 [模式定义](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L146) · [地址校验与错误](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2669) · [共享提交](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3014)

## 5. 关闭、重试和 context 管理

1. **先源后目标。** `CloseLink()` 先给 A 发 `CLOSE_SOURCE`，A 按 peer 和链路 ID 找到出站链，排空并关闭。还有其他出站链时只移除这个 peer，最后一条关闭后释放主动 manager。然后 Store 给 B 发 `CLOSE_TARGET`，B 用 `RemoveTemporaryRank()` 清理匹配的准入或会话。两端 ACK 成功后删除 Store 记录。 [Store 关链](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2234) · [源端清理](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L485)
2. **成功进度可复用。** Store 收到匹配的成功 ACK 就记录 `sourceClosed` 或 `targetClosed`。若源端已确认、目标端失败或超时，重试只向目标发令。若源端的 ACK 未得到确认，也会继续重试源端。关链命令的剩余时间用于端点排空等待。 [发令及进度记录](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2263) · [重试用例](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/test/ut/testcase/smem/store/test_tcp_config_store_server.cpp#L360)
3. **批量和单会话共用 `RemoveSimpleRank()`。** 普通 `RemoveRanks()` 继续更新 rank 移除代次、按列表依次处理，并用 ID `0` 匹配普通会话。它在循环外保存 ACL context，整批结束后恢复。临时入口 `RemoveTemporaryRank()` 管理单次调用的 context，再调用同一个 `RemoveSimpleRank()`。清理时仍需切换到该会话所属设备的 context。 [普通和临时入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L300)
4. **会话存活与匹配分别校验。** `RemoveSimpleRank()` 从表里复制 `shared_ptr<Session>`，释放表锁后仍能持有会话。拿到单会话 `cleanupMutex` 后再检查表中是否还是同一个对象。随后按需要发送 `DRAIN`，等待 `QUIESCED` 或会话结束，再释放设备传输资源并关闭 socket。会话线程退出时也可调用临时入口，双方共用清理锁。 [单会话实现](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L327)
5. **失败和断链回收。** 创建失败、rank 离组或断开控制连接时，Store 标记取消，向仍可能持有资源的端点发关闭命令，并由巡检补发待确认的清理。客户端检测到 Store 断线时丢弃待执行的旧命令，并排入本地 `RESET`。普通 peer 枚举和移除按 ID `0` 筛选。Provider 停机先关闭借用第一张卡映射的主动 manager，清理成功后才释放设备。 [Store 回滚](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2355) · [端点 RESET](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L133) · [Provider 停机](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L582)

**为什么普通移除跳过临时准入表。** `965648f1b` 在 `RemoveSimpleRank()` 查 `temporaryLinkAdmissions_` 前增加 `temporaryLinkId != 0`。普通 `RemoveRanks()` 以 ID `0` 进入，只需找普通会话。非零 ID 的临时关闭才查准入并按 ID 删除，随后仍按 `(rank, temporaryLinkId)` 核对会话。这个修改让普通清理跳过一次无用的准入查找，并明确约束两种入口可以清理的状态。 [准入守卫与会话匹配](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L327)

**为什么线程回收看 `finished`。** Worker 先标记 `ended` 唤醒正在等排空的一方，随后还要回收临时会话并再拿 `mutex_`。Accept 线程原来在持有该锁时按 `ended` 回收 worker，延长后的清理会造成互等。现在 worker 做完清理才写 `finished`，Accept 线程据此 `join()`。 [Accept 线程回收](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L118) · [Worker 结束与清理](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L285)

扩容的 `ADD_SLICES` 广播会在 Group Manager 锁内记录目标列表，释放锁后再走 Store 发送路径，避免与 `CreateLink()` 查询组状态时形成相反的锁顺序。 [锁外广播](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L298) · [建链查组状态](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2188)

## 6. 验证范围

| 版本或范围 | 已有证据 | 能证明的内容 |
| --- | --- | --- |
| `7c6df1129` 的 A5 双向实测 | [A5 实测报告](a5-standalone-kv-transfer.md)记录单台 Ascend950DT 主机上的两个逻辑节点、两个 Provider 和四个 Proxy。本地和跨逻辑节点的 Proxy 基线各 `4/4` 通过。Provider 两个方向各完成 `32,761` 项写入，目的区逐字节一致。 | 该版的双向独立句柄、关闭和重建。只关 B → A 后，B 写 A 返回 `SMEM_NOT_CONNECTED` 且预填内容保持，A → B 同期继续可写。 |
| `7c6df1129` 的 A5 三节点补测 | 同一报告记录 3 个 Provider、4 个 Proxy。A 同时持有 A → B 和 A → C，按目标分别提交两批，各 `2 × 64 KiB`，两端读回一致。单独关闭 A → B 后，A → C 继续可写。 | 该版同一源的两个目标可以共存和独立关链。这次实测按目标分两批。 |
| `7c6df1129` 及更早的源码检查 | 旧文档记录生产文件和 Store 部分单测的 Linux 目标交叉编译、控制消息冒烟、关链 ACK 与 context 清理模拟。URMA 和 BM 的三个单测文件受原有 GCC 专用 mock 转换限制，未通过当时的 Clang 交叉编译。 | 当时的协议、清理及交叉编译范围，证据绑定到原代码版本。 |
| `b651e527f` 的 A5 Python 复测 | [Python 复测报告](a5-standalone-kv-transfer.md#前一轮复测-单文件-python-入口)记录同一台 Ascend950DT 上的 3 个 Provider、4 个 Proxy，7 个 rank join 成功。A 的两个 Proxy 双向各拷贝 64 KiB 成功；A → B 和 A → C 同时就绪时，每个目标各写一批 `2 × 64 KiB`，由对应 Provider 和本地 Proxy 逐字节校验。 | 关闭 A → B 后再写 B 返回 `-2014`（`SMEM_NOT_CONNECTED`）且目标仍为预填的 `0xA5`，A → C 继续可写。再关闭 A → C 后两端都拒绝写入，两块目标区均保持预填值，脚本打印 `PASS`。这轮分别向 B、C 发两批，混合目标的单批及反向 B → A 未纳入本轮。 |
| `b651e527f` 的 A5 混合目标补测 | [混合目标补测报告](a5-standalone-kv-transfer.md#最新补测-一次-g2g-batch-写两个目标-provider)记录 A 在一次 `smem_bm_copy_batch()` 中分别向 B、C 写一项 64 KiB。调用返回 0，两个目标的 Provider 和本地 Proxy 均逐字节校验通过。 | 验证同一批按目标 GVA 正确分组。关 A → B 后，A → C 仍能写入。 |
| `893f4645c` 的改名检查 | `git diff --check` 通过，Provider 声明、定义、HYBM 调用和现有 UT 调用各更新一处。 | 执行 `bash script/run_ut.sh --fast TemporaryLink` 时，环境缺少 `cmake`，未运行到测试。A5 实测对应上面的 `b651e527f`。 |
| `e6a92aeeb` 的格式整理 | 核对这笔提交相对 `893f4645c` 只涉及格式和注释，`git diff --check` 通过。 | 本次更新范围是流程图与说明。A5 真机结果对应上面的 `b651e527f`。 |

当前回归入口包括 [Store 建拆与重试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/test/ut/testcase/smem/store/test_tcp_config_store_server.cpp#L288)、[能力位编解码](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/test/ut/testcase/smem/store/test_message_packer.cpp#L256)、[统一 HYBM 入口和普通 Proxy 共存](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L403)、[分批上限](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L482)、[导入视图和提交前拒绝](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L4460) 和 [SMEM 单笔与批量分流](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/test/ut/testcase/smem/smem_bm_entry_test.cpp#L631)。Linux 环境可用 `bash script/run_ut.sh --fast TemporaryLink` 执行相关用例，aarch64 按仓库说明设置 `MF_UT_BUILD_TYPE=DEBUG`。

## 7. 逐提交说明

以下按进入 `kv_trans` 的顺序列出。第 8 节按当前代码定位。

| 提交 | 改动和原因 |
| --- | --- |
| [`87eee5963`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/87eee5963a773a9fc0245f56d8c6a5208fe1469e?ref=kv_trans) | 提供可独立创建和释放的 A→B 控制链路。Store 用独立句柄串行执行 `ARM`、`CONNECT`，B 用同一个 ID 给握手准入。这样 Provider 仍能沿用原来的入组和 Proxy 会话规则。这个提交只打通建链和关链，随后才接上写入。 |
| [`a99428c91`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/a99428c91807592483153381b5b23d1c88b3dde1?ref=kv_trans) | Store 改为读取 Provider 声明的能力。standalone Provider 跳过通用 DataOperator，基于本地 SHM/URMA DataOperator 的判定会把符合条件的 Provider 排除。JOIN 和 LINK_STATE 用可选字段上报能力，普通消息仍可按原格式编码。回收同步细化到每个 session，并把截止时间送到底层，缩小临时操作对普通 Proxy 会话的影响。 |
| [`f0c247b10`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/f0c247b10436275112dbc67243c4dd5e2d841204?ref=kv_trans) | 把源 Provider 的 G2G 调用接到临时客户端，并在建第一条临时链路时借用一张 Provider 卡的 context 和本地池映射。这样可以主动写入 B，并复用 Provider 已有的内存资源。关闭时先清理临时客户端再释放它借用的卡资源。 |
| [`9333c225e`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/9333c225e8e51c5e2e8c9ee55171e9cce7574c5c?ref=kv_trans) | 把单笔和批量收敛到批量实现，整批先检查源范围和目标链路，提交按 HCOMM 每次最多 8190 个条目切分。这样避免每项都单独提交和同步，也避免遇到后面一个明显无效的地址时已经提交了前面的分片。 |
| [`7f4c02be2`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/7f4c02be2f7457aa5ff8de1f933f38e05d10c7f0?ref=kv_trans) | 为关链记录源端、目标端各自的成功回执，使超时重试只补做尚未确认的一侧。源端按 peer 和 ID 幂等清理，过期 `CLOSE` 不会拆掉新链路。建链失败的补偿统一处理，并把 `ADD_SLICES` 的发送移到组管理器锁外，避免回调取 Store 锁时与建链查询形成反向加锁。 |
| [`60900c34c`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/60900c34cc8b532b244fda296858b86b58fe4088?ref=kv_trans) | 将内部类型、操作和日志统一称为临时链路，使用 `smem_temporary_link_t` 表示公开句柄。统一命名让控制操作和连接生命周期的含义一致，函数签名所用的底层类型、控制操作编号和报文值保持兼容。 |
| [`7c6df1129`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/7c6df11292b75c1d184f96bdd5cb169f24be1ae2?ref=kv_trans) | 普通 `RemoveRanks` 一次进入保存 ACL context 的作用域，再逐个清理 rank，避免每个 rank 重复保存和恢复。临时 `RemoveTemporaryRank` 保留单 rank 入口，两者都复用 `RemoveSimpleRank`；临时清理 worker 也通过该入口获得正确的 context。 |
| [`1a40a1e27`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/1a40a1e278ae32b1ae65ef3a2adc41ca50c772e4?ref=kv_trans) | 统一使用设备层的 `TransferRemoteBatchAsync`，复用描述符生成和批量提交。建链时已导入 B 的内存视图，拷贝时用目标 GVA 找 rank，再把分组交给现有 `TransferRemoteBatchAsync`。底层模式只放过通用 GVA 表检查，仍检查注册、导入和边界，临时路径也拒绝借道普通未注册回退。 |
| [`cfc9ca88a`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/cfc9ca88a521f97e24b94a08d7b9ba69347a3604?ref=kv_trans) | 去掉 SMEM 和 HYBM 的专用拷贝转发层，单笔包装后与批量一起进入 `hybm_data_batch_copy`。`MemEntityDefault::BatchCopyData` 在访问 DataOperator 之前识别 URMA Provider 的 G2G，再交给该 Provider 已有的临时客户端；普通调用保留既有 DataOperator 路径。 |
| [`965648f1b`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/965648f1bd4c24e6f270895c737bf0dead94b63e?ref=kv_trans) | 普通 `RemoveRanks` 使用 ID 0，只需回收普通 session，所以在 `RemoveSimpleRank` 跳过临时准入表查询。临时关闭仍按 rank 和非零 ID 匹配后才清除准入，保留代际隔离。 |
| [`b651e527f`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/b651e527f2226bd193df54d7b14f6e1bc5acdb3a?ref=kv_trans) | 清理主仓通用 BM C API 指南中为本场景加入的两段说明。此提交只改文档；本文保留 standalone 的条件和调用链。该指南相对分支基线无净变化，所以未计入下面 35 个文件。 |
| [`893f4645c`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/893f4645c4bb9c3580f504aa672be6ce74cc0dea?ref=kv_trans) | Provider 的临时链路入口统一为 `WriteViaTemporaryLink()`，与主动客户端一致，用函数名明确源端主动写。同步更新声明、定义、HYBM 分流调用和现有单测。 |
| [`e6a92aeeb`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/e6a92aeeb7fd986a0e0e77d86a5f6b6b9062df40?ref=kv_trans) | 整理 URMA、BM、Store 声明和已有 UT 的格式。临时链的接口和执行顺序保持一致。 |

## 8. 逐文件说明

以下 35 个文件是相对代码基线的净改动。链接固定到 `893f4645c`。

### SMEM API 与 Store 控制面

| 文件 | 改动和原因 |
| --- | --- |
| [`smem_config_store_api.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/include/host/smem_config_store_api.h) | 公开 `create/close` 的签名和参数约定，让业务用 Store 句柄和两个 rank 建链，并用返回的临时句柄精确关链。 |
| [`smem_config_store_def.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/include/host/smem_config_store_def.h) | 用 `smem_temporary_link_t` 表示 Store 分配的 64 位临时链路句柄，供调用方在关链时引用同一条链路。 |
| [`smem_config_store_api.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/smem_config_store_api.cpp) | 检查句柄、输出指针、不同的 src/dst 和非零超时，创建失败时输出 0，检查后交给 TCP Store。把外部参数和内部有状态操作隔开。 |
| [`smem_group_manager_def.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/smem_group_manager_def.h) | 给入组及状态结构增加能力位，定义 `TemporaryLinkCommand` 和两种 Store 报文编号。`TargetRank()` 根据 HYBM 定义的操作码选择 A 或 B。 |
| [`smem_group_command_async_dispatcher.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.h) | 新增 BM 到 Store 客户端的临时链路回调，以及包含命令、连接状态检查和完成回执的 worker 队列元素，给独立的生命周期操作提供执行入口。 |
| [`smem_group_command_async_dispatcher.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp) | 把可能阻塞的建链和清理投给专用 worker，让 TCP 接收线程继续收消息；检查来自原连接的请求是否仍有效，断线时清理排队任务并将本地 `RESET` 交给同一个 worker。 |
| [`smem_group_manager_server.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h) | 声明目标描述查询，为每个 rank 保存能力；让 Store 读取与同一份入组状态一致的 Provider 资格和目标描述。 |
| [`smem_group_manager_server.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp) | 入组和 `LINK_STATE` 写能力，rank 重置时清空；查询同时确认两端 `ACTIVE`、角色和 DRAM slice 就绪。未就绪返回 `SM_NEED_RETRY`，未声明能力返回 `SM_INVALID_PARAM`。扩容播报先快照活跃 rank 再解锁发送，消除组管理器锁和 Store 发送路径的反向加锁。 |
| [`smem_message_packer.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_message_packer.h) | 声明命令和 `ACK` 共用的打包、解包入口，让收发两端对字段布局与合法值使用同一规则。 |
| [`smem_message_packer.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp) | `JOIN`/`LINK_STATE` 只在声明支持时追加能力字节，缺省读作 false。临时命令和 `ACK` 用 requestId 关联，固定正文包含 ID、src、dst、剩余超时、失败位，只有 `CONNECT` 命令带目标描述；本地清理用的 `RESET` 不接受从网络发入。这样可定位过期回执并及时拒绝格式错误的命令。 |
| [`smem_tcp_config_store.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.h) | 声明本地 `CreateLink/CloseLink` 转发和客户端命令处理，区分服务端发起的接口与客户端接收的回调。 |
| [`smem_tcp_config_store.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp) | 对外操作要求本地 TCP Store 服务端已启动；客户端解析并确认目标是本 rank，再异步交给 worker，完成后沿原连接回 `ACK`。连接断开时触发 `RESET`，收掉当前控制连接所依赖的临时状态。 |
| [`smem_tcp_config_store_server.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.h) | 单独存储临时链路 ID、握手及关链进度、待处理 `ACK` 和状态同步对象，使生命周期和普通组建链规则各自独立。 |
| [`smem_tcp_config_store_server.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp) | 创建时保留有向 src/dst 槽位，等 B `ARM` 后再发 A `CONNECT`；发送与等待使用同一创建预算，按请求、操作、链路及发送者匹配 `ACK`。失败补偿、断线唤醒和清理、分侧确认 CLOSE 均按临时链路 ID 处理，避免残留状态和旧回执影响新链路。 |

### BM 和 HYBM

| 文件 | 改动和原因 |
| --- | --- |
| [`smem_bm_entry.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/smem_bm/smem_bm_entry.h) | 声明 `SupportsTemporaryLinks()`。BM 用它在入组时上报临时链能力，并识别使用这条路径的 G2G 拷贝。 |
| [`smem_bm_entry.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/smem_bm/smem_bm_entry.cpp) | 入组及状态回复提供临时能力，注册组回调把控制命令和截止时间交给 HYBM。URMA Provider 的 G2G 单笔包装成一条 batch，批量复用 `hybm_data_batch_copy`；两种公开 BM 拷贝签名都继续承接原来的调用。 |
| [`hybm_types.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/common/hybm_types.h) | 统一 `ARM`、`CONNECT`、`CLOSE_SOURCE`、`CLOSE_TARGET`、`RESET` 操作枚举，让 Store、实体和 URMA 层共享同一个定义。 |
| [`hybm_common_include.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/common/hybm_common_include.h) | 声明内部控制桥接及单调时钟的截止时间类型，供 SMEM 下发控制命令。拷贝走现有 HYBM 批量入口，控制和数据各有明确的调用入口。 |
| [`hybm_big_mem_entry.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/hybm_big_mem_entry.cpp) | 新增控制命令从 handle 到实体的内部转发。拷贝经 `hybm_data_batch_copy` 进入 `BatchCopyData`，各类批量调用共用同一个 HYBM 入口。 |
| [`hybm_entity_default.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/entity/hybm_entity_default.h) | 新增 `HandleProviderLink()` 声明，承接 HYBM 内部桥接转发来的操作、对端 rank、链 ID、目标描述和截止时刻。 |
| [`hybm_entity_default.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/entity/hybm_entity_default.cpp) | `HandleProviderLink()` 检查本地服务是不是 `UrmaProviderControlServer`，处理 `CONNECT` 时用已有 `ReadEntityExportInfo()` 解码 B 的实体描述，并从 `nic` 取控制服务地址。`BatchCopyData()` 在进入通用 DataOperator 前，把符合条件的 Provider G2G 转给 `WriteViaTemporaryLink()`。 |

### URMA 建链与拷贝

| 文件 | 改动和原因 |
| --- | --- |
| [`urma_provider_protocol.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.h) | 在已有报文编号尾部增加 `TEMPORARY_LINK_HELLO`，在消息模型增加 64 位临时 ID，分辨主动 Provider 握手和普通 Proxy `HELLO`。 |
| [`urma_provider_protocol.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp) | 编码和解码临时 `HELLO` 时增加 8 字节 ID，拒绝零 ID、失败状态或长度不符；普通 `HELLO`/`OFFER` 保持原布局。临时源用同一 ID 与 B 的 `ARM` 准入对上。 |
| [`urma_provider_device.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h) | 暴露现有 Provider 卡的池映射地址。临时客户端在来源 Provider 的映射上注册源池，借用已打开的设备和映射完成传输。 |
| [`urma_provider_control_server.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h) | 定义目标准入表、出向 peer→ID 表和临时客户端，用 session ID、`cleanupMutex` 与 `finished` 区分普通连接、匹配的临时连接和正在回收的连接。 |
| [`urma_provider_control_server.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp) | 接收 `ARM` 或执行 `CONNECT`/CLOSE/`RESET`。首次出向连接懒建临时客户端并注册源池；B 按 A 的 rank 和 ID 准入。清理按 session 串行，分别标记收包循环结束和工作线程可回收，并在释放 Provider 卡前关掉借用资源的客户端。`WriteViaTemporaryLink` 接收 Provider 的拷贝请求，通过主动 manager 提交，适用于未初始化 DataOperator 的 Provider。 |
| [`urma_proxy_transport_manager.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.h) | 为 Provider 所用的客户端声明带 ID、截止时间的建链及关链、拷贝操作。每条 link 保留由 `OFFER` 获得的池范围，用于通过目标 GVA 找 B。 |
| [`urma_proxy_transport_manager.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp) | 复用现有客户端的打开、握手、地址导入和通道能力，转交 deadline，按目标 GVA 校验范围并分组，按上限切出若干子批调用通用 URMA 提交并等待。普通 Proxy 的客户端实例继续管理自身的普通连接。 |
| [`device_urma_transport_manager.h`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h) | 在传输层定义 `BatchMode` 和带模式的重载，旧调用默认沿用原有签名。临时模式到此为止，上层 API 无需新增 mode。 |
| [`device_urma_transport_manager.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp) | 临时模式用已导入的 `remoteRanks_` 范围和本地注册校验，准备 HCOMM channel/descriptor 后共用 `LaunchMultiRankBatchLocked`；识别到未注册源时在本分片 kernel 发射前失败。普通模式继续原有 GVA 检查和未注册分组处理。 |

### 回归测试

| 文件 | 改动和原因 |
| --- | --- |
| [`device_urma_transport_manager_test.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp) | 构造已导入的目标池和跨 rank 分组，检查临时模式确实使用导入池进行提交，并检查未注册源不会额外发射 kernel。 |
| [`provider_urma_path_test.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp) | 覆盖无 DataOperator 时的 `ARM`、ID 匹配、与普通 Proxy 并存、关链超时以及批次切分。经真实 HYBM 入口的用例固定了 Provider 分流位置和拷贝传参。 |
| [`smem_bm_entry_test.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/test/ut/testcase/smem/smem_bm_entry_test.cpp) | 固定 Provider 单笔包装为一次批量调用、批量只 dispatch 一次、普通 Proxy G2G 保持原调用，防止收敛入口时改变路由。 |
| [`test_message_packer.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/test/ut/testcase/smem/store/test_message_packer.cpp) | 验证 `JOIN` 和 `LINK_STATE` 都可带或省略能力字段，保证省略时不会误判旧节点支持临时链路。 |
| [`test_tcp_config_store_server.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/test/ut/testcase/smem/store/test_tcp_config_store_server.cpp) | 验证目标 Provider 未就绪或未声明能力时拒绝建链，成功时按顺序发送控制命令，并验证关链、重试与普通 membership 隔离。 |

## 9. TCP Store 目录索引

第 8 节列出了整个 `kv_trans` 相对基线的 35 个改动文件。下面列出 `src/smem/csrc/config_store/tcp_store/` 在同一提交下的全部 16 个文件，方便从编辑器里的文件名找到对应职责。

| 文件 | 职责 |
| --- | --- |
| [smem_tcp_config_store.h](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.h) | 声明 `TcpConfigStore`，包含 Store 客户端接口、组管理入口、请求上下文以及本地 `CreateLink()`、`CloseLink()` 的入口。 |
| [smem_tcp_config_store.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp) | 实现 TCP Store 的连接、键值读写、watch、收包与重连。建链 API 转给本机 `accServer_`。Provider 收到临时命令时，`HandleTemporaryLink()` 校验目标 rank、安排执行并准备回执。控制连接断开时请求本地 `RESET`。 |
| [smem_tcp_config_store_server.h](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.h) | 声明 `AccStoreServer`。`rankLinks_` 保存 rank 到 Store 的 TCP 控制连接。`temporaryLinks_` 按临时链 ID 保存本次命令、两端原 TCP 连接 ID、ACK 和关闭进度。 |
| [smem_tcp_config_store_server.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp) | 实现 Store 的键值服务、控制消息处理和连接维护。`CreateLink()` 编排 `ARM → CONNECT`，`CloseLink()` 编排 `CLOSE_SOURCE → CLOSE_TARGET`。`RunTemporaryLinkCommand()` 下发并等待，`HandleTemporaryLinkAck()` 核对回执并唤醒等待者。建链失败或 rank 断线后安排补偿清理。 |
| [smem_group_manager_server.h](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h) | 声明服务端的 rank 状态、实体描述、普通链路状态表和状态转移，额外记录各 rank 的 `supportsTemporaryLinks`，并提供临时链目标查询。 |
| [smem_group_manager_server.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp) | 管理入组、退出、重连状态回报和普通组建链。`GetTemporaryLinkTarget()` 检查 A、B 都是已就绪且声明支持临时链的 Provider，然后取出 B 的 `rankBase_`。 |
| [smem_group_manager_client.h](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_group_manager_client.h) | 声明普通组管理命令的本地执行器及其回调，例如白名单变更、普通建链、查询链路状态和导入新增 slice。 |
| [smem_group_manager_client.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_group_manager_client.cpp) | 把普通组管理命令交给已注册的本地回调，并保存查询到的链路状态，供 `TcpConfigStore` 生成状态回复。 |
| [smem_group_command_async_dispatcher.h](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.h) | 声明普通命令队列和临时链专用队列。临时任务同时保存命令、`requestId`、截止时间、连接状态检查和完成回调。 |
| [smem_group_command_async_dispatcher.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp) | 普通任务由 `BackgroundThread()` 执行。临时链任务由 `RunTemporaryLinkJobs()` 串行执行，调用 BM 注册的 HYBM 转发回调，执行完再触发回执。Store 连接断开时清掉待执行任务并安排本地 `RESET`。 |
| [smem_message_packer.h](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_message_packer.h) | 声明通用 `SmemMessage` 结构和编解码接口，包括入组、状态回报、临时链命令和临时链回执。 |
| [smem_message_packer.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp) | 实现字段布局和格式检查。`JOIN`、`LINK_STATE` 可携带临时链能力。`PackTemporaryLink()`、`UnpackTemporaryLink()` 负责命令和回执，只有下发 `CONNECT` 时附上 B 的实体描述。 |
| [smem_prefix_config_store.h](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_prefix_config_store.h) | 实现 `PrefixConfigStore`，给键加上命名空间前缀，将键值读写、监视等操作转交给底层 Store。 |
| [smem_tcp_config_store_ssl_helper.h](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_ssl_helper.h) | 把 Store 的 TLS 配置转成 ACC 客户端或服务端的 TLS 选项，准备证书和私钥配置。 |
| [etcd_state_store.h](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/etcd_state_store.h) | 声明可选的 etcd 状态存储接口，用于保存和恢复普通 group 的 rank、链路及实体信息。 |
| [etcd_state_store.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/etcd_state_store.cpp) | 实现状态序列化、写入重试、链路状态后台刷盘和恢复。当前分支的临时链操作进度由 `AccStoreServer` 的内存表维护。 |

### 从哪一行开始读

1. **看 Store 为什么接受建链请求。** 从 `AccStoreServer::CreateLink()` 看 A、B 到 Store 的控制连接和同向链去重，再跳 `GetTemporaryLinkTarget()` 看入组资格及 B 的 `destination`。 [smem_tcp_config_store_server.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2188) · [smem_group_manager_server.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L191)
2. **看谁发送 `ARM` 或 `CONNECT`。** 从 `RunTemporaryLinkCommand()` 跳到 `SendTemporaryLinkCommandLocked()`，根据 `TargetRank()` 找现有的 rank 控制连接，再打包并发送。同一次建链复用链 ID，两次命令各有自己的 `requestId`。 [smem_tcp_config_store_server.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2263) · [smem_tcp_config_store_server.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2305)
3. **看 Provider 收到后在哪里执行。** `TcpConfigStore::HandleTemporaryLink()` 收包并入队，`RunTemporaryLinkJobs()` 在本机线程里调用 BM 注册的回调，执行完成后由 `reply` 发 `CONTROL_TEMPORARY_LINK_ACK`。Store 在 `HandleTemporaryLinkAck()` 核对链 ID、rank、TCP 连接 ID、操作和请求 ID，再唤醒等待线程。 [smem_tcp_config_store.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L1106) · [smem_group_command_async_dispatcher.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L144) · [smem_tcp_config_store_server.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2317)
4. **看正常关链和失败补偿。** `CloseLink()` 先关源端，再关目标端，保留已经成功的进度。`AbortTemporaryLinkLocked()` 对仍需清理的端点发关链命令，`RetryTemporaryLinkCleanupLocked()` 在后台补发或移除已经完成的取消记录。 [smem_tcp_config_store_server.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2234) · [smem_tcp_config_store_server.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2355) · [smem_tcp_config_store_server.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2393)

这里涉及两条 TCP 控制路径。Store 与各 Provider 之间的命令由 `smem_message_packer.cpp` 编解码，回执是 `CONTROL_TEMPORARY_LINK_ACK`。A 收到 `CONNECT` 以后才连 B 的 Provider 控制地址，A 和 B 之间的 `HELLO → OFFER → READY → ACK` 由 HYBM 的 `urma_provider_protocol.cpp` 编解码。后者成功后，A 才向 Store 送回 `CONNECT` 的成功回执。 [smem_message_packer.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L457) · [URMA 握手编解码](https://gitcode.com/nbbb24/memfabric_hybrid/blob/893f4645c4bb9c3580f504aa672be6ce74cc0dea/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp#L58)
