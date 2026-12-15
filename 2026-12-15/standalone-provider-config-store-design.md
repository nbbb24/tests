# BM 独立部署改造设计｜通过 Config Store 握手，统一 Device RDMA、URMA 与 Host RDMA 建链与读写

**设计提案 · 2026-12-15**　基于 [Ascend/memfabric_hybrid master · e217ef3de](https://gitcode.com/Ascend/memfabric_hybrid/commit/e217ef3dee7308a3ff6579f1c843070e4f59a33b)（与最新 `upstream/master` `88af8fa72` 在 `src/hybm` 与 `src/smem/csrc` 源码完全一致）。本文记录现状、目标设计、跨模块契约、风险收敛与分期实施计划。文件删除均为拟议变更，尚未关联实施 PR 或 Issue。

## 1. 目标与边界

保留 BM 独立部署的 Provider 进程、多卡 DRAM 池和零容量 Proxy，**将独立部署与融合部署整合为同一套传输与内存管理代码**，消除目前并行维护的两套实现：

1. **控制面统一**：移除两套 Device Provider 自建的 TCP 监听、连接、收发线程和控制 URL。由 Config Store / Group Manager（下文简称 GM）管理成员、以轻量无持久化中继定向传递握手与排空消息。**稳态读写不经过 Config Store。**
2. **传输层统一**：Device RDMA、Device URMA、Host RDMA 各自只保留一套 `TransportManager`（融合与独立部署共用），消除 `RdmaProxyTransportManager`、`UrmaProxyTransportManager`、`StandaloneHostRdmaTransportManager` 与 `ProviderService` 整套独立外壳。
3. **内存段分期统一**：第一期冻结 `hybm_conn_based_provider.cpp` 保证控制面与传输层切换风险隔离；第二期将同机共享内存池（`/dev/hugepages`、`/dev/shm`、`memfd`）收敛复用 `HybmHostShmSegment` / 统一池抽象，最终消除 `HybmConnBasedSegment` 中的 Provider/Proxy 双轨语义。

```text
控制面    发起端 SMEM BM  ←→  Config Store / GM（轻量定向中继）  ←→  Provider SMEM BM
                │ 经 SMEM↔HYBM 内部契约搬运握手/排空描述 │
                ▼                                          ▼
资源管理   HYBM Entity                               HYBM Entity
          本地注册、导入池                            多卡绑定、选卡、池注册
                │                                          │
数据面    RdmaTransportManager      ←── QP 直连 ────→  RdmaTransportManager
          DeviceUrmaTransportManager ←─ channel 直连 → DeviceUrmaTransportManager
          HcomTransportManager      ←── HCOM 直连 ──→  HcomTransportManager
同机路径   已映射的 HOST_SHM 直接访问本地共享池
```

Device RDMA 复用融合部署的 QP 管理和读写实现，原来通过 Provider TCP 互发的 QP 结构随手工建链路径一起移除。使用融合部署的 HCCP 时，[设备侧仍有 RA 监听](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/wrapper/hccp/device_qp_manager.cpp#L61)和 [RaQpConnectAsync](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L642)；URMA 也仍有 [HCOMM 的主被动角色与 channelPort](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2126)。验收时应区分“Provider 额外自建的控制面端口（目标归零）”和“设备协议自身的数据面通信端口”。

### 架构取舍：为何仍保留单 Provider 进程多卡动态选卡

在设计前先明确一个前置取舍：

| 方案 | 优点 | 代价与判断 |
| --- | --- | --- |
| **A. 保留单 Provider 进程多卡 + GM 定向握手（本方案）** | 外部部署形态、C/Python API、单进程共享同一大页 DRAM 池不变；支持按对端物理卡与端口健康度动态回退选卡 | GM 需新增一类轻量无持久化定向 `CONTROL` 转发，融合 `RdmaTransportManager` 需解除进程级单卡 `static` 限制 |
| **B. Provider 改为每卡一个独立 Rank/Entity** | 无需动态选卡和 GM 握手轮次，与融合部署完全同构 | 改变现有部署拓扑与内存切分方式（单机 DRAM 池被按卡切碎，A2/A5 现网多卡容灾回退能力丧失），破坏兼容性 |

因此本方案选择 **A**，但明确约束 **Config Store / GM 只做无持久化、有界状态的轻量定向中继，不把 Store 做成重型持久化连接代理**。

### 需要保持的行为

| 场景 | 现有实现和要保留的行为 |
| --- | --- |
| Proxy → Provider，Device RDMA | [选卡](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L291)优先同物理卡，并跳过不可用 RoCE 端口。[当前握手](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L361)手工交换 QP、MR 和通知源；迁移后由融合部署 QP 管理器处理底层建链。 |
| Proxy → Provider，Device URMA | [Provider 根据请求端 endpoint 选择兼容卡](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L176)，返回该卡的 privateData 和 memoryKey。[发起端按本进程 GVA 重写 key](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L259)。 |
| Provider ↔ Provider，A5 迁移 | [现有出向 client](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L984)使用首张可见卡，入向按对端选卡。两个方向可以选不同卡，分别管理。保留[同步 Device URMA G2G 单笔及批量拷贝](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L481)。 |
| Host RDMA 独立部署 | 保留显式建链/断链、IO 期间防止 channel 提前释放、以及 Provider 导出单份大池 key 的能力，但合入统一 `HcomTransportManager`，移除 `StandaloneHostRdmaTransportManager` 与 `HostRdmaProviderService` 外壳。 |
| 同机与其他协议 | [已映射的本地 SHM](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L951)走本地读写。[无 HOST_SHM 的同机纯 RDMA](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_segment.h#L157)仍要建链。Proxy 之间继续由 [GM 剪枝](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L418)。 |

## 2. 现有链路与分期拟删文件（共 26 个源码文件 + 3 个 UT 文件）

[BM Join](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L282) 已把实体和切片放入 `baseInfo / externalInfo`。[ADD 回调](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L868)导入两类信息，[ESTABLISH 回调](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L981)执行 `hybm_mmap` 和 `hybm_transport_connect`。当前 HYBM 通过 [nic 导出 Provider 控制 URL](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L596)，同时在 [Proxy](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L821) 和 [Provider 出向](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1037)要求它存在，仅将 URL 置空会在准备阶段失败。

- **RDMA**：Proxy 连接 Provider 专用端口，发送 HELLO；Provider 选卡并返回 HELLO_ACK；两端手工交换 QP 参数、修改 QP，Provider 再发送 MR 和通知源；握手完成后，Proxy 用自己维护的 DirectLink 提交读写。
- **URMA**：Proxy 在 TCP 上发送 HELLO；Provider 选择兼容端点并返回 OFFER；双方通过 READY / ACK 确认建链，保留连接用于探活和 DRAIN / QUIESCED；实际读写已大量复用 `DeviceUrmaTransportManager`。
- **Host RDMA**：Provider 侧由 `HostRdmaProviderService` 包装 `StandaloneHostRdmaTransportManager`，Proxy 侧通过 `options.isProxy` 构造 `StandaloneHostRdmaTransportManager`，本质都是 `HcomTransportManager` 的薄子类。
- **A5 迁移**：同一 Provider 既接受入向连接，也作为主动端访问其他 Provider；现有 `UrmaProviderControlServer` 耦合了 G2G 拷贝，必须在删除服务前迁出。可对照[此前的 A5 入组建链和 KV 拷贝设计](../2026-12-09/a5-standalone-provider-join-link-implementation.md)。

全仓 `src/hybm/` 下文件名含 `proxy`、`provider` 或 `standalone` 的 **26 个源码文件（约 6,046 行）** 全部纳入分期消除范围：**15 个随 Device 旧路径直接下线，5 个待 Device 职责合并后删除，5 个随 Host RDMA 合入 `HcomTransportManager` 后删除，1 个内存模块文件在第二期收敛复用 `HybmHostShmSegment` 后删除。**

### 2.1 第一期随旧 Device 控制面下线删除（15 个文件）

| 文件 | 原来负责什么 | 替代方案与删除条件 |
| --- | --- | --- |
| [`rdma_proxy_transport_manager.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp)<br>[`rdma_proxy_transport_manager.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.h) | 维护 DirectLink、注册表、锁和线程级 AICPU 状态；解析 Provider URL，协商 QP 和 MR，换算 GVA，提交单笔或批量读写并同步。 | 由融合 `RdmaTransportManager`（及 `DeviceRdmaAicpuTransportManager`）的 Prepare、ConnectRank、RemoteIO 和批量路径接管。通过 Gate 0 与阶段 2/3 验证后删除。 |
| [`urma_proxy_transport_manager.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp)<br>[`urma_proxy_transport_manager.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.h) | 维护每个 Provider 的 Link、控制 fd 和后台线程；主动发起握手，校验 OFFER、改写本地 GVA，切换上下文并转发读写，退出时排空。 | Config Store 负责消息中继；`DeviceUrmaTransportManager` 统一管理 channel、key 和在途请求。Proxy 与 A5 迁移主动端均切换后删除。 |
| [`rdma_provider_control_server.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp)<br>[`rdma_provider_control_server.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.h) | 维护设备表、物理卡映射和 PeerLink；逐卡注册池，监听 TCP，优先选择同物理卡活跃端口，处理 QP 交换、移除和清理。 | Entity 侧多卡本地管理保留每卡注册及选卡回退；融合 QP 管理器接管建链；链路查询改看设备实际状态。 |
| [`urma_provider_control_server.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp)<br>[`urma_provider_control_server.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h) | 维护卡列表、Session、接入线程和工作线程；筛选兼容端点，准备 OFFER，确认就绪并协调排空；承担 A5 单笔、批量 G2G 和迁移池注册。 | 选卡与主动/被动实例收口到 Entity 多卡管理；迁移 G2G 拷贝接入主动 `DeviceUrmaTransportManager`；双向迁移和同时退组通过后删除。 |
| [`provider_control_io.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/common/provider_control_io.cpp)<br>[`provider_control_io.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/common/provider_control_io.h) | 定义握手截止时间，解析 IP、URL 和监听端口，建连、限时收发完整报文，检查 socket 存活及空闲状态。 | RDMA 与 URMA 均完成控制面切换后删除。由 GM 处理控制消息超时，设备后端检查 QP 或 channel 状态。 |
| [`rdma_provider_link.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_link.h) | 定义 HELLO、HELLO_ACK、QP、MR、DONE 二进制结构，以及 TypicalQp 转换和按结构收发模板。 | 融合 HCCP 接管 QP 协商；只保留选卡、端点、池及通知源所需的跨进程描述。 |
| [`urma_provider_protocol.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp)<br>[`urma_provider_protocol.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.h) | 定义六类消息及 rank、协议、池、channelPort、私有数据和 key；负责版本、长度、字节序、载荷上限和收发超时。 | 由统一 `CONTROL_TRANSPORT_HANDSHAKE` 报文承载（见第 3.2 节），旧 socket 编解码随之移除。 |
| [`rdma_provider_completion.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_completion.cpp)<br>[`rdma_provider_completion.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_completion.h) | `RdmaProviderSignal` 分配并注册通知源；`RdmaProviderCompletion` 管理 stream、notify、doorbell 和 fence read，等待完成并回收资源。 | 使用融合 RDMA 的通知源和同步逻辑；验证 native 与 AICPU 两条路径均能确认远端完成，且失败时不提前释放内存后删除。 |

### 2.2 第一期职责合并后删除的 Device 封装（5 个文件）

| 文件 | 原来负责什么 | 合并去向 |
| --- | --- | --- |
| [`rdma_provider_device.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.cpp)<br>[`rdma_provider_device.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.h) | 保存设备号、RDEV、MR 和映射信息；初始化或借用设备资源，注册 DRAM，创建/修改 QP，提交 WR，等待完成并销毁 QP。 | 将按卡设备句柄共享、借用与自有资源释放规则、HVA→本卡 DVA 映射合入 `RdmaTransportManager`（同时解除其进程级单卡 `static` 状态，见第 4.1 节）；去掉重复的 `CreateQp/CreateAiQp/ModifyQp/SubmitTransfer/WaitTransfer`。 |
| [`urma_provider_device.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp)<br>[`urma_provider_device.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h) | 封装一张卡的 `DeviceUrmaTransportManager`；打开指定设备，设置主动或被动角色，映射并注册主机内存，恢复调用方上下文，处理清理失败。 | 将按卡打开、ACL 上下文切换/HCCL 刷新和清理失败重试直接并入 `DeviceUrmaTransportManager` 及其本地多卡管理。 |
| [`provider_device_context.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/common/provider_device_context.h) | `UrmaProviderContext` 负责 ACL 上下文切换和 HCCL 当前设备刷新；`RdmaProviderDeviceContext` 共享设备句柄、stream、通知源及每个 QP 的完成对象。 | URMA 保留轻量的线程上下文 RAII guard 到 URMA 内部头文件；RDMA 按 `deviceId` 共享设备上下文，移除专属 completion 表和 `friend struct RdmaProviderDeviceContext` 声明后删除。 |

### 2.3 第一期收尾 / 并行整合 Host RDMA 并删除外壳（5 个文件）

此前方案保留了 `provider_service.h`、`host_rdma_provider_service.{h,cpp}` 和 `standalone_host_rdma_transport_manager.{h,cpp}`，这会导致 `ProviderService` 抽象和 `isProxy` 工厂分流长期滞留。核对实现后，这 5 个文件完全可以合并消除：

| 文件 | 现有差异（相对 `HcomTransportManager`） | 合入 `HcomTransportManager` 后的删除路径 |
| --- | --- | --- |
| [`standalone_host_rdma_transport_manager.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/host/standalone_host_rdma_transport_manager.h)<br>[`standalone_host_rdma_transport_manager.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/host/standalone_host_rdma_transport_manager.cpp) | 仅 202 行实现，差异只有 4 点：① `ReconnectMode::EXPLICIT`（显式 `ConnectRank` 而非后台自动重连）；② `ioGate_` 读写锁保护拷贝期间不提前销毁 broken channel；③ `brokenChannels_` 延迟回收；④ `GetConnectedProtocols` / `GetPeerRanks` 实时查询。 | 将上述 4 项能力以连接策略（`explicitConnect`）直接并入 [`HcomTransportManager`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.h#L62)，`DataOpHostRdma` 去掉 `dynamic_cast<StandaloneHostRdmaTransportManager *>`，统一通过基类 `LockForCopy()` 或传输层内部加锁保护。 |
| [`host_rdma_provider_service.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.h)<br>[`host_rdma_provider_service.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.cpp) | 仅 81 行壳代码，包了一层 `StandaloneHostRdmaTransportManager` 来适配 `ProviderService` 接口并导出单份 `poolKey_`。 | Host RDMA Provider 直接复用统一 `ComposeTransportManager` / `HcomTransportManager`（打开设备、注册整块池、导出 NIC 与 memory key），无需单独 `ProviderService` 子类。 |
| [`provider_service.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/common/provider_service.h) | 定义独立于 `TransportManager` 的另一套控制服务接口（`Init`/`Start`/`Stop`/`GetControlUrl`）。 | Device RDMA、Device URMA、Host RDMA 全部收口到 `TransportManager`（及 Entity 侧轻量的多卡集合管理）后，彻底删除 `provider_service.h` 以及 `ComposeTransportManager` 中的 `options.isProxy` 分支。 |

### 2.4 第二期收敛内存模块 [`hybm_conn_based_provider.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_provider.cpp)（1 个文件，823 行）

`hybm_conn_based_provider.cpp` 在 `HybmConnBasedSegment` 内部完整重写了一套 `/dev/hugepages` + `/dev/shm` + `memfd_create(MFD_HUGETLB)`（`/proc/<pid>/fd/<fd>` 打开）的共享内存池创建、导入、重启 inode 校验与释放逻辑，与融合部署的 [`HybmHostShmSegment`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_host_shm_segment.h#L47) 高度重复。**仅把函数移回 `hybm_conn_based_segment.cpp` 无法减少冗余，应按两步彻底收敛**：

| 阶段 | 处理方式与涉及职责 |
| --- | --- |
| **第一期（控制面与传输层统一期间）** | 保持内存池运行时行为不变，隔离改动风险；仅清理已确认无生产调用的死代码 [`OpenProviderShmWithRetry`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L161)（全仓仅定义、声明与一处 UT 调用，断言改测生产路径 `OpenLocalProviderShm`）。 |
| **第二期（内存段收敛，删除该文件）** | ① 将 memfd / hugetlbfs / `/dev/shm` 共享内存建池、重启 inode 校验与映射抽成共享的 `HostShmPool` 能力，由 `HybmHostShmSegment` 与跨机组合段共同复用（替代 `hybm_conn_based_provider.cpp` 的重复实现）；<br>② 统一“同机 SHM + 跨机网络”的段选择与地址分类：当 `dataOpType` 含 `HOST_SHM` 时同机 rank 走共享内存映射、跨机 rank 走网络传输，消除 `HYBM_DRAM_PROVIDER`、`ImportEntryKind::{ProviderPool, IgnoredProxy}`、`HybmIsHostProviderSlice`、`IsHostCombo/IsHostProvider/IsHostProxy` 等双轨判断；<br>③ 保留[本机 URMA 快路径](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L272)并迁移至本机拷贝层（`HostComposeDataOp` / `HybmLocalCopyWrapper`），完成后删除 `hybm_conn_based_provider.cpp`。 |

## 3. Config Store 如何完成握手与排空

在 [`smem_group_manager_def.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/smem_group_manager_def.h#L122) 的 `ControlOp` 枚举中新增 **`CONTROL_TRANSPORT_HANDSHAKE = 13`**（复用 `MessageType::CONTROL` 通道）。服务端已有[连接到 rank 的映射与 `SendControlToRank`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2109)，[客户端已有控制消息分发入口](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L1327)，HA 通过[底层 `TcpConfigStore`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/ha/smem_ha_config_store.cpp#L914) 沿用同一通道。

```mermaid
sequenceDiagram
    participant A as 发起端（Proxy 或迁移源）
    participant G as Config Store / GM
    participant B as 目标 Provider
    G->>A: ADD（导入对端公共信息与池描述）
    G->>B: ADD（导入对端公共信息）
    Note over A,B: 两端 ADD 成功，GM 分配 sessionGen 并触发 ESTABLISH
    A->>G: CONTROL_TRANSPORT_HANDSHAKE (HELLO, sessionGen)
    G->>B: 校验成员与代次后定向转发 HELLO
    B->>B: 选卡，在本卡执行 Prepare
    B->>G: CONTROL_TRANSPORT_HANDSHAKE (OFFER, sessionGen, card/key)
    G->>A: 定向转发 OFFER
    A->>A: 按本地 GVA 重写 key，执行 Prepare
    A->>B: 设备侧 HCCP 或 HCOMM 直连建链
    A->>G: CONTROL_TRANSPORT_HANDSHAKE (READY, sessionGen)
    B->>G: CONTROL_TRANSPORT_HANDSHAKE (READY, sessionGen)
    G->>A: ESTABLISH_ACK / ACK (sessionGen, per-rank result)
    G->>B: ESTABLISH_ACK / ACK (sessionGen, per-rank result)
    A->>B: 通过设备链路直接读写（不经 Config Store）
```

### 3.1 消息契约、代次归属与超时边界

#### 统一控制报文结构（`CONTROL_TRANSPORT_HANDSHAKE = 13`）

```cpp
enum class HandshakePhase : uint8_t {
    HELLO = 1,    // 发起端 -> 目标端：物理卡号、协议能力、本卡端点描述
    OFFER = 2,    // 目标端 -> 发起端：选中卡、实际网络端点、池范围、远端 MR/notify 凭据
    READY = 3,    // 任意端 -> GM/对端：本端 QP/channel 已就绪（含 status）
    ACK = 4,      // GM/对端 -> 双方：确认本代次链路可开放 IO
    DRAIN = 5,    // 退组端 -> 对端：通知停止新提交并排空在途 IO
    QUIESCED = 6, // 对端 -> 退组端：在途 IO 已归零，允许撤销设备通道
    ABORT = 7     // 任意端/GM -> 对端：本代次失败或取消，立即清理半开资源
};

struct TransportHandshakeEnvelope {
    uint16_t version;       // 协议版本，首次交互强校验
    uint8_t phase;          // HandshakePhase
    uint8_t flags;          // bit0: isMigrationOutbound 等方向标记
    uint32_t protocol;      // HYBM_DOP_TYPE_DEVICE_RDMA / HYBM_DOP_TYPE_DEVICE_URMA
    uint32_t srcRank;       // 发送方 rank（服务端按连接身份强校验，防止伪造）
    uint32_t dstRank;       // 接收方 rank
    uint32_t initiatorRank; // 本条定向链路的逻辑发起方（用于区分 A5 双向迁移链路）
    uint64_t sessionGen;    // 全局单调连接代次
    int32_t status;         // BM_OK 或失败错误码（BM_TIMEOUT / BM_NOT_CONNECTED 等）
    uint32_t payloadLen;    // <= MAX_HANDSHAKE_PAYLOAD_BYTES (64 KiB)
    // 后接 payloadLen 字节的协议私有描述（由 HYBM 编解码，GM 透传不落盘）
};
```

#### 代次（`sessionGen`）生成归属（避免冲突与 HA 脑裂）
- **唯一分配者：GM 服务端**，不由客户端自行生成。原因：现有 GM 的 [`requestId` 按发送任务重新分配](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1209)且[同批共享首任务值](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1118)，不能充当代次；若由客户端生成，A5 双向迁移和重连重试易出现双端代次错位。
- **单调性保证**：`sessionGen = (clusterEpoch << 32) | localSeq`。`clusterEpoch` 在 HA 主备切换 / Store 重启时从持久化任期递增，高 32 位严格单调；`localSeq` 为当前主 GM 内存原子递增序号。GM 在为一组 `(initiatorRank, targetRank, protocol)` 触发 `ESTABLISH`（或重连重建）时分配新的 `sessionGen` 并下发给两端。
- **幂等与废弃规则**：任意一端收到 `sessionGen < currentGen` 的报文直接丢弃；收到 `sessionGen == currentGen` 的重复 `HELLO`/`OFFER` 重发缓存结果，不重复注册或建 QP；收到 `sessionGen > currentGen` 的合法 `ESTABLISH`/`HELLO` 时，立即取消并清理旧代次半开资源，切换到新代次。

#### 三级超时边界与状态流转

| 层级 | 默认超时 | 负责模块 | 超时后的确定性行为 |
| --- | --- | --- | --- |
| **L1：控制报文重发/投递** | 2s 重发（区分“未送达”与“建链中”） | GM / TcpConfigStore | 对端已收到并回复正在处理时，停止高频重发，等待 L2 总超时 |
| **L2：单代次建链总超时** | 30s（可配置，与设备建链上限一致） | SMEM BM / HYBM | 取消本代次，向对端发送 `ABORT(sessionGen, BM_TIMEOUT)`，释放半开 QP/channel，按 rank 向 GM 上报失败 |
| **L3：退组 `DRAIN` 排空超时** | 5s（严格有界，可配置） | SMEM BM / HYBM | **绝不无限阻塞 `Leave()`/`Uninitialize()`**；超时后本地立即禁 IO、尝试撤销设备通道；若硬件无法确认完全静止，走既有 `RetainUnreleasedTransport` 兜底保留映射并记录告警 |

#### 阶段与顺序要点
1. **导入（JOIN / ADD）**：JOIN 携带公共实体信息与握手版本号。ADD 结束后由发起端判断该对端是本地 SHM 还是需设备链路：已映射同机 SHM 直接上报本地完成，Provider 侧不等不存在的握手；需设备链路的 rank 对由 GM 协调等双方 ADD 均成功后再触发 `ESTABLISH`（解决现有 GM [`EXCHANGED` 单方向推进](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L598)的问题）。
2. **交换（HELLO / OFFER）**：目标 Provider 选卡后先启动本端 `Prepare`，随即回复 `OFFER`（不等对端 ready）。发起端按本地 GVA 重写 key 后启动同协议 `Prepare`。A5 两个 Provider 的出向链路通过 `initiatorRank` 区分，可并发交换互不干扰。
3. **确认（READY / ACK）**：双方在可取消任务中等待各自 QP 或 channel 就绪后上报 `READY`；双端就绪并经 GM 确认（沿用[双向 `CONNECTED` 后晋升 `ACTIVE`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L680)）后才开放 IO。`ESTABLISH_ACK` 改为**延迟异步完成、按 rank 逐个回报实际结果**，替代当前 [`BackgroundEstablishConnection`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L293) 将单一返回值复制给整批并立即回 ACK 的做法。

### 3.2 SMEM ↔ HYBM 跨模块接口契约与无死锁线程模型

为保证 **HYBM 不持有 Store 指针、不引入 HYBM → SMEM 反向链接**，由 SMEM 驱动控制消息搬运、HYBM 负责设备侧状态推进。建议在 HYBM 内部头（如 `hybm_big_mem.h` 或内部扩展头 `hybm_handshake.h`）增加一组显式同步/非阻塞步进接口：

```cpp
// 1. 发起端生成 HELLO 载荷（不阻塞网络，仅读取本卡端点与能力）
int32_t hybm_handshake_build_hello(hybm_entity_t e, uint32_t peerRank, uint64_t sessionGen,
                                   uint32_t flags, hybm_exchange_info *helloOut);

// 2. 目标端收到 HELLO：选卡、在本卡 Prepare、生成 OFFER 载荷（不等待对端 ready）
int32_t hybm_handshake_handle_hello(hybm_entity_t e, uint32_t peerRank, uint64_t sessionGen,
                                    const hybm_exchange_info *helloIn, hybm_exchange_info *offerOut);

// 3. 发起端收到 OFFER：校验池范围、重写本地 GVA、在本卡 Prepare（不阻塞等待 QP/channel 就绪）
int32_t hybm_handshake_apply_offer(hybm_entity_t e, uint32_t peerRank, uint64_t sessionGen,
                                   const hybm_exchange_info *offerIn);

// 4. 在独立工作线程等待指定 rank/sessionGen 的底层 QP/channel 就绪（支持 cancelToken 取消）
int32_t hybm_handshake_wait_ready(hybm_entity_t e, uint32_t peerRank, uint64_t sessionGen,
                                  uint32_t timeoutMs, const std::atomic<bool> *cancelled);

// 5. 排空与中止：禁止新 IO、等待本地在途 IO 归零，或在 ABORT/超时后撤销该代次半开资源
int32_t hybm_handshake_drain_rank(hybm_entity_t e, uint32_t peerRank, uint64_t sessionGen, uint32_t timeoutMs);
int32_t hybm_handshake_abort_rank(hybm_entity_t e, uint32_t peerRank, uint64_t sessionGen);
```

#### 线程模型与锁顺序约束（消除死锁）
[GM 调度器](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L159)串行处理 ADD、REMOVE、ESTABLISH 和 QUERY，[BM 回调](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L802)持有 `peerMutex_`。如果两个 Provider 都在 `ESTABLISH` 回调里持锁同步等待对方处理入向 `HELLO`，必然互锁超时。强制遵守以下规则：
1. **GM 调度线程与 TCP 收包线程永不阻塞等待对端消息或设备就绪**：`OnEstablishConnection` 仅短时持有 `peerMutex_` 登记 `(peerRank, sessionGen)` 状态、调用 `hybm_handshake_build_hello` 并异步发送 `HELLO` 后立即释放锁返回。
2. **收包回调仅推进一步**：收到 `HELLO` / `OFFER` / `DRAIN` 后投递到 SMEM 的独立握手工作池执行 `handle_hello` / `apply_offer` / `wait_ready` / `drain_rank`，绝不在持有 `peerMutex_` 时调用阻塞型 HYBM 接口。
3. **严格锁序**：`peerMutex_`（仅保护 SMEM 会话表，毫秒内释放）→ 释放后再进入 HYBM 内部锁（`transportMutex_` / `ioGate_`），禁止反向回调持锁。

### 3.3 安全边界、扩展性与背压控制

- **安全与隐私**：转发时 GM 按连接绑定的认证身份校验 `srcRank`、`dstRank`、组成员、版本号与长度（`<= 64 KiB`）；HYBM 校验协议载荷。[`RegMemResult`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/wrapper/hccp/device_qp_common.h#L35)含本地句柄和 `lkey`，严禁直接序列化整个结构体作为新消息格式；禁止在日志中打印 MR key 或完整握手负载。
- **无持久化轻量中继**：GM 不将 `CONTROL_TRANSPORT_HANDSHAKE` 载荷写入 etcd / HA 持久化记录，内存中只保留每个活跃会话的轻量元数据（`sessionGen`、状态、超时时间戳），建链完成或超时即回收。
- **大规模集群限流与背压**：大规模集群（如数百 Proxy 同时上线或断线重连）下，为防止握手流量集中打爆单个 Provider 或 Store 转发队列：
  - GM 对单个 `dstRank` 维护有界在途转发队列（超出水位返回可重试背压错误码，发起端指数退避重试）；
  - 客户端侧限制每 rank 并发 `HELLO` 窗口（如单次批内按批次节流发送），稳态读写期间 Store 流量保持为 0。

### 3.4 控制面通道方案取舍

| 方案 | 判断 |
| --- | --- |
| **Config Store `CONTROL_TRANSPORT_HANDSHAKE` 定向中继** | **推荐。** 复用现有成员连接，无需持久化临时凭据，不产生额外端口。代价是新增一个 `ControlOp` 与异步完成路径。 |
| 仅用 Config Store KV | 若受限于现有 API，需按 `(group, src, dst, protocol, gen, phase)` 构造 key 并 Watch；但必须绕过 [Watch 立即返回旧值](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L830)、[同值 Set 不通知](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L591) 和断线重订阅，且[内存后端](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/backend/smem_local_memory_backend.cpp#L61)与[外部后端](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/backend/smem_external_backend.cpp#L204)均不支持 TTL，易残留僵尸 key。 |
| 全部放进 JOIN | 多卡描述随每次成员分发复制，无法按未来加入的 Proxy 动态选出当前活跃卡，且 [HA 会持久化 base 和 external](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L1982)。只在 JOIN 交换公共信息。 |

## 4. 统一传输层建链和读写

按协议彻底合并为单一实现。上层 DataOp 继续处理地址分类、本机拷贝和中转，AICPU 与 HCOMM 继续使用已有专用后端。每条链路只有一份设备状态，发起读写直接使用建链得到的 QP / channel。

| 协议 | 上层调用 | 统一后的唯一实现 |
| --- | --- | --- |
| Device RDMA | [DataOpDeviceRDMA::CopyRDMA](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L544) | `RdmaTransportManager`（及 `DeviceRdmaAicpuTransportManager`）：`Prepare → ConnectRank` 建好的 QP 直接交给 `ReadRemote / WriteRemote → RemoteIO` 与 AICPU 批量路径。 |
| Device URMA | [DataOpDeviceURMA::CopyURMA](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L372) | `DeviceUrmaTransportManager`：`Prepare → WaitRankReady` 建好的 channel 直接供 `RemoteIo / TransferRemoteBatchAsync` 使用。 |
| Host RDMA | [DataOpHostRdma](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L38) | `HcomTransportManager`：吸收 `ExplicitConnect`、`ioGate_` 与 `brokenChannels_` 延迟回收，直接服务融合与独立部署。 |

### 4.1 Device RDMA 复用融合部署（含多卡静态状态改造与前置 PoC）

[Compose 目前按 `isProxy` 分流](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L146)。改造后融合与独立部署共用同一后端选择和实现（native、AICPU 或显式开启 HCOMM）。

#### 必须先解除融合 `RdmaTransportManager` 的 6 处进程级单卡限制
当前融合态 [`RdmaTransportManager`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L637-L736) 默认“一个进程只打开一张 NPU”，如果直接让多卡 Provider 每卡持有一个实例，第 2 张卡会直接复用到第 0 张卡的句柄和 IP。改造必须先清理以下 6 处：

1. **`OpenTsd` 的 `static bool tsdOpened`**（[L639](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L639)）：改为按 `deviceId` 的进程级受保护表（`unordered_map<uint32_t, ...>`）与引用计数，确保每张卡独立打开/关闭。
2. **`RaInit` 的 `static bool raInitialized`**（[L658](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L658)）：改为按 `deviceId` 追踪状态；同时消除多卡串行打开时每次固定 `sleep_for(3s)`（8 卡叠加 24 秒）的启动开销（仅首次或并发冲突重试时等待）。
3. **`RetireDeviceIp` 的 `static bool deviceIpRetired` / `static in_addr retiredIp`**（[L685-L686](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L685-L686)）：改为按 `deviceId` 缓存各自 RoCE 网卡 IP。
4. **`RaRdevInit` 的 `static void *storedRdmaHandle`**（[L731](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L731)）：改为按 `deviceId` 管理的共享设备句柄表，并吸收 `RdmaProviderDevice` 中“自有 vs 借用 HCCL rdev”的释放所有权判定（从而安全删除 `RdmaProviderDeviceContext` 及其友元声明）。
5. **`static thread_local HybmStreamNotifyPtr notify_`**（[L68](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L68)）：改为按 `(manager/deviceId)` 索引的线程本地表，并在实例析构/代际变化时失效，避免同线程操作多卡串用 notify。
6. **`HybmVaManager` 单例的 `HVA → DVA` 映射冲突**（[L918](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L918) / [L952](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L952)）：Provider 将**同一段 `hostAddr` DRAM 池分别映射到多张 NPU 卡**，每张卡的 `DVA` 可能不同，不能写入进程全局单例 `HybmVaManager`；应支持 `RegisterMemoryRegion` 显式传入本卡已映射 `dva`，并在该卡实例私有 `registerMRS_` 中完成 `hostVa → regAddress(DVA)` 查表。

#### 其余 RDMA 融合适配点

| 改动点 | 建议实现与原因 |
| --- | --- |
| 多卡选卡与角色 | Provider 每张可用卡持有一个融合 `RdmaTransportManager`，保留 `RaRdevGetPortStatus` 选卡回退与 `peer → card` 表。HCCP 仍[按 rank 大小分配连接角色](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L112)，需覆盖 `proxyRank < providerRank` 与 `proxyRank > providerRank` 两种顺序。 |
| 设备信息与建链 | Proxy 发真实设备 NIC、物理卡号与能力；Provider 返回选中卡真实 NIC（须在完成 RA 监听后再取实际端口，防止端口占用递增导致失配）、池大小、注册设备地址、远端 `rkey`、notify 地址及 key。由 [`JoinableRanksQpManager`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L600) 完成 QP 连接，不再手工交换 QPN/PSN 或调用 `RaTypicalQpModify`。 |
| 远端 GVA 换算与重建 | 将远端 key 查表地址改写为发起端自己的 Provider GVA，保留目标卡实际 `regAddress`，按[现有地址换算](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L869)得到 `远端 DVA + (请求 GVA − 本地池 GVA)`。同 rank 重建前清理旧 MR 和 notify，避免[相同地址被跳过](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L958)。 |
| 就绪与实时查询 | [`WaitQpReady`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L363) 仅等远端 MR 表非空的 rank，零容量 Proxy 不贡献池会导致 Provider 漏等；改为按本卡实际已准备的 peer 集合检查 QP。补齐 RDMA 的 `GetConnectedProtocols` 实时查询（[基类默认返回空](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/hybm_transport_manager.h#L100)），供 [BM 查询路径](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L2247) 复核底层真实状态。 |
| 读写与 AICPU 回退 | native 走 [RemoteIO](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L791) 和 [Synchronize](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1062)，AICPU 走[融合批量提交](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L714)。保留原 Proxy AICPU 初始化失败时的[回退语义](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L165)，在交换描述前确定后端。 |
| 工厂清理三处前置障碍 | ① [native `OpenDevice`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L80) 拒绝 `HOST_SHM` 组合，改为只向单卡 manager 传入设备协议位；② [`CanPrepareTransportPeer`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L974) 不能过滤已选出的替代卡；③ [`ProviderPool` 常规切片导入](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1816)不提前建错设备链，由握手 `OFFER` 显式注入。 |

#### Gate 0 硬前置 PoC：同卡跨进程融合 HCCP 建链
融合 HCCP 的 [`JoinableRanksQpManager`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L965) 当前在 BM 场景使用固定 `BM_TAG`，且 [socket 匹配依赖对端 IP 和 tag](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L447)。在 A2 单机纯 RDMA 场景下，Provider 与 Proxy 绑定同一张 NPU（同 IP 多进程/多 rank），若固定 `BM_TAG` 导致 socket 串链或无法唯一匹配，则需在 `JoinableRanksQpManager` 中按 `(minRank, maxRank, sessionGen)` 构造唯一 tag 或扩展匹配键。**此 PoC 必须在 A2 硬件上先跑通，作为正式动工删除旧 RDMA 路径的硬前置门禁（Gate 0）。**

### 4.2 Device URMA 合并路径、收敛 `standalone_` 分叉与 A5 迁移

[`UrmaProviderDevice`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp#L18) 本身已持有 `DeviceUrmaTransportManager`，[`UrmaProxyTransportManager`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L459) 仅做上下文切换与转发。合并时重点完成三件事：

1. **统一状态与去除 `links_`/控制线程**：由 [`DeviceUrmaTransportManager`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2035) 一份 peer 状态统一管理 Prepare、channel、远端 key、单笔、批量与在途请求；发起端发送 endpoint 私有数据，目标端用 [`CanConnectPeer`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L904) 选卡并回传私有数据、pool key、大小与 `channelPort`（与已删除的控制端口完全解耦）。
2. **收敛 `device_urma_transport_manager.cpp` 内约 30 处 `if (standalone_)` 分叉**：逐条审视现有 `standalone_` 条件分支，将其中具备普遍价值的生命周期保护（如退场排空、`unregistering` 保护、异常不误删资源、多 endpoint 匹配）下沉为 `DeviceUrmaTransportManager` 的统一默认行为，仅保留“被动端禁止主动提交 IO（`passive_`）”与“外部显式指定端口/角色”两个最小开关，避免把文件级冗余转移为函数内的 `if (standalone_)` 冗余。
3. **A5 迁移与 DataOp 解耦**：将 A5 单笔/批量 G2G 校验、池注册与批量提交从 [`UrmaProviderControlServer`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L464) 移交给 Entity 多卡管理与主动 `DeviceUrmaTransportManager` 实例；去掉 [`hybm_data_op_device_urma.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L38) 中 `UsesProxy()` 与 `CopyWithSwap()` 对 `UrmaProxyTransportManager` 的 `dynamic_pointer_cast`，改用统一的 `CurrentThreadPendingCount()` 保留未完成 IO 对中转缓冲区的持有。

### 4.3 退出、异常崩溃与 HA 主备切换恢复矩阵

#### 正常退出顺序
**停止接收新 IO → 发送 `DRAIN(sessionGen)` → 等本地与对端在途 IO 归零（受 L3 超时约束） → `QUIESCED` → 撤销 QP 或 channel → `Leave` → 解绑回调 → 释放映射与内存池**。

[当前 `Leave`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L368) 和 [`Uninitialize`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L235) 先退组，[GM Checkout](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L369) 随即清掉成员状态并异步通知对端；改用 Store 转发排空后必须把 `DRAIN → QUIESCED` 前移到 `Leave` 之前，且两端同时退出时仍须响应对端的 `DRAIN` 请求。URMA 复用 [`BeginRankDrain / IsRankDrained`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L818)，RDMA 保留本地提交与回收互斥，卸载前仍核验 [`CleanupComplete`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L244)。

#### 异常与 HA 主备切换恢复矩阵

| 异常场景 | 发生阶段 | 确定性恢复策略 |
| --- | --- | --- |
| **Store 断连或 HA 主备切换** | `HELLO` / `OFFER` 在途（半开状态） | [Store 断连观察器](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_bm/smem_reconnect_manager.cpp#L23)立即取消本端所有未完成握手（`ABORT` 内部态、清理半开 QP/channel，不死等旧主回包）。新主以更高的 `clusterEpoch` 恢复成员并分配新 `sessionGen` 重发 `ESTABLISH`，两端幂等重建，不从持久化记录复用旧会话 key。 |
| **Store 断连或 HA 主备切换** | `READY` 等待 `ACK` | 同上：已建好但未收到最终 `ACK` 的代次在断连时标记待复核；重连后若数据面实测存活且成员代次未变可复核晋升，否则按新 `sessionGen` 撤销重建。 |
| **对端崩溃（`SIGKILL`/OOM）或单边网络分区** | 稳态运行中 | 结合 [GM 周期查询](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L507)与本地 QP/channel 真实状态判定故障；对双端共用的 RDMA QP 协调两端撤销并更新描述，对 A5 双向迁移按各自 `initiatorRank` 独立处置。 |
| **对端卡死 / 慢节点 / 失联** | `DRAIN` 等待 `QUIESCED` | **失联或超时绝不直接当成 `QUIESCED`，但也绝不无限阻塞退组。** 达到 L3 超时（默认 5s）后，本地禁止新 IO 并撤销本端通道；设备侧确认资源可安全释放后再回收，无法确认时调用 `RetainUnreleasedTransport` 保留注册和池并记录失败 rank、设备、代次、阶段和返回码，随后正常完成 `Leave`。 |

## 5. 关联改动与兼容性

### 5.1 清理调用点

- **创建与工厂**：清掉 [Compose 的三个 Proxy/Standalone 工厂分支](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L105)（Device RDMA、Device URMA、Host RDMA）、[旧字段转发](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L436)和 [Entity 中的 `InitProviderService`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L2033)。删除 `TransportOptions::isProxy`、`TransportRankPrepareInfo::{isProvider, providerControlUrl, providerGvaBase}`（Host RDMA 合入 `HcomTransportManager` 后即可一并移除，不再滞留）。
- **导入与 A5 迁移**：合并 [Proxy 准备](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L821) 与 [Provider 迁移准备](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1037)，去掉从 `nic` 读控制 URL 的逻辑；移除 `providerPeerClient_` 及[对控制服务的强转](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1432)。
- **DataOp 解耦**：去掉 [hybm_data_op_device_urma.cpp](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L38) 的 `UsesProxy` / `dynamic_pointer_cast<UrmaProxyTransportManager>`，以及 [hybm_data_op_host_rdma.cpp](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L38) 的 `standaloneTransport_` 特判。
- **RDMA 底层符号**：旧专属路径退出后，清理 [`LoadProviderSymbols`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.cpp#L71-L80) 中的 `RaGetQpAttr`、`RaTypicalQpModify`、`RaTypicalSendWr` 及其封装与测试桩，以及 [`rtRDMADBSend`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/under_api/vendor/ascend/ascend_api_impl.cpp#L114) 的专属封装（检查虚函数表兼容性）。**保留** `RaRdevGetPortStatus` 用于选卡端口健康探测，**保留**融合路径共用的 `hybm_rdma_aicpu.{h,cc}`、`RaSendWrV2`、`RaQpConnectAsync`。
- **配置与观测**：移除 [`MEMFABRIC_PROVIDER_PORT` 文档](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/docs/zh/wiki/user_guide/basic_configuration/environment_variables.md#L13)及对应环境变量读取。核对 [20 个旧 RDMA 跟踪项](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/common/hybm_ptracer.h#L343)（若有外部解析编号依赖则保留枚举号占位）。**保留** GM 的[角色剪枝](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L423)和 [TRANS 的角色设置](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_trans/smem_trans_entry.cpp#L625)。

### 5.2 升级与回滚

BM C / Python API、部署参数和上层读写调用保持不变。若存在直接调用 HYBM 且不经 SMEM 的独立部署调用方，可通过第 3.2 节的 `hybm_handshake_*` 内部接口自行搬运控制描述。下线 `MEMFABRIC_PROVIDER_PORT` 并在升级说明中区分“已移除的 Provider 控制端口”和“设备协议仍需的数据端口”。新握手版本号在 `HELLO` 首次交换时强校验，不支持同组跨版本混布，按组升级与按组回滚。

### 5.3 先修复 GM 的拓扑解析偏移缺陷

[HYBM 写入顺序](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L525)为 `magic`、`rankId`、`phyDevId`、`nic`、`layerCount`，[写入器按字节追加](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_ex_info_transfer.h#L183)。但 [GM 的 `ParseRankLinkMetadata`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L65) 在 `rankId` 后多读了一个 16 位 `role`，而 [JOIN 的 `role`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L362) 实际位于外层字段。按小端复算：

| 样例 | HYBM 从偏移 78 写入 | GM 从偏移 80 读取 |
| --- | ---: | ---: |
| `HOST_SHM`、`DEVICE_URMA` 两层 | 2 | 4,194,304 |
| `DEVICE_RDMA` 一层 | 1 | 262,144 |

两例均超过 8 层上限，GM 会把拓扑标为无效并退化走[宽松判断](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L427)。此外，[`CheckIn`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L228) 在首次 `ShouldLink` 前写入 `role`，但未调用 `UpdateRankLinkInfoLocked`。实施前需先用真实 HYBM 导出字节补齐跨模块往返测试并统一解析入口；修复时同步覆盖纯 RDMA 同机模式，避免被[GM 当前同机掩码](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L41)（仅含 SDMA 和 `HOST_SHM`）误剪。

## 6. 分期实施顺序与验收

每一阶段以完成右栏准入条件为进入下一阶段的门禁；**未通过 Gate 0 硬前置 PoC 不进入旧路径删除**。

| 阶段 | 实施内容 | 通过条件（准入门禁） |
| --- | --- | --- |
| **Gate 0. 硬前置 PoC 与基线修复** | ① 修复 GM `ParseRankLinkMetadata` 2 字节偏移与同机掩码；<br>② 解除 `RdmaTransportManager` 6 处进程级单卡 `static`/单例限制；<br>③ 在 A2 单机验证同卡跨进程（同 IP 多 rank）融合 HCCP 建链（必要时引入动态 tag）。 | 真实导出数据往返测试通过；A2 单机同卡双进程融合 RDMA 双向建链、native/AICPU 读写与 notify 完成均通过，两种 rank 顺序与端口占用递增场景均正确匹配。 |
| **1. 接通 GM 与 SMEM↔HYBM 契约** | 实现 `CONTROL_TRANSPORT_HANDSHAKE` 编解码、GM 分配 `sessionGen` 与定向中继、限流背压、延迟分 rank `ESTABLISH_ACK` 及第 3.2 节 `hybm_handshake_*` 接口。 | 重复、过期、乱序、版本不匹配、单 peer 失败、双端并发重入、Store 重连与 HA 主备切换均按状态机收敛；未就绪时禁 IO；无 `peerMutex_` 死锁。 |
| **2. 切换 Device RDMA** | Provider 多卡管理接入融合 `RdmaTransportManager`（含选卡回退与 `GetConnectedProtocols`），Proxy 切换融合 RDMA，下线 `RdmaProxyTransportManager` 与 `RdmaProviderControlServer` 调用。 | A2 单机/多机纯 RDMA 与 `host_shm:device_rdma`、AICPU 开关/回退、多卡首选端口故障回退、断链恢复全部通过。 |
| **3. 切换 Device URMA 与 A5 迁移** | 合并主动/被动共用逻辑，收敛 `device_urma_transport_manager.cpp` 内 `standalone_` 分叉，迁出 A5 单次/批量 G2G 拷贝，接入 `DRAIN/QUIESCED` 与 L3 超时兜底。 | 同机 SHM、跨机 URMA、两个 Provider 同时建链与双向迁移通过；两端同时退出、失联卡死（L3 超时）、控制连接重建和 HA 切换时无旧 key 复用、无提前解注册、不阻塞退组。 |
| **4. 删除 Device 旧代码（20 文件）** | 先删第 2.1 节 15 个旧控制面/Proxy 文件，再删第 2.2 节 5 个 Device 封装文件，清理 `LoadProviderSymbols` 中 3 个已弃用符号与专属 UT。 | 融合部署、独立部署（RDMA/URMA）与 TRANS 全量回归通过；Provider 自建控制面监听数为 0；稳态读写 Store 请求增量 = 0。 |
| **5. 整合 Host RDMA 并删除外壳（5 文件）** | 将 `ExplicitConnect`、`ioGate_`、`brokenChannels_` 并入 `HcomTransportManager`；删除 `StandaloneHostRdmaTransportManager`、`HostRdmaProviderService`、`provider_service.h` 及 `isProxy` 分支。 | 独立部署与融合部署 Host RDMA（含 >4 GiB 切片、断链恢复、benchmark `host_rdma`）全部通过。 |
| **6. 第二期收敛内存段（删除 `hybm_conn_based_provider.cpp`）** | 抽取共享 `HostShmPool` 复用 `HybmHostShmSegment` 能力，统一“同机 SHM + 跨机网络”地址分类与导入，迁出本机 URMA 快路径，删除 `hybm_conn_based_provider.cpp`。 | memfd、hugetlbfs、`/dev/shm` 回退、Provider 重启 inode 检测、同机拷贝与跨机混合批量拷贝全量通过。 |

### 测试迁移与性能对照

- **UT 迁移**：将 `provider_rdma_path_test.cpp`、`provider_urma_path_test.cpp` 的功能用例迁往共享后端及 Config Store；将旧 socket 编解码测试改为 `CONTROL_TRANSPORT_HANDSHAKE` 往返、代次去重、背压与非法载荷测试；将 `rdma_provider_completion_test.cpp` 中仍适用的断言迁往融合后端；将 `host_hcom_transport_manager_test.cpp` 末尾的 `StandaloneHostRdmaTransportManagerTest` 迁入 `HcomTransportManager` 测试集；同步更新 [RDMA manager 测试](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1163)、[URMA manager 测试](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5393)、[Entity 的 `FakeProvider`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L199) 和 [Compose 工厂测试](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1988)。
- **性能与资源对照**：同一套硬件、网络、协议、消息大小和并发度下对照改造前后：Join P50/P99、GM 消息量与 CPU 占用、重连耗时、线程与文件描述符数量、单笔延迟与批量带宽，并校验读回数据正确性与完成顺序。

```bash
bash script/run_ut.sh --fast ProviderRdmaPathTest
bash script/run_ut.sh --fast ProviderUrmaPathTest
bash script/run_ut.sh --fast GroupManagerTest
mfcli benchmark bm --deployment-mode standalone --protocol device_rdma --device 0
mfcli benchmark bm --deployment-mode standalone --protocol device_urma --ip "tcp://<A_IP>:12060" --device 0-2
mfcli benchmark bm --deployment-mode standalone --protocol host_rdma --ip "tcp://<A_IP>:12060"
```

### 尚待硬件验证项

1. **Gate 0（A2）**：同卡跨进程融合 HCCP 建链（固定 `BM_TAG` 是否冲突）及解除 6 处进程级 `static` 后的单进程多卡 RDMA 并发稳定性。
2. **A5 双向迁移**：双 Provider 同时退组与单边故障时，经 Config Store 转发 `DRAIN / QUIESCED` 及 L3 超时兜底的实测表现。
3. **HCOMM 后端**：显式开启 HCOMM 时的选卡、内存导出与就绪检查。

目前以上设计基于基线源码核对与静态推演，待按 Gate 0 → 阶段 6 逐步补齐 UT、硬件 ST 与性能对照数据。
