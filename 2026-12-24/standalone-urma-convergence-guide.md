# MemFabric Hybrid 独立部署复用融合部署架构收敛指导

> 基准对比：`Ascend/memfabric_hybrid` `master (207e0749)` vs PR #1949 (`refac: f6a1e638`)  
> 编写日期：2026-12-24  
> 核心目标：**相对于 `master` 修改更小、融合/独立高复用、函数边界清晰不复杂；先收口 Device URMA，同时铺平后续 Device RDMA / Host RDMA 收敛为一套逻辑的底座。**

---

## 1. 为什么现在感觉“很乱”？——先拆解根因

当前 PR #1949 有 48 个文件（`+2981 / -4425`），读起来和改起来都觉得乱，**并不是大方向错了**，而是因为 **4 件彼此独立的事情混在了一个 PR 里，且中途做了一次半回退（`a6479766`）**：

1. **共享内存池搬家重构**：删 `hybm_conn_based_provider.cpp`（861 行）并回 `hybm_conn_based_segment.cpp`，抽 `HostShmPool`，但 `a6479766` 又把 `hybm_host_shm_segment.cpp` 回退了，导致抽取只剩一半调用方和一堆死参数。
2. **拷贝地址分类重写**：删 `LocateAddrAndRank`、改 `HybmCopyGroupClassifier` 和本机切片越界校验，但单笔 `CopyData` 漏了 `UNKNOWN` 快失败，和批量割裂。
3. **URMA 传输层复用融合 + 多卡抽象**：删掉 4 套专用 URMA Provider/Proxy 类（净删 ~1800 行，方向非常对），但新抽的 `MultiDeviceTransportManager` 还没完全补齐锁边界/析构/回滚，且 `DeviceUrmaTransportManager` 内仍留了 35+ 处 `if (standalone_)`。
4. **SMEM Config Store 加 `PendingLeave`**：为了替代旧 URMA 控制面的 `DRAIN/QUIESCED`，在 Config Store 里硬写了一个绑定 URMA 协议名的 `SMEM_RANK_PROTOCOL_STANDALONE_URMA`，且漏处理并发退组/断链/发包失败。

**关键认知**：你不需要推翻“独立部署复用融合部署”的方向；你只需要**按层把职责切干净，再把大 PR 拆成几个小而稳的步骤**。

---

## 2. 清晰的目标架构（4 层单一职责）

把整个系统按 4 层划清边界，**每层只管一件事，尽量不出现 `if (standalone)`**：

```text
┌────────────────────────────────────────────────────────────────────────────┐
│ Layer 1: 控制面 (SMEM Config Store / GroupManager)                          │
│ 职责：成员管理、元数据分发 (EntityExportInfo / SliceInfo)、优雅退组同步       │
│ 边界：只看角色 (Provider / Proxy / Default)，绝不感知 URMA / RDMA 协议名     │
├────────────────────────────────────────────────────────────────────────────┤
│ Layer 2: 内存与地址面 (MemSegment / HybmConnBasedSegment / HostShmPool)     │
│ 职责：共享池创建/映射、GVA↔HVA/DVA 维护、地址归属与切片范围校验              │
│ 边界：只回答"地址归属谁、是否越界、能否本机 SHM 访问"，不管具体网络传输       │
├────────────────────────────────────────────────────────────────────────────┤
│ Layer 3: 传输层 (ComposeTM / MultiDeviceTM / DeviceUrmaTM / DeviceRdmaTM)   │
│ 职责：设备初始化、MR 注册/Key 导出、按 rank 建链/摘除、单边读写与同步         │
│ 边界：                                                                     │
│   - 单卡 TM（如 DeviceUrmaTM）尽量不区分融合/独立，统一按目标 rank 建链/摘除 │
│   - 多卡 Provider 用组合装饰器 MultiDeviceTM 包裹多张单卡 TM                 │
├────────────────────────────────────────────────────────────────────────────┤
│ Layer 4: 实体与数据面 (MemEntityDefault / HostComposeDataOp / DataOp)       │
│ 职责：装配 Segment + TM + DataOp，按地址分类分发到 本地 SHM 或 远端 TM       │
│ 边界：消除双轨控制服务 (providerServer_ / providerPeerClient_)，统一生命周期 │
└────────────────────────────────────────────────────────────────────────────┘
```

### 控制复杂度的 5 条铁律（写代码时对照自检）

