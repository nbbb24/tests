# PR #1949 代码串讲 · 从融合 rank 理解独立部署

**进度**　已讲到第三讲。下一讲从 `RegisterMemoryRegion()` 开始，看一份切片怎样在多张卡上注册。

[第一讲 · 全局架构](#lesson-1)　·　[第二讲 · 初始化与对象创建](#lesson-2)　·　[A5 修复复盘](#a5-fix)　·　[第三讲 · 地址窗口与共享池](#lesson-3)　·　[实施指南](./standalone-fusion-implementation-guide.md)　·　[下载源码对照页](https://github.com/nbbb24/tests/raw/refs/heads/main/2026-12-20/PR1949.html)

前三讲与离线导读对照 [master @ 86e4ccd5](https://gitcode.com/Ascend/memfabric_hybrid/tree/86e4ccd57361c54b5b8848861658b47199ed28c2) 和 [PR #1949 @ c27a073a](https://gitcode.com/nbbb24/memfabric_hybrid/tree/c27a073aba62ace9dae209524b3b4f52b2ee469a)。`16060613` 是修复前的 PR 快照。`d3884453` 修复初始化时的角色判断，`c337150b` 只调整配套单测。`c27a073a` 将传输初始化中的 `provider` 改名为 [`isProvider`](#is-provider)。后续每讲在本文追加，并注明所依据的代码版本。

## 怎样用这份讲义

第一次阅读先看每讲的图、问题和讲给同事听的段落。第二次下载 HTML，用浏览器打开，按阅读点对照源码。合上源码后试着回答自测，再展开参考答案。各讲共用下面的例子。代码片段按讲解顺序摘录，非连续片段省略了部分检查与日志。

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

#### 如果从融合部署一步一步改，会发生什么？

先不要记类名。拿张纸，给每个 rank 写两行，第一行写“我拿什么给别人访问”，第二行写“我拿什么去访问别人”。

| 进程 | 对外提供什么 | 自己要保留什么 |
| --- | --- | --- |
| 原来的融合 rank | 本地池切片和通信端点 | 访问其他 rank 的设备、地址信息和连接 |
| Provider 2 | 一份池切片和可用卡对应的通信信息 | 逐卡管理注册资源、连接和完成状态的能力 |
| Proxy 1 | 自己的通信端点，本例没有自有池切片 | 本地业务缓冲、设备、对端池的信息和连接 |

现在做两次改动。

**第一步，把节点 A 上两份 100 GiB 合并给 rank 0。** rank 1 的池容量变成了零。假如顺手把 rank 1 的通信端点也删掉，节点 B 的设备就拿不到建立这条连接所需的对端信息。业务依然从 rank 1 发起，通信身份必须留下。

**第二步，让 rank 0 可以使用四张卡。** 从单卡扩到四张卡时增加了三个设备后端，能在更多卡上为原来的池准备访问资源。你没有创建三个新进程，也没有再拿出三份 200 GiB 内存。讲给同事时，别把“四张卡分别注册”说成“建了四份池”。

如果只能记住一张图，就记下面这张。箭头表示哪个对象管理哪项资源。

```text
Provider 0 · 一个 rank                    Proxy 1 · 一个 rank
├── 一份 200 GiB 的共享池                  ├── 自有池容量为零
└── 四个可用的通信后端                     └── 一个通信后端
    ├── 卡 0 → 注册同一份池
    ├── 卡 1 → 注册同一份池
    ├── 卡 2 → 注册同一份池
    └── 卡 3 → 注册同一份池
```

### 1.2 跟一笔写入走一遍

假设 Proxy 1 要把数据写到 Provider 2 的池里。

| 时间 | 需要回答的问题 | 谁负责 |
| --- | --- | --- |
| 创建 | 我有多少内存、能用哪些卡？ | BM 解析配置，Entity 创建内存段和传输对象 |
| 导出 | 如何联系我，能访问哪块内存？ | 实体携带端点，切片携带地址、长度和访问所需的传输信息 |
| 入组 | 1 和 2 如何得到彼此信息？ | Config Store 与组管理器 GM 分发对端信息。1 导入 2 的实体和切片，2 也导入 1 的实体 |
| 建链 | 哪一张卡和对方通信？ | Transport 先准备卡对与访问资源，再建立通道 |
| 拷贝 | 目的地址属于谁，当前进程能直接访问吗？ | 内存段判断范围，Entity 组织分组，DataOperator 选择协议，Transport 执行网络读写 |

#### 假如你在两端各打一个断点

先停在 [SmemBmEntry::OnAddToWhitelist](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L872)。把耗时统计和失败处理暂时折起来，成功路径里有两行决定了导入顺序。

```cpp
auto importRet = ImportPeerEntities(others);
auto sliceRet = ImportPeerSlices(others);
```

**站在 Proxy 1 这边。** 它拿到 Provider 2 的实体，知道对方有哪些端点。接着导入池切片，才知道要访问的地址、长度和相应的访问信息。假如只有端点，你知道能联系谁，却还无法指出哪段内存属于这份池。

**换到 Provider 2 这边。** 它同样要导入 Proxy 1 的实体。现在再往下执行第二行。假设本轮对端只有 Proxy 1，一个池切片都没带，这里会报错吗？

点开 [ImportPeerSlices](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L927)，先猜结果，再看代码。

```cpp
uint32_t totalSliceCount = 0;
std::for_each(others.begin(), others.end(),
              [&totalSliceCount](const RankFullInfo &info) { totalSliceCount += info.externalInfo.size(); });
if (totalSliceCount == 0) {
    return SMEM_OK;
}
```

总切片数为零就返回成功。这里允许零份切片，前面已经导入的实体仍然有效。如果同一批还有另一个 Provider，就会继续处理那一端真正导出的切片。

```text
Proxy 1  收到 Provider 2 的实体    → 准备对端设备信息
         收到 Provider 2 的切片    → 取得这份池的访问描述

Provider 2 收到 Proxy 1 的实体     → 准备对端设备信息
           没有 Proxy 1 的池切片   → 本轮没有对应的池需要导入
```

之后 [OnEstablishConnection](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L990) 筛出仍然有效的对端，先调用 [MmapWithTrace](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1006)，再进入 [hybm_transport_connect](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1017)。因此“双方都导入了实体”“一侧导入了另一侧的池”“设备连接已经建立”是三个可以分别检查的状态。

#### Join 完成后，Copy 还要知道什么？

沿着 **Proxy 1 → Provider 2** 的写入继续走。在 [CopyData 的地址判断](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1128) 里，观察同一个大小怎样同时用于源和目的地址。

```cpp
ClassifyCopyAddress(ctx, src, conn->GetAddressInfo(src, params.dataSize), options.srcRankId, srcLocal);
ClassifyCopyAddress(ctx, dst, conn->GetAddressInfo(dst, params.dataSize), options.destRankId, dstLocal);
options.hostShmPolicy =
    srcLocal && dstLocal && !conn->IsSameNodeRdmaPath() ? HostShmPolicy::PREFER : HostShmPolicy::EXCLUDE;
```

`srcLocal` 和 `dstLocal` 表示两端的本地可达性。读最后一行时，把条件拆开看。源可本地访问、目的可本地访问，并且当前路径不要求同机 RDMA，三个条件同时满足才把 SHM 策略设为 `PREFER`。最后统一交给 [DataCopy](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1142)。`PREFER` 是给执行层的选择条件，不能凭这个值宣称某种硬件加速已命中。

**换一个目标。** 若 1 写入的是同机池 0，并且允许 SHM、映射有效、整笔访问在切片内，可以按本地路径执行。池的所有者仍是 0。把配置换成纯 RDMA，同机也要走网络。由此可见，地址归属、是否能本地访问和实际协议必须分开判断。

把同一份本地业务缓冲连续写三次。假设同机池 0 映射有效、允许 SHM，三笔都在有效范围内。

| 原始序号 | 目标 | 池归谁 | 准备交给哪一组 |
| --- | --- | --- | --- |
| 0 | 同机池 0 | rank 0 | 本地组 |
| 1 | 跨机池 2 | rank 2 | 网络组 |
| 2 | 同机池 0 | rank 0 | 本地组 |

在 [BatchCopyData](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1185) 里，你会看到先批量分类，再按结果分组。要说清楚原来的第几笔去了哪里，就在白板上写 `本地 [0, 2]`、`网络 [1]`。如果改成同机纯 RDMA，序号 0 和 2 的池归属仍然相同，执行路径却会变。第十讲再看原始索引如何传到执行层。

### 1.3 原来在哪里分叉

原版已有 Config Store 和 ADD 回调，Device 独立部署还维护专用控制服务、Proxy 传输类和设备对象。以 Device RDMA 为例，沿这三条线索读旧代码。

| 旧版入口 | 当前去向 | 为什么这样改 |
| --- | --- | --- |
| [InitProviderService](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2023) 选择专用 Provider 服务 | [InitTransManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1629) 配置统一的传输对象 | 让 Entity 无需在注册、导出和释放时分别管理两套对象 |
| [RDMA Proxy 的 ConnectProvider](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L390) | [Compose 处理对端资源](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L425)，[共享配卡规则](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L393)，单卡后端负责连接 | 配卡规则供双方使用，设备建链留在已有后端 |
| [CopyData 中的 URMA Provider 旁路](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1437) | [公共 CopyData](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1109) → [HostComposeDataOp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L185) | 迁移和普通访问共用执行层，BM 继续校验允许的方向 |

上述箭头表示职责转移。部分逻辑直接迁移，部分由已有实现接管。原专用控制协议已经移除，独立部署要按组升级或回滚。

#### 怎么向别人解释这么多文件的改动？

沿着一份池的生命周期来解释更容易。旧版只要有一个专用 Provider 服务，创建时要把它拉起来，注册时要把池交给它，导出时要描述它，连接时要找到它，退出时还要停止它。移除这套服务，就需要逐一检查这些调用点。

举一个能直接在 diff 里找到的例子。[旧 UnReserveMemorySpace](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L239) 在释放内存段前会停掉 Provider 专用服务。再打开 [当前 UnReserveMemorySpace](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L207)，这里回到释放 HBM 和 DRAM 段。通信资源由 [ReleaseResources](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1836) 组织清理。评审时可以追问“现在由谁保证关闭顺序”，然后沿这两个入口检查。第十一讲会专门跟这条线。

### 1.4 只记住五个对象

| 对象 | 用一句话讲它的职责 |
| --- | --- |
| SmemBmEntry | 从 BM 接口进入，组织创建、回调和调用权限校验 |
| MemEntityDefault | 把内存段、传输对象和拷贝对象组织成一个实例 |
| HybmConnBasedSegment | 管理地址窗口、共享池、导入和映射 |
| ComposeTransportManager | 组织协议后端。Device 多卡端再由 MultiDeviceTransportManager 选择具体卡 |
| HostComposeDataOp | 为一笔操作选择可用的拷贝实现 |

GM 负责控制面。正常稳态写入使用已准备好的路径，业务数据不会经过 Config Store 中转。

如果同事突然问“写入失败了，你先看哪个文件”，可以按出现问题的时点回答。

- **连对端是谁都不知道。** 先看 GM 有没有把这个对端放进 ADD，再看 `ImportPeerEntities` 收到的内容。
- **已经知道对端，但找不到池。** 先确认对端是不是本应提供内存的 rank，再检查导出和 `ImportPeerSlices`。
- **已经能写，走的路径却和预期不同。** 固定一笔请求的起点、长度和协议，先看映射与地址分类，再看执行层选择。先换成一笔能复现的请求，往往比同时跟整批更容易看懂。

### 1.5 讲给同事听

> 融合 rank 已经具备提供内存和访问对端内存的能力。独立部署把池集中到 Provider，Proxy 仍作为一个通信成员加入。我们保留组管理和单卡通信实现，让多卡管理器只在需要时组织多个单卡对象。这样，角色差异主要集中在资源准备，拷贝阶段根据地址和已建链的协议做选择。

**合上源码试讲。** 一个 Provider 管四张卡，要算几个 rank、几份池？Proxy 1 要导出什么？写入池 2 时哪些工作还能交给现有单卡实现？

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

上一讲我们已经知道 Proxy 没有自有池，却必须保留端点。现在把问题往前推一步。**创建 BM 时，哪一行决定这个进程打开一张卡还是四张卡？** 如果你在 `CopyData` 里找这段逻辑，已经走得太远了。我们从创建入口带着这两个进程一起走。

### 2.1 从入口开始

假设 `smem_bm_init` 已完成。[smem_bm_create](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm.cpp#L249) 把本地大小和最大大小设成同值，再转给 [smem_bm_create2](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm.cpp#L547)。本例需要分别表达窗口、实际容量和部署模式，所以直接从后者往下跟。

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

**先划一条时间线。** [SmemBmEntry::Initialize](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L141) 调用 [hybm_create_entity](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/hybm_big_mem_entry.cpp#L21) 时，[MemEntityDefault::Initialize](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L94) 完成对象创建。随后才进入预留内存的步骤。此时还没有通过 JOIN 拿到对端信息，也没有选定远端卡对。

#### 断点打在哪里最容易看懂？

打开 [MemEntityDefault::Initialize](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L102)，这里会先保存配置，再依次初始化几个对象。

```cpp
options_ = *options;
BM_ASSERT_LOG_AND_RETURN(InitTagManager() == BM_OK, "Failed to init tag manager.", BM_ERROR);
BM_ASSERT_LOG_AND_RETURN(LoadExtendLibrary() == BM_OK, "Failed to load extend library.", BM_ERROR);
BM_ASSERT_LOG_AND_RETURN(InitSegment() == BM_OK, "Failed to init segment.", BM_ERROR);
BM_ASSERT_LOG_AND_RETURN(InitTransManager() == BM_OK, "Failed to init trans manager.", BM_ERROR);
BM_ASSERT_LOG_AND_RETURN(InitDataOperator() == BM_OK, "Failed to init data operator.", BM_ERROR);

initialized_ = true;
```

先把每一行宏里真正调用的函数圈出来。假设都成功，`InitSegment` 让 Entity 有了管理内存的对象，`InitTransManager` 打开设备，`InitDataOperator` 创建拷贝执行对象。到 `initialized_ = true` 时，Entity 自身已经创建成功，外层 `SmemBmEntry::Initialize` 仍有一半工作没做。

| 暂停位置 | 此刻已经知道什么 | 此刻还不知道什么 |
| --- | --- | --- |
| 保存 `options_` 后 | 自己的 rank、配置角色和容量 | 实际可用的设备列表 |
| `InitSegment` 后 | 应使用哪类段对象 | 共享池的映射地址 |
| `InitTransManager` 后 | 本地成功打开了哪些设备 | 某个尚未加入的对端会选哪张卡 |
| `InitDataOperator` 后 | 本地已有拷贝对象，A5 开关已判断 | 哪个远端切片可访问、哪条连接已建立 |

这也是为什么两个类里都能找到 `Initialize`。看日志时，先看成功的是哪一个类，再判断这一步已经完成到哪里。

### 2.2 读懂两个容量和两套角色字段

| 配置 | Provider 0 | Proxy 1 | 在 HYBM 中的名称 |
| --- | --- | --- | --- |
| localDRAMSize | 200 GiB | 0 | hostVASpace，实际贡献的本地 DRAM 容量 |
| maxDramSize | 200 GiB | 200 GiB | maxDRAMSize，每个 rank 的窗口跨度 |
| localHBMSize | 0 | 0 | deviceVASpace，本例不提供 HBM |
| deploymentMode | STANDALONE | STANDALONE | deploymentMode |

看 [SmemBmResolveClusterRole](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm.cpp#L295) 和 [SmemBmFillHybmBaseOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm.cpp#L400)。独立部署从本地 DRAM 大小推导 Provider 或 Proxy，角色标志必须一致。融合部署的 HYBM 角色为 DEFAULT。BM 另用 `rankRole_` 表达组管理角色，给 JOIN 使用。不要把它和内存段稍后写入的 `clusterRole_` 混为一谈。

#### 亲手把两个进程的参数代进去

先看 [BM 的角色推导](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm.cpp#L295)。

```cpp
role = HYBM_CLUSTER_ROLE_DEFAULT;
if (isStandalone) {
    role = option.localDRAMSize > 0U ? HYBM_CLUSTER_ROLE_PROVIDER : HYBM_CLUSTER_ROLE_PROXY;
}
```

再看 [BM 向 HYBM 传递的配置](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm.cpp#L416)。

```cpp
options.rankCount = manager.GetWorldSize();
options.rankId = manager.GetRankId();
options.devId = manager.GetDeviceId();
options.maxHBMSize = option->maxHbmSize;
options.maxDRAMSize = option->maxDramSize;
options.deviceVASpace = option->localHBMSize;
options.hostVASpace = option->localDRAMSize;
auto ret = SmemBmResolveClusterRole(*option, isStandalone, options.clusterRole);
```

1. Provider 0 进入独立部署分支，`localDRAMSize = 200 GiB`，得到 `PROVIDER`，`hostVASpace` 也得到 200 GiB。
2. Proxy 1 同样进独立部署分支，`localDRAMSize = 0`，得到 `PROXY`，`hostVASpace` 得到 0。它的 `maxDRAMSize` 仍从 `maxDramSize` 取得 200 GiB。
3. 如果你把镜头切回融合部署，`isStandalone` 为假，角色保留 `DEFAULT`。由此可见，单看本地容量无法判断部署模式。

如果调用者又把 Proxy 1 显式标成 Provider，会怎样？[角色标志检查](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm.cpp#L308) 要求标志与推导结果一致。这样的矛盾输入在创建入口返回错误，后面的对象不用各自裁决该信哪个值。

本例有 4 个 rank，每个窗口 200 GiB。窗口 2 从 `BASE + 2 × 200 GiB` 开始，4 个窗口总计 800 GiB，两份池实际只提供 400 GiB。窗口编号可以帮助定位 rank，无法单独证明某个字节可读写。

### 2.3 InitSegment 创建什么

[InitDramSegment](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1589) 把 hostVASpace 传给 size，把 maxDRAMSize 传给 maxSize。Device RDMA 例子里，两个角色都使用 HybmConnBasedSegment。Proxy 的 size 为 0，但它还要管理窗口和导入映射，因此仍需要这个对象。

旧的 [hybm_conn_based_provider.cpp](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L396) 本来就在实现 HybmConnBasedSegment 的成员。现在 [ImportHostProvider](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1055) 回到段文件，通用的 [映射操作](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L230) 归入 HostShmPool。看到旧文件删除时，先找类名和函数名，判断是迁移还是实现被替换。

看一眼 [决定是否跳过 DRAM 段的判断](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1591)。下面两段分别是它的入口条件和配置赋值。

```cpp
if (options_.maxDRAMSize == 0) {
    BM_LOG_INFO("Dram rank space is zero.");
    return BM_OK;
}
```

```cpp
MemSegmentOptions segmentOptions;
segmentOptions.size = options_.hostVASpace;
segmentOptions.maxSize = options_.maxDRAMSize;
```

把 Proxy 1 的值带进去。第一行比较的是 `maxDRAMSize`，本例为 200 GiB，所以不会提前返回。接下来 `segmentOptions.size` 为 0，`segmentOptions.maxSize` 为 200 GiB。**这就是一个“有内存段对象、没有自有池”的具体例子。** 第三讲会继续往下看这个对象在零容量时还做了哪些事。

<a id="is-provider"></a>

### 2.4 InitTransManager 是架构分叉点

先看 [master 的 InitTransManager](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2047)。Provider 提前转到 `InitProviderService`，按协议创建 RDMA、URMA 控制服务或 Host RDMA 服务外壳。Proxy 走 Compose，但带有 isProxy 标志，后面再选专属实现。这些对象具有不同的注册、导出、连接和释放入口。

再看 [当前 InitTransManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1629)。对本讲的 Device RDMA 网络路径，三种 rank 都通过 Compose 组织传输。下表列出角色转换成的关键参数，假设只选一种网络协议。

| 当前场景 | standalone | allVisibleDevices | listenOnly | 结果 |
| --- | --- | --- | --- | --- |
| 融合 Device RDMA | false | false | false | 普通单卡 |
| 独立 Device RDMA / URMA Provider | true | true | false | 枚举进程可见卡 |
| 独立 Device RDMA / URMA Proxy | true | false | false | 使用本进程绑定的一张卡 |
| 独立 Host RDMA Provider | true | false | true | 主机端点监听 |
| 独立 Host RDMA Proxy | true | false | false | 主机端点主动连接 |

#### 从一个提前返回，看懂这次重构

先看 [master 的提前返回](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2064)。

```cpp
if (ResolveHostComboRole(options_.clusterRole, options_.hostVASpace) == HYBM_CLUSTER_ROLE_PROVIDER) {
    return InitProviderService(transportOptions);
}
```

这句 `return` 挡住了后面的普通创建流程。把 Provider 0 代进去，Entity 转向专用服务。把 Proxy 1 代进去，程序继续到 [Compose 和 isProxy](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2068)。所以旧版即使两边都使用 RDMA，入口也已经分开。

再看 [当前 InitTransManager 中的传输配置](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1656)。

```cpp
options.standalone = options_.deploymentMode == HYBM_DEPLOYMENT_MODE_STANDALONE;
const bool isProvider = options.standalone && ResolveHostComboRole(options_.clusterRole, options_.hostVASpace) ==
                                                  HYBM_CLUSTER_ROLE_PROVIDER;
options.listenOnly = isProvider && (options.protocol & HYBM_DOP_TYPE_HOST_RDMA) != 0U;
if (options.standalone && (options.protocol & HYBM_DOP_TYPE_DEVICE_TRANSPORT_MASK) != 0U) {
    options.deviceId = options_.devId;
    options.allVisibleDevices = isProvider;
}
```

[第 1657 行](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1657) 的局部变量在 [c27a073a](https://gitcode.com/nbbb24/memfabric_hybrid/commit/c27a073aba62ace9dae209524b3b4f52b2ee469a) 中由 `provider` 改名为 `isProvider`。它是一个布尔值，判断条件、`listenOnly` 和 `allVisibleDevices` 的取值规则均未改变。我们用上表的配置逐行走一次。

- **Provider 0，Device RDMA。** `standalone` 为真，解析为 Provider。Host RDMA 条件为假，`listenOnly` 为假。设备传输掩码命中，`allVisibleDevices` 为真。下面的 OpenDevice 可以枚举可见卡。
- **Proxy 1，Device RDMA。** 前一个进程走过的设备传输分支仍然会执行，`deviceId` 仍然会填。角色判断为假，`allVisibleDevices` 为假，后端只打开指定设备。
- **把 Provider 0 的协议换成 Host RDMA。** 这次 `listenOnly` 为真，单独选择 Host RDMA 时不走 Device 多卡分支。要求监听和要求枚举设备由两个不同的条件决定。

现在回头看那句 `return InitProviderService(...)`。过去角色直接决定 Entity 接下来调用哪套服务，现在它主要决定传给通用传输入口的选项。这就是这段 diff 最值得讲的地方。

这里的判断只描述网络路径。纯 SDMA 和 AIV SDMA 分支有自己的初始化条件。

### 2.5 Compose 和 MultiDevice 为什么同时存在

从 [OpenDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L231) 进入 [OpenDeviceTransport](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L123)，再到 [OpenTransport](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L142)。看完这段分支就可以画图。下面仅摘录核心分支。

```cpp
if (options.allVisibleDevices) {
    manager = std::make_shared<MultiDeviceTransportManager>(opTypes);
    return manager->OpenDevice(options);
}
return OpenSingleDevice(options, opTypes, manager, singlePhyId_);
```

Compose 处理“这是哪一种传输协议”。MultiDevice 处理“同一协议有多张可用卡，怎样组织它们”。[MultiDeviceTransportManager::OpenDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L110) 枚举可见卡，为每张卡调用相同的 OpenSingleDevice。打不开的设备可以跳过，没有可用卡则失败。打开成功后保存物理号、逻辑号、设备上下文和单卡管理器，按物理号排序。后续准备阶段才知道应该给哪个对端用哪张卡。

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

#### 四张卡里有一张打不开，怎么办？

先停在 [MultiDevice 的循环](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L121)。

```cpp
auto single = options;
single.allVisibleDevices = false;
for (uint32_t id = 0; id < count; ++id) {
    single.deviceId = id;
    TransManagerPtr manager;
    uint32_t phy;
    auto ret = OpenSingleDevice(single, protocol_, manager, phy);
    if (ret != BM_OK) {
        BM_LOG_WARN("skip unavailable transport device=" << id << " ret=" << ret);
        continue;
    }
```

`single` 来自同一份选项，随后关闭 `allVisibleDevices`，每次循环只给 `single.deviceId` 换一个值。这样四次尝试共用同一个 `OpenSingleDevice`。假设编号 2 在这一步失败，循环可以继续尝试 3。假设 0、1、3 都成功且上下文和逻辑设备号有效，最终会保存三个后端，Provider 仍然只有一个 rank。

再往下看 [上下文与逻辑设备号检查](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L138) 和 [空列表检查](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L146)。设备打开后取不到必要的上下文会返回错误，所有卡都打不开也会失败。不能把循环中这一处 `continue` 理解为任何错误都会自动跳过，更不能从这里推出运行时掉卡后会自动重放请求。

### 2.6 InitDataOperator 为什么也必须改

[master 的 InitDataOperator](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2117) 遇到 providerServer_ 会提前返回，后续 URMA 迁移在 CopyData 中走专用服务。[当前实现](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1677) 在本讲的 Host 发起 BM 路径下让 Provider、Proxy 都拥有 HostComposeDataOp。这样 Provider 间迁移也可以进入公共执行层。[CheckProviderCopy](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L490) 仍限制方向、外部流和 flags，创建了拷贝对象不代表放开所有操作。

把旧版提前返回的几行单独拿出来看。

```cpp
if (providerServer_ != nullptr) {
    BM_LOG_INFO("provider does not create a data operator.");
    return BM_OK;
}
```

旧版 Provider 拥有自己的服务，普通拷贝对象可以被跳过。现在如果只删除了服务，却还让 Provider 在这里提前返回，会怎样？沿着 [CopyData 的空指针判断](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1137) 往下读，普通路径需要 `dataOperator_`，缺少它就无法执行。把这两处串起来，你就能解释为什么传输重构同时影响了拷贝对象的初始化。

<a id="a5-fix"></a>

### 2.7 修复复盘 · 为什么创建了内存段，仍读不到 Proxy 角色

**场景**　A5（ASCEND_950）独立部署，Proxy 启用 Device URMA，目标是本机已映射的 Provider。普通本机 SHM 可以跳过设备建链，但这里要保留 URMA 连接。

| 时序 | 此时有什么 | 此时可以读什么 |
| --- | --- | --- |
| ① 构建 HYBM 配置 | BM 已写入角色、容量和协议 | Entity 的 options_ |
| ② InitSegment | 段对象已经存在，内部 [clusterRole_](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L226) 初始值是 DEFAULT | 配置可用，段角色尚未解析 |
| ③ InitDataOperator | 决定 localShmUrmaEnabled_ | 按部署模式、配置角色、设备协议和芯片判断 |
| ④ ReserveMemorySpace | [预留入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L131) → [ValidateOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L51) → [ResolveStandaloneClusterRole](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L114) | 内存段此时才写入自己的 clusterRole_ |
| ⑤ ADD / ESTABLISH | 导入同机池，再判断是否需要连接 | [ConnectTransportRanks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L829) 读取已解析的段状态和初始化时的开关 |

[修复前的 16060613](https://gitcode.com/nbbb24/memfabric_hybrid/blob/160606134e3033b9febac952b80215563869abcf/src/hybm/csrc/entity/hybm_entity_default.cpp#L1686-L1691) 在第 ③ 步先取 GetPoolSegment()。这个函数会过滤掉角色仍为 DEFAULT 的段，结果可能为空。于是开关保持关闭。到了第 ⑤ 步，即使已经认出 Proxy，也可能像普通本机 SHM 一样跳过设备连接。

[远端修复 d3884453](https://gitcode.com/nbbb24/memfabric_hybrid/commit/d38844538b11a3cc75bbce87ab3e01782f56e29e) 只改了角色的读取来源。[现在的条件](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1686) 如下。

```cpp
localShmUrmaEnabled_ = options_.deploymentMode == HYBM_DEPLOYMENT_MODE_STANDALONE &&
                       ResolveHostComboRole(options_.clusterRole, options_.hostVASpace) == HYBM_CLUSTER_ROLE_PROXY &&
                       (options_.bmDataOpType & HYBM_DOP_TYPE_DEVICE_URMA) != 0U &&
                       VendorApi::Api()->GetSocName() == AscendSocType::ASCEND_950;
```

[ResolveHostComboRole](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_mem_common.h#L73) 优先使用已经指定的角色，只有 DEFAULT 才根据本地容量推导。无需提前预留内存，也无需改动 Join。这个开关还会传到 [批量拷贝选项](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1179)。实际是否接管，要再看 [HostComposeDataOp 的调用](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L301) 和 [TryLocalUrmaBatch](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L929) 的返回值。

**如何讲清楚这个修复。** 同一个进程里，配置中的角色在创建 Entity 前就确定了，内存段的角色在稍后的预留阶段才解析。初始化时要读取当时已经有效的那一份。这个修复改变的是初始化判断，最终表现却可能是 Join 时跳过本机连接。

**验证要点**　[角色选择单测](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1881) 与 [本机连接单测](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1603) 分别观察开关与建链。单测若预先把段角色写成 Proxy，就无法复现真实创建顺序。应让段保持 DEFAULT，同时在 Entity 配置中分别给 Provider 和 Proxy 设置正确输入，再观察开关和后续调用。A5 真机还需确认实际建链及加速命中。

**同一个测试怎样证明修复有效？** 旧用例只写段角色，没有为 Provider 填写 Entity 的角色和非零容量。修复后，缺省角色加零容量会被推导为 Proxy。[调整后的测试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1923) 先填 Entity 配置，在 InitDataOperator 返回后才写入段角色，模拟预留阶段完成后的状态。保留原有两个断言，观察批量参数中的 `localShmSegment` 和 `registeredHostShm`。

| 生产代码 | 单测输入 | 在容器中观察到的结果 |
| --- | --- | --- |
| `16060613` | 修正后的时序 | 只跑该用例，失败。应开启加速的 A5 Proxy 没有把段传给批量操作 |
| `d3884453` | 旧用例提前写段角色 | Entity 73 项通过、1 项失败。Provider 的配置缺失导致判断与预期不符 |
| `d3884453` | `c337150b` 的时序 | Entity 74 项全部通过。合入这次测试调整后，全量 2,904 项通过、13 项跳过、0 项失败 |

复现时使用 Linux aarch64、DEBUG 和 CANN 桩。运行 `MF_UT_BUILD_TYPE=DEBUG bash script/run_ut.sh --fast InitDataOperator_AutomaticallySelectsA5ShmUrmaOnly` 可单独检查角色选择。全量测试额外设置 `MF_HCOM_MAX_SEND_RECV_DATA_CNT=512`。这些结果覆盖软件判断，未测 A5 实际链路或吞吐。

#### 自己复盘一遍这个 bug

把断点打在 [开关赋值处](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1686)，分别运行一组 A5 Proxy 和一组 A5 Provider。都选择独立部署与 Device URMA。

| 看哪个值 | Proxy | Provider |
| --- | --- | --- |
| `options_.clusterRole` | PROXY | PROVIDER |
| `options_.hostVASpace` | 0 | 非零 |
| 此刻内存段的 `clusterRole_` | DEFAULT | DEFAULT |
| 预期的 `localShmUrmaEnabled_` | true | false |

如果只盯着第三行，你能区分这两个进程吗？这就是复现错误的关键。接着在 [回归测试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1923) 观察先后顺序。

```cpp
entity.options_.clusterRole = testCase.role;
entity.options_.hostVASpace = testCase.role == HYBM_CLUSTER_ROLE_PROVIDER ? TEST_PAGE_SIZE : 0U;
auto segment = std::make_shared<ock::mf::HybmConnBasedSegment>(ock::mf::MemSegmentOptions{}, 0);
entity.dramSegment_ = segment;
ASSERT_EQ(entity.InitTagManager(), BM_OK);
ASSERT_EQ(entity.InitDataOperator(), BM_OK);
segment->clusterRole_ = testCase.role;
```

测试在 `InitDataOperator()` 之后才写段角色。回到真实调用栈，下一讲的 `ReserveMemorySpace()` 才负责把这件事做完。这里模拟的是这个时间差。

### 2.8 讲给同事听

> 从创建流程看，原来的角色推导可以沿用。最大的变化在 Entity 中。Provider 以前先创建专属服务，再跳过拷贝对象初始化。现在网络路径统一由 Compose 管理，Provider 按需要组合多个单卡对象，Proxy 打开自己的单卡。双方都建立公共拷贝对象。初始化时可以决定本机是否需要 URMA，但要等到导入对端信息后，才能确定具体卡对和连接。

**合上源码试讲。** 为什么 Proxy 的窗口仍有大小？谁取代了专用服务的职责？Compose 和 MultiDevice 分别选什么？Provider 为什么也需要 DataOperator？最后用 A5 的例子解释一次初始化顺序。

<details>
<summary>自测 · 解释完五个问题，再对照答案</summary>

1. **Proxy 的 hostVASpace 为零，maxDRAMSize 为什么仍有值？** 前者是本地贡献，后者定义每个 rank 的地址窗口，Proxy 要定位其他池。
2. **删掉 InitProviderService 后，Provider 靠什么通信？** Compose 根据协议打开后端，Device Provider 经 MultiDevice 复用单卡后端，Host RDMA Provider 则走 HCOM 监听。
3. **为什么需要两层管理器？** 选传输协议与组织同一协议的多张卡是两个问题。普通单卡无需为多卡维护路由表。
4. **为什么要让 Provider 也创建 DataOperator？** 这样才能让允许的迁移操作走公共拷贝路径，具体权限仍由 BM 入口校验。

**进阶题参考答案。** 若初始化时读取段角色，第 ③ 步还拿不到已解析的 Proxy 角色，开关可能错误地关闭。第 ④ 步虽然解析了角色，第 ⑤ 步建链时读取的仍是先前的开关，因此可能跳过同机 URMA 连接。

</details>

---

<a id="lesson-3"></a>

## 第三讲 · 内存预留、共享池映射与切片分配

上一讲，我们走完了 `MemEntityDefault::Initialize()`。先把调试器停在它刚刚返回的位置。以 Device RDMA 为例，Provider 和 Proxy 手里都已经有三个对象。

```text
MemEntityDefault
├── dramSegment_         管内存
├── transportManager_    管通信
└── dataOperator_        执行拷贝
```

试着回答一句话。现在能不能把 Provider 2 的 200 GiB 池交给别人访问？

还不能。我们创建了管理这份内存的对象，**共享池还没有建立**。今天就从这一刻开始，一直跟到 Entity 把切片交给传输层。

本讲按 [refac @ c27a073a](https://gitcode.com/nbbb24/memfabric_hybrid/commit/c27a073aba62ace9dae209524b3b4f52b2ee469a) 阅读。第二讲的 `InitTransManager` 使用了[改名后的 `isProvider`](#is-provider)。下面 `AllocLocalMemory` 中的局部变量仍叫 `provider`。离线导读可直接看阅读点 **05、06**。

[先算地址](#l3-window) · [跟调用栈](#l3-reserve) · [看两次 mmap](#l3-map) · [理解 Alloc](#l3-alloc) · [对照 master](#l3-diff) · [合上代码自测](#l3-test)

### 3.1 先想清楚一个问题

还是前两讲的例子。两台机器，每台机器有一个 Provider 和一个 Proxy。两台机器各有四张可用的卡。

```text
节点 A                              节点 B
Provider 0 · 200 GiB · 四张卡       Provider 2 · 200 GiB · 四张卡
Proxy 1    ·   0 GiB · 一张卡       Proxy 3    ·   0 GiB · 一张卡
```

**Proxy 1 本地一字节的池内存都不贡献，为什么它还要执行 `ReserveMemorySpace()`？**

先别急着看 mmap。假设现在你就是 Proxy 1，业务希望你往 Provider 2 的池里写数据，起点在池内偏移 8 GiB 的位置。你需要知道两件事。

1. 在整个组的地址布局里，这笔写入的目的地址是多少？
2. 拿到这个地址后，你的进程能通过什么路径写过去？

今天先解决第一件事。第二件事还要等后面的导入、映射和建链。

<a id="l3-window"></a>

### 3.2 先把四个 rank 的地址空间画出来

还记得第二讲里两个长得很像的大小吗？沿着 [InitDramSegment](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1589) 看它们怎样传给内存段。

```cpp
segmentOptions.size = options_.hostVASpace;
segmentOptions.maxSize = options_.maxDRAMSize;
```

| Entity 配置 | 段的配置 | Provider 0 | Proxy 1 | Provider 2 | Proxy 3 |
| --- | --- | ---: | ---: | ---: | ---: |
| `maxDRAMSize` | `maxSize` | 200 GiB | 200 GiB | 200 GiB | 200 GiB |
| `hostVASpace` | `size` | 200 GiB | 0 | 200 GiB | 0 |

`maxSize` 决定从一个 rank 的窗口起点走到下一个起点要跨多少字节。`size` 决定本进程往自己的窗口里放多大的池。只要把这两个量分开，Proxy 为什么还能拥有窗口就很容易理解了。

本讲先关闭 56 位 GVA。把当前进程里这段全局虚拟地址的起点记作 `B`，也就是图中的 BASE。右侧的容量表示每个 rank 最终准备贡献多少内存。

```text
BASE
  ├── +  0 GiB  ┌─────────────────────┐
  │             │ rank 0 · Provider   │  贡献 200 GiB
  ├── +200 GiB  ├─────────────────────┤
  │             │ rank 1 · Proxy      │  贡献   0 GiB
  ├── +400 GiB  ├─────────────────────┤
  │             │ rank 2 · Provider   │  贡献 200 GiB
  ├── +600 GiB  ├─────────────────────┤
  │             │ rank 3 · Proxy      │  贡献   0 GiB
  └── +800 GiB  └─────────────────────┘
```

把图先遮住，自己算一次。Provider 2 前面有两个窗口，每个跨度 200 GiB，所以它从 `B + 400 GiB` 开始。再加上业务要访问的池内偏移，就得到了这笔写入的目标 GVA。

```text
窗口起点 = B + rankId × maxSize
目标地址 = B + 2 × 200 GiB + 8 GiB
         = B + 408 GiB
```

对照 [GetProviderGvaBase](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L191) 的实际实现。

```cpp
uint64_t GetProviderGvaBase(uint32_t providerRank) const noexcept
{
    return reinterpret_cast<uint64_t>(globalVirtualAddress_) + options_.maxSize * providerRank;
}
```

注意它只需要 `providerRank`、`maxSize` 和全局基址。它既不用查前面有几个 Provider，也不用把前面每个池的实际长度累加起来。即使 rank 1 没有贡献内存，rank 2 仍排在第三个窗口。

**全局地址跨度为 800 GiB，两个池的总容量为 400 GiB。** Proxy 1 也能算出 `B + 408 GiB`。假如现在就把它当作本进程可写的指针，依据还不够。下面我们会亲眼看到第一次 mmap 给出的访问权限。

### 3.3 正式进入代码，先认准中间两次调用

打开 [SmemBmEntry::Initialize](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L162)。沿当前只用 DRAM 的成功路径，先摘出四行，暂时略去中间的错误处理。

```cpp
entity = hybm_create_entity(entityId, &options, flags);
ret = hybm_reserve_mem_space(entity, flags);
ret = AllocDramMem(entity, options, flags);
ret = hybm_export(entity, nullptr, HYBM_FLAG_EXPORT_ENTITY, &entityInfo_);
```

| 调用 | 返回时多了什么 | 对应讲次 |
| --- | --- | --- |
| `hybm_create_entity` | 管理内存、通信和拷贝的对象 | 第二讲 |
| `hybm_reserve_mem_space` | 地址窗口。Provider 还建好了本地共享池 | 本讲前半段 |
| `AllocDramMem` | 有本地容量时，创建、注册并导出 DRAM 切片 | 本讲后半段至第五讲 |
| `hybm_export(..., nullptr, HYBM_FLAG_EXPORT_ENTITY, ...)` | 实体描述，Proxy 也需要 | 第五讲 |

这里容易漏掉一个细节。最后一行的 `nullptr` 对应实体导出。Provider 的 DRAM 切片已经在 [AllocDramMem 内部](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L131) 单独导出。请先把这个区别记住。

```text
SmemBmEntry::Initialize
├── hybm_create_entity                           上一讲停在这里
├── hybm_reserve_mem_space
│   └── MemEntityDefault::ReserveMemorySpace
│       ├── HybmConnBasedSegment::ReserveMemorySpace
│       │   ├── ValidateOptions → ResolveStandaloneClusterRole
│       │   ├── AllocReserveGva
│       │   └── MapProviderShm                   仅 Provider
│       └── dataOperator_->UpdateGvaSpace
├── AllocDramMem
│   ├── hostVASpace == 0 → 返回成功              Proxy 在这里结束本次调用
│   ├── hybm_alloc_local_memory
│   │   └── MemEntityDefault::AllocLocalMemory
│   │       ├── 段的 AllocLocalMemory             本讲跟到这里
│   │       └── RegisterMemoryRegion             第四讲
│   └── hybm_export(切片)                        第五讲
└── hybm_export(实体)                            第五讲
```

<a id="l3-reserve"></a>

### 3.4 第一步，ReserveMemorySpace 怎样预留地址？

从 [hybm_reserve_mem_space](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/hybm_big_mem_entry.cpp#L54) 进来，C 接口找到 Entity 后调用 `entity->ReserveMemorySpace()`。看 [Entity 的 DRAM 分支](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L189)，其中最值得跟进的一行是下面这句。

```cpp
auto ret = dramSegment_->ReserveMemorySpace(&dramGva_);
```

传入的是 `&dramGva_`。这说明 Entity 在等内存段把一个地址写回来。猜一猜，这个地址会是 Provider 2 自己的窗口起点，还是四个窗口的总起点？先带着这个问题看下去。

#### 3.4.1 先确定段角色，接上上一讲的 A5 修复

[内存段的预留入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L131) 先执行 [ValidateOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L51)，它在[这一行](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L63)调用 [ResolveStandaloneClusterRole](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L114)。这时才执行下面的赋值。

```cpp
clusterRole_ = standalone ? ResolveHostComboRole(options_.clusterRole, options_.size) : HYBM_CLUSTER_ROLE_DEFAULT;
```

```text
创建 Entity
  ↓
InitSegment             段对象已存在，段角色初始为 DEFAULT
  ↓
InitDataOperator        此时要决定 A5 本机 URMA 开关，读取 Entity 配置
  ↓
ReserveMemorySpace
  ↓
ValidateOptions
  ↓
解析段角色              到这里才写入本讲使用的 clusterRole_
```

回头看[第二讲的 A5 修复](#a5-fix)，就知道为什么不能把后面才准备好的段角色拿给前面的初始化使用。相同的角色信息存在两处，关键要看**在这行代码执行时，哪一处已经有效**。

#### 3.4.2 三个大小，到底各管什么？

接着看 [长度计算与地址预留](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L140)。

```cpp
uint64_t totalSize = options_.rankCnt * options_.maxSize;
uint64_t localSize = options_.enable56BitsGva ? options_.maxSize : totalSize;
auto gvaInfo = HybmVaManager::GetInstance().AllocReserveGva(
    {totalSize, localSize, HYBM_MEM_TYPE_HOST, options_.enable56BitsGva, options_.scene, requestedAddress_});
```

这里最容易读错的是 `localSize`。如果你看到 local 就直接把 Proxy 的值填成零，代入第一行和第二行试一下。

| 变量 | Provider 2 | Proxy 1 | 你应该怎样读 |
| --- | ---: | ---: | --- |
| `totalSize` | 800 GiB | 800 GiB | 四个 rank 的总窗口跨度 |
| `localSize`，普通模式 | 800 GiB | 800 GiB | 传给地址管理器的本地预留长度 |
| `options_.size` | 200 GiB | 0 | 该进程实际贡献的池容量 |

**把 56 位模式单独看。** 打开 `enable56BitsGva` 后，`totalSize` 仍是 800 GiB，传给 [AllocReserveGva](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_va_manager.cpp#L539) 的 `localSize` 变成一个窗口的 200 GiB。此时段跳过下面的整段 mmap，取 `gvaInfo.va[HVM_DVA]` 作为 `localVirtualBase_`。GVA 起点和进程实际映射用的本地基址要分开看。

#### 3.4.3 第一次 mmap，为什么一次能预留 800 GiB？

回到普通模式，读 [第一次 mmap](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L146) 的参数。

```cpp
void *mapped = mmap(startAddr, totalSize, PROT_NONE,
                    MAP_FIXED_NOREPLACE | MAP_ANONYMOUS | MAP_NORESERVE | MAP_PRIVATE, -1, 0);
```

| 参数 | 在这里起什么作用 |
| --- | --- |
| `totalSize` | 覆盖四个 rank 的地址窗口 |
| `PROT_NONE` | 这段区域暂时不能直接读写 |
| `MAP_FIXED_NOREPLACE` | 尝试占住指定地址，避免覆盖已有映射 |
| `MAP_NORESERVE` | 不要求系统为整个映射预留交换空间 |

所以你看到 Proxy 预留 800 GiB 时，不要把这个数字加进业务池容量。此时去访问尚未映射的 `B + 408 GiB`，仍然没有读写权限。

#### 3.4.4 找到自己的窗口

[保存两个基址](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L160) 时，代码这样写。

```cpp
globalVirtualAddress_ = (uint8_t *)startAddr;
totalVirtualSize_ = totalSize;
if (options_.enable56BitsGva) {
    localVirtualBase_ = (uint8_t *)gvaInfo.va[HVM_DVA];
} else {
    localVirtualBase_ = globalVirtualAddress_ + options_.maxSize * options_.rankId;
}
allocatedSize_ = 0UL;
sliceCount_ = 0;
```

只看普通模式。假设我们把程序停在 `sliceCount_ = 0` 的下一行，此时尚未进入 Provider 的建池分支。

| 当前进程 | `globalVirtualAddress_` | `localVirtualBase_` | 自有 DRAM 切片 |
| --- | --- | --- | ---: |
| Provider 0 | B | B | 0 |
| Proxy 1 | B | B + 200 GiB | 0 |
| Provider 2 | B | B + 400 GiB | 0 |
| Proxy 3 | B | B + 600 GiB | 0 |

表中的 B 表示各自进程所见的这段 GVA 起点。下面轮到 Provider 建池。

<a id="l3-map"></a>

### 3.5 第二步，Provider 怎样建立共享池？

[第 173 行](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L173) 是这段流程里最值得在白板上画出来的分支。

```cpp
if (clusterRole_ == HYBM_CLUSTER_ROLE_PROVIDER) {
    auto ret = MapProviderShm();
    if (ret != BM_OK) {
        BM_LOG_ERROR("provider map local shm failed: " << ret);
        if (!options_.enable56BitsGva) {
            (void)munmap(globalVirtualAddress_, totalVirtualSize_);
        }
        HybmVaManager::GetInstance().FreeReserveGva(reinterpret_cast<uintptr_t>(globalVirtualAddress_));
        globalVirtualAddress_ = nullptr;
        totalVirtualSize_ = 0;
        localVirtualBase_ = nullptr;
        return ret;
    }
}
```

```text
                预留地址成功
                     │
             角色是 Provider 吗？
              ╱             ╲
             是              否
             │               │
       MapProviderShm        │
             │               │
        建立自有池          跳过建池
             └───────┬───────┘
                     ↓
              返回 GVA 总起点
```

#### 3.5.1 为什么要共享？

先看节点 A。Provider 0 向组里贡献一份 200 GiB 池。之后，若协议允许且同机映射成功，Proxy 1 也能在自己的进程里访问这份池。

```text
Provider 0 进程                          Proxy 1 进程
      │                                       │
      │ 现在建立共享映射                       │ 以后导入并映射
      └─────────────────┬─────────────────────┘
                        ↓
                 同一份 200 GiB 池
```

两个进程分别维护自己的映射，底层可以共享同一份内存。图右侧的箭头要到后面的导入阶段才成立。现在刚执行完 Reserve 的 Proxy 还没有这条映射。

#### 3.5.2 MapProviderShm 如何选择共享方式？

打开 [MapProviderShm](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1282)。先留意代码给映射函数传了哪个长度。

```cpp
localShmFd_ = HostShmPool::TryMapMemfd(name, localVirtualBase_, options_.size, interleave);
if (localShmFd_ >= 0) {
    useHugetlbfs_ = true;
    providerShmPid_ = getpid();
    providerShmMode_ = ProviderShmMode::MEMFD;
} else {
    useHugetlbfs_ = TryHugetlbfsAvailable();
    const auto path = GetProviderShmFilePath(useHugetlbfs_);
    if (AcquireProviderShm(path) != BM_OK ||
        !HostShmPool::MapFile(path, localVirtualBase_, options_.size, localShmFd_, false, interleave)) {
        return BM_ERROR;
    }
    BM_LOG_INFO("provider shm mapped: path=" << path << " size=" << options_.size);
}
```

两条路最终都使用 `options_.size`。Provider 2 即便预留了横跨四个 rank 的地址范围，这一步也只给自己的 200 GiB 建池。

1. [TryMapMemfd](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L213) 在开关允许时尝试创建大页 memfd 并映射。成功后记录文件描述符、进程号和共享方式。
2. memfd 未启用或尝试失败时，段按可用条件选择文件路径，取得文件后交给 [MapFile](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L194)。这条路径也失败时，[Reserve 的错误分支](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L175) 回收刚预留的地址范围并清理基址。

#### 3.5.3 把两次 mmap 摆到一起

点进 [HostShmPool::Map](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L230)，找到真正执行映射的这一行。

```cpp
return mmap(base, size, PROT_READ | PROT_WRITE, MAP_FIXED | MAP_SHARED | MAP_POPULATE, fd, 0);
```

| 对比 | 预留地址的 mmap | 映射 Provider 池的 mmap |
| --- | --- | --- |
| 谁调用 | 普通模式下的 Provider 和 Proxy | Provider |
| 从哪里开始 | B | 本例 Provider 2 从 B + 400 GiB 开始 |
| 本例长度 | 800 GiB | 200 GiB |
| 权限 | `PROT_NONE` | 可读写 |
| 作用 | 保留窗口位置 | 用共享文件支持的映射覆盖自己的那段地址 |

这里的 `MAP_FIXED` 和前面的 `MAP_FIXED_NOREPLACE` 很值得对照。第一次要避免覆盖已有区域，第二次则有意替换刚刚预留好的那一段。替换的长度只有本地池那么大。

#### 3.5.4 在 Reserve 返回处停一下

共享映射成功后，段[保存池的地址与长度](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1301)。

```cpp
localShmBase_ = localVirtualBase_;
localShmSize_ = options_.size;
```

还记得刚才的 `&dramGva_` 吗？回到 [Reserve 的最后几行](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L188)。

```cpp
*address = globalVirtualAddress_;
```

答案是整个范围的起点 B。Provider 2 自己建池的地址 `B + 400 GiB` 留在段里。Entity 则把 B、窗口跨度和 rank 数通过 [UpdateGvaSpace](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L199) 交给 DataOperator。

| 此刻观察什么 | Provider 2 | Proxy 1 |
| --- | --- | --- |
| 本地窗口起点 | B + 400 GiB | B + 200 GiB |
| 自己建立的池 | 200 GiB，已映射 | 无 |
| `allocatedSize_` | 0 | 0 |
| 自有切片数 | 0 | 0 |

**最值得停下来想一想的是最后两行。** 既然 Provider 的 `localShmSize_` 已经是 200 GiB，为什么 `allocatedSize_` 还是 0？下一步再执行 Alloc，会不会再申请 200 GiB？

<a id="l3-alloc"></a>

### 3.6 重点来了，已经有池了，为什么还要 Alloc？

想象你在调试 Provider 2。此时这四个值可以同时成立。

```text
localShmBase_  = B + 400 GiB
localShmSize_  = 200 GiB
allocatedSize_ =   0
sliceCount_    =   0
```

`localShmSize_` 回答“底下有多大的共享池”。`allocatedSize_` 回答“已经有多少字节分给了切片”。要确定有没有重复分配，最直接的办法是看 Provider 在 Alloc 时有没有再次执行映射。

#### 3.6.1 先跟 Proxy 走一遍，看看它在哪里返回

回到 [SmemBmEntry::AllocDramMem](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L106)。

```cpp
if (options.maxDRAMSize == 0) {
    return SM_OK;
}
if (options.hostVASpace == 0) {
    // Proxy contributes no local memory; it only exposes provider memory.
    realDRAMSize_ = 0;
    return SM_OK;
}
```

Proxy 1 的 `maxDRAMSize` 仍是 200 GiB，所以第一条判断不成立。第二条判断成立，因为 `hostVASpace == 0`。BM 把实际贡献记为零，返回 `SM_OK`。

这时返回的是 `AllocDramMem`，外层的 `Initialize` 还会往下走。[导出实体的调用](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L205) 仍会执行。回到第一讲的问题，Provider 2 要联系 Proxy 1，需要的是它的通信端点。Proxy 没有池切片，不妨碍它导出自己的实体。

如果直接绕过 BM，要求[内存段](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L216)给 Proxy 分配自有池呢？

```cpp
if (clusterRole_ == HYBM_CLUSTER_ROLE_PROXY) {
    BM_LOG_ERROR("proxy does not allocate local memory, size: " << size);
    return BM_NOT_SUPPORTED;
}
```

两个返回值都合理。一个调用表示“我不需要本地池，继续创建”，另一个调用明确请求“给 Proxy 分一块本地池”，段会拒绝后者。

#### 3.6.2 再跟 Provider 走一遍

Provider 2 的 `hostVASpace` 为 200 GiB。沿本讲的 Device RDMA 路径，它走到 [本地内存申请](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L122)。

```cpp
auto slice = hybm_alloc_local_memory(entity, HYBM_MEM_TYPE_HOST, options.hostVASpace, flags);
```

[MemEntityDefault::AllocLocalMemory](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L249) 找到 DRAM 段，调用 `segment->AllocLocalMemory(size, realSlice)`。现在进入 [HybmConnBasedSegment::AllocLocalMemory](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L214)。

第一件事是看这次申请能不能成立。

```cpp
const bool provider = clusterRole_ == HYBM_CLUSTER_ROLE_PROVIDER;
if (provider && !slices_.empty()) {
    BM_LOG_ERROR("provider supports a single pool allocation, rank=" << options_.rankId << " size=" << size);
    return BM_NOT_SUPPORTED;
}
const auto limit = provider ? options_.size : options_.maxSize;
if (size % HYBM_LARGE_PAGE_SIZE != 0UL || allocatedSize_ > limit || size > limit - allocatedSize_) {
    BM_LOG_ERROR("invalid allocate size: " << size << ", used " << allocatedSize_ << " of " << limit);
    return BM_INVALID_PARAM;
}
```

- Provider 已经持有一份切片时，第二次申请会被拒绝。这个限制与它打开了几张设备卡无关。
- Provider 的上限是 `options_.size`。普通融合路径的上限是 `options_.maxSize`。如果把 Provider 的真实容量缩到 128 GiB，即便窗口仍有 200 GiB，剩下的 72 GiB 也不能拿来分配。
- 两条路径共用对齐、已用量和剩余容量检查。

第二件事是计算切片的两个起点。

```cpp
const auto gva = GetProviderGvaBase(options_.rankId) + allocatedSize_;
void *sliceAddr = (provider ? localShmBase_ : localVirtualBase_) + allocatedSize_;
void *mapped = sliceAddr;
```

把 Provider 2 的值代进去。它申请第一份切片之前，`allocatedSize_` 等于零。

```text
gva       = GetProviderGvaBase(2) + 0 = B + 400 GiB
sliceAddr = localShmBase_         + 0 = B + 400 GiB
```

两个数现在相同。先别把它们合并为一个概念，下一节我们会看它们分别交给了谁。

#### 3.6.3 决定是否重新映射的那几行

打开 [Provider 与融合路径的分支](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L236)。现在只盯着 `AddVaInfo` 和 `MapSlice` 这两个名字。

```cpp
if (provider) {
    auto ret = HybmVaManager::GetInstance().AddVaInfo(
        {gva, 0, reinterpret_cast<uint64_t>(sliceAddr), size, HYBM_MEM_TYPE_HOST});
    if (ret != BM_OK) {
        BM_LOG_ERROR("provider register pool failed, rank=" << options_.rankId << " size=" << size
                                                            << " ret=" << ret);
        return ret;
    }
} else {
    auto ret = MapSlice(mapped, sliceAddr, allocatedSize_, size, gva, allocMethod);
    if (ret != BM_OK) {
        return ret;
    }
}
```

Provider 直接把已经映射好的 `sliceAddr`、全局地址 `gva` 和这次的 `size` 交给地址管理器。它没有进入 `else`，也就没有再调用 `MapSlice`。

| 对比项 | 普通融合路径 | 独立 Provider |
| --- | --- | --- |
| 本地映射何时建立 | 此处调用 `MapSlice` | 预留阶段已经完成 `MapProviderShm` |
| 这次申请从哪里取地址 | `localVirtualBase_ + allocatedSize_` | `localShmBase_ + allocatedSize_` |
| 能否再分配一份切片 | 受剩余容量等条件约束 | 已有切片时拒绝第二份 |
| 两条路径汇合在哪里 | 更新计数并创建 `MemSlice` | 更新计数并创建 `MemSlice` |

第三件事是[保存结果](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L250)。

```cpp
allocatedSize_ += size;
slice = std::make_shared<MemSlice>(sliceCount_++, HYBM_MEM_TYPE_HOST, MEM_PT_TYPE_SVM, gva,
                                   reinterpret_cast<uint64_t>(mapped), size, allocMethod);
slices_.emplace(slice->index_, slice);
```

回看断点里的四个值，池基址和映射长度都没动。变化的是最后两项。

| Provider 2 的成员 | Reserve 成功后 | 段的 Alloc 成功后 |
| --- | --- | --- |
| `localShmBase_` | B + 400 GiB | B + 400 GiB |
| `localShmSize_` | 200 GiB | 200 GiB |
| `allocatedSize_` | 0 | 200 GiB |
| `sliceCount_` | 0 | 1 |

这就回答了刚才的疑问。**同一份 200 GiB 共享池，现在有了一份正式的切片记录。** 两个 200 GiB 衡量的是同一块内存的两个状态，不能相加。

### 3.7 MemSlice 到底是什么？

打开 [hybm_mem_slice.h](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_mem_slice.h#L24)。今天先从这个对象里挑出三个成员。

```cpp
const uint64_t gva_;
const uint64_t vAddress_; /* local address of memory: hostVa or deviceVa */
const uint64_t size_;
```

| 成员 | 含义 | 后面谁会用 |
| --- | --- | --- |
| `gva_` | 切片在全局地址布局中的起点 | 导出切片时描述地址，导入方据此定位 |
| `vAddress_` | 当前进程使用的本地虚拟地址 | Entity 将它交给 Transport 注册 |
| `size_` | 此切片的有效长度 | 注册内存时给出长度，判断本地访问时需要有效范围 |

```text
MemSlice
├── gva_        全局地址布局里从哪里开始
├── vAddress_   当前进程通过什么地址访问
└── size_       从这里开始有多少有效字节
        │
        ▼
Provider 2 已经建好的同一份 200 GiB 池
```

刚才 `gva` 和 `sliceAddr` 都等于 `B + 400 GiB`，为什么还要保存两份地址？回到 56 位模式就容易理解了。GVA 按全局窗口计算，本地映射的起点取自另一处地址。代码需要能分别表达这两种含义。

再向上返回一层，看 [Entity 从切片里拿了什么](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L256)。

```cpp
transport::TransportMemoryRegion info;
info.addr = realSlice->vAddress_;
info.size = realSlice->size_;
info.flags =
    segment->GetMemoryType() == HYBM_MEM_TYPE_DEVICE ? transport::REG_MR_FLAG_HBM : transport::REG_MR_FLAG_DRAM;
if (transportManager_ != nullptr && size > 0 && !(options_.bmDataOpType & HYBM_DOP_TYPE_AIV_SDMA)) {
    ret = transportManager_->RegisterMemoryRegion(info);
```

这几行可以直接用来回答评审时经常碰到的问题。

**刚才 AddVaInfo 已经登记过一次了，为什么这里又要 RegisterMemoryRegion？**

| 调用 | 接收者 | 要解决的问题 |
| --- | --- | --- |
| `AddVaInfo` | `HybmVaManager` | 这段 GVA 与当前进程的哪块内存对应？ |
| `RegisterMemoryRegion` | `transportManager_` | 怎样让选定的传输设备访问这块内存？ |

第二步传入的 `info.addr` 来自 `realSlice->vAddress_`。如果传输注册失败，[错误分支](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L264) 会请求段释放刚创建的切片，随后把注册错误返回上层。至于四张卡各自要保存什么，我们第四讲再拆。

<a id="l3-diff"></a>

### 3.8 本次 PR 到底改了什么？

到这里，请把自己从“运行这段程序的人”换成“给别人讲这个 PR 的人”。有一位同事问你，**删掉了 `hybm_conn_based_provider.cpp`，是不是把 Provider 的建池机制重写了一遍？**

我们从三个地方找证据。

#### 3.8.1 地址预留沿用了 master 的设计

把 [master 的 ReserveMemorySpace](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L121) 和 [当前的 ReserveMemorySpace](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L131) 并排打开。两边都能找到 `rankCnt × maxSize` 的窗口计算、普通模式的整段预留、56 位模式的本地基址选择，以及只在 Provider 分支调用的 `MapProviderShm`。

所以汇报时，这几项应该放进“原来就有的机制”。如果把它们全算成本 PR 新增的功能，会把改动范围讲大。

#### 3.8.2 共享池代码去了哪里，函数有没有改名？

```text
master · hybm_conn_based_provider.cpp
└── HybmConnBasedSegment::MapProviderShm
    ├── CreateProviderMemfd
    ├── 文件长度设置与 mmap
    └── MapInterleavedProviderShm 等

当前 · hybm_conn_based_segment.cpp
└── HybmConnBasedSegment::MapProviderShm
    ├── 保留池大小、共享方式、文件句柄和 NUMA 策略选择
    └── 调用 hybm_host_shm_util.cpp 中的 HostShmPool
        ├── TryMapMemfd
        ├── MapFile
        └── Map
```

看一眼[旧文件第 820 行](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L820)与[新文件第 1282 行](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1282)的函数签名。

```cpp
Result HybmConnBasedSegment::MapProviderShm() noexcept
```

类名没变，函数名也没变。旧文件本来就在实现 `HybmConnBasedSegment` 的成员。现在这个成员回到了段文件。它保留“该给谁建多大的池、记录哪些状态”的决定，把创建和映射操作交给 [HostShmPool](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L194)。在 [普通 Host SHM 段](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L354) 也能找到这些工具的调用。这就是为什么旧文件删除后，同一项能力仍然存在。

#### 3.8.3 哪些分支真正合并了？

把 [旧 AllocLocalMemory](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L204) 和 [当前 AllocLocalMemory](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L214) 对照。只看正常的非零申请，忽略日志和返回码。

```text
旧版
├── Provider
│   ├── 检查容量 → 计算地址 → AddVaInfo
│   └── 更新计数 → 创建切片 → 保存切片 → 返回
└── 融合
    ├── 检查容量 → 计算地址 → MapSlice
    └── 更新计数 → 创建切片 → 保存切片 → 返回

当前
├── 保留角色限制，选定容量上限
├── 共用容量检查和地址计算
├── Provider 调用 AddVaInfo，融合调用 MapSlice
└── 共用计数更新、切片创建和保存逻辑
```

旧版两次创建 `MemSlice` 的位置分别在 [Provider 分支](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L238) 和 [融合分支](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L267)。现在只要看[汇合后的这一处](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L251)。如果以后改变切片记录的构造方式，这两条路径会一起受益。

还有一个比文件移动更关键的变化。master 的 Entity 曾经用 [skipStandaloneDeviceRegistration](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L305) 跳过独立 Device 路径的通用注册。现在本例的切片直接进入 [RegisterMemoryRegion](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L263)。多卡如何共享单卡后端，正是从这里开始的。

可对照两个测试阅读。[窗口测试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L126) 检查起点、总长度和释放，[共享池测试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1237) 在构造好的段上检查映射、导出和资源清理。后者直接设置段角色，不能拿它证明完整初始化的先后顺序。

### 3.9 如果由你给别人讲这段 PR

你可以在白板上先画四个等宽的窗口，只给 0 和 2 两个窗口涂上颜色。然后指着 Provider 2 的窗口，按下面的顺序讲。

> 我们按 rank 划分全局虚拟地址。Proxy 虽然不贡献本地池，仍然要能算出其他 rank 的地址，所以它也参加地址预留。
>
> Provider 在 Reserve 时把一份共享池映射到自己的窗口。Alloc 使用这份已经建好的池，记录全局地址、本地地址和长度，生成一份切片。四张卡共用这份池，容量只算一次。
>
> master 已经有地址窗口和共享池。这个 PR 把建池函数移回内存段文件，把通用映射操作交给 HostShmPool，合并了两条路径重复的切片创建逻辑。最后，Entity 把切片交给公共传输注册入口，多卡差异留给传输层处理。

如果对方只追问“你怎么确定没有分配两次”，直接指给他看 `MapProviderShm`、`AddVaInfo` 和那张 Reserve / Alloc 前后状态表。这样说比背函数名更有说服力。

<a id="l3-test"></a>

### 3.10 合上代码，试着回答三个问题

现在只改一项配置。**Provider 2 的实际池容量从 200 GiB 缩到 128 GiB，所有 rank 的 `maxDRAMSize` 都保持 200 GiB。**

1. 整个组的虚拟地址跨度是多少？两份池合起来又是多少？
2. Provider 2 和 Proxy 3 的窗口起点会改变吗？Provider 2 在 Reserve 和 Alloc 之后的计数各是多少？
3. Provider 2 有四张可用卡，最终创建几个 `MemSlice`？你能指出创建它的那一行代码吗？

<details>
<summary>先自己算一遍，再展开看推导</summary>

1. 窗口仍有四个，每个 200 GiB，总跨度 `4 × 200 = 800 GiB`。池只有两份，实际容量 `200 + 128 = 328 GiB`。
2. rank 2 和 rank 3 的窗口起点仍为 `B + 400 GiB`、`B + 600 GiB`。Provider 2 的 Reserve 完成后，`localShmSize_` 为 128 GiB，`allocatedSize_` 为 0。整池 Alloc 成功后，两者均为 128 GiB。该窗口末尾的 72 GiB 没有对应的有效池切片。
3. 一份。[创建切片](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L251) 发生在逐卡注册之前。设备数量会影响注册资源的份数，池的大小仍是 128 GiB。

</details>

**进阶题**　假设同机 Proxy 3 已经映射了池 2，且协议允许 SHM。从 `B + 527 GiB` 起写入 2 GiB，能够走本地 SHM 吗？

<details>
<summary>展开检查这笔请求的起点和末尾</summary>

起点在 rank 2 的窗口里，偏移是 `527 − 400 = 127 GiB`。有效切片还剩 `128 − 127 = 1 GiB`，装不下 2 GiB。看[本地地址分类的判断](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1213)。

```cpp
if (rank == localRank && offset < localSize && size <= localSize - offset) {
    return {AddressScope::LOCAL_PROVIDER_SHM, rank};
}
```

起点满足 `offset < localSize`，长度却不满足 `size <= localSize - offset`。整笔请求不能被归到本地 SHM。仅凭这个结论，也不能推断网络写入一定成功。等讲到 Copy 时，我们会再用这个例子区分窗口归属和有效访问范围。

</details>

---

**下一讲的入口**　从 [RegisterMemoryRegion](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L263) 跟到 [MultiDeviceTransportManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L234)。只传入一份主机地址和长度，四张卡怎样分别注册？如果第二张卡失败，第一张卡的资源由谁撤销？
