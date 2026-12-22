# PR #1949 代码串讲 · 从融合 rank 理解独立部署

**进度**　十二讲已全部收录。第十二讲附按职责复盘的路线和核查方法。

[第一讲 · 全局架构](#lesson-1)　·　[第二讲 · 初始化与对象创建](#lesson-2)　·　[A5 修复复盘](#a5-fix)　·　[第三讲 · 地址窗口与共享池](#lesson-3)　·　[HostShmPool 七函数新旧对照](#shm-pool)　·　[第四讲 · 多卡注册与回滚](#lesson-4)　·　[第五讲 · Export](#lesson-5)　·　[第六讲 · Join 与 Config Store](#lesson-6)　·　[第七讲 · Import 与 Prepare](#lesson-7)　·　[第八讲 · 多卡选卡](#lesson-8)　·　[第九讲 · Establish](#lesson-9)　·　[第十讲 · Copy 与 BatchCopy](#lesson-10)　·　[第十一讲 · 退组与异常处理](#lesson-11)　·　[第十二讲 · 整体复盘](#lesson-12)　·　[实施指南](./standalone-fusion-implementation-guide.md)　·　[下载源码对照页](https://github.com/nbbb24/tests/raw/refs/heads/main/2026-12-20/PR1949.html)

十二讲与离线导读对照 [master @ 86e4ccd5](https://gitcode.com/Ascend/memfabric_hybrid/tree/86e4ccd57361c54b5b8848861658b47199ed28c2) 和 [PR #1949 @ c27a073a](https://gitcode.com/nbbb24/memfabric_hybrid/tree/c27a073aba62ace9dae209524b3b4f52b2ee469a)。`16060613` 是修复前的 PR 快照。`d3884453` 修复初始化时的角色判断，`c337150b` 只调整配套单测。`c27a073a` 将传输初始化中的 `provider` 改名为 [`isProvider`](#is-provider)。后续每讲在本文追加，并注明所依据的代码版本。

## 怎样用这份讲义

第一次阅读先看每讲的图、问题和讲给同事听的段落。第二次下载 HTML，用浏览器打开，按阅读点对照源码。合上源码后试着回答自测，再展开参考答案。各讲共用下面的例子。代码片段按讲解顺序摘录，非连续片段省略了部分检查与日志。代码里的 … 表示省略了循环的后续处理。

| 顺序 | 主题 | 听完能解释什么 |
| --- | --- | --- |
| 01 | [全局架构](#lesson-1) | 哪些能力可以复用，哪些差异必须保留？ |
| 02 | [初始化与对象创建](#lesson-2) | 谁创建多卡管理器，谁负责创建拷贝对象？ |
| 03 | [内存申请与映射](#lesson-3) | 为什么 Proxy 没有池，也要预留地址空间？ |
| 03 补充 | [HostShmPool 逐函数对照](#shm-pool) | 两种段共享了哪些代码，哪些细节改变了？ |
| 04 | [内存注册](#lesson-4) | 同一份池为什么需要逐卡注册？ |
| 05 | [Export](#lesson-5) | 实体、切片和访问 Key 分别描述什么？ |
| 06 | [Join 与 Config Store](#lesson-6) | GM 如何识别角色并选择需要建链的成员？ |
| 07 | [Import 与 Prepare](#lesson-7) | 没有 Key 的 Proxy 为什么也能参与准备？ |
| 08 | [多卡选卡](#lesson-8) | 两端如何独立选中同一对卡？ |
| 09 | [Establish](#lesson-9) | 原生 RDMA、URMA、Host RDMA 怎样建立连接？ |
| 10 | [Copy 与 BatchCopy](#lesson-10) | 归属、可达性和实际执行协议有什么关系？ |
| 11 | [退组与异常处理](#lesson-11) | 失败后谁回收资源，谁等待完成？ |
| 12 | [整体复盘](#lesson-12) | 如何从一笔请求反查代码以及回归风险？ |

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
    …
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

**逐行读代码**　[入口检查](#l3-check) · [融合 MapSlice](#l3-mapslice) · [切片句柄与释放](#l3-id)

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

<a id="l3-check"></a>

#### 从入口的六个检查，反推后面哪行代码依赖它

在 [ReserveMemorySpace 入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L131) 设断点，先把传入的 `void **address` 想成 Entity 里 `dramGva_` 这个成员的地址。被调用者能通过 `*address` 把最终结果写回去。调用时它还没有指向任何池。

```cpp
BM_ASSERT_LOG_AND_RETURN(ValidateOptions() == BM_OK, "Failed to validate options.", BM_INVALID_PARAM);
BM_ASSERT_LOG_AND_RETURN(globalVirtualAddress_ == nullptr, "Already prepare virtual memory.", BM_NOT_INITIALIZED);
BM_ASSERT_LOG_AND_RETURN(address != nullptr, "Invalid param, address is NULL.", BM_INVALID_PARAM);
BM_ASSERT_LOG_AND_RETURN(PrepareShareMemoryFd() == BM_OK, "PrepareShareMemoryFd failed.", BM_ERROR);
BM_ASSERT_LOG_AND_RETURN(options_.rankId < options_.rankCnt,
                         "rank(" << options_.rankId << ") but total " << options_.rankCnt, BM_INVALID_PARAM);
```

为什么还没看见分配，就先有这么多判断？从后面真正要做的运算往回读。

| 代码 | 它保护的是哪一步 | 拿本例代入 |
| --- | --- | --- |
| [校验段类型、maxSize 和对齐](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L53) | 每个窗口需要合法跨度，后面要按跨度定位 | Proxy 可以 `size=0`，但此 DRAM 段的 `maxSize` 不能是 0 |
| [UINT64_MAX / maxSize](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L58) | 先用除法检查 `rankCnt × maxSize` 能否放进 64 位整数 | 如果先乘后检查，乘法可能已经溢出 |
| [角色与容量约束](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L86) | 后面只给 Provider 建池，明确指定的角色要和容量一致 | 指定 Proxy 又传 200 GiB 会被拒绝。独立网络路径还检查协议、节点身份和池长上限 |
| `globalVirtualAddress_ == nullptr` | 避免第二次预留覆盖第一次保存的地址 | 同一个段重复 Reserve 会失败，可对照[这个断言](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L138) |
| `address != nullptr` | 最后要通过 `*address` 写回结果 | 这里检查的是输出参数本身 |
| `rankId < rankCnt` | 本地窗口必须落在整个预留范围里 | 四个窗口编号 0 至 3，编号 4 已经指到范围末尾 |

另外有一个容易看错的调用。[PrepareShareMemoryFd](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L543) 检查调用方传进来的 `options_.shmFd`。未提供时它直接成功返回。如果提供了，它用 `fstat` 读长度，过小时才 `ftruncate`。Provider 稍后通过 `MapProviderShm` 取得并保存的 `localShmFd_` 是另一处状态。不要看到这个函数名就认定“共享池已经创建完成”。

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

#### 跟进 AllocReserveGva，为什么会有两个地址槽？

[地址管理器](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_va_manager.cpp#L539) 收到 `{totalSize, localSize, ...}` 后，先给本地预留长度加上设备地址预留所需的 padding，再通过 `AllocReserveLvaInner` 找本地范围。前面的 800 GiB 和 200 GiB 指调用参数，管理器内部还会考虑 padding。

```cpp
uint64_t gva = lva;
if (options.enable56BitsGva) {
    uint64_t startAddr = HYBM_56BITS_GVA_START_ADDR;
    uint64_t endAddr = HYBM_56BITS_GVA_END_ADDR;
    if (options.scene == HYBM_SCENE_TRANS) {
        startAddr = HYBM_TRANS_GVA_START_ADDR;
        endAddr = HYBM_TRANS_GVA_END_ADDR;
    }
    uint64_t upperLimit = endAddr - startAddr;
    if (options.size > upperLimit) {
        BM_LOG_ERROR("Failed to reserve size:" << options.size << ", upper limit size:" << upperLimit);
        return result;
    }

    BM_LOG_DEBUG("enable56BitsGva searching in GVA range " << VaToStr(startAddr) << "-" << VaToStr(endAddr));
    auto [freeAddr, found] = FindFreeSpace(startAddr, endAddr, options.size, HVM_GVA);
    if (!found) {
        BM_LOG_ERROR("AllocReserveGva failed: no free space found for size=" << VaToStr(options.size));
        return result;
    }
    gva = freeAddr;
}

result.va[HVM_GVA] = gva;
result.va[t] = lva;
result.size = options.size;
result.memType = options.memType;
reservedMap_[HVM_GVA][result.va[HVM_GVA]] = result;
// 启用 56 位 GVA 时 lvaSize 与 gvaSize 不一致
auto lvaResult = result;
lvaResult.size = localSize;
reservedMap_[t][lvaResult.va[t]] = lvaResult;
```

第一句先让 `gva = lva`。普通模式可以用同一数值表示两个起点。若打开 56 位模式，代码还会在另一段范围选择 `freeAddr` 给 GVA。返回时 `result.va[HVM_GVA]` 放全局起点，`result.va[t]` 放本地预留起点，这里的 `t` 是 `HVM_DVA`。`reservedMap_` 中两条记录按各自的长度保存。

这里叫 `HVM_DVA` 的槽位很容易和第四讲的每卡 DVA 混淆。看看传参就能分清。这里拿到的是窗口预留结果，没有逐卡循环，连哪张卡的 `logicId` 都没有传。第四讲 `HalHostRegister` 返回的才是指定设备访问这块池时使用的地址。

再看 [整段 mmap 失败时的代码](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L150)。即使地址管理器已经返回范围，实际映射仍可能失败，或者返回的位置和请求位置不符。代码会撤销意外建立的映射，再调 `FreeReserveGva` 释放管理器的预留记录。只处理其中之一，就可能留下另一层状态。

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

<a id="shm-pool-start"></a>

### 3.5 第二步，Provider 怎样建立共享池？

想对照两种段的旧代码，可以跳到[七个公共函数](#shm-pool)、[两组建池函数全文](#shm-pool-callers)或[Provider 文件的 30 个函数去向](#shm-pool-moves)。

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

#### 从 memfd 失败跟到文件映射，中间的 fd 归谁？

先看 [TryMapMemfd](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L213) 的后半段。

```cpp
int fd = CreateHugeMemfd(name.c_str(), size);
if (fd < 0) {
    return -1;
}
if (Map(base, size, fd, interleave) != base) {
    BM_LOG_WARN("cannot map memfd " << name << " size=" << size << " errno=" << errno << ", falling back to file");
    close(fd);
    return -1;
}
return fd;
```

`fd < 0` 表示没有取得可用的文件描述符。另一种失败是已经取得 fd，映射却没有落到请求的 `base`。这时要先关闭这次取得的 fd，再返回 -1。调用方看到负值后，才尝试文件路径。

文件路径上有三个容易跳过的动作。

1. [AcquireProviderShm](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1264) 打开目录并加排他锁，串行处理创建文件和接管遗留文件。`make_scope_guard` 在函数退出时关闭目录 fd。这个临时 fd 与留在 `localShmFd_` 里的池文件 fd 用途不同。
2. [MapFile](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L194) 的 `int &fd` 是引用。Provider 在这里传 `preallocate=false`，所以选 `ftruncate` 设置文件长度。[普通 Host SHM 段的调用](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L363) 传 true，选 `fallocate`。两条路径可以共用映射代码，同时保留这个差别。
3. 文件操作或映射失败时，`MapFile` 删除路径、关闭 fd 并把调用方的 fd 改为 -1。外层 [Reserve](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L175) 再回收窗口。文件、内核映射和地址管理器里的记录各自有清理位置。

还有一个 `interleave` 参数。[Provider 的条件](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1284) 在启用 Device RDMA 且没有设置性能模式标志时请求 NUMA 交织。[HostShmPool::Map](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L238) 会先查线程已有的内存策略。已有显式策略时沿用它，只有合适时才在允许的 NUMA 节点间临时请求交织。映射完成还要恢复线程策略。若恢复失败，即使 mmap 成功也会尝试撤销映射并报告失败。不能仅凭传了 true 就判断物理页实际按某种分布落下去了。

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

#### 再看一眼那句剩余容量检查

```cpp
const auto limit = provider ? options_.size : options_.maxSize;
if (size % HYBM_LARGE_PAGE_SIZE != 0UL || allocatedSize_ > limit || size > limit - allocatedSize_) {
    BM_LOG_ERROR("invalid allocate size: " << size << ", used " << allocatedSize_ << " of " << limit);
    return BM_INVALID_PARAM;
}
```

假设上限为 200 GiB，已用 160 GiB，再申请 64 GiB。先检查 `allocatedSize_ > limit`，成立时短路返回，避免无符号减法下溢。否则安全算出还有 40 GiB，再比较 `64 > 40`。这里的演算用于理解共用检查。对于已经持有切片的 Provider，前面的单池限制会更早拒绝第二次申请。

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

<a id="l3-mapslice"></a>

#### 如果走融合路径，MapSlice 具体比 Provider 多干了什么？

把 [MapSlice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L570) 和上面的 Provider 分支并排打开。沿普通融合的 Device RDMA 非零申请往下读。

```cpp
mapped = AllocMemory(sliceAddr, lvOffset, size, allocMethod);
if (mapped == MAP_FAILED) {
    BM_LOG_ERROR("Failed to alloc size:" << size << " addr:" << sliceAddr << " mapped:" << mapped
                                         << " error:" << errno << ", " << SafeStrError(errno));
    return BM_ERROR;
}
if (options_.shmFd < 0) {
    LvaShmReservePhysicalMemory(mapped, size);
}
```

```cpp
bool offloadReg = (options_.scene == HYBM_SCENE_OFFLOAD) && (options_.dataOpType & HYBM_DOP_TYPE_HOST_URMA);
bool needReg = options_.dataOpType & (HYBM_DOP_TYPE_DEVICE_TRANSPORT_MASK | HYBM_DOP_TYPE_MTE);
bool needDeviceMapping = needReg || offloadReg;
if (needDeviceMapping) {
    auto ret = DlHalApi::HalHostRegister(mapped, size, HOST_MEM_MAP_DEV, logicDeviceId_, &dva);
    if (ret != BM_OK) {
        BM_LOG_ERROR("register host va failed, ret:" << ret);
        FreeAllocatedMemory(mapped, size, allocMethod);
        return BM_ERROR;
    }
}
int ret = HybmVaManager::GetInstance().AddVaInfo({gva, (uint64_t)dva, (uint64_t)mapped, size, HYBM_MEM_TYPE_HOST});
```

- `mapped` 是引用输出。[AllocMemory](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L631) 根据地址、大小、文件偏移与配置尝试映射。满足条件时先尝试 1 GiB 大页，随后有其他大页、特定 56 位场景的 HAL 分配和受开关或场景限制的普通页路径。`allocMethod` 记录实际用的分配方式，释放时要与取得方式配对。
- 没有传入共享文件时，[LvaShmReservePhysicalMemory](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L199) 按大页步长写入，并触碰最后一个字节。这一步触发对映射页的实际访问。普通模式 Reserve 时的 `PROT_NONE` 窗口不能直接这样写。
- `needDeviceMapping` 成立时，段已经知道本地逻辑设备号，调用 `HalHostRegister` 得到 DVA，再把 GVA、DVA、实际映射地址一起交给 `AddVaInfo`。[登记失败](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L620) 时，先按取得状态撤销设备映射，再释放本次分配。
- 回到 Provider，它早已有了共享池。[Provider 的 AddVaInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L237) 把 DVA 槽填成 0，因为一个槽无法表达后续所有卡分别返回的地址。逐卡映射留到第四讲的 Binding。

因此评审时听到“为什么不把两个分支全部合并”，可以先问这一刻谁拥有映射、谁知道设备号。共用检查和切片构造很自然，强行把两边都送进 `MapSlice` 就会改变 Provider 已经建好池的前提。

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
    if (ret != 0) {
        BM_LOG_ERROR("register memory region allocate failed: " << ret << ", info: " << info);
        auto res = segment->ReleaseSliceMemory(realSlice);
        if (res != BM_OK) {
            BM_LOG_ERROR("failed to release slice memory: " << res);
        }
        return ret;
    }
}
```

这几行可以直接用来回答评审时经常碰到的问题。

**刚才 AddVaInfo 已经登记过一次了，为什么这里又要 RegisterMemoryRegion？**

| 调用 | 接收者 | 要解决的问题 |
| --- | --- | --- |
| `AddVaInfo` | `HybmVaManager` | 这段 GVA 与当前进程的哪块内存对应？ |
| `RegisterMemoryRegion` | `transportManager_` | 怎样让选定的传输设备访问这块内存？ |

第二步传入的 `info.addr` 来自 `realSlice->vAddress_`。如果传输注册失败，[错误分支](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L264) 会请求段释放刚创建的切片，随后把注册错误返回上层。至于四张卡各自要保存什么，我们第四讲再拆。

<a id="l3-id"></a>

#### 给上层返回的 slice，为什么不能直接当作池地址？

顺着 [realSlice->ConvertToId()](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L256) 跟进 [MemSlice::ConvertToId](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_mem_slice.cpp#L30)。

```cpp
SliceIdUnion idUnion{};
idUnion.detail.magic_ = magic_;
idUnion.detail.index_ = index_;
idUnion.detail.memType_ = memType_;
idUnion.detail.memPageTblType_ = memPageTblType_;
idUnion.detail.reserved = 0;
return idUnion.address;
```

`realSlice` 是段里保存的 C++ 对象。`slice` 是交给 C 接口的句柄，编码了标记、索引、内存类型和页表类型。看到返回的成员叫 `address` 很容易误会。这里装入的是 ID 的各部分，创建时根本没有把 `vAddress_` 填进去。

第五讲拿这个句柄导出时，[GetMemSlice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L310) 先解出索引查 `slices_`，再用 `ValidateId` 比较完整 ID。找到正确对象后才能读取真正的 GVA、HVA 和长度。这也解释了为什么 `slices_.emplace` 不是可省的记录动作。

#### 注册失败后，释放一份切片和释放整份池分别做什么？

在 [ReleaseSliceMemory](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L755) 看三个动作。

```cpp
if (slice->size_ != 0U) {
    HybmVaManager::GetInstance().RemoveOneVaInfo(slice->vAddress_, HVM_HVA);
}
exportMap_.erase(slice->index_);
slices_.erase(pos);
```

`RemoveOneVaInfo` 删掉地址管理器里的对应关系，`exportMap_.erase` 丢弃旧描述，`slices_.erase` 让这个索引不再指向旧对象。不要从这几行推断整个共享池已经被解除映射，也不要假设这些行重置了所有分配计数。

继续看 [FreeMemory](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L501)。它清理切片和导入映射，判断 Provider 池是否落在整段预留范围内。范围内的映射可随普通模式的整段 `munmap` 一起撤销，范围外的池要单独处理。随后清理池文件、关闭 fd、释放地址管理器记录。这样才能区分“这份切片失效”和“整个段被拆掉”这两个时点。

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

<a id="shm-pool"></a>

### 第三讲补充 · HostShmPool 的七个函数从哪里来？

**先把两个名字分清。** 假设同机的 Provider 0 建池，Proxy 1 要打开它。独立部署使用 Device RDMA 并显式开启 HOST_SHM 时，两端的 DRAM 段都选 `HybmConnBasedSegment`。见 [SelectDramSegmentKind](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_mem_segment.cpp#L155)，独立非 SDMA 分支在 `hasHostShm` 判断之前返回。换到融合部署的普通 HOST_SHM 路径，才会看到另一个类 `HybmHostShmSegment`。两种段都要建池、打开文件、做映射，所以它们共享 `HostShmPool` 这组静态函数。

原来的 `hybm_conn_based_provider.cpp` 就在实现 `HybmConnBasedSegment` 的成员。读删除行时分两步看，先找仍由这个类保存的状态，再看哪些操作进入了 `hybm_host_shm_util.cpp`。下文把前者简称为 **ConnBased**，把另一种段简称为 **HostShm**。

```text
本地建池    TryMapMemfd ── 成功 ──→ Map 已完成，调用者保存 fd
                │ 禁用或失败
                ↓
            Directory → 各段拼文件名 → CreateFile → MapFile → Map
                                        ↑
                           ConnBased 还会先锁目录

同机导入    memfd 走 MemfdPath → OpenPeer → 各段校验并映射
            具名文件按段分开
              HostShm   → GetShmFilePath → OpenPeer
              ConnBased → OpenLocalProviderPool → OpenProviderShm
```

**怎么读**　只准备讲解时，先读表格和每节结论。逐行核查时，展开旧代码和新调用方。源代码取自讲义使用的 `86e4ccd5 → c27a073a`。另核对了 `4865ec37 → 9029d959`，本节对比的七个实现和相关建池、打开函数内容一致，行号以讲义版本为准。本文的“等价”指所列分支的源码行为，未运行故障注入或性能测试。

| 新函数 | 旧 ConnBased | 旧 HostShm | 核对结果 |
| --- | --- | --- | --- |
| [1 · Directory](#shm-pool-1) | GetProviderShmFilePath、AcquireProviderShm | GetShmFilePath | 目录选择等价，保留各自命名 |
| [2 · MemfdPath](#shm-pool-2) | GetProviderMemfdPath | OpenImportedShmFd 内拼接 | 路径等价，入参改成 pid 和 fd |
| [3 · OpenPeer](#shm-pool-3) | OpenProviderMemfd 的重试循环 | OpenImportedShmFd 的重试循环 | HostShm 最后一次失败少等 10 ms，等待方式和日志也变了 |
| [4 · CreateFile](#shm-pool-4) | OpenAndLockLocalShm、CleanupStaleLocalShm、AcquireProviderShm | MapLocalShm 的建文件部分 | 合并成两轮循环，保留清理时对 ENOENT 的不同处理 |
| [5 · MapFile](#shm-pool-5) | MapProviderShm 的具名文件分支 | MapLocalShm 的具名文件分支 | 保留分配策略，HostShm 失败清理顺序调整 |
| [6 · TryMapMemfd](#shm-pool-6) | CreateProviderMemfd、MapProviderShm | TryMapLocalMemfdHuge、MapLocalShm | 开关内移，返回 fd，状态回到调用者 |
| [7 · Map](#shm-pool-7) | MapInterleavedProviderShm 和普通 mmap | 两处普通 mmap | 普通映射合并，原 NUMA 分支保留 |

[两边的完整建池入口，新旧四个函数](#shm-pool-callers)　·　[旧 Provider 文件的 30 个函数去了哪里](#shm-pool-moves)　·　[讲给同事听和自测](#shm-pool-recap)

源码摘自 MemFabric_Hybrid，Copyright (c) Huawei Technologies Co., Ltd. 2025-2025. All rights reserved. 适用 [Mulan PSL v2](http://license.coscl.org.cn/MulanPSL2)，各代码块附原文件和起始行。

<a id="shm-pool-1"></a>

#### 1 · Directory 只选目录，谁决定文件名？

两边都要在 `/dev/hugepages` 和 `/dev/shm` 中二选一。传进来的布尔值已经表示选哪一个，探测大页是否可用仍由调用方完成。

<details>
<summary>展开旧实现 · 两套常量和完整路径函数</summary>

**旧 ConnBased 的三个常量**　[hybm_conn_based_provider.cpp L53–55](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L53)

```cpp
constexpr const char *HOST_PROVIDER_HUGEPAGE_DIR = "/dev/hugepages";
constexpr const char *HOST_PROVIDER_FALLBACK_DIR = "/dev/shm";
constexpr const char *HOST_PROVIDER_SHM_NAME = "/memfabric_hybrid_provider";
```

**旧 ConnBased 按节点身份取名**　[hybm_conn_based_provider.cpp L76–84](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L76)

```cpp
std::string HybmConnBasedSegment::GetProviderShmFilePath(bool useHugetlbfs) const noexcept
{
    const char *baseDir = useHugetlbfs ? HOST_PROVIDER_HUGEPAGE_DIR : HOST_PROVIDER_FALLBACK_DIR;
    // 后缀为节点身份哈希的 16 位小写十六进制：身份相同则池路径相同。
    char suffix[17] = {0};
    (void)std::snprintf(suffix, sizeof(suffix), "%016llx",
                        static_cast<unsigned long long>(IdentityHash(selfIdentity_)));
    return std::string(baseDir) + HOST_PROVIDER_SHM_NAME + "_" + suffix;
}
```

**旧 AcquireProviderShm 也要选同一个目录**　[hybm_conn_based_provider.cpp L772](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L772)

```cpp
    const char *dir = useHugetlbfs_ ? HOST_PROVIDER_HUGEPAGE_DIR : HOST_PROVIDER_FALLBACK_DIR;
```

**旧 HostShm 的两个目录**　[hybm_host_shm_segment.cpp L38–39](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L38)

```cpp
constexpr const char *HOST_SHM_HUGEPAGE_DIR = "/dev/hugepages";
constexpr const char *HOST_SHM_FALLBACK_DIR = "/dev/shm";
```

**旧 HostShm 的两个重载**　[hybm_host_shm_segment.cpp L353–362](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L353)

```cpp
std::string HybmHostShmSegment::GetShmFilePath(uint32_t rankId) const noexcept
{
    return GetShmFilePath(rankId, useHugetlbfs_);
}

std::string HybmHostShmSegment::GetShmFilePath(uint32_t rankId, bool useHugetlbfs) const noexcept
{
    const char *baseDir = useHugetlbfs ? HOST_SHM_HUGEPAGE_DIR : HOST_SHM_FALLBACK_DIR;
    return std::string(baseDir) + "/memfabric_hybrid_" + std::to_string(rankId);
}
```

</details>

**util 中原本就有这两个目录**　[hybm_host_shm_util.cpp L37–38](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L37)

```cpp
constexpr const char *HUGETLBFS_DIR = "/dev/hugepages";
constexpr const char *SHM_FALLBACK_DIR = "/dev/shm";
```

**新公共函数**　[hybm_host_shm_util.cpp L131–134](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L131)

```cpp
const char *HostShmPool::Directory(bool huge) noexcept
{
    return huge ? HUGETLBFS_DIR : SHM_FALLBACK_DIR;
}
```

<details>
<summary>展开新调用方 · 对比节点身份后缀和 rank 后缀</summary>

**Provider 文件名前缀**　[hybm_conn_based_segment.cpp L809](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L809)

```cpp
constexpr const char *HOST_PROVIDER_SHM_NAME = "/memfabric_hybrid_provider";
```

**新 ConnBased**　[hybm_conn_based_segment.cpp L830–838](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L830)

```cpp
std::string HybmConnBasedSegment::GetProviderShmFilePath(bool useHugetlbfs) const noexcept
{
    const char *baseDir = HostShmPool::Directory(useHugetlbfs);
    // 后缀为节点身份哈希的 16 位小写十六进制：身份相同则池路径相同。
    char suffix[17] = {0};
    (void)std::snprintf(suffix, sizeof(suffix), "%016llx",
                        static_cast<unsigned long long>(IdentityHash(selfIdentity_)));
    return std::string(baseDir) + HOST_PROVIDER_SHM_NAME + "_" + suffix;
}
```

**新 AcquireProviderShm 取目录**　[hybm_conn_based_segment.cpp L1267](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1267)

```cpp
    const char *dir = HostShmPool::Directory(useHugetlbfs_);
```

**新 HostShm**　[hybm_host_shm_segment.cpp L337–346](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L337)

```cpp
std::string HybmHostShmSegment::GetShmFilePath(uint32_t rankId) const noexcept
{
    return GetShmFilePath(rankId, useHugetlbfs_);
}

std::string HybmHostShmSegment::GetShmFilePath(uint32_t rankId, bool useHugetlbfs) const noexcept
{
    const char *baseDir = HostShmPool::Directory(useHugetlbfs);
    return std::string(baseDir) + "/memfabric_hybrid_" + std::to_string(rankId);
}
```

</details>

**结论 · 选目录的行为等价。** 例如同样传 `false`，HostShm 的 rank 3 得到 `/dev/shm/memfabric_hybrid_3`。Provider 得到 `/dev/shm/memfabric_hybrid_provider_` 加 16 位小写十六进制节点身份哈希。`suffix[17]` 留一位给字符串结束符。节点身份、格式串 `%016llx` 和前缀都还在 ConnBased。Provider 创建文件时锁哪个目录也没有变。

[回到七个函数的对照表](#shm-pool)　·　[下一个函数](#shm-pool-2)

<a id="shm-pool-2"></a>

#### 2 · MemfdPath 怎样让另一个进程找到匿名池？

假设 Provider 的 PID 为 1234，它创建的 memfd 编号是 7。Proxy 进程里编号 7 的文件可以完全不同。Proxy 要用 Provider 导出的两个数字拼出 `/proc/1234/fd/7`，再将它打开，拿到自己进程里的 fd。

<details>
<summary>展开旧实现 · 一个独立函数和一处内联拼接</summary>

**旧 ConnBased 的拼接函数**　[hybm_conn_based_provider.cpp L123–126](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L123)

```cpp
std::string GetProviderMemfdPath(const HostExportInfo &info)
{
    return "/proc/" + std::to_string(info.memfdPid) + "/fd/" + std::to_string(info.memfdFd);
}
```

**旧 ConnBased 获取池路径**　[hybm_conn_based_provider.cpp L238–244](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L238)

```cpp
std::string HybmConnBasedSegment::GetLocalProviderPoolPath(const HostExportInfo &info) const noexcept
{
    if (IsProviderMemfdImport(info)) {
        return GetProviderMemfdPath(info);
    }
    return GetProviderShmFilePath(useHugetlbfs_);
}
```

**旧 HostShm 选择路径的完整分支**　[hybm_host_shm_segment.cpp L508–514](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L508)

```cpp
    // memfd 无文件系统路径，经 /proc/<pid>/fd/<fd> 打开对端的 memfd 引用同一块共享大页内存
    std::string shmPath;
    if (remoteUseMemfd && remotePid > 0 && remoteFd >= 0) {
        shmPath = "/proc/" + std::to_string(remotePid) + "/fd/" + std::to_string(remoteFd);
    } else {
        shmPath = GetShmFilePath(rankId, remoteUseHugetlbfs);
    }
```

</details>

**新公共函数**　[hybm_host_shm_util.cpp L136–139](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L136)

```cpp
std::string HostShmPool::MemfdPath(int pid, int fd)
{
    return "/proc/" + std::to_string(pid) + "/fd/" + std::to_string(fd);
}
```

<details>
<summary>展开新调用方 · 哪些条件仍然由段来判断</summary>

**新 ConnBased 获取池路径**　[hybm_conn_based_segment.cpp L908–914](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L908)

```cpp
std::string HybmConnBasedSegment::GetLocalProviderPoolPath(const HostExportInfo &info) const noexcept
{
    if (IsProviderMemfdImport(info)) {
        return HostShmPool::MemfdPath(info.memfdPid, info.memfdFd);
    }
    return GetProviderShmFilePath(useHugetlbfs_);
}
```

**新 HostShm 选择路径的完整分支**　[hybm_host_shm_segment.cpp L397–403](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L397)

```cpp
    // memfd 无文件系统路径，经 /proc/<pid>/fd/<fd> 打开对端的 memfd 引用同一块共享大页内存
    std::string shmPath;
    if (remoteUseMemfd && remotePid > 0 && remoteFd >= 0) {
        shmPath = HostShmPool::MemfdPath(remotePid, remoteFd);
    } else {
        shmPath = GetShmFilePath(rankId, remoteUseHugetlbfs);
    }
```

</details>

**结论 · 路径拼接等价。** 旧函数从 `HostExportInfo` 读两个字段，新函数直接接收两个整数。HostShm 的 `remoteUseMemfd && remotePid > 0 && remoteFd >= 0` 仍保留，条件不满足就拼具名文件路径。ConnBased 依然用 `IsProviderMemfdImport` 做选择。完整打开函数紧接在下一节。

[回到七个函数的对照表](#shm-pool)　·　[下一个函数](#shm-pool-3)

<a id="shm-pool-3"></a>

#### 3 · OpenPeer 打开失败时到底等多久？

先区分打开文件、读取属性和保存 fd。两边只有打开和重试流程相同。ConnBased 要知道池有多大、是哪一个文件，HostShm 要按 rank 复用已打开的 fd。

<details>
<summary>展开旧 ConnBased · OpenProviderMemfd 完整函数和重试常量</summary>

**旧重试常量**　[hybm_conn_based_provider.cpp L119–120](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L119)

```cpp
constexpr uint32_t HOST_PROVIDER_MEMFD_OPEN_RETRY_TIMES = 100U;
constexpr uint32_t HOST_PROVIDER_MEMFD_OPEN_RETRY_INTERVAL_US = 10000U;
```

**旧 ConnBased 打开 memfd 并读取属性**　[hybm_conn_based_provider.cpp L129–159](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L129)

```cpp
Result HybmConnBasedSegment::OpenProviderMemfd(const HostExportInfo &info, ProviderShmFile &file) noexcept
{
    const std::string memfdPath = GetProviderMemfdPath(info);
    // ENOENT 通常是 provider 刚拉起尚未就绪，短暂重试；权限等其它错误不重试。
    for (uint32_t attempt = 0; attempt < HOST_PROVIDER_MEMFD_OPEN_RETRY_TIMES; attempt++) {
        const int fd = open(memfdPath.c_str(), O_RDWR);
        if (fd >= 0) {
            struct stat fileStat {};
            if (fstat(fd, &fileStat) != 0) {
                BM_LOG_ERROR("Failed to stat provider memfd " << memfdPath << " error:" << errno);
                close(fd);
                return BM_ERROR;
            }
            file.fd = fd;
            file.mapSize = std::min(static_cast<uint64_t>(fileStat.st_size), options_.maxSize);
            file.dev = fileStat.st_dev;
            file.ino = fileStat.st_ino;
            return BM_OK;
        }
        const int err = errno;
        if (err != ENOENT || attempt + 1 == HOST_PROVIDER_MEMFD_OPEN_RETRY_TIMES) {
            BM_LOG_ERROR("Failed to open provider memfd " << memfdPath << " providerRank:" << info.rankId
                                                          << " error:" << err << " " << SafeStrError(err)
                                                          << ". provider and proxy must share one PID namespace"
                                                             " and run as the same uid.");
            return BM_ERROR;
        }
        usleep(HOST_PROVIDER_MEMFD_OPEN_RETRY_INTERVAL_US);
    }
    return BM_ERROR;
}
```

</details>

<details>
<summary>展开旧 HostShm · OpenImportedShmFd 完整函数和重试常量</summary>

**旧文件级常量**　[hybm_host_shm_segment.cpp L40–41](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L40)

```cpp
constexpr uint32_t HOST_SHM_IMPORT_OPEN_RETRY_TIMES = 50U;
constexpr uint32_t HOST_SHM_IMPORT_OPEN_RETRY_INTERVAL_US = 10000U;
```

**旧 HostShm 打开并缓存 fd**　[hybm_host_shm_segment.cpp L491–533](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L491)

```cpp
int HybmHostShmSegment::OpenImportedShmFd(uint32_t rankId) noexcept
{
    auto fdIt = importedShmFds_.find(rankId);
    if (fdIt != importedShmFds_.end()) {
        return fdIt->second;
    }
    bool remoteUseHugetlbfs = useHugetlbfs_;
    bool remoteUseMemfd = false;
    int32_t remotePid = 0;
    int32_t remoteFd = -1;
    auto flagIt = importedSources_.find(rankId);
    if (flagIt != importedSources_.end()) {
        remoteUseHugetlbfs = flagIt->second.useHugetlbfs;
        remoteUseMemfd = flagIt->second.useMemfd;
        remotePid = flagIt->second.pid;
        remoteFd = flagIt->second.fd;
    }
    // memfd 无文件系统路径，经 /proc/<pid>/fd/<fd> 打开对端的 memfd 引用同一块共享大页内存
    std::string shmPath;
    if (remoteUseMemfd && remotePid > 0 && remoteFd >= 0) {
        shmPath = "/proc/" + std::to_string(remotePid) + "/fd/" + std::to_string(remoteFd);
    } else {
        shmPath = GetShmFilePath(rankId, remoteUseHugetlbfs);
    }
    constexpr uint32_t extendedRetryTimes = 100U;
    for (uint32_t attempt = 0U; attempt < extendedRetryTimes; ++attempt) {
        int fd = open(shmPath.c_str(), O_RDWR, S_IRUSR | S_IWUSR);
        if (fd >= 0) {
            importedShmFds_[rankId] = fd;
            return fd;
        }
        if (errno != ENOENT) {
            BM_LOG_ERROR("Failed to open imported shm file " << shmPath << " rank:" << rankId << " error:" << errno
                                                             << " " << SafeStrError(errno));
            return -1;
        }
        std::this_thread::sleep_for(std::chrono::microseconds(HOST_SHM_IMPORT_OPEN_RETRY_INTERVAL_US));
    }
    BM_LOG_ERROR("Imported shm file not ready after retry "
                 << shmPath << " rank:" << rankId << " retries:" << extendedRetryTimes << " interval(us):"
                 << HOST_SHM_IMPORT_OPEN_RETRY_INTERVAL_US << " last error:" << errno << " " << SafeStrError(errno));
    return -1;
}
```

</details>

**新公共函数**　[hybm_host_shm_util.cpp L141–158](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L141)

```cpp
int HostShmPool::OpenPeer(const std::string &path, uint32_t rank) noexcept
{
    constexpr uint32_t attempts = 100;
    constexpr uint32_t intervalUs = 10000;
    for (uint32_t i = 0; i < attempts; ++i) {
        int fd = open(path.c_str(), O_RDWR);
        if (fd >= 0) {
            return fd;
        }
        if (errno != ENOENT || i + 1 == attempts) {
            break;
        }
        usleep(intervalUs);
    }
    BM_LOG_ERROR("cannot open peer pool " << path << " rank=" << rank << " errno=" << errno << " "
                                          << SafeStrError(errno));
    return -1;
}
```

<details>
<summary>展开新调用方 · 读取属性和缓存 fd 的代码都还在</summary>

**新 ConnBased 打开 memfd**　[hybm_conn_based_segment.cpp L872–877](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L872)

```cpp
Result HybmConnBasedSegment::OpenProviderMemfd(const HostExportInfo &info, ProviderShmFile &file) noexcept
{
    const auto path = HostShmPool::MemfdPath(info.memfdPid, info.memfdFd);
    file.fd = HostShmPool::OpenPeer(path, info.rankId);
    return file.fd < 0 ? BM_ERROR : file.ReadMetadata(path, options_.maxSize);
}
```

**新 ConnBased 读取元数据**　[hybm_conn_based_segment.cpp L858–870](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L858)

```cpp
Result HybmConnBasedSegment::ProviderShmFile::ReadMetadata(const std::string &path, uint64_t maxSize) noexcept
{
    struct stat info {};
    if (fstat(fd, &info) != 0) {
        BM_LOG_ERROR("cannot stat provider shm " << path << " errno=" << errno);
        close(std::exchange(fd, -1));
        return BM_ERROR;
    }
    mapSize = std::min(static_cast<uint64_t>(info.st_size), maxSize);
    dev = info.st_dev;
    ino = info.st_ino;
    return BM_OK;
}
```

**新 HostShm 打开并缓存 fd**　[hybm_host_shm_segment.cpp L380–409](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L380)

```cpp
int HybmHostShmSegment::OpenImportedShmFd(uint32_t rankId) noexcept
{
    auto fdIt = importedShmFds_.find(rankId);
    if (fdIt != importedShmFds_.end()) {
        return fdIt->second;
    }
    bool remoteUseHugetlbfs = useHugetlbfs_;
    bool remoteUseMemfd = false;
    int32_t remotePid = 0;
    int32_t remoteFd = -1;
    auto flagIt = importedSources_.find(rankId);
    if (flagIt != importedSources_.end()) {
        remoteUseHugetlbfs = flagIt->second.useHugetlbfs;
        remoteUseMemfd = flagIt->second.useMemfd;
        remotePid = flagIt->second.pid;
        remoteFd = flagIt->second.fd;
    }
    // memfd 无文件系统路径，经 /proc/<pid>/fd/<fd> 打开对端的 memfd 引用同一块共享大页内存
    std::string shmPath;
    if (remoteUseMemfd && remotePid > 0 && remoteFd >= 0) {
        shmPath = HostShmPool::MemfdPath(remotePid, remoteFd);
    } else {
        shmPath = GetShmFilePath(rankId, remoteUseHugetlbfs);
    }
    int fd = HostShmPool::OpenPeer(shmPath, rankId);
    if (fd >= 0) {
        importedShmFds_[rankId] = fd;
    }
    return fd;
}
```

</details>

**按一次失败推演。** 假设每次 `open` 都返回 `ENOENT`。旧 HostShm 虽然在文件顶部定义了 `50U`，循环实际使用函数内的 `extendedRetryTimes = 100U`。不要把这次修改讲成 50 次增加到 100 次。

| 行为 | 旧 ConnBased 的 memfd | 旧 HostShm | 新 OpenPeer |
| --- | --- | --- | --- |
| 最多调用 open | 100 次 | 100 次 | 100 次 |
| 连续 ENOENT 的等待 | 99 次 usleep | 100 次 sleep_for | 99 次 usleep |
| 按 10 ms 计算的名义等待，不计系统调用和调度 | 990 ms | 1000 ms | 990 ms |
| 其他错误，如 EACCES | 立即失败 | 立即失败 | 立即失败 |
| 成功以后 | fstat，取 mapSize、dev、ino | 按 rank 缓存 fd | 返回 fd，左边的动作由调用方完成 |

**结论 · HostShm 的等待行为有小改动。** `i + 1 == attempts` 成立时提前跳出，省去最后一次无意义的等待。旧 HostShm 调用 `open` 多传的文件权限参数在这里没有创建文件时用不到。ConnBased 的原错误日志有 PID 命名空间和用户身份提示，公共错误日志只保留路径、rank 和错误信息。新 `ReadMetadata` 在 `fstat` 失败时关闭 fd 并将成员重置为 −1。

**别把另一种重试算进来。** [ConnBased 打开具名池](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L879) 仍然在两个目录之间查找，最多 50 轮，轮间 2 秒。它还要处理文件存在但大小暂时为 0 的情况。HostShm 的具名文件和 memfd 都能走 `OpenPeer`。

[回到七个函数的对照表](#shm-pool)　·　[下一个函数](#shm-pool-4)

<a id="shm-pool-4"></a>

#### 4 · CreateFile 同名文件已经存在，能直接删吗？

不能直接删。旧进程可能还持有池文件的锁。先用 `O_CREAT | O_EXCL` 尝试独占创建，若同名文件已存在，再打开旧文件并尝试获取非阻塞排他锁。拿不到锁就失败，拿到才能删除旧路径并再创建一次。

旧 HostShm 的建池代码跨越第 4、5、6、7 节。下面按职责给出连续代码段，需要从函数签名一直看到最后一个大括号时，跳到[建池入口全文](#shm-pool-callers)。

<details>
<summary>展开旧 ConnBased · 创建加锁、清理残留、目录锁三个完整函数</summary>

**旧文件创建和加锁**　[hybm_conn_based_provider.cpp L683–700](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L683)

```cpp
Result HybmConnBasedSegment::OpenAndLockLocalShm(const std::string &shmPath, int &fd) noexcept
{
    fd = open(shmPath.c_str(), O_CREAT | O_EXCL | O_RDWR, S_IRUSR | S_IWUSR);
    if (fd < 0) {
        if (errno == EEXIST) {
            return BM_NOT_INITIALIZED;
        }
        BM_LOG_ERROR("Failed to create provider shm " << shmPath << " error:" << errno << " " << SafeStrError(errno));
        return BM_ERROR;
    }
    if (flock(fd, LOCK_EX | LOCK_NB) != 0) {
        BM_LOG_ERROR("Failed to lock provider shm " << shmPath << " error:" << errno << " " << SafeStrError(errno));
        close(fd);
        fd = -1;
        return BM_ERROR;
    }
    return BM_OK;
}
```

**旧残留清理**　[hybm_conn_based_provider.cpp L702–724](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L702)

```cpp
bool HybmConnBasedSegment::CleanupStaleLocalShm(const std::string &shmPath) noexcept
{
    int staleFd = open(shmPath.c_str(), O_RDWR);
    if (staleFd < 0) {
        if (errno == ENOENT) {
            return true;
        }
        BM_LOG_ERROR("Failed to open existing provider shm " << shmPath << " error:" << errno);
        return false;
    }
    if (flock(staleFd, LOCK_EX | LOCK_NB) != 0) {
        close(staleFd);
        BM_LOG_ERROR("Provider shm " << shmPath << " is in use, error:" << errno);
        return false;
    }
    if (unlink(shmPath.c_str()) != 0 && errno != ENOENT) {
        close(staleFd);
        BM_LOG_ERROR("Failed to cleanup stale provider shm " << shmPath << " error:" << errno);
        return false;
    }
    close(staleFd);
    return true;
}
```

**旧目录锁与创建重试**　[hybm_conn_based_provider.cpp L769–791](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L769)

```cpp
Result HybmConnBasedSegment::AcquireProviderShm(const std::string &shmPath) noexcept
{
    // Serialize creation and stale-file takeover before the new inode has its own lock.
    const char *dir = useHugetlbfs_ ? HOST_PROVIDER_HUGEPAGE_DIR : HOST_PROVIDER_FALLBACK_DIR;
    const int dirFd = open(dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (dirFd < 0) {
        BM_LOG_ERROR("Failed to open provider shm directory " << dir << ", errno:" << errno);
        return BM_ERROR;
    }
    auto guard = make_scope_guard(dirFd, [](int fd) { close(fd); });
    if (flock(dirFd, LOCK_EX) != 0) {
        BM_LOG_ERROR("Failed to lock provider shm directory " << dir << ", errno:" << errno);
        return BM_ERROR;
    }
    auto ret = OpenAndLockLocalShm(shmPath, localShmFd_);
    if (ret != BM_NOT_INITIALIZED) {
        return ret;
    }
    if (!CleanupStaleLocalShm(shmPath)) {
        return BM_ERROR;
    }
    return OpenAndLockLocalShm(shmPath, localShmFd_);
}
```

</details>

<details>
<summary>展开旧 HostShm · MapLocalShm 从选择目录到成功持锁的完整分支</summary>

**旧 HostShm 使用局部 lambda 加锁**　[hybm_host_shm_segment.cpp L401–450](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L401)

```cpp
    useHugetlbfs_ = TryHugetlbfsAvailable();
    auto shmPath = GetShmFilePath(options_.rankId);
    BM_LOG_INFO("MapLocalShm start: rankId=" << options_.rankId << " size=" << options_.size
                                             << " useHugetlbfs=" << useHugetlbfs_ << " shmPath=" << shmPath);
    auto openAndLockLocalShm = [&shmPath]() noexcept -> int {
        int shmFd = open(shmPath.c_str(), O_CREAT | O_EXCL | O_RDWR, S_IRUSR | S_IWUSR);
        if (shmFd < 0) {
            return -1;
        }
        if (flock(shmFd, LOCK_EX | LOCK_NB) != 0) {
            auto lockErr = errno;
            close(shmFd);
            errno = lockErr;
            return -1;
        }
        return shmFd;
    };

    localShmFd_ = openAndLockLocalShm();
    if (localShmFd_ < 0 && errno == EEXIST) {
        BM_LOG_INFO("Local shm file already exists, trying cleanup: " << shmPath);
        int staleShmFd = open(shmPath.c_str(), O_RDWR);
        if (staleShmFd < 0) {
            BM_LOG_ERROR("Failed to open existing shm file " << shmPath << " error:" << errno << " "
                                                             << SafeStrError(errno));
            return BM_ERROR;
        }
        if (flock(staleShmFd, LOCK_EX | LOCK_NB) != 0) {
            auto lockErr = errno;
            close(staleShmFd);
            BM_LOG_ERROR("Local shm file is already in use " << shmPath << " error:" << lockErr << " "
                                                             << SafeStrError(lockErr));
            return BM_ERROR;
        }
        if (unlink(shmPath.c_str()) != 0) {
            auto unlinkErr = errno;
            close(staleShmFd);
            BM_LOG_ERROR("Failed to cleanup stale shm file " << shmPath << " error:" << unlinkErr << " "
                                                             << SafeStrError(unlinkErr));
            return BM_ERROR;
        }
        close(staleShmFd);
        localShmFd_ = openAndLockLocalShm();
    }
    if (localShmFd_ < 0) {
        BM_LOG_ERROR("Failed to open local shm file " << shmPath << " size:" << options_.size << " error:" << errno
                                                      << " " << SafeStrError(errno));
        return BM_ERROR;
    }
    BM_LOG_INFO("Local shm file opened and locked: " << shmPath << " fd=" << localShmFd_);
```

</details>

**新公共函数**　[hybm_host_shm_util.cpp L160–192](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L160)

```cpp
int HostShmPool::CreateFile(const std::string &path, bool allowMissing) noexcept
{
    for (int attempt = 0; attempt < 2; ++attempt) {
        int fd = open(path.c_str(), O_CREAT | O_EXCL | O_RDWR, S_IRUSR | S_IWUSR);
        if (fd >= 0) {
            if (flock(fd, LOCK_EX | LOCK_NB) == 0) {
                return fd;
            }
            BM_LOG_ERROR("cannot lock new shared pool " << path << " errno=" << errno);
            close(fd);
            return -1;
        }
        if (errno != EEXIST || attempt != 0) {
            BM_LOG_ERROR("cannot create shared pool " << path << " errno=" << errno);
            return -1;
        }
        fd = open(path.c_str(), O_RDWR);
        if (fd < 0) {
            if (allowMissing && errno == ENOENT) {
                continue;
            }
            BM_LOG_ERROR("cannot open existing shared pool " << path << " errno=" << errno);
            return -1;
        }
        if (flock(fd, LOCK_EX | LOCK_NB) != 0 || (unlink(path.c_str()) != 0 && !(allowMissing && errno == ENOENT))) {
            BM_LOG_ERROR("cannot reclaim shared pool " << path << " errno=" << errno);
            close(fd);
            return -1;
        }
        close(fd);
    }
    return -1;
}
```

<details>
<summary>展开新调用方 · 为什么同一个函数传 true 和 false</summary>

**新 ConnBased 仍然先拿目录锁**　[hybm_conn_based_segment.cpp L1264–1280](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1264)

```cpp
Result HybmConnBasedSegment::AcquireProviderShm(const std::string &shmPath) noexcept
{
    // Serialize creation and stale-file takeover before the new inode has its own lock.
    const char *dir = HostShmPool::Directory(useHugetlbfs_);
    const int dirFd = open(dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (dirFd < 0) {
        BM_LOG_ERROR("Failed to open provider shm directory " << dir << ", errno:" << errno);
        return BM_ERROR;
    }
    auto guard = make_scope_guard(dirFd, [](int fd) { close(fd); });
    if (flock(dirFd, LOCK_EX) != 0) {
        BM_LOG_ERROR("Failed to lock provider shm directory " << dir << ", errno:" << errno);
        return BM_ERROR;
    }
    localShmFd_ = HostShmPool::CreateFile(shmPath, true);
    return localShmFd_ < 0 ? BM_ERROR : BM_OK;
}
```

**新 HostShm 直接调用 CreateFile**　[hybm_host_shm_segment.cpp L348–364](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L348)

```cpp
Result HybmHostShmSegment::MapLocalShm() noexcept
{
    if (options_.size == 0) {
        return BM_OK;
    }
    const auto name = "memfabric_hybrid_" + std::to_string(options_.rankId);
    localShmFd_ = HostShmPool::TryMapMemfd(name, localVirtualBase_, options_.size, false);
    useMemfd_ = localShmFd_ >= 0;
    if (useMemfd_) {
        useHugetlbfs_ = true;
        return BM_OK;
    }
    useHugetlbfs_ = TryHugetlbfsAvailable();
    const auto path = GetShmFilePath(options_.rankId);
    localShmFd_ = HostShmPool::CreateFile(path, false);
    return HostShmPool::MapFile(path, localVirtualBase_, options_.size, localShmFd_, true, false) ? BM_OK : BM_ERROR;
}
```

</details>

**读这段代码要看两把锁。** Provider 在 `AcquireProviderShm` 里先拿目录锁，串行处理创建和残留文件接管，函数退出时作用域保护对象关闭目录 fd。`CreateFile` 内部拿的是池文件锁，成功后带着锁返回打开的 fd。HostShm 只使用后者。两种锁的生命周期没有合并。

| 遇到的情况 | ConnBased 传 true | HostShm 传 false |
| --- | --- | --- |
| 新文件创建成功且加锁成功 | 返回 fd | 返回 fd |
| 旧文件还在使用，拿不到锁 | 失败，保留旧路径 | 失败，保留旧路径 |
| 打开旧文件时它已消失，报 ENOENT | 进入第二轮创建 | 失败 |
| 锁住旧文件后 unlink 报 ENOENT | 关闭旧 fd，再创建 | 关闭旧 fd，失败 |
| 第二轮创建还是 EEXIST | 失败，不再接管 | 失败，不再接管 |

**结论 · 把两套流程改写成一次循环，保留原有差别。** `allowMissing` 只决定清理旧路径时是否容忍文件已消失。`flock(...) != 0 || ...` 依靠短路求值保证拿锁失败时不会执行 `unlink`。原先 ConnBased 用 `BM_NOT_INITIALIZED` 表示首次创建碰到同名文件，现在由循环内部处理，对外返回 fd 或 −1。旧 HostShm 在新文件加锁失败时保存并恢复 errno，新代码在关闭前记日志，没有再恢复 errno。清理旧文件时的锁失败和删除失败也合并成同一条日志。

[回到七个函数的对照表](#shm-pool)　·　[下一个函数](#shm-pool-5)

<a id="shm-pool-5"></a>

#### 5 · MapFile 两边为什么要保留两种文件分配方式？

上一步已经拿到打开并加锁的文件。还要先设置文件空间，再把它映射到本进程预留的地址 `base`。`ftruncate` 设置文件长度，`fallocate` 请求为文件区间预分配空间。即使两个调用都成功，也不能把二者当成同一种分配操作。

<details>
<summary>展开旧 ConnBased · MapProviderShm 从具名文件回退到建池完成</summary>

**旧 Provider 用 ftruncate，允许交错映射**　[hybm_conn_based_provider.cpp L830–862](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L830)

```cpp
    useHugetlbfs_ = TryHugetlbfsAvailable();
    auto shmPath = GetProviderShmFilePath(useHugetlbfs_);
    BM_LOG_INFO("provider shm path=" << shmPath << " identity=" << selfIdentity_ << " stage=create");
    auto ret = AcquireProviderShm(shmPath);
    if (ret != BM_OK) {
        BM_LOG_ERROR("Failed to open provider shm " << shmPath << " error:" << errno);
        return ret;
    }
    if (ftruncate(localShmFd_, static_cast<off_t>(options_.size)) != 0) {
        BM_LOG_ERROR("Failed to truncate provider shm " << shmPath << " size:" << options_.size << " error:" << errno);
        (void)unlink(shmPath.c_str());
        close(localShmFd_);
        localShmFd_ = -1;
        return BM_ERROR;
    }
    void *mapped = interleave ? MapInterleavedProviderShm(localVirtualBase_, options_.size, localShmFd_)
                              : mmap(localVirtualBase_, options_.size, PROT_READ | PROT_WRITE,
                                     MAP_FIXED | MAP_SHARED | MAP_POPULATE, localShmFd_, 0);
    if (mapped == MAP_FAILED || mapped != localVirtualBase_) {
        BM_LOG_ERROR("Failed to mmap provider shm "
                     << shmPath << " addr:" << reinterpret_cast<void *>(localVirtualBase_) << " size:" << options_.size
                     << " error:" << errno);
        (void)unlink(shmPath.c_str());
        close(localShmFd_);
        localShmFd_ = -1;
        return BM_ERROR;
    }
    localShmBase_ = reinterpret_cast<uint8_t *>(mapped);
    localShmSize_ = options_.size;
    BM_LOG_INFO("provider shm mapped: path=" << shmPath << " va=" << mapped << " size=" << options_.size
                                             << " useHugetlbfs=" << useHugetlbfs_);
    return BM_OK;
}
```

</details>

<details>
<summary>展开旧 HostShm · MapLocalShm 从分配空间到建池完成</summary>

**旧 HostShm 用 fallocate 和普通映射**　[hybm_host_shm_segment.cpp L451–475](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L451)

```cpp
    if (fallocate(localShmFd_, 0, 0, static_cast<off_t>(options_.size)) != 0) {
        BM_LOG_ERROR("Failed to allocate local shm file " << shmPath << " size:" << options_.size << " error:" << errno
                                                          << " " << SafeStrError(errno));
        close(localShmFd_);
        localShmFd_ = -1;
        (void)unlink(shmPath.c_str());
        return BM_ERROR;
    }
    BM_LOG_INFO("Local shm file allocated: " << shmPath << " size=" << options_.size);
    void *mapped = mmap(localVirtualBase_, options_.size, PROT_READ | PROT_WRITE, MAP_FIXED | MAP_SHARED | MAP_POPULATE,
                        localShmFd_, 0);
    if (mapped == MAP_FAILED || mapped != localVirtualBase_) {
        BM_LOG_ERROR("Failed to mmap local shm file " << shmPath << " addr:" << static_cast<void *>(localVirtualBase_)
                                                      << " size:" << options_.size << " ret:" << mapped
                                                      << " error:" << errno << " " << SafeStrError(errno));
        close(localShmFd_);
        localShmFd_ = -1;
        (void)unlink(shmPath.c_str());
        return BM_ERROR;
    }
    BM_LOG_INFO("MapLocalShm success: rankId=" << options_.rankId << " addr=" << static_cast<void *>(localVirtualBase_)
                                               << " size=" << options_.size << " useHugetlbfs=" << useHugetlbfs_
                                               << " fd=" << localShmFd_);
    return BM_OK;
}
```

</details>

**新公共函数**　[hybm_host_shm_util.cpp L194–211](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L194)

```cpp
bool HostShmPool::MapFile(const std::string &path, void *base, uint64_t size, int &fd, bool preallocate,
                          bool interleave) noexcept
{
    if (fd < 0) {
        return false;
    }
    const auto length = static_cast<off_t>(size);
    const int ret = preallocate ? fallocate(fd, 0, 0, length) : ftruncate(fd, length);
    if (ret == 0 && Map(base, size, fd, interleave) == base) {
        return true;
    }
    BM_LOG_ERROR("cannot " << (ret == 0 ? "map" : "allocate") << " shared pool " << path << " size=" << size
                           << " errno=" << errno);
    (void)unlink(path.c_str());
    close(fd);
    fd = -1;
    return false;
}
```

<details>
<summary>展开新调用方 · 直接对照最后两个布尔实参</summary>

**新 ConnBased 的完整建池入口**　[hybm_conn_based_segment.cpp L1282–1304](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1282)

```cpp
Result HybmConnBasedSegment::MapProviderShm() noexcept
{
    const bool interleave = (options_.dataOpType & HYBM_DOP_TYPE_DEVICE_RDMA) != 0U &&
                            (options_.flags & (1U << HYBM_PERFORMANCE_MODE_FLAG_INDEX)) == 0U;
    const auto name = "memfabric_hybrid_provider_" + std::to_string(options_.rankId);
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
    localShmBase_ = localVirtualBase_;
    localShmSize_ = options_.size;
    return BM_OK;
}
```

**新 HostShm 的完整建池入口**　[hybm_host_shm_segment.cpp L348–364](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L348)

```cpp
Result HybmHostShmSegment::MapLocalShm() noexcept
{
    if (options_.size == 0) {
        return BM_OK;
    }
    const auto name = "memfabric_hybrid_" + std::to_string(options_.rankId);
    localShmFd_ = HostShmPool::TryMapMemfd(name, localVirtualBase_, options_.size, false);
    useMemfd_ = localShmFd_ >= 0;
    if (useMemfd_) {
        useHugetlbfs_ = true;
        return BM_OK;
    }
    useHugetlbfs_ = TryHugetlbfsAvailable();
    const auto path = GetShmFilePath(options_.rankId);
    localShmFd_ = HostShmPool::CreateFile(path, false);
    return HostShmPool::MapFile(path, localVirtualBase_, options_.size, localShmFd_, true, false) ? BM_OK : BM_ERROR;
}
```

</details>

| 调用方 | preallocate | interleave | 失败后先做什么 |
| --- | --- | --- | --- |
| ConnBased | false，调用 ftruncate | 由 Device RDMA 和性能模式决定 | 原来和现在都是 unlink → close → fd = −1 |
| HostShm | true，调用 fallocate | false | 原来 close → fd = −1 → unlink，现在 unlink → close → fd = −1 |

**结论 · 分配方式保留，HostShm 的失败清理顺序改变。** 以分配失败为例，旧 HostShm 先关闭 fd，释放文件锁，再删除路径。现在先尝试删除路径，随后关闭仍持锁的 fd。两种方式最终都尝试清理文件，其他进程能观察到的顺序不同。这个差异在映射失败时也成立。

`fd` 按引用传入，所以失败时调用者的 `localShmFd_` 一起变成 −1。若传入的 fd 已经小于 0，直接返回 false，不再尝试删路径。旧代码显式判断 `mapped == MAP_FAILED || mapped != base`，新代码以 `Map(...) == base` 为成功条件。在这里 `base` 是有效的预留地址，映射失败不能通过检查。旧 HostShm 和 Provider 的多条成功日志也被精简。

[回到七个函数的对照表](#shm-pool)　·　[下一个函数](#shm-pool-6)

<a id="shm-pool-6"></a>

#### 6 · TryMapMemfd 谁决定回退，谁负责保存状态？

实际建池先执行这一节。成功时已经完成映射，后面的 `CreateFile` 和 `MapFile` 都不会执行。只有开关关闭、创建失败或映射失败，调用者才进入具名文件路径。

<details>
<summary>展开旧 ConnBased · MapProviderShm 开关与 CreateProviderMemfd 完整函数</summary>

**旧入口判断开关和 NUMA 条件**　[hybm_conn_based_provider.cpp L820–829](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L820)

```cpp
Result HybmConnBasedSegment::MapProviderShm() noexcept
{
    const bool interleave = (options_.dataOpType & HYBM_DOP_TYPE_DEVICE_RDMA) != 0U &&
                            (options_.flags & (1U << HYBM_PERFORMANCE_MODE_FLAG_INDEX)) == 0U;
    // memfd 开关只在首次建池时解析一次；memfd 路径任何失败都回退文件方式，并留下可定位的日志。
    if (MfEnvUtil::GetOptionalUintOrDefault(env::MF_HOST_SHM_USE_MEMFD, 1u) == 1u) {
        if (CreateProviderMemfd(interleave) == BM_OK) {
            return BM_OK;
        }
    }
```

**旧 Provider 创建、映射并保存成员**　[hybm_conn_based_provider.cpp L793–818](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L793)

```cpp
Result HybmConnBasedSegment::CreateProviderMemfd(bool interleave) noexcept
{
    const auto name = "memfabric_hybrid_provider_" + std::to_string(options_.rankId);
    const int fd = CreateHugeMemfd(name.c_str(), options_.size);
    if (fd < 0) {
        return BM_ERROR;
    }
    void *mapped = interleave ? MapInterleavedProviderShm(localVirtualBase_, options_.size, fd)
                              : mmap(localVirtualBase_, options_.size, PROT_READ | PROT_WRITE,
                                     MAP_FIXED | MAP_SHARED | MAP_POPULATE, fd, 0);
    if (mapped == MAP_FAILED || mapped != localVirtualBase_) {
        BM_LOG_WARN("Failed to mmap provider memfd " << name << " addr:" << reinterpret_cast<void *>(localVirtualBase_)
                                                     << " size:" << options_.size << " error:" << errno);
        close(fd);
        return BM_ERROR;
    }
    localShmFd_ = fd;
    localShmBase_ = reinterpret_cast<uint8_t *>(mapped);
    localShmSize_ = options_.size;
    useHugetlbfs_ = true;
    providerShmPid_ = static_cast<int>(getpid());
    providerShmMode_ = ProviderShmMode::MEMFD;
    BM_LOG_INFO("provider memfd mapped: name=" << name << " va=" << mapped << " size=" << options_.size
                                               << " pid=" << providerShmPid_ << " fd=" << fd);
    return BM_OK;
}
```

</details>

<details>
<summary>展开旧 HostShm · MapLocalShm 开关与 TryMapLocalMemfdHuge 完整函数</summary>

**旧入口判断大小、开关和状态**　[hybm_host_shm_segment.cpp L389–400](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L389)

```cpp
Result HybmHostShmSegment::MapLocalShm() noexcept
{
    if (options_.size == 0) {
        BM_LOG_INFO("MapLocalShm success: rankId=" << options_.rankId << " size=" << options_.size << " skip it");
        return BM_OK;
    }
    if (MfEnvUtil::GetOptionalUintOrDefault(env::MF_HOST_SHM_USE_MEMFD, 1u) == 1u && TryMapLocalMemfdHuge()) {
        useMemfd_ = true;
        useHugetlbfs_ = true;
        return BM_OK;
    }
    useMemfd_ = false;
```

**旧 HostShm 创建、映射并保存 fd**　[hybm_host_shm_segment.cpp L364–387](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L364)

```cpp
bool HybmHostShmSegment::TryMapLocalMemfdHuge() noexcept
{
    auto name = "memfabric_hybrid_" + std::to_string(options_.rankId);
    int fd = CreateHugeMemfd(name.c_str(), options_.size);
    if (fd < 0) {
        return false;
    }
    // memfd 为匿名文件，不存在具名冲突，无需 flock；MAP_POPULATE 触发大页分配，
    // 大页池不足时 mmap 失败并回退到文件方式
    void *mapped =
        mmap(localVirtualBase_, options_.size, PROT_READ | PROT_WRITE, MAP_FIXED | MAP_SHARED | MAP_POPULATE, fd, 0);
    if (mapped == MAP_FAILED || mapped != localVirtualBase_) {
        BM_LOG_WARN("Failed to mmap memfd hugepage addr: "
                    << static_cast<void *>(localVirtualBase_) << " size: " << options_.size << " ret: " << mapped
                    << " error: " << errno << " " << SafeStrError(errno) << ", fallback to file-based shm");
        close(fd);
        return false;
    }
    localShmFd_ = fd;
    BM_LOG_INFO("MapLocalShm success via memfd hugepage: rankId=" << options_.rankId
                                                                  << " addr=" << static_cast<void *>(localVirtualBase_)
                                                                  << " size=" << options_.size << " fd=" << fd);
    return true;
}
```

</details>

**新公共函数**　[hybm_host_shm_util.cpp L213–228](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L213)

```cpp
int HostShmPool::TryMapMemfd(const std::string &name, void *base, uint64_t size, bool interleave) noexcept
{
    if (MfEnvUtil::GetOptionalUintOrDefault(env::MF_HOST_SHM_USE_MEMFD, 1u) != 1u) {
        return -1;
    }
    int fd = CreateHugeMemfd(name.c_str(), size);
    if (fd < 0) {
        return -1;
    }
    if (Map(base, size, fd, interleave) != base) {
        BM_LOG_WARN("cannot map memfd " << name << " size=" << size << " errno=" << errno << ", falling back to file");
        close(fd);
        return -1;
    }
    return fd;
}
```

<details>
<summary>展开原有基础函数和两个新调用方 · 查清 ftruncate、PID 和状态写到了哪里</summary>

**CreateHugeMemfd 原本就在 util 中，函数体未变**　[hybm_host_shm_util.cpp L112–129](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L112)

```cpp
int CreateHugeMemfd(const char *name, uint64_t size) noexcept
{
    const int fd = MemfdCreate(name, MFD_HUGETLB);
    if (fd < 0) {
        BM_LOG_WARN("memfd_create(MFD_HUGETLB) failed, name:" << name << " error:" << errno << " "
                                                              << SafeStrError(errno) << ", fallback to file-based shm");
        return -1;
    }
    if (ftruncate(fd, static_cast<off_t>(size)) != 0) {
        const int err = errno;
        BM_LOG_WARN("Failed to truncate memfd hugepage size:" << size << " name:" << name << " error:" << errno << " "
                                                              << SafeStrError(errno) << ", fallback to file-based shm");
        close(fd);
        errno = err;
        return -1;
    }
    return fd;
}
```

**新 Provider 保存 PID、模式和池范围**　[hybm_conn_based_segment.cpp L1282–1304](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1282)

```cpp
Result HybmConnBasedSegment::MapProviderShm() noexcept
{
    const bool interleave = (options_.dataOpType & HYBM_DOP_TYPE_DEVICE_RDMA) != 0U &&
                            (options_.flags & (1U << HYBM_PERFORMANCE_MODE_FLAG_INDEX)) == 0U;
    const auto name = "memfabric_hybrid_provider_" + std::to_string(options_.rankId);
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
    localShmBase_ = localVirtualBase_;
    localShmSize_ = options_.size;
    return BM_OK;
}
```

**新 HostShm 保存 useMemfd_ 和 useHugetlbfs_**　[hybm_host_shm_segment.cpp L348–364](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L348)

```cpp
Result HybmHostShmSegment::MapLocalShm() noexcept
{
    if (options_.size == 0) {
        return BM_OK;
    }
    const auto name = "memfabric_hybrid_" + std::to_string(options_.rankId);
    localShmFd_ = HostShmPool::TryMapMemfd(name, localVirtualBase_, options_.size, false);
    useMemfd_ = localShmFd_ >= 0;
    if (useMemfd_) {
        useHugetlbfs_ = true;
        return BM_OK;
    }
    useHugetlbfs_ = TryHugetlbfsAvailable();
    const auto path = GetShmFilePath(options_.rankId);
    localShmFd_ = HostShmPool::CreateFile(path, false);
    return HostShmPool::MapFile(path, localVirtualBase_, options_.size, localShmFd_, true, false) ? BM_OK : BM_ERROR;
}
```

</details>

| 动作 | 修改前 | 修改后 |
| --- | --- | --- |
| 读取 MF_HOST_SHM_USE_MEMFD，默认 1 | 两个调用方分别判断 | TryMapMemfd 统一判断，只有 1 才尝试 |
| 创建大页 memfd，设置大小 | CreateHugeMemfd | 仍用 CreateHugeMemfd |
| 映射失败 | 关闭 fd，旧函数返回 BM_ERROR 或 false | 关闭 fd，返回 −1 |
| 映射成功 | 旧函数直接写 localShmFd_ | 返回 fd，由调用方接收，0 也是有效 fd |
| Provider 状态 | CreateProviderMemfd 写 PID、MEMFD 模式、基址和大小 | MapProviderShm 成功分支写 PID、模式，两个成功分支在末尾统一写基址和大小 |
| HostShm 状态 | TryMapLocalMemfdHuge 与 MapLocalShm 分开设置 | MapLocalShm 用 fd ≥ 0 得到 useMemfd_，成功时把 useHugetlbfs_ 设为 true |

**结论 · 接口和状态写入位置改变，回退条件保留。** 开关关闭时，新调用方仍先构造名字，再进入公共函数返回 −1。旧版在检查开关之后才构造名字。`TryMapMemfd` 自己不创建具名文件。看到 −1 只能说明没走通 memfd，能否建池还要看调用者接下来的操作。

[回到七个函数的对照表](#shm-pool)　·　[下一个函数](#shm-pool-7)

<a id="shm-pool-7"></a>

#### 7 · Map 是把 Provider 的 NUMA 规则带给了 HostShm 吗？

HostShm 传入 `false`，第一处分支直接执行普通 `mmap`。只有 Provider 使用 Device RDMA 且没有设置性能模式标志时，才请求 NUMA 交错。这里的交错指让分配请求按允许的 NUMA 节点分布。是否真的切换策略还取决于线程当前策略和系统调用结果。

<details>
<summary>展开旧 ConnBased · 两处映射选择和完整 MapInterleavedProviderShm</summary>

**旧 Provider 的启用条件**　[hybm_conn_based_provider.cpp L822–823](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L822)

```cpp
    const bool interleave = (options_.dataOpType & HYBM_DOP_TYPE_DEVICE_RDMA) != 0U &&
                            (options_.flags & (1U << HYBM_PERFORMANCE_MODE_FLAG_INDEX)) == 0U;
```

**旧 memfd 路径**　[hybm_conn_based_provider.cpp L800–802](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L800)

```cpp
    void *mapped = interleave ? MapInterleavedProviderShm(localVirtualBase_, options_.size, fd)
                              : mmap(localVirtualBase_, options_.size, PROT_READ | PROT_WRITE,
                                     MAP_FIXED | MAP_SHARED | MAP_POPULATE, fd, 0);
```

**旧具名文件路径**　[hybm_conn_based_provider.cpp L845–847](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L845)

```cpp
    void *mapped = interleave ? MapInterleavedProviderShm(localVirtualBase_, options_.size, localShmFd_)
                              : mmap(localVirtualBase_, options_.size, PROT_READ | PROT_WRITE,
                                     MAP_FIXED | MAP_SHARED | MAP_POPULATE, localShmFd_, 0);
```

**旧 NUMA 交错映射**　[hybm_conn_based_provider.cpp L727–766](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L727)

```cpp
void *MapInterleavedProviderShm(void *base, uint64_t size, int fd) noexcept
{
    const auto mapMemory = [base, size, fd]() {
        return mmap(base, size, PROT_READ | PROT_WRITE, MAP_FIXED | MAP_SHARED | MAP_POPULATE, fd, 0);
    };
    int policy = MPOL_DEFAULT;
    if (syscall(SYS_get_mempolicy, &policy, nullptr, 0, nullptr, 0) != 0) {
        BM_LOG_WARN("Provider NUMA policy query failed, errno:" << errno << ", size:" << size);
        return mapMemory();
    }
    if (policy != MPOL_DEFAULT) {
        return mapMemory();
    }
    constexpr size_t maxNodes = 1024;
    std::array<unsigned long, maxNodes / (8 * sizeof(unsigned long))> nodes{};
    if (syscall(SYS_get_mempolicy, nullptr, nodes.data(), maxNodes, nullptr, MPOL_F_MEMS_ALLOWED) != 0) {
        BM_LOG_WARN("Provider allowed NUMA nodes query failed, errno:" << errno << ", size:" << size);
        return mapMemory();
    }
    if (syscall(SYS_set_mempolicy, MPOL_INTERLEAVE, nodes.data(), maxNodes) != 0) {
        BM_LOG_WARN("Provider NUMA interleave request failed, errno:" << errno << ", size:" << size);
        return mapMemory();
    }
    void *mapped = mapMemory();
    const int mapError = errno;
    if (syscall(SYS_set_mempolicy, MPOL_DEFAULT, nullptr, 0) != 0) {
        const int restoreError = errno;
        BM_LOG_ERROR("Restore provider thread NUMA policy failed, addr:" << mapped << ", size:" << size
                                                                         << ", errno:" << restoreError);
        if (mapped != MAP_FAILED && munmap(mapped, size) != 0) {
            BM_LOG_ERROR("Unmap provider memory after NUMA policy failure failed, addr:" << mapped << ", size:" << size
                                                                                         << ", errno:" << errno);
        }
        errno = restoreError;
        return MAP_FAILED;
    }
    BM_LOG_INFO("Requested provider pool NUMA interleave, size:" << size << ", restored thread policy to default");
    errno = mapError;
    return mapped;
}
```

</details>

<details>
<summary>展开旧 HostShm · memfd 与具名文件的普通映射</summary>

**旧匿名池映射**　[hybm_host_shm_segment.cpp L373–374](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L373)

```cpp
    void *mapped =
        mmap(localVirtualBase_, options_.size, PROT_READ | PROT_WRITE, MAP_FIXED | MAP_SHARED | MAP_POPULATE, fd, 0);
```

**旧具名池映射**　[hybm_host_shm_segment.cpp L460–461](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L460)

```cpp
    void *mapped = mmap(localVirtualBase_, options_.size, PROT_READ | PROT_WRITE, MAP_FIXED | MAP_SHARED | MAP_POPULATE,
                        localShmFd_, 0);
```

</details>

**新公共函数**　[hybm_host_shm_util.cpp L230–272](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L230)

```cpp
void *HostShmPool::Map(void *base, uint64_t size, int fd, bool interleave) noexcept
{
    const auto mapMemory = [base, size, fd]() {
        return mmap(base, size, PROT_READ | PROT_WRITE, MAP_FIXED | MAP_SHARED | MAP_POPULATE, fd, 0);
    };
    if (!interleave) {
        return mapMemory();
    }
    int policy = MPOL_DEFAULT;
    if (syscall(SYS_get_mempolicy, &policy, nullptr, 0, nullptr, 0) != 0) {
        BM_LOG_WARN("Shared pool NUMA policy query failed, errno:" << errno << ", size:" << size);
        return mapMemory();
    }
    if (policy != MPOL_DEFAULT) {
        return mapMemory();
    }
    constexpr size_t maxNodes = 1024;
    std::array<unsigned long, maxNodes / (8 * sizeof(unsigned long))> nodes{};
    if (syscall(SYS_get_mempolicy, nullptr, nodes.data(), maxNodes, nullptr, MPOL_F_MEMS_ALLOWED) != 0) {
        BM_LOG_WARN("Shared pool allowed NUMA nodes query failed, errno:" << errno << ", size:" << size);
        return mapMemory();
    }
    if (syscall(SYS_set_mempolicy, MPOL_INTERLEAVE, nodes.data(), maxNodes) != 0) {
        BM_LOG_WARN("Shared pool NUMA interleave request failed, errno:" << errno << ", size:" << size);
        return mapMemory();
    }
    void *mapped = mapMemory();
    const int mapError = errno;
    if (syscall(SYS_set_mempolicy, MPOL_DEFAULT, nullptr, 0) != 0) {
        const int restoreError = errno;
        BM_LOG_ERROR("Restore shared pool thread NUMA policy failed, addr:" << mapped << ", size:" << size
                                                                            << ", errno:" << restoreError);
        if (mapped != MAP_FAILED && munmap(mapped, size) != 0) {
            BM_LOG_ERROR("Unmap shared pool memory after NUMA policy failure failed, addr:"
                         << mapped << ", size:" << size << ", errno:" << errno);
        }
        errno = restoreError;
        return MAP_FAILED;
    }
    BM_LOG_INFO("Requested shared pool NUMA interleave, size:" << size << ", restored thread policy to default");
    errno = mapError;
    return mapped;
}
```

**逐条读返回路径。**

1. `interleave == false`，直接映射，连当前 NUMA 策略都不查询。两边的普通映射仍使用 `MAP_FIXED | MAP_SHARED | MAP_POPULATE`，文件偏移为 0。
2. 请求交错时，先查当前线程内存策略。如果查询失败或已有非默认策略，保留现状执行映射。
3. 当前为默认策略时，获取允许使用的节点集合并尝试设置 `MPOL_INTERLEAVE`。这两步任一步失败，回到普通映射。
4. 设置成功后执行映射，保存 errno，再尝试恢复默认策略。恢复成功时把映射时的 errno 放回去，返回映射结果。
5. 恢复策略失败时，即使映射已经成功，也尝试 `munmap`，以恢复策略的错误码返回 `MAP_FAILED`。这一条旧实现就有。

**结论 · NUMA 核心分支等价。** 旧 ConnBased 在两处调用点用三元表达式选择普通映射或交错映射。新实现把选择放进 `Map` 的开头，日志从 Provider 改为 Shared pool。HostShm 两种建池方式都传 false。

**只抽取本地建池映射。** 对端导入仍有独立的映射。看 [ConnBased 的 Proxy 映射](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1141) 和 [HostShm 的导入映射](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L434)，两处都没有 `MAP_POPULATE`，HostShm 还要使用 `im.mappingOffset`。所以不能把这个改动讲成“以后所有 mmap 都走 HostShmPool”。

<a id="shm-pool-callers"></a>

#### 把七个函数放回两个建池入口

读下面两组完整函数时，只盯住三个变量。`localShmFd_` 保存本进程的文件描述符，`localVirtualBase_` 指向预留地址，`options_.size` 是要映射的池大小。先沿 memfd 成功走一次，再假设它失败，沿具名文件走一次。

| 实参 | ConnBased Provider | HostShm |
| --- | --- | --- |
| CreateFile 的 allowMissing | true，外层先锁目录 | false |
| MapFile 的 preallocate | false，ftruncate | true，fallocate |
| TryMapMemfd 和 MapFile 的 interleave | Device RDMA 且未设性能模式标志时为 true | false |
| 具名池文件名 | 节点身份哈希 | rankId |
| memfd 调试名称 | memfabric_hybrid_provider_ 加 rankId | memfabric_hybrid_ 加 rankId |

<details>
<summary>对照 A · ConnBased 的 MapProviderShm，修改前后完整函数</summary>

**修改前**　[hybm_conn_based_provider.cpp L820–862](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L820)

```cpp
Result HybmConnBasedSegment::MapProviderShm() noexcept
{
    const bool interleave = (options_.dataOpType & HYBM_DOP_TYPE_DEVICE_RDMA) != 0U &&
                            (options_.flags & (1U << HYBM_PERFORMANCE_MODE_FLAG_INDEX)) == 0U;
    // memfd 开关只在首次建池时解析一次；memfd 路径任何失败都回退文件方式，并留下可定位的日志。
    if (MfEnvUtil::GetOptionalUintOrDefault(env::MF_HOST_SHM_USE_MEMFD, 1u) == 1u) {
        if (CreateProviderMemfd(interleave) == BM_OK) {
            return BM_OK;
        }
    }
    useHugetlbfs_ = TryHugetlbfsAvailable();
    auto shmPath = GetProviderShmFilePath(useHugetlbfs_);
    BM_LOG_INFO("provider shm path=" << shmPath << " identity=" << selfIdentity_ << " stage=create");
    auto ret = AcquireProviderShm(shmPath);
    if (ret != BM_OK) {
        BM_LOG_ERROR("Failed to open provider shm " << shmPath << " error:" << errno);
        return ret;
    }
    if (ftruncate(localShmFd_, static_cast<off_t>(options_.size)) != 0) {
        BM_LOG_ERROR("Failed to truncate provider shm " << shmPath << " size:" << options_.size << " error:" << errno);
        (void)unlink(shmPath.c_str());
        close(localShmFd_);
        localShmFd_ = -1;
        return BM_ERROR;
    }
    void *mapped = interleave ? MapInterleavedProviderShm(localVirtualBase_, options_.size, localShmFd_)
                              : mmap(localVirtualBase_, options_.size, PROT_READ | PROT_WRITE,
                                     MAP_FIXED | MAP_SHARED | MAP_POPULATE, localShmFd_, 0);
    if (mapped == MAP_FAILED || mapped != localVirtualBase_) {
        BM_LOG_ERROR("Failed to mmap provider shm "
                     << shmPath << " addr:" << reinterpret_cast<void *>(localVirtualBase_) << " size:" << options_.size
                     << " error:" << errno);
        (void)unlink(shmPath.c_str());
        close(localShmFd_);
        localShmFd_ = -1;
        return BM_ERROR;
    }
    localShmBase_ = reinterpret_cast<uint8_t *>(mapped);
    localShmSize_ = options_.size;
    BM_LOG_INFO("provider shm mapped: path=" << shmPath << " va=" << mapped << " size=" << options_.size
                                             << " useHugetlbfs=" << useHugetlbfs_);
    return BM_OK;
}
```

**修改后**　[hybm_conn_based_segment.cpp L1282–1304](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1282)

```cpp
Result HybmConnBasedSegment::MapProviderShm() noexcept
{
    const bool interleave = (options_.dataOpType & HYBM_DOP_TYPE_DEVICE_RDMA) != 0U &&
                            (options_.flags & (1U << HYBM_PERFORMANCE_MODE_FLAG_INDEX)) == 0U;
    const auto name = "memfabric_hybrid_provider_" + std::to_string(options_.rankId);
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
    localShmBase_ = localVirtualBase_;
    localShmSize_ = options_.size;
    return BM_OK;
}
```

</details>

<details>
<summary>对照 B · HostShm 的 MapLocalShm，修改前后完整函数</summary>

**修改前**　[hybm_host_shm_segment.cpp L389–475](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L389)

```cpp
Result HybmHostShmSegment::MapLocalShm() noexcept
{
    if (options_.size == 0) {
        BM_LOG_INFO("MapLocalShm success: rankId=" << options_.rankId << " size=" << options_.size << " skip it");
        return BM_OK;
    }
    if (MfEnvUtil::GetOptionalUintOrDefault(env::MF_HOST_SHM_USE_MEMFD, 1u) == 1u && TryMapLocalMemfdHuge()) {
        useMemfd_ = true;
        useHugetlbfs_ = true;
        return BM_OK;
    }
    useMemfd_ = false;
    useHugetlbfs_ = TryHugetlbfsAvailable();
    auto shmPath = GetShmFilePath(options_.rankId);
    BM_LOG_INFO("MapLocalShm start: rankId=" << options_.rankId << " size=" << options_.size
                                             << " useHugetlbfs=" << useHugetlbfs_ << " shmPath=" << shmPath);
    auto openAndLockLocalShm = [&shmPath]() noexcept -> int {
        int shmFd = open(shmPath.c_str(), O_CREAT | O_EXCL | O_RDWR, S_IRUSR | S_IWUSR);
        if (shmFd < 0) {
            return -1;
        }
        if (flock(shmFd, LOCK_EX | LOCK_NB) != 0) {
            auto lockErr = errno;
            close(shmFd);
            errno = lockErr;
            return -1;
        }
        return shmFd;
    };

    localShmFd_ = openAndLockLocalShm();
    if (localShmFd_ < 0 && errno == EEXIST) {
        BM_LOG_INFO("Local shm file already exists, trying cleanup: " << shmPath);
        int staleShmFd = open(shmPath.c_str(), O_RDWR);
        if (staleShmFd < 0) {
            BM_LOG_ERROR("Failed to open existing shm file " << shmPath << " error:" << errno << " "
                                                             << SafeStrError(errno));
            return BM_ERROR;
        }
        if (flock(staleShmFd, LOCK_EX | LOCK_NB) != 0) {
            auto lockErr = errno;
            close(staleShmFd);
            BM_LOG_ERROR("Local shm file is already in use " << shmPath << " error:" << lockErr << " "
                                                             << SafeStrError(lockErr));
            return BM_ERROR;
        }
        if (unlink(shmPath.c_str()) != 0) {
            auto unlinkErr = errno;
            close(staleShmFd);
            BM_LOG_ERROR("Failed to cleanup stale shm file " << shmPath << " error:" << unlinkErr << " "
                                                             << SafeStrError(unlinkErr));
            return BM_ERROR;
        }
        close(staleShmFd);
        localShmFd_ = openAndLockLocalShm();
    }
    if (localShmFd_ < 0) {
        BM_LOG_ERROR("Failed to open local shm file " << shmPath << " size:" << options_.size << " error:" << errno
                                                      << " " << SafeStrError(errno));
        return BM_ERROR;
    }
    BM_LOG_INFO("Local shm file opened and locked: " << shmPath << " fd=" << localShmFd_);
    if (fallocate(localShmFd_, 0, 0, static_cast<off_t>(options_.size)) != 0) {
        BM_LOG_ERROR("Failed to allocate local shm file " << shmPath << " size:" << options_.size << " error:" << errno
                                                          << " " << SafeStrError(errno));
        close(localShmFd_);
        localShmFd_ = -1;
        (void)unlink(shmPath.c_str());
        return BM_ERROR;
    }
    BM_LOG_INFO("Local shm file allocated: " << shmPath << " size=" << options_.size);
    void *mapped = mmap(localVirtualBase_, options_.size, PROT_READ | PROT_WRITE, MAP_FIXED | MAP_SHARED | MAP_POPULATE,
                        localShmFd_, 0);
    if (mapped == MAP_FAILED || mapped != localVirtualBase_) {
        BM_LOG_ERROR("Failed to mmap local shm file " << shmPath << " addr:" << static_cast<void *>(localVirtualBase_)
                                                      << " size:" << options_.size << " ret:" << mapped
                                                      << " error:" << errno << " " << SafeStrError(errno));
        close(localShmFd_);
        localShmFd_ = -1;
        (void)unlink(shmPath.c_str());
        return BM_ERROR;
    }
    BM_LOG_INFO("MapLocalShm success: rankId=" << options_.rankId << " addr=" << static_cast<void *>(localVirtualBase_)
                                               << " size=" << options_.size << " useHugetlbfs=" << useHugetlbfs_
                                               << " fd=" << localShmFd_);
    return BM_OK;
}
```

**修改后**　[hybm_host_shm_segment.cpp L348–364](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L348)

```cpp
Result HybmHostShmSegment::MapLocalShm() noexcept
{
    if (options_.size == 0) {
        return BM_OK;
    }
    const auto name = "memfabric_hybrid_" + std::to_string(options_.rankId);
    localShmFd_ = HostShmPool::TryMapMemfd(name, localVirtualBase_, options_.size, false);
    useMemfd_ = localShmFd_ >= 0;
    if (useMemfd_) {
        useHugetlbfs_ = true;
        return BM_OK;
    }
    useHugetlbfs_ = TryHugetlbfsAvailable();
    const auto path = GetShmFilePath(options_.rankId);
    localShmFd_ = HostShmPool::CreateFile(path, false);
    return HostShmPool::MapFile(path, localVirtualBase_, options_.size, localShmFd_, true, false) ? BM_OK : BM_ERROR;
}
```

</details>

<a id="shm-pool-moves"></a>

#### 附查 · 删除的 Provider 文件里，30 个函数分别去了哪里？

只看文件删除量容易高估改动。按旧文件顺序，7 个函数签名和函数体逐字相同，1 个只改签名，21 个经过改写、提取或合并，1 个仅在旧单测中直接调用的函数被删除。表中旧行号指 `hybm_conn_based_provider.cpp`，新行号默认指 `hybm_conn_based_segment.cpp`，标有 util 的跳到 `hybm_host_shm_util.cpp`。

<details>
<summary>展开 30 行逐函数对照表，点击行号查源码</summary>

| 旧函数 | 旧行 | 新行 | 去向与变化 |
| --- | --- | --- | --- |
| `ReleaseProviderMapping` | [57](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L57) | [811](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L811) | 原样迁移，释放映射或恢复预留 |
| `GetProviderShmFilePath` | [76](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L76) | [830](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L830) | 仅将目录选择交给 Directory，节点哈希保留 |
| `OpenProviderShm` | [86](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L86) | [840](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L840) | 保留具名池打开，fstat 提到 ReadMetadata。旧版检查文件大小，新版检查截到 maxSize 后的 mapSize |
| `GetProviderMemfdPath` | [123](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L123) | [util 136](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L136) | 变为 MemfdPath，参数改为 pid、fd |
| `OpenProviderMemfd` | [129](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L129) | [872](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L872) | 拆成 MemfdPath、OpenPeer 和 ReadMetadata |
| `OpenProviderShmWithRetry` | [161](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L161) | — | 删除。旧生产代码无调用，[旧单测](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L997) 直接调用，[新单测](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1014) 改测 OpenProviderShm。双目录重试见下一行 |
| `OpenLocalProviderShm` | [193](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L193) | [879](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L879) | 并入 OpenLocalProviderPool，保留双目录重试 |
| `OpenLocalProviderPool` | [230](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L230) | [879](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L879) | 保留 memfd 分流，同时接收具名文件的重试循环 |
| `GetLocalProviderPoolPath` | [238](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L238) | [908](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L908) | memfd 分支改用 MemfdPath |
| `UnlinkProviderShmFile` | [247](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L247) | [917](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L917) | 原样迁移，删除 Provider 具名文件 |
| `MapProviderShmAt` | [259](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L259) | [1116](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1116) | 内联到 MapLocalProviderShmInternal，导入仍不带 MAP_POPULATE |
| `TryLocalUrmaBatch` | [270](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L270) | [929](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L929) | 把 IsHostProxy 调用换成显式角色判断 |
| `UnmapLocalProviderRegionAsReserved` | [322](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L322) | [981](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L981) | 原样迁移，恢复预留区 |
| `CloseImportedShmFd` | [347](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L347) | [1006](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1006) | 原样迁移，关闭导入 fd |
| `TeardownLocalProviderShm` | [356](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L356) | [1015](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1015) | 原样迁移，拆除本地 Provider 映射 |
| `PreOpenLocalProviderShm` | [369](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L369) | [1028](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1028) | 筛选类型从 HYBM_DRAM_PROVIDER 改为 HYBM_MST_DRAM |
| `~ProviderShmFile` | [386](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L386) | [1045](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1045) | 原样迁移，析构时关闭仍持有的 fd |
| `ImportHostProvider` | [396](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L396) | [1055](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1055) | 统一登记和重映射流程，只有符合条件的 Proxy 执行同机映射，条目标为 PeerSlice |
| `VerifyMappedProviderShm` | [456](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L456) | [1093](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1093) | 原样迁移，核对已映射池的身份 |
| `MapLocalProviderShmInternal` | [479](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L479) | [1116](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1116) | 导入入口已要求窗口起点，去掉非零 offset 计算，主机地址直接使用 base |
| `RegisterLocalShmForUrma` | [549](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L549) | [1174](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1174) | 仅签名去掉未使用的 info，函数体一致 |
| `ClassifyGvaLocked` | [569](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L569) | [1203](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1203) | 本地分类校验整段长度和实际切片大小，同时返回 scope、rank |
| `GetAddressScope` | [618](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L618) | [1229](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1229) | 由 GetAddressInfo 取代，加入访问长度 |
| `ClassifyGvaBatch` | [626](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L626) | [1235](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1235) | 按批量请求分别处理源和目标，复用分类结果 |
| `OpenAndLockLocalShm` | [683](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L683) | [util 160](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L160) | 并入 CreateFile 的独占创建和加锁部分 |
| `CleanupStaleLocalShm` | [702](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L702) | [util 160](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L160) | 并入 CreateFile 的旧文件接管部分 |
| `MapInterleavedProviderShm` | [727](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L727) | [util 230](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L230) | 移到 Map，新增普通映射直返分支 |
| `AcquireProviderShm` | [769](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L769) | [1264](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1264) | 保留目录锁，创建和清理交给 CreateFile |
| `CreateProviderMemfd` | [793](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L793) | [util 213](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L213) | 通用部分进入 TryMapMemfd，成员赋值回到 MapProviderShm |
| `MapProviderShm` | [820](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L820) | [1282](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1282) | 保留选策略和保存状态，复用 TryMapMemfd、MapFile |

</details>

**还要区分 ConnBased 自己的重构。** 读取池文件的 `ReadMetadata` 和计算本地有效切片大小的 [LocalSliceSizeLocked](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1191) 都留在段内。旧 [ImportProviderPools](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L416) 只在 Device URMA 下为 Provider 登记其他池。新 [Import](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L350) 让独立角色共享对端 DRAM 校验和登记流程，检查 rank、窗口起点与大小。需要映射同节点池时，再由 Proxy 执行。把这些变化与共享内存工具提取分开讲，后续可接[第七讲](#lesson-7)和[第十讲](#lesson-10)。

<a id="shm-pool-recap"></a>

#### 讲给同事听

> 先问谁在建池。独立非 SDMA 路径由 ConnBased 的 Provider 建池，融合的普通 HOST_SHM 路径由 HostShm 建池。两个类都先试 memfd，失败后再走具名文件。共用的七个函数负责目录、路径、打开、加锁、分配和映射。选择哪种分配方式、需不需要交错、保存哪些身份信息，依然由各自的段决定。两处容易漏掉的行为变化都在 HostShm，一处少等最后一次重试间隔，另一处把失败清理改成先删路径再关 fd。

**合上代码自测**

1. Provider 0 的匿名池导出 fd 7，Proxy 1 能直接把 7 传给 mmap 吗？
2. 看到 CreateFile 的第二个参数为 true，能否推断要用大页？哪一个参数决定 fallocate？
3. 同机 Proxy 找不到 Provider 的具名池文件，应该查 100 次重试还是 50 轮重试？
4. 设置 NUMA 交错失败与映射完成后恢复默认策略失败，两个分支都能继续使用映射吗？

<details>
<summary>展开核对答案</summary>

1. 不能。用 Provider 的 PID 和 fd 拼出 /proc 路径，再打开得到 Proxy 自己的 fd。
2. 不能。allowMissing 管理旧文件在清理期间消失的情况。MapFile 的 preallocate 为 true 时才使用 fallocate。
3. 查 OpenLocalProviderPool 的 50 轮双目录重试。Proxy 打开 Provider 的 memfd 才使用 OpenPeer 的 100 次尝试。
4. 设置交错失败会继续按原策略映射。恢复默认策略失败会尝试撤销已成功的映射，并返回 MAP_FAILED。

</details>

[回到七个函数的对照表](#shm-pool)　·　[回到第三讲建池入口](#shm-pool-start)　·　[回到第三讲](#lesson-3)

---

**继续阅读**　[第四讲 · 多卡注册与回滚](#lesson-4)

<a id="lesson-4"></a>

## 第四讲 · 一份共享池，四张卡怎样分别注册？

上一讲，我们停在 `MemEntityDefault::AllocLocalMemory`。Provider 2 有一份 200 GiB 的共享池，内存段已经给它建好了一份 `MemSlice`。现在你拿到的只有一个本地地址和一个长度。

**如果只有一份切片，四张卡各自拿什么去访问它？** 再想一步，卡 0 注册成功，卡 1 失败，能不能直接返回错误？

本讲对照 `master 86e4ccd5` 和 `refac c27a073a`，对应离线导读第 **07、08** 个阅读点。我们沿四卡 Provider 的 Device RDMA 路径走到原生 RDMA 单卡后端。为了看清每一步，假设四张卡均已成功打开，当前需要逐卡建立主机内存的设备映射。其他分支放到第 4.5 节对照。

[注册入口](#l4-entry) · [三种地址](#l4-va) · [单卡执行](#l4-card) · [失败回滚](#l4-fail) · [新旧对照](#l4-diff) · [合上代码自测](#l4-test)

**逐行读代码**　[线程切卡与恢复](#l4-context) · [注册结果的构造参数](#l4-result) · [失败状态逐项推导](#l4-states)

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
    if (ret != 0) {
        BM_LOG_ERROR("register memory region allocate failed: " << ret << ", info: " << info);
        auto res = segment->ReleaseSliceMemory(realSlice);
        if (res != BM_OK) {
            BM_LOG_ERROR("failed to release slice memory: " << res);
        }
        return ret;
    }
}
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
    …
}
```

这里遍历的是 `transports_`，循环变量叫 `protocol` 和 `manager`。如果要求仅注册到 Host 协议，其他协议会被跳过。本例只跟 Device RDMA 这一条，Compose 把请求交给对应管理器。

为什么这个管理器会是 MultiDevice？回到[第二讲的 isProvider 条件](#is-provider)。Device Provider 在 [初始化时设置 allVisibleDevices](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1662)，[OpenTransport](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L142) 早已为这个协议创建多卡管理器。到注册时，Entity 无需再询问“我是 Provider 吗”。

#### Compose 为什么也要记一张表？

先把 `registeredProtocols` 和 `mrs_` 这两个名字分开。看 [协议层回滚](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L320) 和 [成功后保存记录](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L331)。

```cpp
for (auto it = registeredProtocols.rbegin(); it != registeredProtocols.rend(); ++it) {
    auto rollbackRet = transports_.at(*it)->UnregisterMemoryRegion(mr.addr);
    if (rollbackRet != BM_OK) {
        BM_LOG_ERROR("Failed to rollback memory region, protocol: " << *it << ", mr: " << mr
                                                                    << ", ret: " << rollbackRet);
    }
}
```

成功时再看下面这几行，第一行仍在协议循环中，后面是所有协议都返回成功之后写表的动作。

```cpp
registeredProtocols.push_back(protocol);
```

```cpp
std::unique_lock<std::mutex> uniqueLock{mrsMutex_};
auto [it, inserted] = mrs_.try_emplace(mr.addr, ComposeMemoryRegion{mr.flags});
if (!inserted && options_.allVisibleDevices) {
    ++it->second.references;
}
return BM_OK;
```

`registeredProtocols` 是这次调用的局部数组。假设协议 A 已成功，协议 B 返回失败，Compose 倒序通知 A 撤销本次注册。B 内部哪一张卡失败，要由 B 自己处理。我们在第四讲只选一种设备网络协议，这个两协议例子用来说明通用 Compose 的代码为什么这样写。

`mrs_` 是 Compose 对象的成员。只有适用的协议都成功后才走到这里。[ComposeMemoryRegion](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L29) 只记标志和引用数，注销时要知道这个地址当初是否仅给 Host 注册，以及对应记录能否删除。下一层的 `registrations_` 则需要知道每一张卡究竟拿到哪些资源。

有一个容易混淆的标志。`REG_MR_FLAG_DRAM` 说的是内存在主机上。`REG_MR_FLAG_HOST_ONLY` 说的是只交给主机传输协议。池位于主机，设备依然可以通过 Device RDMA 访问它。本例只设置前者，所以循环不会把设备协议过滤掉。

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
    …
}
```

这里遍历的是 `cards_`。它在第二讲的 [OpenDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L110) 阶段已经形成，保存了成功打开的卡，并按物理号排序。本例假设四张卡的物理号依次是 0、1、2、3。一般情况下，数组下标 `i`、物理号 `phyId` 和映射用的逻辑号 `logicId` 各有含义，不要把下标直接当硬件编号。

把循环展开一次。到 `i = 1` 时，先切到这张卡的上下文，再调用 `entry.bindings[1].Register(card, mr, mapHost)`。切换失败时不会执行这张卡的 Register，代码转到失败分支。

**两层循环怎么记？** Compose 的下标维度是协议。MultiDevice 的下标维度是同一协议下的设备。某个协议在第几张卡失败，只有里面这一层知道。

<a id="l4-context"></a>

#### 把三元表达式展开，当前线程何时切卡、何时回来？

[循环里的这一行](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L261) 在一次表达式中完成两步。按执行顺序展开成等价的阅读示意。

```cpp
Result ret = BM_ERROR;
if (ctx.Switch(card.context)) {
    ret = entry.bindings[i].Register(card, mr, mapHost);
}
```

先看 [DeviceContext](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L34) 的三个成员函数。构造时保存进入前的上下文。`Switch` 调用 `SetCurrentContext`，需要刷新设备状态时还要执行 `RefreshCurrentDevice`。任一步失败，这张卡的 Register 都不会被调用。对象离开作用域时，析构逻辑会在有原上下文且当前上下文不同的情况下尝试切回。

为什么失败时也要看这段？以第二张卡失败为例，当前线程可能停在卡 1。回滚卡 0 时先要切到卡 0。全部处理完，调用者还希望线程回到进入循环前使用的设备。**回滚上一张卡**和**恢复调用者原有上下文**是两个动作。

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

#### 把 try_emplace、引用和数组下标连起来读

```cpp
std::unique_lock<std::shared_mutex> lock(mutex_);
auto [it, inserted] = registrations_.try_emplace(mr.addr);
auto &entry = it->second;
```

`try_emplace(mr.addr)` 返回一对值。`it` 指向 H 的那条记录，`inserted` 只回答“这条记录是不是本次新建的”。`auto &entry = it->second` 取的是原记录的引用，后面对 `references` 和 `bindings` 的修改会留下来。若这里漏掉引用符号，改动会发生在一个副本里。

新建时 [references 的成员初值](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.h#L71) 就是 1，`resize(cards_.size())` 为每张卡建一个默认 Binding，两个 bool 由 `{}` 初始化为 false。假如可用卡的物理号是 1 和 3，数组也只需要两个元素。`bindings[1]` 对应 `cards_[1]`，在这个例子中它代表物理卡 3。调用 HAL 时继续使用该对象的 `logicId`。

这也解释了为什么 [写锁](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L236) 要把查表、创建、逐卡处理和失败回滚包在同一操作内。在成功返回前，刚建好的记录可能只有前两张卡完成。另一笔使用同一把锁的注册不能此时把它当成已完成的结果复用。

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

#### 单卡分支已经查到 DVA，为什么没有写回 mr.deviceVa？

回头看 [单卡优化](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L254)。局部变量 `dva` 只参与设置 `mapHost`，没有写进原请求。若 `TransformVa` 已能得到有效结果，Binding 会跳过新建映射，`mapped` 保持 false。走到原生 RDMA 的 `ConvertHccpMrInfo` 时，由于 `mr.deviceVa` 还是 0，后端再从地址管理器查询已有映射。

两次查询解决的问题不同。上层要决定“这张卡是否需要我来建立和释放映射”，下层要获得“这次提交给 RDMA 的具体地址”。即使最终注册成功，这种情形的 Binding 仍是 `mapped=false, registered=true`。释放时只能撤销 MR。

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

<a id="l4-result"></a>

#### 具体跟一次构造函数，防止把 DVA 和 size 看反

[RegMemResult 的构造](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L275) 使用了花括号，但这里有[六参数构造函数](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/device_qp_common.h#L52)。不要直接按声明顺序数到第二个成员就断定它是长度。

```cpp
RegMemResult(uint64_t addr, uint64_t regAddr, uint64_t sz, void *hd, uint32_t lk, uint32_t rk)
    : type{TT_HCCP}, address(addr), size(sz), regAddress{regAddr}, mrHandle(hd), lkey(lk), rkey(rk)
{}
```

代入卡 1。第一个参数 `mr.addr` 写进 `address`，值为 H。第二个参数 `info.addr` 写进 `regAddress`，值为 D1。第三个参数才是 `size`。`mrHandle` 用于本机注销，`lkey` 和 `rkey` 服务于通信。再走到 [注销入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L284)，上层传入 H 查表，后端取出 `mrHandle` 给 `RaDeregisterMR`，成功才删除这条记录。

把本地表的这两个字段记住。第五讲原生 RDMA 导出的是记录副本，副本的 `address` 可更新为 GVA。它不会因此把本机注册表的键改成 GVA，也不会把 `regAddress` 一起改成 GVA。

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

<a id="l4-states"></a>

#### 失败发生在不同位置，逐行算出还欠哪些释放动作

| 中断点 | mapped | registered | 此 Binding 下一次 Release 应做什么 |
| --- | --- | --- | --- |
| 切换上下文失败，尚未进入 Register | false | false | 两步都跳过 |
| `HalHostRegister` 失败 | false | false | 两步都跳过，之前成功的卡仍须回滚 |
| 本层映射成功，MR 注册失败 | true | false | 只解除设备映射 |
| 借用已有映射，MR 注册成功 | false | true | 只注销 MR |
| 本层取得映射和 MR，注销 MR 失败 | true | true | 先重试注销，成功后才能解映射 |
| MR 注销成功，解映射失败 | true | false | 仅重试未完成的解映射 |

观察这张表，第三行和最后一行的来路完全不同，下一步却相同。`Binding` 只需记录尚未释放的资源，就足以决定下一次如何清理。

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

#### 注销、失败回滚、关闭设备，为什么有三种写法？

| 入口 | 此时已经发生了什么 | 代码为什么这样走 |
| --- | --- | --- |
| [注册途中失败](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L266) | 当前卡可能只完成了映射，之前若干卡已成功 | 先释放当前卡，再倒序回滚前面的卡。途中若有失败仍继续尝试之前的卡 |
| [正常注销一个地址](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L282) | 该地址可能仍有别的使用者 | 先减引用。最后一份才通过 [ForEachCard](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L155) 逐卡释放。它遇到首个错误就返回，保留记录以便后续清理 |
| [关闭整个设备集合](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L169) | 要停止所有卡，可能持有多个地址 | 先让当前单卡后端 CloseDevice，成功后逐地址处理这一张卡拥有的映射 |

最后一行尤其容易读错。看它为何先写 `registered = false`。

```cpp
auto status = card.manager->CloseDevice();
if (status != BM_OK) {
    return status;
}
for (auto &[addr, entry] : registrations_) {
    auto &binding = entry.bindings[i];
    binding.registered = false;
    if (binding.Release(card, addr) != BM_OK) {
        return BM_ERROR;
    }
}
```

这个分支以单卡后端成功关闭为前提，随后把该卡的 MR 标记清掉，避免再让已经关闭的后端按地址执行一次注销。`Release` 仍会根据 `mapped` 撤销本层建立的映射。[三张表的清空](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L189) 发生在整轮关闭成功之后。[CloseOnlyUnmapsCardOwnedMappings](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2047) 同时使用一份自建映射和一份外部给定 DVA 的请求，正好用来检查这条边界。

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

**继续阅读**　[第五讲 · 从两次导出走到 Join](#lesson-5)

<a id="lesson-5"></a>

## 第五讲 · Export 怎样把四张卡、一个池和一个 rank 讲给对端？

上一讲最后，Provider 2 的四张卡各自完成了注册。假如你现在是另一台机器上的 Proxy 1，要写入这份池，先回答三个问题。

1. Provider 2 有哪些设备可以和我建立连接？
2. 它贡献的池从哪里开始，允许访问的长度有多大？
3. 选定一张卡以后，怎样拿到与这张卡匹配的注册信息？

这三个问题会带我们读完两次 `hybm_export`。本讲继续对照 `master 86e4ccd5` 和 `refac c27a073a`，对应离线导读第 **09 至 12** 个阅读点。沿用纯 DRAM、一个 Device RDMA 协议、一个池切片的例子。协议细节选原生 RDMA 后端。

[两次调用](#l5-start) · [池的描述](#l5-slice) · [逐卡 Key](#l5-key) · [实体与卡表](#l5-entity) · [手算单测](#l5-example) · [Join 接手](#l5-join) · [新旧对照](#l5-diff)

<a id="l5-start"></a>

### 5.1 先停在 BM 创建完成、尚未 Join 的位置

假设我们能在这个时刻检查两个进程的成员。业务数据还没有开始传输。

| 看哪个成员 | Provider 2，有 4 张可用卡 | Proxy 1，绑定 1 张卡 |
| --- | --- | --- |
| `slices_`，BM 保存的本地切片句柄 | 1 个 | 0 个 |
| `sliceInfos_`，供交换的切片描述 | 1 条，内部带 4 段设备 Key | 0 条 |
| `entityInfo_`，供交换的实体描述 | 1 份，内部可携带 4 张卡的端点 | 1 份，描述本机通信端点 |
| 此刻对端是否已因此拿到内容 | 尚未提交本次 Join | 尚未提交本次 Join |

先把这个表画出来，再开始找代码。**卡的数量改变描述里面的内容，池切片的数量决定本例有几条切片描述。**

#### 5.1.1 为什么代码里先导出切片？

在 [SmemBmEntry::AllocDramMem](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L122) 里，先把成功路径的几行放在一起。

```cpp
auto slice = hybm_alloc_local_memory(entity, HYBM_MEM_TYPE_HOST, options.hostVASpace, flags);
slices_.push_back(slice);
hybm_exchange_info dramSliceInfo{};
auto ret = hybm_export(entity, slice, flags, &dramSliceInfo);
sliceInfos_.push_back(dramSliceInfo);
realDRAMSize_ = options.hostVASpace;
```

- `hybm_alloc_local_memory` 返回时，第四讲的同步注册已经成功。现在才有可以查询的注册记录。
- `slices_.push_back(slice)` 保存本进程管理资源要用的句柄。这个句柄用来找对象，不能直接交给另一个进程解引用。
- `hybm_export` 根据句柄找到真实切片，把可交换的内容写进 `dramSliceInfo`。
- `sliceInfos_.push_back(...)` 存下这份交换结果。`realDRAMSize_` 记录本次实际贡献的大小。切片导出失败时，[错误分支](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L132) 返回错误，不能当作已有一份可用的描述继续 Join。

返回外层的 [SmemBmEntry::Initialize](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L198) 后，再执行第二次导出。

```cpp
ret = AllocDramMem(entity, options, flags);
if (ret != SM_OK) {
    SM_LOG_ERROR("alloc dram mem failed, result: " << ret);
    break;
}

bzero(&entityInfo_, sizeof(hybm_exchange_info));
ret = hybm_export(entity, nullptr, HYBM_FLAG_EXPORT_ENTITY, &entityInfo_);
```

若 `AllocDramMem` 失败，实际代码会中断创建。成功时先清空输出结构，再请求实体导出。Proxy 在 [零容量分支](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L111) 已经成功返回，所以跳过了前一次切片导出，仍会走到这一次。

#### 5.1.2 是不是传 nullptr 就代表实体？

带着这个猜测看 [hybm_export](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/hybm_big_mem_entry.cpp#L165)。把两条调用和分支条件放在一起。

```cpp
ExchangeInfoWriter writer(exInfo);
if ((flags & HYBM_FLAG_EXPORT_ENTITY) != 0) {
    auto ret = entity->ExportEntityExchangeInfo(writer, 0);
    if (ret != 0) {
        BM_LOG_ERROR("export entity data failed: " << ret);
        hybm_export_info_free(exInfo);
        return ret;
    }
} else {
    auto ret = entity->ExportSliceExchangeInfo(slice, writer, flags);
    if (ret != 0) {
        BM_LOG_ERROR("export slices: " << slice << " failed: " << ret);
        hybm_export_info_free(exInfo);
        return ret;
    }
}
```

直接决定分支的是 `flags & HYBM_FLAG_EXPORT_ENTITY`。位标记命中时根本不需要一个具体切片，因此 BM 在该位置传 `nullptr`。如果只把切片换成空值却没设置标记，代码仍会进入切片路径，找不到切片就会失败。

注意实体分支还把 0 传给了下层。这个标记在这里已经完成分流职责。要判断一次调用经过哪条路径，断点就打在第 173 行。

#### 5.1.3 writer 为什么没有 return 一大串字节？

`ExchangeInfoWriter writer(exInfo)` 用的是调用者给出的结果对象。[构造函数](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_ex_info_transfer.h#L172) 把 `desc` 置空、`descLen` 置零。每次 [Append](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_ex_info_transfer.h#L183) 把新增内容接在已有字节之后，并更新输出对象。函数返回值只表示操作状态，真正的结果在 `exInfo` 里。

如果写入的是一个 vector，[对应重载](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_ex_info_transfer.h#L218) 先写元素个数，再写元素本身。

```cpp
auto count = static_cast<uint32_t>(items.size());
int ret = Append(count);
if (ret != 0 || count == 0U) {
    return ret;
}
return Append(reinterpret_cast<const void *>(items.data()), count * sizeof(ElementType));
```

这里 `count` 是元素数。若有 5 个 `uint64_t`，数据部分就是 40 字节，另外还有一个 `uint32_t` 的个数字段。`descLen` 的单位是字节。后面读多卡格式会反复用到这个区别。

导出失败时 C 接口调用 [hybm_export_info_free](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/hybm_big_mem_entry.cpp#L153) 清理结果。成功后描述保存在 BM 对象里，[Uninitialize](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L265) 释放切片描述和实体描述。这里复制的是描述数据，200 GiB 的业务池留在原处。

<a id="l5-slice"></a>

### 5.2 切片导出上半段，内存段先把池的范围讲清楚

沿第一次调用进入 [ExportSliceExchangeInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L593)。先看简化后的职责图。

```text
slice 句柄
  ↓ GetMemSlice
realSlice，拿到 GVA、HVA、size
  ├─ currentSegment->Export → HostExportInfo → 先追加到 desc
  └─ ResolveSliceTransportKey → 传输 Key → 再追加到 desc
```

#### 5.2.1 为何还要查一次 slices_？

第三讲见过 `ConvertToId`。传入的 ID 只包含索引和校验所需信息。[Entity](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L605) 如果有 HBM 段会先尝试该段，本例直接看 DRAM。

```cpp
if (realSlice == nullptr && dramSegment_ != nullptr) {
    realSlice = dramSegment_->GetMemSlice(slice);
    currentSegment = dramSegment_;
}
if (realSlice == nullptr) {
    BM_LOG_ERROR("cannot find input slice for export.");
    return BM_INVALID_PARAM;
}

auto ret = currentSegment->Export(realSlice, info);
```

`realSlice` 保存要导出的内存对象，`currentSegment` 保存谁能解释这个对象。[GetMemSlice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L310) 解出索引、查表并校验完整句柄。没找到就返回错误。后面的 `Export` 会用本段的共享池状态，所以除了切片本身，还得找到正确的段。

#### 5.2.2 HostExportInfo 里哪些字段值得读？

在 [HybmConnBasedSegment::Export](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L258) 先确认切片属于当前段、当前对象匹配，并拒绝 Proxy 导出自有切片。成功后先看 [exportMap_](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L274) 是否已有这份段描述。未命中才组装下面的字段。

```cpp
HostExportInfo info;
info.gva = slice->gva_;
info.sliceIndex = static_cast<uint32_t>(slice->index_);
info.rankId = options_.rankId;
info.size = slice->size_;
info.pageTblType = MEM_PT_TYPE_SVM;
info.memSegType = HYBM_MST_DRAM;
info.exchangeType = HYBM_INFO_EXG_IN_NODE;
info.deviceId = static_cast<uint16_t>(options_.devId);
const int32_t localPhy = devicePhyId_ >= 0 ? devicePhyId_ : static_cast<int32_t>(options_.devId);
info.phyDevId = clusterRole_ == HYBM_CLUSTER_ROLE_PROVIDER ? 0U : static_cast<uint16_t>(localPhy);
info.identity = selfIdentity_;
info.shmMode = static_cast<uint32_t>(providerShmMode_);
info.memfdPid = static_cast<int32_t>(providerShmPid_);
info.memfdFd = IsProviderMemfd() ? localShmFd_ : -1;
auto ret = LiteralExInfoTranslater<HostExportInfo>{}.Serialize(info, exInfo);
```

不要按成员声明顺序死记，换成接收方会问的问题。

| 对端想知道什么 | 对应字段 | Provider 2 的例子 |
| --- | --- | --- |
| 这块数据归谁？ | `rankId`、`sliceIndex` | 归 rank 2，本例第一份切片索引 0 |
| 在哪里，能访问多大？ | `gva`、`size` | `B + 400 GiB` 起，长度 200 GiB。若只分到 128 GiB，导出的就是 128 GiB |
| 用哪个段解释？ | `magic`、`version`、`memSegType`、`pageTblType` | [结构默认值](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L33) 给出 DRAM 标识和版本，段类型写 `HYBM_MST_DRAM` |
| 是否有同机共享的条件？ | `identity`、`shmMode`、`memfdPid`、`memfdFd` | 节点身份用于判断同机，后端类型决定后续按文件还是 memfd 路径打开 |
| 这里的 `phyDevId` 就是通信选卡结果吗？ | Provider 分支将它写为 0 | 这里只描述池。真正的多卡端点在实体的传输私有数据里 |

`memfdFd` 有个细节。进程 A 的 fd 数字不能直接拿来当进程 B 中已经打开的 fd。memfd 模式下，对端需要结合进程号和 fd 找到对应文件再打开。文件模式这里填 -1。也不能只凭 `exchangeType` 的名字认定两端已经同机或映射完成。

#### 5.2.3 这里的 string 装的是可以打印的文本吗？

点开 [LiteralExInfoTranslater::Serialize](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_ex_info_transfer.h#L36)。

```cpp
BM_LOG_DEBUG("serialize data length = " << sizeof(DataType));
info = std::string(reinterpret_cast<const char *>(&d), sizeof(DataType));
return 0;
```

它按 `sizeof(DataType)` 复制对象的二进制内容。中间出现零字节也属于有效内容。因此后面用 `info.data(), info.size()` 追加，不能用字符串结束符计算实际长度。[反序列化](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L334) 时还要检查精确长度。

回到 [Entity 的写入位置](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L625)。

```cpp
if (info.size() >= sizeof(exportMagic)) {
    std::memcpy(&exportMagic, info.data(), sizeof(exportMagic));
}
ret = desc.Append(info.data(), info.size());
```

前 8 字节的 magic 用于识别描述类型。读到这里可能会问，下面 `SliceExportTransportKey{exportMagic, ...}` 会不会再写一遍 magic？去看 [它的构造函数](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.h#L44) 和 [实际追加函数](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L480)。本版本的构造函数接收 `mag`，但没有把它另存为成员。尾部依次写 rank、保留字段、地址、Key 数组。画格式图时别多画一个 magic。

还有个容易误读的缓存。`exportMap_` 命中只会让 `currentSegment->Export` 提前返回这段二进制内容。它的调用者 `ExportSliceExchangeInfo` 仍会继续处理传输 Key。

<a id="l5-key"></a>

### 5.3 切片导出下半段，四张卡的注册结果怎样拿出来？

#### 5.3.1 为什么用 HVA 查，最终却写 GVA？

[Entity](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L634) 先把 `realSlice->gva_` 和本地 rank 写进 `transportKey`，再检查是否存在传输管理器且没有使用 AIV SDMA 这条例外路径。

```cpp
SliceExportTransportKey transportKey{exportMagic, options_.rankId, realSlice->gva_};
const bool hasSliceTransport = transportManager_ != nullptr && !(options_.bmDataOpType & HYBM_DOP_TYPE_AIV_SDMA);
ret = ResolveSliceTransportKey(realSlice, hasSliceTransport, transportKey);
if (ret != BM_OK) {
    return ret;
}
if (hasSliceTransport) {
    ret = AppendSliceTransportKey(desc, transportKey);
    if (ret != 0) {
        BM_LOG_ERROR("append transport key failed: " << ret);
        return ret;
    }
}
```

现在进入 [ResolveSliceTransportKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L564)。把 `hasSliceTransport` 为真且切片非空时最关键的三次取值放在一起。

```cpp
auto ret = transportManager_->QueryMemoryKey(realSlice->vAddress_, transportKey.key);
    const uint64_t sliceGva = realSlice->gva_;
        transportManager_->UpdateMemoryKey(transportKey.key,
                                           reinterpret_cast<void *>(static_cast<uintptr_t>(sliceGva)));
```

| 时刻 | 使用哪个地址 | 为什么 |
| --- | --- | --- |
| 本机查注册记录 | `realSlice->vAddress_`，记作 H | 第四讲单卡表就是以 H 为查找键 |
| 描述这块池 | `realSlice->gva_`，记作 G | 对端按全局窗口定位这份切片 |
| 在具体设备上执行访问 | 每张卡的 `regAddress`，如 D0、D1 | 必须与注册时对应卡使用的地址一致 |

请求按 [Compose::QueryMemoryKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L375) → [MultiDevice::QueryMemoryKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L333) → [原生 RDMA::QueryMemoryKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L325) 往下传。同一个 H 最终分别交给各个单卡实例。

#### 5.3.2 打开最里面一层，Key 到底只是 rkey 吗？

```cpp
auto pos = registerMRS_.lower_bound(addr);
if (pos == registerMRS_.end() || pos->first + pos->second.size <= addr) {
    BM_LOG_ERROR("input address not register, addr:" << std::hex << addr);
    return BM_INVALID_PARAM;
}

RegMemResult deviceKey = pos->second;
uint64_t gva = HybmVaManager::GetInstance().TransformVa(deviceKey.address, HVM_HVA, HVM_GVA);
deviceKey.address = (gva != 0 && gva != HVM_INVALID_VA) ? gva : deviceKey.address;
deviceKey.notifyAddr = notifyInfo_.srcAddr;
deviceKey.notifyRkey = notifyInfo_.srcRkey;

WriteStructToKey(deviceKey, key);
```

依次看这四处容易跳过去的代码。

1. `lower_bound(addr)` 用的 [MemoryRegionMap](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/device_qp_common.h#L57) 按 `std::greater` 降序排列。因此查找得到的是起点不大于目标地址的候选项。再用末尾检查排除地址已经落在记录范围之外的情况。对于本例的 H，查到注册时的起点。
2. `RegMemResult deviceKey = pos->second` 复制了一份结果。后面改的是这份副本。本地注册表仍以 H 为键，后续注销仍然能找到原记录。
3. `TransformVa` 尝试把副本中的主机地址换成 GVA。成功时用转换结果，否则先保留原值。随后填充本后端的通知地址和通知 Key。
4. [WriteStructToKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/common/hybm_transport_common.h#L162) 把这份结构按字节写入 `TransportMemoryKey`。原生 RDMA 的这个 Key 比单独的 `rkey` 包含更多信息。其他后端可定义各自内容，不能用一个固定字段表解释所有协议。

回到上层，若切片自身已有非零 GVA，[Compose::UpdateMemoryKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L402) 会拆出不同协议的数据，[MultiDevice::UpdateMemoryKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L350) 再逐卡取出对应部分。[原生 RDMA 的更新](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L346) 把 `deviceKey.address` 设为传入的切片 GVA，再写回这一段，保留各卡自己的 `regAddress`。它不调用 `RaRegisterMR`，没有重复注册。

这里是一个很实用的检查方法。沿卡 1 追踪同一份记录，记下动作前后的两个字段。

```text
本机注册表 registerMRS_[H]    address = H      regAddress = D1
查询得到的副本                 address = G 或 H  regAddress = D1
按非零切片 GVA 更新后          address = G      regAddress = D1
本机注册表仍然保留             address = H      regAddress = D1
```

#### 5.3.3 卡 1 查询失败，能不能先发其余三张卡的 Key？

[逐卡查询](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L338) 只要某个单卡后端返回错误，本轮查询就返回失败。[Device 协议分支](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L381) 把错误继续往上传。[ResolveSliceTransportKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L570) 在独立部署下直接返回错误，避免导出不完整的池访问描述。相同位置的非独立路径会告警并将 Key 置空。这里讲的是本例的 Device 查询失败，Host 协议分支还有独立处理。

如果把卡 1 的部分直接删掉，后续按顺序读取时就会错位。下面手工把这组数据拼起来，你会看到原因。

### 5.4 从单张卡的 Key，拼成一条切片描述

先确定长度单位。[TransportMemoryKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/common/hybm_transport_common.h#L107) 内部是 `vector<uint64_t>`。[WordCount()](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/common/hybm_transport_common.h#L132) 返回元素数，`ByteSize()` 返回字节数。1 个 word 占 8 字节。

```cpp
Result MultiDeviceTransportManager::QueryMemoryKey(uint64_t addr, TransportMemoryKey &key)
{
    key.keys.clear();
    return ForEachCard(__func__, [&](const Card &card, size_t) {
        TransportMemoryKey part;
        auto ret = card.manager->QueryMemoryKey(addr, part);
        if (ret != BM_OK) {
            return ret;
        }
        if (cards_.size() > 1) {
            key.keys.push_back(part.WordCount());
        }
        key.keys.insert(key.keys.end(), part.keys.begin(), part.keys.end());
        return ret;
    });
}
```

在纸上画一个空数组。`key.keys.clear()` 先清掉上一次内容。`ForEachCard` 按 `cards_` 的次序访问每张卡。`part` 只装当前卡的结果。多卡时先追加这一段的 word 数，再追加内容。卡的协议数据可以有不同长度，因此不能靠均分猜边界。

```text
MultiDevice 返回的 Device 数据
[长度0, K0..., 长度1, K1..., 长度2, K2..., 长度3, K3...]

Compose 合并后的数组
[Device 总 word 数, Host 总 word 数, Device 数据..., Host 数据...]

Entity 最终写入这一条切片描述
[HostExportInfo][rankId][reserved][address][数组元素个数][Compose 合并后的数组]
```

中间一层可以看 [WriteDeviceMemoryKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/common/hybm_transport_common.h#L179)。前两个位置记录不同协议的长度。本例没有 Host 数据，第二个位置是 0。最外层的元素个数由 writer 在写 vector 时补上。这三个长度分别回答“一张卡占多长”“整个协议占多长”“整个数组有多少元素”。

如果只有一张可用卡，多卡管理器直接追加单卡结果，不添加逐卡长度前缀。Compose 层的协议长度仍然存在。**判断数据格式要看实际可用卡数，不能只看进程叫不叫 Provider。**

<a id="l5-entity"></a>

### 5.5 第二次导出，实体里究竟放什么？

回到 `SmemBmEntry::Initialize`。Provider 已经有了池描述和访问所需的 Key。假如只把这份切片描述发出去，对端能知道四段 Key 各自对应什么物理卡、哪张网卡吗？

再看一遍 5.4 的数组。里面有长度和内容，没有逐段标注物理卡号。所以还要看另一份描述。

#### 5.5.1 先看 Entity 层的固定信息

打开 [ExportEntityExchangeInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L497)，然后对照 [EntityExportInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.h#L30)。

```cpp
struct EntityExportInfo {
    uint64_t magic{ENTITY_EXPORT_INFO_MAGIC};
    uint32_t rankId{0};
    uint16_t phyDevId{0};
    char nic[64]{};
    uint32_t layerCount{0};
    hybm_data_op_type layers[EXPORT_INFO_MAX_LAYER_COUNT]{};
    uint32_t superPodId{0xFFFFFFFFU};
    uint32_t serverId{0x3FFU};
    int32_t devicePhyId{-1};
    transport::TransportPrivateData transportPrivateData{};

    int AppendTo(ExchangeInfoWriter &desc) const;
};
```

| 字段 | 写入时在做什么 | 下一位使用者 |
| --- | --- | --- |
| `magic`、`rankId` | 辨别描述类别、标识组内成员 | 导入端按 rank 组织对端 |
| `layerCount`、`layers` | 读取本 rank 的协议分层，检查层数上限 | [ImportForLayerProtocols](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L784) 检查层数并交给 TagManager |
| `superPodId`、`serverId`、`devicePhyId` | 取得本地物理拓扑 | [SetRankTopology](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L805) 用来记录对端拓扑 |
| `nic`、`phyDevId` | 保存传输侧提供的网卡与物理设备标识 | 准备通信时使用，多卡细节还要继续读私有数据 |
| `transportPrivateData` | 收集协议后端的端点信息 | Transport 解析每个端点、匹配卡对 |

这里有两个很像的字段。`devicePhyId` 跟 `superPodId` 和 `serverId` 一起由 [GetLocalPhysicalInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L517) 填写。`phyDevId` 先取本地值，传输层返回有效物理号时再被覆盖。不要只看一个标量就认为整台 Provider 只有一张卡。

```cpp
    const auto privateData = transportManager_->GetPrivateData();
    if (privateData.phyDevId != UINT32_MAX) {
        exportInfo.phyDevId = static_cast<uint16_t>(privateData.phyDevId);
    }
    exportInfo.transportPrivateData = privateData;
auto ret = exportInfo.AppendTo(desc);
```

最后由 [AppendTo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L447) 按顺序把实体字段以及私有 IP 和 Key 数组写到 writer。打开对应的 [ReadEntityExportInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L465) 能看到接收端按相同次序读取。对本讲纯 DRAM 的 BM 场景，[没有 HBM 段时](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L540) 可以成功返回。不能把 TRANS 场景要求 HBM 段的分支照搬到这里。

#### 5.5.2 为什么实体里也出现一个 key？

这是本讲最容易混淆的地方。两种数据都用了名为 `key` 的字段，也都可以用 `TransportMemoryKey` 承载。区分它们最简单的办法是看生成它们的函数是否需要某个池的地址。

| 调用 | 必须先指定哪块池吗？ | 这次描述的对象 |
| --- | --- | --- |
| `GetPrivateData()` | 不需要 | 这个通信端点的协议私有信息 |
| `QueryMemoryKey(H, part)` | 需要本机的注册地址 H | 指定内存区域在当前卡上的注册结果 |

以 [原生 RDMA 的 GetPrivateData](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1241) 为例，在默认场景且通知地址有效时，它写入的是 `RdmaNotifyKey`。这解释了为什么没有池的 Proxy 也可以带通信私有数据。端点私有数据为空，也不能直接判定该端点没有对应的池 Key。

### 5.6 四张卡怎样放进一个实体？

[Compose::GetPrivateData](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L913) 在本讲的纯设备协议场景会进入 Device 管理器。先看 [MultiDevice 的第一个判断](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L308)。

```cpp
if (cards_.size() == 1) {
    auto data = cards_.front().manager->GetPrivateData();
    data.phyDevId = cards_.front().phyId;
    return data;
}
```

只打开一张卡时，沿用单卡后端返回的私有数据并补上实际物理号。对端不需要拆一张只有一个元素的卡表。

多张卡时，先读 [Endpoint 的定义](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L26)。

```cpp
constexpr uint64_t CARD_LIST = 0x4D46434152445301ULL;
struct Endpoint {
    uint32_t phyId;
    uint32_t words;
    char nic[64];
    char ip[128];
};
```

`CARD_LIST` 放在整个私有数组开头，标识后面是一串多卡记录。`Endpoint::words` 是**这个端点后面那段私有数据**的长度。这里还没有在说内存切片的 MR。

```cpp
TransportPrivateData data{};
data.phyDevId = cards_.front().phyId;
auto &words = data.key.keys;
words.push_back(CARD_LIST);
for (const auto &card : cards_) {
    auto payload = card.manager->GetPrivateData();
    const auto &nic = card.manager->GetNic();
    Endpoint desc{card.phyId, static_cast<uint32_t>(payload.key.keys.size()), {}, {}};
    std::copy_n(nic.data(), std::min(nic.size(), sizeof(desc.nic) - 1), desc.nic);
    std::memcpy(desc.ip, payload.ip, sizeof(desc.ip));
    auto offset = words.size();
    words.resize(offset + sizeof(desc) / sizeof(uint64_t));
    std::memcpy(words.data() + offset, &desc, sizeof(desc));
    words.insert(words.end(), payload.key.keys.begin(), payload.key.keys.end());
}
```

把循环拆成四个动作。

1. `auto &words = data.key.keys` 直接引用待返回的数组。往 `words` 写入的内容将随 `data` 一起返回。
2. `GetPrivateData` 和 `GetNic` 都向当前这张卡的单卡管理器取值。`Endpoint desc` 记录它的物理号、私有数据长度、网卡名与 IP。
3. `offset = words.size()` 先记追加前的位置，再 `resize` 为固定头腾出空间。`memcpy` 把头放在刚腾出的连续区域，写入的字节数为 `sizeof(desc)`。
4. `insert` 把变长的协议私有数据接在头后面，然后才处理下一张卡。即使私有数据长度为 0，端点头仍然有物理号和网卡等信息。

假设四张可用卡的物理号是 0、2、5、7，按 [OpenDevice 最后排序的结果](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L150) 排列。今天故意选不连续的编号。

```text
数组下标                         0             1             2             3
cards_[i].phyId                 0             2             5             7
实体里的卡表       CARD_LIST | 端点0+私有0 | 端点2+私有2 | 端点5+私有5 | 端点7+私有7
切片里的设备 Key              | 长度+K0     | 长度+K2     | 长度+K5     | 长度+K7
```

图里的 K5 表示物理卡 5 的注册结果。选中物理号 5，要取下标 2 的第三段。写实体时遍历 `cards_`，写 Key 时 `ForEachCard` 也按同一顺序遍历。两份描述通过这个顺序配对。

这里有个重要边界。接收端能发现截断或长度错误，但如果把两段长度合法的 Key 对调，单看分段长度不能证明顺序正确。因此，评审时必须一起核对两个导出循环。

<a id="l5-example"></a>

### 5.7 和我一起手算一个真实单测

打开 [SingleDeviceImportsMatchingCardAndKeys](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2164)。测试为了方便只用两张卡。先别看断言，先读构造输入。

```cpp
MultiDeviceTransportManager sender(COMPOSE_DEVICE_RDMA);
for (uint32_t phy : {1U, 3U}) {
    auto device = std::make_shared<FakeTransportManager>();
    device->nic_ = "roce" + std::to_string(phy);
    sender.cards_.push_back({phy, phy, nullptr, device});
}
mgr.singlePhyId_ = 3;
peer.privateData = sender.GetPrivateData();
ASSERT_EQ(mgr.Prepare(input), BM_OK);
TransportMemoryKey key;
key.keys = {1, 42, 2, 43, 44};
WriteDeviceMemoryKey(key, peer.memKeys.emplace_back());
ASSERT_EQ(mgr.GetTransportPrepareOptions(input, COMPOSE_DEVICE_RDMA, output), BM_OK);
```

发送端按顺序放入物理卡 1、3，网卡分别是 `roce1`、`roce3`。接收方只有一张物理卡 3。测试先只用实体数据调用 `Prepare`，随后再手工构造下面这份设备 Key。数字 42、43、44 是测试值，真实后端有自己的编码。

```text
设备部分的数组下标     0     1     2     3     4
内容                  1    42     2    43    44
```

先用 [WriteDeviceMemoryKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/common/hybm_transport_common.h#L179) 包上协议长度。这份例子只有 Device 协议，因此变成 `[5, 0, 1, 42, 2, 43, 44]`。接收方 [GetTransportPrepareOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L448) 先提取 Device 部分，再把单卡本地端和多卡对端交给 [ProjectPeerCard](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L381)。

来看 [DecodeCards 中实际拆 Key 的循环](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L89)。

```cpp
for (const auto &key : peer.memKeys) {
    size_t pos = 0;
    for (auto &card : cards) {
        if (pos == key.keys.size()) {
            return false;
        }
        auto words = key.keys[pos++];
        if (words > key.keys.size() - pos) {
            return false;
        }
        card.memKeys.emplace_back().keys.assign(key.keys.begin() + pos, key.keys.begin() + pos + words);
        pos += words;
    }
    if (pos != key.keys.size()) {
        return false;
    }
}
```

`pos` 始终指向下一个未消费的位置。把循环中的后缀自增也展开算一次。

| 对应的端点 | 进入时 pos | 执行 `words = key.keys[pos++]` 后 | 拿走哪些内容 | 本轮结束 pos |
| --- | ---: | --- | --- | ---: |
| 物理卡 1，roce1 | 0 | words = 1，pos = 1 | `[42]` | 2 |
| 物理卡 3，roce3 | 2 | words = 2，pos = 3 | `[43, 44]` | 5 |

最后 `pos == key.keys.size()`，说明两段都正好读完。双方有唯一的共同物理号 3，[选卡结果](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L429) 取到整个第二个远端对象，其中已经装好了网卡和这张卡对应的内存 Key。

再打开测试的答案。

```cpp
const auto &selected = output.options.at(1);
EXPECT_EQ(selected.nic, "roce3");
EXPECT_EQ(selected.privateData.phyDevId, 3U);
EXPECT_TRUE(selected.privateData.key.keys.empty());
ASSERT_EQ(selected.memKeys.size(), 1U);
EXPECT_EQ(selected.memKeys.front().keys, (std::vector<uint64_t>{43, 44}));
EXPECT_EQ(mgr.UpdateRankOptions(input), BM_OK);
```

特别看第 2189 行。`selected.privateData.key.keys.empty()` 成立，下一行却能得到一条内存 Key。这恰好证明端点私有数据和内存注册结果是两套内容。

#### 把最后一个 44 删掉会怎样？

`key.keys` 只剩 `[1, 42, 2, 43]`。第二张卡说要取 2 个 word，剩余量却只有 1。第 96 行检查失败，后面的端点不能再按一份成功的准备结果使用。[测试后半段](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2193) 对 `UpdateRankOptions` 和 `Prepare` 都断言了错误返回。另一个[截断测试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2201)还单独截断了实体中的端点数据。

<a id="l5-join"></a>

### 5.8 两份描述是怎样交给组管理的？

回到 [SmemBmEntry::Join](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L298)。前面我们一直在 BM 对象里准备数据，现在才构造 `RankFullInfo` 并交给组管理器。

```cpp
RankFullInfo info{groupMgr->GetLocalRankId()};
// 角色由本 rank 申请的内存推导（见 Initialize）：Proxy 与 Proxy 之间不建链。
info.role = rankRole_;
if (coreOptions_.deploymentMode == HYBM_DEPLOYMENT_MODE_STANDALONE) {
    info.protocol = SMEM_RANK_PROTOCOL_STANDALONE;
}
if (entityInfo_.descLen > 0 && entityInfo_.desc != nullptr) {
    info.baseInfo.insert(info.baseInfo.end(), entityInfo_.desc, entityInfo_.desc + entityInfo_.descLen);
}
for (auto &[data, len] : sliceInfos_) {
    if (len == 0 || data == nullptr) {
        continue;
    }
    Bytes bytes(data, data + len);
    info.externalInfo.emplace_back(std::move(bytes));
}
if (auto joinRet = groupMgr->Join(info); joinRet != SM_OK) {
    SM_LOG_ERROR("SmemBmEntry::Join failed, result: " << joinRet);
    TP_TRACE_END(TP_SMEM_GROUP_JOIN_RANK, 1);
    return SM_ERROR;
}
```

1. 构造函数收到本地 rankId。`role` 来自本地角色，独立部署另外填写 `SMEM_RANK_PROTOCOL_STANDALONE` 标记。这个字段用于组管理识别部署方式，不要把它当作已经选好的 RDMA 设备卡。
2. `entityInfo_.desc` 非空且长度有效时，把字节复制到 `baseInfo`。这里放本 rank 的实体描述。
3. 遍历 `sliceInfos_` 时，`auto &[data, len]` 拆开一条本地交换记录。空记录跳过，非空记录按长度复制成独立的 `Bytes`，再移入 `externalInfo` 的一个元素。它没有去遍历四张卡。
4. `groupMgr->Join(info)` 取得这位成员准备好的整份信息。此时本讲的导出流程结束。

```text
Provider 2                                 Proxy 1
RankFullInfo                               RankFullInfo
├── rankId = 2                             ├── rankId = 1
├── role = Provider                        ├── role = Proxy
├── 独立部署标记                            ├── 独立部署标记
├── baseInfo                               ├── baseInfo
│   └── 一个实体，四个设备端点               │   └── 一个实体，一个设备端点
└── externalInfo                           └── externalInfo
    └── [0] 一份池描述与四段设备 Key             空
```

上图是逻辑内容。控制面交换的是描述，业务池没有被复制进 Config Store。

#### 导出和导入为何顺序不同？

在本地，切片刚分配并注册完成，`AllocDramMem` 手里正好拿着它的句柄，可以顺手导出。创建流程随后再导出整个实体。到 Join 时，这两部分已经按字段分开保存。

接收端关心的是依赖顺序。[OnAddToWhitelist](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L880) 先处理 `baseInfo` 里的通信身份，再处理 `externalInfo` 里真实存在的池。这样，Provider 也可以接纳一个没有切片的 Proxy。

看 [EntityImportPreparesBothPeersAndOnlyProviderAddsKeys](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1513)。测试先用 `ImportForTransport(false)` 准备两个对端，两者的内存 Key 都为空。之后仅给一个对端补入 Key，再用 `ImportForTransport(true)` 更新。两个对端都保留，只有一个带内存 Key。具体回调如何触发留给下一讲。

<a id="l5-diff"></a>

### 5.9 对照 master，这次改动最值得讲哪几行？

| master 86e4ccd5 | refac c27a073a | 改动在流程中的作用 |
| --- | --- | --- |
| [Provider 把控制服务 URL 写进实体的 nic 字段](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L589) | [统一由 Transport 提供 NIC 和私有数据](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L519)，[多卡管理器打包端点](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L308) | 把如何联系每张卡的信息交给通用传输路径处理 |
| [Provider 写专用 HYBM_DRAM_PROVIDER 类型](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L302) | [统一写 HYBM_MST_DRAM](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L286)，[Join 显式带角色和独立部署标记](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L300) | 组管理可以根据成员信息识别角色，不必从池内存格式推断身份 |
| [providerServer_ 单独 ExportMemoryKey](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L660) | [从公共管理器 QueryMemoryKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L569) → [逐卡查询](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L333) | 用第四讲对应的单卡注册结果生成导出内容 |
| [旧 ADD 已经先导入实体](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L869) | [现在仍先实体、再切片](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L872) | 保留已有次序，重点是传输层能分别处理端点准备与内存 Key 补充 |

**为什么没给每张卡分配一个 rank？** 组管理要管理一个进程的加入、退出和一份共享池。哪张卡提供哪一条通信路径是传输层内部的选择。把设备数直接变成成员数，连第三讲的窗口编号和本讲的一份池描述都要跟着改变。

### 5.10 如果轮到你向同事讲

> Provider 创建完成时，BM 保留两种交换信息。实体里有 rank 和通信端点，多卡 Provider 把各卡的端点放到同一份传输私有数据中。切片里有池的全局地址、有效长度、共享方式和每张卡的访问 Key。
>
> 两边都按同一张卡表的顺序写，所以导入后可以把端点和对应的 Key 放回同一个对端卡对象。Proxy 没有自有池，仍然需要导出实体。Join 再把实体放进 baseInfo，把每份有效切片放进 externalInfo，并单独声明角色与部署方式。
>
> 这次改动保留了实体、切片和组管理的主流程，将专用服务里的端点与 Key 导出交给公共传输管理器。多卡带来更多端点和注册信息，成员和共享池数量不变。

### 5.11 合上代码，试着讲给别人听

1. 第一次 `hybm_export` 传入 `slice`，第二次传 `nullptr`。到底哪一项决定导出内容？
2. 一张卡的端点私有数据为空，能不能同时存在有效的池 Key？举出单测里的证据。
3. 物理号为 0、2、5、7 的四张卡，选中物理卡 5 应该取哪一段？如果只打开了一张卡，还要读逐卡长度前缀吗？
4. 能否用 `sliceInfos_.size()` 判断这个 rank 有几张卡？能否用空的 `externalInfo` 推断对方不需要通信？
5. 第四讲的 H、D1 和第三讲的 G，导出原生 RDMA Key 时各自用在哪里？

<details>
<summary>展开看答案，重点核对第 2 和第 5 题</summary>

1. `HYBM_FLAG_EXPORT_ENTITY` 决定分支。`nullptr` 表示实体导出无需指定某一份切片。
2. 可以。`SingleDeviceImportsMatchingCardAndKeys` 中选出的端点私有 Key 为空，而对应的内存 Key 为 `[43, 44]`。
3. 取下标 2，即第三段。单卡没有 MultiDevice 额外添加的逐卡长度前缀，仍要按外层协议格式取设备数据。
4. 都不能。切片数和卡数是不同维度。Proxy 通过实体发布端点，不必提供自有池。
5. H 用来查本机注册表，D1 留在该设备注册结果的 `regAddress`，G 用于对端识别切片，并在非零时写入导出副本的 `address`。本地表仍由 H 索引。

</details>

---

**继续阅读**　[第六讲 · Join 与 Config Store](#lesson-6)

<a id="lesson-6"></a>

## 第六讲 · Join 与 Config Store，Proxy 1 加入时，谁在等谁？

第五讲结束时，Provider 2 已经把四张卡的端点放进一份实体描述，把一份池的注册结果放进切片描述。Proxy 1 只有自己的实体描述。现在让 Proxy 1 加组，先想一个问题。

**Proxy 1 已经导入两份池，自己这边连 0 和 2 也都成功了。能不能向业务返回 Join 成功？**

还差两件事。GM 要确认 0 和 2 各自处理 1 的方向也完成了。随后，1 本地要收到激活通知，唤醒正在等结果的调用者。读完这一讲，你应该能指出哪一行检查反向，哪一行真正唤醒业务。

[两个返回点](#l6-join) · [角色与协议](#l6-role) · [首次筛选](#l6-filter) · [四个方向](#l6-add) · [跟踪一条 ACK](#l6-ack) · [手算激活](#l6-active) · [对照 master](#l6-diff) · [自测](#l6-quiz)

### 6.1 先画出这一次入组前后，哪些关系发生了变化

沿用第一讲的机器和卡号。为了只观察一次 Join，假定 0、2、3 已经依次加入并且处于 ACTIVE，组里没有并发退组、重连或扩容。设 `maxRanks_ = 4`，四个 rank 都声明 Device RDMA，拓扑有效，不配置同机专用层。这个条件让我们可以逐行代入后面的 `ShouldLink`。

```text
节点 A                                      节点 B
Provider 0   四张卡、一份 200 GiB 池        Provider 2   四张卡、一份 200 GiB 池
Proxy 1      NPU 0、本地池 0，正在加入      Proxy 3      NPU 1、本地池 0

加入前已完成     0 ↔ 2    0 ↔ 3    2 ↔ 3
本次需要增加     1 ↔ 0    1 ↔ 2
本次直接跳过     1 ↔ 3
```

每个双向箭头拆成两个独立的处理方向。**`1 → 2` 读作“在 rank 1 上处理 rank 2”。** GM 把 2 的资料发给 1，1 处理完回报 GM。这个箭头既不表示 TCP 消息的发出方向，也不表示将来 Copy 的读写方向。下文所有表都沿用这个约定。

把调用者分开，后面的函数名就好记了。

| 在哪一侧 | 它知道什么 | 它负责什么 |
| --- | --- | --- |
| 发起 Join 的 BM | 本 rank 的实体、切片、部署方式 | 组织 `RankFullInfo`，等待本地激活 |
| Config Store 服务端的 GM | 当前组成员、导出描述和各方向进度 | 挑选对端、分发命令、接收确认、宣布激活 |
| 每个收到命令的进程，包括已经 ACTIVE 的进程 | 自己的 Entity、GM 发来的对端描述 | BM 调 HYBM 做导入、映射和连接，向 GM 回报结果 |

四张卡的选择留在端点侧。GM 只把 Provider 2 当作一个 rank，向 1 分发一份 2 的资料。200 GiB 的业务内容一直留在原处。

<a id="l6-join"></a>

### 6.2 从调用者开始，为什么同一个函数里等了两次？

打开 [SmemBmEntry::Join](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L283)。先折叠参数填充和错误处理，只看等待关系。下面是按执行顺序压缩的示意。

```text
SmemBmEntry::Join
  创建 joinComplete_，准备接收本地激活通知
  构造 info
  调 groupMgr->Join(info)             等 CONTROL_JOIN 的响应
  取 joinComplete_ 的 future
  调 future.wait_for(...)             等本地激活回调兑现 promise
  返回 SM_OK
```

**第一处等什么？** [GetCoreStore 和 dynamic_cast](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L290) 取得支持组管理的接口。沿本讲的 TCP Store 路径，进入 [TcpConfigStore::Join](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L176)。

```cpp
{
    std::lock_guard<std::recursive_mutex> lock(mutex_);
    localRankInfo_ = info;
}
SmemMessage request = SmemMessage::PackJoin(info);
request.requestId = (static_cast<uint64_t>(info.rankId + 1) << REQUEST_ID_RANK_SHIFT) | g_clientMsgSeq.fetch_add(1);
auto packedRequest = SmemMessagePacker::Pack(request);
auto response = SendMessageBlocked(packedRequest);
```

- `localRankInfo_ = info` 留下本 rank 的一份副本。后来 [上报链路状态](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L1264) 会重新使用这份资料。后面的 `request` 是这次待发的控制消息。
- `PackJoin` 组装 JOIN 的各字段，`requestId` 标识这次请求，`SmemMessagePacker::Pack` 再把整条消息编码成发送缓冲区。
- `SendMessageBlocked` 等待本次请求的响应。空响应或结果码非零都会报错。服务端的对应入口是 [HandleControlJoin](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L1946)，它解包后调用 [CheckIn](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L1959)，失败就回复错误。成功路径上还有可选的 etcd 持久化，再 [回复 SUCCESS](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L1983)。这个响应能证明服务端接受了登记。

**第二处等什么？** 回到 [BM 的 Join](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L314)。第一处调用失败会直接返回。成功后还要执行下面这段。

```cpp
const uint32_t groupJoinTimeoutSec =
    mf::MfEnvUtil::GetOptionalUintOrDefault(mf::env::MF_GROUP_JOIN_MAX_TIMEOUT, MF_GROUP_JOIN_DEFAULT_TIMEOUT);

auto future = joinComplete_->get_future();
if (future.wait_for(std::chrono::seconds(groupJoinTimeoutSec)) != std::future_status::ready) {
    SM_LOG_ERROR("SmemBmEntry::Join timeout waiting for PROMOTE_TO_ACTIVE, rank=" << options_.rank);
    // Clean up server-side state so the rank can retry Join cleanly
    SM_LOG_DEBUG("SmemBmEntry::Join timeout, sending group leave for cleanup, rank: " << options_.rank);
    groupMgr->Leave();
    TP_TRACE_END(TP_SMEM_GROUP_JOIN_RANK, 1);
    return SM_ERROR;
}
```

`future` 是读取结果的一侧。`wait_for` 看共享状态有没有就绪，等多久由这里读到的秒数决定。超时会尝试 `Leave()` 清理服务端登记，然后返回 `SM_ERROR`。这段计时从进入等待算起，不能拿它代表前面网络请求的全部耗时。

为什么 [创建 promise](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L289) 一定要放在发送前？服务端安排任务与回复 JOIN 可以交错，特别是第一个成员可能根本没有待连的对端。即使激活回调先于 `get_future()` 执行，已经写入的结果也能被读到。画时序图时不要强行给“收到 JOIN 响应”和“收到第一条 ADD”规定先后顺序。

<a id="l6-role"></a>

### 6.3 把两端的 Join 参数摊开，分清三个容易混用的概念

[Initialize](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L148) 调用 [DeriveRankRole](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.h#L110)。这里传入本地配置的 host 和 device 容量，两者都为零得到 PROXY，有任意一项非零得到 PROVIDER。全组的池上限、进程预留的地址窗口、卡的数量，都没有参与这个表达式。

```cpp
static uint8_t DeriveRankRole(uint64_t localDRAMSize, uint64_t localHBMSize) noexcept
{
    return (localDRAMSize == 0 && localHBMSize == 0) ? SMEM_GROUP_RANK_ROLE_PROXY : SMEM_GROUP_RANK_ROLE_PROVIDER;
}
```

再看 [Join 填写消息](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L298)。其中独立部署的协议标记是这次 PR 增加的。

```cpp
RankFullInfo info{groupMgr->GetLocalRankId()};
// 角色由本 rank 申请的内存推导（见 Initialize）：Proxy 与 Proxy 之间不建链。
info.role = rankRole_;
if (coreOptions_.deploymentMode == HYBM_DEPLOYMENT_MODE_STANDALONE) {
    info.protocol = SMEM_RANK_PROTOCOL_STANDALONE;
}
```

| 字段 | Provider 2 上报 | Proxy 1 上报 | 哪个问题用它回答 |
| --- | --- | --- | --- |
| `rankId` | 2 | 1 | 这份资料属于哪个组成员？ |
| `role` | PROVIDER | PROXY | 本 rank 是否贡献池容量？ |
| `protocol` | STANDALONE | STANDALONE | 这份成员信息用哪种组管理协议标记？ |
| `baseInfo` | 一份实体描述，含多卡信息 | 一份实体描述，含单卡信息 | 对端如何认识我？GM 可从头部读到哪些传输层与拓扑？ |
| `externalInfo` | 本例一条池切片 | 空列表 | 对端还能导入哪些池？ |

**三个概念分开讲。** `role` 说贡献容量，`protocol` 区分成员类型，`baseInfo` 里的 `layers` 说数据传输能力。例如一个贡献 100 GiB 的普通融合 BM rank，角色也会是 PROVIDER，组管理协议仍可以是 DEFAULT。Device RDMA 是数据传输层，不能拿来填 `info.protocol`。HYBM 初始化里看到的 `isProvider` 是局部判断，GM 不会跨进程去读取那个变量。

跟着 [PackJoin](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L362) 手动打一次包。`CONTROL_JOIN` 标明命令，`userDef` 保存 rankId，下面是 `values[0]` 的布局。

```text
[实体长度 u64] [实体字节] [切片数 u64] { [切片长度 u64] [切片字节] } × 切片数
[protocol u8] [role u8]
```

Proxy 1 把切片数写为 0，后面直接跟两个标签。服务端 [UnpackJoin](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L406) 对缺失的尾部标签分别以 DEFAULT 和 UNKNOWN 兜底。空切片不会把角色自动改成 PROXY。[master 的 PackJoin](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L362) 已有这两个尾部字段，PR 在 [协议常量](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/smem_group_manager_def.h#L29) 增加 STANDALONE 的取值 2。另一个容易误看的 diff 在 [PackLinkStateResponse](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L488) 和 [UnpackLinkStateResponse](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L537)，为独立部署回报链路状态时保留协议。那是另一种消息，它的角色在前、可选协议在后。

### 6.4 CheckIn 保存哪些资料，又用它们做什么决定？

进入 [SmemGroupManagerServer::CheckIn](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L164)。先看入口拒绝条件。越界 rank 不能登记，仍在 `pendingLeaves_` 中的旧成员还在等清理，普通 BM 重复登记同一个非 IDLE 的 rank 也会被拒绝。源码对 TRANS 重连有单独处理，本例走 BM。

```cpp
rankBase_[info.rankId] = info.baseInfo;
rankExternal_[info.rankId] = info.externalInfo;
// 角色必须先于建链循环写入：ShouldLink 会同时读本 rank 与对端 rank 的角色和拓扑。
rankRole_[info.rankId] = info.role;
UpdateRankLinkInfoLocked(info.rankId, info);
ClearRankTransientLocked(info.rankId);

states_[info.rankId] = RANK_CHECKED_IN;
aliveRanks_.insert(info.rankId);
```

把 `info.rankId` 换成 1 读一遍。

1. `rankBase_[1]` 保存 Proxy 的实体描述，稍后要发给 0 和 2。`rankExternal_[1]` 保存空列表。即使后一项为空，前一项仍然要发。
2. `rankRole_[1]` 写入 PROXY。循环马上要读它和 `rankRole_[3]`，否则第一次判断可能漏掉两个 Proxy。
3. `UpdateRankLinkInfoLocked` 维护独立 Provider 集合，提取传输层与拓扑。`ClearRankTransientLocked` 移除这个编号的待处理链路查询和恢复中标志。
4. `RANK_CHECKED_IN` 代表已经登记。`aliveRanks_` 记录成员存在。此时还没拿到任何本轮建链成功的证据。

展开第 3 步，读 [UpdateRankLinkInfoLocked](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L411) 的两个部分。

```cpp
if (info.protocol == SMEM_RANK_PROTOCOL_STANDALONE && info.role == SMEM_GROUP_RANK_ROLE_PROVIDER) {
    providerRanks_.insert(rankId);
} else {
    providerRanks_.erase(rankId);
}
const auto metadata = ParseRankLinkMetadata(info.baseInfo);
rankLayerMask_[rankId] = metadata.layerMask;
rankSuperPodId_[rankId] = metadata.superPodId;
rankServerId_[rankId] = metadata.serverId;
rankLinkInfoValid_[rankId] = metadata.valid;
```

前半段的条件要同时成立。2 是独立 Provider，加入集合。1 是独立 Proxy，走 `erase`，即使同一个编号之前做过 Provider，也不能保留旧身份。融合 BM 即使贡献内存，也过不了 STANDALONE 这一项。这个集合影响 [周期性链路查询](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L894) 和 [退组时的等待逻辑](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L369)。接下来的 `ShouldLink` 并不查询这个集合。

后半段只从 `baseInfo` 提取决策需要的信息。[ParseRankLinkMetadata](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L57) 按写入顺序读取 magic、rankId、phyDevId、固定长度 NIC 字段、layerCount、层数组、superPodId、serverId。它检查 magic、读取边界和层数上限，把有效层按位或成 `layerMask`。GM 不需要解读每张卡的私有数据或内存 Key。

**为什么 diff 里少读了一个 role？** 对照 [旧版实体头读法](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L81)，旧版在 rankId 后多读一个 16 位角色。第五讲当前的实体头在 rankId 后直接写 phyDevId。若读端还多吃两个字节，后面的字段都会错位。JOIN 外层明确携带的 `info.role` 仍然保留。看到这里要能分清外层 JOIN 标签和内部实体序列化格式。

<a id="l6-filter"></a>

### 6.5 代入三个对端，亲手执行 ShouldLink

[登记循环](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L217) 只考虑其他 ACTIVE 或 CHECKED_IN 的成员。后者也包含正在同时加入的成员。再进 [ShouldLink](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L428)，按提前返回的顺序读。

| 先后 | 碰到的情况 | GM 的处理与理由 |
| --- | --- | --- |
| 1 | 下标越界或自己连自己 | 返回 false |
| 2 | 双方都是 PROXY | 返回 false，双方都没有可供对端导入的池 |
| 3 | 任一实体头解析无效，任一层掩码为 0，或拓扑字段不完整 | 返回 true，保留候选，后续由实际导入和建链判断。此处没有证明可达 |
| 4 | 信息完整 | 计算两个端点共同声明的层，再检查这些层能否覆盖所在的地址域 |

在第 3 步验证一个边界。即使两个 Proxy 都没配置分层信息，第 2 步也早已返回 false。调换两步就会为无池的两端制造多余任务。

第 4 步值得逐行看。层掩码定义在 [文件开头](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L33)。

```cpp
const bool samePod = rankSuperPodId_[src] == rankSuperPodId_[dst];
const bool sameNode = samePod && rankServerId_[src] == rankServerId_[dst];
const uint32_t common = rankLayerMask_[src] & rankLayerMask_[dst];
if (sameNode && ((rankLayerMask_[src] | rankLayerMask_[dst]) & kSameNodeRankLayers) != 0U) {
    return (common & kSameNodeRankLayers) != 0U;
}
return (common & (samePod ? kRemoteNodeRankLayers | kSdmaRankLayers : kRemoteNodeRankLayers)) != 0U;
```

- `samePod` 比较超节点。`sameNode` 还要求 serverId 相同。不同超节点里出现相同的 serverId 不够。
- `common` 用按位与求交集，只有双方都声明的层才留下。
- 同机条件里的 `|` 是问“有任一端声明了同机层吗”。只要有，就要求交集里也有同机层，包括 SDMA、AIV_SDMA、MTE 或 HOST_SHM。只有一边声明 HOST_SHM，即便双方还共同声明 Device RDMA，在该分支也会被过滤。
- 如果没走这个分支，同一超节点允许共同的远端传输层或 SDMA 类层。不同超节点只看共同的远端传输层。同机两端都仅有 Device RDMA 时，也会落到最后一行。

| 代入 | 走过的分支 | 结论 |
| --- | --- | --- |
| 1 与 0 | 同机，两端都仅声明 Device RDMA，没有同机专用层，最后一行命中共同的设备传输层 | 安排两个方向 |
| 1 与 2 | 跨机，双方共同声明 Device RDMA | 安排两个方向 |
| 1 与 3 | 双方 PROXY，在读取拓扑前已返回 | 跳过两个方向 |
| 0 与 2 | 两个 Provider 没有角色禁令，示例中有共同层 | 在此前入组时已建立，本轮无需重建 |

换个条件检验理解。假设 2 只声明 HOST_SHM，1 仍只有 Device RDMA，跨机且头部信息完整。两者没有共同的远端层，1 与 2 也会被过滤。仅凭“一个 Provider 加一个 Proxy”无法保证会发 ADD。

<a id="l6-add"></a>

### 6.6 两个对端，为什么有四条 ADD 任务？

看 [CheckIn 的循环体](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L223)。对端 2 通过筛选后，先在锁内设置两个方向的状态。

```cpp
uint32_t fwdIdx = LinkIndex(info.rankId, i);
uint32_t revIdx = LinkIndex(i, info.rankId);
links_[fwdIdx] = LINK_EXCHANGING;
links_[revIdx] = LINK_EXCHANGING;
transitions_[fwdIdx] = {now, 0};
transitions_[revIdx] = {now, 0};
AddActiveLink(fwdIdx);
AddActiveLink(revIdx);
```

- `fwdIdx` 表示新成员处理旧成员。`revIdx` 表示旧成员处理新成员。[LinkIndex](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L406) 把二维表压成一维数组，公式是 `src * maxRanks_ + dst`。
- `links_` 写进度，`transitions_` 记下本轮开始时间和重试次数，后面扫描时就知道等了多久。
- `AddActiveLink` 把有工作要做的方向纳入扫描。这里的 active 不能读成 rank 已经 ACTIVE，两个方向刚刚进入 EXCHANGING。

锁内还把通过筛选的成员收进 `aliveBases`。离开锁后，[为每个对端排两条任务](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L240)。

```cpp
for (auto &[rankId, baseInfo] : aliveBases) {
    addTasks.push_back({SendOp::ADD, rankId, info.rankId, LinkIndex(rankId, info.rankId)});
    addTasks.push_back({SendOp::ADD, info.rankId, rankId, LinkIndex(info.rankId, rankId)});
}
EnqueueBatchSend(std::move(addTasks));
```

代入 `rankId = 2`、`info.rankId = 1`。第一条让 2 处理 1，第二条让 1 处理 2。下表按谁接到命令排序，方便对照进程日志。

| 逻辑方向 | `links_` 下标 | GM 发给谁 | 这位接收者要导入什么 |
| --- | --- | --- | --- |
| 1 → 0 | 1 × 4 + 0 = 4 | Proxy 1 | 0 的实体和一份切片 |
| 1 → 2 | 1 × 4 + 2 = 6 | Proxy 1 | 2 的实体和一份切片 |
| 0 → 1 | 0 × 4 + 1 = 1 | Provider 0 | 1 的实体，切片数为 0 |
| 2 → 1 | 2 × 4 + 1 = 9 | Provider 2 | 1 的实体，切片数为 0 |

**从哪行能证明 GM 发给了谁？** 进 [SendBatchAddRemove](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1086) 的 ADD 分支，盯住取数据和发消息时用的两个下标。

```cpp
for (auto *t : group) {
    RankFullInfo base;
    base.rankId = t->dstRank;
    base.baseInfo = rankBase_[t->dstRank];
    base.externalInfo = rankExternal_[t->dstRank];
    bases.push_back(base);
}
```

这里先从 `dstRank` 取实体和切片。函数最后 [调用 sender_(srcRank, packed)](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1127)，真正收包的是 `srcRank`。例如 `srcRank=1, dstRank=2` 时，`bases` 里装的是 2 的资料，网络上的控制消息从 GM 发往 1。看 [PackAddToWhitelist](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L195) 也能验证，单个 peer 写入的是 rankId、实体和切片，并没有照搬 JOIN 末尾的两个标签。

为什么有时只能在 1 的日志里看到一次 ADD？[ProcessBatch](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1066) 用 `srcRank` 和操作类型分组。如果四项在同一批，GM 可以给 1 发一条含 `[0, 2]` 的 ADD，给 0 和 2 各发一条含 `[1]` 的 ADD。**两对关系、四个方向、同批时三条 ADD 消息。** 分批或重试后实际消息数可以变化。

### 6.7 进入接收进程，为什么看到 return 0 还要继续往下追？

以 1 收到 `[0, 2]` 为例。这里有两组回调，名字很像。看谁负责排队，谁负责真正执行，读代码会快很多。

```text
收到 ADD
  TcpConfigStore::HandleAddToWhitelist          解包
  SmemGroupManagerClient::AddToWhitelist        转给已注册的 executor 回调
  executor->onAddToWhitelist_                    复制资料、入队，返回 0
                         ↓ 异步执行
  dispatcher 调用注册的 whitelist 回调          在 peerMutex_ 保护下进入 BM
  SmemBmEntry::OnAddToWhitelist                 导入实体和切片，记录 peer
  dispatcher 发 ADD_ACK                         把执行结果报给 GM
```

从 [HandleAddToWhitelist](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L1170) 跳到 [AddToWhitelist](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_client.cpp#L19)，再看 [RegisterExecutorCallbacks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L833)。

```cpp
executor->onAddToWhitelist_ = [asyncMgr](uint32_t rankId, const std::vector<RankFullInfo> &others, uint64_t reqId) {
    std::vector<RankFullInfo> copy(others);
    asyncMgr->EnqueueAddToWhitelist(rankId, std::move(copy), reqId);
    return 0;
};
```

`others` 来自本次解包，异步任务可能稍后才跑，所以先复制到 `copy`，再移动进队列。这里的 0 表示回调执行了入队操作。它还没有拿到任何 HYBM 导入结果。

再读 [RegisterAsyncCallbacks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L806) 绑定给 dispatcher 的工作。

```cpp
asyncMgr->SetWhitelistCallback([this](uint32_t rankId, const std::vector<RankFullInfo> &others, uint64_t reqId) {
    std::lock_guard<std::mutex> lock(peerMutex_);
    return reconnectManager_->ImportAfterReconnectCleanup(others,
                                                          [&] { return OnAddToWhitelist(rankId, others, reqId); });
});
```

`peerMutex_` 保护本地 peer 状态。`ImportAfterReconnectCleanup` 处理可能的重连清理，本轮正常路径继续进入 [OnAddToWhitelist](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L872)。先把 trace 宏折起来读。

```cpp
auto importRet = ImportPeerEntities(others);
if (importRet != SMEM_OK) {
    return importRet;
}

auto sliceRet = ImportPeerSlices(others);
if (sliceRet != SMEM_OK) {
    return sliceRet;
}

for (const auto &other : others) {
    removedPeers_.erase(other.rankId);
    addedPeers_[other.rankId] = other;
}
```

1. `ImportPeerEntities` 处理“对方是谁、如何与它通信”。失败就返回，后续切片处理不会运行。
2. `ImportPeerSlices` 处理“对方有哪几块内存”。[它先累计这一批的切片总数](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L927)。在 1 上，`[0, 2]` 合计两份。在 2 上，`[1]` 合计零份，直接返回成功。此时 2 已跑过实体导入。
3. 两步都成功才清理这个 rank 之前的移除标记，并保存最近一次 ADD 的描述。后面判断 ESTABLISH 指向的是否仍为同一实例，就能拿到对照物。

因此，**Provider 也有导入工作**。Proxy 给不了 Provider 一块远端池，但可以给它建立对端所需的实体资料。第七讲沿这两个 Import 函数进 HYBM，解释尚未拿到内存 Key 时可以先做哪些准备。

<a id="l6-ack"></a>

### 6.8 单独跟一次 1 → 2，什么时候算交换完成，什么时候算连接完成？

先只看 `links_[6]`。[dispatcher 调用业务回调](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L236) 得到 `overallRet`，再 [组装 ADD_ACK](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L250)。同一批对端共用一个回调结果，[DefaultResult](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L221) 把成功映射为 0、失败映射为 -1。以 `[0, 2]` 为例，成功得到 `targets=[0,2]`、`results=[0,0]`。服务端仍按每个目标逐项处理。

[OnControlAck](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L965) 跳过非零结果，[ApplyAckToLink](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L998) 再用 `senderRankId` 和 `targetRankId` 定位方向。1 回报目标 2，更新下标 6。反方向下标 9 要等 2 自己回报。

| 状态 | 谁让它进入这个状态 | 此时能确认什么 |
| --- | --- | --- |
| `LINK_EXCHANGING` | CheckIn 收录此方向，安排 ADD | GM 开始等待导入结果 |
| `LINK_EXCHANGED` | 收到该方向的成功 ADD_ACK，且此前为 EXCHANGING | 这一侧完成 ADD，可以安排 ESTABLISH |
| `LINK_CONNECTING` | 对 EXCHANGED 方向发送 ESTABLISH 成功并更新发送状态 | 命令已发，仍在等执行结果 |
| `LINK_CONNECTED` | 收到该方向的成功 ESTABLISH_ACK，且此前为 CONNECTING | 这一侧完成连接阶段，另一侧进度独立 |

最容易漏的是中间两行。**ADD_ACK 处理函数只改状态。谁真正发起 ESTABLISH？** 从 [TransitionDriverTask](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1379) 跟到 [DrivePendingTransitions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L820)。它扫描待处理方向，[ScanLinkStates](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L651) 把 EXCHANGED 交给 [HandleLinkExchanged](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L622)。

```cpp
if (ctx.tr.retryCount == 0 || IsTimeout(ctx.elapsedMs)) {
    ctx.tr.retryCount++;
    STORE_LOG_WARN("[GM][Server][Event] link EXCHANGED retry " << ctx.tr.retryCount << "/" << LINK_QUERY_MAX_RETRIES
                                                               << " src=" << ctx.srcRank << " tgt=" << ctx.dstRank
                                                               << ", will retry later");
    establishJobs.push_back({ctx.srcRank, ctx.dstRank, ctx.linkIdx});
}
```

`retryCount == 0` 覆盖第一次调度。即使日志用了 retry 这个词，也可能是第一次安排。超过等待时间还能再次调度，前面另有重试限制。`establishJobs` 里加入的是当前方向，代码这里没检查反向是否 EXCHANGED。故 1 → 2 可以先获调度，不必等 2 → 1 的 ADD_ACK，更不用等全组所有 ADD 结束。

再跟 [EnqueueLinkJobs](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L887) → [SendBatchEstablish](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1130) → [UpdateLinksAfterBatch](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1253) → [更新为 CONNECTING](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1229)。ESTABLISH 同样携带对端描述，见 [打包代码](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L301)。接收方 [解包后](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L1215) 经 [入队回调](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L847) 和 [实际执行回调](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L818) 进入 [OnEstablishConnection](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L990)。本讲只看三个调用，具体协议留到第九讲。

```cpp
const auto rankIds = SelectEstablishTargets(peers);
auto mmapRet = MmapWithTrace(entity_);
auto ret = hybm_transport_connect(entity_, rankIds.data(), static_cast<uint32_t>(rankIds.size()), 0);
```

- `SelectEstablishTargets` 在当前进程过滤已移除的对端，也会对比最近 ADD 保存的 `baseInfo` 来排除旧实例。[看比较条件](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1034)，同一 rank 编号可以在不同时间代表不同实例。
- `MmapWithTrace` 执行映射步骤。若 P2P 还没就绪，返回未就绪结果，不能把这一轮算成连接完成。
- `hybm_transport_connect` 把选出的 rank 列表交给本地 HYBM。GM 决定安排谁和谁，具体传输实现负责怎么连。GM 的 CONNECTED 表示这条逻辑方向完成，无法由此推算建了几条物理 QP。

如果一批中的某个 peer 已被撤销，其他目标即使执行成功，[这里也会返回未就绪](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1023)。原因就在 [ESTABLISH_ACK 的组装方式](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L309)，整批使用同一个结果，直接给成功会把已取消的目标也推进。最后看服务端 [成功 ACK 的状态检查](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1019)。

```cpp
bool advanced = (st == LINK_CONNECTING);
if (advanced) {
    st = LINK_CONNECTED;
    tr = {};
    STORE_LOG_INFO("link CONNECTED sender=" << senderRankId << " target=" << targetRankId);
}
```

把条件读出来。已有状态要等于 CONNECTING，才会改成 CONNECTED。重复 ACK 不会让这个方向多前进一步。状态机以“哪个方向、哪个阶段、结果如何”为依据。

<a id="l6-active"></a>

### 6.9 为什么自己都连好了，Join 还在等？

现在把 `links_[6]` 放回整张表。先区分两个层次。

```text
一个 rank 的成员状态      IDLE → CHECKED_IN → ACTIVE
一个方向的处理进度        IDLE → EXCHANGING → EXCHANGED → CONNECTING → CONNECTED
```

[PromoteCheckedInRanks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L668) 针对 CHECKED_IN 的成员检查两件事。

**第一关，自己的方向还有正在进行的工作吗？**

```cpp
if (!ShouldLink(r, j)) {
    continue;
}
LinkState ls = links_[LinkIndex(r, j)];
if (ls != LINK_IDLE && ls != LINK_CONNECTED) {
    allStable = false;
    break;
}
```

这是在按 `r → j` 看自己这一行。跳过被剪掉的组合，其余只允许 IDLE 或 CONNECTED。IDLE 在这一关能通过，因为表里可以有尚未加入的成员。若只看这一步，会把“没有在执行”和“已经全部完成”混为一谈。

**第二关，当前应该连接的成员，是否每个都双向完成？**

```cpp
uint32_t connected = 0;
uint32_t peers = 0;
for (uint32_t j = 0; j < maxRanks_; ++j) {
    if (j == r) {
        continue;
    }
    if (states_[j] != RANK_ACTIVE && states_[j] != RANK_CHECKED_IN) {
        continue;
    }
    // 剪枝对不计入期望链路数，否则 PROXY rank 会因为没有 PROXY<->PROXY 链路而永远无法 promote。
    if (!ShouldLink(r, j)) {
        continue;
    }
    peers++;
    if (links_[LinkIndex(r, j)] == LINK_CONNECTED && links_[LinkIndex(j, r)] == LINK_CONNECTED) {
        connected++;
    }
}
if (peers == 0) {
    return true;
}
return connected == peers;
```

[HasEnoughConnectedLinks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L699) 只把当前 ACTIVE 或 CHECKED_IN 且通过 `ShouldLink` 的其他成员计入 `peers`。对每个这样的 j，正反两个方向都 CONNECTED 才给 `connected` 加一。这里数的是成对完成的对端数。前面创建任务和这里统计期望值都用 `ShouldLink`，所以不需要等待永远不会安排的 1 ↔ 3。

具体算一次。假定服务端当前看到下表。

| 对端 j | 1 → j | j → 1 | 计入 peers | 计入 connected |
| --- | --- | --- | --- | --- |
| 0 | CONNECTED | CONNECTED | 1 | 1 |
| 2 | CONNECTED | CONNECTING | 1 | 0 |
| 3 | IDLE | IDLE | 0 | 0 |

第一关看 `1 → 0` 和 `1 → 2`，`allStable = true`。第二关 `peers = 2`，`connected = 1`。**此时 1 不能激活。去查 2 的进程处理 1 的情况，GM 上查 sender=2、target=1，对应下标 9。** 如果 2 → 1 还停在 EXCHANGING，就往前查 2 的 ADD 导入和 ACK。

当 2 → 1 的成功确认也到达，第二关变为 `2 == 2`。[GM 修改成员状态](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L690)，把 1 放进待通知列表。反过来想，假如 0 是全组第一个成员，满足稳定性检查且 `peers == 0` 也能通过。`maxRanks_ = 4` 定义表的范围，并没有要求四个进程到齐。

### 6.10 服务端已经 ACTIVE，谁把这个结果送回业务？

沿 [发送 PROMOTE_TO_ACTIVE](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L873) → [HandlePromoteToActive](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L1285) → [PromoteToActive](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_client.cpp#L65) → [BM 的激活回调](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L854) 走回进程 1。

```cpp
executor->onPromoteToActive_ = [this](uint32_t rankId) {
    joined_ = true;
    SM_LOG_INFO("SmemBmEntry::onPromoteToActive rankId=" << rankId);
    try {
        joinComplete_->set_value();
    } catch (const std::future_error &e) {
        SM_LOG_WARN("onPromoteToActive: promise already satisfied: " << e.what());
    }
    return 0;
};
```

`joined_ = true` 更新本地成员标记。`set_value()` 让 6.2 中的 `future` 就绪。两者有不同作用，只写 `joined_` 并不会唤醒在 `future.wait_for` 等待的线程。回调还处理了 promise 被重复兑现的情况。正常路径下，[外层 Join 返回 SM_OK](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L333)，这才是调用者观察到的成功。

把整段流程压回一张时序图。为方便阅读只画 1 和 2 的主线，0 的两个方向也必须完成。各方向可以交错。

```text
Proxy 1                          GM                         Provider 2
   │ ── JOIN(1 的实体，零切片) ─→ │                              │
   │ ←── 本次登记成功 ─────────── │  CHECKED_IN                  │
   │ ←── ADD(2 的实体和切片) ──── │ ─── ADD(1 的实体) ─────────→ │
   │ ── ADD_ACK(target=2) ─────→ │ ←── ADD_ACK(target=1) ────── │
   │ ←── ESTABLISH(2) ─────────── │ ─── ESTABLISH(1) ──────────→ │
   │ ── EST_ACK(target=2) ─────→ │ ←── EST_ACK(target=1) ────── │
   │                              │  核对 0 和 2 的双向状态       │
   │ ←── PROMOTE_TO_ACTIVE ────── │  rank 1 置 ACTIVE            │
   │ set_value()，Join 返回       │                              │
```

<a id="l6-diff"></a>

### 6.11 回到这次 PR，哪些代码是原有的，哪些真的改了？

先把这张表讲清，再带同事看回调。否则听众容易把整条调用链的规模当成这次 PR 的新增量。

| 阅读点 | master @ 86e4ccd5 | PR @ c27a073a | 改动目的 |
| --- | --- | --- | --- |
| BM 发 JOIN | [已有 role、实体和切片](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L298) | [独立模式多填 STANDALONE](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L298) | 融合 rank 和独立 Provider 都可能贡献容量，需要额外区分 |
| 识别独立 Provider | [UpdateProviderRankLocked](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1392) 遍历切片，调用 `HybmIsHostProviderSlice` | [UpdateRankLinkInfoLocked](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L416) 用 `protocol + role` 维护集合 | 身份可以在登记时直接确定，追加切片也不用重猜一次 |
| 首次登记时机 | [CheckIn](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L211) 写角色，但没有在此处调用已有的 [拓扑提取函数](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L394) | [写角色后立即更新拓扑](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L210)，再选对端 | 首次分发就能利用有效实体头，减少不必要的任务 |
| 实体头读取 | [rankId 后读取 role](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L81) | [rankId 后直接读 phyDevId](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L75) | 保持和实体导出布局一致 |
| 筛选规则 | [已有双 Proxy 过滤](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L406)，[同机按同机层求交集](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L432) | [同机两端都没声明同机层时继续看共同传输层](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L454)，[复用 HYBM 层定义](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L33) | 保留同机双方都只配置 Device RDMA 的组合，也覆盖 SDMA 类层 |
| 激活与执行 | 已有双向任务、ADD、ESTABLISH、确认和激活 | [BM 导入](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L872)、[连接回调](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L990) 和 [唤醒等待者](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L854) 沿用原路径 | 独立部署可以共用融合 BM 的 Join 主流程 |
| 离开后快速复用 rank | [旧登记流程](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L211) | [旧退组仍在清理时拒绝重新登记](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L181) | 避免新旧实例的清理和登记交错，细节留给第十一讲 |

对旧代码要分两层讲。旧 `ShouldLink` 在拓扑有效且同机时只看同机层，可旧 `CheckIn` 初次登记又可能因为没提取拓扑而走宽松分支。因此不能直接断言旧版在所有同机 RDMA 场景都拒绝了连接。PR 同时改了“什么时候取得信息”和“取得信息后怎么筛选”，两处要一起看。

### 6.12 拿单测检验理解，再按日志定位一次卡住的 Join

先读 [CheckInUsesEntityExportBeforeSchedulingLinks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L1032)。注意，这个单测的 2 与前面的业务例子配置不同。

1. 测试创建 `EntityExportInfo`，0 和 1 的 superPodId 都是 9，serverId 都是 4，只有 Device RDMA。轮到 2 时把 serverId 加一，传输层换成 HOST_SHM。
2. 它用 `entity.AppendTo(writer)` 写入真实格式的字节，再把字节交给 `CheckIn`。这能一起检查写入布局与 GM 的读法。若直接给 `rankLayerMask_` 赋值就测不到这一步。
3. 每次登记后立刻检查 valid、superPodId、serverId 和 layerMask。最后看这些断言。

```cpp
EXPECT_EQ(GetLink(0, 1), LINK_EXCHANGING);
EXPECT_EQ(GetLink(1, 0), LINK_EXCHANGING);
EXPECT_EQ(GetLink(0, K_RANK_TWO), LINK_IDLE);
EXPECT_EQ(GetLink(K_RANK_TWO, 1), LINK_IDLE);
```

第一对证明同机两端都只配 Device RDMA，首次登记仍会安排双向任务。后两项证明跨机没有共同层的方向保持空闲。若只断言 `CheckIn == 0`，无法分辨 GM 是否安排了正确的工作。

再对照三个小测试，每次只找一个结论。

- [ProxyPromotesToActive_WithoutProxyProxyLink](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L950) 中 0 和 1 都是 Proxy，1 与 2 双向完成。恢复状态后 1 能激活，证明不会把 0 算进 1 的必需对端。
- [ShouldLink_UnlayeredFallbackKeepsProxyPairPruned](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L1143) 检查未分层兜底依然保留双 Proxy 过滤。
- [PeriodicProbesFollowRecoveredProviderMetadata](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L1182) 设置独立 Provider 的协议与角色，检查恢复后的周期查询，再验证最后一个 Provider 离开后的行为。它说明为什么还要维护 `providerRanks_`。

如果业务报 Join 超时，按最近一条已完成的证据往下走。下面是阅读源代码时的排查顺序。

| 看到的证据 | 接下来去哪里查 |
| --- | --- |
| 请求返回错误，尚未进入等待激活的分支 | 服务端 `HandleControlJoin` 的解包、rank 范围、旧退组是否清完、重复登记 |
| 登记成功，没有预期的 ADD | 查当时对端是否在组、两端角色、头部是否有效和 `ShouldLink` 的实际返回值。先排除同批消息合并 |
| 1 → 2 长时间 EXCHANGING | 查进程 1 处理 2 的实体与切片，及 ADD_ACK 是否回到 GM。[超时扫描](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L608) 此时处理的是 ADD |
| 1 → 2 长时间 CONNECTING | 查进程 1 的目标筛选、映射、连接返回值和 ESTABLISH_ACK。[该阶段扫描](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L636) 关注连接命令 |
| 1 自己的两个方向都 CONNECTED | 查 GM 的 0 → 1 和 2 → 1，尤其是对端进程的执行结果 |
| GM 已将 1 标为 ACTIVE，1 仍在等待 | 查服务端通知发送、客户端收到 PROMOTE_TO_ACTIVE 的日志以及本地回调是否执行 |

### 6.13 如果轮到你向同事讲

> 我们把每个进程都当成一个组成员。Provider 有四张卡，仍只登记一次。Proxy 没有池，也要交出自己的实体。以 Proxy 1 加入为例，GM 从角色和拓扑判断它需要跟 0、2 交换资料，跳过同样没有池的 3。GM 把 0、2 的实体和切片给 1，也把 1 的实体给 0、2。两边分别执行 ADD 和 ESTABLISH，按方向回报。1 自己做完还得等 0 和 2 都确认，GM 才通知 1 激活，业务的 Join 才能成功返回。
>
> PR 在这条路径上最关键的改动，是让 GM 从组成员字段直接识别独立 Provider，并让第一次选对端就用上正确的实体头和传输层信息。后面的双向交换和激活沿用已有机制。四张卡具体用哪张，由后续端点逻辑决定。

<a id="l6-quiz"></a>

### 6.14 合上代码，试着自己回答

1. 看到 `role == PROVIDER` 能断定它是独立 Provider 吗？在哪里还能看到 STANDALONE？
2. 为什么 1 没有切片，2 仍会收到 ADD？这条任务在 `links_` 里的下标是多少？
3. 1 和 0 同机，双方都只声明 Device RDMA 会怎样？如果仅给 0 加 HOST_SHM 又会怎样？
4. 1 收到包含 `[0, 2]` 的 ADD，executor 回调返回 0。GM 能立刻把两个方向改成 EXCHANGED 吗？
5. 1 → 2 交换完成、2 → 1 尚未交换完成，GM 可以给 1 安排 ESTABLISH 吗？可以激活 1 吗？
6. 1 自己所有必需方向都是 CONNECTED，只有 2 → 1 还处于 CONNECTING。两道激活检查分别得到什么结果？
7. 为什么第一个成员不用等满四个 rank？谁负责真正唤醒 BM 的等待线程？

<details>
<summary>展开参考答案</summary>

1. 不能。融合 BM 也可以贡献容量。GM 同时看 `protocol == STANDALONE` 和 `role == PROVIDER`。独立 Proxy 也会发 STANDALONE，角色是 PROXY。
2. 2 需要导入 1 的实体，空切片只会让切片阶段直接成功。这是 2 → 1，`2 × 4 + 1 = 9`。
3. 在头部与拓扑有效的前提下，前者可用共同的设备层。后者触发同机层检查，1 没有 HOST_SHM，双方没有共同同机层，因此跳过。
4. 不能。第一次 0 只表示执行了入队回调。后台完成实体和切片处理后发回成功 ADD_ACK，GM 才能按两个目标更新状态。
5. 可以调度 1 → 2 的连接阶段。反向未完成，不能激活 1。
6. `allStable = true`，`connected = 1`，`peers = 2`，第二关失败。先查进程 2 对 1 的处理。
7. 统计只包含当前已登记且需要连接的其他成员。第一个成员可以满足 `peers == 0`。BM 的 `onPromoteToActive_` 回调调用 `joinComplete_->set_value()`，让等待端继续执行。

</details>

---

**继续阅读**　[第七讲 · Import 与 Prepare](#lesson-7)

<a id="lesson-7"></a>

## 第七讲 · Import 与 Prepare，没有池的 Proxy，Provider 要导入它什么？

第六讲有一条看着多余的命令。GM 把 Proxy 1 的资料发给 Provider 2。Proxy 1 的切片数明明为零，为什么还要让 2 处理它？把这条命令删掉，2 会少拿到什么？

先记住一句话。**在 2 上，1 是一个可以建立连接的通信对端。在 1 上，2 除了是通信对端，还提供一块可访问的池。** 前一件事靠实体描述，后一件事还需要切片描述。读完这一讲，你应该能在代码里分别找到它们存在哪里，什么时候合在一起，以及谁把多卡描述交给单卡传输实现。

[两端对照](#l7-two) · [两个导入入口](#l7-import) · [实体和分层](#l7-entity) · [两个开关](#l7-flags) · [池与 Key](#l7-slice) · [Compose 和 RDMA](#l7-compose) · [单测推演](#l7-tests) · [对照 master](#l7-diff) · [自测](#l7-quiz)

<a id="l7-two"></a>

### 7.1 把断点停在收到 ADD 的两个进程

沿用第六讲。节点 A 上，Provider 0 有一份 200 GiB 池，Proxy 1 使用 NPU 0。节点 B 上，Provider 2 有一份 200 GiB 池，Proxy 3 使用 NPU 1。两个 Provider 都使用物理卡 0、1、2、3。0、2、3 已经入组，1 刚加入。只配置 Device RDMA，以下具体传输实现选原生 RDMA 作为例子。假设本轮给 1 的两个目标在同一批 ADD 里，端点和切片都有效。

```text
GM 发给 Proxy 1 的 ADD                      GM 发给 Provider 2 的 ADD
others[0] = 0 的实体 + 0 的切片              others[0] = 1 的实体 + 空切片列表
others[1] = 2 的实体 + 2 的切片

本轮 1 收到 2 个实体、2 个切片                本轮 2 收到 1 个实体、0 个切片
```

先只跟 1 和 2。第六讲的箭头 `1 → 2` 表示 **1 处理 2**。每个进程都有自己的 Entity 和传输管理器，二者没有共享同一张导入表。

| 在谁的进程看 | 需要知道的通信信息 | 需要知道的池信息 |
| --- | --- | --- |
| Proxy 1 看 Provider 2 | 2 的网卡、拓扑、四张卡的通信端点 | 2 的池起点、范围以及按卡注册的 Key |
| Provider 2 看 Proxy 1 | 1 的网卡、拓扑、单卡通信端点 | 1 没有贡献池，没有对应的池 Key |

这里的 Key 专指池内存的传输注册信息。还记得第五讲的 `privateData.key` 吗？它可以携带端点列表或协议私有信息。**`memKeys.empty()` 和 `privateData.key` 为空是两个不同的判断。** 只看名字里是否带 key，很容易讲错。

先看整个 ADD 内部的调用关系。缩进表示函数调用，最右边是它留下的结果。

```text
SmemBmEntry::OnAddToWhitelist
  ├─ ImportPeerEntities
  │    └─ hybm_import(..., HYBM_FLAG_EXPORT_ENTITY)
  │         └─ ImportEntityExchangeInfo
  │              ├─ ReadEntityExportInfo          → importedRanks_
  │              ├─ ImportForLayerProtocols       → tagManager_
  │              └─ ImportForTransport(false)     → 带端点，本轮不附池 Key
  │
  └─ ImportPeerSlices                             → 整批切片总数为 0 就返回
       └─ ImportSlicesWithTrace → hybm_import(..., 0)
            └─ ImportSliceExchangeInfo
                 ├─ ImportForSegment              → 记录池和地址，标记有效切片
                 ├─ ImportForTransportPrecheck    → importedMemories_
                 └─ ImportForTransport(true)      → 端点加上可用的池 Key
```

上图是本例成功路径。重要的是两个分支最终都进入 `ImportForTransport`。先不要把 false 和 true 翻译成“第一次”和“第二次”，7.5 会用已经入组的 Provider 说明原因。

<a id="l7-import"></a>

### 7.2 从 BM 跟到 C 接口，两种资料怎样走进不同函数？

回到 [OnAddToWhitelist](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L872)。它先调 [ImportPeerEntities](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L899)。对每一个 `other`，先分配与 `baseInfo` 一样长的缓冲区，再复制字节。只摘成功路径。

```cpp
std::vector<hybm_exchange_info> entities(others.size());
for (auto i = 0U; i < others.size(); ++i) {
    entities[i].descLen = others[i].baseInfo.size();
    entities[i].desc = new (std::nothrow) uint8_t[entities[i].descLen];
    std::copy(others[i].baseInfo.begin(), others[i].baseInfo.end(), entities[i].desc);
}

auto ret = hybm_import(entity_, entities.data(), entities.size(), nullptr, HYBM_FLAG_EXPORT_ENTITY);
for (auto &parsed : entities) {
    hybm_export_info_free(&parsed);
}
```

- `entities.size()` 等于本批对端数。在 1 上是 2，在 2 上是 1。四张卡装在 2 的一份描述里，依旧只有一个数组元素。
- `entity_` 是当前进程的本地 Entity 句柄。1 在自己的 Entity 里保存 2 的资料，不会通过这个句柄调用远端 2 的对象。
- `nullptr` 表示这一轮不需要返回每块内存的地址。最后一个参数告诉 HYBM 当前数组存的是实体描述。
- `hybm_export_info_free` 释放 BM 组装的临时描述。下层已将要保留的字段读入对象。这里释放的字节数对应描述长度，200 GiB 池仍由 Provider 持有。

第二步进入 [ImportPeerSlices](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L927)，先看返回条件。

```cpp
uint32_t totalSliceCount = 0;
std::for_each(others.begin(), others.end(),
              [&totalSliceCount](const RankFullInfo &info) { totalSliceCount += info.externalInfo.size(); });
if (totalSliceCount == 0) {
    return SMEM_OK;
}
```

`totalSliceCount` 是 **整批** 的切片数。2 收到 `[1]` 时返回成功，1 收到 `[0, 2]` 时继续执行。假设另一批里有一个空列表和一个非空列表，代码仍会处理非空的那份。之后的双重循环把各 rank 的切片展开成一维数组，数组长度取决于切片总数。

```cpp
std::vector<void *> sliceAddresses(slices.size(), nullptr);
auto ret = ImportSlicesWithTrace(entity_, slices, sliceAddresses.data(), 0);
```

[ImportSlicesWithTrace](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/common/smem_hybm_ops.h#L23) 在 `hybm_import` 前后加追踪。这里传一组地址输出槽，最后的 flags 为 0。打开 [hybm_import](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/hybm_big_mem_entry.cpp#L192)，两条路径的分叉点只有几行。

```cpp
std::vector<ExchangeInfoReader> readers(count);
for (auto i = 0U; i < count; i++) {
    readers[i].Reset(allExInfo + i);
}
if ((flags & HYBM_FLAG_EXPORT_ENTITY) != 0) {
    return entity->ImportEntityExchangeInfo(readers.data(), count, flags);
}
return entity->ImportSliceExchangeInfo(readers.data(), count, addresses, flags);
```

`readers[i]` 记录第 i 份描述以及当前读到的位置。名字中虽然有 EXPORT，`HYBM_FLAG_EXPORT_ENTITY` 在导入端也用来标识描述的种类。有这个位就按实体布局读，否则按切片布局读。两次调用都在本进程进行，输入来自同一条 ADD，中间不会向 GM 再请求一次切片。

<a id="l7-entity"></a>

### 7.3 第一次导入，rank 2 是怎么进入 rank 1 的 Entity 的？

打开 [ImportEntityExchangeInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L856)。先看 [ReadEntityExportInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L465) 对照第五讲的序列化顺序。它从描述中依次读取标识、rankId、phyDevId、NIC、层数与协议层、拓扑、devicePhyId、传输私有 IP 和私有数据。读取出错时本轮返回错误。

```cpp
std::vector<EntityExportInfo> deserializedInfos(count);
for (auto i = 0U; i < count; i++) {
    auto ret = ReadEntityExportInfo(desc[i], deserializedInfos[i]);
    if (ret != 0) {
        BM_LOG_ERROR("deserialize imported info(" << i << ") failed.");
        return BM_INVALID_PARAM;
    }
    if (overrideRank != HYBM_IMPORT_RANK_INVALID) {
        deserializedInfos[i].rankId = overrideRank;
    }
}
```

这次 BM 没传 TRANS 的 rank 覆盖标记，所以解出来的 2 仍然是 2。`deserializedInfos` 先接住整个批次，对本例来说长度为 2。读完这批后才进入下一段。

```cpp
{
    std::unique_lock<std::mutex> uniqueLock{importMutex_};
    for (auto &deserializedInfo : deserializedInfos) {
        deserializedInfo.transportPrivateData.phyDevId = deserializedInfo.phyDevId;
        importedRanks_[deserializedInfo.rankId] = deserializedInfo;
    }
}
BM_ASSERT_LOG_AND_RETURN(ImportForLayerProtocols() == BM_OK, "Failed import for layer protocols", BM_ERROR);
BM_ASSERT_LOG_AND_RETURN(ImportForTransport(false) == BM_OK, "Failed import for transport manager", BM_ERROR);
```

把其中三行摊开，解释它们各自解决的下游问题。

1. **补齐物理卡标识。** [导出端](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L518) 把物理卡编号放在实体头的 `phyDevId`。私有数据单独序列化的是 IP 和 key 字节。导入后把 `phyDevId` 也补到 `transportPrivateData`，后面只拿到传输私有数据的代码就能看到它。多卡完整列表仍保存在私有数据里。另一个名字接近的 `devicePhyId` 会传给拓扑管理。
2. **按 rank 保存实体。** `importedRanks_[2]` 保存 2 的 `EntityExportInfo`，同一个 rank 再导入会赋新值。`importMutex_` 在这里保护导入表。此时还没读 2 的切片。
3. **将资料交给两个使用者。** TagManager 处理拓扑和层，TransportManager 接收可用于通信的对端资料。调用顺序有意义，后者的 Compose 会向前者查询协议。

在 [Entity 的成员定义](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.h#L154) 找到这两个容器，记住下标和内容。

```cpp
std::unordered_map<uint32_t, EntityExportInfo> importedRanks_;
std::unordered_map<uint32_t, std::set<transport::TransportMemoryKey>> importedMemories_;
```

| 在 Proxy 1 的 Entity 里观察 | 实体导入后、切片导入前 | 两份池切片导入成功后 |
| --- | --- | --- |
| `importedRanks_` | 0 的实体、2 的实体 | 仍是这两个实体 |
| `importedMemories_` | 本例初始为空 | 0 和 2 各自的非空池 Key 集合 |
| `dramSegment_` 中的 `importedProviders_` | 本轮尚未登记池 | 0 和 2 的池描述，包含各自的 GVA 与范围 |

第三行在内存段对象里，前两行在 Entity 里。同样以 rank 为索引，解决的是三件不同的事。查端点看第一行，查远端内存注册结果看第二行，查池范围看第三行。下文每写一处数据都可以回到这张表定位。

### 7.4 GM 都已经筛选过了，为什么还需要 TagManager？

在 GM 那一层，`ShouldLink` 决定是否值得让两端交换资料。收到实体后，当前进程还要把对端信息填进本地的协议管理对象，否则 Compose 无法按协议拆分这份资料。

跟踪 [ImportForLayerProtocols](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L784)。它先取本地的层数，遍历已导入实体。对端层数不同会报错，双方都没有分层时跳过该项，有分层时还检查数量上限。随后执行下面几行。

```cpp
tagManager_->SetRankTopology(rankId, info.superPodId, info.serverId, info.devicePhyId);
const std::vector<hybm_data_op_type> layers(info.layers, info.layers + info.layerCount);
auto ret = tagManager_->AddRankLayers(rankId, layers);
```

`SetRankTopology` 保存超节点、服务器和拓扑设备号。[AddRankLayers](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_tag_info.cpp#L132) 检查与已有层布局是否兼容，再把该 rank 的层存起来。后面的 [GetRank2RankOpType](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_tag_info.cpp#L148) 会看两个 rank 在对应位置匹配的层，合并其传输能力，没匹配到时还有 `legacyOpType_` 回退。

举个排查例子。GM 已经把 ADD 发到进程，客户端却报 `tag info template mismatch`。此时先核对本地和对端的 `layerCount`。执行还没到池 Key 解析，更没走到创建连接，去调 QP 参数很难定位这类错误。

<a id="l7-flags"></a>

### 7.5 最值得停下来逐行读的函数，ImportForTransport

打开 [ImportForTransport(bool includeMemoryKeys)](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1481)。先读最终要交给下层的 [参数类型](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/common/hybm_transport_common.h#L234)，再读如何填它。

```cpp
struct TransportRankPrepareInfo {
    std::string nic;
    TransportPrivateData privateData{};
    std::vector<TransportMemoryKey> memKeys;
};
struct HybmTransPrepareOptions {
    std::unordered_map<uint32_t, TransportRankPrepareInfo> options;
};
```

`HybmTransPrepareOptions` 是一张临时表，按 rank 索引。`options.options[2]` 里前一个 options 是局部变量名，后一个是对象里的 map 成员。它对应的值只有三项。

| 成员 | 来自哪里 | 接下来用在哪里 |
| --- | --- | --- |
| `nic` | 实体的 NIC 信息 | Compose 提取指定协议的网卡，原生 RDMA 解析地址 |
| `privateData` | 实体的传输私有数据 | 多卡端点解码、设备匹配或通知信息处理 |
| `memKeys` | 切片附带的内存注册信息 | 选择对应设备的 Key，建立可查找的远端内存区域记录 |

**先看谁能进入这张表。**

```cpp
if (transportManager_ == nullptr || (options_.bmDataOpType & HYBM_DOP_TYPE_AIV_SDMA)) {
    return BM_OK;
}
transport::HybmTransPrepareOptions options;
{
    std::lock_guard<std::mutex> lock(importMutex_);
    for (const auto &[rank, info] : importedRanks_) {
        if (!CanPrepareTransportPeer(info)) {
            continue;
        }
        auto &peer = options.options[rank];
        peer.nic = info.nic;
        peer.privateData = info.transportPrivateData;
        if (includeMemoryKeys) {
            auto it = importedMemories_.find(rank);
            if (it != importedMemories_.end()) {
                peer.memKeys.assign(it->second.begin(), it->second.end());
            }
        }
    }
}
```

1. 没有传输管理器，或者命中 AIV_SDMA 条件时，这个函数直接成功返回。下面只跟有传输管理器的 Device RDMA。
2. 这里遍历的是 **本地已经保存的全部 `importedRanks_`**。不局限于本轮 ADD，也没有从 `importedMemories_` 开始。否则没有池 Key 的 1 根本没有机会被 2 看到。
3. [CanPrepareTransportPeer](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L851) 在当前版本检查 `peer.nic[0] != '\0'`。空 NIC 会跳过该 rank。没有池 Key 的非空 NIC 仍会进入表。通过这一关并不保证后面协议匹配与地址解析一定成功。
4. 取得 `peer` 后，网卡和私有数据先赋值。只有 `includeMemoryKeys` 为真，才按同一个 rank 去 `importedMemories_` 查找并复制已有 Key。即使没找到，刚填入的端点也保留。
5. `options` 每次调用都重新构造。false 代表这一次生成的参数不附带任何池 Key，包括已存在的其他 rank。它不会在此处清空 `importedMemories_`。

**再看下层收到的是 Prepare 还是 Update。**

```cpp
std::lock_guard<std::mutex> lock(transportMutex_);
auto ret = transportPrepared_ ? transportManager_->UpdateRankOptions(options) : transportManager_->Prepare(options);
if (ret != BM_OK) {
    BM_LOG_ERROR("prepare transport failed, rank=" << options_.rankId << " update=" << transportPrepared_
                                                   << " ret=" << ret);
    return ret;
}
transportPrepared_ = true;
return BM_OK;
```

到这一步，构建临时参数时持有的 `importMutex_` 已释放。`transportMutex_` 保护接下来对传输管理器的调用和 `transportPrepared_` 的更新。注意这个布尔值是当前 Entity 的成员，整张表共用一个，没有 `[rank]` 下标。

| `includeMemoryKeys` | 此前 `transportPrepared_` | 本次参数包含什么 | 调用哪个接口 |
| --- | --- | --- | --- |
| false | false | 只带端点 | Prepare |
| false | true | 只带端点 | UpdateRankOptions |
| true | false | 端点加已有 Key | Prepare |
| true | true | 端点加已有 Key | UpdateRankOptions |

四格描述该函数的选择逻辑。正常首次 ADD 先走第一格，有有效切片再走第四格。第三格可以通过直接调用函数的单测观察，不代表正常 ADD 要把顺序倒过来。只有调用成功后才将 `transportPrepared_` 置为 true。若首次 Prepare 失败，下一次仍应尝试 Prepare。

#### 现在把两端分别代入，不要把两台机器上的状态混在一起

**新来的 Proxy 1。** 假设它还没执行过 Prepare，收到 `[0, 2]`。实体阶段先为两个端点一起调一次 Prepare。随后处理两份切片，带着可用的 Key 调一次 UpdateRankOptions。

**已经在组里的 Provider 2。** 它之前处理过 0 和 3，假设管理器已经准备成功。现在它第一次见到 1，加入 `importedRanks_[1]`，重新从 `importedRanks_` 构造参数，就本例而言有 0、3、1。调用的是 `ImportForTransport(false)`，实际进入 UpdateRankOptions。之后本批只有 1，切片总数为零，BM 直接结束切片阶段。

```text
进程 1     false + 尚未准备 → Prepare({0, 2}，不带池 Key)
           true  + 已经准备 → UpdateRankOptions({0, 2}，带各自的池 Key)

进程 2     false + 已经准备 → UpdateRankOptions({0, 3, 1}，本次不带池 Key)
           当前批无切片      → 到此为止
```

这里列的是 Entity 交给 Compose 前的参数。后面各协议还会筛一次。花括号表示集合，不承诺 `unordered_map` 的遍历顺序。若 GM 把 0 和 2 拆成两个批次，调用次数也会变化。

<a id="l7-slice"></a>

### 7.6 第二次导入，从一段字节里先读出池，再读出 Key

现在暂停 2 的视角，继续看 1 如何导入 2 的池。打开 [ImportSliceExchangeInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L740)。

```cpp
ret = ImportForSegment(desc, count, addresses, overrideRank, entryKinds);
if (ret != BM_OK) {
    return ret;
}

// transport要在segment之后import
if (transportManager_ != nullptr && !(options_.bmDataOpType & HYBM_DOP_TYPE_AIV_SDMA)) {
    ret = ImportForTransportPrecheck(desc, count, entryKinds, addresses, overrideRank);
    if (ret != BM_OK) {
        return ret;
    }

    ret = ImportForTransport(true);
    if (ret != BM_OK) {
        return ret;
    }
}
```

这里最重要的是 `ImportForSegment` 必须先发生。理由有两个。先读掉切片开头的内存段描述，reader 才能到达 Key 的起点。还要让内存段先判断这条描述是否可以当作对端切片，后面才知道哪些项值得继续读。

#### 先沿 reader 的位置走一遍

```text
一份 DRAM 切片描述
┌───────────────────────────────┬─────────────────────────────────────────┐
│ 固定长度的内存段描述            │ rankId、reserved、address、Key 字节等     │
└───────────────────────────────┴─────────────────────────────────────────┘
↑ Test(magic) 只看，不前移        ↑ Read(固定长度) 之后，reader 停在这里
                                 ↑ ReadSliceTransportKey 从这里接着读
```

[ExchangeInfoReader::Test](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_ex_info_transfer.h#L76) 拷出要看的字节但保留当前位置，[Read](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_ex_info_transfer.h#L93) 成功后会把 `readOffset_` 增加实际长度。[ImportForSegment](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L672) 先查看 magic，识别 DRAM 后走下面的逻辑。

```cpp
desc[i].Read(reinterpret_cast<void *>(tmp), UNIFIED_EXCHANGE_SEG_INFO_SIZE);
dramInfos.emplace_back(tmp, UNIFIED_EXCHANGE_SEG_INFO_SIZE);
dramIndex.emplace_back(i);
```

`dramInfos` 保存交给 DRAM 内存段的内容。`dramIndex` 记住这条数据原来在输入数组中的位置。假如输入第 0、2 项是 DRAM，第 1 项属于别的段，那么 DRAM 子数组只有两项，下标 1 对应的原始下标是 2。[内存段导入](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L695) 返回后，[按原下标写回 entryKinds 和 addresses](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L705)，后面仍能把切片分类、地址和 Key 对回同一条描述。

#### 再看池信息存在哪里

沿 [HybmConnBasedSegment::Import](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L350)。[DeserializeHostInfos](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L334) 恢复 `HostExportInfo`，有地址输出数组时把池的 GVA 填进去。独立部署分支先把结果设成 `Ignored`，略过非 DRAM 或本 rank 自己的条目。接下来核对 rank 范围、池起点是否等于对应的 GVA 窗口起点、长度是否非零且不超过单 rank 上限。

```cpp
const auto &info = infos[i];
BM_ASSERT_LOG_AND_RETURN(info.rankId < options_.rankCnt && info.gva == GetProviderGvaBase(info.rankId) &&
                             info.size != 0U && info.size <= options_.maxSize,
                         "invalid peer pool rank=" << info.rankId << " size=" << info.size,
                         BM_INVALID_PARAM);
ret = ImportHostProvider(i, infos[i], entryKinds, preopened);
if (ret != BM_OK) {
    return ret;
}
```

[ImportHostProvider](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1055) 尝试把这一份池写入内存段的 `importedProviders_`。以下两段摘自同一个函数的开头和正常返回处。

```cpp
auto [it, inserted] = importedProviders_.try_emplace(info.rankId, info);
const auto &first = it->second;
if (!inserted && (first.gva != info.gva || first.size != info.size || first.sliceIndex != info.sliceIndex ||
                  !(first.identity == info.identity))) {
    BM_LOG_ERROR("provider description conflict, rank=" << info.rankId << " original size=" << first.size
                                                        << " received size=" << info.size);
    return BM_INVALID_PARAM;
}
entryKinds[index] = ImportEntryKind::PeerSlice;
return BM_OK;
```

- `try_emplace` 第一次见到 2 时插入。已有 2 时，拿原记录核对 GVA、大小、切片编号和身份。冲突会返回错误，不能把另一个池悄悄覆盖进去。
- 成功的远端池条目标记为 `PeerSlice`，这一步让后面的通用传输代码愿意读取它的 Key。
- 2 的池仍在节点 B。这里 1 得到了描述和 GVA。远端范围还会在后续 [Mmap](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L400) 中登记到 VA 管理器，导入和执行一次业务 Copy 是不同阶段。

#### 同一台机器上的 0 会怎样？

按本例仅配置 Device RDMA，[IsSameNodeRdmaPath](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L151) 成立，即使 0 和 1 在同一台机器，[IsSameNodeShmPath](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L162) 也不成立。不要一看到“同机”就画出共享内存映射。

换成符合共享内存条件的配置，并且节点身份匹配时，Proxy 会 [预打开本机池](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1028)，在 [ImportHostProvider 的本机分支](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1067) 核实或建立共享映射，[登记 GVA 对应的本地地址](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1141) 并记录 `localProviderRank_`。这部分确实可能在导入阶段发生。第六讲 ESTABLISH 里的统一 Mmap 不能理解成所有场景中第一次出现映射的地方。

### 7.7 ImportForTransportPrecheck 真的只做检查吗？

看 [ImportForTransportPrecheck](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1439)。这个函数还会写数据。先检查内存段刚刚返回的分类。

```cpp
for (auto i = 0U; i < count; i++) {
    if (types[i] != ImportEntryKind::PeerSlice) {
        if (addresses != nullptr) {
            addresses[i] = nullptr;
        }
        continue;
    }

    ret = ReadSliceTransportKey(desc[i], transportKey);
    if (ret != BM_OK) {
        BM_LOG_ERROR("read info for transport failed: " << ret);
        return ret;
    }
    if (transportKey.key.Empty()) {
        continue;
    }
    const uint32_t rankId = (overrideRank != HYBM_IMPORT_RANK_INVALID) ? overrideRank : transportKey.rankId;
    {
        std::unique_lock<std::mutex> uniqueLock{importMutex_};
        importedMemories_[rankId].insert(transportKey.key);
    }
    BM_LOG_DEBUG("Success to import slice rankId:" << transportKey.rankId << " addr:" << std::hex
                                                   << transportKey.address);
}
```

按 `i` 对应到 Provider 2 的那一项。

1. 若分类不是 `PeerSlice`，有地址数组时把对应项清空，跳过这一项。这里为什么需要 `entryKinds`，现在就能解释了。
2. [ReadSliceTransportKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L488) 从同一个 reader 当前停留的位置读取 rankId、保留字段、地址和 Key。读取失败会报错。成功读到一个空 Key 时跳过插入，这两种结果要分开看。
3. 本例使用 BM 的 flags 0，不覆盖 rank。`rankId` 取自切片里读出的 `transportKey.rankId`，值为 2。`insert` 把非空 Key 放入 `importedMemories_[2]` 的集合。集合里的一项可以包含同一份切片对应的多张卡的注册结果。
4. 摘录中略过了 [TRANS 地址改写分支](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1462)。即使 BM 传入了 `sliceAddresses`，这里还要满足 `scene == HYBM_SCENE_TRANS` 才调用 `UpdateMemoryKey`。因此不能仅凭 BM 调用点的地址数组就推断它会改写 Key 地址。

现在回到 7.5 的函数。`ImportForTransport(true)` 仍从实体表遍历到 2，这次按 2 查到了 Key，才把它复制进 `peer.memKeys`。这个按 rank 关联的过程也说明了为什么先导实体。假设只有 `importedMemories_[2]`，却没有 `importedRanks_[2]`，这一轮遍历不会凭空创建一个 rank 2 的端点。

<a id="l7-compose"></a>

### 7.8 Entity 的参数交给谁？沿着第五讲的 QueryMemoryKey 反向读一遍

回到第二讲 [初始化传输管理器](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1645) 的位置。本例实际创建的是 `TT_COMPOSE`。独立部署里的 `isProvider` 影响 `options.allVisibleDevices`，[OpenTransport](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L142) 已经据此为 2 打开多卡管理器，为 1 打开单卡管理器。现在不用在每一次 Import 里重新搭建这些对象。

第五讲 [ComposeTransportManager::QueryMemoryKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L375) 在导出侧做组合。Device Manager 的结果经 `WriteDeviceMemoryKey` 放入设备部分，Host Manager 的结果在有对应实现时写入主机部分。导入侧要做相反的事情。

```text
第五讲  单卡注册结果 → 多卡按顺序打包 → Compose 组合设备/主机部分 → 切片
第七讲  切片 → Entity 保存组合 Key → Compose 取协议部分 → 按端点顺序拆出各卡结果
```

[Compose::Prepare](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L470) 和 [Compose::UpdateRankOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L894) 都会调用 [GetTransportPrepareOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L425)。因此第一次端点准备与第二次附带 Key，都要走相同的协议选择逻辑。下面只跟普通 Device RDMA，源码还有本机 URMA 的协议分支。

**第一步，决定当前协议是否处理这个 rank。**

```cpp
auto rankId = item.first;
uint32_t opType = tagManager_->GetRank2RankOpType(rankId, options_.rankId);
if (!localUrma && (opType & protocolMask) == 0U) {
    BM_LOG_DEBUG("remote rank:" << rankId << " to local rank:" << options_.rankId << " use protocol:" << opType
                                << " skip protocol:" << protocolMask);
    continue;
}
```

`protocolMask` 代表当前这一轮循环的子管理器。`GetRank2RankOpType` 提供该对 rank 匹配的层。非本机 URMA 特殊分支下，没有交集就跳过。因此 Entity 参数里看见 rank 2，只能说明 Entity 把它交给了 Compose，还要继续确认设备侧接到了它。

**第二步，给子管理器拆出它能理解的字段。** [按前缀取 NIC](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L440)，接着处理各个内存 Key。

```cpp
for (auto &key : item.second.memKeys) {
    TransportMemoryKey tmp{};
    if (peerIsHost) {
        ReadHostMemoryKey(key, tmp);
    } else {
        ReadDeviceMemoryKey(key, tmp);
    }
    info.memKeys.emplace_back(std::move(tmp));
}
info.privateData = item.second.privateData;
```

在本例走 [ReadDeviceMemoryKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/common/hybm_transport_common.h#L196)。这里取出的是整份设备端数据，里面还可能有多张卡。`memKeys` 为空时循环零次，后面的 `privateData` 仍然被复制。到这里就能从源码回答“Proxy 没有池，Provider 收到什么”。

**第三步，分清单卡接多卡、多卡接单卡。**

| 本地视角 | 走到哪里 | 交给具体设备管理器的结果 |
| --- | --- | --- |
| 1 看 2，单卡接收多卡资料 | [Compose 调 ProjectPeerCard](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L458) → [ProjectPeerCard](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L381) | 识别多卡列表，保留选中远端卡的 NIC、私有数据和对应 Key |
| 2 看 1，多卡接收单卡资料 | [MultiDeviceTransportManager::PrepareRanks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L436) | 按选中的本地卡分组，让该卡处理 1，成功后记录 `routes_[1]` |

在 2 上，`groups` 的下标是本地卡在数组中的位置，`groups[index].options` 才以对端 rank 为下标。[分组与路由发布](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L450) 先分组、调用各卡的 Prepare 或 Update，全部成功后才把各个 rank 对应的本地卡下标写进 `routes_`。后续 [Dispatch](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L489) 通过这个下标找到具体管理器。卡下标、物理卡号、rank 编号是三个不同的量。

如果只想记住职责，Entity 负责收齐同一 rank 的资料，Compose 负责按协议拆分，设备侧负责把一对 rank 具体落实到一对卡。第八讲再手算 `SelectMatchedCards` 的选择过程。

### 7.9 没有池 Key，原生 RDMA 到底能做什么？

为避免把所有协议讲成一种实现，这里选 [OpenSingleDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L156) 里最终创建 `RdmaTransportManager` 的路径。打开 [原生 RDMA 的 Prepare](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L362)。从中顺次摘出四个调用。

```cpp
auto ret = CheckPrepareOptions(options);
ret = SetPeerNetworks(options);
ret = qpManager_->Startup(rdmaHandle_);
OptionsToRankMRs(options);
```

| 调用 | 读什么、做什么 | 此时池 Key 为空会怎样 |
| --- | --- | --- |
| [CheckPrepareOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L899) | 校验数量和 rank 范围 | 这里没有要求每个 peer 都有内存 Key |
| [SetPeerNetworks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L520) | 解析每个 peer 的 NIC，组装按 rank 索引的网络资料并传给 QP 管理器 | 合法地址仍然可以提交 |
| `qpManager_->Startup` | 启动 QP 管理器的工作 | 后续还要确认目标连接就绪 |
| [OptionsToRankMRs](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1058) | 处理私有通知信息，逐份解析池的注册结果 | 空列表不会产生新的池内存区域记录 |

看实际生成网络资料的循环。

```cpp
std::unordered_map<uint32_t, ConnectRankInfo> networks;
for (const auto &[rank, peer] : options.options) {
    sockaddr_in address{};
    auto ret = ParseDeviceNic(peer.nic, address);
    if (ret != BM_OK) {
        BM_LOG_ERROR("invalid RDMA nic=" << peer.nic << " rank=" << rank << " ret=" << ret);
        return BM_INVALID_PARAM;
    }
    networks.try_emplace(rank, address, peer.memKeys);
}
auto ret = qpManager_->SetRemoteRankInfo(networks);
```

`ParseDeviceNic` 失败会报错，这和池 Key 为空是两个独立问题。`networks.try_emplace` 在此处对地址有效的 peer 执行，没有要求 `peer.memKeys.size() > 0`。例如在 [JoinableRanksQpManager::SetRemoteRankInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L113) 中，会记录网络地址、按 rank 关系安排后续工作，在已启动时通知工作线程。

再看 [UpdateRankOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L506) 的主体。

```cpp
auto ret = SetPeerNetworks(options);
if (ret == BM_OK) {
    OptionsToRankMRs(options);
}
return ret;
```

更新也会交网络资料、处理 MR。MR 是 Memory Region，即注册的内存区域。和首次 Prepare 比较，这里没有再次执行 Startup。现在可以解释 2 为什么能用一次 Update 接纳 1，它已经有运行中的管理器，只需要补上新对端的信息。

#### 本轮不带 Key，会不会把旧对端的池删掉？

在本例中，2 之前处理过 Provider 0，现在新增 Proxy 1。`ImportForTransport(false)` 构造的参数对 0 也不附池 Key。判断有无丢失，需要分开看三层。

| 层 | 这次发生什么 |
| --- | --- |
| Entity 持有的 `importedMemories_[0]` | 本轮跳过读取，原集合仍在 |
| 临时参数 `options.options[0].memKeys` | 新建的参数中为空 |
| 本例原生 RDMA 的 `ranksMRs_[0]` | [取到既有表](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1073)，逐 Key 执行 [insert_or_assign](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1087)。循环零次不会清空原表 |

协议私有的通知地址还可从 [privateData.key](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1068) 单独读取。不要把它当成池的内存授权。真正删除 rank 时另有 [RDMA 的清理路径](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L398) 和 [Entity 的导入表清理](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1058)。上表是针对该原生 RDMA 实现得出的结论。

**准备完成和连接就绪分别看什么？** 本讲的 Prepare 可能已经启动底层工作。第六讲的 ESTABLISH 再经 [ConnectTransportRanks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L829) 进入具体协议。以 [原生 RDMA 的 ConnectRank](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L424) 为例，它会限时轮询 `CheckQpReady`。只看到 Prepare 成功，无法推断连接就绪或 Copy 已经成功。其他协议的连接细节留到第九讲。

<a id="l7-tests"></a>

### 7.10 一起手算两个单测

#### 单测一，为什么两个实体只有一份 Key，两个 peer 却都在？

看 [EntityImportPreparesBothPeersAndOnlyProviderAddsKeys](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1513)。这里测试使用 rank 0 和 1，并且直接向 Entity 的内部表放数据。它聚焦准备参数的构造，使用 FakeTransportManager 记录每一次调用。

第一步，两个实体都带 NIC，池 Key 表为空，直接执行 `ImportForTransport(false)`。

```cpp
auto ret = entity.ImportForTransport(false);
EXPECT_EQ(ret, BM_OK);
EXPECT_TRUE(entity.transportPrepared_);
EXPECT_EQ(fake->prepareCalled, 1);
EXPECT_EQ(fake->preparedOptions.options.size(), TEST_RANK_COUNT_2);
EXPECT_EQ(fake->preparedOptions.options.at(TEST_RANK_0).nic, std::string("nic0"));
EXPECT_EQ(fake->preparedOptions.options.at(TEST_RANK_1).nic, std::string("nic1"));
EXPECT_TRUE(fake->preparedOptions.options.at(TEST_RANK_0).memKeys.empty());
EXPECT_TRUE(fake->preparedOptions.options.at(TEST_RANK_1).memKeys.empty());
```

如果程序要求有 Key 才接纳端点，`size()` 就不会是 2。第一步已经检验了最关键的性质。

第二步，只把一个 Key 放入 `importedMemories_[0]`，然后重新组织参数。

```cpp
ock::mf::transport::TransportMemoryKey key{};
key.keys.push_back(TEST_KEY_VALUE_2);
entity.importedMemories_[TEST_RANK_0].insert(key);
ASSERT_EQ(entity.ImportForTransport(true), BM_OK);
EXPECT_EQ(fake->prepareCalled, 1);
EXPECT_EQ(fake->updateCalled, 1);
const auto &peers = fake->updatedOptions.options;
ASSERT_EQ(peers.size(), TEST_RANK_COUNT_2);
ASSERT_EQ(peers.at(TEST_RANK_0).memKeys.size(), 1U);
EXPECT_EQ(peers.at(TEST_RANK_0).memKeys.front().keys, key.keys);
EXPECT_TRUE(peers.at(TEST_RANK_1).memKeys.empty());
```

先自己看两个调用次数。Prepare 仍是 1，Update 增加到 1。再看参数里仍有两个对端，只有 0 获得一份池 Key。1 没有池，端点依然保留。

还可以用三条相邻单测交叉检查两个开关是否真的独立。

- [已准备时传 false](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1554)，仍进入 Update。
- [未准备时直接传 true](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1624)，仍进入 Prepare，带两份已有 Key。
- [Prepare 失败后的再次尝试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L2100)，第一次失败后 `transportPrepared_` 保持 false，第二次仍调 Prepare。

#### 单测二，为什么一份 Key 里有五个数，最后只剩两个？

看 [SingleDeviceImportsMatchingCardAndKeys](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2164)。这里为了手算，把业务例子的四张卡缩成两张。发送方物理卡分别是 1 和 3，接收方只有物理卡 3。测试先用只有多卡端点的资料执行 Prepare，再填入一份设备 Key。

```cpp
HybmTransPrepareOptions input{}, output{};
auto &peer = input.options[1];
peer.privateData = sender.GetPrivateData();
ASSERT_EQ(mgr.Prepare(input), BM_OK);
TransportMemoryKey key;
key.keys = {1, 42, 2, 43, 44};
WriteDeviceMemoryKey(key, peer.memKeys.emplace_back());
ASSERT_EQ(mgr.GetTransportPrepareOptions(input, COMPOSE_DEVICE_RDMA, output), BM_OK);
```

```text
原始设备部分         [1, 42, 2, 43, 44]
按端点顺序分解        [1, 42]  [2, 43, 44]
物理卡                1          3
注册结果长度          1 个字     2 个字
注册结果内容          [42]       [43, 44]
```

第一个 1 和中间的 2 都是长度。卡号从实体的端点列表取得。导出时 [QueryMemoryKey 按卡写入长度和内容](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L333)，导入时 [DecodeCards 先还原端点顺序](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L63)，[再按相同顺序读每个 Key](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L89)。`WriteDeviceMemoryKey` 还会给上面这五个数加上外层设备和主机长度，Compose 先拆掉这层，才轮到按卡解码。

```cpp
const auto &selected = output.options.at(1);
EXPECT_EQ(selected.nic, "roce3");
EXPECT_EQ(selected.privateData.phyDevId, 3U);
EXPECT_TRUE(selected.privateData.key.keys.empty());
ASSERT_EQ(selected.memKeys.size(), 1U);
EXPECT_EQ(selected.memKeys.front().keys, (std::vector<uint64_t>{43, 44}));
EXPECT_EQ(mgr.UpdateRankOptions(input), BM_OK);
key.keys.pop_back();
WriteDeviceMemoryKey(key, peer.memKeys.front());
EXPECT_EQ(mgr.UpdateRankOptions(input), BM_INVALID_PARAM);
EXPECT_EQ(mgr.Prepare(input), BM_INVALID_PARAM);
EXPECT_EQ(device->prepareCalls, 1U);
EXPECT_EQ(device->updateRankCalls, 1U);
```

本例匹配到物理卡 3，网卡是 `roce3`，对应的两个字就是 `[43, 44]`。最后删除 44 后，长度字段仍然声称有两个字，实际只剩一个。解码失败，Prepare 和 Update 都返回参数错误，下层成功调用次数没有增加。这里用的是测试构造的数字，它们只演示打包边界。

把两条单测连起来讲。第一条保证没有 Key 的端点不会在 Entity 层消失。第二条保证有 Key 后，下层选中的网卡和池注册结果属于同一张卡。

<a id="l7-diff"></a>

### 7.11 对照 master，哪些是搬迁，哪些是合并，哪些改变了行为？

先看一个最能说明动机的旧调用点。[master 的 ImportSliceExchangeInfo](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L869) 在内存段导入后，先为设备侧 Proxy 增加了一条专门路径。

```cpp
auto connSegment = std::dynamic_pointer_cast<HybmConnBasedSegment>(dramSegment_);
if (connSegment != nullptr && connSegment->IsHostProxy() && transportManager_ != nullptr &&
    (options_.bmDataOpType & HYBM_DOP_TYPE_DEVICE_TRANSPORT_MASK) != 0U) {
    ret = PrepareDeviceProviderLinks(*connSegment);
    if (ret != BM_OK) {
        return ret;
    }
}
```

[旧 PrepareDeviceProviderLinks](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L813) 遍历导入的 Provider 池，跳过本机 Provider，从实体里取得控制地址，再构造下面几项。

```cpp
transport::TransportRankPrepareInfo info;
info.isProvider = true;
info.providerControlUrl = std::string(rankIt->second.nic);
info.providerGvaBase = connSegment.GetProviderGvaBase(item.first);
prepareOptions.options[item.first] = std::move(info);
```

随后单独调用一次 `transportManager_->Prepare`。同一个函数后面还有 [通用的切片导入与传输准备](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L878)。如果只看到新版本删除了 `PrepareDeviceProviderLinks`，很容易问“那 Proxy 怎么知道 Provider 的信息了”。答案要从导出格式、切片分类、端点选择三处一起找。

| 具体职责 | master @ 86e4ccd5 | PR @ c27a073a | 为什么这样改 |
| --- | --- | --- | --- |
| BM 先实体、后切片 | [原有两次导入](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L877) | [沿用同样顺序](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L880) | 没有切片的对端仍需要参加通信 |
| 在 Entity 构造准备参数 | [ImportForTransportManager](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1063) 和 [ImportForTransport](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1854) 都遍历实体、选择首次或更新 | [合成 ImportForTransport(bool)](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1481) | 共用一套端点选择与状态更新，保留是否带池 Key 的差别 |
| 设备 Proxy 识别候选对端 | [还要求实体头的 phyDevId 与本机相同](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L966) | [Entity 只检查非空 NIC](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L851)，[多卡匹配下沉](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L393) | 多卡实体头只代表其中一张卡，先按它判死会丢掉其他可用端点 |
| 导入独立 Provider 池 | [按 Provider / Proxy 分支](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L378)，[旧 ImportHostProvider 位于 hybm_conn_based_provider.cpp](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L396) | [统一处理有效 DRAM 对端](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L350)，[同名函数搬到 hybm_conn_based_segment.cpp 并调整分类与映射处理](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1055) | 保留按身份处理本地共享池的逻辑，让有效池切片参加通用传输导入 |
| 决定能否读取池 Key | [旧标记 ProviderPool](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L450)，[除普通 PeerSlice 外，ProviderPool 还要求 HOST_RDMA 位](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1806) | [有效池标成 PeerSlice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1087)，[统一看切片分类](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1446) | 纯设备 RDMA 也可以从通用切片路径读多卡注册结果 |
| 组织设备 Provider 的传输信息 | [额外携带 isProvider、providerControlUrl、providerGvaBase](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/common/hybm_transport_common.h#L230) | [只保留 nic、privateData、memKeys](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/common/hybm_transport_common.h#L234)，[Compose 和多卡管理器处理设备差异](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L458) | 从实体取端点，从切片取内存信息。池范围仍由内存段管理 |
| 首次 Prepare 失败 | [旧切片路径在检查返回值前就写 true](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1880) | [成功后才写 true](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1505) | 下一轮仍能按首次准备重试 |

这里也能区分两个名字一样的 `isProvider`。上表旧版 `TransportRankPrepareInfo::isProvider` 是每个对端附带的特殊字段，它已移除。当前 [初始化里的局部变量 isProvider](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1657) 用来决定本地如何打开传输资源。前者属于对端参数，后者属于本地初始化，彼此没有矛盾。

**用反例解释为什么不能在 Entity 里提前比物理卡号。** 假设 Provider 的卡是 1 和 3。[多卡导出](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L316) 将第一张卡的物理号 1 写入代表字段，完整的 1、3 在端点列表里。Proxy 使用卡 3。如果现在还只比头字段，3 与 1 不等，连解析列表找到卡 3 的机会都没有。7.10 的第二个测试就展示了保留这份资料后如何取得正确的结果。这个例子解释把旧判断直接套到新布局上会有什么问题，不依赖旧版已经支持相同的多卡布局。

### 7.12 遇到问题时，按数据最后出现的位置排查

假设问题是“1 已收到 ADD，为什么没有拿到 2 的池 Key”。只观察 rank、长度、条数和状态就足够，不用打印真实的 Key 内容。

| 观察点 | 在 1 上预期看到什么 | 如果不符合预期，下一处看哪里 |
| --- | --- | --- |
| [BM 收到的 others](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L899) | rank 2 有非空 baseInfo 和一份 externalInfo | 回到第五讲的导出和第六讲 GM 的 ADD 打包 |
| [importedRanks_](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L883) | 查到 2 的实体，NIC 非空 | 读实体失败、rank 下标，或导出侧网络信息 |
| [实体阶段的 Prepare 参数](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L887) | 有 2，`memKeys` 为空 | 这里为空符合预期。若连 2 都没有，再查 NIC 和传输管理器 |
| [内存段导入结果](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1087) | 2 的有效池被记为 PeerSlice | 检查类型、所属 rank、池基址、长度与重复导入冲突 |
| [importedMemories_](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1473) | 非空 Key 插入 2 的集合 | 查 reader 位置、`entryKinds[i]` 和 Key 长度 |
| [切片阶段参数](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1499) | 2 的端点带有池 Key | 查是否走到 true 分支，两张表是否用同一 rank |
| [Compose 的设备参数](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L453) | 目标设备部分存在，卡与 Key 对应 | 查协议掩码、设备部分长度、多卡端点数与各卡长度 |
| [原生 RDMA 的 MR 表](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1087) | 有按实际地址索引的区域记录 | 查单卡注册结果是否成功解析、是否做了 GVA 到 DVA 的转换 |

如果反过来查 2 处理 1，预期就不同了。2 要认识 1 的端点，1 的池 Key 长期为空完全合理。先确认方向再查表。

再回第六讲。[两步成功后才更新 addedPeers_](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L891)，[异步执行结果](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L236) 决定 ADD_ACK。这个结果确认本地 ADD 工作完成，激活仍然要等后续 ESTABLISH 和 GM 双向检查。

### 7.13 如果轮到你讲给同事听

> 我会先在白板上画出两张表。一张按 rank 记通信端点，一张按 rank 记远端池的注册结果。Provider 2 和 Proxy 1 都要进入彼此的端点表。两者里面只有 2 提供池，所以 1 还要保存 2 的池范围和注册结果。
>
> ADD 先导入实体，按端点组织传输参数，再导入实际存在的切片，把对应 Key 补上。是否带 Key 由参数控制，第一次 Prepare 还是后续 Update 由本地管理器的状态控制。已经入组的 2 可以只做一次不带池 Key 的 Update，就完成对 1 的这次 ADD。
>
> 这次 PR 把原来两套组织参数的代码合在一起，去掉设备 Proxy 单独准备 Provider 控制地址的分支。有效的 Provider 池沿普通 PeerSlice 路径导入。设备多卡的差异留在 Compose 和多卡管理器里处理。下一步要讲的，就是怎样让选中的卡和那张卡的 Key 对上。

<a id="l7-quiz"></a>

### 7.14 合上源码再试一次

1. 为什么应该遍历 `importedRanks_`，不能只遍历 `importedMemories_`？
2. 已入组的 Provider 2 第一次收到 Proxy 1 的资料，`transportPrepared_ = true`。它会调几次准备接口？这次参数里给 1 带哪些信息？
3. 新来的 1 在同一批收到 0 和 2 的实体与各一份池切片，且此前未准备过。Entity 向 Compose 调用几次 Prepare、几次 Update？
4. `ImportForSegment` 为什么要在 `ReadSliceTransportKey` 之前？`dramIndex` 有什么用？
5. 2 更新 1 的端点时，参数中 0 的 `memKeys` 也空了，能否据此断言旧 MR 已经被删除？
6. 旧版 `ImportHostProvider` 现在还在吗？哪个变化让通用传输路径能读到纯设备 RDMA 的池 Key？
7. 物理卡 1、3 对应设备 Key 的内容是 `[1, 42, 2, 43, 44]`。物理卡 3 应取哪一段？能直接拿卡号 3 当数组下标吗？
8. 看到 Prepare 成功能否立即宣布 Join 成功？

<details>
<summary>展开参考答案</summary>

1. 端点可以存在而没有池。只遍历内存表会漏掉 Proxy，导致 Provider 无法为它准备通信。
2. 按本例本批只有 1，调一次 `UpdateRankOptions`。1 有 NIC 和私有端点信息，没有池 Key。整批切片数为零，BM 不再触发第二轮。
3. 一次 Prepare、一次 Update。两轮都以一批对端为单位。下层按协议和本地卡分发的调用数另算。
4. 要先推进 reader 到 Key 起点，并判断描述是否属于有效 PeerSlice。`dramIndex` 把子数组的结果还原到输入数组的正确位置。
5. 不能。临时参数、Entity 缓存和具体协议的 MR 表有不同的生命周期。本例原生 RDMA 逐项插入或更新，空循环没有清表。
6. 仍在，移到了 `hybm_conn_based_segment.cpp`。有效池的分类从旧 ProviderPool 调整为 PeerSlice，通用路径可以继续读取注册信息。
7. `[43, 44]`。先按端点顺序读长度，第二个端点的物理号才是 3。不能把物理卡号当成数组下标。
8. 不能。ADD 之后还要确认目标连接就绪，GM 要核对双向状态，最后由本地激活回调唤醒 Join。

</details>

---

**继续阅读**　[第八讲 · 多卡选卡](#lesson-8)

<a id="lesson-8"></a>

## 第八讲 · 多卡选卡，两端怎样独立选中同一对卡？

假设 Proxy 1 只有物理卡 5，Provider 2 有物理卡 0、1、2、3。两边都收到了对方的端点资料。Proxy 要把哪个远端 NIC 和哪份内存 Key 交给自己的单卡管理器？Provider 应该让本地哪张卡负责 rank 1？

先给答案。在下面这个 Device RDMA 例子中，**Proxy 1 的卡 5 对应 Provider 2 的卡 1**。理由是单卡一侧的 rank 为 1。换成卡 6，只要仍无同号卡、候选不变，结果仍是 Provider 的卡 1。把这个独立算例中的 Proxy rank 改成 3，结果就变成 Provider 的卡 3。

这一讲会解释为什么两边即使从各自的“本地”出发，也能得到互为反向的一对结果。前提是双方看到一致的端点列表，且能用的卡对从另一侧看也相同。它不保证网络一定连通。

[输入与输出](#l8-input) · [两个入口](#l8-entry) · [逐行读算法](#l8-select) · [三个例子](#l8-examples) · [无同号的多卡](#l8-fallback) · [URMA 筛选](#l8-urma) · [路由生效](#l8-routes) · [对照 master](#l8-diff) · [验证与自测](#l8-check)

<a id="l8-input"></a>

### 8.1 把断点放在第七讲的最后一步

第六讲 GM 已经决定 1 和 2 需要交换资料。第七讲 Entity 从 `importedRanks_` 拿到端点，从 `importedMemories_` 拿到可用的池 Key，Compose 取出了对应协议的那一部分。这一讲从这里接手。

```text
Proxy 1 的本地视角                         Provider 2 的本地视角
本地只有一张卡                            本地有四张卡
远端 2 给了四个端点                       远端 1 给了一个端点
        ↓                                          ↓
我该使用 2 的哪一个端点？                  让我的哪张卡负责 1？
        ↓                                          ↓
取出该端点的 NIC、私有数据和池 Key         对应单卡管理器接收 1 的资料，记下路由
```

沿用前七讲的 rank 编号。主例中 Provider 0、2 各有四张卡，Proxy 1 原来用卡 0。为了看清规则，手算时把 Proxy 1 的卡分别换成 3 和 5。假设相关卡都成功打开，使用原生 Device RDMA，进入选择函数的每一对卡都保留。URMA 的额外限制放在 8.9。

看 [SelectMatchedCards](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L393) 的函数签名。手算时可以先把这一行抄在白板上。

```cpp
Result MultiDeviceTransportManager::SelectMatchedCards(uint32_t localRank, const Card *local, size_t count,
                                                       uint32_t rank, const TransportRankPrepareInfo &peer,
                                                       size_t &index, TransportRankPrepareInfo &selected)
```

| 名字 | 含义 | Proxy 1 处理 Provider 2 时 | Provider 2 处理 Proxy 1 时 |
| --- | --- | --- | --- |
| `localRank` | 当前进程的 rank | 1 | 2 |
| `local` 和 `count` | 本地卡数组与长度 | [5]，长度 1 | [0, 1, 2, 3]，长度 4 |
| `rank` | 对端 rank | 2 | 1 |
| `peer` | 对端提供的描述 | 2 的多卡描述 | 1 的单卡描述 |
| `index` | 输出，本地卡数组下标 | 0，即物理卡 5 | 1，即物理卡 1 |
| `selected` | 输出，选中的远端端点 | 2 的卡 1，附已有的对应 Key | 1 的卡 5，没有池 Key |

**先辨清四种数字。** `rank` 标识进程。`phyId` 标识物理卡。`logicId` 是运行时使用的逻辑设备号。`index` 是本进程 `cards_` 数组的下标。例如本地物理卡为 `[1, 3, 5]`，物理卡 5 的下标为 2。另一端选择同一张物理卡时，它在另一份数组中的位置可以完全不同。

看 [Card 的定义](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.h#L55)。后续执行时除了设备编号，还要用到这张卡自己的上下文和传输管理器。

```cpp
struct Card {
    uint32_t phyId;
    uint32_t logicId;
    void *context;
    TransManagerPtr manager;
};
```

### 8.2 两边拿到的卡顺序从哪里来？

为什么“取第 2 个候选”在两边都有明确含义？要从设备打开一路追到导入。先看 [MultiDeviceTransportManager::OpenDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L110)。

1. 枚举可见设备。用 [一份单卡配置](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L121) 逐张调用 `OpenSingleDevice`。打开失败的设备跳过。已打开设备若拿不到所需上下文或逻辑 ID，代码会返回错误。所有卡都不可用也会报错。
2. [OpenSingleDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L208) 在独立部署下获取用于匹配的编号，并对原生 RDMA 调用 `PortActive()`。[该检查](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L448) 在查询接口可用时检查端口状态。后面的选择函数不再逐对查询 RDMA 端口。
3. 添加本地卡并完成排序。

```cpp
cards_.push_back({phy, static_cast<uint32_t>(logic), context, manager});
```

遍历结束后，检查是否至少保留一张卡，再按物理号升序排列。

```cpp
if (cards_.empty()) {
    BM_LOG_ERROR("no active transport devices, rank=" << rank_);
    return BM_ERROR;
}
std::sort(cards_.begin(), cards_.end(), [](const Card &a, const Card &b) { return a.phyId < b.phyId; });
return BM_OK;
```

后续 [GetPrivateData](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L308) 与 [QueryMemoryKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L333) 都按这份 `cards_` 的顺序组织数据。若只成功打开一张卡，导出普通单卡描述。如果有多张卡，前者写入 `CARD_LIST` 和端点，后者为每张卡的 Key 写入长度再写内容。

```text
本地 cards_ 数组下标     0                1                2
物理号                   1                3                5
实体的端点次序           NIC1、私有数据   NIC3、私有数据   NIC5、私有数据
切片的设备 Key 次序      长度、Key1       长度、Key3       长度、Key5
```

接收端进 [DecodeCards](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L63)。没有多卡标记就把整个 peer 当作一个远端端点。有标记时逐个恢复端点，并做如下检查。

```cpp
if (desc.words > data.size() - pos || desc.nic[sizeof(desc.nic) - 1] || desc.ip[sizeof(desc.ip) - 1] ||
    (!cards.empty() && desc.phyId <= cards.back().privateData.phyDevId)) {
    return false;
}
auto &card = cards.emplace_back();
card.privateData.phyDevId = desc.phyId;
card.nic = desc.nic;
std::memcpy(card.privateData.ip, desc.ip, sizeof(desc.ip));
card.privateData.key.keys.assign(data.begin() + pos, data.begin() + pos + desc.words);
pos += desc.words;
```

看条件最后一项。新端点的物理号必须严格大于前一个。重复或倒序都不能通过。解码器还会检查长度、字符串边界，并且带多卡标记的描述最后要还原出至少两个端点。这样，后续选择规则可以依赖稳定的物理卡顺序。

[读取 Key](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L89) 时，外层循环遍历切片的设备 Key，内层按刚恢复的卡顺序读取本卡的长度和内容。每份 Key 都要恰好读完。没有 `memKeys` 时，端点照样可以还原。这能解释第七讲为什么实体阶段就可以选卡，后面附带 Key 再用同一套判断。

<a id="l8-entry"></a>

### 8.3 两端进入不同函数，怎么保证使用同一套规则？

先看两条调用链。在独立部署的设备协议这条路径上，[本地 isProvider](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1657) 决定 `allVisibleDevices`，[OpenTransport](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L142) 已经把两端的传输对象创建好了。

```text
本地 Proxy 单卡                                      本地 Provider 多卡
Compose::GetTransportPrepareOptions                  MultiDevice::Prepare / UpdateRankOptions
    ↓                                                    ↓
ProjectPeerCard                                      PrepareRanks
    ↓ 构造长度为 1 的本地卡数组                           ↓ 使用已经打开的 cards_
    └─────────────────── SelectMatchedCards ─────────────┘
```

**单卡一侧。** [Compose 的调用条件](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L458) 要求知道本地单卡编号、当前处理设备协议且对端不是自己。点进 [ProjectPeerCard](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L381)。

```cpp
Result MultiDeviceTransportManager::ProjectPeerCard(uint32_t localRank, uint32_t phyId, const TransManagerPtr &manager,
                                                     uint32_t rank, TransportRankPrepareInfo &peer)
{
    const auto &data = peer.privateData.key.keys;
    if (data.empty() || data.front() != CARD_LIST) {
        return BM_OK;
    }
    const Card local{phyId, 0, nullptr, manager};
    size_t index;
    return SelectMatchedCards(localRank, &local, 1, rank, peer, index, peer);
}
```

- `data` 是对端的端点私有数据。单卡接单卡，没有多卡列表就原样返回。这个分支没有执行下面的多卡选择。
- `Card local{phyId, 0, nullptr, manager}` 临时描述唯一的本地卡。这里仅在选卡时使用它的物理号和管理器，不用临时对象切换设备。
- `&local, 1` 把单卡也当作长度为 1 的数组，从而复用多卡函数。
- 为什么 `peer` 出现两次？前一个是输入的完整资料，最后一个是输出。函数先把输入解成独立的 `remote` 数组，最后才把选中的一份移回 `peer`。这里处理的是 Compose 为当前协议组装的临时参数，Entity 仍保留完整导入资料。单卡本地下标只能是 0，调用者无需另存路由。

**多卡一侧。** [Prepare 和 UpdateRankOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L371) 都进入 `PrepareRanks`。区别在于下游执行初次准备还是更新。两种情况下选卡调用完全相同。

```cpp
size_t index;
TransportRankPrepareInfo selected;
auto ret = SelectMatchedCards(rank_, cards_.data(), cards_.size(), rank, peer, index, selected);
if (ret != BM_OK) {
    return ret;
}
groups[index].options.emplace(rank, std::move(selected));
```

`index` 决定这份工作交给本地哪个管理器，`selected` 决定那个管理器看到哪个远端。把两个输出弄反，会导致网卡、内存 Key 和本地执行设备对不上。

<a id="l8-select"></a>

### 8.4 逐行拆开 SelectMatchedCards

#### 第一步，先把候选表示成两个数组下标

[函数开头](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L397) 先解码 `peer`。格式错误返回 `BM_INVALID_PARAM`。随后建立两个候选列表。

```cpp
using Pair = std::pair<size_t, size_t>;
std::vector<Pair> common, fallback;
const bool localFirst = count == 1 || (remote.size() > 1 && localRank < rank);
size_t first = SIZE_MAX;
```

`Pair{i, j}` 代表 `local[i]` 与 `remote[j]`。它存的是两个下标。`common` 收集符合条件且物理卡号相同的卡对。`fallback` 只保留一部分符合条件的卡对，在没有同号卡对时才使用。

`localFirst` 决定没有同号卡时先固定哪一端。把它逐项代入，避免把变量名理解成“本地优先使用自己的卡”。

| 本地卡数 | 对端卡数 | `localFirst` | 两边共同参照哪一侧 |
| --- | --- | --- | --- |
| 1 | 多张 | true | 单卡侧，即本地 |
| 多张 | 1 | false | 单卡侧，即对端 |
| 多张 | 多张 | `localRank < rank` | rank 较小的一侧 |
| 1 | 1 | true，若进入此函数 | 只有一对，无选择歧义 |

这里依据的是实际卡数。两个 Provider 也可能一边只成功打开一张卡。后面为了方便，把 `localFirst` 指定的那一侧叫作“先固定的一侧”。

#### 第二步，枚举卡对，先判断是否可用

```cpp
for (size_t i = 0; i < count; ++i) {
    auto *urma = dynamic_cast<device::DeviceUrmaTransportManager *>(local[i].manager.get());
    for (size_t j = 0; j < remote.size(); ++j) {
        if (urma && !urma->CanConnectPeer(remote[j].privateData)) {
            continue;
        }
        if (local[i].phyId == remote[j].privateData.phyDevId) {
            common.emplace_back(i, j);
        }
    }
}
```

`i` 遍历本地卡，`j` 遍历对端卡。当前本地管理器是 Device URMA 时，`CanConnectPeer` 不通过就 `continue`，即使两张卡同号也会跳过。其余保留的组合中，如果两边物理号相同，就加入 `common`。

#### 第三步，为什么 fallback 里有时需要 clear？

下面是刚才双重循环里省略的部分。它对每一个通过兼容性筛选的卡对执行，同号卡对也会经过这里。

```cpp
const auto primary = localFirst ? i : j;
if (primary < first) {
    first = primary;
    fallback.clear();
}
if (primary == first) {
    fallback.emplace_back(i, j);
}
```

- `primary` 是这个卡对在“先固定的一侧”的数组下标。`localFirst` 为真就取 i，为假就取 j。
- `first` 初始是 `SIZE_MAX`。遇到第一个可用组合时，一定会把它更新成一个实际下标。
- 如果后来发现更小的可用下标，就清掉之前那批候选。因为循环按本地 i 在外、远端 j 在内，先遇到的可用项不一定拥有最小的 j。
- 与当前最小下标相同的组合都收进 `fallback`。所以最终只保留“先固定一侧最靠前的可用卡，搭配另一侧所有兼容卡”的组合。它不会保留整个笛卡尔积。

#### 第四步，从候选里取一个，把本地卡与对端资料一起返回

```cpp
if (fallback.empty()) {
    BM_LOG_ERROR("no compatible card pair, local=" << localRank << " peer=" << rank);
    return BM_NOT_CONNECTED;
}
const auto pair = common.empty() ? fallback[(localFirst ? localRank : rank) % fallback.size()]
                                 : common[(localRank + rank) % common.size()];
index = pair.first;
selected = std::move(remote[pair.second]);
return BM_OK;
```

`fallback.empty()` 表示一对满足条件的组合也没有。前面同号项也经过 fallback 处理，所以此时不可能还有可用的 common 项。返回 `BM_NOT_CONNECTED`，不用担心接下来对 0 取模。

| 条件 | 使用的候选 | 取哪个位置 |
| --- | --- | --- |
| 有同号可用卡 | `common` | `(localRank + rank) % common.size()` |
| 没有同号可用卡 | `fallback` | 先固定的那一侧的 **rank 编号** 对 `fallback.size()` 取余 |

`index = pair.first` 只决定本地卡的下标。`selected = std::move(remote[pair.second])` 取的是一个完整远端对象，包含这张卡的 NIC、私有信息和本轮存在的内存 Key。下一步只传这一份给单卡实现。

<a id="l8-examples"></a>

### 8.5 场景一，Proxy 1 用卡 3，Provider 2 有卡 0、1、2、3

先把数组写在纸上。方括号内是物理号，圆括号内是候选下标。

```text
Proxy 1          local  = [3]          remote = [0, 1, 2, 3]
Provider 2       local  = [0, 1, 2, 3] remote = [3]
```

在 1 上，唯一同号项是 `(0, 3)`。在 2 上，唯一同号项是 `(3, 0)`。两端 `(1 + 2) % 1 = 0`，均取自己的第 0 个同号候选。

| 进程 | 选中下标对 | 本地物理卡 | 取出的远端端点 |
| --- | --- | --- | --- |
| Proxy 1 | (0, 3) | 3 | Provider 2 的卡 3 |
| Provider 2 | (3, 0) | 3 | Proxy 1 的卡 3 |

这里的 0 是候选列表下标。Proxy 取得 2 的卡 3 的 NIC 和对应池 Key。Provider 将 1 的端点分配给本地 `cards_[3]`，准备成功后 `routes_[1] = 3`。两张卡位于各自的节点，恰好编号相同。

### 8.6 场景二，Provider 0 与 Provider 2 都有四张卡

双方的物理卡都为 `[0, 1, 2, 3]`。每端检查 16 个组合，符合条件的同号卡对有 4 个。

```text
候选位置                0         1         2         3
common 的下标对       (0,0)     (1,1)     (2,2)     (3,3)
                                         ↑
Provider 0 算        (0 + 2) % 4 = 2
Provider 2 算        (2 + 0) % 4 = 2
```

因此 0 的卡 2 对接 2 的卡 2。各自的路由表写成 `rank 0 上 routes_[2] = 2`、`rank 2 上 routes_[0] = 2`。当前这对 rank 在这个设备协议管理器中选一对卡。四张卡都注册过池，不意味着同一笔请求会被拆给四张卡执行。

**换一个更容易暴露错误的例子。** 看 [BothPeersSelectSameCardPair 的前两条断言](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2156)。

```cpp
EXPECT_EQ(select(1, 4, {1, 3, 5}, {3, 5}), std::make_pair(5U, 5U));
EXPECT_EQ(select(4, 1, {3, 5}, {1, 3, 5}), std::make_pair(5U, 5U));
```

| 视角 | 本地物理号 | 远端物理号 | common 中的下标对 | 最终下标对 |
| --- | --- | --- | --- | --- |
| rank 1 看 4 | [1, 3, 5] | [3, 5] | (1, 0)、(2, 1) | (2, 1) |
| rank 4 看 1 | [3, 5] | [1, 3, 5] | (0, 1)、(1, 2) | (1, 2) |

`(1 + 4) % 2 = 1`，取第二个候选。结果都是物理卡 5。rank 1 用本地数组下标 2，rank 4 用本地数组下标 1。两端能够一致，靠的是按物理号排列的共同项顺序与相同的取余结果，不要求两边数组等长或下标相等。

<a id="l8-fallback"></a>

### 8.7 场景三，Proxy 1 用卡 5，Provider 2 只有卡 0、1、2、3

这次没有同号卡。先暂时遮住另一端的结果，独立算两遍。

#### 从 Proxy 1 看

```text
localRank = 1        local  = [5]             count = 1
rank      = 2        remote = [0, 1, 2, 3]

localFirst = true    因为 count == 1
primary    = i       本地永远只有 i = 0
common     = []
fallback   = [(0,0), (0,1), (0,2), (0,3)]
```

[取余表达式](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L429) 走 `localRank % fallback.size()`，即 `1 % 4 = 1`。取下标对 `(0, 1)`，换回物理号就是 **本地 5，远端 1**。在 1 的单卡管理器看到的远端资料，应该是 Provider 2 的卡 1 的 NIC、私有数据和本轮附带的对应 Key。

#### 从 Provider 2 看

```text
localRank = 2        local  = [0, 1, 2, 3]    count = 4
rank      = 1        remote = [5]

localFirst = false   本地不是单卡，remote.size() 也不大于 1
primary    = j       远端永远只有 j = 0
common     = []
fallback   = [(0,0), (1,0), (2,0), (3,0)]
```

同一行代码现在走 `rank % fallback.size()`，仍是 `1 % 4 = 1`。取下标对 `(1, 0)`，换回物理号就是 **本地 1，远端 5**。Provider 在本地卡 1 的分组里加入 rank 1，后续记录 `routes_[1] = 1`。

```text
Proxy rank 1                               Provider rank 2
本地卡 5  ────────────────────────────────  本地卡 1
看到对端为卡 1                              看到对端为卡 5
```

两边取余用的都是单卡一侧的 rank。`localFirst` 在两端一真一假，恰好让两端指向同一个进程。

#### 换一个数，验证你究竟理解了哪个变量

这里有个巧合，`5 % 4` 也等于 1。只看这一题，即使用错了物理卡号，最后也可能算对。把输入改一下就能区分。

| 单卡侧 rank | 单卡侧物理号 | 多卡侧物理号 | 结果 | 原因 |
| --- | --- | --- | --- | --- |
| 1 | 6 | [0, 1, 2, 3] | 6 ↔ 1 | `1 % 4 = 1`，物理号 6 不参与取余 |
| 3 | 5 | [0, 1, 2, 3] | 5 ↔ 3 | `3 % 4 = 3`，换了 rank |
| 4 | 0 | [1, 3]，多卡侧 rank 为 1 | 0 ↔ 1 | `4 % 2 = 0`，取第 0 项物理卡 1。单卡侧即使 rank 更大，仍由它提供取余用的 rank |
| 1 | 3 | [0, 1, 2, 3] | 3 ↔ 3 | 重新有了同号卡对，回到 common 分支 |

第三行对应 [源码单测的反向视角](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2161)。只背“取较小 rank”在单卡与多卡之间会算错。

### 8.8 两边都是多卡且没有同号卡，为什么不能各自固定本地第一张？

拿 [仓库单测](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2158) 的两条断言来证明。

```cpp
EXPECT_EQ(select(1, 4, {2, 4}, {1, 3}), std::make_pair(2U, 3U));
EXPECT_EQ(select(4, 1, {1, 3}, {2, 4}), std::make_pair(3U, 2U));
```

rank 1 有卡 `[2, 4]`，rank 4 有卡 `[1, 3]`。假设所有组合都可用。先把物理卡对画成表。

| rank 1 的卡与 rank 4 的卡 | 1 | 3 |
| --- | --- | --- |
| 2 | 2 ↔ 1 | **2 ↔ 3** |
| 4 | 4 ↔ 1 | 4 ↔ 3 |

两边都是多卡，先固定 rank 较小的一侧，也就是 rank 1。它最靠前的可用卡是物理卡 2。候选只剩第一行。再用 `1 % 2 = 1`，取另一侧的第二张卡 3。

| 从哪里计算 | `localFirst` | `primary` | 按实际循环顺序留下的 fallback 下标对 | 取出的物理号 |
| --- | --- | --- | --- | --- |
| rank 1 | true | i | (0, 0)、(0, 1) | 本地 2、远端 3 |
| rank 4 | false | j | (0, 0)、(1, 0) | 本地 3、远端 2 |

如果两端都擅自固定自己的第一张卡，rank 4 会把本地卡 1 固定住，rank 1 却要求它使用卡 3。`localFirst` 解决的就是这个分歧。这里的 rank 大小只决定计算时参照哪一端，无法据此推断谁主动连接、谁发起 Copy。

#### 为什么两端能推导出同一对？

1. 有同号卡对时，两边的列表按物理卡号递增。只要双方对可用组合判断一致，得到的共同物理号顺序就相同。交换两个 rank 不改变它们的和。
2. 无同号卡对时，两端先确定同一个参照端。两端都能找到该端下标最小且有可用搭档的那张卡。固定这一侧后，剩余候选按另一端的数组下标递增。两端用相同 rank 对相同候选数取余，选到的另一张卡也相同。
3. 交换本地和远端之后，返回值从 `(i, j)` 变成 `(j, i)`。这才是双向匹配。若两边看到的是不同批次的端点，或对可用组合判断不一致，就不能只凭取余公式保证一致。

<a id="l8-urma"></a>

### 8.9 URMA 为什么要先过滤？什么时候真的会执行 fallback.clear()？

看 [循环内的 dynamic_cast](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L407)。本地卡管理器是 `DeviceUrmaTransportManager` 时，先调用 [CanConnectPeer](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L812)。把它的核心条件列出来。

```cpp
if (!opened_ || cleanupFailed_ || localEndpointDesc_.empty()) {
    return false;
}
int32_t localId = -1;
topoManager_.GetLocalId(localId);
UrmaEndpointDesc peer{};
if (ParsePrivateDataToEndpointDesc(privateData, localId, peer, true) != BM_OK ||
    peer.protocol != protocol_) {
    return false;
}
return std::count_if(localEndpointDesc_.begin(), localEndpointDesc_.end(), [&](const auto &desc) {
    return desc.localId == localId && (desc.remoteId == peer.localId || desc.remoteId == -1);
}) == 1;
```

第一处判断当前管理器是否已打开、清理是否正常，以及本地是否有端点。后面拿到的是拓扑中的 `localId`。先在对端描述中严格查找能指向本地的端点，检查协议，再反过来确认本地指向对端的记录恰好有一条。[严格解析的匹配逻辑](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L285) 允许 `remoteId == -1` 的通配情况，匹配多条也会失败。这个拓扑 ID 和组里的 rank 各有含义。

读 [CardSelectionRequiresUniqueReciprocalEndpoint](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5334)。本地 ID 是 3，对端 ID 是 2。开始时本地记录指向 1，无法匹配 2。加一条指向 2 的记录后通过。对端改成指向 4 后失败，改成通配后通过。最后重复添加本地匹配记录，又因不唯一而失败。物理号相同不能替代这个检查。

#### 手推一次 clear 真的发生的情况

以下是一张为了讲循环顺序而构造的兼容关系表。行是 rank 4 的本地卡，列是 rank 1 的卡。假设从另一端看兼容关系完全对称。

| rank 4 的卡与 rank 1 的卡 | 卡 2，j = 0 | 卡 4，j = 1 |
| --- | --- | --- |
| 卡 1，i = 0 | 跳过 | 可用 |
| 卡 3，i = 1 | 可用 | 跳过 |

在 rank 4 上，双方多卡且 `4 > 1`，所以 `localFirst = false`，`primary = j`。代码的扫描顺序是逐行。

| 扫描的下标对 | 动作 | first | fallback |
| --- | --- | --- | --- |
| (0, 0) | 不兼容，跳过 | SIZE_MAX | 空 |
| (0, 1) | 第一个通过的组合 | 1 | [(0, 1)] |
| (1, 0) | 发现更小的 j，清掉旧候选并加入这一项 | 0 | [(1, 0)] |
| (1, 1) | 不兼容，跳过 | 0 | [(1, 0)] |

最后得到本地卡 3 对远端卡 2。若只取扫描中最先通过的一对，会得到卡 1 对卡 4。反向从 rank 1 看，它会优先固定卡 2，所以需要这次 `clear()`。如果所有组合都不兼容，函数直接返回 `BM_NOT_CONNECTED`，不会绕过协议约束去强配一张卡。

### 8.10 第一次还没带 Key，为什么第二次能把 Key 对上？

回到 [SingleDeviceImportsMatchingCardAndKeys](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2164)。这个测试把两次准备串了起来。本地物理卡为 3，对端物理卡为 `[1, 3]`。先只有端点，再给切片加上设备 Key。

```cpp
peer.privateData = sender.GetPrivateData();
ASSERT_EQ(mgr.Prepare(input), BM_OK);
TransportMemoryKey key;
key.keys = {1, 42, 2, 43, 44};
WriteDeviceMemoryKey(key, peer.memKeys.emplace_back());
ASSERT_EQ(mgr.GetTransportPrepareOptions(input, COMPOSE_DEVICE_RDMA, output), BM_OK);
const auto &selected = output.options.at(1);
EXPECT_EQ(selected.nic, "roce3");
EXPECT_EQ(selected.privateData.phyDevId, 3U);
EXPECT_TRUE(selected.privateData.key.keys.empty());
ASSERT_EQ(selected.memKeys.size(), 1U);
EXPECT_EQ(selected.memKeys.front().keys, (std::vector<uint64_t>{43, 44}));
EXPECT_EQ(mgr.UpdateRankOptions(input), BM_OK);
```

把两轮输入并排看。第一轮解出两个端点，没有池 Key，也能根据同号规则选择卡 3。第二轮 Compose 把协议部分拆出后，`DecodeCards` 依次读到 `[1, 42]` 与 `[2, 43, 44]`，数字 1 和 2 表示后面各有多少个字。卡 3 拿到 `[43, 44]`。

```text
remote[0]     phyDevId = 1    nic = roce1    memKeys = [[42]]
remote[1]     phyDevId = 3    nic = roce3    memKeys = [[43, 44]]
                                      ↑
                        选中的是 remote[1] 这个完整对象
```

[selected 的赋值](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L432) 将整份对象交给调用方。选卡公式没有用池 Key 的数值来决定卡对。两轮端点顺序和兼容关系保持一致，就会重算得到同一对。若 Key 自身被截断，解码会直接失败，见 [删掉最后一个字后的预期](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2193) 和 [端点与内存 Key 截断测试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2201)。

<a id="l8-routes"></a>

### 8.11 选好卡以后，谁记住这次决定？

回到最开始的四个进程。恢复原始配置，Proxy 1 用卡 0，Proxy 3 用卡 1，Provider 0 和 Provider 2 都有 0、1、2、3。站在 Provider 2 的进程，假定本次准备参数包含另外三个 rank。

| 对端 | 为什么选这张本地卡 | 分组结果 |
| --- | --- | --- |
| Provider 0 | 四个同号候选，`(2 + 0) % 4 = 2` | `groups[2].options[0]` |
| Proxy 1 | 唯一同号卡 0 | `groups[0].options[1]` |
| Proxy 3 | 唯一同号卡 1 | `groups[1].options[3]` |

[PrepareRanks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L439) 按卡数创建 `groups`，遍历对端，跳过自己。面向每个 rank 调一次选择函数。分组以后，逐卡调用子管理器。

```cpp
auto ret = ForEachCard(__func__, [&](const Card &card, size_t i) {
    return update ? card.manager->UpdateRankOptions(groups[i]) : card.manager->Prepare(groups[i]);
});
if (ret != BM_OK) {
    return ret;
}
for (size_t i = 0; i < groups.size(); ++i) {
    for (const auto &[rank, info] : groups[i].options) {
        routes_[rank] = i;
    }
}
return BM_OK;
```

1. `ForEachCard` 按卡顺序切换设备上下文。每张卡都会接到自己的分组，即使本轮 `groups[3]` 为空。一个分组可以有多个对端。
2. `update` 控制子管理器执行首次准备或更新。第七讲讲过，传不传池 Key 是另一件事。
3. [ForEachCard](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L154) 中途失败就返回，跳过后面的路由写入。只有本批各卡都成功，才把本轮各个 rank 对应的本地下标写进 `routes_`。

```text
Provider 2 本地
routes_[0] = 2   → cards_[2] 的管理器处理 Provider 0
routes_[1] = 0   → cards_[0] 的管理器处理 Proxy 1
routes_[3] = 1   → cards_[1] 的管理器处理 Proxy 3
```

这是每个多卡管理器自己的 `peer rank → 本地卡数组下标` 映射。它不记录远端的数组下标，远端资料已经作为 `selected` 交给对应单卡管理器。代码在本轮写入相关项，移除对端另走 [RemoveRanks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L466)。

#### 第二张卡准备失败，第一张卡已经做过的事怎么办？

看 [测试夹具的两张卡](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1937) 和 [FailedSecondCardPrepareKeepsPreviousRoutesUntilRetry](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2072)。测试中的 `cards_[0]` 是物理 3，`cards_[1]` 是物理 4。故意预放一条旧路由 `routes_[1] = 1`。本轮新资料要求 rank 1 去卡 3，rank 2 去卡 4。

```cpp
manager.routes_[1] = 1;
HybmTransPrepareOptions options{};
options.options[1].privateData.phyDevId = 3;
options.options[2].privateData.phyDevId = 4;
second->prepareResult = BM_ERROR;
EXPECT_EQ(manager.Prepare(options), BM_ERROR);
EXPECT_EQ(manager.routes_.at(1), 1U);
EXPECT_EQ(manager.routes_.count(2), 0U);
second->updateRankResult = BM_NOT_CONNECTED;
EXPECT_EQ(manager.UpdateRankOptions(options), BM_NOT_CONNECTED);
EXPECT_EQ(manager.routes_.at(1), 1U);
EXPECT_EQ(manager.routes_.count(2), 0U);
EXPECT_EQ(manager.Synchronize(1), BM_OK);
EXPECT_EQ(second->syncCalls, 1U);
second->updateRankResult = BM_OK;
EXPECT_EQ(manager.UpdateRankOptions(options), BM_OK);
EXPECT_EQ(manager.routes_.at(1), 0U);
EXPECT_EQ(manager.routes_.at(2), 1U);
```

- 第二张卡 Prepare 失败，旧的 `routes_[1] = 1` 保留，`routes_[2]` 仍不存在。
- 第二张卡 Update 也失败，路由仍未改变。此时 `Synchronize(1)` 还会交给第二个管理器。
- 重试成功，`routes_[1]` 才切到下标 0，新增 `routes_[2] = 1`。

这组测试证明的是路由表在整批成功后才更新。前面某张卡的子管理器已经接到调用，代码没有在这一段逐卡撤销它的内部操作。对外讲解时不要把“旧路由还在”扩大成“所有设备的内部状态都已回滚”。

### 8.12 ESTABLISH 和 Copy 还要重新跑一遍选卡吗？

打开 [MultiDeviceTransportManager::ConnectRank](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L525)。

```cpp
Result MultiDeviceTransportManager::ConnectRank(uint32_t rankId)
{
    return Dispatch(rankId, __func__, &TransportManager::ConnectRank);
}
```

继续点进 [Dispatch](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L488)。

```cpp
std::shared_lock<std::shared_mutex> lock(mutex_);
auto it = routes_.find(rank);
if (it == routes_.end()) {
    BM_LOG_ERROR(operation << " missing transport route for rank=" << rank);
    return BM_NOT_CONNECTED;
}
const auto &card = cards_[it->second];
DeviceContext ctx(refreshContext_);
if (!ctx.Switch(card.context)) {
    return BM_ERROR;
}
return std::invoke(func, *card.manager, rank, args...);
```

- `routes_.find(rank)` 用对端 rank 查本地卡下标。查不到直接返回 `BM_NOT_CONNECTED`。
- `cards_[it->second]` 拿到本地卡对象。[DeviceContext](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L34) 记录先前上下文并切换到对应卡，必要时刷新设备。切换失败返回错误。
- `std::invoke` 把这次操作交给这张卡原有的单卡管理器。连接时调用 `ConnectRank`，读写时可以调用 [ReadRemote 或 WriteRemote](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L530)。返回值直接传回上层。

例如 Provider 2 调用 `ConnectRank(1)`，按上一节结果就会走 `cards_[0]`。批量传输还有 [按路由重新分组的入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L565)。对已经选好的这条设备路径，当前调用失败不会自动挑第二张卡再写一次。[RoutedOperationsKeepSingleCardStatusAndDoNotSwitchOnFailure](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2059) 检查了目标卡返回失败时另一张卡没有接到那次写操作。

这里说的是同一设备协议管理器内的卡选择。[Compose::ConnectRank](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L512) 在更外层还会遍历协议。不要把“这一层没有换卡重试”讲成“整个系统只有一种传输协议”。

<a id="l8-diff"></a>

### 8.13 对照 master，谁来选、在哪里选、结果怎样送给对方？

旧代码里已经有选卡策略。先看原生 RDMA 的两个文件，再看本次 PR 的新入口。

**旧路径。** [rdma_proxy_transport_manager.cpp](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L424) 中，Proxy 在专用控制握手里发出 `proxyRank` 和 `proxyPhyId`。

```cpp
RdmaProviderLinkHello hello{};
hello.magic = RDMA_PROVIDER_LINK_MAGIC;
hello.version = RDMA_PROVIDER_LINK_VERSION;
hello.proxyRank = rankId_;
hello.proxyPhyId = device_.phyId;
hello.proxyDeviceId = deviceId_;
```

[rdma_provider_control_server.cpp 的 SelectDevice](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L291) 先尝试同号且端口可用的设备，再从 `proxyRank` 对应的位置循环查找。Provider 通过 [ACK 中的 selectedPhyId](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L390) 把结果返回给对方。

```cpp
auto it = phyToDevice_.find(proxyPhyId);
if (it != phyToDevice_.end() && portActive(*it->second)) {
    return it->second;
}
for (size_t offset = 0; offset < devices_.size(); ++offset) {
    auto &dev = devices_[(proxyRank + offset) % devices_.size()];
    if (dev->phyId != proxyPhyId && portActive(*dev)) {
        return dev.get();
    }
}
```

URMA 也有自己的做法。[旧 UrmaProviderControlServer](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L185) 先收集可连接的卡，再由 [SelectCard](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L224) 优先匹配物理号，未命中则在候选中按 rank 取余。

**当前路径。** 在组管理已经交换实体信息之后，双方都能拿到对端卡列表。单卡接收方调用 `ProjectPeerCard`，多卡管理器在 `PrepareRanks` 中调用相同的 `SelectMatchedCards`。协议自己的连接过程仍然存在。选卡结果可以在本地准备参数时算出，不需要为这个选择再走上面的 Provider 专用 HELLO/ACK。

| 对照点 | master @ 86e4ccd5 | PR @ c27a073a |
| --- | --- | --- |
| 实体层的设备判断 | [设备 Proxy 还检查实体头物理号](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L966) | [保留非空 NIC](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L851)，后面再看完整卡列表 |
| 设备资料 | [Proxy 通过控制握手上报自身资料](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L424) | [Entity 的传输私有数据携带卡列表](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L308)，切片按相同顺序携带注册结果 |
| 谁给出匹配结果 | [原生 RDMA 的 Provider 选择后回告](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L390)，[URMA 的 Provider 选卡](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L189) | [两端调用同一选择函数](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L393)，URMA 保留自己的兼容性判断 |
| 如何交给单卡实现 | 专用 Provider 控制流程维护选择结果 | [单卡侧取出选中端点](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L458)，[多卡侧按选中的本地卡分组](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L450) |
| 运行期怎样找到管理器 | 旧版由各专用路径管理对端 | [Dispatch 查本地路由调用单卡实现](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L489) |

“优先同号、没有同号再按 rank 取余”在旧实现中有依据。新版本把这件事推广到双方都可能有多张卡的情形，并明确了共同候选顺序和参照端。新旧的候选产生时机、端口检查和排列方式均有差别，不能据此承诺所有旧配置最终都用同一张物理卡。

<a id="l8-check"></a>

### 8.14 如何复核手算结果，遇到连接问题先看什么？

**源码中的四组验证。** [BothPeersSelectSameCardPair](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2137) 将本地和远端互换，最后返回的是物理号对。[SingleDeviceImportsMatchingCardAndKeys](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2164) 检查 NIC 与 Key 是否来自同一张卡。[FailedSecondCardPrepareKeepsPreviousRoutesUntilRetry](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2072) 检查新路由何时生效。[CardSelectionRequiresUniqueReciprocalEndpoint](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5334) 检查 URMA 端点的唯一匹配要求。

**这次讲解额外做的离线验证。** 从 `c27a073a` 提取 `GetPrivateData`、`DecodeCards`、`ProjectPeerCard`、`SelectMatchedCards` 的 C++ 实现，使用简化的管理器和模拟端点，以 C++17 编译运行。在这组输入里，以下检查均通过。

| 检查 | 输入范围 | 核对的结果 |
| --- | --- | --- |
| 7 组固定例子 | 本讲三种主场景、原始卡 0 和三个补充示例 | 两端选中的物理号和手算一致 |
| 19,220 组全兼容输入 | 每端从物理号 0 至 4 选非空子集，各 31 种。rank 从 0 至 4 中取两个不同的有序编号，共 20 种。合计 `31 × 31 × 20` | 正反方向互为反向，符合手算公式，有无池 Key 时选择一致，附带的模拟 NIC、私有数据、Key 均对应该卡 |
| 512 种兼容关系 | 两端各有 0、1、2 三张卡，rank 为 4 和 1。对 9 个组合枚举 `2⁹` 个可用性表，反向使用转置 | 有可用组合时两端指向同一对可用卡，全部不可用时两边都返回未连接 |

这次离线验证使用模拟的兼容判断，没有执行仓库 UT、真实 NPU 建链、端口故障切换或跨机 Copy。512 种输入验证的是给定对称兼容关系时的选择逻辑，真实设备的 URMA 拓扑与端点解析仍需要对应环境验证。

**如果日志里两端的卡号看起来对不上，按下面的顺序查。**

| 现象 | 先核对什么 |
| --- | --- |
| 两端打印的 index 不同 | 先把各自下标转换为物理号，再比较本地和远端是否互为反向 |
| 预期有四张卡，候选里只有三张 | 查设备打开结果、排序后的 `cards_` 与实际导出的端点列表 |
| `invalid device list` | 看多卡头、端点物理号顺序、长度和每份 Key 的边界 |
| `no compatible card pair` | 看 URMA 的端点是否唯一互指、协议是否匹配。没有同号卡本身不会导致此错误 |
| 已算出卡对却 `missing transport route` | 核对本批各卡准备是否全部成功、目标 rank 是否被移除、是否查看了正确的管理器 |
| 端点和路由都正确，连接仍未就绪 | 沿 `ConnectRank` 继续看具体协议，第九讲再展开 |

### 8.15 如果明天要给同事讲，先画这张图

```text
同一份池逐卡注册  →  每张卡有可用的注册结果
                                   ↓
GM 按 rank 交换资料  →  两端还原有序端点、对应 Key
                                   ↓
                       先筛出协议能使用的卡对
                         ├─ 有同号 → 双方 rank 之和取余
                         └─ 无同号 → 单卡侧优先，否则较小 rank 侧优先
                                      固定该侧首张可用卡，再按该侧 rank 取余
                                   ↓
                 本地卡下标 + 完整远端端点 → 单卡管理器
                                   ↓
                       各卡成功后记录本地路由
```

> 先区分注册和选卡。Provider 让多个设备都能使用同一块池，到了和某个 rank 建立设备通信的阶段，再为这对 rank 选出一对卡。双方都按物理号有序的端点来算。同号候选存在时，用两个 rank 的和取余。没有同号时，双方先固定同一个参照端的第一张可用卡，再用该端的 rank 从另一端兼容的卡中取一张。
>
> 选择函数给出本地卡下标和远端完整资料。Proxy 得到自己需要的对端 NIC 和对应的池 Key。多卡 Provider 知道把对端交给哪个单卡管理器。等各卡都准备成功以后，再记下这个对端对应的本地路由。后续连接和读写就可以沿着这条路由执行。

### 8.16 合上源码，给自己出八道题

1. 物理卡数组 `[1, 3, 5]` 中，`routes_[4] = 2` 表示哪个进程的哪张卡？
2. Proxy rank 1 用卡 6，Provider rank 2 有 `[0, 1, 2, 3]`。没有其他过滤时，结果是 6 ↔ 2 还是 6 ↔ 1？
3. 单卡侧 rank 4、卡 0，多卡侧 rank 1、有 `[1, 3]`。按哪个 rank 取余？
4. rank 1 有 `[1, 3, 5]`，rank 4 有 `[3, 5]`。选中什么，两边的本地下标是多少？
5. 两边都多卡却没有同号时，`fallback` 会收下全部可用组合吗？为什么有 `clear()`？
6. 第一次准备没带内存 Key，第二次加上 Key 后会怎样匹配卡？
7. 第二张卡准备失败，能否断言第一张卡内部的操作都已撤销？
8. 已看到 `routes_[1]`，能否断言 Join 已经成功？如果一次写失败，能否期待这个管理器立即换卡重写？

<details>
<summary>展开参考答案</summary>

1. 这个管理器在本进程用下标 2 的物理卡 5 处理对端 rank 4。单凭这个值不知道对端是哪张卡。
2. 6 ↔ 1。用单卡侧 rank 1 对四个候选取余。
3. 用单卡侧 rank 4。`4 % 2 = 0`，对端第 0 项是卡 1，所以 0 ↔ 1。
4. 共同物理号为 3、5。`(1 + 4) % 2 = 1`，选卡 5。rank 1 的下标为 2，rank 4 的下标为 1。
5. 只留参照端最靠前且存在兼容搭档的那一张卡所对应的组合。稍后发现更小的可用下标时，需要清掉此前的整批候选。
6. 在端点和兼容关系不变、Key 格式有效时，仍会算出同一对。Key 按卡顺序拆到每个端点，最后整体取出选中的远端对象。
7. 不能。能确认的是这批新路由尚未发布，子管理器内部的副作用需要另外核对。
8. 两者都不能。路由说明工作要交给谁，连接和激活还要等后续结果。这一层的 Dispatch 直接返回目标卡的执行结果。

</details>

---

**继续阅读**　[第九讲 · Establish](#lesson-9)

<a id="lesson-9"></a>

## 第九讲 · Establish，Prepare 已经启动 QP 管理器，为什么还要 ConnectRank？

**先区分“开始做”和“已经能用”。** 继续跟 Proxy 1 访问 Provider 2。第八讲已经选好一对卡，知道该把工作交给谁。现在要等底层报告就绪，再把本端结果交给 GM。对于原生 Device RDMA，真正创建 QP 和发起异步连接的是后台线程。`ConnectRank(2)` 在调用线程上等目标 2 的结果。换成 URMA 或 Host RDMA，等待范围和主动方都会变。

[从回调进入](#l9-entry) · [原生 RDMA](#l9-rdma) · [URMA](#l9-urma) · [Host RDMA](#l9-host) · [回到 GM](#l9-end)

<a id="l9-entry"></a>

### 9.1 画两条时间线，找到我们现在站的位置

```text
进程 1 的 ADD 工作                 1 的设备侧后台工作（原生 RDMA，动态入组）
  导入 2 的实体
  SetPeerNetworks ──────────────→  记住对端网络地址
  Startup ──────────────────────→  启动工作线程
  导入切片、更新 MR                  等待 socket，创建 QP，异步连接，查询状态
  回复 ADD_ACK                             │
                                            │ 两条时间线可以交错
进程 1 收到 ESTABLISH                       │
  筛选仍有效的对端，执行 Mmap                │
  ConnectRank(2) → CheckQpReady({2}) ←──────┘
  返回本地结果 → ESTABLISH_ACK → GM 核对正反方向
```

QP 是队列对，负责底层 RDMA 工作请求。MR 是注册的内存区域。没有池 MR 的 Proxy 也可以是一个通信对端。图中的后台工作可能在收到 ESTABLISH 前就完成，也可能在 `ConnectRank` 等待期间才完成。

### 9.2 从 BM 进入 Entity，哪些 rank 真正走到 ConnectRank？

从 [OnEstablishConnection](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L990) 按顺序读三处调用。中间的错误处理单独解释。

```cpp
const auto rankIds = SelectEstablishTargets(peers);
auto mmapRet = MmapWithTrace(entity_);
auto ret = hybm_transport_connect(entity_, rankIds.data(), static_cast<uint32_t>(rankIds.size()), 0);
```

1. [SelectEstablishTargets](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1034) 查看移除标记和最近一次 ADD 的实体资料。即使编号仍为 2，旧实例的连接命令也可能过期。整批都已取消时直接返回未就绪，不再映射。
2. [hybm_mmap](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/hybm_big_mem_entry.cpp#L211) 找到本地 Entity。[Mmap](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L954) 按场景和实际存在的段执行映射。本例 [DRAM 段](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L400) 将尚未登记的远端 GVA 范围写入 VA 管理器。本机共享池可能在 ADD 已完成映射，后续会跳过。P2P 暂未就绪会沿 BM 的可重试结果返回。
3. [hybm_transport_connect](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/hybm_big_mem_entry.cpp#L219) 将过滤后的 rank 数组交给 [ConnectTransport](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L816)。没有传输管理器或命中 AIV_SDMA 条件时直接成功，否则进入下段循环。

```cpp
auto conn = GetPoolSegment();
const bool proxy = conn && conn->GetClusterRole() == HYBM_CLUSTER_ROLE_PROXY;
for (uint32_t i = 0; i < count; ++i) {
    if (proxy && ((!localShmUrmaEnabled_ && ranks[i] == conn->GetLocalProviderRank()) ||
                  !conn->HasImportedProvider(ranks[i]))) {
        continue;
    }
    auto ret = transportManager_->ConnectRank(ranks[i]);
    if (dataOperator_ != nullptr) {
        const auto connectedProtocols = transportManager_->GetConnectedProtocols(ranks[i]);
        dataOperator_->CacheRankProtocols(ranks[i], connectedProtocols);
    }
    if (ret != BM_OK) {
        BM_LOG_ERROR("Failed to connect transport, rankId:" << ranks[i] << ", ret:" << ret);
        return ret;
    }
}
return BM_OK;
```

把这段代码读成三个问题。

| 问题 | 对当前例子的回答 |
| --- | --- |
| 谁受这两项跳过条件约束？ | `proxy` 来自池所在内存段的角色。Provider 2 不会因为 1 没贡献池就被这个条件挡住 |
| Proxy 为什么可以跳过某些目标？ | 它未导入对方的池，或目标是已映射的本机 Provider 且本机 URMA 没开启。单纯位于同一台机器还不够 |
| 哪一步影响下一讲的 Copy？ | 每次实际调用后，若有 DataOperator，就把取到的协议列表写入缓存。代码先更新缓存，再检查本次返回值，空结果也有意义 |

第二讲提到的 A5 修复在这里有实际后果。[初始化资源时的 isProvider](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1657) 用 Entity 配置决定开哪些资源。到了这里，已经有池段，可以读它的角色。开启本机 URMA 的 Proxy 即使映射了同机池，也要为该路径保留连接机会。没有开启时继续走共享内存路径。

### 9.3 Compose 选哪些协议？选完协议，谁来找卡？

先看 [BuildRankProtocols](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L573)。本机 URMA 特殊配置有直接返回分支。一般路径向 TagManager 查询双方可用的层，过滤不可达层，转换成传输协议并去重。然后 [Compose::ConnectRank](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L512) 按候选依次调用子管理器。

```cpp
for (const auto protocol : protocols) {
    auto it = transports_.find(protocol);
    if (it == transports_.end()) {
        BM_LOG_ERROR("No transport found for protocol, rankId: " << rankId << ", protocol: " << protocol);
        lastResult = BM_INVALID_PARAM;
        continue;
    }
    auto ret = it->second->ConnectRank(rankId);
    if (ret != BM_OK) {
        BM_LOG_ERROR("Failed to connect rank, rankId: " << rankId << ", protocol: " << protocol
                                                        << ", ret: " << ret);
        lastResult = ret;
        continue;
    }
    connected.push_back(protocol);
}
```

如果找到的管理器连接失败，代码记录最近错误并继续尝试后面的候选。成功的协议放入 `connected`。例如某一对 rank 有两个候选，Device 成功而 Host 失败，这一层仍有可用协议。[收尾部分](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L533) 保存成功列表，无成功项时擦掉该 rank 的旧记录并返回错误。候选为空也不能在这里凭空算成功。

在多卡 Provider 上，[ConnectRank](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L525) 用第八讲写入的 `routes_[peer]` 定位本地单卡管理器。Compose 选择的是协议，MultiDevice 选择的是执行这条协议的卡。只在同一设备协议内部，某张卡失败不会自动改派到另一张卡。

<a id="l9-rdma"></a>

### 9.4 原生 Device RDMA 的第一步比 Prepare 更早，先把监听端口报对

看 [OpenDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L201) 和 [ReserveListenPort](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/device_qp_manager.cpp#L61)。下面只展开默认 BM 场景的动态入组实现。AI Core 发起模式还有 FixedRanks 分支，不能把两者的启动顺序混用。

```cpp
int DeviceQpManager::ReserveListenPort(uint16_t &port) noexcept
{
    if (rankId_ + 1U == rankCount_) {
        return BM_OK;
    }
    auto ret = CreateServerSocket();
    if (ret == BM_OK) {
        port = deviceAddress_.sin_port;
    }
    return ret;
}
```

对于任意一对动态 rank，较小 rank 当服务端，较大 rank 主动连接。编号最大的 rank 没有比它更大的客户端，不用在此预留监听端口。其余需要监听的 rank 创建服务端 socket，成功后把实际端口写回引用参数。[GenerateDeviceNic](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L218) 随后用这个值生成要导出的 NIC。

假设原计划监听端口 A，实际可用的是端口 B。若先导出 A，后续通过 GM 拿到资料的客户端就会联系错误端口。[端口冲突单测](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/wrapper/hccp/fixed_ranks_qp_manager_test.cpp#L340) 检查返回实际监听端口。[FillHccpTag](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L967) 还把这个端口纳入默认 BM 的连接标签。

```cpp
const sockaddr_in &serverNet = (rankId_ < peerRank) ? deviceAddress_ : peerNet;
    std::snprintf(output, HCCP_SOCK_CONN_TAG_SIZE, "BM_TAG_%u_%u_%u", std::min(rankId_, peerRank),
                  std::max(rankId_, peerRank), serverNet.sin_port);
```

对 rank 1、2，服务端都是 1。1 从自己的地址取端口，2 从对端地址取端口。标签按较小 rank、较大 rank、服务端端口排列。这样同 IP 上的其他 rank 组合或其他监听端口不会复用同一标签。[两端标签测试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/wrapper/hccp/joinable_ranks_qp_manager_test.cpp#L195) 正是把视角反过来比较。TRANS 分支沿用自己的地址标签格式。

### 9.5 QP 到底是谁创建的？沿 rank 1 与 2 同时往下走

看 [Prepare](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L362) 和 [UpdateRankOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L506)。首次准备提交对端网络、启动 QP 管理器、整理 MR。运行中的管理器再接纳新成员时，会重新提交网络和 MR，通常无需重新启动线程。

[SetRemoteRankInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L113) 把地址写入连接记录，若旧实例仍在移除中会先放到替换表。随后按编号分队列。

```cpp
if (it->first < rankId_) {
    newServers_.emplace(it->first);
}
if (it->first > rankId_) {
    newClients_.emplace(it->first);
}
```

`newServers_` 存的是“我要去联系的服务端”。`newClients_` 存的是“将来联系我的客户端”。这两个名字从对端的身份命名，容易看反。

| 进程 | 收到谁 | 放入哪个队列 | 谁消费 |
| --- | --- | --- | --- |
| Proxy 1 | 2 大于 1 | `newClients_` | [服务端循环](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L376) |
| Provider 2 | 1 小于 2 | `newServers_` | [客户端循环](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L403) |

这里 Proxy 1 是 socket 服务端。内存由谁提供与谁监听 socket 是两件事。一个中间编号的 rank 还可以对较小编号当客户端，对较大编号当服务端。

[Startup](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L185) 调用两端启动逻辑，已经启动时直接返回。运行中新资料会通知工作线程。下一步在 [服务端处理](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L358) 生成白名单并等 socket，在 [客户端处理](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L423) 发起 socket 连接并等待。两端最后都走 `MakeQpConnections` 和 `WaitQpConnections`。

| 到达的位置 | 真正发生的操作 | 还不能证明什么 |
| --- | --- | --- |
| [检查 socketFd](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L612) | 有可用的 socket 才继续 | QP 尚可能不存在 |
| [CreateQpHandle](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L620) | 按需创建 QP，设置 QoS，保存句柄 | 句柄存在不代表连接可用 |
| [RaQpConnectAsync](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L649) | 对仍有效且尚未发起连接的目标提交异步请求 | 接口返回不等于 QP 已就绪 |
| [RaGetQpStatus](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L680) | 查询底层状态，加锁复核目标仍待处理，写回 `qpStatus` | 还需上层读到结果并回 ACK |

重点看写回条件。移除中的旧工作不能无条件更新当前实例。

```cpp
std::unique_lock<std::mutex> lock(mutex_);
if (!IsRankPending(rankId)) {
    continue;
}
connections_[rankId].qpStatus = qpStatus;
if (qpStatus == 1) {
    BM_LOG_DEBUG("from " << rankId_ << " to " << rankId << " query qp ready.");
    finishedRanks.emplace(rankId);
}
```

### 9.6 现在再读 ConnectRank，为什么这里没有创建 QP 的代码？

```cpp
const std::vector<uint32_t> rankIds{rankId};
const auto timeout = QP_READY_CHECK_TIMEOUT_BASE + QP_READY_CHECK_TIMEOUT_PER_RANK;
auto expire_time = std::chrono::steady_clock::now() + timeout;
uint64_t tries = 0;
while (std::chrono::steady_clock::now() < expire_time) {
    if (qpManager_->CheckQpReady(rankIds)) {
        return BM_OK;
    }
    tries++;
    std::this_thread::sleep_for(QP_READY_CHECK_INTERVAL);
}
BM_LOG_ERROR("CheckQpReady timeout: " << (std::chrono::duration_cast<std::chrono::milliseconds>(timeout).count())
                                      << "ms after " << tries << " tries, error connections status: "
                                      << qpManager_->GetErrorConnectionsStatus(rankIds));
return BM_TIMEOUT;
```

[原生 RDMA 的 ConnectRank](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L424) 构造只含目标 rank 的列表，用单个目标的等待预算轮询。[CheckQpReady](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L272) 检查管理器仍在运行、编号有效、目标未处于待移除集合且 `qpStatus == 1`。超时返回 `BM_TIMEOUT`，日志还带连接状态。

让 2 等待 1。即使 `ranksMRs_[1]` 为空，2 仍然要检查 1 的 QP。[ConnectRankWaitsForRequestedPeerEvenWithoutMemory](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L593) 就是给这个场景留的回归用例。旧 [独立 Proxy 的连接入口](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L361) 与当前通用的单卡实现需要分开看。

同名的 Device RDMA 也有不同后端。[OpenSingleDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L156) 选择具体实现。[DeviceRdmaHcommTransportManager::ConnectRank](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L1141) 会收集待检查的 HCOMM channel。它与上面的原生 QP 轮询不同，也和下面 Host RDMA 使用的 HCOM 服务不同。

<a id="l9-urma"></a>

### 9.7 Device URMA，为什么传了 rank 2，却可能在等待其他 rank？

读 [DeviceUrmaTransportManager::Prepare](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1924) 时分两遍看。第一遍调用 [PreparePeerChannelsLocked](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1945) 准备通道。已有 channel 和线程，且端点资料未变就复用，端点变化而无法热替换会报错。第二遍 [ImportRemoteMemKeysLocked](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1959) 导入远端内存。失败时只对仍在待处理集合中的新资源做清理。[UpdateRankOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2232) 如果遇到还没有准备的 peer 或缺失通道与线程，会回到 Prepare。

看 [BuildPeerChannelDesc](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2003) 的关键字段。

```cpp
const bool client = rankId_ > peerRank;
desc.role = client ? HCOMM_SOCKET_ROLE_CLIENT : HCOMM_SOCKET_ROLE_SERVER;
desc.port = static_cast<uint16_t>(standalone_ ? STANDALONE_PORT_BASE + std::min(rankId_, peerRank)
                                              : peer.listenPort);
desc.notifyNum = HCOMM_NORMAL_NOTIFY_NUM;
desc.exchangeAllMems = true;
desc.qos = GetHcommChannelQos();
```

独立部署时，较大 rank 当客户端，双方从较小 rank 计算通道端口。对 1 和 2，两边都用 `STANDALONE_PORT_BASE + 1`。这里只是在构造 URMA 通道描述，不能把这个公式套到上一节原生 RDMA 的实际监听端口上。

接下来打开 [ConnectRank](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2066)，找一下循环中有没有 `item.first == rankId`。

```cpp
std::vector<HcommChannelReadyPeer> channelPeers;
channelPeers.reserve(remoteRanks_.size());
for (const auto &item : remoteRanks_) {
    for (const auto &lane : item.second.channels) {
        if (item.first != rankId_ && lane.channel != 0) {
            channelPeers.push_back({lane.channel, item.first});
        }
    }
}
// Keep channel handles alive until the wrapper finishes polling.
// Match native RDMA's wait budget; a timeout leaves channels/threads available for later checks.
const auto channelReadyTimeout =
    HCOMM_CHANNEL_READY_TIMEOUT_BASE + HCOMM_CHANNEL_READY_TIMEOUT_PER_RANK * channelPeers.size();
return HcommApiWrapper::WaitForChannelsReady(channelPeers, channelReadyTimeout, rankId_);
```

它会先校验传入的 rank，但这里收集的是**该单卡管理器中所有非自身、非零的 channel**。等待预算跟收集的 channel 数量有关。也就是说，如果 0 和 2 的通道在同一个管理器里，排查 2 的等待时间时也要看 0。另一个物理卡管理器的通道不在这张表里。

建议先读 [Prepare 建通道、Connect 再等待的测试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L1690)，再读 [超时后保留资源重试的测试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L2406)。这能解释为什么重试时可能复用同一批 channel 和线程。[旧 URMA Proxy 专用实现](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L200) 的职责在当前代码中分散到端点选择、准备和等待三步。

<a id="l9-host"></a>

### 9.8 Host RDMA，为什么编号小的 Proxy 反而主动连接？

换一个配置，只使用跨机的独立 Host RDMA。[Entity 初始化](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1657) 设置 `listenOnly`，[HcomTransportManager::Prepare](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L532) 在独立场景转入 [UpdateRankOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L765)，保存 NIC 与 MR。现在看 [ConnectRank](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L648)。

```cpp
if (standalone_) {
    std::unique_lock<std::shared_mutex> ioLock(ioGate_);
    if (listenOnly_) {
        return BM_OK;
    }
    if (rankId >= rankCount_ || nics_[rankId].empty()) {
        BM_LOG_ERROR("host RDMA provider endpoint unavailable, rank=" << rankId);
        return BM_NOT_INITIALIZED;
    }
    {
        std::lock_guard<std::mutex> mrLock(mrMutex_[rankId]);
        if (mrs_[rankId].empty()) {
            BM_LOG_ERROR("host RDMA provider pool MR unavailable, rank=" << rankId);
            return BM_NOT_INITIALIZED;
        }
    }
    ReleaseBrokenChannel(rankId);
    auto ret = ConnectHcomChannel(rankId, nics_[rankId]);
    if (ret == BM_OK && !IsPeerReady(rankId)) {
        BM_LOG_ERROR("host RDMA channel is not ready after connect, rank=" << rankId);
        return BM_NOT_CONNECTED;
    }
    return ret;
}
```

- Provider 2 的 `listenOnly_` 为真。这里不主动拨号，直接完成本侧的这个调用。对端的实际连接仍要由服务回调接收。这行返回值不足以证明某个实时 channel 已建立。
- Proxy 1 先核对目标范围、NIC、池 MR。缺一项就不能发起正常连接。清掉已坏通道后调用 `ConnectHcomChannel`。成功还会再检查 `IsPeerReady`。
- [IsPeerReady](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L1792) 要求通道存在且不等于已坏通道。主动端还要求该目标有 MR。[普通融合分支](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L677) 则按 rank 大小决定等待和主动连接，不能把它的判断直接套用到独立模式。

对照 [低编号 Proxy 主动连接](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2141) 和 [Provider 监听与通道状态](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2202) 两个用例。原来的 [独立 Host RDMA 子类](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/host/standalone_host_rdma_transport_manager.cpp#L95) 已删除，角色差异保留在公共 HCOM 管理器的独立分支。

<a id="l9-end"></a>

### 9.9 把三条路径画在一张表上，再把结果送回 GM

| 本例 rank 1 是 Proxy，rank 2 是 Provider | 谁主动联系谁 | 主要准备工作 | 当前实现何时返回 |
| --- | --- | --- | --- |
| 原生 Device RDMA 动态入组 | 2 主动联系 1 | 后台处理 socket、创建 QP、提交异步连接 | 目标 QP 就绪 |
| Device URMA 独立部署 | 2 为 client，1 为 server | 建通道、导入内存 | 当前管理器收集到的 channel 等待通过 |
| 独立 Host RDMA | 1 主动联系 2 | 登记 NIC 与 MR，Provider 监听 | 主动侧连接后检查就绪，监听侧不在此拨号 |

到这里请把“成功”分成三层。协议调用成功，Compose 可以记录协议。BM 整批完成，dispatcher 才回成功结果。GM 拿到这一方向的成功确认，还要核对反向才能激活。[如果整批只有部分目标仍有效](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1023)，即使有效目标已经连上也会回未就绪，避免让被取消的目标跟着成功。

最后一个容易踩的坑。[GetConnectedProtocols](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L550) 在 Compose 一层取建链时保存的记录，[GetLiveProtocols](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L557) 会再问具体管理器。例如 [原生 RDMA 实时检查](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L455) 还会看端口、QP 句柄和底层状态。建链缓存适合给下一讲做选择，排障还需要看当前连接状态。

### 9.10 讲给同事听，再做一次自测

> Prepare 把资料交给具体后端，有些实现这时就开始建链了。ESTABLISH 先过滤失效目标并完成必要映射，再走各自的就绪判断。原生 RDMA 盯目标 QP，URMA 看当前管理器收集的通道，独立 Host RDMA 由 Proxy 主动连接。成功协议交给 Copy 使用，整批结果返回 GM。GM 仍需核对两个方向。

1. 2 上没有 Proxy 1 的池 MR，原生 RDMA 能否直接假定 1 已连好？
2. 1 和 2 之间，谁是 socket 客户端？换成独立 Host RDMA 呢？
3. 查 2 的 URMA 超时时，为什么要关心同一管理器中的 0？
4. 两个协议有一个成功，和一批对端中有一个被撤销，返回值是否相同？

<details>
<summary>展开参考答案</summary>

1. 不能。先看后台是否把对应 QP 状态更新为 1，再看 `CheckQpReady`。
2. 本例动态原生 RDMA 由较大的 2 主动连接。独立 Host RDMA 则由 Proxy 1 主动连接。
3. URMA 在这个函数中等待同一管理器的所有有效远端通道，目标 rank 并没有把集合缩成单项。
4. Compose 对单个 rank 可以保留成功协议。BM 整批中有取消目标时会返回未就绪。这两处判断的范围不同。

</details>

---

**继续阅读**　[第十讲 · Copy 与 BatchCopy](#lesson-10)

<a id="lesson-10"></a>

## 第十讲 · Copy 与 BatchCopy，一次写入究竟交给谁

第九讲结束时，Proxy 1 已经知道通往 Provider 2 的哪些协议建好了。现在应用只传源地址、目的地址和长度。它没有告诉我们要写哪张卡，甚至没有显式传入 2。**这三个参数如何变成一次发给 2 的 WriteRemote？**

### 10.1 先在纸上执行一次

让 Proxy 1 从三个普通本地缓冲区各写一段数据，目的依次属于 Provider 0、2、0。0 和 1 同机。先给本例增加一个条件，启用 Host SHM 且 1 已成功映射 0 的池，跨机使用 Device RDMA。三次写入都在有效范围内。先只看 Entity 送给下层的参数。

| 原数组下标 | 目标池的所有者 | 1 如何访问目标 | 执行用的 rank 对 | 分到哪里 |
| --- | --- | --- | --- | --- |
| 0 | 0 | 直接访问本机映射 | (1, 1) | local，优先 SHM |
| 1 | 2 | 使用通往 2 的连接 | (1, 2) | remote，排除 SHM |
| 2 | 0 | 直接访问本机映射 | (1, 1) | local，优先 SHM |

盖住最后两列再推一次。第 0 项分到 (1, 1)，为什么没写进 Proxy 自己的池？因为**地址仍是指向 0 的映射，改写的是用于执行的 rank**。Proxy 的本地池容量仍为零。

再换回前两讲的纯 Device RDMA 条件，同机也走 RDMA，1 导入了 0 但没有建立本机 SHM 映射。三个目标所有者完全一样，分组却变成 remote 的 (1, 0) 收 0、2，(1, 2) 收 1。决定因素见 [IsSameNodeRdmaPath](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L151)。先分清这两种配置，再读代码。

### 10.2 谁允许发起这笔拷贝

从 [SmemBmEntry::DataCopy](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L547) 进来。先核对入组状态和调用参数。注意 [AUTO 方向推断](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L563)，对于独立 Provider，即使上层要求自动识别，也要知道这笔请求属于哪个方向，才能过 [CheckProviderCopy](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L490)。

```cpp
const bool deviceG2GCopy = (coreOptions_.bmDataOpType & HYBM_DOP_TYPE_DEVICE_TRANSPORT_MASK) != 0U &&
                           direction == HYBM_GLOBAL_HOST_TO_GLOBAL_HOST;
const bool sdmaCopy = (coreOptions_.bmDataOpType & HYBM_DOP_TYPE_SDMA) != 0U;
if ((deviceG2GCopy || sdmaCopy) && stream == nullptr && flags == 0U) {
    return SM_OK;
}
```

逐项代入。单开 Device RDMA 时，Provider 0 发起全局 Host 到全局 Host 的同步迁移，可以过这一关。单开 Host RDMA 时，第一个布尔量为假。开了 SDMA 时第二个布尔量为真，但这里仅检查能力位，具体方向还要看后面的算子。传入这个检查的流必须为空，标志必须为零。

对照 [master 的入口限制](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L487)，设备迁移从 URMA 扩到设备传输掩码所含的 RDMA 和 URMA。这个特判只管发起方是独立 Provider 的情况。第一节是 Proxy 发起写入，不能拿这一段去限制它。

[批量入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L665) 值得独立看一遍。

```cpp
if (IsStandaloneProvider()) {
    for (uint32_t i = 0; i < params->batchSize; ++i) {
        auto direction = direct;
        if (i != 0U || t == SMEMB_COPY_AUTO) {
            const auto size = params->dataSizes[i];
            direction = TransToHybmDirection(t, params->sources[i], size, params->destinations[i], size);
        }
        SM_RETURN_IT_IF_NOT_OK(CheckProviderCopy(direction, params->stream, flags));
    }
}
```

`direct` 已有首项方向。后续项，或者 AUTO 时的首项，都会取对应的源、目的和大小重新判断。某项不允许就从 BM 返回，此时还没有交给 Entity。稍后会看到，下层提交中途失败是另一回事。

### 10.3 地址窗口只给出候选所有者

[GetPoolSegment](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1721) 要求 DRAM 段能转成连接型段且角色非 DEFAULT。普通融合路径沿 [ResolveCopyRank](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1515) 查 HBM、DRAM，未命中按自身处理。独立部署还要问这个进程能不能直接访问整段字节。看 [LocalSliceSizeLocked](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1191) 和 [ClassifyGvaLocked](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1203)。

```cpp
uint32_t rank = 0;
if (clusterRole_ == HYBM_CLUSTER_ROLE_DEFAULT || !FindRemoteRankByVa(gva, rank)) {
    return {};
}
const auto windowBase = GetProviderGvaBase(rank);
const auto localRank = clusterRole_ == HYBM_CLUSTER_ROLE_PROVIDER ? options_.rankId : localProviderRank_;
const auto offset = gva - windowBase;
if (rank == localRank && offset < localSize && size <= localSize - offset) {
    return {AddressScope::LOCAL_PROVIDER_SHM, rank};
}
if (rank != localProviderRank_ && importedProviders_.count(rank) != 0U) {
    return {AddressScope::REMOTE_PROVIDER, rank};
}
```

1. `FindRemoteRankByVa` 从窗口找 rank。没落进这类窗口时返回默认信息，后续仍要检查 HBM。
2. `windowBase` 取该 rank 的窗口起点，减出 `offset`。Provider 看自身已分配的大小，Proxy 看映射对应的导入切片大小。
3. 先检查起点，再比较剩余长度。假设窗口有 2 MiB，切片只有 8192 B。在偏移 8191 处读 1 B 正好，读 2 B 就跨过末尾。后者不能走这段本机映射。
4. 非本机映射目标且已经导入，可以归为 REMOTE_PROVIDER。这一分支没有用远端切片长度做完整校验。剩余窗口空洞会保留 rank 并标为 UNKNOWN，详见 [告警与返回值](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1219)。分类结果本身不保证整个 API 会在哪一步报错。

对照 [旧 Provider 文件中的分类](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L570)。读这处迁移时尤其要区分映射长度、窗口跨度和有效切片长度。页对齐多出来的空间不能自动当成用户池。

### 10.4 为什么同一个地址先算出 0，又写成 1

[ClassifyCopyAddress](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L45) 同时写两个输出参数。请分别盯住 `rank` 和 `local`。

```cpp
using Scope = HybmConnBasedSegment::AddressScope;
const bool dramHit = dram.scope != Scope::LOCAL_HOST;
const bool hbmHit = ctx.hbm.Resolve(va, rank);
if (!hbmHit) {
    rank = dramHit ? dram.rank : ctx.selfRank;
}
if (dram.scope == Scope::LOCAL_PROVIDER_SHM) {
    rank = ctx.selfRank;
}
local = (!hbmHit || dramHit) && IsLocalAddressScope(dram.scope);
```

[HBM 窗口解析器](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L26) 先试 HBM。没命中才看 DRAM 的归属或本 rank。命中 LOCAL_PROVIDER_SHM 时强制把执行 rank 写成 self。最后用 [IsLocalAddressScope](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_copy_group_classifier.h#L51) 和 HBM 命中结果决定能否参加本地组。单独命中 HBM 时，不能仅凭 DRAM 给出的默认 LOCAL_HOST 判本地。

把第 0 项放回去。源缓冲区落在普通本地内存，执行 rank 为 1。目的从段里拿到 {LOCAL_PROVIDER_SHM, 0}，分类器输出 {1, true}。下层看到两端在 1 上都能操作，原目的指针没有被这个函数替换。

### 10.5 单笔请求如何用到第九讲的缓存

[MemEntityDefault::CopyData](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1109) 摘出决定分发的几行。

```cpp
    ClassifyCopyAddress(ctx, src, conn->GetAddressInfo(src, params.dataSize), options.srcRankId, srcLocal);
    ClassifyCopyAddress(ctx, dst, conn->GetAddressInfo(dst, params.dataSize), options.destRankId, dstLocal);
    options.hostShmPolicy =
        srcLocal && dstLocal && !conn->IsSameNodeRdmaPath() ? HostShmPolicy::PREFER : HostShmPolicy::EXCLUDE;
ret = dataOperator_->DataCopy(params, direction, options);
```

两端都能本地访问，且同机没有强制走 RDMA，才给 PREFER。其余给 EXCLUDE。对照 [旧版按 Provider 实现取对象的位置](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1437)，现在池的差异在提交给通用算子前已经表达在 options 里。

沿 [CacheRankProtocols](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L472)、[GetPrioritedDataOperators](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L395) 读下去。这份 Compose 算子文件在本 PR 中没有改。它保留本地协议和按层建立的协议，一端是自己时按另一端取缓存。如果没有可用对象，才 [回到标签解析候选](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L423)。最后处理 SHM。

```cpp
const auto hostShmIt = std::find_if(dataOperators.begin(), dataOperators.end(),
                                    [](const auto &entry) { return entry.first == HYBM_DOP_TYPE_HOST_SHM; });
if (hostShmIt != dataOperators.end()) {
    if (options.hostShmPolicy == HostShmPolicy::PREFER) {
        std::rotate(dataOperators.begin(), hostShmIt, std::next(hostShmIt));
    } else if (options.hostShmPolicy == HostShmPolicy::EXCLUDE) {
        dataOperators.erase(hostShmIt);
    }
}
```

`rotate` 把已有的 SHM 提到队首，`erase` 把它移出。没有创建新的传输协议。[单笔调用循环](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L185) 遇到 BM_OK 或 BM_GVA_NOT_FOUND 就停。不能笼统地说失败总会换协议重试。

假定第 1 项确实进入 [Device RDMA 的 CopyRDMA](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L544)，把 rankId 代成 1。

```cpp
if (options.srcRankId == rankId_) {
    ret = transportManager_->WriteRemote(options.destRankId, src, dest, length);
    BM_ASSERT_LOG_AND_RETURN(ret == BM_OK, "Failed to write src to dest", ret);
} else if (options.destRankId == rankId_) {
    ret = transportManager_->ReadRemote(options.srcRankId, dest, src, length);
    BM_ASSERT_LOG_AND_RETURN(ret == BM_OK, "Failed to read src to dest", ret);
} else {
    BM_LOG_ERROR("Invalid param, local rank:" << rankId_ << ", srcId: " << options.srcRankId
                                              << ", dstId: " << options.destRankId);
    return BM_INVALID_PARAM;
}
```

(1, 2) 命中第一支，向 2 写。(2, 1) 命中第二支，从 2 读，注意形参中本地地址排在前面。(0, 2) 两端都不是 1，在这个函数里报参数错误。Provider 0 自己发起 (0, 2) 时，本 rank 变成 0，第一支又成立了。

### 10.6 批量为什么保存下标

回到 [BatchCopy 入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1150)。[两份 options](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1165) 共用流和标志，分别携带 PREFER 和 EXCLUDE。同机 RDMA 会把本地策略也设成 EXCLUDE。

```cpp
localOptions.registeredHostShm = localShmUrmaEnabled_;
localOptions.localShmSegment = localShmUrmaEnabled_ ? conn.get() : nullptr;
thread_local std::vector<HybmConnBasedSegment::AddressInfo> sources;
thread_local std::vector<HybmConnBasedSegment::AddressInfo> destinations;
sources.resize(params.batchSize);
destinations.resize(params.batchSize);
conn->ClassifyGvaBatch(params, sources.data(), destinations.data());
auto ctx = MakeCopyContext(options_.rankId, hbmSegment_);
BuildCopyGroupMaps(params, sources.data(), destinations.data(), ctx, localOptions.groupMap,
                   remoteOptions.groupMap);
```

`sources` 和 `destinations` 存每项的分类结果，线程内可复用。[ClassifyGvaBatch](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1235) 在共享锁下批量查找，连续命中时可以复用上次区间信息。本机可复用的范围受切片大小限制，跨边界的请求不能沿用上个分类。再进 [BuildCopyGroupMaps](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L60)。

```cpp
std::pair<uint32_t, uint32_t> ranks;
bool srcLocal = false;
bool dstLocal = false;
ClassifyCopyAddress(ctx, reinterpret_cast<uint64_t>(params.sources[i]), sources[i], ranks.first, srcLocal);
ClassifyCopyAddress(ctx, reinterpret_cast<uint64_t>(params.destinations[i]), destinations[i], ranks.second,
                    dstLocal);
auto &groups = srcLocal && dstLocal ? localGroupMap : remoteGroupMap;
groups[ranks].push_back(i);
```

外层选择 local 或 remote，内层用执行 rank 对作键，值是原数组下标。对于开 SHM 的例子，local[(1,1)] = [0,2]。如果直接从原数组头部连续拿两项，会把本应发往 2 的第 1 项拿进来。看 [按组派发](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L267) 如何解这个问题。

```cpp
const uint32_t groupSize = static_cast<uint32_t>(indices.size());
std::vector<void *> sources(groupSize);
std::vector<void *> destinations(groupSize);
std::vector<size_t> dataSizes(groupSize);
for (uint32_t i = 0; i < groupSize; ++i) {
    const uint32_t index = indices[i];
    sources[i] = params.sources[index];
    destinations[i] = params.destinations[index];
    dataSizes[i] = params.dataSizes[index];
}
hybm_batch_copy_params copyParams{sources.data(), destinations.data(), dataSizes.data(), groupSize};
```

同一 `index` 同时取源、目的、长度，组内第二个元素对应原始第 2 项。这里复制的是请求描述，尚未搬运用户数据。注意 [批量算子的入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L216) 还会判断是否整组适合 SDMA 或优先 Device URMA，并能对 URMA 与其他请求再拆分。上面是进入逐组路径时看到的代码。

### 10.7 本机走 SHM，为什么会看到 URMA

在刚才逐组路径里继续往下看。

```cpp
if (options.localShmSegment != nullptr && ops.first == HYBM_DOP_TYPE_HOST_SHM &&
    copyOptions.hostShmPolicy == HostShmPolicy::PREFER) {
    const auto copied =
        options.localShmSegment->TryLocalUrmaBatch(copyParams, direction, copyOptions.stream);
    if (copied.has_value()) {
        ret = *copied;
        break;
    }
}
```

这里用 URMA 加速已经映射的本机共享内存。进入条件包括存在本机段、当前候选为 SHM、策略为 PREFER。再看 [TryLocalUrmaBatch](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L929)。

```cpp
const bool read = direction == HYBM_GLOBAL_HOST_TO_LOCAL_DEVICE;
if ((!read && direction != HYBM_LOCAL_DEVICE_TO_GLOBAL_HOST) || params.batchSize < HYBM_LCOPY_MIN_BATCH ||
    params.batchSize > HYBM_LCOPY_MAX_BATCH) {
    return std::nullopt;
}
```

只接本地 Device 到全局 Host 及反向，[批量上下限](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_local_copy_define.h#L32) 为 64 到 65536。还要检查映射、访问范围和引擎条件。锁要保护到同步拷贝完成。第一节的普通 Host 缓冲区不符合方向，不能拿它演示加速命中。

换成 64 个本地 Device 到全局 Host 的请求，其中 63 个本地，1 个远端。即使走到这段逻辑，传入的本地组也只有 63。返回空值表示此优化没有接手，继续普通算子。有值时，即便值是错误，也会跳出这轮循环，避免把已接手的操作重复提交。

### 10.8 谁处理已经投递出去的请求

[Entity 先调 local，再调 remote](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1202)。跳过空组，遇错返回。若第 0、2 项已经写完，第 1 项失败，前两次写入没有回滚保证。调用者要按部分完成理解。

再换到多卡 Provider 发起的批量。第一节的单卡 Proxy 无须经过这一层。[TransferRemoteBatchAsync](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L565) 根据第八讲保存的 routes_ 把 rank 对分给卡，缺路由会在分组时失败。进入提交后看这段。

```cpp
DeviceContext ctx(refreshContext_);
const TransportBatch batch{params, direction, localIndices, unregisteredGroups, batchRanks};
for (const auto &[idx, group] : groups) {
    const auto &card = cards_[idx];
    auto ret = ctx.Switch(card.context) ? batch.Submit(*card.manager, group) : BM_ERROR;
    if (ret != BM_OK) {
        lock.unlock();
        SynchronizeRanks(batchRanks);
        batchRanks.clear();
        return ret;
    }
}
```

`Switch` 恢复目标卡上下文，`Submit` 交给该卡管理器。后续卡失败时先解锁，再对已记录的 rank 尝试同步，清空记录，返回原错误。这里没有撤销已完成的写入，也没有保证这次补同步一定成功。

| 继续追的地方 | 这段改动要防什么 |
| --- | --- |
| [StreamManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L119)、[AICPU](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L41) | 同线程切卡后不能沿用另一张卡的流或待完成记录。对照 [隔离用例](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L647) |
| [Hcomm](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L1425) | 关闭再打开时还要区分管理器的使用代次。对照 [旧状态](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager_test.cpp#L845)、[重新打开](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager_test.cpp#L879) |
| [URMA 的 CopyWithSwap](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L792) | 调用前后比较本线程 pending 数。失败且新增 pending 才对本次块执行 Reset，先前的 I/O 不能证明本次已投递 |
| [Host RDMA 批量](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L391) | 独立路径持有拷贝读锁。前面已投递，后面查 MR 失败时尝试同步。另看 [中转内存选择](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L648) |

### 10.9 能查到协议，就代表这笔写一定成功吗

[CanReachDataOperators](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1767) 回答的是 rank 级问题。Provider 查询活跃协议并与配置求交。Proxy 对本地 Provider 检查映射，对其他 Provider 先要求已导入，再查连接掩码，含 Host RDMA 时还会检查活性。这个接口拿不到本次写入的偏移、大小、方向和流。

拿 [Entity 的混合批次测试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1275) 做一次反向阅读。先遮住期望值，在纸上标出哪些项可以走本地。

```cpp
auto *device = reinterpret_cast<void *>(hbm->GvaOfRank(TEST_RANK_2));
auto *lastByte = pool + TEST_DATA_SIZE - 1U;
void *src[] = {&host, device, &host, &host, &host, &host, base, &host, &host};
void *dst[] = {pool, base, lastByte, lastByte + 1U, base, pool + 64U, pool, &host, lastByte};
uint64_t sizes[] = {1U, 1U, 1U, 1U, 1U, 1U, 1U, 1U, 2U};
hybm_batch_copy_params batch{src, dst, sizes, 9U};
EXPECT_EQ(remote.at({2, 0}), std::vector<uint32_t>({1}));
const auto networkIndices =
    mapped ? std::vector<uint32_t>{3U, 8U} : std::vector<uint32_t>{0U, 2U, 3U, 5U, 8U};
EXPECT_EQ(remote.at({TEST_RANK_3, TEST_RANK_1}), networkIndices);
```

重点比较下标 0、2、5、7 与 3、8。最后一个字节开始访问两个字节，和完全处在映射内的访问，不能放进同一个本地集合。入口再看 [Provider 拷贝用例](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/smem_bm_test.cpp#L1358)，部分投递再看 [多卡提交](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2094) 与 [失败路径](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2116)。三组测试观察的是三种不同的结果。

### 10.10 给同事讲这一段

> 我们拿一笔写入先找地址所有者，再看本进程能否直接访问整个范围。能直接操作本机映射就用自己的执行 rank，跨机保留目标 rank。单笔把结果装进 options，批量多一步按下标分组。后面复用融合的协议选择和读写算子。多卡只在真正提交给某张卡时再查路由。失败时要分清尚未提交、已经部分提交和同步完成。

**合上代码自测**

1. 为什么目标属于 0，执行对却是 (1, 1)？关掉 SHM 后会怎样？
2. 为什么缓存里有 Host SHM，某一笔仍会排除它？
3. 本地组 63 项，远端组 1 项，能否满足本地加速的数量条件？
4. 入口拒绝第 3 项和第 2 张卡提交失败，调用者看到的副作用相同吗？

<details>
<summary>展开参考答案</summary>

1. 0 的池已映射进 1，实际指针仍指向那份内存。纯设备 RDMA 且已导入 0 时执行对为 (1, 0)。
2. 缓存给出候选，访问范围和同机 RDMA 策略可以在本次调用中排除 SHM。
3. 不能。进入本机优化的是分组后的请求。
4. 入口检查尚未派发。后者可能已有写入，补同步没有事务回滚语义。

</details>

---

**继续阅读**　[第十一讲 · 退组与异常处理](#lesson-11)

<a id="lesson-11"></a>

## 第十一讲 · 退组与异常处理，收到 Leave 成功能证明什么

上一讲有一笔从 1 发往 2 的写入。现在 2 主动退出。假设 1 还保存着 2 的访问 Key，0 的多卡管理器也还有一条通往 2 的路由。2 收到退组成功时，我们能不能告诉应用，所有旧连接都已经清理好了？

**不能做这个承诺。** 先把三个观察点写在白板上。GM 移除成员、各个对端删除本地资源、退出者收到应答，分别发生在三个地方。最后一件事还有超时出口。

### 11.1 先认清每一条消息的方向

只画 1 和 2 这一对，其他需要清理的成员也会各自收到 REMOVE。

```text
Provider 2                 Store / GM                 Proxy 1
    │ ── LEAVE ───────────────→ │                         │
    │                           │ 保存旧描述，清成员和边   │
    │                           │ ── REMOVE，目标 2 ─────→ │
    │                           │                         │ 标记 2 已移除
    │                           │                         │ 清传输、映射和导入记录
    │                           │ ←─ REMOVE ACK ───────── │
    │                           │ 等待名单清空或到期       │
    │ ←─ LEAVE 应答 ─────────── │                         │
    │ 清自己的导入状态           │                         │
```

图里 2 是退组人，1 是执行删除的人。1 回的 ACK 描述自己删除 2 的结果。图里没有写入的完成通知，第十讲的同步仍由数据面负责。

### 11.2 为什么先保存旧描述，再删成员

从 [SmemBmEntry::Leave](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L350) 到 [HandleControlLeave](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L1987)，服务端解包后调用 [Checkout](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L355)。和 [master 的 Checkout](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L360) 对着看，重点读新增的等待条件和移除时携带的信息。

```cpp
const bool drain =
    reqId != 0 && !providerRanks_.empty() &&
    (rankRole_[rankId] == SMEM_GROUP_RANK_ROLE_PROVIDER || rankRole_[rankId] == SMEM_GROUP_RANK_ROLE_PROXY);
const Bytes removedBaseInfo = rankBase_[rankId];
ResetRankState(rankId, connectedPeers);
aliveRanks_.erase(rankId);

```

`drain` 在重置前计算。即使 2 是最后一个 Provider，判断时集合里还有它。普通融合组、请求号为零的内部清理等情况不能套用同一等待条件。实际的内部调用见 [清理旧成员](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L1832) 和 [服务端对账](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L1884)。

`removedBaseInfo` 也必须先拷贝。[ResetRankState](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L322) 随即清空 base、external、角色、拓扑字段并移出 Provider 集合。延迟发送时如果再去查表，可能是空值，也可能已经换成新实例。

```cpp
uint32_t fwdIdx = LinkIndex(rankId, i);
uint32_t revIdx = LinkIndex(i, rankId);
if (links_[fwdIdx] != LINK_IDLE || links_[revIdx] != LINK_IDLE) {
    connectedPeers.push_back(i);
}
links_[fwdIdx] = LINK_IDLE;
transitions_[fwdIdx] = {};
links_[revIdx] = LINK_IDLE;
transitions_[revIdx] = {};
```

`fwdIdx` 和 `revIdx` 是两个方向。对其他 ACTIVE 或 CHECKED_IN 成员，任意一方向不为 IDLE，就进入 `connectedPeers`。变量名容易让人只想到 CONNECTED。即使刚交换完信息，对端也可能已经有需要清掉的记录。

### 11.3 服务端怎么做到先退出状态机，再等对端

```cpp
if (sender_ && !connectedPeers.empty()) {
    if (drain) {
        auto &leave = pendingLeaves_[rankId];
        leave.deadline = std::chrono::steady_clock::now() + std::chrono::seconds(5);
        for (auto peer : connectedPeers) {
            leave.peers.emplace(peer, 0);
        }
    }
    for (uint32_t peerId : connectedPeers) {
        EnqueueSend({SendOp::REMOVE, peerId, rankId, LinkIndex(peerId, rankId), 0, 0, removedBaseInfo});
    }
}
```

有发送器且有需要通知的成员才进这段。满足 drain 时为 2 建一条 `pendingLeaves_[2]`，按 peer 建等待项，初始值 0，截止时间为当前单调时间加五秒。发送 REMOVE 本身在 drain 分支外，普通融合也可以收到删除通知。

[TCP 服务端最后两行](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2017) 和 [ReplyAfterRemoval](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L394) 必须连起来读。

```cpp
groupManager_->ReplyAfterRemoval(rankId,
                                 [context] { ReplyWithMessage(context, StoreErrorCode::SUCCESS, "success"); });
return SM_OK;
```

```cpp
auto it = pendingLeaves_.find(rank);
if (it != pendingLeaves_.end()) {
    it->second.reply = std::move(reply);
    return;
}
lock.unlock();
reply();
```

第一段交给 GM 的是一个可以稍后执行的应答动作。第二段查到等待项就存起来，找不到就释放锁并直接调用。因此处理函数返回 SM_OK 时，客户端可能仍在等待。[CheckIn](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L181) 还会检查 pendingLeaves_，旧 2 正在等待时，即使成员状态已变 IDLE，新 2 也不能通过这次 CheckIn。

### 11.4 Proxy 1 收到 REMOVE，要先做什么

看 [三个回调的注册](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L808)。ADD、REMOVE、ESTABLISH 都拿 `peerMutex_`。互斥可以串行执行，但不同队列之间原来的入队先后顺序并不由这把锁保证。于是 [OnRemoveFromWhitelist](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L967) 先改变本地判断依据。

```cpp
removedPeers_.insert(other.rankId);
addedPeers_.erase(other.rankId);
auto ret = hybm_remove_imported(entity_, other.rankId, 0);
if (ret != SMEM_OK) {
    if (coreOptions_.deploymentMode == HYBM_DEPLOYMENT_MODE_STANDALONE &&
        (coreOptions_.bmDataOpType & HYBM_DOP_TYPE_STANDALONE_TRANSPORT_MASK) != 0U) {
        SM_LOG_ERROR("SmemBmEntry::OnRemoveFromWhitelist remove rank " << other.rankId << " failed: " << ret);
        return ret;
    }
    SM_LOG_WARN("SmemBmEntry::OnRemoveFromWhitelist remove rank " << other.rankId << " failed: " << ret);
}
```

把 2 放到 `removedPeers_`，同时删除最近一次 ADD 的记录，再调用 HYBM。即使后者出错，旧 ESTABLISH 也不能凭“还没删完”又把 2 连回去。独立部署并带有独立传输掩码时，会把错误交回上层。其他路径这里可能只记录警告。

设想一个时间顺序。旧 2 的 ESTABLISH 已排队，随后 REMOVE 先执行，之后新的 2 又完成 [ADD 记录更新](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L892)。此时 removed 标记已经被清掉，靠什么识别旧任务？

```cpp
for (const auto &p : peers) {
    const auto added = addedPeers_.find(p.rankId);
    const bool removed = removedPeers_.count(p.rankId) != 0U;
    // 同 rank 重新 ADD 后，baseInfo 与最近一次 ADD 不一致的请求属于旧实例
    const bool staleInstance =
        added != addedPeers_.end() && !p.baseInfo.empty() && added->second.baseInfo != p.baseInfo;
    if (!removed && !staleInstance) {
        rankIds.push_back(p.rankId);
    }
}
```

答案在 [SelectEstablishTargets](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1034)。发现最近一次 ADD，且请求带了非空 baseInfo，二者内容不一致时才判旧实例。这个比较有前提，无法把空描述当成可靠代次。[全部被过滤](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1000) 时连 mmap 都不做。[部分被过滤](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1023) 时剩余项可以连接，整批仍回未就绪。

### 11.5 删除一个 peer，具体删了什么

进 [MemEntityDefault::RemoveImported](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1018)。这一次请顺着失败返回的位置读。

```cpp
if (transportManager_ != nullptr) {
    auto ret = transportManager_->RemoveRanks(ranks);
    if (ret != BM_OK) {
        if (GetPoolSegment()) {
            BM_LOG_ERROR("unable to remove provider transport ranks : " << ret);
            return ret;
        }
        BM_LOG_WARN("unable to transport remove ranks : " << ret);
    }
}
```

传输在前，两个段在后。池场景传输删除失败会立即返回，避免继续撤掉仍可能被使用的地址。普通路径在这里记录警告后继续。顺着三个实现看同一个参数 `{2}`。

| 层次 | 删除 2 时做的事 | 为什么顺序重要 |
| --- | --- | --- |
| [Compose](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L492) | 先删除 2 的已连接协议记录，再让各协议删除，记录最后一个错误 | 一个子管理器失败时，其他子管理器可能已经处理完 |
| [多卡管理器](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L466) | 例如 Provider 0 先用 routes_[2] 找到卡，在对应上下文删 2，成功再擦路由 | 提前删除路由会失去定位依据。单卡 Proxy 不经过这层 |
| [Host HCOM](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L557) | 独立路径取得 I/O 独占锁，移除重连记录，跳过自身的本地 MR，逐个清理 peer | 对照 [拷贝读锁](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L391)。这个互斥范围属于该实现，不能外推到所有协议 |

多卡这几行最容易在讲解时漏掉。

```cpp
auto &card = cards_[it->second];
if (!ctx.Switch(card.context)) {
    return BM_ERROR;
}
auto ret = card.manager->RemoveRanks({rank});
if (ret != BM_OK) {
    return ret;
}
routes_.erase(it);
```

切上下文失败、子管理器失败都会提前返回。此处保留那条路由，同时 Compose 可能已经擦掉协议记录。**失败不能理解为所有对象都恢复到调用之前。**

### 11.6 为什么 2 离开，不该拆掉 1 到 0 的共享映射

[段的 RemoveImported](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L682) 先取得独占锁。看条件里有没有 `localProviderRank_`。

```cpp
if (LocalProviderMapped() && std::find(ranks.begin(), ranks.end(), localProviderRank_) != ranks.end()) {
    const auto ret = TeardownLocalProviderShm();
    if (ret != BM_OK) {
        return ret;
    }
}
for (const auto rank : ranks) {
    const auto it = importedProviders_.find(rank);
    if (it == importedProviders_.end()) {
        continue;
    }
    const auto gva = it->second.gva;
    if (mappedGvaMem_.erase(gva) != 0U) {
        RemoveProviderGva(gva);
    }
    importedProviders_.erase(it);
}
```

如果 1 映射的是 0，这次删除的是 2，第一支跳过。只清 2 对应的 GVA 记录和导入项。换成 0 离开才需要先走 [TeardownLocalProviderShm](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1015)。这也解释了第十讲本机 URMA 为什么要在同步拷贝期间保护映射。

段清理成功后，Entity 再做 [算子清理和导入信息擦除](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1050)。Provider 0 删除对端 2 时，0 自己提供给其他人的那份池还要保留。整个对象销毁在 11.9 单独看。

### 11.7 三个数字讲清为什么有的 ACK 不算

借用 [StandaloneLeaveWaitsForMatchingRemovalOrTimeout](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L293) 的数字。这条测试中退出者换成 0，对端为 1。LEAVE 请求号是 17。GM [真正组装 REMOVE 时](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1111) 才把对应的发送请求号写入等待项。假定这个值是 42。

```cpp
if (ackOp == CONTROL_REMOVE_FROM_WHITELIST_ACK) {
    auto leave = pendingLeaves_.find(targetRankId);
    if (leave != pendingLeaves_.end()) {
        auto &peers = leave->second.peers;
        auto it = peers.find(senderRankId);
        if (it != peers.end() && requestId != 0 && it->second == requestId) {
            peers.erase(it);
        }
    }
    continue;
}
```

上方 [非零结果直接跳过](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L967)。再看目标、发送人、非零请求号是否都匹配。

| 回包 | 等待项 peers[1] 如何变化 |
| --- | --- |
| 1 报告删除 0 成功，编号 41 | 留下，旧请求无法确认 42 |
| 1 报告删除 0 失败，编号 42 | 留下，编号正确但删除失败 |
| 1 报告删除 0 成功，编号 42 | 擦掉 1，还需看是否有其他 peer |

测试直接构造等待编号，再模拟这几种回包。

```cpp
auto &leave = gm_->pendingLeaves_.at(0);
leave.peers.at(1) = 42;
gm_->OnControlAck(CONTROL_REMOVE_FROM_WHITELIST_ACK, 1, {{0, 0}}, 41);
gm_->OnControlAck(CONTROL_REMOVE_FROM_WHITELIST_ACK, 1, {{0, -1}}, 42);
gm_->DrivePendingTransitions();
EXPECT_EQ(replies, 0);
if (timeout) {
    leave.deadline = {};
} else {
    gm_->OnControlAck(CONTROL_REMOVE_FROM_WHITELIST_ACK, 1, {{0, 0}}, 42);
}
gm_->DrivePendingTransitions();
gm_->DrivePendingTransitions();
EXPECT_EQ(replies, 1);
```

[DrivePendingTransitions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L831) 在扫描时发现名单为空或时间已到，就取出回调、删除等待项，随后 [在锁外执行回调](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L869)。超时且仍有成员时会打印 `timeout waiting for REMOVE acknowledgements`。11.3 看到的回调仍回复 SUCCESS。

因此五秒是等待项的截止间隔。实际回调还要看扫描时机。测试用 `deadline = {}` 模拟到期，连续驱动两次仍只应答一次。再读 [普通融合立即应答](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L326) 和 [同一 rank 先后退出时保留对应描述](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L883)，分别核对等待范围和实例信息。

### 11.8 没有主动 Leave，只是数据链路断了

这时看另一条路径。控制连接仍活着，GM 里的 CONNECTED 有可能已经过时。

1. [收集周期查询](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L891) 要求组里有 Provider，按 [30 秒间隔](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L98) 选出存活的 Provider 和 Proxy。[发送前](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1160) 还会过滤无效或重复的请求。
2. [BM 查询回调](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1051) 询问 Entity 能否提供数据链路状态。[QueryDataLinkStates](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1740) 对 Provider 遍历导入实体，排除自己，要求 [对端有 NIC](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L851)。零容量 Proxy 也可以在其中。Proxy 只遍历导入的 Provider，对本机映射查可达性，对其他 Compose 目标查当前活跃协议。
3. [重连清理](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1064) 如果发生 reset，即便先前查询为真，也上报 IDLE。未由池路径处理时才回到逐 rank 查询。
4. [服务端匹配请求](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L497)，经 [过期过滤](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L576) 后才处理。周期查询中，对存活且应建链的目标，执行下面的转换。

```cpp
const auto idx = LinkIndex(rankId, entry.dstRankId);
if (links_[idx] == LINK_CONNECTED && entry.state == LINK_IDLE) {
    links_[idx] = LINK_IDLE;
    transitions_[idx] = {};
    STORE_LOG_WARN("[GM][Server][Event] data link lost, src=" << rankId << " tgt=" << entry.dstRankId);
}
```

只把报告方向上原先 CONNECTED、现明确上报 IDLE 的边放回 IDLE。未出现的项不能当成明确断链。成员本身仍可留在组中，后续靠原有状态机推进。恢复查询还有 [回填成员信息、角色与重算关系](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L526) 的工作。[恢复后继续周期探测](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L1182) 和 [待确认成员的过滤例外](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L1237) 可以一起读。

### 11.9 退出者自己最后还要做什么

回到 [Leave 的后半段](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L371)。控制连接正常但远端 Leave 失败时会提前返回。Store 已断开时跳过远端调用。走到末尾才清 joined_ 和两个 peer 容器，并调用 `hybm_remove_all_imported`。这里失败只记 WARN，函数最后仍可返回 SM_OK。

再往后是 [ReleaseResources](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1836)。这一步发生在实体资源释放阶段，不能和收到一次 REMOVE 画等号。

```cpp
const bool standaloneTransport = standalone && transportManager_ != nullptr;
if (standaloneTransport) {
    const auto ret = transportManager_->CloseDevice();
    if (ret != BM_OK) {
        BM_LOG_ERROR("standalone transport close failed, retaining registered backing, ret=" << ret);
        RetainUnreleasedTransport({std::move(dramSegment_), std::move(transportManager_), std::move(dataOperator_),
                                   std::move(hbmSegment_), std::move(managedAllocations_)});
        initialized_ = false;
        return;
    }
}
```

独立路径优先关闭传输。关闭失败时，[RetainUnreleasedTransport](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L51) 把段、管理器、算子和托管分配留在进程内的静态容器，避免仍有注册引用时释放底层内存。代价是这些资源不能沿正常路径及时回收。这里看不到自动重试释放的保证。

关闭成功才继续看 [算子、映射、地址预留和对象清理](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1855)。Unmap 清导入映射，UnReserveMemorySpace 处理预留空间。两者分开，才不会误以为释放本地切片就能顺带清掉所有远端地址记录。

### 11.10 给同事讲这一段

> 主动退组时 GM 先撤成员，再让有关对端按旧实例信息删除连接和映射。独立路径可延迟应答，成功确认全部返回或等待到期都能结束等待。链路故障时走查询和原有建链状态机，成员可以继续留组。真正销毁实体还要单独确认传输是否关得掉。

**合上代码自测**

1. 收到成功应答，但日志里有等待 REMOVE 超时，是否矛盾？
2. 旧 ESTABLISH 在新 ADD 之后执行，哪两个字段有助于识别旧任务？
3. 1 正在使用本机 0 的池，删除远端 2 时会拆掉本机映射吗？
4. GM 收到某一方向数据链路为 IDLE 的周期报告，是否意味着目标成员已经退组？

<details>
<summary>展开参考答案</summary>

1. 不矛盾。超时路径也调用同一个成功应答动作。排查时还要看未确认成员和对端清理日志。
2. 先用 rankId 找最近一次 ADD，再比较非空的 baseInfo。另有 removedPeers_ 处理尚未重新加入的情况。
3. 不会因删除 2 触发拆除 0 的条件。需要命中本机映射对应的 Provider。
4. 不能这样推断。这条路径针对链路，主动退组另有 Checkout。

</details>

---

**继续阅读**　[第十二讲 · 整体复盘](#lesson-12)

<a id="lesson-12"></a>

## 第十二讲 · 整体复盘，从一次写入反查整个 PR

**请先试着用一句话讲出设计。** Provider 可以理解成一个支持多卡、提供共享内存池的融合 rank。Proxy 可以理解成一个本地池容量为零、能导入其他 rank 内存的融合 rank。这个模型能解释为什么可以复用 Join 和 Copy。接下来要讲清楚哪些信息必须补给融合路径，才能真的复用它。

这讲分两遍读。给同事讲主线，读 12.1 到 12.4 和 12.10。做代码评审，再读 12.5 到 12.9，拿[逐文件核查表](./standalone-fusion-coverage.md)对照具体改动。表里还列出测试全名的变化、旧用例的检查意图和新路径的验证边界。

### 12.1 从最后一行调用倒着问

延续第十讲，Proxy 1 用本地缓冲区给跨机的 Provider 2 写入一段。在已经选中 Device RDMA 且进入 [CopyRDMA](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L544) 的条件下，先只给听众看这行。

```cpp
ret = transportManager_->WriteRemote(options.destRankId, src, dest, length);
```

| 倒着问 | 找答案的地方 | 必须已经成立的事情 |
| --- | --- | --- |
| 为什么目标是 2 | [执行 rank 分类](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L45)、[池窗口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1203) | 目标属于已导入的远端池，源属于 1 |
| 为什么选到 RDMA | [候选选择](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L395)、[协议缓存](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L841) | 已经有可用的 RDMA 候选，这笔还排除了本机 SHM |
| 什么时候可以说连好了 | [原生 RDMA](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L424)、[ESTABLISH](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L990) | 本端成功通过所需检查，GM 再按应答更新链路 |
| 1 怎么知道用 2 的哪张卡 | [单卡侧投影](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L425)、[配对](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L393) | 两边能从端点信息算出一致的卡对 |
| 2 怎么知道该用哪张卡的地址和 Key | [每卡映射](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L195)、[导出 Key](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L333) | 每卡注册得到的访问材料和端点列表对应 |
| 为什么 1 没有池也能连接 | [实体导入](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L856)、[切片导入](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L740) | 端点可以先出现，切片描述的是另一件事 |
| 1 和 2 怎样认识 | [入组标识](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L283)、[建链关系](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L428) | GM 知道角色和候选关系，向双方分发需要的信息 |

这样倒着讲有一个好处。听众每遇到一个新对象，都能指出它究竟替最后这次写入补上了哪个参数。

### 12.2 正放一次，跟踪一份池和四张卡

回到第一讲的两节点。Provider 2 在节点 B 有一份 200 GiB 的池，四张可见卡。Proxy 1 在 A 上只使用本地一张卡。以下按依赖关系排列，后台建链与部分导入可以交错。

```text
2   一份池 → 逐卡映射和注册 → 端点表 + 同顺序的访问 Key
1   零容量 → 仍打开本地端点 → 可用于建立传输的实体信息
GM  识别角色 → 决定 1 与 2 需要交换 → ADD → ESTABLISH
1   解析 2 的卡表 → 取出选中的对端卡 → 更新访问资源 → 等待可用
2   解析 1 的端点 → 交给匹配的本地卡 → 记住通往 1 的路由
1   解析目的地址 → 选协议 → 写向 2 → 按相应后端语义完成
```

这里最容易多画两条箭头。第一，GM 不需要参与每次 Copy。第二，Proxy 发起一次远端写不意味着 Provider 的 CPU 也要接到一次同名 Copy 调用。远端卡已经有访问本地池所需的注册。第八讲的配对在准备阶段完成，数据面沿已选路径提交。

如果改成 Provider 0 主动把自己池中的数据迁移给 2，发起者拥有多卡，本地提交才需要沿 [Dispatch](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L489) 查自己的路由。还要先过 [Provider 的同步拷贝限制](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L490)。这正是最初“拷贝也能一样吗”需要补上的前提。

### 12.3 用一段代码辨别 Prepare 和 Connect

```cpp
auto ret = ForEachCard(__func__, [&](const Card &card, size_t i) {
    return update ? card.manager->UpdateRankOptions(groups[i]) : card.manager->Prepare(groups[i]);
});
if (ret != BM_OK) {
    return ret;
}
for (size_t i = 0; i < groups.size(); ++i) {
    for (const auto &[rank, info] : groups[i].options) {
        routes_[rank] = i;
    }
}
return BM_OK;
```

`groups[i]` 保存本地卡 i 负责的对端。先让所需的单卡管理器 Prepare 或 Update。成功之后，才把每个对端的下标写进 routes_。如果第二张卡准备失败，执行流在写路由的循环之前返回。看 [保留旧路由直到重试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2072)。

沿着这几行追问。routes_[1] 已经有值，说明知道该找哪张卡。是否能立即写，还要看对应协议的建链结果。[GetConnectedMask](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/hybm_transport_manager.h#L87) 只把底层报告的协议归并成位图。

```cpp
uint32_t GetConnectedMask(uint32_t rankId) const
{
    uint32_t mask = 0;
    for (auto protocol : GetConnectedProtocols(rankId)) {
        mask |= protocol;
    }
    return mask;
}
```

它既没有选择卡，也没有检查某个地址范围。再看 [检查实时 QP 并归还引用](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L553)、[零容量 rank 也要等 QP](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L593)。**选卡、链路就绪、地址有效**分别要找三处证据。

### 12.4 哪些和融合一样，哪些还必须保留差异

| 环节 | 沿用的机制 | 独立部署补充的条件 |
| --- | --- | --- |
| 创建 | BM 配置、Entity、段和传输对象 | 池容量决定角色，Provider 的设备网络路径可展开成多张卡 |
| 注册与导出 | 实体描述端点，切片描述内存 | 一份后备内存对应多份设备视图，零容量端仍可有端点 |
| Join | GM 的 ADD、ESTABLISH 与确认 | 角色和拓扑决定需要交换的对端，准备时匹配卡表 |
| Copy | 单笔及批量算子、协议选择、后端读写 | 识别池的实际可访问范围，限制 Provider 调用，按需路由到卡 |
| Leave | REMOVE、清传输和导入记录 | 等待匹配的确认或超时，保护尚未解除注册的资源 |

用这张表判断改动是否发散。比如把每卡 DVA、路由和批量同步放在同一多卡管理器，能解释成同一个问题，即怎样把一个 rank 的请求交给正确设备。端口、标签、线程流和 HCOM 生命周期影响共用代码，应抽出来单独审。这些地方即使不启动独立部署，也值得做融合回归。

### 12.5 旧文件去了哪里，哪些函数真的改名了

先拿最像“整文件搬家”的 [hybm_conn_based_provider.cpp](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L57) 练习。旧文件里原本就有 HybmConnBasedSegment 的成员。按函数体文本比对，30 个定义中 7 个原样保留，14 个同名调整，9 个合并或替换。打开[离线对照页](./PR1949.html)看逐函数映射。这个统计只适用于该文件。

| 从 master 开始找 | 现在接着读 | 为什么要跨文件 |
| --- | --- | --- |
| [TryLocalUrmaBatch](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L270) | [同名成员](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L929) | 仍由段保护本机映射和引擎生命周期 |
| [旧地址分类](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L570)、[GetAddressScope](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L618) | [GetAddressInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1229)、[ClassifyCopyAddress](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L45) | 先由段判断整笔访问，再由分类器产生执行参数 |
| [另一种 SHM 段的私有 memfd 入口](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.h#L86) | [HostShmPool](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.h#L28)、[TryMapMemfd](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L213) | 两类段可以共用后备文件工具，段各自管理映射和释放 |
| [HybmIsHostProviderSlice](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/common/hybm_define.h#L231) | [ImportEntryKind](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_mem_segment.h#L27)、[收集导入结果](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L740) | 删除旧判别入口。通过 PeerSlice 与 Ignored 表达是否有实际切片 |

再看彻底删除的服务对象。[ProviderService](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/common/provider_service.h#L20) 原本捆绑启动服务、注册和 Key 导出。[控制收发实现](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/common/provider_control_io.cpp#L26)、[收发接口](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/common/provider_control_io.h#L26) 支撑旧私有连接。现在成员关系归 GM，导入归 Entity，传输交给下面各后端。没有一个新类能与整个旧服务逐行对应。

| 旧链条 | 现在去哪里找相同职责 |
| --- | --- |
| [RDMA 控制服务](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.h#L33)、[本地设备](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.h#L32)、[握手数据](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_link.h#L34)、[Proxy 管理器](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.h#L36) | [多卡注册](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L234) 管映射，[设备初始化和 QP 管理入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L104) 管单卡，[单卡导入](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L425) 取出匹配项。旧私有握手随服务退出 |
| [完成信号](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_completion.h#L26)、[信号初始化](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_completion.cpp#L39) | 现在按选中的后端追提交和完成。读 [AICPU 的 ThreadState](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.h#L83)、[Hcomm 逻辑设备](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.h#L340) 和 [原生 RDMA](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L424)。没有给旧完成对象起一个统一新名字 |
| [URMA 服务](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h#L33)、[每卡打开](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp#L32)、[设备对象](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h#L18)、[上下文保护](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/common/provider_device_context.h#L30) | [逐卡创建](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L110) 持有各卡上下文，[单卡 URMA](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1924) 管通道。卡的数量与每卡的执行机制可以分别阅读 |
| [URMA 私有消息](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.h#L18)、[编解码](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp#L28)、[Proxy 类型](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.h#L21) | [端点](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L308) 与 [Key](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L333) 经现有交换路径分发。[URMA](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L84) 通过 [公共接口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/hybm_transport_manager.h#L114) 报待完成数。不能据此承诺新旧格式混用 |
| [Host 服务](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.h#L19)、[导出](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.cpp#L53)、[独立子类](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/host/standalone_host_rdma_transport_manager.h#L19) | [HCOM 公共类](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.h#L115) 保留独立开关和存活查询，[建链](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L648) 区分监听与主动方。[Host 算子的保护对象](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.h#L110) 仍依赖具体 HCOM 类型 |

### 12.6 三处容易被主流程掩盖的改动

**第一处，哪个设备在执行。** [InitLocalDeviceInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/common/device_kernel_helper.h#L164) 可以额外返回用户设备号。[URMA 拓扑接口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.h#L55) 公开逻辑设备号，[GetLocalId](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.cpp#L604) 变为只读。[线程流入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/ts_engine/hybm_stream_manager.h#L25) 新增设备参数。要把“哪个 rank、哪张物理卡、当前线程取哪条流”分开。看同一个线程连续使用两张卡时，第二张卡能否误取第一张卡的资源。

**第二处，哪些能力已删除，哪些仍被用到。** [旧 Typical QP 和发送封装](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.h#L247) 随专属 RDMA 路径退出。[端口状态查询](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.cpp#L125) 仍按可选符号加载。[ReserveListenPort](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/device_qp_manager.h#L72) 用引用返回实际端口，便于双方构造一致的连接标识。URMA 另有 [单索引查询失败](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/hybm_urma_eid_query.cpp#L297) 的处理，查询一项失败可以继续看其他项，但仍要满足最终的配对条件。

```cpp
if (ret != 0) {
    BM_LOG_WARN("Skip failed URMA EID query, phyDeviceId=" << phyDeviceId << " logicalDeviceId="
                                                          << logicalDeviceId << " index=" << deviceIndex
                                                          << " ret=" << ret);
    continue;
}
```

**第三处，应答的生命周期。** [PendingLeave](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h#L394) 保存 peer 请求号、截止时间和应答动作。[ReplyWithMessage](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.h#L212) 改为静态方法。对照 [捕获 context 的回调](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2017)，可以看到应答在处理函数返回后仍有执行入口。

```cpp
struct PendingLeave {
    std::unordered_map<uint32_t, uint64_t> peers;
    std::chrono::steady_clock::time_point deadline;
    std::function<void()> reply;
};
```

### 12.7 测试也要从断言反查

看 [本机批量回退测试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/data_operator/hybm_compose_data_op_test.cpp#L1160)。三次调用的结果分别为有值的错误、有值的成功、空值。先遮住 EXPECT_EQ 的右侧，自己填普通 SHM 的调用次数。

```cpp
MOCKCPP_NS::mockAPI("TryLocalUrmaBatch", reinterpret_cast<TryBatch>(&HybmConnBasedSegment::TryLocalUrmaBatch))
    .expects(exactly(3))
    .will(returnValue(std::optional<ock::mf::Result>{BM_ERROR}))
    .then(returnValue(std::optional<ock::mf::Result>{BM_OK}))
    .then(returnValue(std::optional<ock::mf::Result>{}));
EXPECT_EQ(dataOp.BatchDataCopy(params, HYBM_LOCAL_DEVICE_TO_GLOBAL_HOST, batch), BM_ERROR);
EXPECT_EQ(hostShmDataOpMock->batchDataCopyCount, 0U);
EXPECT_EQ(dataOp.BatchDataCopy(params, HYBM_LOCAL_DEVICE_TO_GLOBAL_HOST, batch), BM_OK);
EXPECT_EQ(hostShmDataOpMock->batchDataCopyCount, 0U);
EXPECT_EQ(dataOp.BatchDataCopy(params, HYBM_LOCAL_DEVICE_TO_GLOBAL_HOST, batch), BM_OK);
EXPECT_EQ(hostShmDataOpMock->batchDataCopyCount, 1U);
```

答案依次为 0、0、1。前两次本机优化已接管，只有第三次可以继续普通 SHM。理解这条断言比只知道 TryLocalUrmaBatch 被测过更有用。

| 容易漏读的测试 | 请指出这条证据能证明到哪里 |
| --- | --- |
| [DCMI 桩](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/mock/dcmi_stub.cpp#L19)、[唯一互配](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5334) | 桩能制造部分失败、全失败和歧义。真实网卡枚举仍需机器验证 |
| [Host 传输桩](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/data_operator/hybm_data_op_host_rdma_test.cpp#L232)、[Provider 监听](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2202) | 前者把旧子类桩换到公共 HCOM。后者才检查监听方不主动拨号 |
| [地址分类](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L64)、[Entity 混合批次](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1320) | 前者给定段的判断，后者从实际输入检查分组。两者合起来更接近一次调用 |
| [入口清理](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entry_test.cpp#L164)、[AICPU](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L647)、[Hcomm](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager_test.cpp#L845) | 入口测试适配按卡保存的通知，另外两组继续验证设备或实例隔离 |
| [随机端口候选](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/utils/mf_net_test.cpp#L62)、[实际监听](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/device_qp_manager.h#L72) | 跳过排除项与候选耗尽返回零只验证选数。监听冲突后发布实际端口要看 QP 层测试 |

### 12.8 删除了三个测试文件，还能保证原场景吗

不能从新用例数量推出这个结论。三份旧文件共有 31 个测试定义，范围如下。这里以旧测试的意图为起点，区分已经消失的对象和仍应保留的行为。

| 旧测试 | 真正值得带到新路径的问题 | 当前能定位的部分证据 |
| --- | --- | --- |
| [Provider RDMA，9 个](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp#L217) | 重入后能否用新描述，越界是否会在提交前被挡住，一条链路失败是否只影响该链路 | [无内存也撤 QP](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L506)、[截断描述拒绝](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2201)。不能证明完整重入和所有越界都无投递 |
| [专属完成机制，14 个](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L265) | 原信号对象已经删除。后端等待失败时是否仍可能误报完成，释放失败时谁持有资源 | [第二卡失败同步首卡](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2116)、[无流时释放 QP](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1124)。不能覆盖所有 wait、notify 销毁失败组合 |
| [Provider URMA，8 个](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L244) | 旧私有控制握手不再使用。相同 rank 连续重入、旧消息迟到、故障后重新准备仍有意义 | [端口一致性](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5360)、[旧描述保留](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L883)。两条模块测试不足以证明双机连续重入 |

[核查表](./standalone-fusion-coverage.md)按原用例列出了具体位置。这里说的是在 PR 差异和相关代码里找到的证据。没有找到一一对应的断言也不能据此判定实现错误。

**还要查保留下来的测试文件。** 只看整文件删除会漏掉 34 个旧全名。把变更测试里的 TEST、TEST_F、TEST_P 按“套件名 + 用例名”比较，旧侧独有 65 个全名，新侧独有 49 个。旧侧 65 个包括上述 31 个和保留文件中的 34 个。这里统计的是名字集合，不能拿两数相减断言少测了多少行为。

举三个具体例子。

- [旧 RDMA 测试里的随机端口选择](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1042) 在 [网络工具测试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/utils/mf_net_test.cpp#L62) 仍有对应断言，覆盖的只是普通候选选择。[旧 Provider 的 QP QoS 对齐](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1508) 则需要追新后端的实际参数，不能由选端口的测试证明。
- [旧无流错误路径](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1013) 曾暴露引用归还问题，[新用例](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1124) 直接检查释放 QP。名称变化在这里伴随期望变化。
- Host HCOM 有六个用例保留方法名、变更了所属测试套件。比如 [移除对端后保留本地注册](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2234) 仍然值得读，不能把它算作一项消失的能力。

### 12.9 如何判断还差哪一步验证

如果准备向评审演示，我会优先做以下三组实验。下面是验收观察点，未在本次文档核查中执行。

1. **零容量端和连续重入。** 两台机器各启一个多卡 Provider 和一个单卡 Proxy。让 1 向 2 写入可校验内容，2 连续两次退出并以相同 rank 加入，期间确认 1 到 0 的访问仍正常。每轮都在新池验证数据，并对照 GM 的 REMOVE 编号和新的 ADD 描述。
2. **映射边界和部分提交。** 分别使用纯 RDMA、显式 SHM，测试有效末字节与跨尾部访问。观察执行 rank、实际发出的请求和数据变化。另让多卡第二组提交失败，验证首组只同步一次，检查应用能否识别部分完成。
3. **融合回归。** 不配置独立角色，复查共用 HCOM、QP 监听端口、同 IP 不同 rank 标签、线程切卡和正常 Leave。重点看默认路径是否被意外加上独立等待或只监听行为。

### 12.10 给同事的收尾讲稿

> 我们把一个计算 rank 的两种能力拆开看。提供池需要内存和注册，发起访问需要端点和算子。Provider 把一份池注册到多张卡，Proxy 不贡献池也有自己的端点。大家用原有组管理交换实体和切片，准备时把多卡信息选成一对真正通信的卡。拷贝时先判断整段地址能否直接访问，再交给公共算子。退出时要分开观察成员状态、对端清理和设备完成。最后三件事各有各的证据。

**合上代码自测**

1. 为什么四张卡对应一份 200 GiB 池，写入时却需要关注四份设备信息？
2. Proxy 没有池，Provider 为什么还要准备它的端点？
3. 已经有路由、已经连通、某次拷贝一定成功，三者能互相推出吗？
4. 这次 PR 所有改动都能在讲义中定位，是否意味着旧的 31 个用例已经等价迁移？

<details>
<summary>展开参考答案</summary>

1. 容量属于同一份后备内存，每张卡注册后使用自己的设备视图和 Key。
2. Proxy 要发起访问，传输要认识对端。端点存在和是否贡献切片可以独立成立。
3. 路由说明交给哪张卡，链路说明相应协议状态，具体请求还要满足地址、方向、流和执行条件。
4. 文件和差异块核对证明能定位修改。等价验证需要逐项比对行为、断言和运行结果，已经移除的私有对象也应和仍然存在的行为分开评估。

</details>

---

[回到第一讲](#lesson-1)　·　[逐文件核查表与旧测试清单](./standalone-fusion-coverage.md)　·　[实施指南](./standalone-fusion-implementation-guide.md)