1. **差异往“装配层”推，不往“执行函数”里塞**：在 `InitTransManager` / `InitSegment` 决定装哪几个组件（单卡还是多卡、要不要 SHM）；一旦装配好，数据面和传输层尽量走同一条代码路径，不层层 `if (standalone_)`。
2. **用“升级融合语义”代替“加独立分支”**：例如融合的 `DeviceUrmaTransportManager::ConnectRank(rankId)` 原本忽略 `rankId` 等全卡所有对端，直接把它改成**只等目标 `rankId`**，融合和独立就彻底共用一套正确逻辑，不需要 `WaitRankReady` 也不需要 `if (standalone_)`。
3. **绝不把阻塞操作放进大锁里**：阻塞 IO、channel ready 轮询、`RemoveRanks` 排空、文件重试打开（`sleep`/`usleep`）一律在锁外执行；锁内只做状态读写和拷贝引用。
4. **控制面协议无关**：Config Store 永远不要出现 `STANDALONE_URMA` 这种传输协议枚举；优雅退组等待如果做在 Config Store，就按角色（如 `PROVIDER` 持有导出池）或通用能力做，后续 RDMA 零改动直接复用。
5. **搬家重构与功能/协议切换分离**：不要在切换传输协议的同一个 PR 里顺手合并 800 行旧文件、改地址分类、抽工具类，否则出了回归极难定位。

---

## 3. 推荐实施路线：拆成 4 个清晰小 PR（最少 diff、最低风险）

> 相比把 48 个文件压在一个大 PR 里反复修补，拆成 4 个渐进 PR，每个 PR 改动小、边界清、UT/ST 一次过，最终总代码量反而更少。

### PR-1：通用底座拉齐（零行为破坏，融合部署直接受益）

**目标**：先把融合路径中“限制复用的历史包袱”修干净，不引入任何独立部署专有分支。

| 改动文件 | 具体动作 | 收益 |
|---|---|---|
| `device_urma_transport_manager.cpp` | `ConnectRank(rankId)` 改为只等待目标 `rankId` 的 channels（不再等全卡所有 `remoteRanks_`） | 融合/独立建链语义完全统一，彻底淘汰 `WaitRankReady` |
| `hybm_stream_manager.{h,cpp}` | `GetThreadAclStream(devId)` 支持按 `devId` 隔离；`AclrtStream` 保存创建时的 ACL `context_`，析构前切回该 `context_` 再 `DestroyStream`，禁用拷贝/移动，补全错误日志 `devId` | 为多卡 Provider 铺平线程流管理，无跨卡析构错乱 |
| `compose_transport_manager.{h,cpp}` | 1) MR 引用计数对所有模式统一生效且加锁覆盖注册/卸载；2) `TransportBatch::Submit` 用循环追加 `unregisteredGroups`（不用 `map::merge`）；3) `GetLiveProtocols` 按底层 `manager->GetConnectedMask(rankId)` 计算而非用 map key 掩码 | 消除融合/多协议潜在计数错乱与丢索引 bug |
| `hybm_data_op_device_urma.cpp` | `FreeSwapMemory` 仅在底层明确“卸载失败且要求驻留内存”时才跳过 `Free`，其余情况（含 `CloseDevice` 后析构）确保释放 HBM 与 VA 记录 | 避免融合与独立部署在开启 swap space 时泄漏 HBM |

---

### PR-2：Device URMA 独立部署复用融合传输（核心瘦身 PR）

**目标**：**只做 Device URMA 传输收敛**，删掉 4 套 URMA 专用类（净删 ~1800 行），**本 PR 不动 `hybm_conn_based_provider.cpp` 和 `LocateAddrAndRank`**。

1. **新增干净版 `MultiDeviceTransportManager`**（同时预留给后续 Device RDMA 复用）：
   - **锁粒度**：`Dispatch` 锁内只拷贝目标 `Card`（`shared_ptr<TransportManager>` + `context`），**释放锁后再切 context 调用阻塞 IO / `ConnectRank` / `Synchronize`**；`RemoveRanks` 同样避免持大写锁调用底层 `RemoveRanks` 造成排空死锁。
   - **生命周期与回滚**：
     - 补析构函数（若未正常 `CloseDevice`，逐卡切 context 清理并释放 `HalHostUnregisterEx`）；
     - `OpenDevice` 加重入保护，第 `k` 张卡失败时关闭 `0..k-1` 张卡；
     - `PrepareRanks` 第 `k` 张卡失败时回滚 `0..k-1` 张卡，避免 `routes_` 未写入导致通道永久泄漏；
     - `RemoveRanks` / `CloseDevice` 遍历完所有目标并记录首个错误，不遇错即停；
     - `GetNic` / `GetPrivateData` / `QueryMemoryKey` / `UpdateMemoryKey` 补锁与 `cards_.empty()` 判空；
     - 重写 `SynchronizeRanks`（按卡分组后每卡切一次 context 批量同步）；
     - `DecodeCards` 兼容空 `TransportMemoryKey`；
     - `GetConnectedProtocols` 对未建链 rank 不走 `Dispatch` 刷 `BM_LOG_ERROR`。
   - **为 RDMA 预留扩展点**：将 `CanConnectPeer` 提到 `TransportManager` 基类（默认返回 `true`），单卡构造通过工厂/协议参数注入，避免 `MultiDeviceTransportManager` 写死 `DeviceUrmaTransportManager`。
