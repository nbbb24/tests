# PR #1949 代码串讲 · 从融合 rank 理解独立部署

**进度**　已讲到第四讲。下一讲跟踪实体和切片的导出，看端点、池描述与每张卡的 Key 如何传给对端。

[第一讲 · 全局架构](#lesson-1)　·　[第二讲 · 初始化与对象创建](#lesson-2)　·　[A5 修复复盘](#a5-fix)　·　[第三讲 · 地址窗口与共享池](#lesson-3)　·　[第四讲 · 多卡注册与回滚](#lesson-4)　·　[实施指南](./standalone-fusion-implementation-guide.md)　·　[下载源码对照页](https://github.com/nbbb24/tests/raw/refs/heads/main/2026-12-20/PR1949.html)

前四讲与离线导读对照 [master @ 86e4ccd5](https://gitcode.com/Ascend/memfabric_hybrid/tree/86e4ccd57361c54b5b8848861658b47199ed28c2) 和 [PR #1949 @ c27a073a](https://gitcode.com/nbbb24/memfabric_hybrid/tree/c27a073aba62ace9dae209524b3b4f52b2ee469a)。`16060613` 是修复前的 PR 快照。`d3884453` 修复初始化时的角色判断，`c337150b` 只调整配套单测。`c27a073a` 将传输初始化中的 `provider` 改名为 [`isProvider`](#is-provider)。后续每讲在本文追加，并注明所依据的代码版本。

## 怎样用这份讲义

第一次阅读先看每讲的图、问题和讲给同事听的段落。第二次下载 HTML，用浏览器打开，按阅读点对照源码。合上源码后试着回答自测，再展开参考答案。各讲共用下面的例子。代码片段按讲解顺序摘录，非连续片段省略了部分检查与日志。

| 顺序 | 主题 | 听完能解释什么 |
| --- | --- | --- |
| 01 | [全局架构](#lesson-1) | 哪些能力可以复用，哪些差异必须保留？ |
| 02 | [初始化与对象创建](#lesson-2) | 谁创建多卡管理器，谁负责创建拷贝对象？ |
| 03 | [内存申请与映射](#lesson-3) | 为什么 Proxy 没有池，也要预留地址空间？ |
| 04 | [内存注册](#lesson-4) | 同一份池为什么需要逐卡注册？ |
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

**继续阅读**　[第四讲 · 多卡注册与回滚](#lesson-4)

<a id="lesson-4"></a>

## 第四讲 · 一份共享池，四张卡怎样分别注册？

上一讲，我们停在 `MemEntityDefault::AllocLocalMemory`。Provider 2 有一份 200 GiB 的共享池，内存段已经给它建好了一份 `MemSlice`。现在你拿到的只有一个本地地址和一个长度。

**如果只有一份切片，四张卡各自拿什么去访问它？** 再想一步，卡 0 注册成功，卡 1 失败，能不能直接返回错误？

本讲对照 `master 86e4ccd5` 和 `refac c27a073a`，对应离线导读第 **07、08** 个阅读点。我们沿四卡 Provider 的 Device RDMA 路径走到原生 RDMA 单卡后端。为了看清每一步，假设四张卡均已成功打开，当前需要逐卡建立主机内存的设备映射。其他分支放到第 4.5 节对照。

[注册入口](#l4-entry) · [三种地址](#l4-va) · [单卡执行](#l4-card) · [失败回滚](#l4-fail) · [新旧对照](#l4-diff) · [合上代码自测](#l4-test)

<a id="l4-entry"></a>

### 4.1 先看 Entity 到底交出去几份内存

打开 [MemEntityDefault::AllocLocalMemory](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L249)。上一讲段的 `AllocLocalMemory` 刚刚返回，`realSlice` 已经有值。往下读。

```cpp
slice = realSlice->ConvertToId();
transport::TransportMemoryRegion info;
info.addr = realSlice->vAddress_;
info.size = realSlice->size_;
info.flags =
    segment->GetMemoryType() == HYBM_MEM_TYPE_DEVICE ? transport::REG_MR_FLAG_HBM : transport::REG_MR_FLAG_DRAM;
if (transportManager_ != nullptr && size > 0 && !(options_.bmDataOpType & HYBM_DOP_TYPE_AIV_SDMA)) {
    ret = transportManager_->RegisterMemoryRegion(info);
```

请在纸上写出这一笔调用的输入。把这块池的主机起始地址记作 `H`。

| 字段 | 本例的值 | 来自哪里 |
| --- | --- | --- |
| `info.addr` | H | `realSlice->vAddress_`，当前进程的本地地址 |
| `info.size` | 200 GiB | `realSlice->size_`，切片的有效长度 |
| `info.flags` | `REG_MR_FLAG_DRAM` | 这里分配的是主机 DRAM |
| `info.deviceVa` | 0 | [TransportMemoryRegion](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/common/hybm_transport_common.h#L79) 的默认值，入口没有指定某张卡的设备地址 |

先数一下，这里有几个循环？一个都没有。**Entity 只提交一次注册请求。** 它没有把池切成四份，也没有为了四张卡创建四个 Entity。

如果换成 Proxy 1 呢？第三讲已经看到，`hostVASpace == 0` 时 [AllocDramMem 提前成功返回](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L111)。它不会到这里注册一份自有 DRAM 池。这只解释本次建池流程，不能据此推断 Proxy 永远不需要处理业务缓冲的注册。

<a id="l4-va"></a>

### 4.2 明明有了地址，为什么还要再做设备映射？

回到 Provider 2。普通地址模式下，第三讲举例的 `GVA` 和 `HVA` 数值可以碰巧一样。这一讲再加一种地址，先按使用者区分它们。

| 名字 | 谁在使用 | 它回答什么问题 |
| --- | --- | --- |
| GVA，全局虚拟地址 | BM 和 HYBM | 这个地址在组内哪个 rank 的哪个窗口？ |
| HVA，主机虚拟地址 | 当前主机进程 | 进程通过哪个地址访问共享池？ |
| DVA，设备虚拟地址 | 当前设备 | 这张卡通过哪个地址访问这份主机内存？ |

第三讲在 [AddVaInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L237) 这里停过一次。

```cpp
auto ret = HybmVaManager::GetInstance().AddVaInfo(
    {gva, 0, reinterpret_cast<uint64_t>(sliceAddr), size, HYBM_MEM_TYPE_HOST});
```

看结构初始化里的第二个值 `0`。这里已经登记了 GVA 和本地地址的关系，还没为四张卡分别求出设备地址。到底会不会出现同一个 HVA、不同 DVA 的情况？先读仓库里的[双卡单测](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1978)。

```cpp
ASSERT_EQ(compose.RegisterMemoryRegion(mr), BM_OK);
EXPECT_EQ(first->lastRegion.deviceVa, 0x100000U);
EXPECT_EQ(second->lastRegion.deviceVa, 0x101000U);
```

一次 `compose.RegisterMemoryRegion(mr)`，两个模拟单卡后端收到的 `deviceVa` 分别是 `0x100000` 和 `0x101000`。这些数值来自测试桩，真实设备不保证地址相同、不同或按固定步长递增。

把同一个道理推广到四张卡。下面的 D0 到 D3 分别表示每张卡拿到的地址。

```text
                       H  主机地址
                       │
              一份 200 GiB 的共享池
          ┌────────┬───┴────┬────────┐
          ↓        ↓        ↓        ↓
         卡 0     卡 1     卡 2     卡 3
          D0       D1       D2       D3
          ↓        ↓        ↓        ↓
         MR0      MR1      MR2      MR3
```

MR 是 Memory Region。在本例的 RDMA 后端里，设备取得可用地址后，还要把地址、长度和访问权限交给通信接口注册，取得后续通信使用的句柄与 Key。**映射解决这张卡怎样寻址，MR 注册解决通信后端怎样访问这段内存。** 两个动作可以分别成功或失败。

### 4.3 一次 RegisterMemoryRegion，为什么会看到四层同名函数？

先看调用图。方法名很相似，沿调用往下跟时，先看左边的对象类型。

```text
MemEntityDefault::AllocLocalMemory
└── ComposeTransportManager::RegisterMemoryRegion      遍历适用协议
    └── MultiDeviceTransportManager::RegisterMemoryRegion
        ├── bindings[0].Register → 卡 0 的单卡管理器
        ├── bindings[1].Register → 卡 1 的单卡管理器
        ├── bindings[2].Register → 卡 2 的单卡管理器
        └── bindings[3].Register → 卡 3 的单卡管理器
             └── RdmaTransportManager::RegisterMemoryRegion
                 ├── ConvertHccpMrInfo
                 └── RaRegisterMR
```

图中只把卡 3 的最后两步展开，四张卡都走各自的单卡后端。

#### 4.3.1 第一层，Compose 遍历协议

打开 [ComposeTransportManager::RegisterMemoryRegion](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L309)。

```cpp
std::vector<uint32_t> registeredProtocols;
for (const auto &[protocol, manager] : transports_) {
    if ((mr.flags & REG_MR_FLAG_HOST_ONLY) != 0U && (protocol & HOST_PROTOCOL) == 0U) {
        continue;
    }
    Result ret = manager->RegisterMemoryRegion(mr);
```

这里遍历的是 `transports_`，循环变量叫 `protocol` 和 `manager`。如果要求仅注册到 Host 协议，其他协议会被跳过。本例只跟 Device RDMA 这一条，Compose 把请求交给对应管理器。

为什么这个管理器会是 MultiDevice？回到[第二讲的 isProvider 条件](#is-provider)。Device Provider 在 [初始化时设置 allVisibleDevices](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1662)，[OpenTransport](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L142) 早已为这个协议创建多卡管理器。到注册时，Entity 无需再询问“我是 Provider 吗”。

#### 4.3.2 第二层，MultiDevice 遍历设备

现在看 [多卡注册循环](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L259)。

```cpp
DeviceContext ctx(refreshContext_);
for (size_t i = 0; i < cards_.size(); ++i) {
    const auto &card = cards_[i];
    auto ret = ctx.Switch(card.context) ? entry.bindings[i].Register(card, mr, mapHost) : BM_ERROR;
    if (ret == BM_OK) {
        continue;
    }
```

这里遍历的是 `cards_`。它在第二讲的 [OpenDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L110) 阶段已经形成，保存了成功打开的卡，并按物理号排序。本例假设四张卡的物理号依次是 0、1、2、3。一般情况下，数组下标 `i`、物理号 `phyId` 和映射用的逻辑号 `logicId` 各有含义，不要把下标直接当硬件编号。

把循环展开一次。到 `i = 1` 时，先切到这张卡的上下文，再调用 `entry.bindings[1].Register(card, mr, mapHost)`。切换失败时不会执行这张卡的 Register，代码转到失败分支。

**两层循环怎么记？** Compose 的下标维度是协议。MultiDevice 的下标维度是同一协议下的设备。某个协议在第几张卡失败，只有里面这一层知道。

### 4.4 先读数据结构，搞清楚一份和四份各存在哪里

打开 [multi_device_transport_manager.h](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.h#L55)。把注册相关的三个结构放在一起看。

```cpp
struct Card {
    uint32_t phyId;
    uint32_t logicId;
    void *context;
    TransManagerPtr manager;
};

struct Binding {
    bool mapped{};
    bool registered{};
    Result Register(const Card &card, TransportMemoryRegion region, bool mapHost);
    Result Release(const Card &card, uint64_t addr);
};

struct Registration {
    TransportMemoryRegion region;
    uint32_t references{1};
    std::vector<Binding> bindings;
};
```

再看 [容器定义](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.h#L88)。

```cpp
std::vector<Card> cards_;
std::unordered_map<uint64_t, Registration> registrations_;
```

**先找卡。** `cards_[i]` 里有设备身份、上下文和单卡管理器。第二讲打开设备时，已经创建了这些对象。

**再找池。** [try_emplace](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L237) 用原始 `mr.addr` 查找这次注册。第一次收到 H，就为这个主机起点建立一条 `Registration`。

```cpp
auto [it, inserted] = registrations_.try_emplace(mr.addr);
auto &entry = it->second;
entry.region = mr;
entry.bindings.resize(cards_.size());
```

**最后找每张卡上的状态。** 一条注册记录里面有一个与 `cards_` 等长的 `bindings` 数组。四张卡成功之后，本例可以画成这样。

```text
registrations_[H]
├── region        原始请求，addr = H，size = 200 GiB，deviceVa = 0
├── references    1
└── bindings
    ├── [0]       mapped = true    registered = true
    ├── [1]       mapped = true    registered = true
    ├── [2]       mapped = true    registered = true
    └── [3]       mapped = true    registered = true
```

这里有两个很容易讲错的地方。

1. `references` 等于 1。它数的是这条相同注册请求被持有多少次。卡数已经体现在 `bindings.size()` 里。
2. 仔细数 `Binding` 的数据成员，只有两个布尔值。**每卡 DVA、MR 句柄和 Key 存在哪里？** 第 4.6 节跟到单卡后端再回答。

注意本节说的 `registrations_` 和后面选卡用的 `routes_` 也有区别。前者按内存地址组织资源，后者按对端 rank 选本地卡。此时还没见到远端 Proxy，注册已经可以完成。

<a id="l4-card"></a>

### 4.5 跟一张卡，看它怎样得到自己的 DVA

#### 4.5.1 先判断需要自己建立映射吗？

[mapHost 的判断](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L253) 决定了本层是否申请设备映射。

```cpp
bool mapHost = !hostRoce_ && (mr.flags & REG_MR_FLAG_DRAM) && !mr.deviceVa;
if (mapHost && cards_.size() == 1) {
    auto dva = HybmVaManager::GetInstance().TransformVa(mr.addr, HVM_HVA, HVM_DVA);
    mapHost = dva == 0 || dva == HVM_INVALID_VA;
}
```

逐个代入。我们选的是普通 Device RDMA 多卡例子，`hostRoce_` 为假、内存类型为 DRAM、调用者没有传 `deviceVa`，所以 `mapHost` 为真。现在又有四张卡，下面的单卡分支不会执行。

| 情况 | Binding 自己会调 HalHostRegister 吗？ |
| --- | --- |
| 本例的四卡 DRAM 池 | 会，每张卡按自己的逻辑设备号申请 |
| 请求已经给出非零 `deviceVa` | 跳过本层的映射，继续交给单卡后端 |
| 只有一张卡，地址管理器已能查到有效 DVA | 跳过重复映射，后端可自行查已有地址 |
| `hostRoce_` 为真，或没有 `REG_MR_FLAG_DRAM` | 这条映射分支不执行，后续按照相应后端的规则处理 |

不要把“这层没调映射”推成“通信不需要注册”。看下面这段，调用单卡管理器的位置在 `if (mapHost)` 外面。

#### 4.5.2 最值得读的是函数签名里的一个细节

打开 [Binding::Register](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L195)。

```cpp
Result MultiDeviceTransportManager::Binding::Register(const Card &card, TransportMemoryRegion region, bool mapHost)
{
    if (mapHost) {
        void *dva = nullptr;
        auto ret = DlHalApi::HalHostRegister(reinterpret_cast<void *>(region.addr), region.size, HOST_MEM_MAP_DEV,
                                             card.logicId, &dva);
        if (ret != BM_OK) {
            BM_LOG_ERROR("cannot map pool, device=" << card.phyId << " size=" << region.size << " ret=" << ret);
            return BM_ERROR;
        }
        mapped = true;
        region.deviceVa = reinterpret_cast<uint64_t>(dva);
    }
    auto ret = card.manager->RegisterMemoryRegion(region);
    registered = ret == BM_OK;
    return ret;
}
```

上层 `RegisterMemoryRegion(const TransportMemoryRegion &mr)` 收到一份只读请求。这里的参数却写成 `TransportMemoryRegion region`，按值传入。

跟两次循环就明白为什么。

| 执行时点 | 原始 mr.deviceVa | 本次副本 region.deviceVa |
| --- | --- | --- |
| 进入卡 0 的 Register | 0 | 0 |
| 卡 0 映射成功 | 0 | D0 |
| 进入卡 1 的 Register | 0 | 0 |
| 卡 1 映射成功 | 0 | D1 |

卡 0 的副本只发给卡 0 的后端。卡 1 从同一份原始请求再拿一个副本，并用自己的 `logicId` 取得 D1。整个过程中，`region.addr` 一直保留 H。

**如果这里把 `region.addr` 直接改成 D0，会发生什么？** 后面查询或注销这块池时，上层拿来的仍是 H。单卡后端需要同时知道“上层按什么地址找我”和“硬件实际用哪个地址”。所以 `addr` 与 `deviceVa` 两个字段都要保留。

### 4.6 真正的 RDMA 注册发生在哪里？

接着 `card.manager->RegisterMemoryRegion(region)` 往下走。这里选原生 [RdmaTransportManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L259) 作例子。其他协议有自己的后端，下面的 HCCP 细节只针对这条路径。

#### 4.6.1 单卡后端怎样使用上层传来的地址？

[ConvertHccpMrInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1042) 处理 DRAM 时有一行关键判断。

```cpp
addr = mr.deviceVa != 0 ? mr.deviceVa : HybmVaManager::GetInstance().TransformVa(addr, HVM_HVA, HVM_DVA);
```

上层给了 `deviceVa` 就优先使用它。没有给时，再从地址管理器查已有转换关系。回到卡 1 的例子，上层已经给了 D1，后端就用 D1 填写传给硬件的 `info.addr`。

#### 4.6.2 注册结果到底存在哪一层？

把 [单卡注册的成功路径](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L264) 摘出来。

```cpp
auto ret = ConvertHccpMrInfo(mr, info);
ret = DlHccpApi::RaRegisterMR(rdmaHandle_, &info, mrHandle);
RegMemResult result{mr.addr, (uint64_t)(ptrdiff_t)info.addr, mr.size, mrHandle, info.lkey, info.rkey};
WriteGuard lockGuard(lock_);
registerMRS_.emplace(mr.addr, result);
```

逐行看。

1. `ConvertHccpMrInfo` 把地址、长度与访问权限填写到具体后端的结构里。
2. `RaRegisterMR` 在这张卡的 RDMA 句柄上注册，得到 MR 句柄与 Key。
3. `RegMemResult` 一起保存原始地址、实际提交的地址、长度、句柄、`lkey` 和 `rkey`。
4. `registerMRS_.emplace(mr.addr, result)` 仍然用 H 作为查找键。

四张卡都成功后，原生 RDMA 示例的状态如下。K0 到 K3 表示各卡的注册结果，含后面查询访问 Key 所需的信息。

```text
多卡管理器
  registrations_[H]         记录哪几张卡映射过、注册过、当前有几个引用

卡 0 的单卡管理器
  registerMRS_[H]           H、D0、长度、句柄 0、K0
卡 1 的单卡管理器
  registerMRS_[H]           H、D1、长度、句柄 1、K1
卡 2 的单卡管理器
  registerMRS_[H]           H、D2、长度、句柄 2、K2
卡 3 的单卡管理器
  registerMRS_[H]           H、D3、长度、句柄 3、K3
```

**四个相同的 H 为什么不会互相覆盖？** 因为这里有四个单卡管理器实例，它们各自有一张 `registerMRS_` 表。用 H 去哪个实例查，决定了拿到哪张卡的结果。

这也解释了为什么多卡层能继续保持简单。它需要知道每张卡欠哪些释放动作，具体 MR 句柄和协议字段由原有单卡实现保存。上面用的是原生 RDMA 作为例子，不要把这张表的字段直接套到 URMA 或 HCOMM 的实现上。

<a id="l4-fail"></a>

### 4.7 回到开头，第二张卡失败，第一张卡怎么办？

先把失败位置说精确一点。卡 0 两步都成功。卡 1 的 `HalHostRegister` 成功，随后单卡后端的 MR 注册失败。卡 2 和卡 3 还没开始。现在暂停，先填表，别往下看回滚代码。

| 卡 | `mapped` | `registered` | 还有什么要释放？ |
| --- | --- | --- | --- |
| 0 | true | true | MR 和设备映射 |
| 1 | true | false | 仅设备映射 |
| 2 | false | false | 无 |
| 3 | false | false | 无 |

现在你能回答为什么 `Binding` 要保留两个布尔值了。卡 1 这一行仅靠“注册失败”四个字，无法判断它是否已经拿到了设备映射。

#### 4.7.1 先清理当前失败的卡，再倒着清理已成功的卡

看 [RegisterMemoryRegion 的失败分支](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L266)。

```cpp
entry.references = 0;
bool released = entry.bindings[i].Release(card, mr.addr) == BM_OK;
while (i > 0) {
    const auto &previous = cards_[--i];
    if (!ctx.Switch(previous.context) || entry.bindings[i].Release(previous, mr.addr) != BM_OK) {
        released = false;
    }
}
if (released) {
    registrations_.erase(it);
}
return BM_ERROR;
```

手工代入 `i = 1`。

1. 先把 `entry.references` 归零，这条记录不能作为一次成功注册继续复用。
2. 释放 `bindings[1]`。MR 没有注册成功，卡 1 只撤销刚才建立的映射。
3. 执行 `--i` 回到卡 0，切回卡 0 的上下文，先注销 MR，再解除卡 0 的设备映射。
4. 两张卡都清理成功，才从 `registrations_` 删除 H 的记录。对上层仍然返回注册失败。

```text
申请顺序    卡 0 映射 → 卡 0 注册 → 卡 1 映射 → 卡 1 注册失败
回滚顺序    卡 1 解映射 → 卡 0 注销 MR → 卡 0 解映射
未执行      卡 2、卡 3
```

换一个失败点。如果卡 1 连 `HalHostRegister` 都没有成功，`mapped` 和 `registered` 都为假。这时卡 1 没有资源需要释放，仍要回滚卡 0。两种场景都叫“第二张卡失败”，解除映射的次数却不同。

#### 4.7.2 注销和解除映射为什么有先后？

直接看 [Binding::Release](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L213)。

```cpp
Result MultiDeviceTransportManager::Binding::Release(const Card &card, uint64_t addr)
{
    if (registered) {
        auto ret = card.manager->UnregisterMemoryRegion(addr);
        if (ret != BM_OK) {
            BM_LOG_ERROR("cannot unregister MR, device=" << card.phyId << " ret=" << ret);
            return BM_ERROR;
        }
        registered = false;
    }
    if (mapped) {
        auto ret = DlHalApi::HalHostUnregisterEx(reinterpret_cast<void *>(addr), card.logicId, HOST_MEM_MAP_DEV);
        if (ret != BM_OK) {
            BM_LOG_ERROR("cannot unmap pool, device=" << card.phyId << " ret=" << ret);
            return BM_ERROR;
        }
        mapped = false;
    }
    return BM_OK;
}
```

如果 MR 还引用着设备地址，先解除映射就会让仍存活的 MR 失去它依赖的地址。因此 `UnregisterMemoryRegion` 失败时函数会提前返回，保留 `registered` 与尚未撤销的映射。若 MR 已注销、解映射失败，记录则变成 `registered = false`、`mapped = true`。

**清理失败时，代码保留未清事项。** 记录未删且引用为零时，普通重复注册会被拒绝。后续再次执行相应的释放路径可以根据状态继续清理。不能把这段处理讲成“一定自动重试成功”。

再问一句，这里的解映射是不是把整份 200 GiB 共享池删了？看 `HalHostUnregisterEx` 的参数，操作针对 H 在 **指定逻辑设备** 上的映射。第三讲 Provider 进程里的共享池有自己的生命周期。

#### 4.7.3 读一个单测，检查你的推导

[FailedSecondRegistrationRollsBackOnlyAcquiredResources](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1997) 把第二张卡的注册结果设成失败。

```cpp
second->registerResult = BM_ERROR;
EXPECT_EQ(manager.RegisterMemoryRegion(mr), BM_ERROR);
EXPECT_EQ(first->unregisterCalls, 1U);
EXPECT_EQ(second->unregisterCalls, 0U);
EXPECT_EQ(unmapped.size(), 2U);
```

第一张卡注销一次，第二张卡注销零次，设备映射总共撤销两次。答案是 **1、0、2**。如果你算出了 1、1、2，就回头看 `registered` 在哪一行才会变成 true。

再向外看一层。多卡管理器负责本协议下各张卡的回滚。[Compose](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L320) 负责撤销本轮此前已成功注册的其他协议。[Entity](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L264) 收到注册失败后，请求段释放刚刚创建的切片。每层处理自己拿到的资源。

### 4.8 同一份池第二次调用 Register，会再注册四次吗？

这是一道独立的问题。第三讲讲过，Provider 已经持有切片时，不能再向段申请第二份池切片。现在讨论的是传输层再次收到相同区域的注册请求。两个操作发生在不同的层次。

看 [已存在的注册记录如何处理](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L237)。

```cpp
auto [it, inserted] = registrations_.try_emplace(mr.addr);
auto &entry = it->second;
if (!inserted) {
    const auto &old = entry.region;
    if (!entry.references || old.size != mr.size || old.flags != mr.flags || old.access != mr.access ||
        old.deviceVa != mr.deviceVa) {
        BM_LOG_ERROR("conflicting registration, rank=" << rank_ << " size=" << mr.size
                                                       << " registeredSize=" << old.size);
        return BM_ERROR;
    }
    ++entry.references;
    return BM_OK;
}
```

如果 H 已存在，先确认引用仍然有效，再比对 `size`、`flags`、`access` 和输入的 `deviceVa`。全部一致才增加引用并返回。原地址上换一个长度或权限，代码会拒绝这次冲突请求。

| 操作 | 多卡层 references | 在设备侧做什么 |
| --- | ---: | --- |
| 第一次注册 H，四卡全部成功 | 1 | 分别映射、注册 |
| 相同参数再注册 H | 2 | 复用已有结果 |
| 第一次注销 H | 1 | 各卡资源继续保留 |
| 最后一次注销 H，清理全部成功 | 记录删除 | 逐卡注销 MR，释放本层持有的映射 |

可以对着 [UnregisterMemoryRegion](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L290) 看最后两行。引用大于 1 时提前返回。最后一个引用释放后，才逐卡调用 `Release`。普通最后一次注销使用 `ForEachCard` 正向遍历，前面注册失败时则倒序回滚。不要把两个顺序混在一起。

再举两个读测试时很有用的反例。

- [调用者已经传入有效 deviceVa](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2004)。两张卡的后端都收到这个地址，Binding 没有申请新映射，因此也不会额外解映射。
- [第二张卡第一次注销失败](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2014)。测试显式再次调用注销。第一张卡已完成，累计注销一次。第二张卡重试后累计调用两次。另一个[解映射失败的测试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2027)还验证了已注销的 MR 不会被重复注销。

<a id="l4-diff"></a>

### 4.9 本次 PR 究竟改了哪一段？

同事听到这里，可能会问“master 以前就支持 Provider 多卡，为什么现在又要写一套注册？”

先在 master 找到三个入口，再把它们放到同一张图里。

```text
master · 独立 Device Provider
ReserveMemorySpace
└── providerServer_->RegisterMemory(...)
    └── 原生 RDMA 专用设备对象 RdmaProviderDevice::RegisterMr
        ├── HalHostRegister
        └── RaRegisterMR

稍后的 Entity::AllocLocalMemory
└── skipStandaloneDeviceRegistration → 跳过通用设备注册

当前 · 独立 Device Provider
ReserveMemorySpace
└── 建好共享池映射

Entity::AllocLocalMemory
└── 与融合路径共用 RegisterMemoryRegion 入口
    └── Compose → MultiDevice → 每张卡的现有单卡后端
```

这张图按职责省略了服务内部的中间调用层。下面几个定位点可以直接拿来讲 diff。

| 旧位置 | 现在去哪里看 | 变化的原因 |
| --- | --- | --- |
| [Reserve 中把池交给 providerServer_](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L212) | [Reserve 处理内存段和地址范围](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L189)，[Alloc 拿到切片后交给通用注册入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L263) | 调整注册时机，让切片成为传输层一致的输入 |
| [skipStandaloneDeviceRegistration](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L305) | [公共注册条件](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L262) | 原专用注册路径移除后，独立 Device 池也要进入公共入口 |
| [RdmaProviderDevice::RegisterMr](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.cpp#L389) | [Binding::Register](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L195) 和 [RdmaTransportManager::RegisterMemoryRegion](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L259) | 逐卡建立映射和管理状态留给多卡层，RDMA 注册由单卡实现完成 |
| [旧设备对象直接获取 deviceAddr](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.cpp#L409) | [TransportMemoryRegion::deviceVa](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/common/hybm_transport_common.h#L84) → [单卡后端优先读取该字段](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1042) | 让每张卡收到与该卡对应的 DVA，同时保留同一个 HVA 查找键 |

如果只能给同事看两段代码，先看旧版 [providerServer_->RegisterMemory](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L212)，再看当前 [transportManager_->RegisterMemoryRegion](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L263)。这两行连起来就能讲清楚注册职责怎样迁移。然后再用第二张卡失败的例子说明为什么仍需要多卡层。

### 4.10 如果由你来讲这段代码

> 一个 Provider 向组里提供一份共享池。Entity 拿到一份切片，只把本地起点和长度等信息交给传输层一次。Compose 按协议分发，多卡管理器在每张可用卡的上下文里准备设备地址，再复用各卡的单卡后端完成通信注册。
>
> 同一个主机地址在不同卡上可能对应不同设备地址。多卡层跟踪每张卡拿到了哪些资源，单卡后端保存具体的注册结果。如果第二张卡已经映射但注册失败，就先撤销它的映射，再回到第一张卡注销 MR、撤销映射。卡数决定设备侧要管理多少份资源，池容量仍然只有 200 GiB。

<a id="l4-test"></a>

### 4.11 合上代码，试着回答四个问题

1. 有一份 200 GiB 池和四张卡。第一次注册成功后，`MemSlice`、`registrations_[H]`、`bindings` 元素和 `references` 各有多少？
2. 四个单卡后端都用同一个 H 查注册记录，为什么不会覆盖？DVA 和 Key 保存在谁手里？
3. 卡 0 成功，卡 1 映射成功后注册失败。分别调用几次 MR 注销和设备解映射？如果卡 1 在映射前切换上下文就失败呢？
4. 到这里 Proxy 1 是否已经知道访问 Provider 2 要用哪个 Key？还缺哪一步？

<details>
<summary>先画出每张卡的两个布尔值，再展开答案</summary>

1. 一份切片，一条注册记录，四个 Binding，引用计数为 1。这里假设走本讲的逐卡映射路径，四张卡都成功。
2. 每张卡都有自己的单卡管理器。原生 RDMA 例子中，各自的 `registerMRS_[H]` 保存实际注册地址、句柄和 Key。`Binding` 只记录映射与注册是否需要释放。
3. 若卡 1 已映射，MR 注销共一次，解映射共两次。若卡 1 在切换上下文时就失败，只有卡 0 取得过资源，正常回滚会注销一次、解映射一次。这里假设回滚自身成功。
4. 此时只是 Provider 本地完成了注册。还需要导出、交换和导入相应描述，双方匹配卡对并建立连接。下一讲先跟导出。

</details>

---

**下一讲的入口**　回到 [切片导出](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L131) 和 [实体导出](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L205)，再看 [GetPrivateData](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L308) 与 [QueryMemoryKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L333)。四张卡有四套设备信息和访问凭据，为什么对外依然是一个 rank、一份池切片？Proxy 没有池切片，又会导出什么？
