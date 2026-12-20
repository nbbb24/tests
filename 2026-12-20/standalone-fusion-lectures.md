# PR #1949 代码串讲 · 从融合 rank 理解独立部署

**进度**　已讲到第三讲。下一讲从 `RegisterMemoryRegion()` 开始，看一份切片怎样在多张卡上注册。

[第一讲 · 全局架构](#lesson-1)　·　[第二讲 · 初始化与对象创建](#lesson-2)　·　[A5 修复复盘](#a5-fix)　·　[第三讲 · 地址窗口与共享池](#lesson-3)　·　[实施指南](./standalone-fusion-implementation-guide.md)　·　[下载源码对照页](https://github.com/nbbb24/tests/raw/refs/heads/main/2026-12-20/PR1949.html)

前两讲与离线导读对照 [master @ 86e4ccd5](https://gitcode.com/Ascend/memfabric_hybrid/tree/86e4ccd57361c54b5b8848861658b47199ed28c2) 和 [PR #1949 @ c337150b](https://gitcode.com/nbbb24/memfabric_hybrid/tree/c337150b65b5edea7010e58cf500fd82e52a8f3f)。`16060613` 是修复前的 PR 快照。`d3884453` 修复初始化时的角色判断，`c337150b` 只调整配套单测。第三讲按 `c27a073a` 核对。后续每讲在本文追加，并注明所依据的代码版本。

## 怎样用这份讲义

第一次阅读先看每讲的图、问题和讲给同事听的段落。第二次下载 HTML，用浏览器打开，按阅读点对照源码。合上源码后试着回答自测，再展开参考答案。各讲共用下面的例子。

| 顺序 | 主题 | 听完能解释什么 |
| --- | --- | --- |
| 01 | [全局架构](#lesson-1) | 哪些能力可以复用，哪些差异必须保留？ |
| 02 | [初始化与对象创建](#lesson-2) | 谁创建多卡管理器，谁负责创建拷贝对象？ |
| 03 | [内存申请与映射](#lesson-3) | 为什么 Proxy 没有池，也要预留地址空间？ |
| 04 | 内存注册 | 同一份池为什么需要逐卡注册？ |
| 05 | Export | 实体、切片和访问 Key 分别描述什么？ |
| 06 | Join 与 Config Store | GM 如何识别角色并选择需要建链的成员？ |
| 07 | Import 与 Prepare | 没有 Key 的 Proxy 为什么也能参与准备？ |
| 08 | 多卡选卡 | 两端如何独立选中同一对卡？ |
| 09 | Establish | 原生 RDMA、URMA、Host RDMA 怎样建立连接？ |
| 10 | Copy 与 BatchCopy | 归属、可达性和实际执行协议有什么关系？ |
| 11 | 退组与异常处理 | 失败后谁回收资源，谁等待完成？ |
| 12 | 整体复盘 | 如何从一笔请求反查代码以及回归风险？ |

---

<a id="lesson-1"></a>
## 第一讲 · 为什么可以复用融合 rank

**先想一个问题。** 如果计算进程不再贡献池内存，它还能不能向另一台机器的池写入数据？想清楚发起通信需要什么，就能解释为什么 Proxy 要有自己的端点。

### 1.1 固定一个例子

只讨论 BM 的 DRAM 池和设备网络传输。先假设融合部署在每台机器有两个 rank，每个 rank 贡献 100 GiB。把每台机器的 200 GiB 池容量集中到一个 Provider 后，部署可以变成下面这样。卡号是各自机器上的编号。

```text
节点 A                                     节点 B
Provider 0   一份 200 GiB 池               Provider 2   一份 200 GiB 池
             使用 NPU 0、1、2、3                        使用 NPU 0、1、2、3
Proxy 1      本地池 0，使用 NPU 0          Proxy 3      本地池 0，使用 NPU 1

              四个 rank 加入同一个 Config Store 管理的组
```

每张卡都可有自己的设备资源。同一台机器上，Provider 和 Proxy 可以是使用同一张物理卡的两个进程。示例假定四张卡都成功打开。设备数、进程数、内存池数是三个独立的量。

- **Provider 是能提供共享池、可使用多张卡的融合 rank。** 一份 200 GiB 池在四张卡上注册，仍只有 200 GiB。
- **Proxy 是本地池容量为零、可导入其他 rank 内存的融合 rank。** 它仍有业务缓冲、设备和通信身份。零容量只指没有贡献 BM 池。
- Provider 0 和 2 也可能需要互相导入资源，用于受支持的同步迁移。两个 Proxy 之间无需交换池，组管理会过滤这类连接。

### 1.2 跟一笔写入走一遍

假设 Proxy 1 要把数据写到 Provider 2 的池里。

| 时间 | 需要回答的问题 | 谁负责 |
| --- | --- | --- |
| 创建 | 我有多少内存、能用哪些卡？ | BM 解析配置，Entity 创建内存段和传输对象 |
| 导出 | 如何联系我，能访问哪块内存？ | 实体携带端点，切片携带地址、长度和访问所需的传输信息 |
| 入组 | 1 和 2 如何得到彼此信息？ | Config Store 与组管理器 GM 分发对端信息。1 导入 2 的实体和切片，2 也导入 1 的实体 |
| 建链 | 哪一张卡和对方通信？ | Transport 先准备卡对与访问资源，再建立通道 |
| 拷贝 | 目的地址属于谁，当前进程能直接访问吗？ | 内存段判断范围，Entity 组织分组，DataOperator 选择协议，Transport 执行网络读写 |

**换一个目标。** 若 1 写入的是同机池 0，并且允许 SHM、映射有效、整笔访问在切片内，可以按本地路径执行。池的所有者仍是 0。把配置换成纯 RDMA，同机也要走网络。由此可见，地址归属、是否能本地访问和实际协议必须分开判断。

### 1.3 原来在哪里分叉

原版已有 Config Store 和 ADD 回调，Device 独立部署还维护专用控制服务、Proxy 传输类和设备对象。以 Device RDMA 为例，沿这三条线索读旧代码。

| 旧版入口 | 当前去向 | 为什么这样改 |
| --- | --- | --- |
| [InitProviderService](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2023) 选择专用 Provider 服务 | [InitTransManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/entity/hybm_entity_default.cpp#L1629) 配置统一的传输对象 | 让 Entity 无需在注册、导出和释放时分别管理两套对象 |
| [RDMA Proxy 的 ConnectProvider](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L390) | [Compose 处理对端资源](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L425)，[共享配卡规则](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L393)，单卡后端负责连接 | 配卡规则供双方使用，设备建链留在已有后端 |
| [CopyData 中的 URMA Provider 旁路](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1437) | [公共 CopyData](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/entity/hybm_entity_default.cpp#L1109) → [HostComposeDataOp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L185) | 迁移和普通访问共用执行层，BM 继续校验允许的方向 |

上述箭头表示职责转移。部分逻辑直接迁移，部分由已有实现接管。原专用控制协议已经移除，独立部署要按组升级或回滚。

### 1.4 只记住五个对象

| 对象 | 用一句话讲它的职责 |
| --- | --- |
| SmemBmEntry | 从 BM 接口进入，组织创建、回调和调用权限校验 |
| MemEntityDefault | 把内存段、传输对象和拷贝对象组织成一个实例 |
| HybmConnBasedSegment | 管理地址窗口、共享池、导入和映射 |
| ComposeTransportManager | 组织协议后端。Device 多卡端再由 MultiDeviceTransportManager 选择具体卡 |
| HostComposeDataOp | 为一笔操作选择可用的拷贝实现 |

GM 负责控制面。正常稳态写入使用已准备好的路径，业务数据不会经过 Config Store 中转。

### 1.5 讲给同事听

> 融合 rank 已经具备提供内存和访问对端内存的能力。独立部署把池集中到 Provider，Proxy 仍作为一个通信成员加入。我们保留组管理和单卡通信实现，让多卡管理器只在需要时组织多个单卡对象。这样，角色差异主要集中在资源准备，拷贝阶段根据地址和已建链的协议做选择。

<details>
<summary>自测 · 先自己说出答案，再展开</summary>

1. **四张可用卡的 Provider 0 有几个 rank、几个池？** 在单一 Device RDMA 协议例子里，1 个 rank、1 份池、1 个多卡管理器、4 个单卡后端。打开失败的卡不会计入可用卡。
2. **Proxy 1 为何还要导出实体？** Provider 2 要知道怎样联系 1。1 没有池切片，仍有可用的通信端点。
3. **访问池 2 可以复用什么？** 设备初始化、注册、建链、读写和同步已有单卡实现。多卡场景另需逐卡保存注册资源，匹配卡对，按对端选择本地上下文。

</details>

---

<a id="lesson-2"></a>
## 第二讲 · 创建 BM 实例时，哪些对象已经就绪

**阅读目标**　能从一份 `smem_bm_create_option_t` 画出 Provider 与 Proxy 的对象树，并解释为什么此时不能依赖内存段的最终角色。对应离线导读第 01 至 04、25 和 44 个阅读点。

### 2.1 从入口开始

假设 `smem_bm_init` 已完成。[smem_bm_create](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/smem/csrc/smem_bm/smem_bm.cpp#L249) 把本地大小和最大大小设成同值，再转给 [smem_bm_create2](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/smem/csrc/smem_bm/smem_bm.cpp#L547)。本例需要分别表达窗口、实际容量和部署模式，所以直接从后者往下跟。

```text
smem_bm_create2
  └─ smem_bm_create2_inner
      ├─ SmemBmValidateDataOp
      ├─ SmemBmCreateEntry
      ├─ SmemBmBuildHybmOptions
      │   └─ SmemBmFillHybmBaseOptions → SmemBmResolveClusterRole
      └─ SmemBmEntry::Initialize
          ├─ 设置组管理回调
          ├─ hybm_create_entity
          │   └─ MemEntityDefault::Initialize
          │       ├─ InitTagManager → LoadExtendLibrary
          │       ├─ InitSegment
          │       ├─ InitTransManager
          │       └─ InitDataOperator
          ├─ hybm_reserve_mem_space
          ├─ AllocDramMem → 有本地池时分配并导出切片
          └─ hybm_export → 导出实体
```

**先划一条时间线。** [SmemBmEntry::Initialize](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L141) 调用 [hybm_create_entity](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/hybm_big_mem_entry.cpp#L21) 时，[MemEntityDefault::Initialize](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/entity/hybm_entity_default.cpp#L94) 完成对象创建。随后才进入预留内存的步骤。此时还没有通过 JOIN 拿到对端信息，也没有选定远端卡对。

### 2.2 读懂两个容量和两套角色字段

| 配置 | Provider 0 | Proxy 1 | 在 HYBM 中的名称 |
| --- | --- | --- | --- |
| localDRAMSize | 200 GiB | 0 | hostVASpace，实际贡献的本地 DRAM 容量 |
| maxDramSize | 200 GiB | 200 GiB | maxDRAMSize，每个 rank 的窗口跨度 |
| localHBMSize | 0 | 0 | deviceVASpace，本例不提供 HBM |
| deploymentMode | STANDALONE | STANDALONE | deploymentMode |

看 [SmemBmResolveClusterRole](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/smem/csrc/smem_bm/smem_bm.cpp#L295) 和 [SmemBmFillHybmBaseOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/smem/csrc/smem_bm/smem_bm.cpp#L400)。独立部署从本地 DRAM 大小推导 Provider 或 Proxy，角色标志必须一致。融合部署的 HYBM 角色为 DEFAULT。BM 另用 `rankRole_` 表达组管理角色，给 JOIN 使用。不要把它和内存段稍后写入的 `clusterRole_` 混为一谈。

本例有 4 个 rank，每个窗口 200 GiB。窗口 2 从 `BASE + 2 × 200 GiB` 开始，4 个窗口总计 800 GiB，两份池实际只提供 400 GiB。窗口编号可以帮助定位 rank，无法单独证明某个字节可读写。

### 2.3 InitSegment 创建什么

[InitDramSegment](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/entity/hybm_entity_default.cpp#L1589) 把 hostVASpace 传给 size，把 maxDRAMSize 传给 maxSize。Device RDMA 例子里，两个角色都使用 HybmConnBasedSegment。Proxy 的 size 为 0，但它还要管理窗口和导入映射，因此仍需要这个对象。

旧的 [hybm_conn_based_provider.cpp](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L396) 本来就在实现 HybmConnBasedSegment 的成员。现在 [ImportHostProvider](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1055) 回到段文件，通用的 [映射操作](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/common/hybm_host_shm_util.cpp#L230) 归入 HostShmPool。看到旧文件删除时，先找类名和函数名，判断是迁移还是实现被替换。

### 2.4 InitTransManager 是架构分叉点

先看 [master 的 InitTransManager](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2047)。Provider 提前转到 `InitProviderService`，按协议创建 RDMA、URMA 控制服务或 Host RDMA 服务外壳。Proxy 走 Compose，但带有 isProxy 标志，后面再选专属实现。这些对象具有不同的注册、导出、连接和释放入口。

再看 [当前 InitTransManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/entity/hybm_entity_default.cpp#L1629)。对本讲的 Device RDMA 网络路径，三种 rank 都通过 Compose 组织传输。下表列出角色转换成的关键参数，假设只选一种网络协议。

| 当前场景 | standalone | allVisibleDevices | listenOnly | 结果 |
| --- | --- | --- | --- | --- |
| 融合 Device RDMA | false | false | false | 普通单卡 |
| 独立 Device RDMA / URMA Provider | true | true | false | 枚举进程可见卡 |
| 独立 Device RDMA / URMA Proxy | true | false | false | 使用本进程绑定的一张卡 |
| 独立 Host RDMA Provider | true | false | true | 主机端点监听 |
| 独立 Host RDMA Proxy | true | false | false | 主机端点主动连接 |

这里的判断只描述网络路径。纯 SDMA 和 AIV SDMA 分支有自己的初始化条件。

### 2.5 Compose 和 MultiDevice 为什么同时存在

从 [OpenDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L231) 进入 [OpenDeviceTransport](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L123)，再到 [OpenTransport](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L142)。看完这段分支就可以画图。下面仅摘录核心分支。

```cpp
if (options.allVisibleDevices) {
    manager = std::make_shared<MultiDeviceTransportManager>(opTypes);
    return manager->OpenDevice(options);
}
return OpenSingleDevice(options, opTypes, manager, singlePhyId_);
```

Compose 处理“这是哪一种传输协议”。MultiDevice 处理“同一协议有多张可用卡，怎样组织它们”。[MultiDeviceTransportManager::OpenDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L110) 枚举可见卡，为每张卡调用相同的 OpenSingleDevice。打不开的设备可以跳过，没有可用卡则失败。打开成功后保存物理号、逻辑号、设备上下文和单卡管理器，按物理号排序。后续准备阶段才知道应该给哪个对端用哪张卡。

```text
Provider 0 · MemEntityDefault                    Proxy 1 · MemEntityDefault
├─ dramSegment_  200 GiB 本地容量                ├─ dramSegment_  0 本地容量
├─ transportManager_  Compose                   ├─ transportManager_  Compose
│  └─ Device RDMA → MultiDevice                 │  └─ Device RDMA → 单卡管理器
│     ├─ 单卡管理器 0、1                         └─ dataOperator_  HostComposeDataOp
│     └─ 单卡管理器 2、3
└─ dataOperator_  HostComposeDataOp
```

图中的 200 GiB 表示配置目标。刚执行完 Entity 的 Initialize 时，还没有完成实际池的分配与注册。即使只看到一张卡，Device Provider 仍可沿多卡管理器打开一个后端。

### 2.6 InitDataOperator 为什么也必须改

[master 的 InitDataOperator](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2117) 遇到 providerServer_ 会提前返回，后续 URMA 迁移在 CopyData 中走专用服务。[当前实现](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/entity/hybm_entity_default.cpp#L1677) 在本讲的 Host 发起 BM 路径下让 Provider、Proxy 都拥有 HostComposeDataOp。这样 Provider 间迁移也可以进入公共执行层。[CheckProviderCopy](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L490) 仍限制方向、外部流和 flags，创建了拷贝对象不代表放开所有操作。

<a id="a5-fix"></a>
### 2.7 修复复盘 · 为什么创建了内存段，仍读不到 Proxy 角色

**场景**　A5（ASCEND_950）独立部署，Proxy 启用 Device URMA，目标是本机已映射的 Provider。普通本机 SHM 可以跳过设备建链，但这里要保留 URMA 连接。

| 时序 | 此时有什么 | 此时可以读什么 |
| --- | --- | --- |
| ① 构建 HYBM 配置 | BM 已写入角色、容量和协议 | Entity 的 options_ |
| ② InitSegment | 段对象已经存在，内部 [clusterRole_](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/mm/hybm_conn_based_segment.h#L226) 初始值是 DEFAULT | 配置可用，段角色尚未解析 |
| ③ InitDataOperator | 决定 localShmUrmaEnabled_ | 按部署模式、配置角色、设备协议和芯片判断 |
| ④ ReserveMemorySpace | [预留入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L131) → [ValidateOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L51) → [ResolveStandaloneClusterRole](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L114) | 内存段此时才写入自己的 clusterRole_ |
| ⑤ ADD / ESTABLISH | 导入同机池，再判断是否需要连接 | [ConnectTransportRanks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/entity/hybm_entity_default.cpp#L829) 读取已解析的段状态和初始化时的开关 |

[修复前的 16060613](https://gitcode.com/nbbb24/memfabric_hybrid/blob/160606134e3033b9febac952b80215563869abcf/src/hybm/csrc/entity/hybm_entity_default.cpp#L1686-L1691) 在第 ③ 步先取 GetPoolSegment()。这个函数会过滤掉角色仍为 DEFAULT 的段，结果可能为空。于是开关保持关闭。到了第 ⑤ 步，即使已经认出 Proxy，也可能像普通本机 SHM 一样跳过设备连接。

[远端修复 d3884453](https://gitcode.com/nbbb24/memfabric_hybrid/commit/d38844538b11a3cc75bbce87ab3e01782f56e29e) 只改了角色的读取来源。[现在的条件](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/entity/hybm_entity_default.cpp#L1686) 如下。

```cpp
localShmUrmaEnabled_ = options_.deploymentMode == HYBM_DEPLOYMENT_MODE_STANDALONE &&
                       ResolveHostComboRole(options_.clusterRole, options_.hostVASpace) == HYBM_CLUSTER_ROLE_PROXY &&
                       (options_.bmDataOpType & HYBM_DOP_TYPE_DEVICE_URMA) != 0U &&
                       VendorApi::Api()->GetSocName() == AscendSocType::ASCEND_950;
```

[ResolveHostComboRole](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/mm/hybm_mem_common.h#L73) 优先使用已经指定的角色，只有 DEFAULT 才根据本地容量推导。无需提前预留内存，也无需改动 Join。这个开关还会传到 [批量拷贝选项](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/entity/hybm_entity_default.cpp#L1179)。实际是否接管，要再看 [HostComposeDataOp 的调用](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L301) 和 [TryLocalUrmaBatch](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L929) 的返回值。

**如何讲清楚这个修复。** 同一个进程里，配置中的角色在创建 Entity 前就确定了，内存段的角色在稍后的预留阶段才解析。初始化时要读取当时已经有效的那一份。这个修复改变的是初始化判断，最终表现却可能是 Join 时跳过本机连接。

**验证要点**　[角色选择单测](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1881) 与 [本机连接单测](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1603) 分别观察开关与建链。单测若预先把段角色写成 Proxy，就无法复现真实创建顺序。应让段保持 DEFAULT，同时在 Entity 配置中分别给 Provider 和 Proxy 设置正确输入，再观察开关和后续调用。A5 真机还需确认实际建链及加速命中。

**同一个测试怎样证明修复有效？** 旧用例只写段角色，没有为 Provider 填写 Entity 的角色和非零容量。修复后，缺省角色加零容量会被推导为 Proxy。[调整后的测试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c337150b65b5edea7010e58cf500fd82e52a8f3f/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1923) 先填 Entity 配置，在 InitDataOperator 返回后才写入段角色，模拟预留阶段完成后的状态。保留原有两个断言，观察批量参数中的 `localShmSegment` 和 `registeredHostShm`。

| 生产代码 | 单测输入 | 在容器中观察到的结果 |
| --- | --- | --- |
| `16060613` | 修正后的时序 | 只跑该用例，失败。应开启加速的 A5 Proxy 没有把段传给批量操作 |
| `d3884453` | 旧用例提前写段角色 | Entity 73 项通过、1 项失败。Provider 的配置缺失导致判断与预期不符 |
| `d3884453` | `c337150b` 的时序 | Entity 74 项全部通过。合入这次测试调整后，全量 2,904 项通过、13 项跳过、0 项失败 |

复现时使用 Linux aarch64、DEBUG 和 CANN 桩。运行 `MF_UT_BUILD_TYPE=DEBUG bash script/run_ut.sh --fast InitDataOperator_AutomaticallySelectsA5ShmUrmaOnly` 可单独检查角色选择。全量测试额外设置 `MF_HCOM_MAX_SEND_RECV_DATA_CNT=512`。这些结果覆盖软件判断，未测 A5 实际链路或吞吐。

### 2.8 讲给同事听

> 从创建流程看，原来的角色推导可以沿用。最大的变化在 Entity 中。Provider 以前先创建专属服务，再跳过拷贝对象初始化。现在网络路径统一由 Compose 管理，Provider 按需要组合多个单卡对象，Proxy 打开自己的单卡。双方都建立公共拷贝对象。初始化时可以决定本机是否需要 URMA，但要等到导入对端信息后，才能确定具体卡对和连接。

<details>
<summary>自测 · 解释完四个问题，再对照答案</summary>

1. **Proxy 的 hostVASpace 为零，maxDRAMSize 为什么仍有值？** 前者是本地贡献，后者定义每个 rank 的地址窗口，Proxy 要定位其他池。
2. **删掉 InitProviderService 后，Provider 靠什么通信？** Compose 根据协议打开后端，Device Provider 经 MultiDevice 复用单卡后端，Host RDMA Provider 则走 HCOM 监听。
3. **为什么需要两层管理器？** 选传输协议与组织同一协议的多张卡是两个问题。普通单卡无需为多卡维护路由表。
4. **为什么要让 Provider 也创建 DataOperator？** 这样才能让允许的迁移操作走公共拷贝路径，具体权限仍由 BM 入口校验。

进阶题：把 InitDataOperator 里读取的角色从配置换成内存段，会在哪一步出错？请按第 2.7 节的五个时点说明原因。

</details>

---

<a id="lesson-3"></a>
## 第三讲 · Proxy 没有池，为什么也要预留地址空间？

本讲按 [refac @ c27a073a](https://gitcode.com/nbbb24/memfabric_hybrid/commit/c27a073aba62ace9dae209524b3b4f52b2ee469a) 阅读。相对前两讲，`InitTransManager` 中的局部变量 `provider` 改名为 `isProvider`，本讲的内存路径未变。离线导读可直接看阅读点 **05、06**。

**带着两个问题读代码。** Proxy 1 本地贡献为零，怎样表达“我要写 Provider 2 的第 8 GiB 处”？Provider 已经把共享池映射好了，为什么还要调用 `AllocLocalMemory`？

### 3.1 先算地址，再看内存

沿用第二讲的两个节点、四个 rank。只看 Device RDMA 的 DRAM 路径，先关闭 56 位 GVA。设当前进程中这段全局虚拟地址（GVA）的起点是 `B`。[InitDramSegment](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1589) 把两个大小分别传给内存段。

| 字段 | Provider 0、2 | Proxy 1、3 | 作用 |
| --- | ---: | ---: | --- |
| `maxSize` ← `maxDRAMSize` | 200 GiB | 200 GiB | 每个 rank 的窗口跨度 |
| `size` ← `hostVASpace` | 200 GiB | 0 | 本进程贡献的池容量 |

[GetProviderGvaBase](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L191) 只用 rank 和窗口跨度算起点。下图的数字是相对 `B` 的偏移，单位为 GiB。

```text
0                 200               400               600               800
|    rank 0        |    rank 1        |    rank 2        |    rank 3        |
|   Provider       |     Proxy        |   Provider       |     Proxy        |
|   贡献 200       |     贡献 0       |   贡献 200       |     贡献 0       |
```

Proxy 1 要表达的目标 GVA 是 `B + 2 × 200 GiB + 8 GiB = B + 408 GiB`。如果把没有池的 rank 1 从地址布局里删掉，rank 2 就无法再按 `rank × maxSize` 定位。**窗口按 rank 排，池按实际容量建。** 全组的 GVA 跨度为 800 GiB，两份池合计 400 GiB。此时只算出了地址，Proxy 还没有导入任何池，也没有建立设备连接。

### 3.2 顺着调用栈走到第一个分叉

从 [SmemBmEntry::Initialize](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L170) 继续。下面按执行顺序读，缩进表示调用关系。

```text
hybm_reserve_mem_space
└─ MemEntityDefault::ReserveMemorySpace
   ├─ HybmConnBasedSegment::ReserveMemorySpace
   │  ├─ ValidateOptions → ResolveStandaloneClusterRole
   │  ├─ AllocReserveGva → 确定 GVA 范围和本地基址
   │  └─ 仅 Provider 调用 MapProviderShm
   └─ dataOperator_->UpdateGvaSpace

SmemBmEntry::AllocDramMem
├─ Proxy 的 hostVASpace 为 0，直接成功返回
└─ Provider 调用 hybm_alloc_local_memory
   └─ MemEntityDefault::AllocLocalMemory
      ├─ 段的 AllocLocalMemory → 得到 MemSlice
      └─ Transport 的 RegisterMemoryRegion → 第四讲
```

[C 接口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/hybm_big_mem_entry.cpp#L54) 找到 Entity。[Entity 的 DRAM 分支](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L189) 把工作交给内存段，成功后把 GVA 起点、窗口跨度和 rank 数交给 DataOperator。回想第二讲的 A5 问题，[预留入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L131) 此时才通过 [ValidateOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L63) 调用 [ResolveStandaloneClusterRole](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L114) 写入段角色。上一讲的 `InitDataOperator` 发生得更早。

### 3.3 Reserve 返回时，双方手里分别有什么？

先看 [长度计算](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L140)。这里的 `localSize` 是传给地址管理器的本地预留长度，和上表的 `options_.size` 含义不同。

```cpp
uint64_t totalSize = options_.rankCnt * options_.maxSize;
uint64_t localSize = options_.enable56BitsGva ? options_.maxSize : totalSize;
```

| 本例传给 [AllocReserveGva](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_va_manager.cpp#L539) 的值 | 普通模式 | 56 位 GVA 模式 |
| --- | --- | --- |
| `totalSize` | 800 GiB | 800 GiB |
| `localSize` | 800 GiB | 200 GiB |
| 段使用的 `localVirtualBase_` | `B + rankId × maxSize` | 地址管理器返回的 `va[HVM_DVA]` |

普通模式下，[第一次 mmap](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L146) 用 `PROT_NONE` 和 `MAP_NORESERVE` 占住整段虚拟地址，暂不允许读写。56 位模式跳过这次整段 mmap，GVA 与本地基址要分别看。两种模式下，Proxy 都没有因此贡献池内存。

接着看 [计数清零和 Provider 分支](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L167)。Provider 调用 [MapProviderShm](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1282)，按 `options_.size` 映射共享池。[HostShmPool::TryMapMemfd](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L213) 在开关允许时尝试大页 memfd，关闭或失败时走[文件映射](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L194)。底层 [Map](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L230) 使用可读写的共享映射。若建池失败，[失败分支](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L175) 回收预留范围并清理基址。

**在 Reserve 成功返回处暂停。** 这是最有用的一个断点。

| 观察项 | Provider 2 | Proxy 1 |
| --- | --- | --- |
| 普通模式的 `localVirtualBase_` | `B + 400 GiB` | `B + 200 GiB` |
| 本地自有池 | 已映射 200 GiB | 无 |
| `allocatedSize_` | 0 | 0 |
| 自有 DRAM 切片数 | 0 | 0 |

Provider 的 `localShmSize_` 已经是 200 GiB，而 `allocatedSize_` 仍为 0。前者记录映射的池有多大，后者记录已经分给切片多少字节。接下来就能解释为什么还有一次 Alloc。

### 3.4 Alloc 给现有池建立一份切片记录

回到 [SmemBmEntry::AllocDramMem](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L106)。Proxy 在 `hostVASpace == 0` 时返回成功，随后仍会[导出实体](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L205)。如果绕过 BM 直接要求段给 Proxy 分配本地内存，[段会拒绝](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L216)并返回 `BM_NOT_SUPPORTED`。正常跳过和主动请求分配是两种调用。

Provider 按 `hostVASpace` 请求本地内存。顺着 [Entity 调用点](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L249) 进入 [段的 AllocLocalMemory](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L214)，只跟下面三个动作。

1. **检查容量。** Provider 只能持有一份池切片，第二次分配会被拒绝。上限取 `options_.size`，普通融合路径取 `options_.maxSize`。两者共用对齐和剩余容量检查。
2. **关联地址。** [计算 GVA 和本地地址](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L232) 后，Provider 对已经映射的池调用 `AddVaInfo`，登记 GVA、本地地址和长度。普通融合分支走 `MapSlice`。这里没有给 Provider 再建一份池。
3. **生成切片。** [更新计数并保存 MemSlice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L250)。本例 Provider 2 的 `allocatedSize_` 从 0 变成 200 GiB，切片数从 0 变成 1。[MemSlice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_mem_slice.h#L24) 同时保存 `gva_`、`vAddress_` 和 `size_`。普通模式下前两个值在这里可以相同，语义仍然不同。

`AddVaInfo` 让地址管理器知道两个地址的关系。[接下来的 RegisterMemoryRegion](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L256) 把切片的本地地址和长度交给传输层，解决设备如何访问这份内存的问题。**这两次登记的对象不同。** 传输注册失败时，Entity 会请求内存段释放刚才的切片并返回错误。

### 3.5 讲 PR 时，哪些能力原来就有？

| master 86e4ccd5 | 当前实现 | 讲解重点 |
| --- | --- | --- |
| [ReserveMemorySpace](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L121) | [ReserveMemorySpace](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L131) | 原来已经按 rank 划窗口，也已经在预留时给 Provider 建池 |
| [hybm_conn_based_provider.cpp 中的 MapProviderShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L820) | [hybm_conn_based_segment.cpp 中的同名函数](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1282) 和 [HostShmPool](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L194) | 同一个类的成员函数移回段文件，通用的 memfd、文件和映射操作由共享工具承担 |
| [AllocLocalMemory 的 Provider 分支](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L204) | [共用的 AllocLocalMemory](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L214) | 原有的单池限制和 Proxy 禁止分配保留，容量检查、地址计算和切片创建合并 |
| [独立 Device 路径跳过通用注册](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L305) | [调用通用传输注册](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L263) | 这是下一讲的关键变化。设备数量由传输层处理，内存段只交出一份切片 |

可对照两个测试阅读。[窗口测试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L126) 检查起点、总长度和释放，[共享池测试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1237) 在构造好的段上检查映射、导出和资源清理。后者直接设置段角色，不能拿它证明完整初始化的先后顺序。

### 3.6 讲给同事听

> 我们按 rank 划分全局地址，每个 rank 都有固定跨度，所以 Proxy 虽然没有本地池，仍能定位其他 rank 的地址。Provider 在 Reserve 阶段把一份共享池映射到本地。Alloc 再把这份池登记为一份切片，交给传输层注册。原来的独立部署已经有这套窗口和建池机制。这次主要合并了重复的映射、切片创建和注册入口。

<details>
<summary>自测 · 把 Provider 2 缩到 128 GiB，窗口仍为 200 GiB。先自己算，再展开。</summary>

1. **rank 2 和 rank 3 的窗口起点变吗？** 都不变，分别为 `B + 400 GiB`、`B + 600 GiB`。全组 GVA 跨度仍为 800 GiB，两份池合计变成 328 GiB。
2. **Provider 2 的 Reserve 和 Alloc 先后完成后，计数是多少？** Reserve 后 `localShmSize_` 为 128 GiB，`allocatedSize_` 为 0。整池 Alloc 成功后两者都是 128 GiB，切片只有一份。
3. **假设同机 Proxy 3 已映射池 2，允许 SHM。从 `B + 527 GiB` 起写 2 GiB，能走本地 SHM 吗？** 不能。窗口内偏移为 127 GiB，池内只剩 1 GiB。[本地分类条件](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1213) 要求整笔落在有效范围内。无法走本地 SHM 也不能据此认定网络写入会成功。
4. **Provider 2 使用四张卡，切片变为四份吗？** 仍是一份。每卡的设备地址和注册信息留给 Transport 管理。

</details>

---

**下一讲的入口**　从 [RegisterMemoryRegion](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L263) 跟到 [MultiDeviceTransportManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L234)。只传入一份主机地址和长度，四张卡怎样分别注册？如果第二张卡失败，第一张卡的资源由谁撤销？