2. **URMA Provider / Proxy 接入融合传输与实体层**：
   - Proxy 直接走单卡 `DeviceUrmaTransportManager` + `ProjectPeerCard` 选卡；
   - Provider 走 `MultiDeviceTransportManager`；`DataOpDeviceURMA` 在多卡 Provider 上跳过单卡 HBM swap 分配（避免拿单卡 `Malloc` 指针去多卡注册失败）；
   - `ReadEntityExportInfo` 与 `ReadSliceTransportKey` 对齐多卡 key 长度上限，避免多卡多端点解析截断；
   - **真机前置确认项**：确认 A5 HCOMM 在多卡 Provider 同机作为 `HCOMM_SOCKET_ROLE_SERVER` 时，多张卡是否允许共用 `60001 + min(rankId_, peerRank)`（若按宿主机 socket 监听会撞端口，需改为按卡偏移或动态协商端口）。
3. **Config Store 优雅退组排空（协议无关设计）**：
   - **去掉 `SMEM_RANK_PROTOCOL_STANDALONE_URMA`**，改为协议无关触发（例如：仅对 `rankRole_ == SMEM_GROUP_RANK_ROLE_PROVIDER` 或通用 `waitPeerRemoval` 标志启用退组等待；Proxy 退组本身不导出共享池，无需等待）。
   - **一次性补齐 4 个边界**：
     1. 并发退组（`Checkout(peer)`）与对端断链（`OnLinkBroken(peer)`）时，立刻把该 `peer` 从其他 rank 的 `pendingLeaves_` 移除；
     2. `SendBatchAddRemove` 发送失败或收到非 0 `REMWACK`（因 `REMOVE` 不重试）时，明确清理或终止等待，不硬卡 5 秒；
     3. `AccStoreServer::Shutdown()` 先 `groupManager_->Stop()`（并清空待回复队列），再 `accTcpServer_->Stop()`；
     4. `MarkRankReconnected` / `ApplyLinkStateReportLocked` 检查 `pendingLeaves_`，避免重连绕过排空保护；`OnControlAck` 排空最后一名 peer 时唤醒 `driverCond_` 降低退组延迟。
4. **清理删除**：移除 `urma_provider_control_server.*`、`urma_provider_device.*`、`urma_provider_protocol.*`、`urma_proxy_transport_manager.*`、`provider_urma_path_test.cpp` 及 `MemEntityDefault::providerPeerClient_`。

---

### PR-3：共享池 `HostShmPool` 复用与拷贝地址分类统一（独立治理 PR）

**目标**：把 PR #1949 中“改了一半”的共享池和地址分类做彻底、做干净。

1. **真正完成 `HostShmPool` 复用**：
   - 让 `HybmHostShmSegment` 与 `HybmConnBasedSegment` **两者都调用 `HostShmPool`**（若暂不动 `HybmHostShmSegment`，则先删掉 `allowMissing`/`preallocate`/`hugepage` 三个死参数）；
   - 补 `HostShmPool::MapFile`（`fd < 0`）错误日志，修正 `Map` 在 `MAP_FAILED` 时仍打印成功 INFO 的问题，`CreateFile` 明确目录锁前提或加 inode 校验。
2. **修复 `HybmConnBasedSegment` 独立部署的 5 个关键问题**：
   - `Import()` 对 **`PROVIDER` 和 `PROXY`** 一致校验 `info.gva`（或完整恢复 `offset = info.gva - providerGvaBase` 校验与 `base + offset` 映射），消除 `TryLocalUrmaBatch` 无符号下溢风险；
   - `VerifyMappedProviderShm` 直接复用锁外 `PreOpenLocalProviderShm` 打开的 `file`，**严禁在 `unique_lock(mutex_)` 内关闭 fd 并重新 open/sleep（最长 100s）**；
   - 将 `useHugetlbfs` 放到局部 `ProviderShmFile`，验证成功后再在锁内提交，消除数据竞争；
   - `ImportHostProvider` 在 `LocalProviderMapped()` 已为真且导入新同机 Provider 时先 `TeardownLocalProviderShm()`；重启重映射成功后更新 `importedProviders_[rank]` 的 `memfdPid`/`memfdFd`；
   - `AllocLocalMemory` 更新 `allocatedSize_` 加 `mutex_`，`ReleaseSliceMemory` 同步回退 `allocatedSize_`；`Unmap()` 失败路径仍清理 `importedShmFd_` 并复位 `localProviderRank_`。
