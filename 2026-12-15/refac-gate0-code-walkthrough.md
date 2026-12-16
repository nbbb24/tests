# BM 独立部署复用融合传输 | PR !1949 (`refac`) 代码串讲

2026-12-16 · [设计文档](./standalone-provider-config-store-design.md) · [A2/A5 实测报告](./PR1949-A2-A5-benchmark.md) · [草稿 PR !1949](https://gitcode.com/Ascend/memfabric_hybrid/merge_requests/1949) · [Issue #868](https://gitcode.com/Ascend/memfabric_hybrid/issues/868)

代码基线为 `Ascend/memfabric_hybrid master@912a0d902`。当前 `refac` 分支最新 HEAD 为 [`b3e25b495`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/b3e25b495ddaa82c3f2db606685ffb64d1061858)，共包含 3 次提交：

| 提交 | 内容 |
| --- | --- |
| [`49b457648`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/49b457648f96bb6ea63c08e43ec892a262871680) | 核心重构：独立部署复用 Config Store、融合 Transport 与 DataOperator，删除 26 个源码文件与 3 个专属 UT（净删 7,346 行） |
| [`b982ae46a`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/b982ae46a6aa211526c8c875002df74405374940) | 修复 A2 独立部署同卡 HDC 冲突（改用每进程 `OpenNetService("--hdcType=18")` + `HDC_TYPE_RDMA_V2`）以及 A5 `host_shm:device_urma` 本地 Provider 建链 |
| [`b3e25b495`](https://gitcode.com/nbbb24/memfabric_hybrid/commit/b3e25b495ddaa82c3f2db606685ffb64d1061858) | `hybm_urma_eid_query` 跳过查询失败的 URMA 索引并校验本地端点唯一性 |

---

## 1. 独立部署 vs 融合部署：完整流程图与核心差异

> 原版串讲图只画了笼统的“本端 BM / 对端 BM”，看不出独立部署里 **零容量单卡 Proxy**、**持池多卡 Provider**、**GM 剪枝**、**多卡选卡** 和 **同机 SHM 分流**，且把仅独立部署生效的 `LEAVE` 等待混进了统一时序。下面直接按 `b3e25b495` 真实代码拆开画清。

### 1.1 当前状态下独立部署（`STANDALONE`）完整流程

```mermaid
sequenceDiagram
    participant P1 as 节点A Proxy<br/>(rank 1 · 零容量 · 单卡)
    participant PA as 节点A Provider<br/>(rank 0 · 持DRAM池 · 多卡)
    participant GM as Config Store / GM
    participant PB as 节点B Provider<br/>(rank 2 · 持DRAM池 · 多卡)

    Note over PA,PB: 【1. 启动与开卡 (create2 / AllocLocalMemory)】<br/>• HybmConnBasedSegment 经 HostShmPool 建共享 DRAM 池<br/>• Compose → MultiDeviceTransportManager 逐卡打开融合 Transport：<br/>  A2 RDMA 走 OpenNetService(RDMA_V2) + ReserveListenPort 并按 PortActive 筛卡；<br/>  A5 URMA 走 OpenDeviceOnUserDevice；Host RDMA 设 listenOnly=true<br/>• AllocLocalMemory 时对每张活跃卡 HalHostRegister 得独立 DVA 并注册 MR<br/>• Provider 与 Proxy 一样初始化 HostComposeDataOp（支持 A2/A5 迁移）
    Note over P1: 【1. Proxy 启动】<br/>• DRAM=0 且 HBM=0 → 自动判为 role=PROXY<br/>• MultiDeviceTransportManager 仅开 1 张指定卡，无池切片<br/>• RDMA 通过 GetPrivateData() 携带 RdmaNotifyKey

    P1->>GM: JOIN (protocol=STANDALONE, role=PROXY, 单卡端点, 无切片)
    PA->>GM: JOIN (protocol=STANDALONE, role=PROVIDER, 多卡 CARD_LIST + 各卡池 memKey)
    PB->>GM: JOIN (protocol=STANDALONE, role=PROVIDER, 多卡 CARD_LIST + 各卡池 memKey)

    Note over GM: 【2. GM 剪枝与下发】<br/>• 跳过 Proxy↔Proxy 建链（仅建 Proxy↔Provider、Provider↔Provider）<br/>• 互相下发 ADD（包含实体与池切片）

    GM->>P1: ADD (PA, PB 实体与池切片)
    GM->>PA: ADD (P1, PB 实体与池切片)
    GM->>PB: ADD (P1, PA 实体与池切片)

    Note over P1,PB: 【3. 导入、同机 SHM 与确定性选卡 (ADD 回调)】<br/>• 同机 P1↔PA：若含 HOST_SHM，P1 映射 PA 本地共享池(LOCAL_PROVIDER_SHM)；纯 RDMA 不映射<br/>• MultiDeviceTransportManager::PrepareRanks 解包 CARD_LIST<br/>• 双端独立运行 SelectMatchedCards（同 phyId 优先，多卡按 rank 和散列）<br/>• 路由到对应单卡融合 TransportManager::Prepare（写入远端 MR 与 notify）

    P1-->>GM: ADD_ACK
    PA-->>GM: ADD_ACK
    PB-->>GM: ADD_ACK

    GM->>P1: ESTABLISH
    GM->>PA: ESTABLISH
    GM->>PB: ESTABLISH

    P1<-->PB: 【4. 建链】跨机 Proxy↔Provider：对应卡融合 ConnectRank (HCCP QP / URMA / HCOM)
    PA<-->PB: 【4. 建链】A2/A5 Provider↔Provider：选定卡对建单条双向 QP / URMA channel<br/>(Host RDMA Provider 因 listenOnly=true 不主动拨号)
    Note over P1,PA: 同机 P1↔PA：A5 (host_shm:device_urma) 两端均执行 ConnectRank (b982ae46a)；<br/>Host RDMA / A2 (host_shm:device_rdma) Proxy 跳过 ConnectRank

    rect rgb(235, 248, 235)
    Note over P1,PB: 【5. 稳态拷贝（0 Config Store 流量，100% 走 HostComposeDataOp）】<br/>• P1 读写同机 PA 池（配 HOST_SHM）：命中 LOCAL_PROVIDER_SHM 走本机拷贝 / TryLocalUrmaBatch<br/>• P1 读写远端 PB 池（或同机纯 RDMA）：DataOp → MultiDeviceTransportManager 切上下文转发单卡 Transport<br/>• PA↔PB KV 迁移（A2 RDMA / A5 URMA 同步 G2G）：CheckProviderCopy 放行 → 同套 DataOp 双向 Push/Pull
    end

    Note over PA,GM: 【6. 退组（仅独立部署触发 GM pendingLeaves_，最多等 5 秒；融合部署不等待）】
    PA->>GM: LEAVE
    GM->>P1: REMOVE (PA)
    GM->>PB: REMOVE (PA)
    P1-->>GM: REMOVE_ACK (RemoveRanks 排空并拆链)
    PB-->>GM: REMOVE_ACK (RemoveRanks 排空并拆链)
    GM-->>PA: LEAVE 回复（收齐成功回执或达到 5 秒上限）
    Note over PA: PA CloseDevice；若硬件释放失败走 RetainUnreleasedTransport 兜底保留池内存
```

### 1.2 融合部署（`IN_PROCESS`）与独立部署（`STANDALONE`）逐阶段对照

```mermaid
flowchart LR
    subgraph F["融合部署 IN_PROCESS"]
        F1["1 进程 = 1 卡<br/>既供池又发起拷贝"] --> F2["Compose 直接持单卡 Transport<br/>A2 用 OpenTsd + RDMA(6)"]
        F2 --> F3["JOIN 单卡端点/切片<br/>GM 全互联 ADD/ESTABLISH"]
        F3 --> F4["融合 Transport + HostComposeDataOp<br/>单卡直连读写"]
        F4 --> F5["LEAVE 立即回复<br/>异步通知对端 REMOVE"]
    end

    subgraph S["独立部署 STANDALONE (PR !1949)"]
        S1["Provider: 多卡持 DRAM 池<br/>Proxy: 单卡零容量"] --> S2["Compose 经 MultiDevice 适配多卡<br/>A2 用 OpenNetService + RDMA_V2(18)"]
        S2 --> S3["JOIN 打包多卡 CARD_LIST<br/>GM 剪枝 Proxy↔Proxy<br/>双端 SelectMatchedCards 选卡"]
        S3 --> S4["复用同一套融合 Transport + HostComposeDataOp<br/>同机配 HOST_SHM 走本地池<br/>A2/A5 Provider 间双向 G2G 迁移同路"]
        S4 --> S5["GM pendingLeaves_ 等待<br/>REMOVE_ACK 收齐或满 5s 后回复 LEAVE"]
    end
```

| 阶段 | 融合部署（`IN_PROCESS`） | 独立部署（`STANDALONE`，当前 `b3e25b495`） |
| --- | --- | --- |
| **进程职责** | 每个业务 rank 绑定 1 张 NPU，同时提供内存并发起拷贝 | Provider 绑定可见多张 NPU 持有共享 DRAM 池；Proxy 零容量、绑 1 张 NPU 发起拷贝 |
| **设备与传输打开** | `ComposeTransportManager` 直接持单卡 `TransportManager`；A2 走 `OpenTsd` + `HDC_TYPE_RDMA(6)` | 设备传输经 `MultiDeviceTransportManager` 管单卡/多卡；A2 走 `OpenNetService("--hdcType=18")` + `HDC_TYPE_RDMA_V2(18)` 并按 `PortActive()` 跳过坏口；Host RDMA 复用 `HcomTransportManager`（Provider 设 `listenOnly=true`） |
| **信息交换与拓扑** | 单卡 NIC / `privateData` / `memKey`，GM 全互联 | 多卡 Provider 将各活跃卡打包进 `CARD_LIST`，各卡池 key 依次拼接；GM 剪枝 `Proxy ↔ Proxy`；双端独立执行 `SelectMatchedCards` 算得同一卡对 |
| **建链与读写** | 单卡融合 `TransportManager` + `HostComposeDataOp` | **完全复用同一套融合 `TransportManager` + `HostComposeDataOp`**（多卡按 rank 透明路由；Proxy 读写与 A2/A5 Provider 间同步 G2G 迁移共用同一路径） |
| **退组 `LEAVE`** | GM `Checkout` 立即回复 `LEAVE` | GM 建 `pendingLeaves_`，等待所有已连 peer 回成功 `REMOVE_ACK` 或满 5s 上限后再回复 `LEAVE` |

---

## 2. 关键代码路径逐层串讲

### 2.1 打开与注册

1. [`MemEntityDefault::InitTransManager`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/entity/hybm_entity_default.cpp) 统一创建 `ComposeTransportManager`（删除了 `providerServer_`、`providerPeerClient_` 与 `InitProviderService`）。独立部署设备传输传入 `devices`（Provider 取本机可见全部 NPU，Proxy 取指定单卡）。Provider 和 Proxy 都会进入 `InitDataOperator` 创建 `HostComposeDataOp`。
2. [`ComposeTransportManager::OpenTransport`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp) 调用共享的 `OpenSingleDevice`。融合路径直接持有单卡管理器；独立路径经 `MultiDeviceTransportManager` 统一管理单卡/多卡打开、注册与路由。
3. [`MultiDeviceTransportManager`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp) 保存每张卡的 `phyId`、`logicId`、`context` 与单卡 `TransportManager`。对同一池的 HVA，按卡调用 `HalHostRegister` 保存映射所有权并将各卡独立 DVA 传入对应单卡管理器；单卡已有调用方映射时直接复用；A5 Host RoCE 使用 HVA。
4. [`HostShmPool`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/common/hybm_host_shm_util.cpp) 抽取了 `HybmHostShmSegment` 与 `HybmConnBasedSegment` 共用的 memfd 大页、具名文件路径、NUMA interleave 映射和对端打开逻辑；[`HybmConnBasedSegment`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/mm/hybm_conn_based_segment.cpp) 吸收了原 `hybm_conn_based_provider.cpp` 的池所有权、同机映射、inode 重启校验与远端窗口分类。

### 2.2 交换与确定性选卡

- [`SmemBmEntry::Join`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/smem_bm/smem_bm_entry.cpp) 在 `JOIN` 中携带实体描述、切片、角色和部署协议（独立部署标记 `SMEM_RANK_PROTOCOL_STANDALONE`）。零容量 Proxy 无池切片，但通过 `RdmaTransportManager::GetPrivateData()` 在实体描述中附带 `RdmaNotifyKey`。
- [`SmemGroupManagerServer`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp) 修复了 `ParseRankLinkMetadata` 2 字节偏移与 `CheckIn` 拓扑更新，兼容无 `HOST_SHM` 的同机纯 RDMA 场景，并继续跳过 `Proxy ↔ Proxy` 建链。
- 单卡沿用原有 NIC 与 key 布局（RDMA 在 `HYBM_SCENE_DEFAULT` 下新增写入 `RdmaNotifyKey`）。多卡描述封装在变长 `privateData.key` 中（魔数 `CARD_LIST`），设备按 `phyId` 升序排列；每份切片的各卡 key 按长度依次拼接。`DecodeCards` 校验长度、卡序和切片边界；`SelectMatchedCards` 先用 URMA `CanConnectPeer` 过滤兼容端点，再按以下对称规则选卡：

| 输入示例 | 两端各自得出的结果 |
| --- | --- |
| rank 4 只有卡 3，rank 1 有卡 1、3 | 双方选卡 3 |
| rank 1 有卡 1、3、5，rank 4 有卡 3、5 | 共同卡为 3、5；`(1 + 4) % 2 = 1`，双方均选卡 5（跨对散列） |
| rank 1 有卡 2、4，rank 4 有卡 1、3，全部兼容 | 无共同 `phyId`；低 rank (1) 取首个可用卡 2，高 rank (4) 按 `1 % 2 = 1` 选卡 3 |

### 2.3 三类传输协议与数据路径

- **Device RDMA**：[`device_rdma_transport_manager.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp) 复用 native、AICPU 和可选 HCOMM 路径；按 `deviceId` 管理设备句柄、流与线程通知，独立部署下通过 `OpenNetService("--hdcType=18")` + `HDC_TYPE_RDMA_V2` 避免同卡进程间冲突（`b982ae46a`）。[`JoinableRanksQpManager`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp) 的 BM 建链 tag 改为 `BM_TAG_<minRank>_<maxRank>_<lowRankPort>`，解决同 IP 多 rank 冲突。
- **Device URMA**：[`device_urma_transport_manager.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp) 统一由 `rankId_ > peerRank` 决定通道主被动角色并去掉 `passive_` 与动态 `channelPort`；保留未完成传输跟踪与 `BeginRankDrain`；[`hybm_urma_eid_query.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/hybm_urma_eid_query.cpp) 跳过查询失败的设备索引（`b3e25b495`）。
- **Host RDMA**：[`host_hcom_transport_manager.cpp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp) 吸收独立部署的 `listenOnly_`、显式连接、断链回调与 `ioGate_` 拷贝保护；融合部署保留原有 `ReconnectMode::BACKGROUND`。
- **DataOperator**：Proxy 与 Provider 共用 [`HostComposeDataOp`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp)。`SmemBmEntry::CheckProviderCopy` 放行 **Device RDMA 与 Device URMA** 的同步 G2G 拷贝（单笔与批量），仍拦截外部流、异步和 Host RDMA Provider 间拷贝。

### 2.4 退组与故障

- [`AccStoreServer::HandleControlLeave`](https://gitcode.com/nbbb24/memfabric_hybrid/blob/b3e25b495ddaa82c3f2db606685ffb64d1061858/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp) 将正常退组回复交给 GM 的 `ReplyAfterRemoval`。仅当存在独立部署 `providerRanks_` 时创建 `pendingLeaves_`，按实际 `REMOVE` 批次请求号核对成功 `REMOVE_ACK`，收齐或满 5 秒后由驱动线程回复（融合部署直接立即回复）。超时只表示不再等待，不代表对端已完成硬件排空。
- 开卡阶段跳过不可用设备，运行中支持链路查询。**运行中自动刷新健康卡集合、重新发布各卡密钥并重建受影响路由尚未实现**，当前卡集合变化需重新开卡入组。新旧版本不兼容，需按组升级与回滚。

---

## 3. 删除的冗余实现（26 个源码文件 + 3 个专属 UT）

完整文件列表见[设计文档第 3 节](./standalone-provider-config-store-design.md)。

| 原文件族 | 原职责 | 现在的落点 |
| --- | --- | --- |
| `rdma/urma_proxy_transport_manager`、`*provider_control_server`、`provider_control_io`、`urma_provider_protocol` | 独立端口、TCP 控制协议与链路表 | Config Store 成员交换 + 融合 `TransportManager` |
| `rdma/urma_provider_device`、`provider_device_context`、`rdma_provider_link`、`rdma_provider_completion` | 设备切换、手工 QP/MR 与完成等待 | `MultiDeviceTransportManager` + 融合单卡管理器 |
| `provider_service`、`host_rdma_provider_service`、`standalone_host_rdma_transport_manager` | Host 监听、显式拨号与资源回收 | `HcomTransportManager` |
| `hybm_conn_based_provider.cpp` | 建池、本地映射与地址分类 | `HostShmPool` + `HybmConnBasedSegment` |
| `provider_rdma_path_test`、`provider_urma_path_test`、`rdma_provider_completion_test` | 旧私有协议与控制服务测试 | 迁入现有传输、GM、Entity 与 BM 测试集 |

---

## 4. 验证进展与合入前待办

### 4.1 已完成的验证

- **静态与编译检查（针对 `49b457648`）**：改动文件通过 `pre-commit` 与 `git diff --check`；Windows 下用 Zig 0.13 Clang（`C++17` / `ASCEND_NPU` / `x86_64-linux-gnu`）编译通过 23 个生产源文件并完成 14 个 UT 文件语法检查；独立 C++ 程序对模拟对称兼容矩阵验证了 80,724 组选卡组合。
- **首版硬件验证（详见 [PR1949-A2-A5-benchmark.md](./PR1949-A2-A5-benchmark.md)）**：
  - `49b457648` 原版：A2/A5 融合部署全通过（152/152），独立部署因 A2 同卡 HDC 重复创建和 A5 本地 Proxy 跳过 URMA 建链失败；
  - 验证补丁版在 A2 同机/物理双机、A5 同机/单机双组模拟 8/8 场景（760/760 测试点）通过；上述两项修复已整理合入 `b982ae46a`（`b982ae46a` + `b3e25b495` 仍需在 Linux 环境重新构建并跑全量 UT 与真机复验）。

### 4.2 合入前待修与待验证项

- **代码走查待修项（见 PR !1949 行内评审意见）**：
  1. `HcomTransportManager::HcomChannelDisconnected`（L1467）独立部署分支缺少 `return;`，会穿透进融合断链逻辑；
  2. `host_shm:device_rdma`（A2 带 `HOST_SHM`）场景 Proxy 跳过同机 Provider 而 Provider 未跳过同机 Proxy；
  3. `MultiDeviceTransportManager::TransferRemoteBatchAsync`（L527）失败漏同步当前卡 `submitted`，且未重写 `SynchronizeRanks`；
  4. `DeviceUrmaTransportManager::CanConnectPeer` 多 endpoint 场景下需改为严格对称交集判断（模拟单测未覆盖真实 `CanConnectPeer`）；
  5. `MultiDeviceTransportManager` 补齐 `mutex_` 保护、开卡/`PrepareRanks` 失败回滚与 `REG_MR_FLAG_ACL_DRAM` 支持；
  6. `SmemGroupManagerServer::pendingLeaves_` 补齐收齐 ACK 唤醒 `driverThread_`、等待中 peer 掉线摘除及 `ReplyAfterRemoval` 生命周期确认。
- **硬件与 UT 验收矩阵**：先跑通 Linux 下 `ComposeTransportManagerTest`、`GroupManagerTest`、`SmemBmProviderCopyTest`、`HybmConnBasedSegmentTest` 及三类协议管理器全量 UT，再完成真机验收：

| 方向 | 验收要点 |
| --- | --- |
| A2 | `b982ae46a` 同卡跨进程（`OpenNetService` + `RDMA_V2`）、同 IP 不同 rank、零容量 Proxy、**双多卡 Provider 双向 KV 迁移 Push / Pull**，逐字节核对 |
| A5 | 同机 SHM、**物理双机跨节点 URMA**（此前补测因节点端点不匹配未通过）、单次与批量 G2G 迁移、传输中退组及重入 |
| Host RDMA | 正常建链、断链回调早于连接返回、重连、注销失败时的内存生命周期 |
| 融合部署 | 单卡、动态入组与多层协议选择，核对延迟、带宽和完成语义 |
