# A5 standalone Provider 迁移链路首版实现说明

- **日期** 2026-12-08
- **代码基线** Ascend/memfabric_hybrid `master`，`892a9b6fd0deac9d182b9e3e01239bad1cfa7565`
- **实现状态** 源码变更位于 MemFabric Hybrid 工作区，本仓记录实现和验证结果
- **关联设计** [A5 standalone Provider 间按需建链与数据迁移](a5-standalone-provider-migration-design.md)

## 1. 接口与范围

首版由持有 TCP Config Store 服务端句柄的上层应用创建和关闭迁移链。`src_rank` 和 `dst_rank` 是同一 Store 内两个不同的 A5 standalone DRAM Provider，均需已完成 Join 并处于 `ACTIVE`。链路方向由源 Provider 指向目的 Provider。应用使用毫秒超时和非零链路句柄管理此次会话。

```c
typedef uint64_t smem_migration_link_t;

int32_t smem_config_store_create_link(smem_config_store_t store, uint32_t src_rank,
                                     uint32_t dst_rank, uint32_t timeout_ms,
                                     smem_migration_link_t *link);

int32_t smem_config_store_close_link(smem_config_store_t store, smem_migration_link_t link,
                                    uint32_t timeout_ms);
```

| 调用 | 返回语义 |
| --- | --- |
| `create_link` | 目的端完成接入登记，源端完成 URMA 握手并回报成功后，返回 `SMEM_OK` 和链路句柄。失败时输出保持为 0。 |
| `close_link` | 先排空并关闭源端，再确认目的端资源回收。成功后句柄失效。关闭超时或失败时，调用方可用同一有效句柄重试。任一 rank 退组或其控制连接断开时，Store 取消迁移并使句柄失效。 |
| 入口约束 | 参数或 Store 类型不匹配返回参数错误；控制连接未建立返回未连接；两端 rank 缓存尚未就绪时返回可重试；同方向重复创建或并发关闭返回资源占用。 |

本期交付到 URMA 就绪和回收。源池在主动实例上的内存注册、范围复制接口和业务切换属于后续数据搬运阶段，etcd/HA 接入也留到后续阶段。

## 2. 代码变更

| 模块 | 实现 |
| --- | --- |
| TCP Config Store | `AccStoreServer::CreateLink / CloseLink` 分阶段发送命令并等待迁移 ACK，等待期间释放 Store 锁。复用现有 `rankLinks_` 路由，按迁移 ID、请求 ID、阶段、源/目的 rank 和原 ACC 连接 ID 校验 ACK。 |
| GroupManager | `GetMigrationTarget` 在锁内检查两端 ACTIVE、Provider 角色和池缓存，复制目标 `rankBase_`。该描述包含 Join 时导出的目标控制 URL。目的池 MR 和完成标记由 URMA 握手提供。 |
| TCP 客户端 / BM | `HandleMigrationLink` 解码迁移命令，独立工作线程执行握手和拆链，普通组命令沿用现有线程。`SmemBmEntry::RegisterAsyncCallbacks` 将命令转交对应 HYBM 实体。 |
| Provider URMA | 目的端先按源 rank、迁移 ID 和截止时间登记 `ARM`，收到匹配的 `MIGRATION_HELLO` 后接入。源 Provider 在第一张可见卡上按需打开独立主动实例，复用 `UrmaProxyTransportManager` 的 OFFER 校验、远端 key 导入、`Prepare / WaitRankReady` 和 `READY / ACK`。普通 Proxy 的 HELLO 帧编码沿用原格式。 |
| 状态与回收 | Store 使用独立 `migrationLinks_` 记录请求；Provider 按用途和迁移 ID 管理传输会话。迁移会话不写入常驻 `linkRankMap_` 或 GroupManager 链路矩阵，也不出现在普通链路查询中。普通 whitelist REMOVE 只处理普通会话。 |

主要入口位于 `src/smem/include/host/smem_config_store_api.h`。编排和 ACK 对应 `src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp`，目的端接入与回收对应 `src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp`。

### 建链与拆链顺序

1. Store 校验 rank 和控制连接，向目的 Provider 发送 `ARM`。目的端确认后，Store 将缓存的目标描述随 `CONNECT` 发给源 Provider。
2. 源 Provider 拨目标控制地址，发送带迁移 ID 的 `MIGRATION_HELLO`。目的端发出 `OFFER`，两端完成 HCOMM 通道准备。源端收到 URMA `ACK` 后再回 Store，Store 返回迁移句柄。
3. 正常关链按 `CLOSE_SOURCE → CLOSE_TARGET` 执行，复用 `DRAIN / QUIESCED`。建链失败、超时、退组或断开控制连接时，Store 跟踪对已参与端的清理并重试；客户端控制断开时也会使本地迁移会话失效。清理按迁移 ID 匹配，旧操作不会关闭同 rank 后续创建的会话。

## 3. 验证记录

| 检查项 | 结果 |
| --- | --- |
| Git 差异空白检查 | `git diff --check` 通过。 |
| 控制消息冒烟测试 | 在 Windows 临时测试环境实际运行，`ARM / CONNECT / ACK / CLOSE_TARGET` 编解码、截断消息和无效请求 ID 校验通过。 |
| Linux 目标交叉编译 | 修改的生产 C++ 文件和 TCP Store UT 编译通过。URMA UT 的既有 mock 使用 GCC 专用成员函数指针转换，Clang 交叉编译未能通过该测试文件。 |
| 仓库相关 UT | 已调用 `script/run_ut.sh --fast`。Windows 构建在 HCOM 缺少 Linux `libboundscheck.so` 时停止，未进入用例执行。 |
| A5 实机 | 待执行。 |

### 新增回归用例

- `AccStoreServerTest.MigrationCreateAndCloseUseControlLinksWithoutChangingMembership` 覆盖错误 ACK、重复建链、超时回收和常驻矩阵及 ACC 索引隔离。
- `ProviderUrmaPathTest.MigrationRequiresMatchingAdmissionAndLeavesProxyConnected` 覆盖错误迁移 ID、关链后重建以及已有 Proxy 会话持续可用。

Linux GCC 环境可用 `bash script/run_ut.sh --fast Migration` 复跑新增用例。aarch64 环境按仓库说明设置 `MF_UT_BUILD_TYPE=DEBUG`，避开已知的 ASAN 与 mockcpp 钩子兼容问题。

## 4. A5 上机验收

1. **同机与跨机。** 分别测试两个 Provider 的 `create_link`，确认第一张可见源卡与目标端点可达。两端 HCOMM channel 到达 ready 后，Store 才返回句柄。
2. **主动与被动实例并存。** 源 Provider 的同一张卡同时运行迁移主动实例和原有被动服务。让 Proxy 在迁移建链及拆链期间持续读写，核对功能及既有链状态。
3. **重复建拆及故障回收。** 对同一对 rank 连续建链、拆链、重建。注入握手超时、Provider 退出和控制连接断开，确认迁移 socket、HCOMM channel 和远端 MR 导入能回收。单独关闭迁移会话时，核对常驻链矩阵及 rank 存活状态没有误变化。