3. **拉齐单笔 `CopyData` 与批量 `BatchCopyData` 的地址分类**：
   - 保留 `ResolveCopyRank` 服务融合部署（简洁无回归）；
   - 单笔 `CopyData` 补齐 `AddressScope::UNKNOWN` 拦截并直接返回 `BM_GVA_NOT_FOUND`（与 `master 207e0749` 批量行为完全一致）；
   - 评估 `ClassifyGvaLocked` 对 `REMOTE_PROVIDER` 是否同样校验 `size <= slice.size - offset`。

---

### PR-4：Device RDMA & Host RDMA 收敛到同一套底座（终态收官）

**目标**：复用 PR-1 ~ PR-3 已经真机验证稳定的底座，一举完成全协议统一：

- Device RDMA Provider 接入 `MultiDeviceTransportManager`（复用 PR-2 留好的多卡底座 + Config Store 建链/协议无关优雅退组）；
- Host RDMA Provider/Proxy 复用 `HcomTransportManager`；
- 删除 `RdmaProviderControlServer` / `RdmaProxyTransportManager` / `HostRdmaProviderService` / `StandaloneHostRdmaTransportManager` 及 `MemEntityDefault::providerServer_`；
- 最终 `MemEntityDefault` 彻底告别双轨代码，整体架构极简清晰。

---

## 4. 单 PR 收口落地清单（已在 `refac` 分支按确认方案实施）

已确认单 PR 方案取舍：
- **`HostShmPool`**：保留抽取，且 `HybmHostShmSegment` 与 `HybmConnBasedSegment` 均已复用；
- **SMEM `PendingLeave`**：已去掉 `SMEM_RANK_PROTOCOL_STANDALONE_URMA` 协议耦合，统一按 `SMEM_GROUP_RANK_ROLE_PROVIDER` 角色触发，后续 RDMA 零改动复用；
- **多卡 Provider 端口**：暂保持 `60001 + min(rank, peer)`，待 A5 真机复核。

### 已完成的修复项

- [x] **1. `ConnectRank` 按 rank 等待**：修改 `DeviceUrmaTransportManager::ConnectRank(rankId)` 只等待 `remoteRanks_.find(rankId)`，补齐按目标 rank 等待的 UT。
- [x] **2. `MultiDeviceTransportManager` 锁与生命周期**：
  - `Dispatch` 解锁后执行阻塞 IO/`ConnectRank`/`Synchronize`；`RemoveRanks` 解锁后执行底层摘除，避免排空死锁；
  - 补析构函数，补 `OpenDevice`/`PrepareRanks`/`RemoveRanks`/`CloseDevice` 部分失败回滚或全遍历；
  - `GetNic`/`GetPrivateData`/`QueryMemoryKey`/`UpdateMemoryKey` 加锁并判 `cards_.empty()`；
  - 重写 `SynchronizeRanks` 按卡批同步；`DecodeCards` 兼容空 key；`GetConnectedProtocols` 缺路由不打 `BM_LOG_ERROR`；将 `CanConnectPeer` 提到 `TransportManager` 基类。
- [x] **3. `HybmStreamManager` 多卡流析构**：`AclrtStream` 记录 `context_`，析构时切回对应 context，禁用拷贝/移动，报错日志补 `devId`。
- [x] **4. `DataOpDeviceURMA::FreeSwapMemory` & Provider swap**：通过 `swapRegistered_` + `RetainsRegistration(addr)` 修复独立/融合 swap HBM 泄漏；通过 `SupportsHbmSwap()` 避免多卡 Provider 分配单卡 HBM swap。
- [x] **5. `CopyData` 补 `UNKNOWN` 快失败**：`MemEntityDefault::CopyData` 检查 `srcInfo.scope == UNKNOWN || dstInfo.scope == UNKNOWN` 直接返回 `BM_GVA_NOT_FOUND`。
- [x] **6. `HybmConnBasedSegment` & `HostShmPool` 回归修复**：
  - `PROXY` 补 `info.gva` 与 `offset` 校验，消除 `TryLocalUrmaBatch` 无符号下溢风险；
  - `VerifyMappedProviderShm` 复用锁外预打开 fd，杜绝写锁内重试 100s；
  - `useHugetlbfs` 通过 `ProviderShmFile` 在锁内提交；
  - `allocatedSize_` 写加锁并在 `ReleaseSliceMemory` 时回退；重启重映射更新 `importedProviders_`；同机切换先 teardown；补齐 `HostShmPool::MapFile` 日志与 `MAP_FAILED` 检查。
