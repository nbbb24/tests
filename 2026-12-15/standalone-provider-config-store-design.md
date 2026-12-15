# BM 独立部署改造设计｜通过 Config Store 握手，统一 Device RDMA 和 URMA 建链与读写

**设计提案 · 2026-12-15**　基于 [Ascend/memfabric_hybrid master · e217ef3de](https://gitcode.com/Ascend/memfabric_hybrid/commit/e217ef3dee7308a3ff6579f1c843070e4f59a33b)。本文记录现状、目标设计和实施计划。文件删除均为拟议变更，尚未关联实施 PR 或 Issue。

## 1. 目标与边界

保留 BM 独立部署的 Provider 进程、多卡 DRAM 池和零容量 Proxy。移除两套 Device Provider 自建的 TCP 监听、连接、收发线程和控制 URL。由 Config Store 管理成员、定向传递握手描述和协调退出。HYBM 在 Provider 侧选卡，双方在本地建链、提交读写及回收设备资源。**读写不经过 Config Store。**

目前同一条设备链路同时受 Group Manager、Provider TCP 会话和设备协议状态影响。RDMA 还单独维护了一套 QP 建立、提交和完成逻辑。改造后，Config Store 的 Group Manager（下文简称 GM）协调成员和握手，HYBM 负责选卡、注册和设备状态。每个协议由同一套 TransportManager 完成建链和读写，独立部署与融合部署共用实现。

```text
控制面    发起端 SMEM BM  ←→  Config Store / GM  ←→  Provider SMEM BM
                │ 交换本端描述、应用对端描述、报告就绪 │
                ▼                                    ▼
资源管理   HYBM Entity                         HYBM Entity
          本地注册、导入池                     多卡、选卡、池注册
                │                                    │
数据面    RDMA manager  ←────── QP 直连 ──────→  RDMA manager
          URMA manager  ←──── channel 直连 ───→  URMA manager
同机路径   已映射的 HOST_SHM 直接访问本地共享池
```

Device RDMA 复用融合部署的 QP 管理和读写实现。原来通过 Provider TCP 互发的 QP 结构可以随手工建链路径一起移除。使用融合部署的 HCCP 时，[设备侧仍有 RA 监听](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/wrapper/hccp/device_qp_manager.cpp#L61)和 [RaQpConnectAsync](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L642)。URMA 也仍有 [HCOMM 的主被动角色与 channelPort](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2126)。验收时应区分 Provider 额外监听端口和设备协议自己的连接。

### 需要保持的行为

| 场景 | 现有实现和要保留的行为 |
| --- | --- |
| Proxy → Provider，Device RDMA | [选卡](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L291)优先同物理卡，并跳过不可用 RoCE 端口。[当前握手](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L361)手工交换 QP、MR 和通知源。迁移后由融合部署 QP 管理器处理底层建链。 |
| Proxy → Provider，Device URMA | [Provider 根据请求端 endpoint 选择兼容卡](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L176)，返回该卡的 privateData 和 memoryKey。[发起端按本进程 GVA 重写 key](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L259)。 |
| Provider ↔ Provider，A5 迁移 | [现有出向 client](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L984)使用首张可见卡，入向按对端选卡。两个方向可以选不同卡，分别管理。保留[同步 Device URMA G2G 单笔及批量拷贝](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L481)。 |
| 同机与其他协议 | [已映射的本地 SHM](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L951)走本地读写。[无 HOST_SHM 的同机纯 RDMA](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_segment.h#L157)仍要建链。Proxy 之间继续由 [GM 剪枝](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L418)。[Host RDMA](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.cpp#L20)仍需导出自己的 NIC 和池 key，不删其端点。 |

## 2. 现有链路与拟删文件

[BM Join](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L282) 已把实体和切片放入 `baseInfo / externalInfo`。[ADD 回调](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L868)导入两类信息，[ESTABLISH 回调](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L981)执行 `hybm_mmap` 和 `hybm_transport_connect`。当前 HYBM 通过 [nic 导出 Provider 控制 URL](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L596)，同时在 [Proxy](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L821) 和 [Provider 出向](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1037)要求它存在。仅将 URL 置空会在准备阶段失败。

- **RDMA**　Proxy 连接 Provider 专用端口，发送 HELLO。Provider 选卡并返回 HELLO_ACK。两端手工交换 QP 参数、修改 QP，Provider 再发送 MR 和通知源。握手完成后，Proxy 用自己维护的 DirectLink 提交读写。
- **URMA**　Proxy 在 TCP 上发送 HELLO。Provider 选择兼容端点并返回 OFFER。双方通过 READY / ACK 确认建链，保留连接用于探活和 DRAIN / QUIESCED。实际读写已经大量复用 DeviceUrmaTransportManager。
- **A5 迁移**　同一 Provider 可接受入向连接，也可以作为主动端访问其他 Provider。现有控制服务还承担 G2G 拷贝，因此必须在删除服务前迁出这部分功能。可对照[此前的 A5 入组建链和 KV 拷贝设计](../2026-12-09/a5-standalone-provider-join-link-implementation.md)。

以 `src/hybm/csrc/transport/` 下文件名含 `proxy` 或 `provider` 的 23 个源文件和头文件为统计范围。**15 个随旧路径下线，5 个待职责合并后删除，3 个保留。** 内存模块和测试单独列出。下表文件名链接指向基线源码。

### 2.1 旧路径替换后删除的 15 个文件

| 文件 | 原来负责什么 | 替代方案与删除条件 |
| --- | --- | --- |
| [`rdma_proxy_transport_manager.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp)<br>[`rdma_proxy_transport_manager.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.h) | 头文件维护 DirectLink、注册表、锁和线程级 AICPU 状态。实现侧解析 Provider URL，协商 QP 和 MR，换算 GVA，提交单笔或批量读写并同步。 | 由融合 RDMA 的 Prepare、ConnectRank、RemoteIO 和 AICPU 批量路径接管。验证同卡跨进程、异步完成、断链恢复后删除。 |
| [`urma_proxy_transport_manager.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp)<br>[`urma_proxy_transport_manager.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.h) | 维护每个 Provider 的 Link、控制 fd 和后台线程。主动发起握手，校验 OFFER、改写本地 GVA，切换上下文并转发读写，退出时排空。 | Config Store 负责消息交换。DeviceUrmaTransportManager 管理 channel、key 和在途请求。Proxy 和 A5 迁移主动端都切换后删除。 |
| [`rdma_provider_control_server.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp)<br>[`rdma_provider_control_server.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.h) | 维护设备表、物理卡映射和 PeerLink。逐卡注册池，监听 TCP，优先选择同物理卡的活跃端口，处理 QP 交换、移除和清理。 | 本地 Provider 资源管理保留每卡注册及选卡回退。融合 QP 管理器接管建链。链路查询改看设备实际状态。 |
| [`urma_provider_control_server.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp)<br>[`urma_provider_control_server.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h) | 维护卡列表、Session、接入线程和工作线程。筛选兼容端点，准备 OFFER，确认就绪并协调排空。还实现 A5 单笔、批量 G2G 和迁移池注册。 | 将选卡、主动与被动实例交给本地资源管理。迁移拷贝接入主动 URMA 实例。双向迁移和同时退组通过后移除。 |
| [`provider_control_io.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/common/provider_control_io.cpp)<br>[`provider_control_io.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/common/provider_control_io.h) | 定义握手截止时间，解析 IP、URL 和监听端口，建连、限时收发完整报文，检查 socket 存活及空闲状态。 | 两种协议都完成控制面切换后删除。由 GM 处理消息超时，设备后端检查 QP 或 channel 状态。 |
| [`rdma_provider_link.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_link.h) | 定义 HELLO、HELLO_ACK、QP、MR、DONE 二进制结构，以及 TypicalQp 转换和按结构收发模板。 | 融合 HCCP 接管 QP 协商。只保留选卡、端点、池及通知源所需的跨进程描述。 |
| [`urma_provider_protocol.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp)<br>[`urma_provider_protocol.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.h) | 头文件定义六类消息及 rank、协议、池、channelPort、私有数据和 key。实现侧负责版本、长度、字节序、载荷上限和收发超时。 | 在 GM 控制消息中保留必要字段、边界校验、双端完成和排空语义。旧 socket 编解码随之移除。 |
| [`rdma_provider_completion.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_completion.cpp)<br>[`rdma_provider_completion.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_completion.h) | RdmaProviderSignal 分配并注册通知源。RdmaProviderCompletion 管理 stream、notify、doorbell 和 fence read，等待提交完成并回收资源。 | 使用融合 RDMA 的通知源和同步逻辑。验证 native、AICPU 两条路径均能确认远端完成，且失败时不提前释放内存。 |

### 2.2 合并职责后可删除的 5 个文件

| 文件 | 原来负责什么 | 合并去向 |
| --- | --- | --- |
| [`rdma_provider_device.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.cpp)<br>[`rdma_provider_device.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.h) | 保存设备号、RDEV、MR 和映射信息。初始化或借用设备资源，注册 DRAM，创建普通或 AI QP，修改 QP，提交 WR，等待完成并销毁 QP。 | 每卡 RDMA manager 保留设备绑定、借用与自有资源的释放规则、HVA 到 DVA 映射和 MR 生命周期。去掉重复的 CreateQp、CreateAiQp、ModifyQp、SubmitTransfer 和 WaitTransfer。 |
| [`urma_provider_device.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp)<br>[`urma_provider_device.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h) | 封装一张卡的 DeviceUrmaTransportManager。打开指定设备，设置主动或被动角色，映射并注册主机内存，恢复调用方上下文，处理清理失败。 | 将按卡打开、注册和清理放入 URMA manager 及其本地实例管理。确保释放失败后仍可重试。 |
| [`provider_device_context.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/common/provider_device_context.h) | UrmaProviderContext 负责 ACL 上下文切换和 HCCL 当前设备刷新。RdmaProviderDeviceContext 共享设备句柄、stream、通知源及每个 QP 的完成对象。 | URMA 保留上下文保护。RDMA 保留必要的共享设备所有权，移除专属 completion 表和对应友元声明。两侧均无引用后删除。 |

### 2.3 保留的 3 个文件和 Host 路径

[`provider_service.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/common/provider_service.h) 定义初始化、池注册、启停、内存 key 导出、链路查询和资源回收接口。建议将其收敛为本地资源管理接口，去掉专用监听端口。[`host_rdma_provider_service.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.cpp) 与 [`host_rdma_provider_service.h`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.h) 仍管理 Host RDMA 的 NIC、内存 key 和 peer 状态。Host 侧的 GetControlUrl 返回格式化的网络端点，可随接口调整改名。保留 StandaloneHostRdmaTransportManager 和它使用的 isProxy 分支。

### 2.4 单独处理内存模块 [`hybm_conn_based_provider.cpp`](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_provider.cpp)

这个文件实现 `HybmConnBasedSegment` 的成员函数。[段工厂](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_mem_segment.cpp#L162)仍为独立部署选择该段。建议本轮保留内存实现。若需要合并文件，可将下列职责归回 `hybm_conn_based_segment.cpp`，单独评审这次移动。

| 现有职责 | 处理 |
| --- | --- |
| [分配时建池](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L163) → [MapProviderShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L822) | 保留 memfd、文件回退和 NUMA 策略。纯 Device RDMA 只跳过同机 Proxy 映射，Provider 仍需分配并注册真实 DRAM。 |
| [导入池](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L378) → [ImportHostProvider](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L398) | 保留池描述、同机映射、重启后身份校验和重新映射。[同机纯 RDMA](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_segment.h#L159) 与 HOST_SHM 的分流保留。 |
| [地址分类](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L620)、[批量分类](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L628)和[本机 URMA 快路径](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L272) | Entity 和 [HostComposeDataOp](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L304) 仍在调用。若整理文件，快路径可以移到本机拷贝层，不能丢掉批量路径。 |
| [OpenProviderShmWithRetry](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L161) | 全仓只找到定义、[声明](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_segment.h#L130)和[一处单测调用](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1061)。可单独删掉，并把断言改测生产路径 [OpenLocalProviderShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L193) 的双目录选择与重试。 |

## 3. Config Store 如何完成握手

建议扩展现有 `MessageType::CONTROL`，给设备链路增加一类按 rank 路由的消息。服务端已有 [连接到 rank 的映射与 SendControlToRank](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2109)，[客户端已有控制消息分发入口](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L1327)，需要补齐客户端上行、服务端校验和定向转发、客户端接收及异步完成。HA 通过[底层 TcpConfigStore](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/ha/smem_ha_config_store.cpp#L914)沿用同一通道。

```mermaid
sequenceDiagram
    participant A as 发起端（Proxy 或迁移源）
    participant G as Config Store / GM
    participant B as 目标 Provider
    G->>A: ADD 并导入对端信息
    G->>B: ADD 并导入对端信息
    Note over A,B: 两端 ADD 成功，触发需要设备链路的 ESTABLISH
    A->>G: 本卡描述、协议、连接代次
    G->>B: 定向转发
    B->>B: 选卡，启动本端 Prepare
    B->>G: 所选卡的设备描述和池 key
    G->>A: 定向返回
    A->>A: 重写本地 GVA，启动 Prepare
    A->>B: 设备侧 HCCP 或 HCOMM 建链
    A->>G: 本端就绪
    B->>G: 本端就绪
    G->>A: 确认本次连接
    G->>B: 确认本次连接
    A->>B: 通过设备链路直接读写
```

### 3.1 消息、顺序和状态

| 阶段 | 建议交换的信息 | 完成条件 |
| --- | --- | --- |
| JOIN / ADD | 公共实体、池描述、角色、支持的版本 | 双方完成导入，已映射的同机 SHM 单独报告完成 |
| HELLO | 组、发起与目标 rank、连接代次、物理卡号、协议和本卡端点 | 目标端校验来源、版本、能力，选中可用卡 |
| OFFER | 选中卡、实际网络端点、池范围、协议所需的远端内存凭据和私有数据 | 发起端校验池范围，按本地 GVA 建立查表关系 |
| READY / ACK | 同一代次的两端设备就绪结果及失败原因 | 两侧均成功后才允许 IO，GM 按 peer 记录结果 |
| DRAIN / QUIESCED | 对应链路、代次与排空结果 | 停止新提交，等待在途 IO 完成，再释放设备资源 |

1. **导入。** JOIN 携带公共信息和握手协议版本。ADD 结束后由发起端根据实际导入结果决定是否要设备链路。对已映射 SHM，报告本地完成，Provider 侧不等不存在的握手。对需要设备链路的 rank 对，等双方 ADD 成功再启动交换。现有 GM 的 [EXCHANGED 按单方向推进](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L598)，这一步需要对新路径显式协调。
2. **交换。** 复用 ESTABLISH 触发。首包携带发起端物理设备号、协议能力和本端设备描述。目标 Provider 在自己的进程选卡，拿到本卡的网络地址、池 key 和大小。先启动本端 Prepare，随即返回对端所需描述，不能等对端 ready 再回包。发起端重写本地 GVA，启动同协议 Prepare。A5 两个 Provider 的出向请求可同时发出。
3. **确认。** 双方先完成本批所有 peer 的 Prepare，再在可取消的任务中等待各自 QP 或 channel 就绪。保留 URMA 的 READY / ACK 语义，设备成功和对端确认后才允许提交。GM 的 ESTABLISH_ACK 只在实际完成后发送，按 peer 回报。沿用 [双向 CONNECTED 后才晋升 ACTIVE](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L680)。对一条 Proxy→Provider 数据链，两个 GM 方向确认同一条连接。对 Provider 间迁移，分别确认两条独立的出向链路。
4. **重试。** 给每次新建链分配双方一致的代次，按组、发起 rank、目标 rank、协议、代次和阶段匹配消息。回复沿用原始方向标识。同代重发复用已创建资源或重发结果，离组重入、重选卡或控制连接重建时废弃旧代。GM 的 [requestId 按发送任务重新分配](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1209)，[同批还取第一个任务的值](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1118)，不能充当双方共享的连接代次。最终 ACK 也要校验代次。

**线程约束。** [GM 调度器](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L159)串行处理 ADD、REMOVE、ESTABLISH 和 QUERY，[BM 回调](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L802)持有同一把 peerMutex_。如果两个 Provider 都在 ESTABLISH 里阻塞等对方处理入向请求，双方都会超时。收包线程只校验和投递，回调登记待处理状态后释放锁。每条消息推进一步，所有需要对端参与的等待都放到调度线程之外。当前 [BackgroundEstablishConnection](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L293) 会把一次返回值复制给全批并立即发 ACK，新路径需要延迟完成，并按 rank 返回实际建链结果。现有 GM [默认 2 秒重发，最多 10 次](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h#L41)，应区分消息未送达和设备仍在建链，保留有上限的设备超时。

### 3.2 模块接口与消息边界

| 模块 | 改造职责 |
| --- | --- |
| SMEM BM | 在 ADD 后判定本地或设备路径。驱动 HYBM 导出描述、应用对端描述、异步完成、查询和排空。 |
| Config Store / GM | 编解码和路由控制消息，校验组成员、连接代次与阶段，管理超时及逐 peer 完成。避免把临时设备凭据写入持久化成员记录。 |
| HYBM Entity | 将 rank 和方向映射到本地设备实例，管理池、选卡、注册及清理。HYBM 不持有 Store 指针。 |
| 协议 TransportManager | 在指定设备上生成端点描述，应用远端 key，创建并查询真实 QP 或 channel，执行读写、同步和释放。 |

转发时以连接绑定的身份校验发起方、目标成员、组、版本和长度，HYBM 负责校验设备协议描述。仅向该 peer 发送选中卡所需字段。[RegMemResult](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/wrapper/hccp/device_qp_common.h#L35)含本地句柄和 lkey，不应直接将整个结构体作为新消息格式。禁止在日志中打印 MR key 或完整握手负载。对同代重复请求重发同一结果，避免重复注册和分配 QP。

### 3.3 方案取舍

| 方案 | 判断 |
| --- | --- |
| Config Store CONTROL 定向转发 | 推荐。利用现有成员连接，无须给每条链路保存一组持久化密钥。代价是新增控制消息、异步完成和重连处理，建链期增加 Store 流量。 |
| 仅用 Config Store KV | 如果限制为现有 API，可按组、源、目标、协议、代次、阶段构造独立 key，双方在 ADD 后订阅已知 key，按阶段 Set 和清理。必须处理 [Watch 立即返回旧值](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L830)、[相同值 Set 不触发通知](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L591) 和断线重订阅。不能靠 TTL 统一清理，[内存后端](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/backend/smem_local_memory_backend.cpp#L61)与[外部后端](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/backend/smem_external_backend.cpp#L204)均不支持 TTL。 |
| 全部放进 JOIN | 多卡描述会随每次分发复制，无法在 JOIN 时根据未来加入的 Proxy 选出当前可用卡。[HA 还会持久化 base 和 external](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L1982)。只在 JOIN 交换公共信息。 |

## 4. 统一 Device 建链和读写

按协议合并。RDMA 的连接状态和 native 读写归入 `device_rdma_transport_manager.cpp`，URMA 的连接状态和读写归入 `device_urma_transport_manager.cpp`。上层 DataOp 继续处理地址分类、本机拷贝和中转，AICPU 与 HCOMM 继续使用已有专用后端。每条链路只有一份设备状态，发起读写直接使用建链得到的 QP 或 channel。

| 协议 | 上层调用 | 同一套实现内的建链和读写 |
| --- | --- | --- |
| RDMA | [DataOpDeviceRDMA::CopyRDMA](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L544) | `Prepare → ConnectRank` 建好的 QP 直接交给 `ReadRemote / WriteRemote → RemoteIO`。AICPU 通过已有派生类提交批次。 |
| URMA | [DataOpDeviceURMA::CopyURMA](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L372) | `Prepare → WaitRankReady` 建好的 channel 直接供 `RemoteIo / TransferRemoteBatchAsync` 使用。 |

### 4.1 Device RDMA 复用融合部署

[Compose 目前按 isProxy 分流](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L146)。独立部署走 `RdmaProxyTransportManager`，融合部署按配置走 native、AICPU 或 HCOMM。建议两种部署共享后端选择和实现，部署方式只决定内存来源、设备数、选卡和对端描述。先验证当前独立部署覆盖的 native 和 AICPU，再验证显式开启 HCOMM 的组合。

| 改动点 | 建议实现与原因 |
| --- | --- |
| 多卡 Provider | 每张可用卡持有一个融合 RDMA manager，显式绑定设备和上下文。Provider 保留选卡、同一 DRAM 池逐卡映射和 `peer → card` 表。Proxy 单卡。选卡只确定本地设备，HCCP 仍[按 rank 大小分配连接角色](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L112)，要覆盖两种 rank 顺序。 |
| 设备信息 | Proxy 发送真实设备 NIC、物理卡号和协议能力。Provider 返回选中卡的真实 NIC、池大小、注册设备地址、远端 rkey、notify 地址及 key。HCCP 原生路径使用 [Prepare → SetRemoteRankInfo → Startup](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L273)，由 [JoinableRanksQpManager](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L600) 完成 QP 连接。无须经 Store 交换 QPN、PSN 或执行旧的 `RaTypicalQpModify`。若启用 HCOMM，双方走相同后端并按其私有描述建 channel。 |
| 地址与内存注册 | [原 Provider 每卡映射 DRAM](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.cpp#L407)，[Proxy 也区分借用和自有映射](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L219)。融合 RDMA 当前依赖 [HVA→DVA 查询](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L906)，需要支持传入已映射的本卡 DVA。将远端 key 的查表地址改为发起端自己的 Provider GVA，保留目标卡实际 `regAddress`。按[现有地址换算](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L869)得到 `远端 DVA + (请求 GVA − 本地池 GVA)`。同 rank 重建前清理旧 MR 和 notify，避免[相同地址被跳过](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L958)。 |
| 就绪与断链 | [WaitQpReady](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L363) 只等待远端 MR 表非空的 rank，零容量 Proxy 不贡献池，Provider 可能漏等。按选中卡的实际 peer 集合检查 QP。补齐 RDMA 的 `GetConnectedProtocols` 实时查询，[基类默认返回空](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/hybm_transport_manager.h#L100)，[BM 查询路径](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L2247)会再次检查底层协议。不能仅相信上次 CONNECTED 缓存。 |
| 读写与完成 | native 走 [RemoteIO](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L791) 和 [Synchronize](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1062)，AICPU 走[融合批量提交](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L714)。两条路径都要有远端 notify。保留原 Proxy AICPU 初始化失败时的[回退语义](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L165)，在交换描述前确定后端。检查批量提交、同步失败和同 rank 并发行为。 |

**直接切换工厂会遇到三处问题。** [native OpenDevice](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L80) 明确拒绝 HOST_SHM 组合，应给单卡 manager 传设备协议位，实体仍保留本地 SHM 策略。[CanPrepareTransportPeer](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L974) 会跳过空 NIC 或物理编号不匹配的对端，不能用它过滤已选出的替代卡。[ProviderPool 的常规切片导入](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1816)只为 Host RDMA 读 key，设备端要显式将本次选卡结果交给对应 manager，避免通用导入提前建错链。

**优先做同机验证。** 融合 RDMA 在 [OpenDevice](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L123) 生成 NIC，[RA 实际监听](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/wrapper/hccp/device_qp_manager.cpp#L73)可能在端口占用时递增。发布前应完成必要的本地监听准备，回传实际端口。[BM 当前使用固定 tag](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L965)，而 [socket 匹配依赖对端 IP 和 tag](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L447)。同一张卡跨进程、同 IP 多 rank 要验证是否能唯一匹配。先测 A2 单机纯 RDMA，确认两进程可在同卡完成 RA 建链和双向读写，再删除旧实现。

### 4.2 Device URMA 合并路径与 A5 迁移

[UrmaProviderDevice](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp#L18) 本来就持有 `DeviceUrmaTransportManager`。[Proxy 的读写函数](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L459)主要切 ACL 上下文、检查连接并转发。把这层独有的状态合回 [DeviceUrmaTransportManager](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2035)，让同一份 peer 状态同时管理 Prepare、channel、远端 key、[单笔](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2448)、[批量](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3007)和在途请求，去掉 Proxy 的第二份 `links_` 和控制线程。

- 发起端发送实际 endpoint 私有数据和协议位。目标端通过 [CanConnectPeer](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L904) 筛选兼容卡，在该卡 Prepare 后回传私有数据、pool key、大小和 channelPort。保留 [channelPort 与 Provider TCP 端口相互独立](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2126)的语义。
- 保留专用于被动端的 `passive_` 约束。Provider 间迁移继续使用主动实例，不能用被动实例直接发起读写。迁移的 G2G 参数校验、池注册和批量提交从 [UrmaProviderControlServer](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L464) 移交给 Provider 本地资源管理和主动 URMA 实例。
- 迁移 [UsesProxy](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L38) 和 [CopyWithSwap](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L799) 两处具体类型判断，改用实际生命周期模式和 [CurrentThreadPendingCount](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L918)。保留未完成 IO 对中转缓冲区的持有，复测同机拷贝、未注册内存和多 rank 批量请求。

### 4.3 退出、异常与恢复

正常退出的建议顺序为 **停止接收新 IO → DRAIN → 等本地在途 IO 归零 → QUIESCED → 移除 QP 或 channel → Leave → 解绑回调 → 释放映射与内存池**。两端同时退出时仍处理对端的排空请求。URMA 复用 [BeginRankDrain / IsRankDrained](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L818)。RDMA 保留本地提交与回收互斥，按实际在途批次完成同步。

[当前 Leave](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L368) 和 [Uninitialize](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L235) 先退组，[GM Checkout](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L369) 随即清掉成员状态并异步通知对端。改用 Store 后必须前移排空通信，Leave 返回不代表对端已排空。卸载前仍检查 [CleanupComplete](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L244)。失联或超时不能直接当成 QUIESCED，先禁止新 IO，设备侧确认旧通道已撤销且资源可释放后再回收。无法确认时保留注册和池，记录失败 rank、设备、代次、阶段和返回码。

[Store 断连观察器](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_bm/smem_reconnect_manager.cpp#L23)用于废弃旧代，结合 [GM 周期查询](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L507)和本地 QP / channel 状态识别故障。现有周期查询只降级被报告的方向。对双端共用的 RDMA QP，重建时协调两端撤销并更新描述。对 A5 两个方向的资源按对应会话处理。HA 恢复时不从持久化记录复用旧会话 key，重新核对本地资源和成员代次。

## 5. 关联改动与兼容性

### 5.1 清理调用点

- **创建和参数。** 清掉 [Compose 的两个 Device 工厂分支](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L155)、[旧字段转发](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L436)和 [Entity 中的服务端构造](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L2033)。删除 [ProviderServiceOptions::listenPort](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/common/provider_service.h#L17) 和 [providerControlUrl](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/common/hybm_transport_common.h#L237)。若新端点描述已承载角色和池基址，可同时去掉旧 prepare 中的 isProvider 和 providerGvaBase。[Host 工厂](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L105) 仍用 isProxy，[Host 的 GetControlUrl](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.cpp#L74) 返回 NIC，不能全局清空 nic 或按名称删掉 isProxy。
- **导入。** [Proxy 准备](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L821) 和 [Provider 迁移准备](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1037) 都从 nic 取控制 URL。合并为按 rank 应用端点描述，保留[过滤无关 rank](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L957)。当前[通用导入](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1819)仅允许 Host RDMA 从 ProviderPool 导入 key，Device 必须有新的 key 落点。
- **A5 迁移。** [providerPeerClient_](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L996) 持有主动端，另有[对控制服务的强转](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L1432)。将[单次和批量拷贝](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L479)、[对端池注册](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L588)接到主动 URMA 实例，保留入向服务和主动迁移的角色差异。删掉旧类型及其强转。
- **URMA 数据面。** 去掉 [UsesProxy](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L38) 和 [CopyWithSwap](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L802) 对旧类的依赖。使用独立部署状态和已有的 [CurrentThreadPendingCount](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L918) 保留失败时的中转内存生命周期。退组时先停止新提交并排空，再释放映射和 MR。
- **RDMA 底层。** 旧专属路径退出后可清理 [RaGetQpAttr、RaTypicalQpModify、RaTypicalSendWr](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.cpp#L76) 的加载、封装、关联类型与测试桩，以及 [rtRDMADBSend](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/under_api/vendor/ascend/ascend_api_impl.cpp#L114) 的专属封装。检查虚函数表兼容性。保留 [RaRdevGetPortStatus 选卡](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L291)，同物理卡端口不可用时仍需回退其他活跃卡。保留融合路径使用的 RaSendWrV2、RaQpConnectAsync 和设备通信端口。
- **配置和观测。** 移除 [MEMFABRIC_PROVIDER_PORT 文档](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/docs/zh/wiki/user_guide/basic_configuration/environment_variables.md#L13)及对应环境变量读取。核对 [20 个旧 RDMA 跟踪项](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/common/hybm_ptracer.h#L343)，有外部编号依赖时保留编号。保留 GM 的[角色剪枝](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L423)和 [TRANS 的角色设置](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/smem_trans/smem_trans_entry.cpp#L625)。

### 5.2 升级与回滚

BM C / Python API、部署参数和上层读写调用保持不变。需核查直接调用 HYBM 且没有 SMEM 的独立部署用户，提供由调用者搬运端点描述的内部接口，避免引入 HYBM 对 SMEM 的反向链接。下线 [MEMFABRIC_PROVIDER_PORT](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/docs/zh/wiki/user_guide/basic_configuration/environment_variables.md#L13)，升级说明交代旧配置处理与设备协议仍需的端口。新握手版本需在首次交换时明确匹配，建议一次升级同组节点，回滚也按组执行。

### 5.3 先核对 GM 的拓扑解析

[HYBM 写入顺序](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/entity/hybm_entity_default.cpp#L525)为 magic、rankId、phyDevId、nic、layerCount。[写入器按字节追加](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/hybm/csrc/mm/hybm_ex_info_transfer.h#L183)。[GM 的 ParseRankLinkMetadata](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L65) 在 rankId 后多读了一个 16 位 role，但 [JOIN 的 role](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L362) 是外层字段。根据源码字段顺序和宽度，用小端样例复算得到以下结果。

| 样例 | HYBM 从偏移 78 写入 | GM 从偏移 80 读取 |
| --- | ---: | ---: |
| HOST_SHM、DEVICE_URMA 两层 | 2 | 4,194,304 |
| DEVICE_RDMA 一层 | 1 | 262,144 |

两例均超过 8 层上限，GM 会把拓扑标为无效并走[宽松判断](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L427)。此外，[CheckIn](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L228) 在首次 ShouldLink 前写入 role，但未调用 UpdateRankLinkInfoLocked。建议用真实 HYBM 导出字节做跨模块往返测试，并统一解析入口。修复时同步覆盖纯 RDMA 同机模式，[GM 当前同机掩码](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L41)仅含 SDMA 和 HOST_SHM，不能让该模式被误剪。以上为静态核对与字节样例，未运行 C++ 用例。

## 6. 实施顺序与验收

每一阶段以完成右栏验证为进入下一阶段的条件。先验证设备实现能覆盖现有场景，再移除旧文件。

| 阶段 | 实施内容 | 通过条件 |
| --- | --- | --- |
| 1. 固化基线 | 记录旧实现的建链、读写、重连和退出行为。用真实导出数据测试 GM 解析。 | 同机纯 RDMA、同机 SHM、跨机 URMA、Proxy 间剪枝和 Provider 间迁移都能正确区分。 |
| 2. 验证 RDMA 复用 | 在 A2 单机用一个 Provider 和一个零容量 Proxy 验证融合建链。覆盖同卡跨进程、两种 rank 顺序、不同 GVA 和 AICPU 开关。 | 双端 QP 就绪，读写内容一致，完成通知有效，端口占用后仍能匹配正确 peer。多卡首选端口不可用时能选其他活跃端口。 |
| 3. 接通 GM | 实现定向控制消息、按代次去重、延迟完成和分 rank 报告。 | 重复、过期、乱序、协议不匹配、单 peer 失败、重入和重选卡均能得到明确结果。未就绪时禁止 IO。 |
| 4. 迁移 URMA | 合并主动与被动端的共用逻辑，迁移 A5 单次及批量 G2G，接入排空。 | 同机 SHM、跨机 URMA、两个 Provider 同时建链和双向迁移通过。两端同时退出、失联、控制连接重建或 HA 切换时无旧 key 复用、无提前解注册。 |
| 5. 删除和回归 | 先移除 15 个旧路径文件，再按职责归属移除 5 个外壳文件。清理依赖、测试、配置和部署说明。 | 复测 memfd、文件回退、Host RDMA、融合部署和 TRANS。每个 Provider 自建控制监听数为 0，稳态读写不新增 Store 请求。 |

### 测试迁移和性能对照

将 provider_rdma_path_test、provider_urma_path_test 中的功能用例迁到共享后端及 Config Store。将旧 socket 编解码测试改成 GM 消息往返及非法载荷测试。将 `rdma_provider_completion_test.cpp` 中仍适用的完成和清理断言迁往融合后端，再下线专属测试。还需调整 [RDMA manager 测试](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1163)、[URMA manager 测试](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5393)、[Entity 的 FakeProvider](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L199) 和 [Compose 工厂测试](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1988)。

同一套设备、网络、协议、消息大小和并发度下对照改造前后数据。记录 Join P50/P99、GM 消息量与 CPU 占用、重连耗时、线程与文件描述符数量、单笔延迟和批量带宽。需要同时校验读回数据和完成顺序。

建议迁移和扩展 `ProviderRdmaPathTest`、`ProviderUrmaPathTest`、`JoinableRanksQpManagerTest`、`SmemBmEntryTest`、`SmemBmProviderCopyTest`、`GroupManagerTest`、`AsyncDispatcherTest` 及两个 DataOp 的 UT。可从下列命令开始，硬件命令取自[仓库 BM benchmark 指南](https://gitcode.com/Ascend/memfabric_hybrid/blob/e217ef3dee7308a3ff6579f1c843070e4f59a33b/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/README.md#L54)。A5 的命令需在两机分别执行并替换 A_IP。

```bash
bash script/run_ut.sh --fast ProviderRdmaPathTest
bash script/run_ut.sh --fast ProviderUrmaPathTest
bash script/run_ut.sh --fast GroupManagerTest
mfcli benchmark bm --deployment-mode standalone --protocol device_rdma --device 0
mfcli benchmark bm --deployment-mode standalone --protocol device_urma --ip "tcp://<A_IP>:12060" --device 0-2
```

### 尚待验证

最先确认同卡多进程 HCCP 能否在实际 A2 环境复用，以及 A5 Provider 间双向迁移在同时退出时能否完成排空。HCOMM 后端的选卡、内存导出和就绪检查需单独验证。目前只有源码核对和字段偏移推算，尚无本方案的 UT、硬件 ST 或性能数据。