- [x] **7. SMEM `PendingLeave` 健壮性与解耦**：
  - 去掉 `SMEM_RANK_PROTOCOL_STANDALONE_URMA`、`rankProtocol_` 及 wire/entry 特判（3 个文件归零 diff），统一按 `SMEM_GROUP_RANK_ROLE_PROVIDER` 触发；
  - 在 `Checkout` / `OnLinkBroken` / `SendBatchAddRemove` 失败时清理 `pendingLeaves_` 中对应 peer 并唤醒 `driverCond_`，消除必卡 5 秒；
  - `AccStoreServer::Shutdown` 先停 `groupManager_` 再停 `accTcpServer_`；`MarkRankReconnected` / `ApplyLinkStateReportLocked` 拦截排空中 rank。
- [x] **8. `ComposeTransportManager` 3 处小修**：统一 MR `references` 计数与加锁、`TransportBatch::Submit` 用循环追加 `unregisteredGroups`、`GetLiveProtocols` 按底层 `GetConnectedMask(rankId)` 返回，补齐 `RetainsRegistration` 和 `CurrentThreadPendingCount`。
- [x] **9. `ReadEntityExportInfo` 放开多卡 key 上限**（与 `ReadSliceTransportKey` 对齐）；待在 Linux/A5 环境编译跑 UT 与真机回归，并更新 GitCode PR 正文。

---

## 5. 必跑验证清单（每次合入前核对）

### 5.1 单元测试（本地容器）

```bash
# 核心改动模块快速回归
MF_UT_BUILD_TYPE=DEBUG bash script/run_ut.sh --fast \
  'HybmEntityDefaultTest*:HybmCopyGroupClassifierTest*:HybmConnBasedSegmentTest*:ComposeTransportManagerTest*:DeviceUrmaTransportManagerTest*:GroupManagerTest*:GmGroupManagerTest*'

# 全量 UT
MF_HCOM_MAX_SEND_RECV_DATA_CNT=512 MF_UT_BUILD_TYPE=DEBUG bash script/run_ut.sh --fast
```

建议补齐这 **6 个关键 UT 用例**（目前覆盖缺失）：
1. `CopyData`（单笔）遇 `UNKNOWN` / 越出本机切片末尾时直接返回 `BM_GVA_NOT_FOUND`；
2. `DeviceUrmaTransportManager::ConnectRank(rank1)` 在 `rank2` 未就绪时仍成功；
3. `MultiDeviceTransportManager` 部分卡 `Prepare` 失败回滚、`RemoveRanks` 不被阻塞 IO 死锁、`SynchronizeRanks` 按卡批同步；
4. `GroupManager` 并发退组（rank 0 与 rank 1 同时 `Checkout`）与对端 `OnLinkBroken` 时立即回复 `Leave`（不等 5s）；
5. `HybmConnBasedSegment` 同机 Provider 重启重导入不触发锁内重试且更新 `memfdPid`/`memfdFd`；
6. `DataOpDeviceURMA` 开启 swap space 后按 `ReleaseResources` 顺序退出不泄漏 HBM。

### 5.2 真机验证（A5 URMA + 融合回归）

1. **多卡 Provider + 多 Proxy 建链与并发读写**（验证多卡端口 `60001 + min(rank, peer)` 是否冲突、单卡故障跳过、跨卡批量拷贝同步）。
2. **单节点动态下线 & 并发整组退出**（验证 Provider 正常退组无驱动报忙、并发退组无 5 秒卡顿、无 hugepage / HBM 泄漏）。
3. **同机 Provider 强杀重启 + Proxy 缓存旧 GVA 读写**（验证单笔/批量快失败 `-2017`、恢复后重导入无数据面卡顿）。
4. **Provider 间 G2G 迁移**（单笔 + 批量 + 并发摘除）。
5. **融合部署回归**（URMA + RDMA + SDMA，单卡/多卡，确保零行为退化）。
6. **独立部署 Device RDMA / Host RDMA 冒烟**（确认共用的 `HybmConnBasedSegment` / `ComposeTransportManager` 无误伤）。
