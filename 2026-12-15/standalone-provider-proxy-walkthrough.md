# BM 独立部署 Provider / Proxy 逐文件走读

源码基线是源仓 [Ascend/memfabric_hybrid master · 49c2360e](https://gitcode.com/Ascend/memfabric_hybrid/commit/49c2360e2e5ed107b5d9673aad838a2c29a37da7)。同目录的 [重构分支走读](./refac-gate0-code-walkthrough.md) 对应草稿 PR 的单独提交。本文中的文件链接固定到源仓提交。

以 BM benchmark 单机单卡为例，**Provider（rank 0）** 创建并持有 DRAM 池，**Proxy（rank 1）** 绑定 NPU、注册业务缓冲区并发起拷贝。双机各选一张卡时，A 机为 rank 0/1，B 机为 rank 2/3。两边的 Proxy 各自访问对端 Provider。

| 术语 | 在这条链路中的含义 |
| --- | --- |
| GVA | BM 暴露给调用方的全局虚拟地址。benchmark 按 Provider rank 取池基址，再加上本 Proxy 的分片偏移。 |
| HVA / DVA | Host 或设备本地可访问的地址。GVA 在同机路径可转成本进程的 HVA，远端路径按协议使用远端地址和访问 key。 |
| Config Store / Group Manager | 收集角色和内存描述，协调导入、建链、Active 与退组。 |
| Provider 控制服务 | Device RDMA 与 Device URMA 在 Store 交换描述后使用的协议控制端点。Host RDMA 使用 HCOM 端点和池 key。 |

## 独立部署与融合部署流程对比

**先看谁持有池，再看谁发起拷贝。** 独立部署（`STANDALONE`）把两件事拆到不同进程，Provider 持有池，Proxy 用业务缓冲区读写池。融合部署（`IN_PROCESS`，默认）把两种职责放进同一个业务进程，每个进程既可以提供内存，也可以访问其他进程的池。融合指的是**每个进程内部的职责合并**，多张卡仍可以对应多个进程。两种模式的定义见 [smem_bm_def.h](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/include/host/smem_bm_def.h#L105)。

下面用同一个 BM benchmark 对比。假设单机 A2 选中卡 0 和卡 1，使用 `device_rdma`，只测 `D2rH` 和 `rH2D`。图中的 rank 数、配对方式和退出顺序是这个 benchmark 的安排。图中两列是两次独立运行。

~~~mermaid
flowchart TD
    A["同一台机器 · 两张 NPU · Device RDMA"] --> S0["独立部署 standalone"]
    A --> F0["融合部署 in_process"]
    S0 --> S1["3 个 rank<br/>0 供池，1 和 2 各绑定一张卡"]
    F0 --> F1["2 个 rank<br/>0 和 1 各绑定一张卡，各自供池"]
    S1 --> S2["create2：0 注册整池并启动服务<br/>1 和 2 打开 Proxy 传输"]
    F1 --> F2["create2：两端各建本地池<br/>各自打开传输和拷贝算子"]
    S2 --> S3["JOIN：1、2 分别连接 0<br/>跳过 1 与 2 之间的连接"]
    F2 --> F3["JOIN：0 和 1 互相导入描述<br/>建立两端所需连接"]
    S3 --> S4["ACTIVE 后写入<br/>1、2 分别写 0 号池的不同分片"]
    F3 --> F4["ACTIVE 后写入<br/>0 从本卡写到 1 号池"]
    S4 --> S5["读取：1、2 各自发起<br/>从 0 号池各自的分片读回本卡"]
    F4 --> F5["读取：改由 1 发起<br/>从 0 号池读到 1 的卡上"]
    S5 --> S6["两个 Proxy 先退出<br/>Provider 再离组并释放池"]
    F5 --> F6["两个业务 rank 同步后退出<br/>没有单独的供池进程要回收"]
~~~

### 同一笔数据从哪里来，到哪里去

设 `--block-size 64K --transfer-size 8M`，每批有 128 块，每个发起端搬 8 MiB。`P0` 和 `P1` 表示 rank 0、1 各自的 DRAM 池基址，`D0` 和 `D1` 表示卡 0、1 上的业务缓冲区。下表的箭头表示**数据流向**，发起调用的进程单独列出。

| 模式和阶段 | 谁调用 `copy_data_batch()` | 数据流向 |
| --- | --- | --- |
| 独立 · 写 `D2rH` | Proxy 1、Proxy 2 | 卡 0 的 `D0 → P0 + 0`，卡 1 的 `D1 → P0 + 8 MiB` |
| 独立 · 读 `rH2D` | 仍由 Proxy 1、Proxy 2 发起 | `P0 + 0 → D0`，`P0 + 8 MiB → D1` |
| 融合 · 写 `D2rH` | rank 0 | `D0 → P1`，目标池属于 rank 1 |
| 融合 · 读 `rH2D` | rank 1 | `P0 → D1`，本次读的是 rank 0 的池 |

**为什么融合部署读的不是上一行写入的池？** 两个方向是分开测的。写阶段由写入方回读校验。进入读阶段后，融合部署由目标方 rank 0 调用 `seed_own_slot()` 预填自己的池，再由 rank 1 发起读。独立部署则由每个 Proxy 在 `prepare_initiator()` 中预先写好自己的分片。两种预填都发生在计时前。对应源码见 [BM 测试数据准备](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/bm/pairwise.py#L65) 和 [公共测量流程](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/common/pairwise.py#L47)。

同样选两张卡时，图中独立部署每个方向有两个发起端，融合部署每个方向只有一个。**比较带宽时要同时看单个发起端的带宽和并发发起端数量**，仅凭总带宽无法判断哪种部署的单次拷贝更快。

### 按调用顺序找两种模式的分支

| 阶段与源码入口 | 独立部署 | 融合部署 |
| --- | --- | --- |
| 1. [BenchmarkRunner._spawn()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/common/runtime.py#L97) | 每机先启动一个 Provider，再为每张选中卡启动一个 Proxy。单卡也能测。 | 直接启动每卡一个业务进程。单机按前后两组配对，至少两张卡，奇数张时最后一张闲置。 |
| 2. [BmRank._create_pool()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/bm/rank.py#L113) | Provider 的本地 DRAM 非零。Proxy 的本地 DRAM、HBM 池容量都为零，仍传相同的 DRAM 上限来预留地址窗口。 | 每个 rank 都传本地 DRAM 容量。只有测试方向需要对端 HBM 时才分配 HBM 池。 |
| 3. [SmemBmResolveClusterRole()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm.cpp#L295) | 根据本地 DRAM 推导 HYBM 的 `PROVIDER` 或 `PROXY`，再校验容量和角色标志。 | HYBM 的 `clusterRole` 保持 `DEFAULT`。同一个进程既供池又执行拷贝。 |
| 4. [InitTransManager()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/entity/hybm_entity_default.cpp#L2047) 与 [InitDataOperator()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/entity/hybm_entity_default.cpp#L2117) | Provider 初始化协议服务，在预留内存时注册整池并启动服务，跳过普通拷贝算子。Proxy 设置 `isProxy=true`，打开专用传输并创建算子。 | 本例两端各自打开常规 Device RDMA 传输并创建算子。无需额外的 Provider 控制服务。 |
| 5. [SmemBmEntry::Join()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L282) 与 [ShouldLink()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L392) | 上报角色与实体，Provider 还上报池切片。GM 排除 Proxy–Proxy，激活时也不等待这类连接。 | 两端均有可导出的本地池，按角色、拓扑和协议层筛选需要的连接。测量时的配对关系由 benchmark 另行决定。 |
| 6. [is_initiator()、slot_offset()、peer_of()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/common/params.py#L140) | Proxy 选目标 Provider，分片偏移为本机 Proxy 序号乘以对齐后的最大单批负载。同一 Proxy 可发起读和写。 | 目标为另一组中相同序号的 rank，分片偏移为 0。第 0 组发起写，第 1 组发起读。 |
| 7. [run_rank()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/bm/pairwise.py#L161) 与 [_teardown_provider()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/bm/pairwise.py#L137) | 注销业务缓冲区并同步。各机确认 Proxy 已退出后，Provider 执行 `leave → destroy → uninitialize`，再互相确认清理结果。 | 业务 rank 注销缓冲区、同步、提交结果后退出。此 benchmark 让进程退出回收剩余原生资源，应用代码应按自身生命周期管理句柄。 |

**两种模式共用的入组流程。** `Join()` 发出请求后，[OnAddToWhitelist()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L862) 先导入实体和已有切片，[OnEstablishConnection()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L975) 再执行 `hybm_mmap()` 和 `hybm_transport_connect()`。GM 确认所需链路就绪后发出 `PROMOTE_TO_ACTIVE`。因此，只看到 JOIN 请求成功还不能开始业务拷贝。

**排查日志时要分清两个角色字段。** [DeriveRankRole()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry.h#L108) 只看本地 DRAM 和 HBM 是否全为零，因此本例的融合 rank 也会向 GM 报告 `PROVIDER`。要判断进程是否承担独立 Provider 的职责，看 [IsStandaloneProvider()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L477) 检查的 `deploymentMode` 和 `clusterRole`。只有这个判断成立，才会进入独立 Provider 主动拷贝的限制检查，本版本仅允许同步 Device URMA 的全局 Host 池间迁移。

### 换成双机或其他协议后，哪些地方会变

- **双机各一卡**。独立部署中 A 机是 Provider 0 和 Proxy 1，B 机是 Provider 2 和 Proxy 3。每个方向分两轮，先由 1 访问 2，再由 3 访问 0。融合部署中 A、B 各一个业务 rank，写由 0 发起，读由 1 发起。见 [PairwiseBenchmark.run()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/common/pairwise.py#L29)。
- **同机路径**。独立部署使用纯 `device_rdma` 时，同机仍走 RDMA。`device_urma` 和 `host_rdma` 可通过 `HOST_SHM` 映射同机池。融合部署不会因为选择这两个协议就自动附加这条独立部署规则。见 [SmemBmNeedsLocalShm()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm.cpp#L354)。
- **协议实现**。沿 [OpenTransport()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L146) 看 `isProxy`。以 Device URMA 为例，独立部署的 Proxy 通过 `UrmaProxyTransportManager` 进行 Provider 握手，融合部署直接选 `DeviceUrmaTransportManager`。Host RDMA 的对应分支见 [OpenHostTransport()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L95)。
- **可测方向**。本版本的独立部署 benchmark 只测 `D2rH` 和 `rH2D`。融合部署的设备协议可选 8 个读写方向，Host 协议限定为目标池在 DRAM 的 4 个方向。见 [_resolve_phases()](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/common/params.py#L303)。

## 总流程图

下图和后面的时序图聚焦独立部署。

~~~mermaid
flowchart TD
    CLI["mfcli benchmark bm --deployment-mode standalone"] --> RUN["BenchmarkRunner._spawn"]
    RUN --> P["Provider：本地 DRAM 大于 0"]
    RUN --> X["Proxy：本地 DRAM 与 HBM 池容量为 0"]
    P --> POOL["建 DRAM 池、注册内存、发布服务端点"]
    X --> PROXY["预留 GVA 窗口、打开 Proxy transport"]
    POOL --> JOIN["双方 JOIN：上报角色、entity 与 slice 描述"]
    PROXY --> JOIN
    JOIN --> ADD["Group Manager 选择连接对，排除 Proxy–Proxy"]
    ADD --> IMP["导入 entity 与 Provider 池描述"]
    IMP --> CHOICE{"这个 Provider 走同机 SHM？"}
    CHOICE -->|是| SHM["Proxy 打开共享池，映射并登记 GVA 到 HVA"]
    CHOICE -->|否| NET["ESTABLISH：Device RDMA / Device URMA 握手，或 Host RDMA 建 HCOM 通道"]
    SHM --> READY["链路满足条件，Group Manager 通知 ACTIVE"]
    NET --> READY
    READY --> COPY["Proxy 用池 GVA + 分片偏移提交批量读写"]
    COPY --> DONE["校验结果，Proxy 退出后 Provider 清理池"]
~~~

## Join、传输与退出时序

~~~mermaid
sequenceDiagram
    participant X as Proxy
    participant G as Config Store / Group Manager
    participant P as Provider
    P->>P: 分配 DRAM 池，注册内存，启动协议服务
    X->>X: 预留地址窗口，打开 Proxy transport
    P->>G: JOIN，包含角色、服务地址和池描述
    X->>G: JOIN，包含角色和 entity 描述
    G->>X: ADD_TO_WHITELIST，导入 Provider entity 与池
    G->>P: ADD_TO_WHITELIST，导入本轮对端描述
    opt 同机 SHM 路径
        X->>X: 导入时打开并映射 Provider 池
    end
    X-->>G: ADD ACK
    P-->>G: ADD ACK
    G->>X: ESTABLISH_CONNECTION
    G->>P: ESTABLISH_CONNECTION
    alt 同机 SHM，按已导入的池建立本地路径
        X->>X: mmap 阶段确认本地映射
    else Device RDMA 或 Device URMA
        X->>P: 协议控制连接，交换端点和内存信息
        P-->>X: 握手完成，数据通道可用
    else Host RDMA
        X->>P: 使用已导入的 endpoint 和 MR 建 HCOM 通道
    end
    X-->>G: ESTABLISH ACK
    P-->>G: ESTABLISH ACK
    G-->>X: PROMOTE_TO_ACTIVE
    G-->>P: PROMOTE_TO_ACTIVE
    X->>P: D2rH 写池 / rH2D 读池
    Note over X,P: 同机访问命中本地映射，网络路径直接传输
    X->>X: 校验、注销测试缓冲区并退出
    P->>G: benchmark 等各端 Proxy 退出后，Provider 离组
    P->>P: 销毁服务，释放 DRAM 池
~~~

同机路径判定发生在池导入时，建链阶段还会进入 mmap 检查。纯 `device_rdma` 即使同机也走设备 RDMA。带 `HOST_SHM` 的 `device_urma` 或 `host_rdma` 可映射同机池，跨机时走对应的网络协议。

每节先给出文件职责和主链路树，树中箭头指向下游操作。展开文件下方的 **逐函数说明**，可按源码顺序查到每个具名函数、方法、构造与析构、运算符及测试用例。行号对应上方固定版本的源码。清单包含同文件中其他模式的辅助函数，实际执行顺序请看主链路树。头文件和实现文件分别列出，重载按行号区分。Python 属性标为「属性」，测试用例写明验证目标。未单列函数内部的匿名回调或编译器隐式生成的方法。

例如，追踪一次入组可以依次找 `BigMemory::Join`、`smem_bm_join`、`SmemBmEntry::Join` 和 `TcpConfigStore::Join`。TCP 层收到 JOIN 响应后，BM 实例还要等到 `PROMOTE_TO_ACTIVE` 才会向业务返回成功。


## 文件索引

- [独立部署与融合部署流程对比](#独立部署与融合部署流程对比)
- [1. Benchmark 入口与进程生命周期](#1-benchmark-入口与进程生命周期)
- [2. SMEM 接口、角色与 BM 实例](#2-smem-接口、角色与-bm-实例)
- [3. Config Store 与 Group Manager](#3-config-store-与-group-manager)
  - [先分清三个 TCP 端口](#先分清三个-tcp-端口)
  - [跟着一条有向边读完 Join](#跟着一条有向边读完-join)
- [4. HYBM Entity、共享池与地址映射](#4-hybm-entity、共享池与地址映射)
- [5. 公共传输层](#5-公共传输层)
- [6. Device RDMA](#6-device-rdma)
  - [逐轮对照两端的握手](#逐轮对照两端的握手)
  - [手算第二个数据块的地址](#手算第二个数据块的地址)
  - [一批写入什么时候完成](#一批写入什么时候完成)
  - [按最后成功的一步定位问题](#按最后成功的一步定位问题)
  - [最后一个 Proxy 退出后谁释放池](#最后一个-proxy-退出后谁释放池)
- [7. Device URMA](#7-device-urma)
- [8. Host RDMA](#8-host-rdma)
- [9. 一笔业务拷贝如何分流](#9-一笔业务拷贝如何分流)
- [10. 和源码配套看的 UT](#10-和源码配套看的-ut)

## 1. Benchmark 入口与进程生命周期

### `README.md`

用户入口说明。单机访问本机池，双机各自启动 Provider 和 Proxy，Proxy 访问对端池。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/README.md#L54)

~~~text
BM standalone 模式
├─ 单机单卡样例
├─ 双机同卡数样例
└─ 方向 D2rH / rH2D
~~~

本文件是运行说明，没有函数定义。可从下一节的 `_register_benchmark_command()` 找到参数入口。

### `cli.py`

读取部署模式、协议、设备与数据量参数，把 BM 子命令交给 benchmark。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/cli.py#L190)

~~~text
_register_benchmark_command()
├─ _add_benchmark_transport_args()   --deployment-mode、--protocol、--direction 等
└─ _add_benchmark_workload_args()    块大小、传输量和轮次
_run_benchmark() → benchmark.run() → BenchmarkRunner
~~~

<details>
<summary>逐函数说明（20 项，按源码行号）</summary>

~~~text
模块函数
├─ L45   _show_version()  —  显示安装包版本
├─ L55   _install_acc_offload()  —  安装 ACC offload 相关组件
├─ L73   _install_hybm_extend()  —  安装 HYBM 扩展
├─ L86   _manage_kernel()  —  按子命令管理内核组件
├─ L126  _scan_memory()  —  执行内存扫描
├─ L131  _collect_logs()  —  收集诊断日志
├─ L150  _register_version_command()  —  绑定版本查询入口
├─ L155  _register_kernel_command()  —  注册内核管理选项
├─ L177  _register_mem_command()  —  注册内存命令
├─ L185  _register_logs_command()  —  注册日志收集参数
├─ L190  _run_benchmark()  —  将解析结果转交 benchmark.run，由后端选择执行器
├─ L196  _run_trace()  —  读取 ptracer 转储并输出报告
├─ L202  _register_trace_command()  —  注册 trace 参数
├─ L219  _register_benchmark_command()  —  建立 benchmark 子解析器并绑定执行入口
├─ L238  _add_benchmark_transport_args()  —  添加方向、部署模式、通信协议和设备选项
├─ L286  _add_benchmark_workload_args()  —  设置块大小、批量、传输量与测量轮次
├─ L327  _parser()  —  组装 mfcli 各级解析器
├─ L339  _parse_args()  —  解析命令行并处理参数冲突
├─ L361  _resolve_benchmark_selectors()  —  确定 benchmark 选择的后端和测试项
└─ L381  main()  —  调用所选命令并处理退出状态
~~~

</details>

### `params.py`

计算进程拓扑、目标池 rank 和每卡池内偏移。每台机器的首个 rank 是 Provider。单机单卡的目标是 rank 0，双机各一卡时 rank 1 访问 rank 2，rank 3 访问 rank 0。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/common/params.py#L91)

~~~text
BenchmarkParams
├─ is_provider() / provider_ranks   本机首 rank 与全局 Provider 集合
├─ local_device_index()             本 rank 对应的逻辑卡
├─ peer_of()                        本机或对端 Provider rank
├─ slot_offset() / slot_stride      池内分片偏移与步长
└─ dram_size / is_initiator()        池容量与发起端
_resolve_phases()                    解析 D2rH、rH2D
~~~

<details>
<summary>逐函数说明（39 项，按源码行号）</summary>

~~~text
模块函数
└─ L32   _align_up()  —  把字节数向上对齐到指定粒度

Phase
├─ L45   initiator_group〔属性〕  —  写由第 0 组发起，读由第 1 组发起
└─ L50   name〔属性〕  —  组合读写方向和内存类型，如 D2rH

BenchmarkParams
├─ L88   is_standalone〔属性〕  —  判断是否采用独立部署
├─ L92   proxy_count〔属性〕  —  返回本机 Proxy 数量
├─ L96   provider_ranks〔属性〕  —  按每机 rank 数枚举各机首 rank
├─ L100  slot_stride〔属性〕  —  把最大负载按 4 KiB 对齐作为分片步长
├─ L104  dram_size〔属性〕  —  按分片总量向上取整到 GiB，最少 4 GiB
├─ L109  pair_count〔属性〕  —  计算参与测试的配对数
├─ L113  group_size〔属性〕  —  取全局 rank 数的一半
├─ L117  payload_size〔属性〕  —  取各块大小对应的最大批次字节数
├─ L120  group_of()  —  根据 rank 确定所在组
├─ L123  is_provider()  —  判断是否为独立部署中的本机首 rank
├─ L126  proxy_index()  —  跳过 Provider，计算 Proxy 在本机的序号
├─ L131  _local_device_slot()  —  把 rank 换成本机设备数组下标
├─ L134  local_device_index()  —  取得运行时可见的逻辑卡号
├─ L137  local_device_id()  —  取得报告使用的物理卡号
├─ L140  is_initiator()  —  判断该阶段是否由本 rank 发起，排除 Provider
├─ L149  slot_offset()  —  用 Proxy 序号乘步长得到池内偏移
├─ L152  peer_of()  —  单机选本地池，双机选对端池，Provider 无目标
├─ L159  batch_for()  —  使用显式批量或按总传输量折算块数
└─ L164  signature()  —  剔除机器特有字段，生成跨端核对参数

模块函数
├─ L173  parse_size()  —  把带 K/M/G 的大小换算成字节
├─ L180  parse_block_sizes()  —  展开列表或倍增区间，去重排序并限制块大小
├─ L200  parse_device_indices()  —  解析卡号列表与区间并检查可见范围
├─ L227  parse_directions()  —  解析用户请求的拷贝方向
├─ L248  resolve_group()  —  推断单机或双机执行组
├─ L262  _resolve_ipv4()  —  把主机名解析为 IPv4 地址
├─ L269  _is_local_address()  —  判断地址是否属于本机
├─ L283  _parse_endpoint()  —  拆出连接端点的主机与端口
├─ L292  _local_rank_count()  —  独立部署为选中卡数加一个 Provider，普通模式按分组计算
├─ L303  _resolve_phases()  —  按协议和部署模式筛选合法读写阶段
├─ L315  _resolve_transfer_size()  —  确定每批传输的目标字节数
├─ L328  build_params()  —  把命令行和可见设备合成不可变测试参数
├─ L383  _hbm_size()  —  计算本地 HBM 需求
├─ L390  _validate_standalone_dram()  —  检查 world_size 乘单池容量是否超过 128 TiB
├─ L397  _validate_standalone_host_nic()  —  检查独立部署所需的 Host 网卡参数
├─ L421  _validate_host_shm()  —  校验共享内存路径的适用条件
└─ L430  _validate()  —  统一检查规模、传输量和各协议限制
~~~

</details>

### `runtime.py`

管理子进程。Provider 在设定所选可见设备后启动，随后逐卡启动 Proxy。父进程跟踪 Proxy 退出并通知 Provider。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/common/runtime.py#L97)

~~~text
BenchmarkRunner
├─ _spawn()
│  ├─ Provider worker + proxies_exited 事件
│  └─ 每张选中卡一个 Proxy worker
└─ _step_standalone_teardown()       本机 Proxy 全部正常退出后通知 Provider
~~~

<details>
<summary>逐函数说明（13 项，按源码行号）</summary>

~~~text
模块函数
└─ L34   _scoped_env()  —  临时设置环境变量，退出时恢复

BenchmarkRunner
├─ L49   __init__()  —  保存本轮测试配置
├─ L60   run()  —  启动工作进程，收集结果并回收进程
├─ L97   _spawn()  —  先拉起 Provider，再为选中设备启动 Proxy
├─ L122  _collect()  —  从工作进程汇总结果与错误
├─ L135  _wait_for_workers()  —  监控子进程退出和同步进度
├─ L157  _has_worker_failure()  —  检查是否有工作进程异常退出
├─ L160  _step_standalone_teardown()  —  本机 Proxy 全部正常退出后通知 Provider，并检查清理超时
├─ L174  _check_results()  —  核对收到的结果并报告缺失或失败
├─ L194  _expected_results()  —  算出本次应收到的结果
├─ L206  _reap_processes()  —  结束并回收剩余子进程
└─ L225  _drain()  —  排空进程间队列

模块函数
└─ L248  _store_reachable()  —  探测 Store 地址能否连接
~~~

</details>

### `sync.py`

管理 benchmark 自己的同步和失败传播。跨机时 benchmark 还使用 Store 端口加一的同步端口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/common/sync.py#L26)

~~~text
BenchmarkSync
├─ agree() / _agree_group()         检查测试参数一致
├─ barrier()                        对齐工作阶段
└─ wait_event() / wait_keys()        等待本地事件与跨机信号
~~~

<details>
<summary>逐函数说明（15 项，按源码行号）</summary>

~~~text
BenchmarkSync
├─ L29   __init__()  —  创建当前 rank 的同步通道并保存超时时间
├─ L52   barrier()  —  等齐当前阶段的参与者
├─ L60   agree()  —  核对各端的 benchmark 配置
├─ L76   _agree_group()  —  比较本组与对端组的配置签名，列出差异
├─ L91   set()  —  写入同步键值
├─ L94   get()  —  读取指定同步键
├─ L97   wait_keys()  —  等待一组键全部出现
├─ L100  wait_event()  —  在截止时间内等本地事件
├─ L104  publish()  —  按 rank 发布 JSON 测量结果
├─ L107  exchange()  —  先发布本端元数据，过屏障后取对端数据
├─ L112  gather()  —  按 rank 合并所有结果行
├─ L115  fail()  —  向其他进程发布失败信息
├─ L121  finish_failure()  —  上报异常退出，rank 0 限时等各端确认
├─ L137  _check_wait()  —  检查是否有同伴失败或等待超时
└─ L143  _wait()  —  反复检查等待条件并响应失败
~~~

</details>

### `rank.py`

将进程角色转为 BM 参数。Provider 设置非零本地 DRAM，Proxy 把本地池容量置零。业务 buffer 由 Proxy 单独分配。Device RDMA 的测试 buffer 在 Join 前准备并注册。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/bm/rank.py#L51)

~~~text
BmRank
├─ initialize()
│  ├─ _initialize_bm()              固定 rank，rank 0 启动 Store
│  ├─ _create_pool() → bm.create2()  传 STANDALONE 和本地池容量
│  ├─ buffer()                      分配并注册测试 buffer
│  └─ handle.join()                  等待入组
├─ slot() → handle.peer_rank_ptr()   取得 Provider GVA + offset
└─ cleanup_provider()              leave、destroy、uninitialize
~~~

<details>
<summary>逐函数说明（8 项，按源码行号）</summary>

~~~text
BmRank
├─ L42   __init__()  —  保存 rank、配置和缓冲区状态
├─ L51   initialize()  —  初始化 BM 并建池入组，按协议准备业务内存
├─ L66   slot()  —  在指定 rank 池基址上叠加分片偏移
├─ L73   buffer()  —  按内存类型分配、注册并复用测试缓冲区
├─ L98   unregister_buffers()  —  注销已登记的业务缓冲区
├─ L102  _initialize_bm()  —  配置固定 rank 和 Store 启动参数
├─ L113  _create_pool()  —  调用 create2 并传入角色对应的本地容量
└─ L133  cleanup_provider()  —  让 Provider 离组、销毁句柄并反初始化
~~~

</details>

### `pairwise.py`

构造测量请求、读取结果并清理。D2rH 把 Proxy HBM 写到 Provider DRAM，rH2D 反向读取。写入使用回读校验。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/bm/pairwise.py#L65)

~~~text
run_rank()
├─ → BmRank.initialize()
├─ → PairwiseBenchmark.run()
│  ├─ _Case.prepare_initiator()    组装源、目的、大小与拷贝方向
│  ├─ _Case.copy_batches()        → handle.copy_data_batch()
│  └─ _Case.verify()              写方向回读，读方向直接比对
└─ _teardown_provider()            等各端 Proxy 退出，再关闭 Provider 池
~~~

<details>
<summary>逐函数说明（12 项，按源码行号）</summary>

~~~text
_Case
├─ L43   __init__()  —  记录方向、块大小、批量和通信双方
├─ L51   expected〔属性〕  —  按源 rank 惰性生成校验数据
├─ L62   local〔属性〕  —  截取本轮实际使用的本地缓冲区
├─ L65   prepare_initiator()  —  生成批次地址和长度，读测试先写入已知数据
├─ L86   seed_own_slot()  —  由读测试的目标端预填自己的槽位
├─ L95   copy_batches()  —  按指定轮数重复提交批量拷贝
├─ L102  connect()  —  保留统一接口，BM 已在初始化阶段入组
├─ L105  warmup()  —  预热后覆盖目标数据，避免旧结果误过校验
├─ L118  verify()  —  写后回读或直接检查读结果，统计错误字节
└─ L128  _fill_local()  —  写入张量或固定值并同步 NPU

模块函数
├─ L137  _teardown_provider()  —  等各机 Proxy 退出后清理本端池并发布结果
└─ L161  run_rank()  —  按进程角色组织初始化、测量、结果上报和收尾
~~~

</details>

## 2. SMEM 接口、角色与 BM 实例

### `pymf_hybrid.cpp`

Python 到 C 的绑定。创建时把 local/max 容量、flags 与部署模式放进 C options。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/python_wrapper/memfabric_hybrid/pymf_hybrid.cpp#L247)

~~~text
BigMemory
├─ Create2() → smem_bm_create2()
├─ Join() → smem_bm_join()
└─ CopyDataBatch() → smem_bm_copy_batch()
Python 绑定
├─ BmDeploymentMode.STANDALONE
└─ create2 / join / copy_data_batch
~~~

<details>
<summary>逐函数说明（53 项，按源码行号）</summary>

~~~text
ShareMemory
├─ L39   ShareMemory()  —  保存 SHM 句柄和全局地址
├─ L40   ~ShareMemory()  —  析构时销毁尚未释放的 SHM 句柄
├─ L48   SetExternContext()  —  把外部上下文交给 SHM
├─ L53   LocalRank()  —  取得当前 SHM rank
├─ L58   RankSize()  —  查询 SHM 组规模
├─ L63   Barrier()  —  等待 SHM 组成员到齐
├─ L68   Destroy()  —  显式销毁底层句柄
├─ L75   AllGather()  —  收集各 rank 的数据
├─ L80   Address()  —  返回共享内存基址
├─ L85   Initialize()  —  初始化 SHM 运行环境
├─ L91   UnInitialize()  —  释放 SHM 运行环境
├─ L96   Create()  —  创建共享内存对象并封装给 Python
├─ L108  QuerySupportDataOp()  —  查询可用的数据操作类型
└─ L113  TopologyCanReach()  —  判断目标拓扑是否可达

BigMemory
├─ L125  BigMemory()  —  把原生 BM 句柄包装成 Python 对象
├─ L126  ~BigMemory()  —  析构时释放仍持有的 BM 句柄
├─ L134  Join()  —  将当前句柄和标志传给 smem_bm_join
├─ L139  Leave()  —  退出当前内存组
├─ L144  LocalMemSize()  —  查询指定类型的本地容量
├─ L149  GetPtrByRank()  —  按 rank 和内存类型取池基址
├─ L159  GvaToVa()  —  把全局地址转为本地可访问地址
├─ L169  Destroy()  —  显式销毁底层句柄
├─ L175  CopyData()  —  把单笔地址、长度和方向传给 BM
├─ L186  CopyDataBatch()  —  把 Python 地址和大小列表转交批量接口
├─ L214  Initialize()  —  初始化 BM 的 Store 和设备环境
├─ L221  UnInitialize()  —  释放 BM 运行环境
├─ L226  GetRankId()  —  读取当前 rank 编号
├─ L231  GetRankIdByGva()  —  根据全局地址反查所属 rank
├─ L237  Create()  —  按传统参数创建 BM 池
├─ L248  Create2()  —  按扩展选项创建 BM 池，支持独立部署
├─ L289  ExtendLocalMem()  —  扩展本 rank 已提供的内存
├─ L294  RegisterMem()  —  把已有业务内存注册到 BM
├─ L299  UnRegisterMem()  —  撤销业务内存注册
└─ L304  Wait()  —  等待异步拷贝完成

文件级函数
├─ L323  cpp_logger_adapter()  —  转发原生日志给 Python 日志回调
├─ L340  py_decrypt_handler_wrapper()  —  把 Python 解密结果交还原生 TLS 层
├─ L371  smem_set_conf_store_tls_key()  —  配置 Store 的 TLS 密钥和解密回调
├─ L383  smem_set_conf_store_tls_adapt()  —  适配 Python 传入的 Store TLS 配置
├─ L388  DefineSmemFunctions()  —  导出 SMEM 公共函数
├─ L479  DefineShmConfig()  —  绑定 SHM 配置字段
├─ L499  DefineBmEnums()  —  导出 BM 枚举值
├─ L525  DefineBmConfig()  —  绑定 BM 配置和创建选项
├─ L560  DefineShmClass()  —  导出 SHM 类及其成员
├─ L647  DefineBmDataOpEnum()  —  暴露 BM 数据操作类型
├─ L659  DefineBmLifecycleMethods()  —  绑定模块初始化和退出函数
├─ L695  DefineBmCreateMethods()  —  绑定 create 和 create2 两套入口
├─ L737  DefineBmModuleMethods()  —  组合 BM 模块级接口
├─ L743  DefineBmClassLifecycle()  —  绑定句柄入组、离组和销毁方法
├─ L764  DefineBmClassQueryOps()  —  绑定地址、容量和 rank 查询
├─ L800  DefineBmClassDataOps()  —  绑定拷贝、注册与等待接口
├─ L827  DefineBmClassMethods()  —  汇总 BM 实例方法
├─ L835  DefineBmClass()  —  建立 Python BM 类型及其绑定
└─ L843  PYBIND11_MODULE  —  初始化扩展模块并注册子模块和类型
~~~

</details>

### `smem_bm_def.h`

定义 BM 部署模式、角色标志和创建参数。本地容量决定本 rank 贡献的物理内存，最大容量参与地址窗口规划。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/include/host/smem_bm_def.h#L105)

~~~text
smem_bm_deployment_mode
└─ SMEM_BM_DEPLOYMENT_MODE_STANDALONE
smem_bm_create_option_t
├─ deploymentMode / dataOpType
├─ localDRAMSize / maxDramSize
├─ localHBMSize / maxHbmSize
└─ flags（SMEM_BM_FLAG_PROVIDER / SMEM_BM_FLAG_PROXY）
~~~

本头文件只定义类型、枚举和常量。创建接口的声明见下一节 `smem_bm.h`。

### `smem_bm.h`

公共 C API。业务把 handle 用于加入共享池、查询对端池地址与提交拷贝。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/include/host/smem_bm.h#L154)

~~~text
BM API
├─ smem_bm_init() → smem_bm_create2()
├─ smem_bm_join()
├─ smem_bm_ptr_by_mem_type() / smem_bm_copy_batch()
└─ smem_bm_leave() / smem_bm_destroy()
~~~

<details>
<summary>逐函数说明（24 项，按源码行号）</summary>

~~~text
文件级函数
├─ L28   smem_bm_config_init()  —  填充 BM 默认配置
├─ L46   smem_bm_init()  —  用 Store 地址、规模和设备初始化 BM
├─ L53   smem_bm_uninit()  —  释放 BM 全局运行资源
├─ L60   smem_bm_get_rank_id()  —  返回初始化时确定的本端 rank
├─ L75   smem_bm_get_bindable_leader_address()  —  获取当前 Leader 公布的可绑定地址
├─ L94   smem_bm_get_bindable_leader_address_by_store_url()  —  按指定 Store URL 查询 Leader 地址
├─ L103  smem_bm_release_leader_address_store()  —  释放查询 Leader 所用的 Store
├─ L125  smem_bm_register_leader_change_callback()  —  订阅 Leader 变更通知
├─ L141  smem_bm_create()  —  通过传统参数创建 BM 实例
├─ L154  smem_bm_create2()  —  按创建选项建池，支持设置部署模式
├─ L161  smem_bm_destroy()  —  销毁 BM 实例并释放资源
├─ L171  smem_bm_join()  —  上报实例描述并等待组内就绪
├─ L180  smem_bm_leave()  —  通知组管理器本 rank 退出
├─ L189  smem_bm_extend_local_mem()  —  增加本 rank 内存并传播新切片
├─ L198  smem_bm_get_local_mem_size_by_mem_type()  —  取指定内存类型的本地实际容量
├─ L208  smem_bm_ptr_by_mem_type()  —  取指定 rank 对应类型的池基址
├─ L220  smem_bm_gva_to_va()  —  把 GVA 转换为相应本地地址
├─ L238  smem_bm_copy()  —  提交一笔指定方向的拷贝
├─ L253  smem_bm_copy_batch()  —  一次提交多组源、目的和长度
├─ L260  smem_bm_wait()  —  等待此前提交的异步操作
├─ L269  smem_bm_register_user_mem()  —  注册调用方已有的业务内存
├─ L277  smem_bm_unregister_user_mem()  —  按地址注销业务内存
├─ L286  smem_bm_get_rank_id_by_gva()  —  从 GVA 推导所属 rank
└─ L298  smem_bm_update_store_url()  —  更新 BM 使用的 Store 地址
~~~

</details>

### `smem_bm.cpp`

执行入口校验与角色推导。独立部署中有本地 DRAM 的 rank 成为 Provider，零本地 DRAM 和 HBM 的 rank 成为 Proxy。纯 Device RDMA 保留同机 RDMA。Device URMA 与 Host RDMA 会带上 HOST_SHM。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm.cpp#L295)

~~~text
smem_bm_create2()
└─ smem_bm_create2_inner()
   ├─ SmemBmCreateOptionCheck()
   ├─ SmemBmValidateDataOp() → SmemBmNeedsLocalShm()
   ├─ SmemBmCreateEntry()
   ├─ SmemBmBuildHybmOptions()
   │  ├─ SmemBmFillHybmBaseOptions()
   │  │  ├─ SmemBmResolveClusterRole()
   │  │  └─ SmemBmFillNodeIdentity() 根据 Store 路由取得本机 IP
   │  └─ SmemBmFillHybmTransportOptions()
   └─ → SmemBmEntry::Initialize()
~~~

<details>
<summary>逐函数说明（38 项，按源码行号）</summary>

~~~text
文件级函数
├─ L37   smem_bm_config_init()  —  填充 BM 默认配置
├─ L57   SmemBmConfigCheck()  —  校验 BM 初始化配置
├─ L80   smem_bm_init()  —  用 Store 地址、规模和设备初始化 BM
├─ L127  smem_bm_uninit()  —  释放 BM 全局运行资源
├─ L146  smem_bm_get_rank_id()  —  返回初始化时确定的本端 rank
├─ L151  smem_bm_update_store_url()  —  更新 BM 使用的 Store 地址
├─ L164  smem_bm_get_bindable_leader_address()  —  获取当前 Leader 公布的可绑定地址
├─ L187  smem_bm_get_bindable_leader_address_by_store_url()  —  按指定 Store URL 查询 Leader 地址
├─ L225  smem_bm_release_leader_address_store()  —  释放查询 Leader 所用的 Store
├─ L231  smem_bm_register_leader_change_callback()  —  订阅 Leader 变更通知
├─ L241  SmemBmDataOpCheck()  —  检查数据操作类型组合
├─ L249  smem_bm_create()  —  通过传统参数创建 BM 实例
├─ L265  SmemBmCreateOptionCheck()  —  校验创建选项和容量上限
├─ L279  SmemBmFillDramFdInOptions()  —  向创建选项填入 DRAM 文件描述符
├─ L290  SmemBmRoleMemoryValid()  —  要求 Proxy 的本地 DRAM 和 HBM 容量都为零
├─ L295  SmemBmResolveClusterRole()  —  独立部署按本地 DRAM 是否非零判定角色，再核对标志
├─ L322  SmemBmFillNodeIdentity()  —  生成用于识别同机节点的标识
├─ L354  SmemBmNeedsLocalShm()  —  判断是否需要附加本地 SHM 通路
├─ L362  SmemBmValidateDataOp()  —  验证当前模式可用的传输能力
├─ L400  SmemBmFillHybmBaseOptions()  —  填入 HYBM 的 rank、内存和地址选项
├─ L439  SmemBmFillHybmTransportOptions()  —  设置传输协议、网卡与连接参数
├─ L482  SmemBmBuildHybmOptions()  —  合并基础和传输配置供 HYBM 建实例
├─ L493  SmemBmCreateEntry()  —  创建并初始化受管理的 BM 实例
├─ L503  smem_bm_create2_inner()  —  串联 create2 的参数校验、选项转换与实例创建
├─ L547  smem_bm_create2()  —  按创建选项建池，支持设置部署模式
├─ L558  smem_bm_destroy()  —  销毁 BM 实例并释放资源
├─ L575  smem_bm_join()  —  上报实例描述并等待组内就绪
├─ L589  smem_bm_leave()  —  通知组管理器本 rank 退出
├─ L604  smem_bm_extend_local_mem()  —  增加本 rank 内存并传播新切片
├─ L620  smem_bm_get_local_mem_size_by_mem_type()  —  取指定内存类型的本地实际容量
├─ L641  smem_bm_ptr_by_mem_type()  —  取指定 rank 对应类型的池基址
├─ L672  smem_bm_gva_to_va()  —  把 GVA 转换为相应本地地址
├─ L694  smem_bm_copy()  —  提交一笔指定方向的拷贝
├─ L711  smem_bm_copy_batch()  —  一次提交多组源、目的和长度
├─ L763  smem_bm_wait()  —  等待此前提交的异步操作
├─ L778  smem_bm_get_rank_id_by_gva()  —  从 GVA 推导所属 rank
├─ L793  smem_bm_register_user_mem()  —  注册调用方已有的业务内存
└─ L809  smem_bm_unregister_user_mem()  —  按地址注销业务内存
~~~

</details>

### `smem_bm_entry_manager.h`

声明进程级 BM 管理器。将 rank、设备、Store 等初始化状态与按 BM ID 管理的实例关联。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry_manager.h#L26)

~~~text
SmemBmEntryManager
├─ Instance() / Initialize()
├─ CreateEntryById() / GetEntryByPtr() / RemoveEntryByPtr()
└─ GetRankId() / GetWorldSize() / GetDeviceId()
~~~

<details>
<summary>逐函数说明（29 项，按源码行号）</summary>

~~~text
SmemBmEntryManager
├─ L28   Instance()  —  获取进程内的 BM 实例管理器
├─ L30   SmemBmEntryManager()  —  构造 BM 实例管理器
├─ L31   ~SmemBmEntryManager()  —  析构管理器并收尾
├─ L33   SmemBmEntryManager()  —  禁止复制构造，避免重复持有同一对象的资源
├─ L34   SmemBmEntryManager()  —  禁止移动构造，避免重复持有同一对象的资源
├─ L35   operator=()  —  禁止复制赋值，避免重复持有同一对象的资源
├─ L36   operator=()  —  禁止移动赋值，避免重复持有同一对象的资源
├─ L38   Initialize()  —  初始化配置、Store 和本端 rank
├─ L41   CreateEntryById()  —  按 ID 创建并登记 BM 实例
├─ L42   GetEntryByPtr()  —  按外部句柄查找受管实例
├─ L43   GetEntryById()  —  按 ID 查询现有实例
├─ L44   RemoveEntryByPtr()  —  从管理表移除句柄对应实例
├─ L46   Destroy()  —  清理受管实例和全局通信资源
├─ L56   UpdateStoreUrl()  —  更新当前配置存储端点
├─ L58   GetBindableLeaderAddress()  —  查询当前可绑定的 Leader 地址
├─ L72   ReadBindableLeaderAddress()  —  从 Store 读取 Leader 公布的地址
├─ L102  RegisterLeaderChangeCallback()  —  登记 Leader 变化时的通知函数
├─ L104  GetRankId()  —  读取当前 rank 编号
├─ L109  GetWorldSize()  —  读取全局 rank 数
├─ L114  GetDeviceId()  —  读取本端设备号
├─ L119  GetHcomUrl()  —  取 HCOM 连接地址
├─ L124  GetMetaIp()  —  取元数据通信 IP
├─ L129  GetHcomTlsOption()  —  取 HCOM 的 TLS 选项
├─ L134  GetConfig()  —  返回已保存的 BM 配置
├─ L140  PrepareStore()  —  建立并配置控制面 Store
├─ L141  RacingForStoreServer()  —  竞争本次 Store 服务端角色
├─ L142  AutoRanking()  —  通过 Store 协调自动分配 rank
├─ L144  NotifyWorkerLoop()  —  在后台处理 Leader 变化通知
└─ L145  StopNotifyWorker()  —  停止并回收通知线程
~~~

</details>

### `smem_bm_entry_manager.cpp`

实际完成进程级初始化，并维护 BM handle 对应的 entry。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry_manager.cpp#L49)

~~~text
SmemBmEntryManager
├─ Initialize()                     准备 Store 与本进程的设备和 rank
├─ CreateEntryById()               创建单个 BM 池的 entry
└─ GetEntryByPtr()                  用公共 handle 查找内部实例
~~~

<details>
<summary>逐函数说明（17 项，按源码行号）</summary>

~~~text
SmemBmEntryManager
├─ L29   Instance()  —  获取进程内的 BM 实例管理器
├─ L35   ~SmemBmEntryManager()  —  析构管理器并收尾
├─ L49   Initialize()  —  初始化配置、Store 和本端 rank
├─ L96   PrepareStore()  —  建立并配置控制面 Store
├─ L124  RacingForStoreServer()  —  竞争本次 Store 服务端角色
├─ L142  AutoRanking()  —  通过 Store 协调自动分配 rank
├─ L151  CreateEntryById()  —  按 ID 创建并登记 BM 实例
├─ L182  GetEntryByPtr()  —  按外部句柄查找受管实例
├─ L196  GetEntryById()  —  按 ID 查询现有实例
├─ L210  RemoveEntryByPtr()  —  从管理表移除句柄对应实例
├─ L231  UpdateStoreUrl()  —  更新当前配置存储端点
├─ L274  ReadBindableLeaderAddress()  —  从 Store 读取 Leader 公布的地址
├─ L312  GetBindableLeaderAddress()  —  查询当前可绑定的 Leader 地址
├─ L325  RegisterLeaderChangeCallback()  —  登记 Leader 变化时的通知函数
├─ L369  NotifyWorkerLoop()  —  在后台处理 Leader 变化通知
├─ L401  StopNotifyWorker()  —  停止并回收通知线程
└─ L413  Destroy()  —  清理受管实例和全局通信资源
~~~

</details>

### `smem_hybm_helper.h`

转换 SMEM options 到 HYBM 语义。SMEM 角色标志在入口核对后从下传 flags 中剥离，HYBM 读独立的 clusterRole。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_hybm_helper.h#L97)

~~~text
SmemHybmHelper
├─ TransHybmDataOpType()
├─ TransHybmDeploymentMode()
└─ FillIpAddr()
~~~

<details>
<summary>逐函数说明（6 项，按源码行号）</summary>

~~~text
SmemHybmHelper
├─ L29   FillIpAddr()  —  将 IP 编码到节点标识
├─ L47   ApplyTestStandaloneNodeGroup()  —  为测试按分组模拟独立节点
├─ L52   TransHybmMemType()  —  转换 SMEM 与 HYBM 的内存类型
├─ L65   TransHybmDataOpType()  —  把 BM 数据操作位转换为 HYBM 协议位
├─ L99   TransHybmFlags()  —  转换底层操作标志
└─ L104  TransHybmDeploymentMode()  —  把部署模式映射到 HYBM 枚举
~~~

</details>

### `smem_bm_entry.h`

声明 BM 池实例及其回调。DeriveRankRole() 产出的角色用在 Group Manager 的成员管理和链路剪枝。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry.h#L102)

~~~text
SmemBmEntry
├─ Initialize() / Join() / Uninitialize()
├─ DeriveRankRole()                 两种本地池容量均为零时上报 Proxy
└─ IsStandaloneProvider()          按 HYBM 部署模式与角色判断
~~~

<details>
<summary>逐函数说明（53 项，按源码行号）</summary>

~~~text
SmemBmConsistencyConfig
├─ L42   SmemBmConsistencyConfig()  —  以零容量和默认地址位宽初始化
├─ L44   SmemBmConsistencyConfig()  —  从 HYBM 选项提取跨 rank 一致性字段
└─ L48   ToStr()  —  把一致性参数格式化用于诊断

SmemBmEntry
├─ L58   SmemBmEntry()  —  记录实例 ID 与 HYBM 选项
├─ L62   ~SmemBmEntry()  —  析构时回收实例资源
├─ L67   Initialize()  —  推导本端角色，创建实体、预留窗口并准备本地切片
├─ L69   Uninitialize()  —  清理内存、组管理器和 HYBM 实体
├─ L71   Join()  —  组装角色、实体和切片，等到 ACTIVE，超时则退组
├─ L73   Update()  —  兼容旧接口，已初始化时仅告警，扩容走 ExtendLocalMem
├─ L75   Leave()  —  退出当前内存组
├─ L77   ExtendLocalMem()  —  扩展本 rank 已提供的内存
├─ L79   DataCopy()  —  检查入组与角色限制，转换方向后提交单笔拷贝
├─ L81   DataCopyBatch()  —  校验批次数组和角色约束后提交 HYBM
├─ L83   Wait()  —  等待异步拷贝完成
├─ L85   RegisterMem()  —  把已有业务内存注册到 BM
├─ L87   UnRegisterMem()  —  撤销业务内存注册
├─ L89   Id()  —  返回 BM 实例编号
├─ L91   GetRankIdByGva()  —  根据全局地址反查所属 rank
├─ L93   GetCoreOptions()  —  返回底层实体配置
├─ L95   GetGvaAddress()  —  返回默认的设备 GVA 基址
├─ L96   GetHostGvaAddress()  —  返回 Host GVA 窗口起点
├─ L97   GetDeviceGvaAddress()  —  返回设备 GVA 窗口起点
├─ L99   GetRealDRAMSize()  —  读取实际分配的 DRAM 字节数
├─ L100  GetRealHBMSize()  —  读取实际分配的 HBM 字节数
├─ L108  DeriveRankRole()  —  本地 DRAM 和 HBM 都为零则向 GM 报 Proxy，否则报 Provider
├─ L114  AddrInHostGva()  —  判断整个区间是否落在 Host 窗口
├─ L115  AddrInDeviceGva()  —  判断整个区间是否落在设备窗口
├─ L116  CheckRankConfigConsistency()  —  比较各 rank 的容量上限与 GVA 位宽
├─ L117  AllocDramMemBySlice()  —  按最大切片粒度分配并导出 DRAM
├─ L118  AllocDramMemBestEffort()  —  逐片尝试分配，记录实际拿到的容量
├─ L119  AllocDramMem()  —  根据标志选择常规或尽力分配策略
├─ L121  GetHybmMemTypeFromGva()  —  根据 GVA 所在窗口判定内存类型
├─ L122  CheckJoined()  —  检查实例是否初始化并完成入组
├─ L123  IsStandaloneProvider()  —  判断本实例是否为独立 Provider
├─ L124  CheckProviderCopy()  —  限制 Provider 主动拷贝为同步 Device URMA G2G
├─ L125  TransToHybmDirection()  —  结合源和目的地址换算 HYBM 方向
├─ L127  SetupGroupManagerCallbacks()  —  给组管理器安装控制命令回调
├─ L128  OnAddToWhitelist()  —  导入获准对端的实体和切片信息
├─ L129  OnRemoveFromWhitelist()  —  清理离组对端的映射和连接
├─ L130  OnEstablishConnection()  —  为已导入的对端执行映射和建链
├─ L131  OnQueryLinkState()  —  向 HYBM 查询指定对端的数据链路
├─ L132  OnAddSlices()  —  导入扩容通知携带的新切片
├─ L134  RegisterAsyncCallbacks()  —  向异步分发器注册各阶段回调
├─ L135  RegisterExecutorCallbacks()  —  把组命令执行接口绑定到本实例
├─ L137  ImportPeerEntities()  —  导入对端角色、传输和实体描述
├─ L138  ImportPeerSlices()  —  把对端内存描述导入本地实体
├─ L168  Id()  —  返回 BM 实例编号
├─ L173  GetCoreOptions()  —  返回底层实体配置
├─ L178  GetGvaAddress()  —  返回默认的设备 GVA 基址
├─ L183  GetHostGvaAddress()  —  返回 Host GVA 窗口起点
├─ L188  GetDeviceGvaAddress()  —  返回设备 GVA 窗口起点
├─ L193  GetRealDRAMSize()  —  读取实际分配的 DRAM 字节数
└─ L198  GetRealHBMSize()  —  读取实际分配的 HBM 字节数
~~~

</details>

### `smem_bm_entry.cpp`

把 BM 生命周期串到 HYBM。Provider 分配并导出 DRAM slice，Proxy 预留窗口后通过 Join 导入池。Provider 主动拷贝只开放同步 Device URMA 的 G2G 路径。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L140)

~~~text
SmemBmEntry
├─ Initialize()
│  ├─ SetupGroupManagerCallbacks()
│  ├─ → hybm_create_entity() / hybm_reserve_mem_space()
│  └─ AllocDramMem() → hybm_alloc_local_memory() / hybm_export()
├─ Join() → Group Manager::Join() → 等待 PROMOTE_TO_ACTIVE
├─ OnAddToWhitelist()
│  ├─ ImportPeerEntities()
│  └─ ImportPeerSlices() → hybm_import()
├─ OnEstablishConnection() → hybm_mmap() / hybm_transport_connect()
├─ CheckProviderCopy()              检查同步 URMA G2G 条件
└─ Uninitialize()                  释放 slice、地址窗口和 entity
~~~

<details>
<summary>逐函数说明（33 项，按源码行号）</summary>

~~~text
SmemBmEntry
├─ L36   AllocDramMemBySlice()  —  按最大切片粒度分配并导出 DRAM
├─ L70   AllocDramMemBestEffort()  —  逐片尝试分配，记录实际拿到的容量
├─ L105  AllocDramMem()  —  根据标志选择常规或尽力分配策略
├─ L140  Initialize()  —  推导本端角色，创建实体、预留窗口并准备本地切片
├─ L224  Uninitialize()  —  清理内存、组管理器和 HYBM 实体
├─ L282  Join()  —  组装角色、实体和切片，等到 ACTIVE，超时则退组
├─ L334  Update()  —  兼容旧接口，已初始化时仅告警，扩容走 ExtendLocalMem
├─ L346  Leave()  —  退出当前内存组
├─ L391  ExtendLocalMem()  —  扩展本 rank 已提供的内存
├─ L460  GetHybmMemTypeFromGva()  —  根据 GVA 所在窗口判定内存类型
├─ L471  CheckJoined()  —  检查实例是否初始化并完成入组
├─ L477  IsStandaloneProvider()  —  判断本实例是否为独立 Provider
├─ L483  CheckProviderCopy()  —  限制 Provider 主动拷贝为同步 Device URMA G2G
├─ L496  TransToHybmDirection()  —  结合源和目的地址换算 HYBM 方向
├─ L537  DataCopy()  —  检查入组与角色限制，转换方向后提交单笔拷贝
├─ L572  Wait()  —  等待异步拷贝完成
├─ L578  GetRankIdByGva()  —  根据全局地址反查所属 rank
├─ L590  RegisterMem()  —  把已有业务内存注册到 BM
├─ L614  UnRegisterMem()  —  撤销业务内存注册
├─ L635  DataCopyBatch()  —  校验批次数组和角色约束后提交 HYBM
├─ L677  AddrInHostGva()  —  判断整个区间是否落在 Host 窗口
├─ L695  AddrInDeviceGva()  —  判断整个区间是否落在设备窗口
├─ L713  CheckRankConfigConsistency()  —  比较各 rank 的容量上限与 GVA 位宽
├─ L762  SetupGroupManagerCallbacks()  —  给组管理器安装控制命令回调
├─ L796  RegisterAsyncCallbacks()  —  向异步分发器注册各阶段回调
├─ L823  RegisterExecutorCallbacks()  —  把组命令执行接口绑定到本实例
├─ L862  OnAddToWhitelist()  —  导入获准对端的实体和切片信息
├─ L887  ImportPeerEntities()  —  导入对端角色、传输和实体描述
├─ L915  ImportPeerSlices()  —  把对端内存描述导入本地实体
├─ L955  OnRemoveFromWhitelist()  —  清理离组对端的映射和连接
├─ L975  OnEstablishConnection()  —  为已导入的对端执行映射和建链
├─ L1009 OnQueryLinkState()  —  向 HYBM 查询指定对端的数据链路
└─ L1051 OnAddSlices()  —  导入扩容通知携带的新切片
~~~

</details>

## 3. Config Store 与 Group Manager

### 先分清三个 TCP 端口

沿用单机单卡的例子，rank 0 是 Provider，rank 1 是 Proxy。假设 benchmark 的 `--ip` 指向 A 机的 12060 端口。读日志时先看对端端口，同一对进程之间有三类不同的通信。

| 连到哪里 | 谁在监听 | 在这条连接上能看到什么 |
| --- | --- | --- |
| A 机 12061 | rank 0 的 [BenchmarkSync](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/common/sync.py#L29) | PyTorch `TCPStore` 用于测试阶段同步、收集结果和退出确认。端口取 [BM Store 端口加一](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/common/params.py#L362)，这是 benchmark 的约定。 |
| A 机 12060 | rank 0 的 [BM Config Store](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry_manager.cpp#L96) | 配置一致性检查、JOIN、GM 下发的命令和回执。这个例子[固定 rank](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/bm/rank.py#L102)，rank 0 用 `CSM_BOTH` [先启服务再连自己](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L310)，rank 1 用 `CSM_CLIENT`。 |
| Provider 导出的 `ip:port` | rank 0 的 [RDMA 控制服务](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L54) | Proxy 主动连接，双方交换 QP 和 MR 信息。未指定监听端口时先看 [`MEMFABRIC_PROVIDER_PORT`](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/common/provider_control_io.cpp#L180)，仍为 0 则在 [9000 到 65535 之间选可监听的端口](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/common/provider_control_io.cpp#L132)。 |

第三个地址如何到达 Proxy？Provider 在 [导出实体](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/entity/hybm_entity_default.cpp#L589) 时将控制服务 URL 写进 `EntityExportInfo.nic`，随 JOIN 上报。GM 把这份描述下发给 Proxy。Proxy [准备链路](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/entity/hybm_entity_default.cpp#L813) 时才把 URL 和自己看到的池基址配在一起。后面每块 64 KiB 的业务数据走 RDMA，三条 TCP 通道都无需转发这块数据。

**同一个 Store 先后做了两件事。** 创建 BM 实例时，Store 先加 `BM_`，再加[实例前缀](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry_manager.cpp#L165)。[逐层拼接](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_prefix_config_store.h#L64) 后，实例 0 的一致性检查使用 `BM_(0)_check_rank_config_consistency`。[第一个 rank 用 CAS 写入配置](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L713)，其余 rank 比对[三个字段](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry.h#L37)，即 `maxDRAMSize`、`maxHBMSize` 和 `enable56BitsGva`。所以 Proxy 可以实际供池 0 字节，同时与 Provider 使用相同的窗口上限。等到 Join，客户端使用 CONTROL 消息把各自不同的角色、实体和切片送给 GM。

### 跟着一条有向边读完 Join

假定 rank 0 已登记，现在跟着 rank 1 的 `handle.join()` 走。先在纸上分开记三项状态，`states_[1]` 是成员状态，`links_[2]` 是 1 → 0，`links_[1]` 是 0 → 1。[下标公式](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L375) 为 `srcRank × worldSize + dstRank`，这里 `worldSize = 2`。下表只跟踪 1 → 0，反向有自己的回执。

| 顺序 | 跳到哪段源码 | 这一步完成后能确定什么 |
| --- | --- | --- |
| 1 | [SmemBmEntry::Join](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L282) → [PackJoin](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L362) | 先建好等待激活的 promise，再打包 `RankFullInfo`。`baseInfo` 是实体描述，`externalInfo` 是切片列表。Proxy 切片数为 0，消息尾部仍有 protocol 和 role。这里的 protocol 区分 BM 与 TRANS。 |
| 2 | [TcpConfigStore::Join](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L176) → [SendMessageBlocked](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L847) | rank 1 的 JOIN `requestId` 高 32 位为 2，低位来自客户端计数器。ACC 另分配 `seqNo`，用它找到等这次响应的线程。后续 GM 主动下发的命令各有请求号。 |
| 3 | [HandleControlJoin](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L1908) → [CheckIn](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L211) | 保存 rank 1 描述，置 `CHECKED_IN`。对符合 `ShouldLink` 的 rank 0，两个方向都置 `EXCHANGING`，排入两条 ADD 任务。此时即可回复 JOIN，后台任务和回复的到达顺序可能交错。 |
| 4 | [ProcessBatch](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L949) → [客户端收包](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L1060) → [后台执行 ADD](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L221) | 对 1 → 0，命令发给 **1**，载荷描述 **0**。客户端先尝试匹配响应，主动下发的 CONTROL 消息再分派给执行器。 |
| 5 | [OnAddToWhitelist](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L862) → [Proxy 保存准备信息](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L328) → [GM 收 ADD ACK](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L836) | 导入实体和切片后有了 `preparedProviders_[0]`。成功回执让该方向进入 `EXCHANGED`。此时可知道去哪连，尚不能据此提交 RDMA 读写。 |
| 6 | [发送 ESTABLISH](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1094) → [OnEstablishConnection](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L975) → [回执](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L285) | 发送成功进入 `CONNECTING`。Proxy 经过 `hybm_mmap` 和 `hybm_transport_connect`，执行[第 6 节的握手](#逐轮对照两端的握手)。GM [处理成功回执](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L883) 后该方向进入 `CONNECTED`。 |
| 7 | [检查激活条件](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L616) → [接收 PROMOTE](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L1285) → [兑现 promise](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L844) | 收到 `PROMOTE_TO_ACTIVE` 后设置 `joined_ = true`，唤醒 [Join 的第二处等待](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L319)。到这里业务线程才能正常返回。 |

如果日志出现 `timeout waiting for PROMOTE_TO_ACTIVE`，就已经走到了第二处等待。[默认超时为 900 秒](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/common/smem_types.h#L64)，可用 `MF_GROUP_JOIN_MAX_TIMEOUT` 调整。[超时分支](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L320) 会尝试 Leave，清理本次登记。这个计时从登记请求成功返回后开始，与第 6 节单次 RDMA 握手的 5 秒期限分开计算。

**为什么控制图有两个方向，却只有 Proxy 主动连接？** 反向 0 → 1 也执行导入和建链命令。[独立 Device RDMA Provider 的连接分支](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/entity/hybm_entity_default.cpp#L926) 可以直接返回成功，实际接入工作由早已启动的 [AcceptLoop](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L263) 负责。看到 Provider 的 ESTABLISH 成功，仍需单独查 Proxy 方向。

**为什么 rank 0 有时先返回？** [HasEnoughConnectedLinks](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L647) 只统计当时已登记或已激活且应连接的对端。每个对端都要双向 CONNECTED，但对端数为 0 时直接满足条件。若 0 先完成激活，1 后来才登记，就能看到这个顺序。单机两卡再加入 Proxy 2 时，[ShouldLink](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L392) 跳过 1 ↔ 2。需要所有测试进程都到齐的地方，继续看 benchmark 自己的屏障。

### `smem_group_manager_def.h`

定义 Join 要携带的数据。角色用于成员关系，entity 描述与 slice 描述用于后续导入。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/smem_group_manager_def.h#L32)

~~~text
RankFullInfo
├─ RankBaseInfo / baseInfo          entity 描述
├─ externalInfo                    slice 描述列表
└─ role                            Provider / Proxy / Unknown
~~~

<details>
<summary>逐函数说明（9 项，按源码行号）</summary>

~~~text
文件级函数
└─ L43   RankRoleName()  —  把角色枚举转换为日志名称

RankBaseInfo
└─ L67   RankBaseInfo()  —  初始化 rank 的基本描述

RankFullInfo
└─ L79   RankFullInfo()  —  构造包含附加切片信息的 rank 描述

文件级函数
├─ L82   operator<<()  —  输出字节串，对不可打印字符转义
├─ L96   operator<<()  —  输出 rank 与基础描述
├─ L102  operator<<()  —  同时输出基础描述和扩展切片
├─ L137  AckTagName()  —  把 ACK 标签转换为可读名称
├─ L145  JoinRankIds()  —  从成员结构逐个提取 rankId 并用逗号拼接
└─ L157  JoinRankIds()  —  把已有的整数 rank 列表拼成字符串
~~~

</details>

### `smem_group_manager.h`

BM 面向 Store 的分组抽象。把单个 BM 对组的操作定义为接口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/smem_group_manager.h#L27)

~~~text
SmemGroupManager
├─ Join()                          提交 RankFullInfo
├─ Leave()                         退出组
└─ localRankInfo_                  保存本地 rank 描述
~~~

<details>
<summary>逐函数说明（10 项，按源码行号）</summary>

~~~text
SmemGroupManager
├─ L30   ~SmemGroupManager()  —  允许通过基类销毁组管理器
├─ L32   SmemGroupManager()  —  禁止复制构造，避免重复持有同一对象的资源
├─ L33   operator=()  —  禁止复制赋值，避免重复持有同一对象的资源
├─ L35   Join()  —  提交本 rank 信息并等待入组
├─ L36   Leave()  —  退出当前内存组
├─ L37   ExtendMemory()  —  向组内传播新增内存描述
├─ L39   GetLocalRankId()  —  返回组内本端 rank
├─ L44   SetExecutor()  —  设置接收控制命令的执行器
├─ L50   SmemGroupManager()  —  建立组管理接口对象
└─ L52   SetLocalRankId()  —  记录本端 rank
~~~

</details>

### `smem_message_packer.h`

声明 Store 消息结构和序列化入口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_message_packer.h#L52)

~~~text
SmemMessage
├─ PackJoin()
├─ UnpackAddToWhitelist()
└─ UnpackPromoteToActive()
SmemMessagePacker                  传输帧编解码
~~~

<details>
<summary>逐函数说明（41 项，按源码行号）</summary>

~~~text
SmemMessage
├─ L53   SmemMessage()  —  构造类型为 INVALID_MSG 的空消息
├─ L55   SmemMessage()  —  仅设置消息类型
├─ L57   SmemMessage()  —  携带一个键
├─ L62   SmemMessage()  —  携带一段字节值
├─ L67   SmemMessage()  —  携带单个键值对
├─ L73   SmemMessage()  —  携带一个键和两段值，供比较交换等操作
├─ L80   SmemMessage()  —  携带多个键
├─ L82   SmemMessage()  —  携带多个键和一个 64 位整数
├─ L88   SmemMessage()  —  携带多段字节值
├─ L90   PackAddToWhitelist()  —  编码待导入的对端描述
├─ L91   UnpackAddToWhitelist()  —  还原白名单新增成员及描述
├─ L94   PackRemoveFromWhitelist()  —  编码待移除的成员信息
├─ L95   UnpackRemoveFromWhitelist()  —  取出需移除的成员
├─ L98   PackEstablishConnection()  —  编码本轮建链对象
├─ L99   UnpackEstablishConnection()  —  还原待建链的 rank 列表
├─ L102  PackJoin()  —  编码入组角色、实体和切片
├─ L103  UnpackJoin()  —  从 JOIN 提取成员及内存信息
├─ L105  PackLeave()  —  编码离组请求
├─ L106  UnpackLeave()  —  读出申请离组的成员
├─ L108  PackQueryLinkState()  —  编码待探测的链路
├─ L109  UnpackQueryLinkState()  —  解析需查询的对端列表
├─ L111  PackLinkStateResponse()  —  编码链路探测结果
├─ L115  UnpackLinkStateResponse()  —  解析各对端的状态回报
├─ L118  PackPromoteToActive()  —  生成成员激活通知
├─ L119  UnpackPromoteToActive()  —  解析激活通知
├─ L121  PackExtendMemory()  —  编码本端扩容申请
├─ L122  UnpackExtendMemory()  —  解析扩容的切片描述
├─ L124  PackAddSlices()  —  编码发给对端的新增切片
├─ L125  UnpackAddSlices()  —  提取待导入的新切片
├─ L127  PackAckBatch()  —  把多项操作结果合为确认消息
├─ L129  UnpackAck()  —  提取单项操作确认
├─ L131  UnpackAckBatch()  —  还原批量确认的操作与结果
└─ L134  GetControlOp()  —  读出控制消息的操作码

SmemMessagePacker
├─ L145  Pack()  —  把消息头、键和值序列化成完整帧
├─ L147  Full()  —  判断接收缓冲区是否已有完整帧
├─ L149  Unpack()  —  解码字节帧并还原消息
├─ L152  PackPod()  —  把定长结构写入消息
├─ L159  UnpackPod()  —  按结构长度解析定长数据
├─ L166  PackValue()  —  追加标量字段
├─ L172  PackString()  —  写入带长度的字符串
└─ L174  PackBytes()  —  写入带长度的字节数组
~~~

</details>

### `smem_message_packer.cpp`

把 rank、entity、slice、协议和角色编码为 Join 消息。解包允许旧消息缺省角色并使用 UNKNOWN。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L362)

~~~text
SmemMessage
├─ PackJoin() / UnpackJoin()
├─ UnpackAddToWhitelist()
└─ UnpackPromoteToActive()
~~~

<details>
<summary>逐函数说明（35 项，按源码行号）</summary>

~~~text
文件级函数
└─ L24   ReadScalar()  —  检查缓冲区边界，读出标量并推进偏移

SmemMessagePacker
├─ L37   Pack()  —  把消息头、键和值序列化成完整帧
├─ L69   Full()  —  判断接收缓冲区是否已有完整帧
├─ L84   Unpack()  —  解码字节帧并还原消息
├─ L131  PackString()  —  写入带长度的字符串
└─ L139  PackBytes()  —  写入带长度的字节数组

文件级函数
├─ L147  AppendUint32()  —  追加 32 位整数字段
├─ L153  AppendUint64()  —  追加 64 位整数字段
├─ L159  ReadUint32()  —  读取 32 位整数字段
├─ L169  ReadUint64()  —  读取 64 位整数字段
└─ L179  ReadBytes()  —  读出指定字节片段并更新游标

SmemMessage
├─ L195  PackAddToWhitelist()  —  编码待导入的对端描述
├─ L218  UnpackAddToWhitelist()  —  还原白名单新增成员及描述
├─ L256  PackRemoveFromWhitelist()  —  编码待移除的成员信息
├─ L273  UnpackRemoveFromWhitelist()  —  取出需移除的成员
├─ L301  PackEstablishConnection()  —  编码本轮建链对象
├─ L324  UnpackEstablishConnection()  —  还原待建链的 rank 列表
├─ L362  PackJoin()  —  编码入组角色、实体和切片
├─ L382  UnpackJoin()  —  从 JOIN 提取成员及内存信息
├─ L420  PackLeave()  —  编码离组请求
├─ L428  UnpackLeave()  —  读出申请离组的成员
├─ L440  GetControlOp()  —  读出控制消息的操作码
├─ L452  PackQueryLinkState()  —  编码待探测的链路
├─ L460  UnpackQueryLinkState()  —  解析需查询的对端列表
├─ L472  PackLinkStateResponse()  —  编码链路探测结果
├─ L503  UnpackLinkStateResponse()  —  解析各对端的状态回报
├─ L557  PackPromoteToActive()  —  生成成员激活通知
├─ L565  UnpackPromoteToActive()  —  解析激活通知
├─ L577  PackAckBatch()  —  把多项操作结果合为确认消息
├─ L598  UnpackAck()  —  提取单项操作确认
├─ L617  UnpackAckBatch()  —  还原批量确认的操作与结果
├─ L662  PackExtendMemory()  —  编码本端扩容申请
├─ L678  UnpackExtendMemory()  —  解析扩容的切片描述
├─ L709  PackAddSlices()  —  编码发给对端的新增切片
└─ L726  UnpackAddSlices()  —  提取待导入的新切片
~~~

</details>

### `smem_tcp_config_store.h`

声明 TCP Store 客户端，同时实现 BM 所使用的分组接口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.h#L46)

~~~text
TcpConfigStore
├─ ConfigStoreManager              Store 能力
├─ SmemGroupManager                 分组接口
└─ Join() / HandleControlMessage()  发送和接收控制消息
~~~

<details>
<summary>逐函数说明（66 项，按源码行号）</summary>

~~~text
ClientCommonContext
├─ L35   ~ClientCommonContext()  —  通过基类释放客户端请求上下文
├─ L36   WaitFinished()  —  等待请求完成或回调返回
├─ L37   SetFinished()  —  记录成功响应并通知等待者
├─ L38   SetFailedFinish()  —  把请求标为失败并唤醒等待方
├─ L39   Blocking()  —  指示调用方是否同步阻塞
└─ L40   OnlyOneTime()  —  判断回调是否只触发一次

TcpConfigStore
├─ L48   TcpConfigStore()  —  保存 TCP Store 启动和连接参数
├─ L50   ~TcpConfigStore()  —  析构时关闭 Store 资源
├─ L52   Startup()  —  启动 Store 的通信和后台处理
├─ L53   ClientStart()  —  连接 Store 并设置客户端处理器
├─ L54   ServerStart()  —  在本端拉起 Store 服务
├─ L55   Shutdown()  —  停止后台任务并释放 Store 通信资源
├─ L57   PrefixGet()  —  按前缀获取匹配的键值
├─ L58   Set()  —  写入或替换键值
├─ L59   Add()  —  对键对应的整数执行累加
├─ L60   Remove()  —  删除指定键
├─ L61   Append()  —  向已有值末尾追加数据
├─ L62   Cas()  —  比较当前值，匹配时才替换
├─ L64   Watch()  —  按键订阅值变化
├─ L67   Watch()  —  订阅指定的 rank 断链事件
├─ L69   Unwatch()  —  按订阅编号取消监听
├─ L70   Write()  —  从指定偏移覆盖已有值
├─ L71   QueryAlive()  —  查询成员存活情况
├─ L72   Join()  —  保存成员描述，编码 JOIN 并等待服务端响应
├─ L74   Leave()  —  退出当前内存组
├─ L76   ExtendMemory()  —  向组内传播新增内存描述
├─ L78   SendControlAckBatch()  —  合并发送本轮控制操作确认
├─ L80   GetCompleteKey()  —  直接返回传入的键名
├─ L85   GetCommonPrefix()  —  本层不添加公共前缀
├─ L90   GetCoreStore()  —  返回当前 TCP Store 自身
├─ L95   RegisterReconnectHandler()  —  设置连接恢复后的回调
├─ L100  SetRankId()  —  记录本端 rank
├─ L102  SetUserData()  —  关联通信所需用户数据
├─ L107  ReConnectAfterBroken()  —  在链路中断后恢复 Store 连接
├─ L108  GetConnectStatus()  —  读取当前连接状态
├─ L112  ProbeLeaderAlive()  —  探测 Leader 是否仍在线
├─ L113  SetConnectStatus()  —  更新本端连接状态
├─ L114  RegisterClientBrokenHandler()  —  设置客户端断链处理函数
├─ L116  RegisterClientBrokenObserver()  —  追加客户端断链观察者
├─ L118  RegisterServerBrokenHandler()  —  设置服务端断链处理函数
├─ L120  GetRankIdByLinkId()  —  从连接编号查找对应 rank
├─ L125  GetClusterStatusJson()  —  导出包含成员及连接状态的 JSON
├─ L127  GetAsyncDispatcher()  —  取后台组命令分发器
├─ L132  DetachConsumerCallbacks()  —  解除消费者回调，避免退出后继续调用
├─ L134  SetServerInfo()  —  更新 Store 服务端信息
├─ L151  GetReal()  —  执行底层键值读取
├─ L154  SendMessageBlocked()  —  发送消息并等待配对响应
├─ L156  SendMessageNonBlock()  —  发出请求后由回调接收结果
├─ L157  LinkBrokenHandler()  —  处理连接断开并通知相关请求和回调
├─ L158  NotifyClientBrokenObservers()  —  逐个通知已注册的断链观察者
├─ L159  ReceiveResponseHandler()  —  把收到的响应匹配到请求上下文
├─ L160  HandleControlMessage()  —  根据控制操作码分派服务端命令
├─ L161  HandleAddToWhitelist()  —  解析待导入成员并提交白名单任务
├─ L162  HandleRemoveFromWhitelist()  —  将离组成员的清理任务入队
├─ L163  HandleEstablishConnection()  —  把目标对端交给异步建链任务
├─ L164  HandleQueryLinkState()  —  发起本地链路状态采集
├─ L165  SendLinkStateResponse()  —  把数据面连接状态回传 GM
├─ L166  HandlePromoteToActive()  —  通知客户端成员已进入 ACTIVE
├─ L167  HandleAddSlices()  —  把新增切片交给后台导入
├─ L168  SendWatchRequest()  —  提交订阅并关联通知上下文
├─ L171  HeartBeat()  —  周期性维持连接并检查服务状态
├─ L172  InitAsyncDispatcher()  —  创建分发器并接入结果回传函数
├─ L176  TryReconnectByHeartbeat()  —  在心跳发现异常时尝试恢复连接
├─ L177  HasExternalBrokenHandler()  —  判断外部是否接管断链处理
├─ L180  ReconnectWithDedup()  —  合并并发重连请求，避免重复拨号
└─ L182  LocalNonBlockSend()  —  经本地客户端链路异步发送，断链时合并重连后重试
~~~

</details>

### `smem_tcp_config_store.cpp`

向 Store 服务端发送 Join，接到白名单和建链命令后交给本地处理，再将 Active 事件转给 BM。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.cpp#L176)

~~~text
TcpConfigStore
├─ Join() → SmemMessage::PackJoin()
└─ HandleControlMessage()
   ├─ HandleAddToWhitelist()       → 入队导入
   ├─ HandleEstablishConnection()  → 入队建链
   └─ HandlePromoteToActive()      → Group Manager 客户端回调
~~~

<details>
<summary>逐函数说明（64 项，按源码行号）</summary>

~~~text
ClientWaitContext
├─ L32   ClientWaitContext()  —  构造阻塞请求等待对象
├─ L36   WaitFinished()  —  默认最多等待 600 秒取得请求结果
├─ L42   WaitFinishedFor()  —  限定等待时长并报告是否完成
├─ L55   SetFinished()  —  记录成功响应并通知等待者
├─ L65   SetFailedFinish()  —  把请求标为失败并唤醒等待方
└─ L74   Blocking()  —  声明普通请求需要阻塞等待

ClientWatchContext
├─ L88   ClientWatchContext()  —  保存监听目标及通知回调
├─ L93   WaitFinished()  —  监听请求不阻塞，直接返回空指针
├─ L98   SetFinished()  —  解码服务端通知，向订阅者交付结果
├─ L124  SetFailedFinish()  —  调用通知函数回报 I/O 错误
├─ L129  Blocking()  —  声明监听模式不阻塞
├─ L134  OnlyOneTime()  —  判断回调是否只触发一次
└─ L139  GetKey()  —  返回该订阅关联的键

TcpConfigStore
├─ L153  TcpConfigStore()  —  保存 TCP Store 启动和连接参数
├─ L171  ~TcpConfigStore()  —  析构时关闭 Store 资源
├─ L176  Join()  —  保存成员描述，编码 JOIN 并等待服务端响应
├─ L201  ExtendMemory()  —  向组内传播新增内存描述
├─ L222  Leave()  —  退出当前内存组
├─ L245  DetachConsumerCallbacks()  —  解除消费者回调，避免退出后继续调用
├─ L263  InitAsyncDispatcher()  —  创建分发器并接入结果回传函数
├─ L285  SendControlAckBatch()  —  合并发送本轮控制操作确认
├─ L310  Startup()  —  启动 Store 的通信和后台处理
├─ L334  ClientStart()  —  连接 Store 并设置客户端处理器
├─ L387  ServerStart()  —  在本端拉起 Store 服务
├─ L407  Shutdown()  —  停止后台任务并释放 Store 通信资源
├─ L432  PrefixGet()  —  按前缀获取匹配的键值
├─ L478  Set()  —  写入或替换键值
├─ L504  GetReal()  —  执行底层键值读取
├─ L550  Add()  —  对键对应的整数执行累加
├─ L587  Remove()  —  删除指定键
├─ L616  Append()  —  向已有值末尾追加数据
├─ L650  Write()  —  从指定偏移覆盖已有值
├─ L679  QueryAlive()  —  查询成员存活情况
├─ L709  Cas()  —  比较当前值，匹配时才替换
├─ L758  Watch()  —  按键订阅值变化
├─ L783  Watch()  —  订阅指定的 rank 断链事件
├─ L814  Unwatch()  —  按订阅编号取消监听
├─ L847  SendMessageBlocked()  —  发送消息并等待配对响应
├─ L878  SendMessageNonBlock()  —  发出请求后由回调接收结果
├─ L891  SetRankId()  —  记录本端 rank
├─ L905  ReConnectAfterBroken()  —  在链路中断后恢复 Store 连接
├─ L939  ProbeLeaderAlive()  —  探测 Leader 是否仍在线
├─ L960  GetConnectStatus()  —  读取当前连接状态
├─ L965  SetConnectStatus()  —  更新本端连接状态
├─ L970  RegisterClientBrokenHandler()  —  设置客户端断链处理函数
├─ L976  RegisterClientBrokenObserver()  —  追加客户端断链观察者
├─ L992  RegisterServerBrokenHandler()  —  设置服务端断链处理函数
├─ L1001 NotifyClientBrokenObservers()  —  逐个通知已注册的断链观察者
├─ L1033 LinkBrokenHandler()  —  处理连接断开并通知相关请求和回调
├─ L1060 ReceiveResponseHandler()  —  把收到的响应匹配到请求上下文
├─ L1099 SendWatchRequest()  —  提交订阅并关联通知上下文
├─ L1124 HeartBeat()  —  周期性维持连接并检查服务状态
├─ L1149 TryReconnectByHeartbeat()  —  在心跳发现异常时尝试恢复连接
├─ L1159 ReconnectWithDedup()  —  合并并发重连请求，避免重复拨号
├─ L1164 HasExternalBrokenHandler()  —  判断外部是否接管断链处理
├─ L1170 HandleAddToWhitelist()  —  解析待导入成员并提交白名单任务
├─ L1192 HandleRemoveFromWhitelist()  —  将离组成员的清理任务入队
├─ L1215 HandleEstablishConnection()  —  把目标对端交给异步建链任务
├─ L1238 HandleQueryLinkState()  —  发起本地链路状态采集
├─ L1264 SendLinkStateResponse()  —  把数据面连接状态回传 GM
├─ L1285 HandlePromoteToActive()  —  通知客户端成员已进入 ACTIVE
├─ L1306 HandleAddSlices()  —  把新增切片交给后台导入
├─ L1326 HandleControlMessage()  —  根据控制操作码分派服务端命令
└─ L1353 GetClusterStatusJson()  —  导出包含成员及连接状态的 JSON
~~~

</details>

### `smem_group_command_async_dispatcher.h`

声明异步命令队列与回调签名，覆盖白名单、连接、链路查询和增量 slice。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.h#L27)

~~~text
SmemGroupCommandAsyncDispatcher
├─ WhitelistCallback / ConnectionCallback
├─ LinkStateQueryCallback / AddSlicesCallback
└─ SendAckBatchFunc
~~~

<details>
<summary>逐函数说明（30 项，按源码行号）</summary>

~~~text
SmemGroupCommandAsyncDispatcher
├─ L40   SmemGroupCommandAsyncDispatcher()  —  建立控制命令队列及工作状态
├─ L41   ~SmemGroupCommandAsyncDispatcher()  —  销毁时停止后台分发
├─ L43   SmemGroupCommandAsyncDispatcher()  —  禁止复制构造，避免重复持有同一对象的资源
├─ L44   operator=()  —  禁止复制赋值，避免重复持有同一对象的资源
├─ L46   Start()  —  启动后台工作线程
├─ L47   Stop()  —  通知工作线程停止并等待退出
├─ L49   SetLocalRankId()  —  记录本端 rank
├─ L54   SetSendAckBatchFunc()  —  设置批量 ACK 发送函数
├─ L59   SetWhitelistCallback()  —  设置新增对端的导入回调
├─ L65   SetRemoveWhitelistCallback()  —  设置移除对端的清理回调
├─ L71   SetConnectionCallback()  —  设置建立传输连接的回调
├─ L77   SetLinkStateQueryCallback()  —  设置数据链路状态查询回调
├─ L84   HasLinkStateQueryCallback()  —  检查是否已安装查询函数
├─ L90   SetSendLinkStateFunc()  —  设置链路状态结果的回传函数
├─ L95   SetAddSlicesCallback()  —  设置增量切片导入回调
├─ L101  DetachCallbacks()  —  停止接收回调并等待在途调用结束
├─ L103  EnqueueAddToWhitelist()  —  将新增白名单任务排入队列
├─ L104  EnqueueRemoveFromWhitelist()  —  安排移除离组成员
├─ L105  EnqueueEstablishConnection()  —  排入指定成员的建链任务
├─ L106  EnqueueQueryLinkState()  —  排入一次链路状态探测
├─ L107  EnqueueAddSlices()  —  排入扩容切片导入任务
├─ L138  BackgroundThread()  —  等待新命令并批量执行
├─ L139  DrainQueues()  —  把积压任务从共享队列移到本地
├─ L140  ProcessDrainedJobs()  —  按命令类型处理取出的任务
├─ L141  BackgroundAddWhiteList()  —  后台导入对端并收集逐项结果
├─ L142  BackgroundRmvWhiteList()  —  后台清理对端并汇总结果
├─ L143  BackgroundEstablishConnection()  —  执行建链回调并收集建链结果
├─ L144  BackgroundQueryLinkState()  —  查询链路并发回状态列表
├─ L145  BackgroundAddSlices()  —  执行新增切片回调并确认结果
└─ L147  SendAck()  —  把处理结果封装成操作确认
~~~

</details>

### `smem_group_command_async_dispatcher.cpp`

执行 Store 下发的本地命令，汇总每个 rank 的回调结果并发 ACK。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L100)

~~~text
SmemGroupCommandAsyncDispatcher
├─ EnqueueAddToWhitelist() / EnqueueEstablishConnection()
├─ ProcessDrainedJobs()             执行批次内命令
└─ SendAck()                        把回调结果回传服务端
~~~

<details>
<summary>逐函数说明（21 项，按源码行号）</summary>

~~~text
文件级函数
└─ L18   ControlOpName()  —  将控制操作码转为日志名称

SmemGroupCommandAsyncDispatcher
├─ L46   SmemGroupCommandAsyncDispatcher()  —  建立控制命令队列及工作状态
├─ L52   ~SmemGroupCommandAsyncDispatcher()  —  销毁时停止后台分发
├─ L57   DetachCallbacks()  —  停止接收回调并等待在途调用结束
├─ L69   Start()  —  启动后台工作线程
├─ L86   Stop()  —  通知工作线程停止并等待退出
├─ L100  EnqueueAddToWhitelist()  —  将新增白名单任务排入队列
├─ L108  EnqueueRemoveFromWhitelist()  —  安排移除离组成员
├─ L116  EnqueueEstablishConnection()  —  排入指定成员的建链任务
├─ L124  EnqueueQueryLinkState()  —  排入一次链路状态探测
├─ L134  EnqueueAddSlices()  —  排入扩容切片导入任务
├─ L142  SendAck()  —  把处理结果封装成操作确认
├─ L153  BackgroundThread()  —  等待新命令并批量执行
├─ L174  DrainQueues()  —  把积压任务从共享队列移到本地
└─ L193  ProcessDrainedJobs()  —  按命令类型处理取出的任务

文件级函数
└─ L216  DefaultResult()  —  把返回值归一为成功 0 或失败 -1

SmemGroupCommandAsyncDispatcher
├─ L221  BackgroundAddWhiteList()  —  后台导入对端并收集逐项结果
├─ L256  BackgroundRmvWhiteList()  —  后台清理对端并汇总结果
├─ L285  BackgroundEstablishConnection()  —  执行建链回调并收集建链结果
├─ L315  BackgroundQueryLinkState()  —  查询链路并发回状态列表
└─ L335  BackgroundAddSlices()  —  执行新增切片回调并确认结果
~~~

</details>

### `smem_group_manager_client.h`

保存 BM 注册的本地事件回调，管理回调的存续期。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_client.h#L37)

~~~text
SmemGroupManagerClient
├─ AddToWhitelist() / RemoveFromWhitelist()
├─ EstablishConnection() / PromoteToActive()
└─ QueryLinkState() / DetachCallbacks()
~~~

<details>
<summary>逐函数说明（12 项，按源码行号）</summary>

~~~text
SmemGroupManagerClient
├─ L47   SmemGroupManagerClient()  —  创建本地组命令执行端
├─ L48   ~SmemGroupManagerClient()  —  释放客户端回调资源
├─ L50   SmemGroupManagerClient()  —  禁止复制构造，避免重复持有同一对象的资源
├─ L51   operator=()  —  禁止复制赋值，避免重复持有同一对象的资源
├─ L53   AddToWhitelist()  —  调用业务回调导入指定成员
├─ L54   RemoveFromWhitelist()  —  把基础信息转成完整描述再调用清理回调
├─ L55   EstablishConnection()  —  让业务层为已导入成员建立连接
├─ L56   PromoteToActive()  —  在回调保护范围内通知本端激活
├─ L57   QueryLinkState()  —  查询并缓存本次链路状态
├─ L58   AddSlices()  —  转交扩容成员和新切片描述
├─ L60   DetachCallbacks()  —  停止接收回调并等待在途调用结束
└─ L62   GetLastQueryLinkStateEntries()  —  读取最近一次查询缓存
~~~

</details>

### `smem_group_manager_client.cpp`

调用注册好的 BM 回调。PromoteToActive() 最终使 BM Join 的等待完成。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_client.cpp#L47)

~~~text
SmemGroupManagerClient
├─ AddToWhitelist() → onAddToWhitelist_()
├─ EstablishConnection() → onEstablishConnection_()
├─ PromoteToActive() → onPromoteToActive_()
└─ DetachCallbacks() → 等待正在执行的回调退出
~~~

<details>
<summary>逐函数说明（7 项，按源码行号）</summary>

~~~text
SmemGroupManagerClient
├─ L19   AddToWhitelist()  —  调用业务回调导入指定成员
├─ L29   RemoveFromWhitelist()  —  把基础信息转成完整描述再调用清理回调
├─ L47   EstablishConnection()  —  让业务层为已导入成员建立连接
├─ L58   DetachCallbacks()  —  停止接收回调并等待在途调用结束
├─ L65   PromoteToActive()  —  在回调保护范围内通知本端激活
├─ L77   QueryLinkState()  —  查询并缓存本次链路状态
└─ L87   AddSlices()  —  转交扩容成员和新切片描述
~~~

</details>

### `smem_tcp_config_store_server.h`

声明 Store 服务端。它持有 Group Manager，负责 TCP 消息路由、状态保存和诊断输出。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.h#L91)

~~~text
AccStoreServer
├─ SendControlToRank()
└─ GetClusterStatusJson()
~~~

<details>
<summary>逐函数说明（70 项，按源码行号）</summary>

~~~text
StoreWaitContext
├─ L52   StoreWaitContext()  —  保存等待键、请求和超时信息
├─ L56   Id()  —  返回等待请求的标识
├─ L61   TimeoutMs()  —  读取本次等待的毫秒上限
├─ L66   Key()  —  取本请求等待的键
├─ L71   ReqCtx()  —  只读访问等待中的请求上下文
└─ L76   ReqCtx()  —  取得可修改的请求上下文

AccStoreServer
├─ L93   AccStoreServer()  —  按 worldSize 和后端创建 Store 服务
├─ L95   AccStoreServer()  —  用传入的组管理器和后端构造服务
├─ L97   ~AccStoreServer()  —  回收服务端持有的通信和线程资源
├─ L99   Startup()  —  启动 Store 的通信和后台处理
├─ L100  Shutdown()  —  停止后台任务并释放 Store 通信资源
├─ L101  RegisterBrokenLinkCHandler()  —  注册服务端的断链通知函数
├─ L103  RestoreFromBackend()  —  从持久化后端恢复集群信息
├─ L104  GetStatus()  —  读取服务端当前阶段
├─ L105  UpdateStatus()  —  切换服务端状态
├─ L108  GetRankIdByLinkId()  —  从连接编号查找对应 rank
├─ L118  GetClusterStatusJson()  —  将状态 JSON 追加到传入的字符串
├─ L119  GetClusterStatusJson()  —  生成并返回集群状态 JSON 字符串
├─ L160  CaptureClusterStatus()  —  采集成员、连接和心跳的一致视图
├─ L162  ReceiveMessageHandler()  —  解包请求并按消息类型交给处理函数
├─ L163  LinkConnectedHandler()  —  记录新建的客户端链路
├─ L164  LinkBrokenHandler()  —  从断开的链路对象取得连接信息并处理
├─ L165  LinkBrokenHandler()  —  按链路编号和断开原因处理失联成员
├─ L168  NowMonotonicMs()  —  读取单调时钟的毫秒值
├─ L173  UnobservableDeltaMs()  —  计算本轮不可观测的时间增量
├─ L178  ClampUnobservableDeltaMs()  —  限制可扣除的不可观测时间不超过实际间隔
├─ L182  IsHeartbeatExpired()  —  扣除不可观测时长后判断心跳超时
├─ L183  GetWakeupList()  —  查找键变化后需通知的请求
├─ L186  SetHandler()  —  写入值并通知相关等待者
├─ L187  GetHandler()  —  返回键值，必要时挂起等待
├─ L188  PrefixGetHandler()  —  按前缀查找并返回匹配项
├─ L189  WatchHandler()  —  登记键变化订阅
├─ L190  AddHandler()  —  执行整数累加并回传结果
├─ L191  RemoveHandler()  —  删除键并处理关联请求
├─ L192  AppendHandler()  —  追加字节并通知订阅方
├─ L193  CasHandler()  —  在服务端比较旧值并按条件更新
├─ L194  WatchRankStateHandler()  —  订阅成员状态事件
├─ L195  UnwatchHandler()  —  移除指定订阅
├─ L196  WriteHandler()  —  按偏移写入部分值
├─ L197  HeartbeatHandler()  —  更新连接的最近心跳记录
├─ L198  QueryAliveHandler()  —  返回成员存活信息
├─ L199  ControlHandler()  —  分派 JOIN、LEAVE、ACK 等组命令
├─ L200  HandleControlJoin()  —  解析入组描述并调用 GM 签入
├─ L201  HandleControlExtendMemory()  —  把扩容数据交给 GM 传播
├─ L202  HandleControlLeave()  —  通知 GM 处理成员退出
├─ L203  HandleControlLinkStateResponse()  —  把探测结果交给 GM 更新链路
├─ L204  HandleControlAck()  —  将单项或批量确认交给状态机
├─ L207  GetOutWaitersInLock()  —  持锁取出需移出等待表的请求
├─ L208  WakeupWaiters()  —  向等待者发送完成通知
├─ L211  ReplyWithMessage()  —  用字符串构造响应并回复请求方
├─ L212  ReplyWithMessage()  —  用字节数组构造响应并回复请求方
├─ L214  TimerThreadTask()  —  处理定时任务和等待超时
├─ L215  RankStateTask()  —  处理成员状态变化及通知
├─ L216  CheckerThreadTask()  —  后台检查客户端心跳和失效连接
├─ L217  ParseHeartbeatTimeoutS()  —  读取并校验心跳超时秒数
├─ L218  ParseLinkRetryTimeoutS()  —  解析链路重试超时配置
├─ L219  RestoreFromEtcdIfNeeded()  —  按后端配置恢复 etcd 状态
├─ L220  FindOrInsertRank()  —  查找现有成员或为新成员建立记录
├─ L222  AllocateAndReplyRank()  —  分配 rank 并返回给请求端
├─ L226  FindFreeRankIndex()  —  在成员表中查找可分配位置
├─ L227  PersistWorldSize()  —  将集群规模写入后端
├─ L228  PersistAliveRankIds()  —  持久化当前存活成员列表
├─ L229  RecoverAliveRankIds()  —  从后端读回存活成员
├─ L230  LaunchCleanupThread()  —  启动过期成员清理线程
├─ L231  CleanupStaleRanks()  —  移除恢复期间未重新上线的旧成员
├─ L232  CanReceiveNewLink()  —  判断当前服务状态能否接受新连接
├─ L233  UpdateRecoverState()  —  根据恢复进度更新服务阶段
├─ L234  SendControlToRank()  —  按目标 rank 查找连接并下发控制消息
├─ L314  LookupRankIdByLink()  —  反查连接所属的 rank
└─ L318  HasPersistedRanksOutside()  —  判断已持久化成员是否超出当前范围
~~~

</details>

### `smem_tcp_config_store_server.cpp`

服务端收发 Join、建链回执等控制消息，转给 Group Manager 驱动状态机。集群状态 JSON 会输出角色并跳过被剪枝的连接对。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2068)

~~~text
AccStoreServer
├─ CONTROL_JOIN → Group Manager::CheckIn()
├─ SendControlToRank() → TCP 下发控制命令
└─ GetClusterStatusJson()          输出 rank、角色和链接状态
~~~

<details>
<summary>逐函数说明（75 项，按源码行号）</summary>

~~~text
AccStoreServer
├─ L54   AccStoreServer()  —  按 worldSize 和后端创建 Store 服务
├─ L92   AccStoreServer()  —  用传入的组管理器和后端构造服务
├─ L128  Startup()  —  启动 Store 的通信和后台处理
├─ L198  Shutdown()  —  停止后台任务并释放 Store 通信资源
├─ L243  RegisterBrokenLinkCHandler()  —  注册服务端的断链通知函数
├─ L249  ReceiveMessageHandler()  —  解包请求并按消息类型交给处理函数
├─ L278  CanReceiveNewLink()  —  判断当前服务状态能否接受新连接
├─ L305  UpdateRecoverState()  —  根据恢复进度更新服务阶段
├─ L326  LinkConnectedHandler()  —  记录新建的客户端链路
├─ L398  LinkBrokenHandler()  —  从断开的链路对象取得连接信息并处理
├─ L411  LinkBrokenHandler()  —  按链路编号和断开原因处理失联成员
├─ L520  GetWakeupList()  —  查找键变化后需通知的请求
├─ L536  SetHandler()  —  写入值并通知相关等待者
├─ L573  FindOrInsertRank()  —  查找现有成员或为新成员建立记录
├─ L600  AllocateAndReplyRank()  —  分配 rank 并返回给请求端
├─ L638  FindFreeRankIndex()  —  在成员表中查找可分配位置
├─ L670  GetHandler()  —  返回键值，必要时挂起等待
├─ L741  PrefixGetHandler()  —  按前缀查找并返回匹配项
├─ L778  WatchHandler()  —  登记键变化订阅
├─ L814  AddHandler()  —  执行整数累加并回传结果
├─ L885  RemoveHandler()  —  删除键并处理关联请求
├─ L917  AppendHandler()  —  追加字节并通知订阅方
├─ L961  WriteHandler()  —  按偏移写入部分值
├─ L1042 CasHandler()  —  在服务端比较旧值并按条件更新
├─ L1101 QueryAliveHandler()  —  返回成员存活信息
├─ L1129 WatchRankStateHandler()  —  订阅成员状态事件
├─ L1150 UnwatchHandler()  —  移除指定订阅
├─ L1174 HeartbeatHandler()  —  更新连接的最近心跳记录
├─ L1196 NowMonotonicMs()  —  读取单调时钟的毫秒值
├─ L1201 ClampUnobservableDeltaMs()  —  限制可扣除的不可观测时间不超过实际间隔
├─ L1214 UnobservableDeltaMs()  —  计算本轮不可观测的时间增量
├─ L1223 IsHeartbeatExpired()  —  扣除不可观测时长后判断心跳超时
├─ L1233 GetOutWaitersInLock()  —  持锁取出需移出等待表的请求
├─ L1253 WakeupWaiters()  —  向等待者发送完成通知
├─ L1279 ReplyWithMessage()  —  用字符串构造响应并回复请求方
├─ L1291 ReplyWithMessage()  —  用字节数组构造响应并回复请求方
├─ L1303 TimerThreadTask()  —  处理定时任务和等待超时
├─ L1339 RankStateTask()  —  处理成员状态变化及通知
├─ L1372 ParseHeartbeatTimeoutS()  —  读取并校验心跳超时秒数
├─ L1385 ParseLinkRetryTimeoutS()  —  解析链路重试超时配置
├─ L1399 CheckerThreadTask()  —  后台检查客户端心跳和失效连接
├─ L1514 RestoreFromBackend()  —  从持久化后端恢复集群信息
├─ L1549 GetStatus()  —  读取服务端当前阶段
├─ L1590 UpdateStatus()  —  切换服务端状态
├─ L1615 GetRankIdByLinkId()  —  从连接编号查找对应 rank
├─ L1626 PersistWorldSize()  —  将集群规模写入后端
├─ L1642 PersistAliveRankIds()  —  持久化当前存活成员列表
├─ L1684 HasPersistedRanksOutside()  —  判断已持久化成员是否超出当前范围
├─ L1695 RecoverAliveRankIds()  —  从后端读回存活成员
├─ L1730 LaunchCleanupThread()  —  启动过期成员清理线程
├─ L1783 CleanupStaleRanks()  —  移除恢复期间未重新上线的旧成员
├─ L1838 RestoreFromEtcdIfNeeded()  —  按后端配置恢复 etcd 状态
├─ L1883 HandleControlExtendMemory()  —  把扩容数据交给 GM 传播
├─ L1908 HandleControlJoin()  —  解析入组描述并调用 GM 签入
├─ L1949 HandleControlLeave()  —  通知 GM 处理成员退出
├─ L1983 HandleControlLinkStateResponse()  —  把探测结果交给 GM 更新链路
└─ L1999 HandleControlAck()  —  将单项或批量确认交给状态机

文件级函数
└─ L2025 ControlOpName()  —  将控制操作码转为日志名称

AccStoreServer
├─ L2054 LookupRankIdByLink()  —  反查连接所属的 rank
├─ L2064 ControlHandler()  —  分派 JOIN、LEAVE、ACK 等组命令
└─ L2094 SendControlToRank()  —  按目标 rank 查找连接并下发控制消息

文件级函数
├─ L2116 ServerStateName()  —  格式化服务端阶段
├─ L2134 RankStateName()  —  格式化成员状态
├─ L2146 LinkStateName()  —  格式化链路状态
├─ L2162 AppendUintSetJson()  —  把整数集合写成 JSON 数组
├─ L2190 IsMiddleStateLink()  —  判断链路是否仍处于过渡阶段
├─ L2197 IsPrunedPair()  —  判断该成员对是否被建链策略排除
├─ L2207 ExpectedLinks()  —  计算当前拓扑应有的连接数
├─ L2215 CollectLinkSummary()  —  统计各种链路状态和异常项
├─ L2255 AppendLinkSummaryJson()  —  输出链路汇总指标
├─ L2268 AppendUnstableLinksJson()  —  输出未稳定的连接明细
├─ L2298 AppendHeartbeatJson()  —  输出各成员的心跳信息
└─ L2319 AppendGmRanksJson()  —  输出组管理器记录的成员状态

AccStoreServer
├─ L2353 CaptureClusterStatus()  —  采集成员、连接和心跳的一致视图
└─ L2384 GetClusterStatusJson()  —  导出包含成员及连接状态的 JSON
~~~

</details>

### `smem_group_manager_server.h`

定义 rank 状态、连接状态以及服务端维护的角色和 Provider 集合。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h#L64)

~~~text
SmemGroupManagerServer
├─ RankState                        CHECKED_IN / ACTIVE 等
├─ LinkState                        各方向连接状态
└─ rankRole_ / providerRanks_       角色表与 Provider 池拥有者
~~~

<details>
<summary>逐函数说明（66 项，按源码行号）</summary>

~~~text
SmemGroupManagerServer
├─ L122  SmemGroupManagerServer()  —  初始化成员表和有向链路矩阵
├─ L124  ~SmemGroupManagerServer()  —  停止组管理器的后台任务
├─ L125  SmemGroupManagerServer()  —  禁止复制构造，避免重复持有同一对象的资源
├─ L126  operator=()  —  禁止复制赋值，避免重复持有同一对象的资源
├─ L128  SetSendFunc()  —  安装向目标 rank 下发消息的函数
├─ L133  CheckIn()  —  接收 JOIN，保存成员信息并触发必要的连接交换
├─ L134  ProcessExtendMemory()  —  记录新增切片并通知相关成员
├─ L135  Checkout()  —  让成员退组并安排对端清理
├─ L137  GetAliveRanks()  —  列出仍在组内的有效成员
├─ L146  QueryLinkStates()  —  向在线成员发起链路探测
├─ L155  OnLinkStateResponse()  —  按对端上报修正链路和成员信息
├─ L167  OnControlAck()  —  把控制命令确认应用到对应有向链路
├─ L178  OnLinkBroken()  —  处理成员断链并清理相关状态
├─ L179  MarkRankReconnected()  —  标记成员重连并安排状态核对
├─ L192  GetMaxRanks()  —  取成员表的容量上限
├─ L196  GetStates()  —  读取 rank 状态数组
├─ L201  GetLinks()  —  读取有向链路状态矩阵
├─ L212  GetSnapshot()  —  同时复制成员状态与链路矩阵
├─ L224  GetSnapshot()  —  额外复制链路过渡信息
├─ L237  GetSnapshot()  —  同时保存状态、链路、过渡和角色
├─ L247  RestoreState()  —  用已有矩阵及存活集合恢复成员
├─ L249  RestoreState()  —  仅用成员状态和存活集合恢复
├─ L250  SetRankBase()  —  写入成员基础描述
├─ L251  SetRankExternal()  —  写入成员附加的切片描述
├─ L253  SetRankRole()  —  更新单个成员的角色
├─ L254  GetRankRole()  —  查询指定成员的角色
├─ L256  SetRankRoles()  —  批量恢复角色表
├─ L257  GetRoles()  —  读取当前角色列表
├─ L258  RebuildActiveLinks()  —  根据恢复后的链路表重建活跃索引
├─ L261  SetOnStateChangeCallback()  —  登记状态变化时的持久化等回调
├─ L266  Start()  —  启动状态推进线程和消息发送线程
├─ L267  Stop()  —  停止状态推进和发送并回收两个线程
├─ L270  LinkIndex()  —  将源和目的 rank 映射到矩阵下标
├─ L292  IsStableLinkState()  —  判断链路是否已离开过渡阶段
├─ L294  ShouldLink()  —  排除 Proxy 互连，并按同机、远端及协议层筛选
├─ L295  UpdateRankLinkInfoLocked()  —  持锁解析并更新成员建链元数据
├─ L296  AddActiveLink()  —  把一条链路加入活跃跟踪集合
├─ L297  RemoveActiveLinksForRank()  —  移除指定成员关联的活跃边
├─ L298  DrivePendingTransitions()  —  推进待处理的链路与成员状态
├─ L299  ResetRankState()  —  清除旧成员的角色、链路和过渡记录
├─ L301  ShouldDegradeLink()  —  判断失败或超时是否需要降级
├─ L302  IsTimeout()  —  检查当前过渡是否超过时间限制
├─ L303  HandleLinkExchanging()  —  处理正在交换白名单的链路
├─ L304  HandleLinkExchanged()  —  对白名单交换完成的链路安排连接
├─ L305  HandleLinkConnecting()  —  跟踪建链中的确认、重试和超时
├─ L310  ScanLinkStates()  —  扫描链路，收集下一轮待执行动作
├─ L311  PromoteCheckedInRanks()  —  把满足连接条件的签入成员提升为 ACTIVE
├─ L312  HasEnoughConnectedLinks()  —  检查该 rank 需要的正反向连接是否齐备
├─ L313  RetryIdleLinks()  —  仅为仍需连接的空闲成员对安排重试
├─ L314  EnqueueLinkJobs()  —  把扫描产生的链路作业交给发送队列
├─ L315  TransitionDriverTask()  —  周期驱动过渡、重试与成员激活
├─ L317  UpdateLinkTransitionOnSuccess()  —  成功时推进到下一链路阶段
├─ L319  UpdateLinkTransitionOnFailure()  —  失败时登记重试或回退状态
├─ L322  ApplyAckToLink()  —  按操作码和结果推进指定方向的连接
├─ L324  SendPackedMessage()  —  发送已编码的控制消息
├─ L339  ProcessBatch()  —  把待发任务分组并执行批量发送
├─ L340  SendBatchGroup()  —  按同组操作选择发送路径
├─ L341  SendBatchAddRemove()  —  批发白名单加入或移除消息
├─ L343  SendBatchEstablish()  —  合并下发建链命令
├─ L344  SendBatchQueryLinkState()  —  批量发出状态查询
├─ L345  UpdateLinksAfterBatch()  —  按批次发送结果更新链路状态
├─ L346  EnqueueSend()  —  把单条控制任务放入队列
├─ L347  EnqueueBatchSend()  —  一次加入多条发送任务
├─ L348  SendWorkerTask()  —  后台取出任务并执行实际发送
├─ L349  SendTaskKey()  —  生成发送任务的标识用于区分或合并
└─ L379  UpdateProviderRankLocked()  —  持锁更新 Provider 成员记录
~~~

</details>

### `smem_group_manager_server.cpp`

决定哪些 rank 对需要交换和建链。Proxy–Proxy 从待建链与 Active 条件中一起剔除。Provider 池的判定还依赖导出的 slice 类型。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L392)

~~~text
SmemGroupManagerServer
├─ CheckIn()
│  └─ UpdateProviderRankLocked() → HybmIsHostProviderSlice()
├─ ShouldLink()                    跳过 Proxy–Proxy
├─ PromoteCheckedInRanks()
│  └─ HasEnoughConnectedLinks() → ShouldLink()
└─ Checkout()                      处理离组和链路释放
~~~

<details>
<summary>逐函数说明（59 项，按源码行号）</summary>

~~~text
文件级函数
├─ L55   ReadRankLinkField()  —  按边界读取描述中的建链字段
├─ L65   ParseRankLinkMetadata()  —  解析成员的节点和协议层信息
└─ L116  AckTagName()  —  把 ACK 标签转换为可读名称

SmemGroupManagerServer
├─ L130  SmemGroupManagerServer()  —  初始化成员表和有向链路矩阵
├─ L151  ~SmemGroupManagerServer()  —  停止组管理器的后台任务
├─ L161  GetAliveRanks()  —  列出仍在组内的有效成员
├─ L173  CheckIn()  —  接收 JOIN，保存成员信息并触发必要的连接交换
├─ L258  ProcessExtendMemory()  —  记录新增切片并通知相关成员
├─ L290  MarkRankReconnected()  —  标记成员重连并安排状态核对
├─ L313  ResetRankState()  —  清除旧成员的角色、链路和过渡记录
├─ L346  Checkout()  —  让成员退组并安排对端清理
├─ L375  LinkIndex()  —  将源和目的 rank 映射到矩阵下标
├─ L380  UpdateRankLinkInfoLocked()  —  持锁解析并更新成员建链元数据
├─ L392  ShouldLink()  —  排除 Proxy 互连，并按同机、远端及协议层筛选
├─ L431  QueryLinkStates()  —  向在线成员发起链路探测
├─ L454  OnLinkStateResponse()  —  按对端上报修正链路和成员信息
├─ L537  ShouldDegradeLink()  —  判断失败或超时是否需要降级
├─ L551  IsTimeout()  —  检查当前过渡是否超过时间限制
├─ L556  HandleLinkExchanging()  —  处理正在交换白名单的链路
├─ L570  HandleLinkExchanged()  —  对白名单交换完成的链路安排连接
├─ L584  HandleLinkConnecting()  —  跟踪建链中的确认、重试和超时
├─ L599  ScanLinkStates()  —  扫描链路，收集下一轮待执行动作
├─ L616  PromoteCheckedInRanks()  —  把满足连接条件的签入成员提升为 ACTIVE
├─ L647  HasEnoughConnectedLinks()  —  检查该 rank 需要的正反向连接是否齐备
├─ L673  RetryIdleLinks()  —  仅为仍需连接的空闲成员对安排重试
├─ L708  EnqueueLinkJobs()  —  把扫描产生的链路作业交给发送队列
├─ L729  IsStableLinkState()  —  判断链路是否已离开过渡阶段
├─ L734  RemoveActiveLinksForRank()  —  移除指定成员关联的活跃边
├─ L756  AddActiveLink()  —  把一条链路加入活跃跟踪集合
├─ L768  DrivePendingTransitions()  —  推进待处理的链路与成员状态
├─ L836  OnControlAck()  —  把控制命令确认应用到对应有向链路
├─ L883  ApplyAckToLink()  —  按操作码和结果推进指定方向的连接
├─ L921  OnLinkBroken()  —  处理成员断链并清理相关状态
├─ L949  ProcessBatch()  —  把待发任务分组并执行批量发送
├─ L969  SendBatchAddRemove()  —  批发白名单加入或移除消息
├─ L1009 SendBatchEstablish()  —  合并下发建链命令
├─ L1033 SendBatchQueryLinkState()  —  批量发出状态查询
├─ L1068 SendBatchGroup()  —  按同组操作选择发送路径
├─ L1094 UpdateLinkTransitionOnSuccess()  —  成功时推进到下一链路阶段
├─ L1111 UpdateLinkTransitionOnFailure()  —  失败时登记重试或回退状态
├─ L1126 UpdateLinksAfterBatch()  —  按批次发送结果更新链路状态
├─ L1148 EnqueueSend()  —  把单条控制任务放入队列
├─ L1161 EnqueueBatchSend()  —  一次加入多条发送任务
├─ L1183 SendTaskKey()  —  生成发送任务的标识用于区分或合并
├─ L1191 SendPackedMessage()  —  发送已编码的控制消息
├─ L1200 SendWorkerTask()  —  后台取出任务并执行实际发送
├─ L1222 Start()  —  启动状态推进线程和消息发送线程
├─ L1236 Stop()  —  停止状态推进和发送并回收两个线程
├─ L1252 TransitionDriverTask()  —  周期驱动过渡、重试与成员激活
├─ L1268 RestoreState()  —  从状态表、连接矩阵和存活集合恢复
├─ L1284 RestoreState()  —  只恢复成员状态和存活集合
├─ L1296 SetRankBase()  —  写入成员基础描述
├─ L1305 SetRankExternal()  —  写入成员附加的切片描述
├─ L1315 UpdateProviderRankLocked()  —  持锁更新 Provider 成员记录
├─ L1326 SetRankRole()  —  更新单个成员的角色
├─ L1335 GetRankRole()  —  查询指定成员的角色
├─ L1344 SetRankRoles()  —  批量恢复角色表
├─ L1354 GetRoles()  —  读取当前角色列表
└─ L1360 RebuildActiveLinks()  —  根据恢复后的链路表重建活跃索引
~~~

</details>

### `etcd_state_store.h`

声明启用 etcd 时使用的角色持久化与读取接口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/etcd_state_store.h#L41)

~~~text
EtcdStateStore
├─ PersistRankRoles()
└─ LoadRankRoles()
~~~

<details>
<summary>逐函数说明（29 项，按源码行号）</summary>

~~~text
EtcdStateStore
├─ L31   EtcdStateStore()  —  关联持久化后端和 GM 状态
├─ L32   ~EtcdStateStore()  —  结束链路刷写线程
├─ L34   EtcdStateStore()  —  禁止复制构造，避免重复持有同一对象的资源
├─ L35   operator=()  —  禁止复制赋值，避免重复持有同一对象的资源
├─ L37   PersistStates()  —  序列化成员状态并写入后端
├─ L38   PersistAliveRanks()  —  排序保存存活 rank，空集合时删除键
├─ L39   PersistRankBase()  —  保存单个成员的基本信息
├─ L40   PersistRankExternal()  —  保存成员的附加切片数据
├─ L41   PersistRankRoles()  —  将角色数组整体保存到一个键
├─ L42   DeleteRank()  —  删除成员的基础与扩展记录
├─ L44   FlushLinks()  —  把变更的链路快照写入后端
├─ L45   StartFlushThread()  —  启用周期性链路刷写
├─ L46   StopFlushThread()  —  通知刷写线程停止并回收
├─ L48   LoadStates()  —  读取并解析成员状态
├─ L49   LoadAliveRanks()  —  读回合法的存活 rank
├─ L50   LoadLinks()  —  读回连接矩阵
├─ L51   LoadRankBase()  —  读取指定成员的基本信息
├─ L52   LoadRankExternal()  —  还原成员的多段切片数据
├─ L53   LoadRankRoles()  —  读回成员角色数组
├─ L55   Recover()  —  核对持久化规模并恢复可复用的成员与链路
├─ L57   IsEnabled()  —  判断分布式持久化是否启用
├─ L73   RankBaseKey()  —  生成成员基础记录的键
├─ L74   RankExtKey()  —  生成扩展数据的键
├─ L76   SerializeStates()  —  把 rank 状态编码成字节
├─ L78   DeserializeStates()  —  校验长度并还原成员状态
├─ L81   SerializeRoles()  —  编码角色数组
├─ L83   DeserializeRoles()  —  解析保存的角色数组
├─ L85   SerializeLinks()  —  将链路矩阵编码为可存储数据
└─ L87   DeserializeLinks()  —  还原链路矩阵并检查数据完整性
~~~

</details>

### `etcd_state_store.cpp`

在启用 etcd 状态持久化时保存角色。恢复时把角色还原到相同 rank 索引，使 Proxy–Proxy 剪枝在恢复后依然成立。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/etcd_state_store.cpp#L240)

~~~text
EtcdStateStore
├─ PersistRankRoles()              保存角色与容量
├─ LoadRankRoles()                读取角色快照
└─ 恢复流程 → SmemGroupManagerServer::SetRankRoles()
~~~

<details>
<summary>逐函数说明（28 项，按源码行号）</summary>

~~~text
EtcdStateStore
├─ L23   EtcdStateStore()  —  关联持久化后端和 GM 状态
├─ L25   ~EtcdStateStore()  —  结束链路刷写线程
├─ L33   RankBaseKey()  —  生成成员基础记录的键
├─ L38   RankExtKey()  —  生成扩展数据的键
├─ L43   SerializeStates()  —  把 rank 状态编码成字节
├─ L57   DeserializeStates()  —  校验长度并还原成员状态
├─ L74   SerializeRoles()  —  编码角色数组
├─ L88   DeserializeRoles()  —  解析保存的角色数组
├─ L105  SerializeLinks()  —  将链路矩阵编码为可存储数据
└─ L120  DeserializeLinks()  —  还原链路矩阵并检查数据完整性

文件级函数
└─ L142  PutWithRetry()  —  向后端写值，失败时按策略重试

EtcdStateStore
├─ L157  PersistStates()  —  序列化成员状态并写入后端
├─ L187  PersistAliveRanks()  —  排序保存存活 rank，空集合时删除键
├─ L208  PersistRankBase()  —  保存单个成员的基本信息
├─ L219  PersistRankExternal()  —  保存成员的附加切片数据
├─ L240  PersistRankRoles()  —  将角色数组整体保存到一个键
├─ L253  DeleteRank()  —  删除成员的基础与扩展记录
├─ L263  FlushLinks()  —  把变更的链路快照写入后端
├─ L274  StartFlushThread()  —  启用周期性链路刷写
├─ L301  StopFlushThread()  —  通知刷写线程停止并回收
├─ L309  LoadStates()  —  读取并解析成员状态
├─ L322  LoadAliveRanks()  —  读回合法的存活 rank
├─ L348  LoadLinks()  —  读回连接矩阵
├─ L361  LoadRankBase()  —  读取指定成员的基本信息
├─ L369  LoadRankRoles()  —  读回成员角色数组
└─ L382  LoadRankExternal()  —  还原成员的多段切片数据

文件级函数
└─ L415  LogRestoredRankRoles()  —  记录恢复得到的成员角色

EtcdStateStore
└─ L440  Recover()  —  核对持久化规模并恢复可复用的成员与链路
~~~

</details>

## 4. HYBM Entity、共享池与地址映射

### `hybm_def.h`

定义 HYBM 层的角色、部署模式、独立部署协议掩码和 options。SMEM 推导出的角色由 clusterRole 字段传入。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/include/hybm_def.h#L112)

~~~text
hybm_options
├─ deploymentMode / clusterRole
├─ rankId / rankCount / devId
├─ hostVASpace / maxDRAMSize
└─ bmDataOpType → HYBM_DOP_TYPE_STANDALONE_TRANSPORT_MASK
~~~

本头文件定义 HYBM 使用的数据类型和配置项。使用这些类型的实体操作见下一节。

该文件还定义了三个函数式宏。`HYBM_IMPORT_RANK_ENCODE`（L47）把有效的覆盖 rank 写入标志高 16 位并设置开关，`HYBM_IMPORT_RANK_ENABLED`（L52）检查开关，`HYBM_IMPORT_RANK_DECODE`（L51）从高 16 位取回编号。

### `hybm_big_mem_entry.cpp`

HYBM 的 C API。将 SMEM 发来的创建、预留、导入、映射和建链委托给 entity，并为 Store 提供 Provider slice 识别。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/hybm_big_mem_entry.cpp#L192)

~~~text
HYBM C API
├─ hybm_create_entity() → EntityFactory
├─ hybm_reserve_mem_space() / hybm_alloc_local_memory()
├─ hybm_export() / hybm_import()
├─ hybm_mmap() / hybm_transport_connect()
└─ HybmIsHostProviderSlice()        识别 Provider 池描述
~~~

<details>
<summary>逐函数说明（25 项，按源码行号）</summary>

~~~text
文件级函数
├─ L21   hybm_create_entity()  —  校验选项并通过工厂创建 HYBM 实体
├─ L43   hybm_destroy_entity()  —  从工厂移除实体并清理底层资源
├─ L54   hybm_reserve_mem_space()  —  为实体预留内存地址窗口
├─ L62   hybm_query_mem_space()  —  查询可用于预留的地址
├─ L70   hybm_reserve_mem_space_at()  —  尝试在指定地址建立窗口
├─ L78   hybm_unreserve_mem_space()  —  归还预留的虚拟地址空间
├─ L88   hybm_get_memory_ptr()  —  按内存类型取预留区指针
├─ L95   hybm_get_slice_va()  —  查询切片对应的虚拟地址
├─ L103  hybm_get_slice_size()  —  返回切片字节数
├─ L111  hybm_alloc_local_memory()  —  在指定内存段分配本地切片
├─ L126  hybm_free_local_memory()  —  释放本地分配或注册的切片
├─ L137  hybm_register_local_memory()  —  把已有地址范围登记成切片
├─ L153  hybm_export_info_free()  —  回收导出描述占用的内存
├─ L165  hybm_export()  —  按是否传入切片导出实体或内存描述
├─ L192  hybm_import()  —  导入一批交换信息并返回相应地址
├─ L211  hybm_mmap()  —  触发已导入内存段的映射
├─ L219  hybm_transport_connect()  —  让传输层连接给定 rank 集合
├─ L229  hybm_unmap_rank()  —  撤销指定 rank 的映射
├─ L237  hybm_entity_reach_types()  —  查询到目标 rank 可用的传输类型
├─ L247  HybmIsHostProviderSlice()  —  辨认 Host Provider 的切片描述
├─ L258  HybmQueryDataLinkStates()  —  批量获取实体的数据链路状态
├─ L268  hybm_remove_imported()  —  移除单个对端的导入记录
├─ L278  hybm_remove_all_imported()  —  清空所有对端的导入记录
├─ L286  hybm_set_extra_context()  —  保存调用者附加的上下文
└─ L295  hybm_unmap()  —  撤销实体当前的内存映射
~~~

</details>

### `hybm_entity_factory.h`

按 entity ID 获取或构造默认 entity。Provider 和 Proxy 都通过 MemEntityDefault 实现。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/entity/hybm_entity_factory.h#L32)

~~~text
GetOrCreateEngine()
└─ MemEntityDefault                默认实例类型
~~~

<details>
<summary>逐函数说明（6 项，按源码行号）</summary>

~~~text
MemEntityFactory
├─ L22   Instance()  —  取得全局实体工厂
├─ L29   MemEntityFactory()  —  构造实体工厂
├─ L30   ~MemEntityFactory()  —  释放工厂持有的资源
├─ L33   GetOrCreateEngine()  —  按 ID 查找实体，不存在时创建
├─ L47   FindEngineByPtr()  —  由对外裸指针找回受管实体
└─ L48   RemoveEngine()  —  从工厂中移除实体
~~~

</details>

### `hybm_entity_default.h`

声明实体内的各侧资源和操作入口。通过 Provider 服务与 Proxy 传输管理器分别持有各自的链路资源。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/entity/hybm_entity_default.h#L129)

~~~text
MemEntityDefault
├─ providerServer_ / transportManager_
├─ dramSegment_ / hbmSegment_
└─ IsStandaloneRdmaOnly() / IsStandaloneTransportPath()
~~~

<details>
<summary>逐函数说明（77 项，按源码行号）</summary>

~~~text
SliceExportTransportKey
├─ L55   SliceExportTransportKey()  —  默认初始化空切片 key 和零地址
└─ L56   SliceExportTransportKey()  —  记录切片所属 rank 与地址，初始化空传输 key

MemEntityDefault
├─ L61   MemEntityDefault()  —  保存实体编号和资源状态
├─ L62   ~MemEntityDefault()  —  回收实体，保留尚无法安全释放的资源
├─ L64   Initialize()  —  校验实体选项，初始化内存段、传输管理器和数据算子
├─ L65   UnInitialize()  —  关闭实体并释放其持有的资源
├─ L67   ReserveMemorySpace()  —  使用默认地址策略预留窗口
├─ L68   QueryMemorySpace()  —  查询可供本实体使用的地址范围
├─ L69   ReserveMemorySpaceAt()  —  尝试按调用方指定的地址预留
├─ L70   UnReserveMemorySpace()  —  归还当前预留的地址空间
├─ L71   GetReservedMemoryPtr()  —  按内存类型选取已预留窗口基址
├─ L73   AllocLocalMemory()  —  从对应内存段分配切片并记录句柄
├─ L75   RegisterLocalMemory()  —  把已有业务地址登记为本地切片
├─ L77   FreeLocalMemory()  —  解除本地切片注册并回收相关资源
├─ L79   ExportEntityExchangeInfo()  —  打包实体能力、节点标识和协议端点
├─ L80   ExportSliceExchangeInfo()  —  导出切片位置、长度和传输 key
├─ L81   ImportSliceExchangeInfo()  —  解析切片并分别更新内存段和传输层
├─ L83   ImportEntityExchangeInfo()  —  读入对端实体信息并准备相应协议
├─ L84   RemoveImported()  —  移除指定对端的导入状态
├─ L85   RemoveAllImported()  —  清空导入的成员、切片与相关连接
├─ L87   SetExtraContext()  —  记录上层传入的扩展上下文
├─ L89   Mmap()  —  落实导入区间的映射并准备访问路径
├─ L90   Unmap()  —  撤销当前实体的映射
├─ L92   CopyData()  —  按角色和地址选择 Provider 迁移或普通数据算子
├─ L94   BatchCopyData()  —  按地址和协议组织批次，分发到 Provider 或数据算子
├─ L96   PrepareDeviceGather()  —  按布局预备设备侧聚集资源
├─ L97   DeviceGather()  —  发起设备侧聚集操作
├─ L99   PrepareDeviceCopy()  —  按规模预建设备侧拷贝资源
├─ L100  DeviceCopy()  —  执行已准备的设备侧拷贝
├─ L101  Wait()  —  等待异步拷贝完成
├─ L103  SdmaReaches()  —  检查到目标 rank 的 SDMA 可达性
├─ L104  CanReachDataOperators()  —  计算指定对端可使用的数据算子
├─ L105  QueryDataLinkStates()  —  汇总数据面到各 rank 的实际连通状态
├─ L106  GetSliceVa()  —  按切片和标志返回对应地址
├─ L107  GetSliceSize()  —  返回切片的有效长度
├─ L108  ConnectTransport()  —  按角色与传输路径连接目标集合
├─ L109  UnmapRank()  —  解除单个对端的映射并清除相关状态
├─ L112  CheckOptions()  —  校验实体容量、部署角色及协议组合
├─ L113  ReserveMemorySpace()  —  根据可选起始地址安排 HBM 和 DRAM 窗口布局
├─ L114  LoadExtendLibrary()  —  加载当前路径依赖的扩展库
├─ L115  UpdateHybmDeviceInfo()  —  刷新 HYBM 设备信息
├─ L116  SetHybmDeviceInfo()  —  写入设备侧所需的 HYBM 信息
├─ L117  ResolveSliceTransportKey()  —  从注册信息或 Provider 服务取得切片 key
├─ L119  PrepareDeviceProviderLinks()  —  准备设备协议访问 Provider 所需的链路
├─ L120  CanPrepareTransportPeer()  —  过滤不需要由传输层准备的成员
├─ L121  InitProviderService()  —  按协议创建服务、注册池并启动监听或通道
├─ L122  ImportForTransport()  —  把对端交换描述转换为传输准备参数
├─ L123  LocalPhyDevId()  —  查询本端物理设备编号
├─ L124  ImportForSegment()  —  把对端切片描述分发给对应内存段
├─ L126  LocateAddrAndRank()  —  定位地址的内存类别和所属 rank
├─ L128  IsLocalCopyAddress()  —  判断地址是否能按本地路径拷贝
├─ L129  IsStandaloneRdmaOnly()  —  识别独立部署的纯 RDMA 组合
├─ L130  IsStandaloneTransportPath()  —  判断本次访问是否采用独立部署传输路径
├─ L132  InitSegment()  —  按配置初始化 HBM 和 DRAM 段
├─ L133  InitHbmSegment()  —  选择并建立设备内存段
├─ L134  InitDramSegment()  —  为 Host 内存选择并初始化段实现
├─ L135  InitTransManager()  —  按协议和角色选择传输管理器
├─ L136  InitDataOperator()  —  创建拷贝所需的数据算子
├─ L137  PruneUnreachableSdma()  —  剔除实际无法使用 SDMA 的路径
├─ L138  IsStandaloneShmUrmaEnabled()  —  检查是否启用独立部署的 SHM 与 URMA 组合
├─ L139  ConnectProviderPeers()  —  为 Provider 间通信连接对端
├─ L140  ConnectTransportRanks()  —  逐个处理需要传输层连接的 rank
├─ L141  PrepareProviderPeerOptions()  —  整理 Provider 对端的端点和内存 key
├─ L143  IsImportedProvider()  —  判断该 rank 是否为已导入的 Provider
├─ L144  RemoveProviderRanks()  —  从 Provider 服务移除离开成员
├─ L145  QueryProviderLinkStates()  —  查询 Provider 视角下的链路状态
├─ L146  ProviderReachTypes()  —  返回 Provider 可达的协议类型
├─ L147  ReleaseProviderTransport()  —  停止 Provider 通信并确认能否释放资源
├─ L148  GetUrmaProvider()  —  取得当前实体的 URMA Provider 服务
├─ L149  ProviderCopyOptions()  —  合并 DRAM 段、对端客户端、流和标志
├─ L150  InitTagManager()  —  初始化实体使用的标签管理器
├─ L151  RetainHostMemory()  —  持有托管 Host 分配的所有权，防止提前释放
├─ L153  ReleaseResources()  —  按依赖顺序释放传输、算子与内存段
├─ L154  SetThreadAclDevice()  —  为当前线程设置 ACL 设备
├─ L155  ImportForTransportManager()  —  把已解析的对端信息交给传输管理器
├─ L156  ImportForTransportPrecheck()  —  在传输导入前检查描述和前置状态
└─ L159  ImportForLayerProtocols()  —  按拓扑层筛选并导入对端协议配置
~~~

</details>

### `hybm_entity_default.cpp`

这里把角色落实为资源。Provider 建池后注册整块内存并发布控制地址，Proxy 打开带 isProxy 的组合传输。导入时区分映射过的同机池和需要网络连接的池。URMA Provider 之间另有同步 G2G 路径。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/entity/hybm_entity_default.cpp#L2023)

~~~text
MemEntityDefault
├─ Initialize() → InitSegment() / InitTransManager() / InitDataOperator()
│  ├─ InitProviderService()        Provider：选择协议服务
│  └─ → ComposeTransportManager    Proxy：按 isProxy 打开 transport
├─ ReserveMemorySpace() → ProviderService::RegisterMemory() / Start()
├─ ExportEntityExchangeInfo()      在 nic 字段公布 Provider 控制地址
├─ ImportSliceExchangeInfo()
│  ├─ ImportForSegment()          先导入池或普通 slice
│  └─ PrepareDeviceProviderLinks() 把控制 URL 和池 GVA 交给 transport
├─ ConnectTransport()
│  ├─ ConnectTransportRanks()     Proxy 连需要网络路径的 Provider
│  └─ ConnectProviderPeers()      URMA Provider 间连接
├─ BatchCopyData() → BuildCopyGroupMaps() / HostComposeDataOp
└─ ReleaseProviderTransport()      清理 Provider 传输资源
~~~

<details>
<summary>逐函数说明（88 项，按源码行号）</summary>

~~~text
文件级函数
└─ L58   RetainUnreleasedTransport()  —  延长未完成清理的设备资源及其后备内存寿命

MemEntityDefault
├─ L67   MemEntityDefault()  —  保存实体编号和资源状态
├─ L69   ~MemEntityDefault()  —  回收实体，保留尚无法安全释放的资源
├─ L74   InitTagManager()  —  初始化实体使用的标签管理器
├─ L101  Initialize()  —  校验实体选项，初始化内存段、传输管理器和数据算子
├─ L130  UnInitialize()  —  关闭实体并释放其持有的资源
├─ L135  QueryMemorySpace()  —  查询可供本实体使用的地址范围
├─ L142  ReserveMemorySpaceAt()  —  尝试按调用方指定的地址预留
├─ L151  ReserveMemorySpace()  —  以地址 0 进入默认预留流程
├─ L156  ReserveMemorySpace()  —  根据可选起始地址安排 HBM 和 DRAM 窗口布局
├─ L233  UnReserveMemorySpace()  —  归还当前预留的地址空间
├─ L270  AllocLocalMemory()  —  从对应内存段分配切片并记录句柄
├─ L329  RetainHostMemory()  —  持有托管 Host 分配的所有权，防止提前释放
├─ L347  RegisterLocalMemory()  —  把已有业务地址登记为本地切片
└─ L399  FreeLocalMemory()  —  解除本地切片注册并回收相关资源

文件级函数
└─ L446  GetSliceAddrByFlags()  —  按标志选择切片返回的地址类型

MemEntityDefault
├─ L458  GetSliceVa()  —  按切片和标志返回对应地址
├─ L475  GetSliceSize()  —  返回切片的有效长度
└─ L488  LocalPhyDevId()  —  查询本端物理设备编号

文件级函数
├─ L501  ProviderDeviceIds()  —  枚举 Provider 要使用的设备号
├─ L519  AppendEntityExportInfo()  —  将实体公共信息追加到交换缓冲区
├─ L534  ReadEntityExportInfo()  —  从交换缓冲区提取实体描述
├─ L549  AppendSliceTransportKey()  —  将切片传输 key 写入交换数据
└─ L557  ReadSliceTransportKey()  —  读回并检查切片传输 key

MemEntityDefault
├─ L566  ExportEntityExchangeInfo()  —  打包实体能力、节点标识和协议端点
├─ L639  ResolveSliceTransportKey()  —  从注册信息或 Provider 服务取得切片 key
├─ L666  ExportSliceExchangeInfo()  —  导出切片位置、长度和传输 key
├─ L730  ImportForSegment()  —  把对端切片描述分发给对应内存段
├─ L813  PrepareDeviceProviderLinks()  —  准备设备协议访问 Provider 所需的链路
├─ L841  ImportSliceExchangeInfo()  —  解析切片并分别更新内存段和传输层
├─ L894  ImportForLayerProtocols()  —  按拓扑层筛选并导入对端协议配置
├─ L926  ConnectTransport()  —  按角色与传输路径连接目标集合
├─ L943  ConnectTransportRanks()  —  逐个处理需要传输层连接的 rank
├─ L966  CanPrepareTransportPeer()  —  过滤不需要由传输层准备的成员
├─ L976  ConnectProviderPeers()  —  为 Provider 间通信连接对端
├─ L1029 PrepareProviderPeerOptions()  —  整理 Provider 对端的端点和内存 key
├─ L1063 ImportForTransportManager()  —  把已解析的对端信息交给传输管理器
├─ L1100 ImportEntityExchangeInfo()  —  读入对端实体信息并准备相应协议
├─ L1157 SetExtraContext()  —  记录上层传入的扩展上下文
├─ L1182 Unmap()  —  撤销当前实体的映射
├─ L1197 Mmap()  —  落实导入区间的映射并准备访问路径
├─ L1229 IsImportedProvider()  —  判断该 rank 是否为已导入的 Provider
├─ L1235 UnmapRank()  —  解除单个对端的映射并清除相关状态
├─ L1274 RemoveProviderRanks()  —  从 Provider 服务移除离开成员
└─ L1288 RemoveImported()  —  移除指定对端的导入状态

文件级函数
└─ L1351 InitGvaWindowResolver()  —  用实体地址布局初始化 GVA 解析器

MemEntityDefault
├─ L1362 IsLocalCopyAddress()  —  判断地址是否能按本地路径拷贝
├─ L1374 IsStandaloneRdmaOnly()  —  识别独立部署的纯 RDMA 组合
└─ L1382 IsStandaloneTransportPath()  —  判断本次访问是否采用独立部署传输路径

文件级函数
├─ L1387 ResolveHostShmPolicy()  —  判定单笔拷贝能否使用 Host SHM
└─ L1392 ResolveBatchHostShmPolicy()  —  为一批地址确定 Host SHM 处理方式

MemEntityDefault
├─ L1397 RemoveAllImported()  —  清空导入的成员、切片与相关连接
├─ L1424 GetUrmaProvider()  —  取得当前实体的 URMA Provider 服务
├─ L1431 ProviderCopyOptions()  —  合并 DRAM 段、对端客户端、流和标志
├─ L1437 CopyData()  —  按角色和地址选择 Provider 迁移或普通数据算子
├─ L1485 BatchCopyData()  —  按地址和协议组织批次，分发到 Provider 或数据算子
├─ L1584 PrepareDeviceGather()  —  按布局预备设备侧聚集资源
├─ L1593 DeviceGather()  —  发起设备侧聚集操作
├─ L1602 PrepareDeviceCopy()  —  按规模预建设备侧拷贝资源
├─ L1612 DeviceCopy()  —  执行已准备的设备侧拷贝
└─ L1622 Wait()  —  等待异步拷贝完成

文件级函数
├─ L1635 CheckStandaloneOptions()  —  校验独立部署的角色、容量和协议约束
└─ L1650 CheckHostShmOptions()  —  检查 Host 共享内存模式所需的参数

MemEntityDefault
├─ L1669 CheckOptions()  —  校验实体容量、部署角色及协议组合
├─ L1721 LoadExtendLibrary()  —  加载当前路径依赖的扩展库
├─ L1770 UpdateHybmDeviceInfo()  —  刷新 HYBM 设备信息
└─ L1790 SetHybmDeviceInfo()  —  写入设备侧所需的 HYBM 信息

文件级函数
└─ L1806 HasImportedTransportKey()  —  判断导入数据是否带有效传输 key

MemEntityDefault
├─ L1812 ImportForTransportPrecheck()  —  在传输导入前检查描述和前置状态
├─ L1854 ImportForTransport()  —  把对端交换描述转换为传输准备参数
├─ L1895 LocateAddrAndRank()  —  定位地址的内存类别和所属 rank
├─ L1920 InitSegment()  —  按配置初始化 HBM 和 DRAM 段
├─ L1942 InitHbmSegment()  —  选择并建立设备内存段
├─ L1983 InitDramSegment()  —  为 Host 内存选择并初始化段实现
├─ L2023 InitProviderService()  —  按协议创建服务、注册池并启动监听或通道
├─ L2047 InitTransManager()  —  按协议和角色选择传输管理器
├─ L2117 InitDataOperator()  —  创建拷贝所需的数据算子
├─ L2151 PruneUnreachableSdma()  —  剔除实际无法使用 SDMA 的路径
├─ L2163 IsStandaloneShmUrmaEnabled()  —  检查是否启用独立部署的 SHM 与 URMA 组合
├─ L2170 SdmaReaches()  —  检查到目标 rank 的 SDMA 可达性
├─ L2183 QueryProviderLinkStates()  —  查询 Provider 视角下的链路状态
├─ L2204 ProviderReachTypes()  —  返回 Provider 可达的协议类型
├─ L2220 QueryDataLinkStates()  —  汇总数据面到各 rank 的实际连通状态
├─ L2248 CanReachDataOperators()  —  计算指定对端可使用的数据算子
├─ L2287 GetReservedMemoryPtr()  —  按内存类型选取已预留窗口基址
├─ L2300 SetThreadAclDevice()  —  为当前线程设置 ACL 设备
├─ L2316 ReleaseProviderTransport()  —  停止 Provider 通信并确认能否释放资源
└─ L2345 ReleaseResources()  —  按依赖顺序释放传输、算子与内存段
~~~

</details>

### `hybm_mem_common.h`

定义 HYBM_DRAM_PROVIDER 等段类型和 segment 参数。还提供按本地池容量推导角色的内部入口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/mm/hybm_mem_common.h#L34)

~~~text
内存段公共定义
├─ HYBM_DRAM_PROVIDER              Provider 池描述类型
├─ MemSegmentOptions               传给内存段的参数
└─ ResolveHostComboRole()          读取显式角色或由容量推导
~~~

<details>
<summary>逐函数说明（1 项，按源码行号）</summary>

~~~text
文件级函数
└─ L74   ResolveHostComboRole()  —  根据 Host 组合配置推导 Provider、Proxy 或普通角色
~~~

</details>

### `hybm_mem_segment.h`

声明 segment 公共操作。entity 用同一组接口创建、预留、导入和映射不同种类的段。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/mm/hybm_mem_segment.h#L84)

~~~text
MemSegment
├─ Create() / SelectDramSegmentKind()
├─ ReserveMemorySpace() / AllocLocalMemory()
└─ Import() / Mmap()
~~~

<details>
<summary>逐函数说明（42 项，按源码行号）</summary>

~~~text
MemSliceStatus
├─ L41   MemSliceStatus()  —  保存切片，关联句柄置空
└─ L42   MemSliceStatus()  —  同时保存切片及外部句柄

MemSegment
├─ L49   Create()  —  根据配置选择并创建内存段
├─ L51   SelectDramSegmentKind()  —  按配置选择 DRAM 内存段实现
├─ L52   IsVmmSupported()  —  检查当前环境是否支持虚拟内存管理
├─ L57   AllocateHostMemory()  —  申请并登记可托管的 Host 内存
├─ L58   FreeHostMemory()  —  释放指定的 Host 分配
├─ L61   RetainHostMemory()  —  持有托管 Host 分配的所有权，防止提前释放
├─ L64   MemSegment()  —  保存内存段的配置和地址布局
├─ L65   ~MemSegment()  —  释放内存段的公共资源
├─ L67   ValidateOptions()  —  校验段类型、对齐和容量边界
├─ L69   ReserveMemorySpace()  —  预留各类内存段的地址窗口
├─ L71   UnReserveMemorySpace()  —  归还当前预留的地址空间
├─ L73   AllocLocalMemory()  —  从对应内存段分配切片并记录句柄
├─ L75   RegisterMemory()  —  把外部内存作为切片加入段管理
├─ L77   ReleaseSliceMemory()  —  移除切片及地址登记，按需注销设备映射
├─ L79   Export()  —  导出整个段的交换描述
├─ L81   Export()  —  仅导出传入切片的描述
├─ L83   GetExportSliceSize()  —  查询单个切片导出描述所需长度
├─ L96   Import()  —  解析并缓存对端的内存描述
├─ L99   RemoveImported()  —  移除指定对端的导入状态
├─ L105  Mmap()  —  落实导入区间的映射并准备访问路径
├─ L111  Unmap()  —  撤销当前实体的映射
├─ L118  GetMemSlice()  —  按切片 ID 查找已登记的切片
├─ L120  MemoryInRange()  —  检查完整地址区间是否在段内
├─ L126  IsLocalRange()  —  基类默认不将区间判为本地
├─ L133  GetMemoryType()  —  返回当前段对应的内存类型
├─ L135  CheckSdmaReaches()  —  检查对端是否可以经 SDMA 访问
├─ L137  InitDeviceInfo()  —  采集本端设备及拓扑信息
├─ L139  RegisterMemCommon()  —  执行注册共用的切片构造与地址登记
├─ L143  ResolveRemoteGva()  —  基类未实现远端 GVA 解析，返回 false
├─ L153  FindRemoteRankByVa()  —  按地址查找远端 rank
├─ L173  GetGvaBase()  —  取得整个 GVA 区域基址
├─ L178  GetGvaWindowSize()  —  读取单 rank 的窗口跨度
├─ L183  GetGvaTotalSize()  —  返回所有 rank 的总预留长度
├─ L188  SetReserveAddress()  —  设置期望的预留起始地址
├─ L194  CanLocalHostReaches()  —  根据节点信息判断能否本机访问
├─ L195  CanSdmaReaches()  —  依据设备拓扑判定 SDMA 可达性
├─ L196  GetLocalPhysicalInfo()  —  读取本机物理拓扑信息
├─ L199  FillSysBootIdInfo()  —  采集系统启动标识用于识别节点
├─ L200  EnableRemotePeerAccess()  —  为可达的远端设备启用 peer 访问
└─ L223  ResetDeviceInfoInChild()  —  子进程中清除继承的设备状态
~~~

</details>

### `hybm_mem_segment.cpp`

决定 DRAM segment 类型。独立部署的 DRAM 走 ConnBased，包括协议位里带 HOST_SHM 的配置。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/mm/hybm_mem_segment.cpp#L155)

~~~text
MemSegment
├─ Create()
└─ SelectDramSegmentKind()
   └─ STANDALONE → DramSegmentKind::ConnBased
~~~

<details>
<summary>逐函数说明（17 项，按源码行号）</summary>

~~~text
HostAllocation
└─ L48   ~HostAllocation()  —  析构时回收托管 Host 分配

文件级函数
└─ L80   AllocateHostSegment()  —  按内存策略申请一段 Host 空间

MemSegment
├─ L124  ResetDeviceInfoInChild()  —  子进程中清除继承的设备状态
├─ L139  IsVmmSupported()  —  检查当前环境是否支持虚拟内存管理
├─ L155  SelectDramSegmentKind()  —  按配置选择 DRAM 内存段实现
├─ L176  Create()  —  初始化设备及 VA 管理器，按配置选择并创建内存段
├─ L238  AllocateHostMemory()  —  申请并登记可托管的 Host 内存
├─ L271  FreeHostMemory()  —  释放指定的 Host 分配
├─ L289  RetainHostMemory()  —  持有托管 Host 分配的所有权，防止提前释放
├─ L312  CheckSdmaReaches()  —  默认段不声明 SDMA 可达
├─ L317  RegisterMemCommon()  —  执行注册共用的切片构造与地址登记
├─ L378  InitDeviceInfo()  —  采集本端设备及拓扑信息
├─ L475  CanLocalHostReaches()  —  根据节点信息判断能否本机访问
├─ L483  CanSdmaReaches()  —  依据设备拓扑判定 SDMA 可达性
├─ L497  GetLocalPhysicalInfo()  —  读取本机物理拓扑信息
├─ L504  FillSysBootIdInfo()  —  采集系统启动标识用于识别节点
└─ L515  EnableRemotePeerAccess()  —  为可达的远端设备启用 peer 访问
~~~

</details>

### `hybm_conn_based_segment.h`

定义 Provider 池的导出结构、地址归属和同机共享内存条件。纯 Device RDMA 即使同机也走设备传输。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/mm/hybm_conn_based_segment.h#L33)

~~~text
HostExportInfo
├─ rankId / gva / size / memSegType
└─ identity / shmMode / memfdPid / memfdFd
HybmConnBasedSegment
├─ IsSameNode() / IsSameNodeRdmaPath() / IsSameNodeShmPath()
└─ AddressScope                     本地池、远端池等地址归属
~~~

<details>
<summary>逐函数说明（76 项，按源码行号）</summary>

~~~text
HybmConnBasedSegment
├─ L60   HybmConnBasedSegment()  —  初始化基于连接的 Host 段和角色状态
├─ L64   ~HybmConnBasedSegment()  —  回收映射、文件描述符和段资源
├─ L69   ValidateOptions()  —  校验段类型、对齐和容量边界
├─ L70   ResolveStandaloneClusterRole()  —  从配置确定独立部署的集群角色
├─ L71   ValidateStandaloneClusterConstraints()  —  拒绝角色和本地容量不匹配的配置
├─ L72   ReserveMemorySpace()  —  预留各类内存段的地址窗口
├─ L73   UnReserveMemorySpace()  —  归还当前预留的地址空间
├─ L74   AllocLocalMemory()  —  从对应内存段分配切片并记录句柄
├─ L75   Export()  —  整段导出直接返回成功，实际描述由切片导出
├─ L76   Export()  —  校验切片归属并编码 Host 池描述
├─ L77   Import()  —  解析并缓存对端的内存描述
├─ L79   Mmap()  —  落实导入区间的映射并准备访问路径
├─ L80   Unmap()  —  撤销当前实体的映射
├─ L81   GetMemSlice()  —  按切片 ID 查找已登记的切片
├─ L82   MemoryInRange()  —  检查完整地址区间是否在段内
├─ L83   IsLocalRange()  —  判断该区间是否属于本地内存
├─ L84   RemoveImported()  —  移除指定对端的导入状态
├─ L85   RegisterMemory()  —  把外部内存作为切片加入段管理
├─ L86   ReleaseSliceMemory()  —  移除切片及地址登记，按需注销设备映射
├─ L87   GetExportSliceSize()  —  查询单个切片导出描述所需长度
├─ L88   GetMemoryType()  —  返回当前段对应的内存类型
├─ L94   FreeMemory()  —  释放切片和预留窗口
├─ L95   PrepareShareMemoryFd()  —  准备共享文件并按所需容量扩展
├─ L96   MapSlice()  —  把切片映射到目标虚拟区间
├─ L98   LvaShmReservePhysicalMemory()  —  逐大页触碰映射，落实物理页分配
├─ L99   AllocMemory()  —  按当前角色和内存策略建立后备内存
├─ L100  FreeAllocatedMemory()  —  回收先前分配的后备区
├─ L104  GetProviderShmFilePath()  —  依据节点身份计算共享池文件位置
├─ L105  MapProviderShm()  —  把 Provider 共享池映射到预留区
├─ L106  AcquireProviderShm()  —  获取用于本机供池的共享内存资源
├─ L107  OpenAndLockLocalShm()  —  打开本地共享文件并取得排他保护
└─ L108  CleanupStaleLocalShm()  —  识别并清理遗留的共享池文件

ProviderShmFile
├─ L116  ProviderShmFile()  —  管理共享文件的描述符和所有权
├─ L117  ~ProviderShmFile()  —  退出作用域时关闭共享池文件
├─ L118  ProviderShmFile()  —  禁止复制构造，避免重复持有同一对象的资源
└─ L119  operator=()  —  禁止复制赋值，避免重复持有同一对象的资源

HybmConnBasedSegment
├─ L121  ImportProviderPools()  —  逐个处理 Provider 池，区分本机和网络访问
├─ L122  RemoveProviderGva()  —  删除对应 Provider 的 GVA 记录
├─ L123  PreOpenLocalProviderShm()  —  在正式导入前尝试打开同机池
├─ L124  ImportHostProvider()  —  导入一个 Provider 的池与地址信息
├─ L126  MapLocalProviderShmInternal()  —  完成同机池的实际映射和地址登记
├─ L127  RegisterLocalShmForUrma()  —  按设备条件为 URMA 注册已映射的 Host 区间
├─ L128  VerifyMappedProviderShm()  —  核对已映射共享池与当前文件身份
├─ L129  OpenProviderShm()  —  打开 Provider 的共享池资源
├─ L130  OpenProviderShmWithRetry()  —  池尚未就绪时重试打开
├─ L131  OpenLocalProviderShm()  —  为本机 Provider 打开共享对象
├─ L132  OpenLocalProviderPool()  —  按共享文件或 memfd 选择打开方式
├─ L133  GetLocalProviderPoolPath()  —  解析同机 Provider 池的路径
├─ L134  MapProviderShmAt()  —  在指定基址映射共享文件
├─ L135  UnmapLocalProviderRegionAsReserved()  —  撤销本机映射并恢复原预留窗口
├─ L136  CloseImportedShmFd()  —  关闭导入阶段持有的文件描述符
├─ L137  TeardownLocalProviderShm()  —  撤销本地池映射及关联注册
├─ L138  UnlinkProviderShmFile()  —  删除 Provider 持有的共享文件名
├─ L140  DeserializeHostInfos()  —  把交换数据解码为 Host 切片信息
├─ L145  IsHostCombo()  —  检查是否启用 Host 组合模式
├─ L149  IsHostProvider()  —  判断当前段是否属于供池端
├─ L153  IsHostProxy()  —  判断当前段是否属于代理端
├─ L159  IsSameNodeRdmaPath()  —  识别同节点仍走 RDMA 的情况
├─ L165  IsSameNode()  —  比较完整节点身份以判定同机
├─ L169  IsSameNodeShmPath()  —  判断当前对端可否使用同机 SHM
├─ L173  GetHostShmBase()  —  取本地共享区基址
├─ L177  GetHostShmSize()  —  取本地共享区长度
├─ L181  GetLocalProviderRank()  —  查询映射到本机的 Provider 编号
├─ L186  TryLocalUrmaBatch()  —  尝试把同机池批次转换到 URMA 本地地址
├─ L188  GetAddressScope()  —  判断地址位于本机、远端还是未知区域
├─ L189  ClassifyGvaBatch()  —  一次分类一批 GVA，减少重复查找
├─ L190  GetImportedProviders()  —  枚举已导入的 Provider
├─ L195  HasImportedProvider()  —  检查指定 Provider 是否已导入
├─ L200  GetProviderGvaBase()  —  按 Provider 编号查询全局池基址
├─ L206  ClassifyGvaLocked()  —  持锁查找 GVA 落在哪个池或窗口
├─ L210  LocalProviderMapped()  —  确认本机 Provider 的共享映射是否有效
├─ L216  IsProviderMemfd()  —  判断本端池是否采用 memfd
├─ L221  GetProviderMemfdFd()  —  取本端池对应的 memfd 描述符
├─ L225  CreateProviderMemfd()  —  为提供端创建匿名大页文件
├─ L226  IsProviderMemfdImport()  —  判断导入描述是否指向 memfd
└─ L230  OpenProviderMemfd()  —  从导出的进程文件句柄打开 memfd
~~~

</details>

### `hybm_conn_based_segment.cpp`

预留 GVA 窗口、分配及导出 Provider 本地 slice。Proxy 保留地址窗口并导入 Provider 池条目。同机能否建立本地映射由后续的池导入路径判断。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L121)

~~~text
HybmConnBasedSegment
├─ ReserveMemorySpace()
│  ├─ → HybmVaManager::AllocReserveGva()
│  └─ Provider → MapProviderShm()
├─ AllocLocalMemory() / Export()   生成带 Provider 段类型的描述
├─ Import()
│  ├─ Provider → ImportProviderPools()
│  └─ Proxy → PreOpenLocalProviderShm() / ImportHostProvider()
└─ Mmap() / RemoveImported()
~~~

<details>
<summary>逐函数说明（28 项，按源码行号）</summary>

~~~text
HybmConnBasedSegment
└─ L41   ValidateOptions()  —  校验段类型、对齐和容量边界

文件级函数
└─ L76   StandaloneRoleSizeConflict()  —  检查 Provider 或 Proxy 的角色与本地容量是否冲突

HybmConnBasedSegment
├─ L81   ValidateStandaloneClusterConstraints()  —  拒绝角色和本地容量不匹配的配置
├─ L104  ResolveStandaloneClusterRole()  —  从配置确定独立部署的集群角色
├─ L121  ReserveMemorySpace()  —  预留各类内存段的地址窗口
├─ L182  UnReserveMemorySpace()  —  归还当前预留的地址空间
├─ L189  LvaShmReservePhysicalMemory()  —  逐大页触碰映射，落实物理页分配
├─ L204  AllocLocalMemory()  —  从对应内存段分配切片并记录句柄
├─ L274  Export()  —  校验切片归属并编码 Host 池描述
├─ L320  Export()  —  整段导出不写数据，直接返回成功
├─ L326  GetMemSlice()  —  按切片 ID 查找已登记的切片
├─ L350  DeserializeHostInfos()  —  把交换数据解码为 Host 切片信息
├─ L366  Import()  —  解析并缓存对端的内存描述
├─ L416  ImportProviderPools()  —  逐个处理 Provider 池，区分本机和网络访问
├─ L441  Mmap()  —  落实导入区间的映射并准备访问路径
├─ L491  RemoveProviderGva()  —  删除对应 Provider 的 GVA 记录
├─ L501  Unmap()  —  撤销当前实体的映射
├─ L518  MemoryInRange()  —  检查完整地址区间是否在段内
├─ L531  IsLocalRange()  —  判断该区间是否属于本地内存
├─ L542  FreeMemory()  —  释放切片和预留窗口
├─ L588  PrepareShareMemoryFd()  —  准备共享文件并按所需容量扩展
├─ L615  MapSlice()  —  把切片映射到目标虚拟区间
├─ L676  AllocMemory()  —  按当前角色和内存策略建立后备内存
├─ L724  RemoveImported()  —  移除指定对端的导入状态
├─ L774  RegisterMemory()  —  把外部内存作为切片加入段管理
├─ L782  ReleaseSliceMemory()  —  移除切片及地址登记，按需注销设备映射
├─ L822  FreeAllocatedMemory()  —  回收先前分配的后备区
└─ L844  GetExportSliceSize()  —  查询单个切片导出描述所需长度
~~~

</details>

### `hybm_conn_based_provider.cpp`

实现真实池的创建，以及 Proxy 导入同机池。优先尝试大页 memfd，失败回退具名文件。Proxy 映射共享 fd 后登记 GVA 到本进程 Host VA 的对应关系。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L479)

~~~text
HybmConnBasedSegment 的 Provider 池实现
├─ MapProviderShm()
│  ├─ CreateProviderMemfd()        匿名大页池
│  └─ AcquireProviderShm()         具名文件回退
├─ ImportHostProvider()
│  └─ MapLocalProviderShmInternal()
│     ├─ OpenLocalProviderPool()   已预打开时直接复用 fd
│     ├─ MapProviderShmAt() → HybmVaManager::AddVaInfo()
│     └─ RegisterLocalShmForUrma()  A5 URMA 本地映射注册给设备
├─ ClassifyGvaBatch()              判断池地址的本地或远端归属
└─ TeardownLocalProviderShm()       解除本地映射
~~~

<details>
<summary>逐函数说明（30 项，按源码行号）</summary>

~~~text
文件级函数
└─ L57   ReleaseProviderMapping()  —  解除 Provider 池映射并回收登记状态

HybmConnBasedSegment
├─ L76   GetProviderShmFilePath()  —  依据节点身份计算共享池文件位置
└─ L86   OpenProviderShm()  —  打开 Provider 的共享池资源

文件级函数
└─ L123  GetProviderMemfdPath()  —  构造访问提供端 memfd 的进程文件路径

HybmConnBasedSegment
├─ L129  OpenProviderMemfd()  —  从导出的进程文件句柄打开 memfd
├─ L161  OpenProviderShmWithRetry()  —  池尚未就绪时重试打开
├─ L193  OpenLocalProviderShm()  —  为本机 Provider 打开共享对象
├─ L230  OpenLocalProviderPool()  —  按共享文件或 memfd 选择打开方式
├─ L238  GetLocalProviderPoolPath()  —  解析同机 Provider 池的路径
├─ L247  UnlinkProviderShmFile()  —  删除 Provider 持有的共享文件名
├─ L259  MapProviderShmAt()  —  在指定基址映射共享文件
├─ L270  TryLocalUrmaBatch()  —  尝试把同机池批次转换到 URMA 本地地址
├─ L322  UnmapLocalProviderRegionAsReserved()  —  撤销本机映射并恢复原预留窗口
├─ L347  CloseImportedShmFd()  —  关闭导入阶段持有的文件描述符
├─ L356  TeardownLocalProviderShm()  —  撤销本地池映射及关联注册
└─ L369  PreOpenLocalProviderShm()  —  在正式导入前尝试打开同机池

ProviderShmFile
└─ L386  ~ProviderShmFile()  —  退出作用域时关闭共享池文件

HybmConnBasedSegment
├─ L396  ImportHostProvider()  —  导入一个 Provider 的池与地址信息
├─ L456  VerifyMappedProviderShm()  —  核对已映射共享池与当前文件身份
├─ L479  MapLocalProviderShmInternal()  —  完成同机池的实际映射和地址登记
├─ L549  RegisterLocalShmForUrma()  —  按设备条件为 URMA 注册已映射的 Host 区间
├─ L570  ClassifyGvaLocked()  —  持锁查找 GVA 落在哪个池或窗口
├─ L618  GetAddressScope()  —  判断地址位于本机、远端还是未知区域
├─ L626  ClassifyGvaBatch()  —  一次分类一批 GVA，减少重复查找
├─ L683  OpenAndLockLocalShm()  —  打开本地共享文件并取得排他保护
└─ L702  CleanupStaleLocalShm()  —  识别并清理遗留的共享池文件

文件级函数
└─ L727  MapInterleavedProviderShm()  —  默认策略下尝试按 NUMA 节点交错映射，完成后恢复线程策略

HybmConnBasedSegment
├─ L769  AcquireProviderShm()  —  获取用于本机供池的共享内存资源
├─ L793  CreateProviderMemfd()  —  为提供端创建匿名大页文件
└─ L820  MapProviderShm()  —  把 Provider 共享池映射到预留区
~~~

</details>

### `hybm_host_shm_util.h`

声明共享池需要的底层工具。Provider 建大页匿名池时通过这里取得 fd。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/common/hybm_host_shm_util.h#L28)

~~~text
共享池工具接口
└─ CreateHugeMemfd()
~~~

<details>
<summary>逐函数说明（4 项，按源码行号）</summary>

~~~text
文件级函数
├─ L20   IsHugetlbfsMounted()  —  检查是否挂载大页文件系统
├─ L23   HasAvailableHugePages()  —  判断可用大页是否足够
├─ L25   TryHugetlbfsAvailable()  —  综合检查大页文件系统和可用页
└─ L28   CreateHugeMemfd()  —  创建以大页为后备的匿名文件
~~~

</details>

### `hybm_host_shm_util.cpp`

实现匿名大页 fd 创建与容量设置。池映射由上层 Provider 完成。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/common/hybm_host_shm_util.cpp#L105)

~~~text
CreateHugeMemfd()
├─ MemfdCreate()                   请求 MFD_HUGETLB
└─ ftruncate()                     设置池容量
~~~

<details>
<summary>逐函数说明（5 项，按源码行号）</summary>

~~~text
文件级函数
├─ L37   MemfdCreate()  —  调用系统接口创建指定标志的匿名文件
├─ L49   IsHugetlbfsMounted()  —  检查是否挂载大页文件系统
├─ L67   HasAvailableHugePages()  —  判断可用大页是否足够
├─ L100  TryHugetlbfsAvailable()  —  综合检查大页文件系统和可用页
└─ L105  CreateHugeMemfd()  —  创建以大页为后备的匿名文件
~~~

</details>

### `hybm_networks_common.h`

定义用于匹配同机 Provider 池的节点身份，包含路由选出的本机 IP 与 Store IP。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/common/hybm_networks_common.h#L24)

~~~text
NodeIdentity
├─ localIp / metaIp
├─ operator==()
└─ IsIdentityValid() / IdentityHash()
~~~

<details>
<summary>逐函数说明（7 项，按源码行号）</summary>

~~~text
NodeIdentity
├─ L30   operator==()  —  比较节点身份的全部有效字段
├─ L31   operator!=()  —  判断两个节点身份是否不同
└─ L33   operator<<()  —  向日志输出节点身份信息

文件级函数
├─ L39   IpToString()  —  把编码后的 IP 转为可读字符串
├─ L42   IsIdentityValid()  —  排除无效的节点标识
├─ L45   IdentityHash()  —  计算用于节点匹配的稳定哈希
└─ L49   NetworkGetIpAddresses()  —  枚举本机网络接口的 IP 地址
~~~

</details>

### `hybm_networks_common.cpp`

实现节点身份比较及哈希。两侧节点身份都匹配时，结合协议才能决定是否走同机映射。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/common/hybm_networks_common.cpp#L76)

~~~text
NodeIdentity
└─ operator==() / operator!=()
IsIdentityValid() / IdentityHash()
~~~

<details>
<summary>逐函数说明（9 项，按源码行号）</summary>

~~~text
文件级函数
├─ L32   GetDefaultRouteNetwork()  —  获取默认路由关联的网络信息
└─ L65   HasNonZeroAddress()  —  判断地址字节中是否有非零值

NodeIdentity
├─ L76   operator==()  —  比较节点身份的全部有效字段
└─ L82   operator!=()  —  判断两个节点身份是否不同

文件级函数
├─ L87   operator<<()  —  输出节点的本地 IP 与元数据 IP
├─ L93   IpToString()  —  把编码后的 IP 转为可读字符串
├─ L106  IsIdentityValid()  —  排除无效的节点标识
├─ L111  IdentityHash()  —  计算用于节点匹配的稳定哈希
└─ L123  NetworkGetIpAddresses()  —  枚举本机网络接口的 IP 地址
~~~

</details>

### `hybm_va_manager.h`

定义 GVA、Host VA、Device VA 的记录与所有权。Proxy 映射 Provider 池时，条目标记为 Imported。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/mm/hybm_va_manager.h#L183)

~~~text
HybmVaManager
├─ AllocReserveGva()
└─ AddVaInfo()
   └─ AddressOwnership            Local / Imported
~~~

<details>
<summary>逐函数说明（68 项，按源码行号）</summary>

~~~text
文件级函数
├─ L42   operator<<()  —  打印 Host、Device 等内存类型
├─ L56   operator<<()  —  打印发起拷贝的执行单元
├─ L72   operator<<()  —  打印通信场景名称
├─ L88   operator<<()  —  打印 Provider、Proxy 等集群角色
├─ L104  operator<<()  —  输出 TLS 开关与证书路径
├─ L115  operator<<()  —  输出实体的设备、容量及通信配置
└─ L129  VaToStr()  —  将虚拟地址格式化为诊断文本

ReservedGvaInfo
├─ L158  operator<<()  —  打印预留区的地址、大小和类型
└─ L165  Contains()  —  判断地址或区间是否属于当前记录

文件级函数
└─ L176  ToShareInfo()  —  把本地分配记录转成可交换的信息

AllocatedGvaInfo
├─ L199  AllocatedGvaInfo()  —  初始化空的地址分配记录
├─ L200  AllocatedGvaInfo()  —  把基础地址记录和本地或导入归属组合起来
├─ L206  SetShareHandle()  —  保存当前分配的共享句柄
├─ L211  GetShareHandle()  —  取出已保存的共享句柄
├─ L221  Contains()  —  判断地址或区间是否属于当前记录
├─ L226  IsImported()  —  判断该区间是否由对端导入
├─ L231  operator<<()  —  输出分配的三类地址、大小及归属
└─ L239  ToString()  —  生成地址记录的可读摘要

文件级函数
├─ L252  operator==()  —  比较地址、大小、类型和所有权
└─ L259  operator!=()  —  判断两条分配记录是否不同

HybmVaManager
├─ L279  HybmVaManager()  —  禁止复制构造，避免重复持有同一对象的资源
├─ L280  operator=()  —  禁止复制赋值，避免重复持有同一对象的资源
├─ L282  GetInstance()  —  取得进程内地址管理器
├─ L288  Initialize()  —  校验并记录当前芯片类型，供后续地址处理使用
├─ L315  InitDirectionLut()  —  初始化源、目的类别到拷贝方向的查找表
├─ L322  AddVaInfo()  —  从基础描述和所有权构建并登记分配
├─ L324  AddVaInfo()  —  登记完整分配记录，可只建立 GVA 索引
├─ L328  RemoveOneVaInfo()  —  按地址和指定类型撤销记录
├─ L330  FindAllocatedVaInfo()  —  查找包含给定地址的分配记录
├─ L336  RemoveOneVaInfo()  —  按 GVA、DVA、HVA 一并移除索引
├─ L339  TransformVa()  —  保留区间内偏移，在 GVA、DVA 和 HVA 间转换
├─ L340  FindAllocByVa()  —  通过给定 VA 定位所属分配
├─ L342  GetGvaMemType()  —  查询全局地址对应的内存类型
├─ L344  IsValidAddr()  —  判断地址能否在当前管理表中识别
├─ L346  InferCopyDirection()  —  根据源、目的地址类别推断拷贝方向
├─ L349  ClassifyAddressMask()  —  返回单一地址的分类掩码
├─ L350  ClassifyAddressMask()  —  一次求出源和目的的分类掩码
├─ L351  GetLocalMemoryType()  —  判定本地指针指向 Host 还是设备内存
├─ L353  GetDeviceVaReservePadding()  —  取得设备地址预留所需的填充量
├─ L354  AllocReserveGva()  —  选取并登记可用的全局虚拟区间
├─ L355  QueryReserveGva()  —  查询满足请求的可用全局地址
├─ L356  AllocReserveLva()  —  为本地地址空间预留一段范围
├─ L357  FreeReserveGva()  —  归还全局虚拟区间
├─ L358  FreeReserveLva()  —  归还本地虚拟区间
├─ L360  DumpReservedGvaInfo()  —  打印当前预留窗口
├─ L361  DumpAllocatedGvaInfo()  —  打印已登记的分配明细
├─ L363  GetAllocCount()  —  统计已登记分配数量
├─ L364  GetReservedCount()  —  统计预留区间数
├─ L365  ClearAll()  —  清空地址管理记录
├─ L367  ClassifyAddress()  —  判定单个地址的种类
├─ L369  QueryAddr()  —  查询指定地址的分配及转换信息
├─ L379  AddHandle()  —  关联地址和内存句柄
├─ L380  GetHandle()  —  由地址找回关联句柄
├─ L384  QueryAddrLocked()  —  在已持锁时查询地址记录
├─ L406  TryGetLocalRegisteredMemTypeLocked()  —  持锁检查本地已注册区域的内存类型
├─ L409  ClassifyAddressMaskLocked()  —  持锁计算地址分类掩码
├─ L411  HybmVaManager()  —  构造虚拟地址管理器
├─ L413  ~HybmVaManager()  —  销毁地址管理器并清理索引
├─ L415  CheckOverlap()  —  检查新旧区间是否重叠
├─ L419  ValidateAddVaInfo()  —  校验多地址登记的合法性
├─ L422  ValidateOnlyGvaAdd()  —  校验仅记录 GVA 的导入场景
├─ L425  AddRowRef()  —  给索引行增加分配引用
├─ L428  RemoveRowRef()  —  移除索引行上的分配引用
├─ L430  AllocReserveLvaInner()  —  在内部完成本地地址区间的预留
├─ L433  FindFreeSpace()  —  在已有区间间查找足够大的空隙
├─ L437  FindAllocRecordLocked()  —  持锁取得分配记录的只读指针
└─ L438  FindAllocRecordLocked()  —  持锁取得可更新的分配记录

文件级函数
└─ L464  VaToInfo()  —  把给定 VA 解析为地址信息
~~~

</details>

### `hybm_va_manager.cpp`

负责窗口预留、地址登记和拷贝方向推导。同机池的地址转换在此关联 Provider GVA 和 Proxy 进程 Host VA。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/mm/hybm_va_manager.cpp#L166)

~~~text
HybmVaManager
├─ AllocReserveGva()               保留全局与本地窗口
├─ AddVaInfo()                     登记映射和所有权
└─ InferCopyDirection()            从地址归属推导拷贝方向
~~~

<details>
<summary>逐函数说明（40 项，按源码行号）</summary>

~~~text
HybmVaManager
├─ L28   InitDirectionLut()  —  初始化源、目的类别到拷贝方向的查找表
├─ L43   Initialize()  —  校验并记录当前芯片类型，供后续地址处理使用
├─ L55   AddVaInfo()  —  登记完整分配记录，可只建立 GVA 索引
├─ L104  ValidateOnlyGvaAdd()  —  校验仅记录 GVA 的导入场景
├─ L119  ValidateAddVaInfo()  —  校验多地址登记的合法性
├─ L166  AddVaInfo()  —  从基础描述和所有权构建并登记分配
├─ L175  RemoveOneVaInfo()  —  按地址和指定类型撤销记录
├─ L208  RemoveOneVaInfo()  —  按 GVA、DVA、HVA 一并移除索引
├─ L238  AddRowRef()  —  给索引行增加分配引用
├─ L251  RemoveRowRef()  —  移除索引行上的分配引用
├─ L268  TransformVa()  —  保留区间内偏移，在 GVA、DVA 和 HVA 间转换
├─ L301  GetGvaMemType()  —  查询全局地址对应的内存类型
├─ L319  ClassifyAddress()  —  判定单个地址的种类
├─ L337  GetLocalMemoryType()  —  判定本地指针指向 Host 还是设备内存
├─ L368  TryGetLocalRegisteredMemTypeLocked()  —  持锁检查本地已注册区域的内存类型
├─ L394  ClassifyAddressMaskLocked()  —  持锁计算地址分类掩码
├─ L434  ClassifyAddressMask()  —  返回单一地址的分类掩码
├─ L452  ClassifyAddressMask()  —  一次求出源和目的的分类掩码
├─ L479  InferCopyDirection()  —  根据源、目的地址类别推断拷贝方向
├─ L502  IsValidAddr()  —  判断地址能否在当前管理表中识别
├─ L508  GetDeviceVaReservePadding()  —  取得设备地址预留所需的填充量
├─ L513  QueryReserveGva()  —  查询满足请求的可用全局地址
├─ L539  AllocReserveGva()  —  选取并登记可用的全局虚拟区间
├─ L598  AllocReserveLva()  —  为本地地址空间预留一段范围
├─ L615  AllocReserveLvaInner()  —  在内部完成本地地址区间的预留
├─ L670  FreeReserveGva()  —  归还全局虚拟区间
├─ L690  FreeReserveLva()  —  归还本地虚拟区间
├─ L708  DumpReservedGvaInfo()  —  打印当前预留窗口
├─ L727  DumpAllocatedGvaInfo()  —  打印已登记的分配明细
├─ L759  FindAllocatedVaInfo()  —  查找包含给定地址的分配记录
├─ L773  CheckOverlap()  —  检查新旧区间是否重叠
├─ L799  FindFreeSpace()  —  在已有区间间查找足够大的空隙
├─ L844  FindAllocByVa()  —  通过给定 VA 定位所属分配
├─ L861  GetAllocCount()  —  统计已登记分配数量
├─ L869  GetReservedCount()  —  统计预留区间数
├─ L877  ClearAll()  —  清空地址管理记录
├─ L889  FindAllocRecordLocked()  —  持锁取得分配记录的只读指针
├─ L908  FindAllocRecordLocked()  —  持锁取得可更新的分配记录
├─ L913  AddHandle()  —  关联地址和内存句柄
└─ L928  GetHandle()  —  由地址找回关联句柄
~~~

</details>

## 5. 公共传输层

### `provider_service.h`

定义三种 Provider 服务共有的生命周期。Provider 的控制 URL 通过这层暴露给 entity。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/common/provider_service.h#L14)

~~~text
ProviderService
├─ Init() / RegisterMemory() / Start()
├─ GetControlUrl() / ExportMemoryKey()
└─ RemoveRanks() / Stop() / CleanupComplete()
~~~

<details>
<summary>逐函数说明（11 项，按源码行号）</summary>

~~~text
ProviderService
├─ L22   ~ProviderService()  —  允许通过公共接口析构协议服务
├─ L23   Init()  —  按配置初始化 Provider 设备和服务端点
├─ L24   RegisterMemory()  —  在协议后端登记整个 Host 池和 GVA 基址
├─ L25   Start()  —  让具体协议进入可服务状态
├─ L26   ExportMemoryKey()  —  导出池访问 key，基类默认不填充
├─ L30   Stop()  —  停止 Provider 服务并开始释放资源
├─ L31   CleanupComplete()  —  确认设备和连接资源已全部回收
├─ L32   GetControlUrl()  —  返回供对端发现的服务地址
├─ L33   RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L34   GetConnectedProtocols()  —  返回与该 rank 实际连通的协议集合
└─ L35   GetPeerRanks()  —  列出当前服务掌握的对端 rank
~~~

</details>

### `hybm_transport_common.h`

定义 Proxy 的 transport 参数和每个对端 rank 的准备信息。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/common/hybm_transport_common.h#L230)

~~~text
TransportOptions
└─ isProxy
HybmTransPrepareOptions
└─ TransportRankPrepareInfo
   ├─ providerControlUrl / providerGvaBase
   └─ nic / privateData / memKeys
~~~

<details>
<summary>逐函数说明（22 项，按源码行号）</summary>

~~~text
文件级函数
├─ L64   operator<<()  —  输出 rank、规模、场景和网卡参数
├─ L71   ContainsAddressRange()  —  检查一段请求是否完整落在注册区内
└─ L84   operator<<()  —  输出注册区的地址、长度与访问标志

TransportMemoryKey
├─ L107  operator<()  —  按 key 的字序列进行字典序比较
├─ L112  operator==()  —  逐字比较两个内存 key
├─ L116  operator!=()  —  判断内存 key 是否不同
├─ L121  ByteData()  —  返回 key 底层存储的可写字节指针
├─ L125  ByteData()  —  只读访问 key 底层字节
├─ L129  WordCount()  —  获取 key 的存储字数
├─ L133  ByteSize()  —  换算 key 占用的字节数
├─ L137  Empty()  —  判断是否尚未写入 key
├─ L142  ResizeWords()  —  按字数调整 key 的空间
└─ L146  ResizeBytes()  —  按字节需求换算并调整存储

文件级函数
├─ L158  WriteStructToKey()  —  把结构体编码到传输 key
├─ L165  ReadStructFromKey()  —  检查长度并从 key 恢复结构
├─ L175  WriteDeviceMemoryKey()  —  编码设备内存的注册信息
├─ L183  WriteHostMemoryKey()  —  编码 Host 内存的注册信息
├─ L192  ReadDeviceMemoryKey()  —  解析设备内存 key
├─ L206  ReadHostMemoryKey()  —  解析 Host 内存 key
├─ L221  operator<<()  —  输出传输 key 的存储字
├─ L240  operator<<()  —  输出单个对端的网卡、私有信息和 key
└─ L255  operator<<()  —  输出整批 rank 的传输准备参数
~~~

</details>

### `hybm_transport_manager.h`

声明组合传输和各协议实现共同遵守的接口。Proxy 以统一方式提交注册、建链、读写和同步。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/hybm_transport_manager.h#L40)

~~~text
TransportManager
├─ Create() / OpenDevice()
├─ Prepare() / ConnectRank()
└─ ReadRemoteBatchAsync() / WriteRemoteBatchAsync() / Synchronize()
~~~

<details>
<summary>逐函数说明（34 项，按源码行号）</summary>

~~~text
TransportManager
├─ L32   Create()  —  按传输类型和标签管理器创建具体后端
├─ L35   TransportManager()  —  建立传输管理器的公共状态
├─ L37   ~TransportManager()  —  通过基类释放具体传输实现
├─ L39   OpenDevice()  —  按传输选项打开本地通信资源
├─ L41   CloseDevice()  —  关闭设备通信并回收已建资源
├─ L43   RegisterMemoryRegion()  —  向传输后端登记内存范围和访问权限
├─ L45   UnregisterMemoryRegion()  —  按地址撤销内存注册
├─ L47   QueryHasRegistered()  —  检查请求区间是否已完整注册
├─ L54   QueryRegisteredRange()  —  预留注册范围查询接口，基类默认返回 false
├─ L63   SupportsRegisteredRange()  —  基类默认不支持查询注册范围
├─ L68   QueryMemoryKey()  —  取得目标地址对应的传输 key
├─ L70   UpdateMemoryKey()  —  把映射后的地址更新到传输 key
├─ L72   Prepare()  —  载入对端端点和内存 key，为建链做准备
├─ L74   RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L76   ConnectRank()  —  基类不主动建链，直接返回成功
├─ L81   GetConnectedProtocols()  —  基类默认返回空协议集合
├─ L87   UpdateRankOptions()  —  刷新已知对端的传输配置
├─ L89   GetNic()  —  返回本端对外公布的网卡或端点
├─ L91   GetPrivateData()  —  返回建链时交换的协议私有数据
├─ L93   GetQpInfo()  —  取得设备队列对信息
├─ L95   GetSdmaWorkSpaceAddr()  —  返回 SDMA 使用的工作区地址
├─ L97   ReadRemote()  —  同步把远端数据读到本地
├─ L99   WriteRemote()  —  同步把本地数据写到远端
├─ L101  ReadRemoteAsync()  —  提交远端读取，完成状态由同步接口处理
├─ L103  WriteRemoteAsync()  —  提交远端写入，完成状态由同步接口处理
├─ L105  Synchronize()  —  等待指定对端的在途操作
├─ L107  SynchronizeRanks()  —  逐个同步目标 rank，保留首次失败结果
├─ L119  WriteRemoteBatchAsync()  —  异步提交一批远端写请求
├─ L121  ReadRemoteBatchAsync()  —  异步提交一批远端读请求
├─ L124  TransferRemoteBatchAsync()  —  按 rank 分组提交批次并标出需另行处理的条目
├─ L127  PrepareDeviceGather()  —  预留聚集准备接口，基类返回不支持
├─ L132  DeviceGather()  —  预留聚集执行接口，基类返回不支持
├─ L137  PrepareDeviceCopy()  —  预留设备拷贝准备接口，基类返回不支持
└─ L142  DeviceCopy()  —  预留设备拷贝入口，基类返回不支持
~~~

</details>

### `hybm_transport_manager.cpp`

实现传输工厂和公共默认操作。entity 在 Proxy 分支请求组合传输，由工厂创建。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/hybm_transport_manager.cpp#L25)

~~~text
TransportManager::Create()
└─ TT_COMPOSE → ComposeTransportManager
TransportManager::TransferRemoteBatchAsync()
└─ 通用批量传输接口
~~~

<details>
<summary>逐函数说明（4 项，按源码行号）</summary>

~~~text
TransportManager
├─ L24   Create()  —  按协议类型构造 HCOM、RDMA、SDMA 等管理器
├─ L46   GetSdmaWorkSpaceAddr()  —  默认实现没有 SDMA 工作区，返回 0
├─ L52   GetQpInfo()  —  默认实现没有队列对信息，返回空指针
└─ L57   TransferRemoteBatchAsync()  —  清空批次 rank 集合并报告不支持原始批次
~~~

</details>

### `compose_transport_manager.h`

声明组合传输和按协议、rank 查询底层 transport 的接口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L34)

~~~text
ComposeTransportManager
├─ OpenDevice() / Prepare() / ConnectRank()
└─ GetConnectedProtocols() / TransferRemoteBatchAsync()
~~~

<details>
<summary>逐函数说明（42 项，按源码行号）</summary>

~~~text
ComposeMemoryRegion
└─ L35   ComposeMemoryRegion()  —  记录组合传输所需的内存区域

ComposeTransportManager
├─ L42   ComposeTransportManager()  —  保存多协议管理器和标签信息
├─ L44   OpenDevice()  —  按传输选项打开本地通信资源
├─ L46   CloseDevice()  —  关闭设备通信并回收已建资源
├─ L48   RegisterMemoryRegion()  —  向传输后端登记内存范围和访问权限
├─ L50   UnregisterMemoryRegion()  —  按地址撤销内存注册
├─ L52   QueryHasRegistered()  —  检查请求区间是否已完整注册
├─ L54   QueryMemoryKey()  —  取得目标地址对应的传输 key
├─ L56   UpdateMemoryKey()  —  把映射后的地址更新到传输 key
├─ L58   Prepare()  —  载入对端端点和内存 key，为建链做准备
├─ L60   RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L62   ConnectRank()  —  建立或确认到指定 rank 的连接
├─ L63   GetConnectedProtocols()  —  返回与该 rank 实际连通的协议集合
├─ L64   GetTransport()  —  根据指定协议取得子传输管理器
├─ L66   UpdateRankOptions()  —  刷新已知对端的传输配置
├─ L68   FormatHostNic()  —  整理 Host 传输需要的网卡字符串
├─ L69   GetNic()  —  返回本端对外公布的网卡或端点
├─ L71   GetPrivateData()  —  返回建链时交换的协议私有数据
├─ L73   GetQpInfo()  —  取得设备队列对信息
├─ L75   ReadRemote()  —  同步把远端数据读到本地
├─ L77   WriteRemote()  —  同步把本地数据写到远端
├─ L79   ReadRemoteAsync()  —  提交远端读取，完成状态由同步接口处理
├─ L81   WriteRemoteAsync()  —  提交远端写入，完成状态由同步接口处理
├─ L83   Synchronize()  —  等待指定对端的在途操作
├─ L85   SynchronizeRanks()  —  等待一组对端的在途操作
├─ L87   WriteRemoteBatchAsync()  —  异步提交一批远端写请求
├─ L89   PrepareDeviceGather()  —  按布局预备设备侧聚集资源
├─ L90   DeviceGather()  —  发起设备侧聚集操作
├─ L92   PrepareDeviceCopy()  —  按规模预建设备侧拷贝资源
├─ L93   DeviceCopy()  —  执行已准备的设备侧拷贝
├─ L95   ReadRemoteBatchAsync()  —  异步提交一批远端读请求
├─ L97   TransferRemoteBatchAsync()  —  按 rank 分组提交批次并标出需另行处理的条目
├─ L102  OpenHostTransport()  —  初始化 Host 侧协议后端
├─ L104  OpenDeviceTransport()  —  初始化设备侧协议后端
├─ L105  OpenTransport()  —  按协议类型选择并打开传输实例
├─ L106  FindTransport()  —  查找满足当前条件的传输实例
├─ L107  FindTransportProtocol()  —  确定当前访问可用的传输协议
├─ L108  GetRankTransports()  —  列出到指定 rank 的可用子传输
├─ L109  GetTransportPrepareOptions()  —  提取当前后端需要的对端准备参数
├─ L111  IsDeviceUrma()  —  判断当前协议是否为设备 URMA
├─ L112  BuildRankProtocols()  —  建立每个 rank 的可选协议集合
└─ L113  FilterUnreachableLayers()  —  从协议层配置中移除不可达路径
~~~

</details>

### `compose_transport_manager.cpp`

根据协议位和 isProxy 选择 Proxy transport，再转发建链、注册和 I/O。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L95)

~~~text
ComposeTransportManager
├─ OpenDevice()
│  ├─ OpenHostTransport() → StandaloneHostRdmaTransportManager
│  └─ OpenDeviceTransport() → OpenTransport()
│     ├─ Device RDMA → RdmaProxyTransportManager
│     └─ Device URMA → UrmaProxyTransportManager
├─ Prepare() → GetTransportPrepareOptions()
├─ ConnectRank()                   对目标 rank 调用底层 manager
└─ TransferRemoteBatchAsync()       向选定的协议提交
~~~

<details>
<summary>逐函数说明（41 项，按源码行号）</summary>

~~~text
文件级函数
└─ L49   IsLocalUrma()  —  判断是否属于本地 URMA 通路

ComposeTransportManager
├─ L56   FindTransport()  —  查找满足当前条件的传输实例
├─ L66   FindTransportProtocol()  —  确定当前访问可用的传输协议
├─ L77   GetRankTransports()  —  列出到指定 rank 的可用子传输
├─ L95   OpenHostTransport()  —  初始化 Host 侧协议后端
├─ L127  OpenDeviceTransport()  —  初始化设备侧协议后端
├─ L146  OpenTransport()  —  按协议类型选择并打开传输实例
├─ L208  IsDeviceUrma()  —  判断当前协议是否为设备 URMA
├─ L213  OpenDevice()  —  按传输选项打开本地通信资源
├─ L268  CloseDevice()  —  关闭设备通信并回收已建资源
├─ L286  RegisterMemoryRegion()  —  向传输后端登记内存范围和访问权限
├─ L314  UnregisterMemoryRegion()  —  按地址撤销内存注册
├─ L337  QueryHasRegistered()  —  检查请求区间是否已完整注册
├─ L348  QueryMemoryKey()  —  取得目标地址对应的传输 key
├─ L375  UpdateMemoryKey()  —  把映射后的地址更新到传输 key
├─ L398  GetTransportPrepareOptions()  —  提取当前后端需要的对端准备参数
├─ L442  Prepare()  —  载入对端端点和内存 key，为建链做准备
├─ L461  RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L481  ConnectRank()  —  建立或确认到指定 rank 的连接
├─ L519  GetConnectedProtocols()  —  返回与该 rank 实际连通的协议集合
├─ L526  GetTransport()  —  根据指定协议取得子传输管理器
├─ L531  BuildRankProtocols()  —  建立每个 rank 的可选协议集合
├─ L553  FilterUnreachableLayers()  —  从协议层配置中移除不可达路径
├─ L587  FormatHostNic()  —  整理 Host 传输需要的网卡字符串
├─ L592  GetNic()  —  返回本端对外公布的网卡或端点
├─ L597  ReadRemote()  —  同步把远端数据读到本地
├─ L612  WriteRemote()  —  同步把本地数据写到远端
├─ L626  ReadRemoteAsync()  —  提交远端读取，完成状态由同步接口处理
├─ L642  PrepareDeviceGather()  —  按布局预备设备侧聚集资源
├─ L652  DeviceGather()  —  发起设备侧聚集操作
├─ L662  PrepareDeviceCopy()  —  按规模预建设备侧拷贝资源
├─ L675  DeviceCopy()  —  执行已准备的设备侧拷贝
├─ L696  ReadRemoteBatchAsync()  —  异步提交一批远端读请求
├─ L710  WriteRemoteAsync()  —  提交远端写入，完成状态由同步接口处理
├─ L723  WriteRemoteBatchAsync()  —  异步提交一批远端写请求
├─ L737  TransferRemoteBatchAsync()  —  按 rank 分组提交批次并标出需另行处理的条目
├─ L796  Synchronize()  —  等待指定对端的在途操作
├─ L810  SynchronizeRanks()  —  等待一组对端的在途操作
├─ L844  UpdateRankOptions()  —  刷新已知对端的传输配置
├─ L860  GetPrivateData()  —  返回建链时交换的协议私有数据
└─ L873  GetQpInfo()  —  取得设备队列对信息
~~~

</details>

### `provider_control_io.h`

声明 Device RDMA 和 Device URMA 共用的协议 Socket 原语。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/common/provider_control_io.h#L18)

~~~text
provider_control
├─ SendAll() / RecvAll()
├─ CreateListenSocket() / ConnectToHost()
└─ ParseUrl() / SocketAlive()
~~~

<details>
<summary>逐函数说明（9 项，按源码行号）</summary>

~~~text
文件级函数
├─ L21   SendAll()  —  循环发送直到写完全部字节或失败
├─ L22   RecvAll()  —  循环读取直到收齐指定长度或失败
├─ L23   CreateListenSocket()  —  创建并绑定 Provider 控制监听套接字
├─ L24   ConnectToHost()  —  主动连接远端控制端点
├─ L25   ParsePort()  —  解析并校验数字端口
├─ L26   ResolveListenPort()  —  确定控制服务使用的监听端口
├─ L27   ParseUrl()  —  拆分控制 URL 的主机和端口
├─ L30   SocketAlive()  —  检查控制连接是否仍存活
└─ L31   SocketIdle()  —  判断连接是否保持空闲且未断开
~~~

</details>

### `provider_control_io.cpp`

实现带截止时间的 TCP 控制通道读写、监听和连接。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/common/provider_control_io.cpp#L91)

~~~text
provider_control
├─ SendAll() / RecvAll() → Wait()
├─ CreateListenSocket() → ListenOnPort()
└─ ConnectToHost() / ParseUrl()
~~~

<details>
<summary>逐函数说明（12 项，按源码行号）</summary>

~~~text
文件级函数
├─ L26   Wait()  —  在截止时间前用 poll 等待套接字可读或可写
├─ L57   PeekSocket()  —  窥读套接字状态而不消费控制数据
├─ L73   ListenOnPort()  —  在指定端口尝试绑定并监听
├─ L91   SendAll()  —  循环发送直到写完全部字节或失败
├─ L111  RecvAll()  —  循环读取直到收齐指定长度或失败
├─ L132  CreateListenSocket()  —  创建并绑定 Provider 控制监听套接字
├─ L145  ConnectToHost()  —  主动连接远端控制端点
├─ L165  ParsePort()  —  解析并校验数字端口
├─ L180  ResolveListenPort()  —  确定控制服务使用的监听端口
├─ L192  ParseUrl()  —  拆分控制 URL 的主机和端口
├─ L202  SocketAlive()  —  检查控制连接是否仍存活
└─ L207  SocketIdle()  —  判断连接是否保持空闲且未断开
~~~

</details>

### `provider_device_context.h`

管理设备上下文。URMA 切换 ACL context 并刷新 HCCL 当前设备。RDMA 把设备和完成通知状态放在可共享的上下文里。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/common/provider_device_context.h#L28)

~~~text
UrmaProviderContext
└─ SetCurrentContext() → 刷新 HCCL 当前设备
RdmaProviderDeviceContext
├─ Open() / OpenStream()
└─ completions / CloseCompletionResources()
~~~

<details>
<summary>逐函数说明（8 项，按源码行号）</summary>

~~~text
UrmaProviderContext
├─ L32   UrmaProviderContext()  —  保存调用线程上下文并切换到目标设备
├─ L37   ~UrmaProviderContext()  —  离开作用域时恢复之前的 ACL 上下文
├─ L42   SetCurrentContext()  —  设置 ACL 上下文并刷新通信库当前设备
└─ L55   Valid()  —  报告上下文切换是否成功

RdmaProviderDeviceContext
├─ L83   ~RdmaProviderDeviceContext()  —  关闭 RDMA 上下文持有的资源
├─ L84   Open()  —  选择用户设备并打开通信上下文
├─ L85   OpenStream()  —  为完成通知创建执行流
└─ L86   CloseCompletionResources()  —  按依赖释放流和完成通知资源
~~~

</details>

## 6. Device RDMA

### 逐轮对照两端的握手

接上文单卡的 1 → 0。Provider 先在 [Init](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L85) 打开监听 socket，再用 [RegisterMemory](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L103) 把同一个 DRAM 池逐设备注册，最后由 [Start](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L125) 启动接入线程。因此看到监听日志时，仍要确认内存注册和线程启动是否成功。

把 `rdma_proxy_transport_manager.cpp` 和 `rdma_provider_control_server.cpp` 并排打开，按表格逐轮对照。左边始终是主动连接的 Proxy 1，右边始终是持有池的 Provider 0。[报文结构与 5 秒握手期限](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_link.h#L27) 由双方共用，各端按本地 deadline 执行。

| 消息与方向 | Proxy 1 | Provider 0 |
| --- | --- | --- |
| Hello，1 → 0 | [发出身份和需求](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L424)。携带 rank、物理卡号、设备号，`reserved` 指明是否请求完成通知。 | [检查固定标识、版本和通知选项](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L380)，再检查池和本次握手是否可用。 |
| HelloAck，0 → 1 | [核对状态与 Provider rank](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L435)，记住池大小、Provider 报告的 GVA 和选中的物理卡号。 | [选卡](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L291) 优先选与 Proxy 物理号相同且端口 ACTIVE 的设备，否则按 Proxy rank 轮转查找可用端口，再[返回结果](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L390)。 |
| QpInfo，双向 | [创建 AI QP 或普通 QP](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L442)，先发本端参数，再收对端参数，调用 `ModifyQp`。 | [创建普通 QP](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L401)，也先发后收，再配置自己的 QP。此时双方知道如何收发，Proxy 还缺访问池的地址和 key。 |
| MrInfo，0 → 1 | [核对 MR 与 HelloAck](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L472)，检查大小、GVA、物理号和地址范围。启用通知时还要有通知源地址和 key。 | [取所选设备上的注册结果](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L419)，发池的 `npuAddrBase`、长度和 `rkey`。按需附带另一对 `notifySourceAddr` 和 `notifySourceRkey`。 |
| Done，1 → 0 | [发送完成确认](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L492)，保存 `links_[0]`，后续按 Provider rank 找链路。 | [收到确认并复查取消状态](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L433)，处理旧 QP，再保存 `qps_[1]`，后续按 Proxy rank 找会话。 |

读到 Done 还要回到 [ConnectRank](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L381)。它会调用 [GetConnectedProtocols](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L314) 复查链路。[RdmaProviderLinkReady](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.cpp#L132) 同时检查控制 socket 和 QP 状态，所以握手结束后两端仍持有控制 fd。Done 只在这两个进程间传递。通知 GM 的 ESTABLISH ACK 由上层命令执行器另发。

### 手算第二个数据块的地址

回到开头的[单机双卡例子](#同一笔数据从哪里来到哪里去)。现在跟 **Proxy 2 向 Provider 0 写第二块**。假设注册范围刚好从业务缓冲区首字节开始，128 块连续排列，每块 64 KiB。先从 [benchmark 构造拷贝参数](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/bm/pairwise.py#L65) 看业务指针，再看 [Proxy 批量地址换算](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L1138)。

| 要算的量 | 本地 NPU 缓冲区 | 远端 Provider 池 |
| --- | --- | --- |
| 从哪里起算 | `L = cachedReg->hostAddr`，本地注册项保存的原始地址 | `P0 = link.providerGvaBase`，Proxy 2 眼中 rank 0 的窗口起点 |
| 业务指针 | `lAddr = L + 0x10000` | `rAddr = P0 + 0x800000 + 0x10000` |
| 减掉起点 | `lAddr - L = 0x10000` | `rAddr - P0 = 0x810000` |
| 加到设备可用的基址上 | `cachedReg->dva + 0x10000`，配本地 `lkey` | `link.npuAddrBase + 0x810000`，配远端 `rkey` |

远端多出的 `0x800000` 正好是 Proxy 1 占用的 8 MiB。若误把 Proxy 2 的分片起点当成整个池的基址，减法就会消掉这 8 MiB，写入 Proxy 1 的区域。换成 `rH2D` 时沿用两边各自的偏移和 key，Proxy 2 发起 READ，数据从池回到本地。

再看 [第 482 行](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L482)。Proxy 优先采用导入阶段得到的 `info.providerGvaBase`，缺失才回退到 `mr.providerGvaBase`。代码要求一致的是 **Provider 自己在 HelloAck 和 MrInfo 中两次报告的 GVA**。两个进程的虚拟地址可以不同，跨进程保留下来的是池内偏移。[地址换算 UT](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp#L217) 刻意把本地偏移设成 16、远端设成 32，便于检查两套减法是否各自正确。

### 一批写入什么时候完成

先看 [DataOpDeviceRDMA 的分流](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L1014)。本例每块 64 KiB 且已注册，走直传。改成小于 32 KiB 的批量读时，如果有可用的 swap 缓冲区，即便已注册也可能经过中转。进入直传的 Proxy 批量接口后，先[逐条检查整批地址范围](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L1111)，再走下面一种提交方式。

| 谁提交 Device RDMA 请求 | 如何拆批 | 如何知道完成 |
| --- | --- | --- |
| [主机提交](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L1160) | 每个子批最多 1024 条，循环 `SubmitTransfer`，128 条只需一个子批。 | 每个子批调用一次 `WaitTransfer`。使用通知完成机制时，[SubmitFenceRead](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_completion.cpp#L210) 向通知源发起带 FENCE 的小读。 |
| [AICPU 提交](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L764) | 根据发送队列剩余空间和完成队列预算拆分，将地址、长度和 key 组成的描述表交给设备。 | [设备侧](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/ops/hybm_kernel/hybm_rdma_aicpu.cc#L625) 在数据操作后追加通知 READ。若 128 条都装得下，[预期提交数](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L885) 为 129，批量路径返回前还会同步。 |

所以在写请求末尾看到一条 READ，先看目标是不是 `notifySourceAddr`。这条读用来确认前面的操作完成，与 benchmark 随后读回整块数据做正确性校验是两件事。[开设备时](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L164) 默认尝试 AICPU，初始化失败可切到主机提交，两条路径用的都是 Device RDMA。[主机提交 UT](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp#L305) 中 1025 条写额外增加两次等待，正好对应 1024 加 1。

### 按最后成功的一步定位问题

| 已知现象 | 下一步看哪里 |
| --- | --- |
| JOIN 已收到成功响应，业务仍停在 `join()` | 从 [两条有向边](#跟着一条有向边读完-join) 分别追 ADD ACK 和 ESTABLISH ACK。两边都完成后，再核对 GM 是否发出 PROMOTE，客户端是否唤醒 promise。 |
| ADD 成功，Proxy 日志出现 `stage=TCP connect` | 查 [Proxy 使用的 URL](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L419) 和 Provider 的监听地址。能访问 Config Store 只验证了第一个阶段。若已经收到 HelloAck，再查选卡、QP 修改和 MR 校验。 |
| 出现 `provider batch entry outside registered range` | 查报错的 `index` 对应的本地起点和长度。若日志写的是 `outside provider GVA window`，改查远端分片偏移、池长和单条长度。两处检查都发生在提交之前。 |
| 已经能写，后来报 `provider batch wait failed` | [等待失败](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L1174) 会触发 [InvalidateLinkLocked](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L598)。清理成功则移除该链路，销毁失败会把 `totalSize` 清零。已提交部分的完成情况需要另行核实。 |

**后续恢复分两步看。** 有已识别的 Provider 池时，GM [周期查询](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L797) 链路，Proxy [向实际传输层核实](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/entity/hybm_entity_default.cpp#L2220)。[匹配本次查询的有效回包](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L454) 若报告某方向 IDLE，GM 可将原来 CONNECTED 的方向降为 IDLE。另一个 [RetryIdleLinks 扫描](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L673) 再把双方在线且仍需连接的 IDLE 方向置为 EXCHANGING，重新走 ADD 和 ESTABLISH。

这两处各有约 30 秒的调度间隔，实际恢复还取决于回包、端口和资源状态。[失败后的 UT](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp#L358) 显式调用 `ConnectRank` 后再读写。重新建链只为后续请求恢复通道，已经报错的写没有在这条路径自动重放。

### 最后一个 Proxy 退出后谁释放池

1. 先看 [run_rank](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/bm/pairwise.py#L175)。各 rank 上报结果、注销业务缓冲区，再过 `finished` 屏障。此时 Proxy 进程可能还在运行。正常路径只有 Provider 进入 `_teardown_provider`。Proxy 会刷新结果队列并通过 [os._exit](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/bm/pairwise.py#L194) 退出。
2. 看 [_teardown_provider](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/bm/pairwise.py#L137)。每个 Provider 都先等本机 Proxy 退出事件，再通过 benchmark 的 TCPStore 确认其他 Provider 也等到了。随后 [cleanup_provider](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/bm/rank.py#L133) 依次尝试 `leave`、`destroy` 和 `uninitialize`。rank 0 还要等其他 Provider 确认清理结果。
3. 最后看 [UnReserveMemorySpace](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/entity/hybm_entity_default.cpp#L233)。Provider 先 [停止接入并回收 QP](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L191)，确认 `CleanupComplete()` 后才继续释放底层池。这样，单个 Proxy 离开时只需[清理对应会话](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L147)，其他 Proxy 仍可使用同一个池。

### `rdma_provider_control_server.h`

声明 Device RDMA Provider 服务及连接状态，提供池注册和会话清理入口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.h#L33)

~~~text
RdmaProviderControlServer
├─ Init() / RegisterMemory() / Start()
├─ HandleClient()
└─ RemoveRanks() / Stop()
~~~

<details>
<summary>逐函数说明（16 项，按源码行号）</summary>

~~~text
RdmaProviderControlServer
├─ L35   RdmaProviderControlServer()  —  构造 RDMA Provider 控制服务
├─ L36   ~RdmaProviderControlServer()  —  停止监听并清理客户端资源
├─ L38   Init()  —  打开 RDMA 卡并创建控制监听端点
├─ L39   RegisterMemory()  —  将同一块 Host 池注册到服务设备并记录 GVA
├─ L40   Start()  —  在池准备好之后启动接入线程
├─ L41   Stop()  —  停止监听并释放客户端链路和设备
├─ L42   CleanupComplete()  —  确认设备和连接资源已全部回收
├─ L43   GetControlUrl()  —  返回供对端发现的服务地址
├─ L48   RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L49   GetConnectedProtocols()  —  返回与该 rank 实际连通的协议集合
├─ L50   GetPeerRanks()  —  列出当前服务掌握的对端 rank
├─ L57   AcceptLoop()  —  接收新控制连接并安排握手
├─ L58   PrepareHelloAck()  —  准备 Hello 应答中的池、设备和 QP 信息
├─ L59   HandleClient()  —  处理单个 Proxy 的控制握手及连接生命周期
├─ L60   SelectDevice()  —  筛选可用端口并选择服务设备
└─ L61   RemoveDisconnectedClients()  —  回收已断开控制连接的客户端
~~~

</details>

### `rdma_provider_control_server.cpp`

在设备上注册同一块 Provider 池。接到 Proxy 的握手后选择设备，交换 QP 和 MR，维护直连状态。QP 是队列对，MR 是已注册内存区域。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L103)

~~~text
RdmaProviderControlServer
├─ Init()                         准备可用设备与监听地址
├─ RegisterMemory() → RdmaProviderDevice::RegisterMemory()
├─ Start()                        启动监听循环
├─ HandleClient()                 交换 HELLO、QP、MR、DONE
└─ Stop() / RemoveRanks()          收尾连接和资源
~~~

<details>
<summary>逐函数说明（13 项，按源码行号）</summary>

~~~text
RdmaProviderControlServer
├─ L46   ~RdmaProviderControlServer()  —  停止监听并清理客户端资源
├─ L54   Init()  —  打开 RDMA 卡并创建控制监听端点
├─ L103  RegisterMemory()  —  将同一块 Host 池注册到服务设备并记录 GVA
├─ L125  Start()  —  在池准备好之后启动接入线程
├─ L140  CleanupComplete()  —  确认设备和连接资源已全部回收
├─ L147  RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L177  GetConnectedProtocols()  —  返回与该 rank 实际连通的协议集合
├─ L191  Stop()  —  停止监听并释放客户端链路和设备
├─ L245  RemoveDisconnectedClients()  —  回收已断开控制连接的客户端
├─ L263  AcceptLoop()  —  接收新控制连接并安排握手
├─ L291  SelectDevice()  —  筛选可用端口并选择服务设备
├─ L329  PrepareHelloAck()  —  准备 Hello 应答中的池、设备和 QP 信息
└─ L361  HandleClient()  —  处理单个 Proxy 的控制握手及连接生命周期
~~~

</details>

### `rdma_provider_link.h`

声明 Device RDMA Provider 与 Proxy 的握手消息。MR 消息交付远端池地址、大小、访问 key，以及完成路径所需的信息。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_link.h#L34)

~~~text
Device RDMA 控制协议
├─ RdmaProviderLinkHello / RdmaProviderLinkHelloAck
├─ RdmaProviderLinkQpInfo
├─ RdmaProviderLinkMrInfo
└─ RdmaProviderLinkDone
~~~

<details>
<summary>逐函数说明（4 项，按源码行号）</summary>

~~~text
文件级函数
├─ L84   SendStruct()  —  按结构体长度完整发送控制数据
├─ L90   RecvStruct()  —  按固定结构大小接收握手数据
├─ L95   FromLinkQp()  —  从线上的 QP 描述还原设备参数
└─ L108  ToLinkQp()  —  把设备 QP 参数编码为握手结构
~~~

</details>

### `rdma_provider_device.h`

声明双方复用的 RDMA 设备级封装。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.h#L32)

~~~text
RdmaProviderDevice
├─ RegisterMr() / RegisterMemory()
├─ CreateQp() / CreateAiQp() / ModifyQp()
└─ SubmitTransfer() / WaitTransfer() / DestroyQp()
~~~

<details>
<summary>逐函数说明（18 项，按源码行号）</summary>

~~~text
RdmaProviderDevice
├─ L33   ~RdmaProviderDevice()  —  析构时关闭 Provider 设备
├─ L46   Open()  —  选择用户设备并打开通信上下文
├─ L47   Close()  —  释放设备注册和上下文引用
├─ L48   RegisterMemory()  —  注册 Host 池并保存设备地址、长度和 MR 句柄
├─ L49   RegisterMr()  —  向 RDMA 设备注册内存并取得 MR 信息
├─ L50   UnregisterMemory()  —  撤销当前池的 MR 登记
├─ L51   CreateQp()  —  创建供单条连接使用的队列对
├─ L52   ModifyQp()  —  按对端握手信息配置队列对
├─ L53   GetNotifySource()  —  获取通知所需的源地址与访问 key
├─ L54   DestroyQp()  —  销毁连接使用的队列对
├─ L57   CreateAiQp()  —  建立 AI 路径使用的队列对
├─ L60   GetAiSendCqDepth()  —  取得 AI 发送完成队列深度
├─ L65   UsesNotifyCompletion()  —  判断是否依赖 Notify 判断完成
├─ L67   SubmitTransfer()  —  向已准备的队列提交数据传输
├─ L70   WaitTransfer()  —  等待已提交传输达到完成条件
└─ L75   TryDestroyQp()  —  尝试销毁 QP，失败时保留待清理资源

文件级函数
├─ L79   RdmaProviderLinkReady()  —  检查握手和队列资源是否允许传输
└─ L80   ReleaseRegisteredMr()  —  注销 MR，失败时保留可重试的句柄
~~~

</details>

### `rdma_provider_device.cpp`

实现 MR 注册、QP 打开和传输完成。Provider 用它注册池，Proxy 用它处理本地注册区和传输请求。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.cpp#L389)

~~~text
RdmaProviderDevice
├─ RegisterMemory() → RegisterMr()
├─ CreateQp() / CreateAiQp() / ModifyQp()
├─ SubmitTransfer()
├─ WaitTransfer() → 完成通知资源
└─ TryDestroyQp()
~~~

<details>
<summary>逐函数说明（25 项，按源码行号）</summary>

~~~text
文件级函数
├─ L75   AiDepthFromEnv()  —  从环境参数读取 AI 队列深度
├─ L96   OpenNetService18()  —  打开对应版本的设备网络服务
├─ L109  CloseNetService18()  —  关闭对应版本的设备网络服务
├─ L118  FillTypicalQp()  —  填充标准队列对的配置字段
└─ L132  RdmaProviderLinkReady()  —  检查握手和队列资源是否允许传输

RdmaProviderDeviceContext
├─ L147  ~RdmaProviderDeviceContext()  —  关闭 RDMA 上下文持有的资源
├─ L181  OpenStream()  —  为完成通知创建执行流
└─ L190  CloseCompletionResources()  —  按依赖释放流和完成通知资源

RdmaProviderDevice
├─ L208  ~RdmaProviderDevice()  —  析构时关闭 Provider 设备
├─ L213  Close()  —  释放设备注册和上下文引用
└─ L239  Open()  —  选择用户设备并打开通信上下文

RdmaProviderDeviceContext
└─ L268  Open()  —  选择用户设备并打开通信上下文

RdmaProviderDevice
└─ L389  RegisterMr()  —  向 RDMA 设备注册内存并取得 MR 信息

文件级函数
└─ L440  ReleaseRegisteredMr()  —  注销 MR，失败时保留可重试的句柄

RdmaProviderDevice
├─ L465  RegisterMemory()  —  注册 Host 池并保存设备地址、长度和 MR 句柄
├─ L480  UnregisterMemory()  —  撤销当前池的 MR 登记
├─ L490  CreateQp()  —  创建供单条连接使用的队列对
├─ L531  CreateAiQp()  —  建立 AI 路径使用的队列对
├─ L594  ModifyQp()  —  按对端握手信息配置队列对
├─ L608  UsesNotifyCompletion()  —  判断是否依赖 Notify 判断完成
├─ L613  GetNotifySource()  —  获取通知所需的源地址与访问 key
├─ L632  SubmitTransfer()  —  向已准备的队列提交数据传输
├─ L694  WaitTransfer()  —  等待已提交传输达到完成条件
├─ L743  TryDestroyQp()  —  尝试销毁 QP，失败时保留待清理资源
└─ L773  DestroyQp()  —  销毁连接使用的队列对
~~~

</details>

### `rdma_provider_completion.h`

声明远端 signal 及本地完成等待对象，组织 stream、notify 等完成资源。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_completion.h#L26)

~~~text
RdmaProviderSignal
└─ Init() / Close()
RdmaProviderCompletion
├─ Init() / Close()
└─ SubmitFenceRead() / WaitFenceNotify()
~~~

<details>
<summary>逐函数说明（21 项，按源码行号）</summary>

~~~text
RdmaProviderSignal
├─ L28   RdmaProviderSignal()  —  保存用于分配信号的设备参数
├─ L29   ~RdmaProviderSignal()  —  退出时尝试注销并释放信号区
├─ L30   RdmaProviderSignal()  —  禁止复制构造，避免重复持有同一对象的资源
├─ L31   operator=()  —  禁止复制赋值，避免重复持有同一对象的资源
├─ L33   Init()  —  分配信号区，写入值 1 并注册为远端可读 MR
├─ L34   Close()  —  先注销信号 MR，再释放后备内存
├─ L35   GetAddress()  —  返回用于远端读取的信号地址
└─ L39   GetRkey()  —  返回信号区的远端访问 key

RdmaProviderCompletion
├─ L55   RdmaProviderCompletion()  —  保存该 QP 的完成控制参数
├─ L58   ~RdmaProviderCompletion()  —  析构时尝试关闭通知与流
├─ L59   RdmaProviderCompletion()  —  禁止复制构造，避免重复持有同一对象的资源
├─ L60   operator=()  —  禁止复制赋值，避免重复持有同一对象的资源
├─ L62   Init()  —  为本 QP 准备专用流和完成通知
├─ L63   SubmitFenceRead()  —  在先前传输之后提交有序读取作为完成栅栏
├─ L64   WaitFenceNotify()  —  等待栅栏读取对应的通知
├─ L65   Close()  —  依次释放流与通知，失败时保留资源供重试
├─ L66   UsesNativeStream()  —  判断是否采用原生流完成路径
├─ L70   SubmitNativeDoorbell()  —  通过原生流提交队列门铃
├─ L73   WaitNativeNotify()  —  在原生流上等待通知完成
├─ L74   SubmitDoorbell()  —  根据流类型提交门铃以触发设备执行
└─ L75   WaitRuntimeNotify()  —  通过运行时流等待完成通知
~~~

</details>

### `rdma_provider_completion.cpp`

实现 signal 注册、fence read、doorbell 和完成等待，按提交路径选用对应的通知资源。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_completion.cpp#L210)

~~~text
RdmaProviderSignal::Init() / Close()
RdmaProviderCompletion
├─ SubmitFenceRead() / WaitFenceNotify()
├─ SubmitNativeDoorbell() / WaitNativeNotify()
└─ Close()
~~~

<details>
<summary>逐函数说明（12 项，按源码行号）</summary>

~~~text
RdmaProviderSignal
├─ L34   ~RdmaProviderSignal()  —  退出时尝试注销并释放信号区
├─ L39   Init()  —  分配信号区，写入值 1 并注册为远端可读 MR
└─ L78   Close()  —  先注销信号 MR，再释放后备内存

RdmaProviderCompletion
├─ L109  ~RdmaProviderCompletion()  —  析构时尝试关闭通知与流
├─ L114  Init()  —  为本 QP 准备专用流和完成通知
├─ L210  SubmitFenceRead()  —  在先前传输之后提交有序读取作为完成栅栏
├─ L244  SubmitDoorbell()  —  根据流类型提交门铃以触发设备执行
├─ L257  WaitFenceNotify()  —  等待栅栏读取对应的通知
├─ L273  WaitRuntimeNotify()  —  通过运行时流等待完成通知
├─ L293  SubmitNativeDoorbell()  —  通过原生流提交队列门铃
├─ L316  WaitNativeNotify()  —  在原生流上等待通知完成
└─ L347  Close()  —  依次释放流与通知，失败时保留资源供重试
~~~

</details>

### `rdma_proxy_transport_manager.h`

声明 Proxy 直连管理器及每个 Provider 的连接信息，包括本地 MR 记录与批量 I/O 入口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.h#L36)

~~~text
RdmaProxyTransportManager
├─ Prepare() / ConnectRank()
├─ RegisterMemoryRegion()
├─ ReadRemoteBatchAsync() / WriteRemoteBatchAsync()
└─ Synchronize() / RemoveRanks()
~~~

<details>
<summary>逐函数说明（39 项，按源码行号）</summary>

~~~text
RdmaProxyTransportManager
├─ L38   RdmaProxyTransportManager()  —  记录 Proxy 的设备传输和链路状态
├─ L39   ~RdmaProxyTransportManager()  —  释放 Proxy 连接及注册资源
├─ L41   OpenDevice()  —  按传输选项打开本地通信资源
├─ L42   CloseDevice()  —  关闭设备通信并回收已建资源
├─ L43   RegisterMemoryRegion()  —  向传输后端登记内存范围和访问权限
├─ L44   UnregisterMemoryRegion()  —  按地址撤销内存注册
├─ L45   QueryHasRegistered()  —  检查请求区间是否已完整注册
├─ L46   QueryRegisteredRange()  —  查询包含目标地址的注册区边界
├─ L47   SupportsRegisteredRange()  —  明确支持返回完整的 MR 地址区间
├─ L51   QueryMemoryKey()  —  从本地注册记录导出 lkey 和 rkey
├─ L52   UpdateMemoryKey()  —  该协议的 key 无需改写地址，直接返回
├─ L53   GetConnectedProtocols()  —  确认池、QP 和控制连接仍可用后报告 Device RDMA
├─ L54   Prepare()  —  缓存 Provider 描述，描述变化时淘汰旧连接
├─ L55   ConnectRank()  —  查找已准备的池并复用或新建 RDMA 连接
├─ L56   RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L57   UpdateRankOptions()  —  刷新已知对端的传输配置
├─ L58   GetNic()  —  返回本端对外公布的网卡或端点
├─ L59   GetPrivateData()  —  不附加协议私有数据，返回空结构
├─ L60   ReadRemote()  —  同步把远端数据读到本地
├─ L61   WriteRemote()  —  同步把本地数据写到远端
├─ L62   ReadRemoteAsync()  —  提交远端读取，完成状态由同步接口处理
├─ L63   WriteRemoteAsync()  —  提交远端写入，完成状态由同步接口处理
├─ L64   Synchronize()  —  等待指定对端的在途操作
├─ L65   WriteRemoteBatchAsync()  —  以写模式进入 RemoteBatchIO，提交后按组等待
└─ L66   ReadRemoteBatchAsync()  —  以读模式进入 RemoteBatchIO，提交后按组等待

DoorbellStream
├─ L109  ~DoorbellStream()  —  销毁门铃提交所用的流
└─ L110  Reset()  —  清理当前门铃流的状态

RdmaProxyTransportManager
├─ L116  ConnectProvider()  —  连接 Provider 并交换池信息和 QP 参数
├─ L117  FindRegister()  —  按地址查找覆盖该请求的注册项
├─ L118  ReleaseRegister()  —  撤销注册并释放关联资源
├─ L119  RemoteIO()  —  处理单次远端访问并提交给相应链路
├─ L120  RemoteBatchIO()  —  校验整批地址并按链路提交，统一等待完成
├─ L121  LinkMutexFor()  —  取得保护目标链路的互斥锁
├─ L122  InvalidateLinkLocked()  —  持锁将故障连接标为不可用并清理
├─ L124  InitAicpu()  —  准备 AICPU 批量提交所需资源
├─ L125  CloseAicpu()  —  回收 AICPU 提交资源
├─ L126  SubmitAicpuBatch()  —  把一批传输交给 AICPU 执行
├─ L129  EnsureAicpuNotify()  —  按需建立 AICPU 完成通知
└─ L130  ReadAndCheckAicpuOut()  —  取回 AICPU 输出并检查执行结果
~~~

</details>

### `rdma_proxy_transport_manager.cpp`

从 Provider 控制 URL 发起连接并交换 QP、MR。读写时以池内偏移换算远端地址，使用本地 buffer 的注册信息提交。AICPU 初始化成功时可走 AI QP。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L390)

~~~text
RdmaProxyTransportManager
├─ OpenDevice() → InitAicpu()      按开关和初始化结果选提交方式
├─ RegisterMemoryRegion()
├─ Prepare() / ConnectRank()
│  └─ ConnectProvider()           保存 QP、远端 MR、池范围与控制连接
├─ ReadRemoteBatchAsync() / WriteRemoteBatchAsync()
│  └─ RemoteBatchIO()
│     ├─ SubmitAicpuBatch()       AICPU 路径
│     └─ → RdmaProviderDevice::SubmitTransfer() / WaitTransfer()
└─ RemoveRanks() / CloseDevice()
~~~

<details>
<summary>逐函数说明（43 项，按源码行号）</summary>

~~~text
AicpuDeviceBuffer
├─ L69   ~AicpuDeviceBuffer()  —  释放 AICPU 使用的设备缓冲区
├─ L74   Ensure()  —  确保设备缓冲区容量满足本次请求
├─ L88   Device()  —  返回设备侧缓冲区指针
├─ L93   Reset()  —  释放并重置 AICPU 设备缓冲区
└─ L99   Release()  —  释放当前设备内存并重置记录

文件级函数
└─ L112  CreateProxyDoorbellStream()  —  创建 Proxy 使用的门铃流

RdmaProxyTransportManager
├─ L140  ~RdmaProxyTransportManager()  —  释放 Proxy 连接及注册资源
├─ L151  OpenDevice()  —  按传输选项打开本地通信资源
├─ L174  CloseDevice()  —  关闭设备通信并回收已建资源
├─ L218  RegisterMemoryRegion()  —  向传输后端登记内存范围和访问权限
├─ L255  ReleaseRegister()  —  撤销注册并释放关联资源
├─ L264  UnregisterMemoryRegion()  —  按地址撤销内存注册
├─ L280  QueryHasRegistered()  —  检查请求区间是否已完整注册
├─ L286  QueryRegisteredRange()  —  查询包含目标地址的注册区边界
├─ L297  QueryMemoryKey()  —  从本地注册记录导出 lkey 和 rkey
├─ L308  UpdateMemoryKey()  —  该协议的 key 无需改写地址，直接返回
├─ L314  GetConnectedProtocols()  —  确认池、QP 和控制连接仍可用后报告 Device RDMA
├─ L328  Prepare()  —  缓存 Provider 描述，描述变化时淘汰旧连接
├─ L361  ConnectRank()  —  查找已准备的池并复用或新建 RDMA 连接
├─ L390  ConnectProvider()  —  连接 Provider 并交换池信息和 QP 参数
├─ L529  RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L551  UpdateRankOptions()  —  刷新已知对端的传输配置
├─ L556  GetNic()  —  返回本端对外公布的网卡或端点
├─ L561  GetPrivateData()  —  不附加协议私有数据，返回空结构
├─ L566  FindRegister()  —  按地址查找覆盖该请求的注册项
├─ L578  WriteRemote()  —  同步把本地数据写到远端
├─ L583  ReadRemote()  —  同步把远端数据读到本地
├─ L588  LinkMutexFor()  —  取得保护目标链路的互斥锁
├─ L598  InvalidateLinkLocked()  —  持锁将故障连接标为不可用并清理
└─ L616  InitAicpu()  —  准备 AICPU 批量提交所需资源

DoorbellStream
├─ L665  ~DoorbellStream()  —  销毁门铃提交所用的流
└─ L670  Reset()  —  清理当前门铃流的状态

RdmaProxyTransportManager
├─ L683  CloseAicpu()  —  回收 AICPU 提交资源
├─ L700  EnsureAicpuNotify()  —  按需建立 AICPU 完成通知
├─ L725  ReadAndCheckAicpuOut()  —  取回 AICPU 输出并检查执行结果
├─ L746  SubmitAicpuBatch()  —  把一批传输交给 AICPU 执行
├─ L902  RemoteIO()  —  处理单次远端访问并提交给相应链路
├─ L990  ReadRemoteAsync()  —  提交远端读取，完成状态由同步接口处理
├─ L995  WriteRemoteAsync()  —  提交远端写入，完成状态由同步接口处理
├─ L1000 Synchronize()  —  等待指定对端的在途操作
├─ L1061 WriteRemoteBatchAsync()  —  以写模式进入 RemoteBatchIO，提交后按组等待
├─ L1066 ReadRemoteBatchAsync()  —  以读模式进入 RemoteBatchIO，提交后按组等待
└─ L1073 RemoteBatchIO()  —  先校验整批地址，再走 AICPU 或每组最多 1024 条工作请求的提交与等待
~~~

</details>

## 7. Device URMA

### `urma_provider_control_server.h`

声明 Provider 服务、peer 会话、握手和同步池间拷贝入口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h#L33)

~~~text
UrmaProviderControlServer
├─ Init() / RegisterMemory() / Start()
├─ HandleClient() / RemoveRanks()
└─ DataCopy() / BatchDataCopy()
~~~

<details>
<summary>逐函数说明（32 项，按源码行号）</summary>

~~~text
UrmaProviderControlServer
├─ L35   ~UrmaProviderControlServer()  —  停止 URMA 控制服务并回收会话
├─ L36   Init()  —  打开 URMA 设备并准备控制监听地址
├─ L37   RegisterMemory()  —  逐卡注册 Host 池并记录对外发布的 GVA
├─ L38   Start()  —  确认各卡注册成功后启动握手接入线程
├─ L39   Stop()  —  停止接收连接，清理对端会话和设备
├─ L40   CleanupComplete()  —  确认设备和连接资源已全部回收
├─ L41   GetControlUrl()  —  返回供对端发现的服务地址
├─ L45   RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L46   GetConnectedProtocols()  —  返回与该 rank 实际连通的协议集合
├─ L47   GetPeerRanks()  —  列出当前服务掌握的对端 rank
├─ L48   DataCopy()  —  校验迁移条件后执行单笔 Provider 间同步 G2G
└─ L50   BatchDataCopy()  —  校验 Provider 迁移条件并批量执行池间拷贝

Session
├─ L55   Session()  —  记录新控制会话的连接和状态
└─ L56   ~Session()  —  关闭会话持有的控制资源

UrmaProviderControlServer
├─ L67   AcceptLoop()  —  接收新控制连接并安排握手
├─ L68   HandleClient()  —  处理单个 Proxy 的控制握手及连接生命周期
├─ L69   RemoveEndedSession()  —  从会话表移除已结束项
├─ L70   ReleaseSession()  —  释放单个会话占用的设备和链路状态
├─ L71   AcceptPeerSession()  —  登记新会话并检查是否可接受该对端
├─ L73   ValidHelloMessage()  —  校验握手首帧的类型和对端参数
├─ L74   PeerSessionRejected()  —  检查连接代次等条件，拒绝已过期的会话
├─ L75   CollectConnectableCards()  —  枚举能与该对端建链的设备
├─ L76   SelectCard()  —  在可连设备中选择本次握手的卡
├─ L78   PrepareOffer()  —  构造端点、通道端口和池 key 的提议
├─ L80   FinalizeHandshake()  —  确认双方准备成功后发布可用会话
├─ L82   ServeQuiesceLoop()  —  在控制连接上等待静默或退出请求
├─ L83   DrainPeerSession()  —  停收新操作并等待该会话的在途传输结束
├─ L84   Send()  —  按会话和截止时间发送控制帧
├─ L85   CheckCopyOptions()  —  限制 Provider 的拷贝方向、流和执行方式
├─ L86   RegisterPeerPool()  —  把本端已映射的池注册到对端访问客户端
├─ L87   SubmitPeerBatch()  —  向对端客户端提交池间迁移批次
└─ L89   CleanupCards()  —  逐卡关闭 URMA 设备并检查清理结果
~~~

</details>

### `urma_provider_control_server.cpp`

负责注册池、接受设备握手、发布 OFFER 和确认连接。离组时排空会话。Provider 发起的同步 Device URMA G2G 也有此处的入口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L237)

~~~text
UrmaProviderControlServer
├─ RegisterMemory() → UrmaProviderDevice::RegisterMemory()
├─ HandleClient()
│  ├─ PrepareOffer()                设备端点、池 GVA、容量、memory key
│  ├─ FinalizeHandshake()           READY / ACK
│  └─ ServeQuiesceLoop()            DRAIN / QUIESCED
├─ RemoveRanks() / ReleaseSession()
└─ DataCopy() / BatchDataCopy()     用于同步池间拷贝
~~~

<details>
<summary>逐函数说明（30 项，按源码行号）</summary>

~~~text
Session
└─ L28   ~Session()  —  关闭会话持有的控制资源

UrmaProviderControlServer
├─ L33   ~UrmaProviderControlServer()  —  停止 URMA 控制服务并回收会话
├─ L37   Init()  —  打开 URMA 设备并准备控制监听地址
├─ L78   RegisterMemory()  —  逐卡注册 Host 池并记录对外发布的 GVA
├─ L97   Start()  —  确认各卡注册成功后启动握手接入线程
├─ L109  Send()  —  按会话和截止时间发送控制帧
├─ L115  AcceptLoop()  —  接收新控制连接并安排握手
├─ L148  HandleClient()  —  处理单个 Proxy 的控制握手及连接生命周期
├─ L176  AcceptPeerSession()  —  登记新会话并检查是否可接受该对端
├─ L194  ValidHelloMessage()  —  校验握手首帧的类型和对端参数
├─ L201  PeerSessionRejected()  —  检查连接代次等条件，拒绝已过期的会话
├─ L213  CollectConnectableCards()  —  枚举能与该对端建链的设备
├─ L224  SelectCard()  —  在可连设备中选择本次握手的卡
├─ L237  PrepareOffer()  —  构造端点、通道端口和池 key 的提议
├─ L266  FinalizeHandshake()  —  确认双方准备成功后发布可用会话
├─ L297  ServeQuiesceLoop()  —  在控制连接上等待静默或退出请求
├─ L324  DrainPeerSession()  —  停收新操作并等待该会话的在途传输结束
├─ L335  RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L380  RemoveEndedSession()  —  从会话表移除已结束项
├─ L403  ReleaseSession()  —  释放单个会话占用的设备和链路状态
├─ L424  GetConnectedProtocols()  —  返回与该 rank 实际连通的协议集合
├─ L442  GetPeerRanks()  —  列出当前服务掌握的对端 rank
├─ L450  CleanupCards()  —  逐卡关闭 URMA 设备并检查清理结果
├─ L464  CheckCopyOptions()  —  限制 Provider 的拷贝方向、流和执行方式
├─ L479  DataCopy()  —  校验迁移条件后执行单笔 Provider 间同步 G2G
├─ L516  BatchDataCopy()  —  校验 Provider 迁移条件并批量执行池间拷贝
├─ L557  SubmitPeerBatch()  —  向对端客户端提交池间迁移批次
├─ L588  RegisterPeerPool()  —  把本端已映射的池注册到对端访问客户端
├─ L606  Stop()  —  停止接收连接，清理对端会话和设备
└─ L634  CleanupComplete()  —  确认设备和连接资源已全部回收
~~~

</details>

### `urma_provider_protocol.h`

声明消息类型、消息结构和收发接口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.h#L18)

~~~text
UrmaProviderMessageType
├─ HELLO → OFFER → READY → ACK
└─ DRAIN → QUIESCED
UrmaProviderMessage
└─ SendUrmaProviderMessage() / ReceiveUrmaProviderMessage()
~~~

<details>
<summary>逐函数说明（3 项，按源码行号）</summary>

~~~text
文件级函数
├─ L31   UrmaProviderDeadline()  —  计算本次控制收发的截止时间
├─ L32   SendUrmaProviderMessage()  —  按协议编码并限时发送控制帧
└─ L33   ReceiveUrmaProviderMessage()  —  限时接收帧头和正文并检查格式
~~~

</details>

### `urma_provider_protocol.cpp`

实现控制消息编解码。OFFER 附带池描述、设备通道端口、传输私有信息与 memory key。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp#L51)

~~~text
SendUrmaProviderMessage()
└─ → provider_control::SendAll()
ReceiveUrmaProviderMessage()
└─ → provider_control::RecvAll()   检查格式并还原描述
~~~

<details>
<summary>逐函数说明（6 项，按源码行号）</summary>

~~~text
文件级函数
├─ L28   Append()  —  按大端顺序追加指定位宽的整数
├─ L33   Read()  —  按大端顺序将字节还原为整数
├─ L40   Invalid()  —  记录控制帧无效原因并返回参数错误
├─ L46   UrmaProviderDeadline()  —  计算本次控制收发的截止时间
├─ L51   SendUrmaProviderMessage()  —  按协议编码并限时发送控制帧
└─ L94   ReceiveUrmaProviderMessage()  —  限时接收帧头和正文并检查格式
~~~

</details>

### `urma_provider_device.h`

声明 Provider 的单设备包装及其底层 URMA transport。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h#L18)

~~~text
UrmaProviderDevice
├─ RegisterMemory()
└─ DeviceUrmaTransportManager
~~~

<details>
<summary>逐函数说明（14 项，按源码行号）</summary>

~~~text
UrmaProviderDevice
├─ L20   UrmaProviderDevice()  —  创建 Provider 持有的 URMA 管理器
├─ L21   ~UrmaProviderDevice()  —  退出时关闭设备和注册资源
├─ L22   UrmaProviderDevice()  —  禁止复制构造，避免重复持有同一对象的资源
├─ L23   operator=()  —  禁止复制赋值，避免重复持有同一对象的资源
├─ L24   Open()  —  选择用户设备并打开通信上下文
├─ L25   RegisterMemory()  —  在当前卡登记 Host 池并保留设备侧映射地址
├─ L26   Close()  —  释放设备注册和上下文引用
├─ L27   CleanupComplete()  —  确认设备和连接资源已全部回收
├─ L28   Transport()  —  取得可操作的设备 URMA 管理器
├─ L32   Transport()  —  只读访问设备 URMA 管理器
├─ L36   GetPhysicalId()  —  读出设备物理编号
├─ L40   GetContext()  —  取得该设备的 ACL 上下文
├─ L44   GetMappedHostAddress()  —  查询 Host 池在设备侧的映射地址
└─ L48   IsMemoryRegistered()  —  判断池内存是否已注册成功
~~~

</details>

### `urma_provider_device.cpp`

打开对应设备上下文，通过该设备的 transport 注册同一 Host DRAM 池。Provider 可由多个此类对象服务不同设备。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp#L57)

~~~text
UrmaProviderDevice
└─ RegisterMemory() → DeviceUrmaTransportManager 的内存注册
设备上下文 → UrmaProviderContext
~~~

<details>
<summary>逐函数说明（6 项，按源码行号）</summary>

~~~text
UrmaProviderDevice
├─ L18   UrmaProviderDevice()  —  创建 Provider 持有的 URMA 管理器
├─ L20   ~UrmaProviderDevice()  —  退出时关闭设备和注册资源
├─ L32   Open()  —  选择用户设备并打开通信上下文
├─ L57   RegisterMemory()  —  在当前卡登记 Host 池并保留设备侧映射地址
├─ L83   Close()  —  释放设备注册和上下文引用
└─ L117  CleanupComplete()  —  确认设备和连接资源已全部回收
~~~

</details>

### `urma_proxy_transport_manager.h`

声明 Proxy 端的直连会话、握手和数据面转发接口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.h#L21)

~~~text
UrmaProxyTransportManager
├─ Prepare() / ConnectRank()
├─ RunHandshake() / AcceptProviderOffer()
└─ TransferRemoteBatchAsync() / RemoveRanks()
~~~

<details>
<summary>逐函数说明（35 项，按源码行号）</summary>

~~~text
UrmaProxyTransportManager
├─ L23   ~UrmaProxyTransportManager()  —  关闭控制链路并回收设备资源
├─ L24   OpenDevice()  —  按传输选项打开本地通信资源
├─ L25   CloseDevice()  —  关闭设备通信并回收已建资源
├─ L26   CurrentThreadPendingCount()  —  统计当前线程仍未完成的传输
├─ L30   CleanupComplete()  —  确认设备和连接资源已全部回收
├─ L34   RegisterMemoryRegion()  —  向传输后端登记内存范围和访问权限
├─ L35   RegisterMappedHostMemory()  —  将已有 Host 映射交给设备传输层注册
├─ L36   UnregisterMemoryRegion()  —  按地址撤销内存注册
├─ L37   QueryHasRegistered()  —  检查请求区间是否已完整注册
├─ L38   QueryMemoryKey()  —  取得目标地址对应的传输 key
├─ L39   UpdateMemoryKey()  —  把映射后的地址更新到传输 key
├─ L40   Prepare()  —  筛选 Provider 并校验控制 URL，缓存后续握手参数
├─ L41   UpdateRankOptions()  —  刷新已知对端的传输配置
├─ L42   ConnectRank()  —  建立或确认到指定 rank 的连接
├─ L43   RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L44   GetConnectedProtocols()  —  返回与该 rank 实际连通的协议集合
├─ L45   GetNic()  —  返回本端对外公布的网卡或端点
├─ L46   GetPrivateData()  —  返回建链时交换的协议私有数据
├─ L47   ReadRemote()  —  同步把远端数据读到本地
├─ L48   WriteRemote()  —  同步把本地数据写到远端
├─ L49   ReadRemoteAsync()  —  提交远端读取，完成状态由同步接口处理
├─ L50   WriteRemoteAsync()  —  提交远端写入，完成状态由同步接口处理
├─ L51   ReadRemoteBatchAsync()  —  校验链路再转发旧批读接口，底层要求改走多 rank
├─ L52   WriteRemoteBatchAsync()  —  校验链路再转发旧批写接口，底层要求改走多 rank
├─ L53   Synchronize()  —  等待指定对端的在途操作
├─ L54   SynchronizeRanks()  —  等待一组对端的在途操作
└─ L55   TransferRemoteBatchAsync()  —  按 rank 分组提交批次并标出需另行处理的条目

Link
└─ L61   ~Link()  —  销毁单条连接的控制资源

UrmaProxyTransportManager
├─ L68   Drain()  —  阻止继续提交并等待在途操作完成
├─ L69   RunHandshake()  —  发起 Hello、接收 Offer 并确认通道就绪
├─ L71   AcceptProviderOffer()  —  校验 Provider 提议并导入远端池与端点
├─ L73   CompleteReadyAck()  —  完成 READY 确认后使连接可用
├─ L75   AbortRankConnect()  —  建链中止时撤销该 rank 的临时资源
├─ L77   QueryConnectedProtocols()  —  结合控制会话和设备状态判定连通协议
└─ L78   ControlLoop()  —  监视控制连接并响应静默、断开和清理请求
~~~

</details>

### `urma_proxy_transport_manager.cpp`

Proxy 发起 HELLO，用 OFFER 中的 key 和设备通道信息准备传输。READY/ACK 完成才标记链路可用，数据提交交给设备 transport。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L200)

~~~text
UrmaProxyTransportManager
├─ Prepare()                       保存对端 Provider 描述
├─ ConnectRank()
│  └─ RunHandshake()
│     ├─ AcceptProviderOffer()     memory key 对齐本端使用的池 GVA
│     └─ CompleteReadyAck()
├─ TransferRemoteBatchAsync() → DeviceUrmaTransportManager
└─ RemoveRanks() / CloseDevice()
~~~

<details>
<summary>逐函数说明（34 项，按源码行号）</summary>

~~~text
文件级函数
└─ L27   ValidPoolOffer()  —  校验提供端返回的池地址、长度和注册描述

Link
└─ L61   ~Link()  —  销毁单条连接的控制资源

UrmaProxyTransportManager
├─ L66   ~UrmaProxyTransportManager()  —  关闭控制链路并回收设备资源
├─ L82   OpenDevice()  —  按传输选项打开本地通信资源
├─ L100  CloseDevice()  —  关闭设备通信并回收已建资源
├─ L124  RegisterMemoryRegion()  —  向传输后端登记内存范围和访问权限
├─ L129  RegisterMappedHostMemory()  —  将已有 Host 映射交给设备传输层注册
├─ L140  UnregisterMemoryRegion()  —  按地址撤销内存注册
├─ L145  QueryHasRegistered()  —  检查请求区间是否已完整注册
├─ L149  QueryMemoryKey()  —  取得目标地址对应的传输 key
├─ L153  UpdateMemoryKey()  —  把映射后的地址更新到传输 key
├─ L157  GetNic()  —  返回本端对外公布的网卡或端点
├─ L161  GetPrivateData()  —  返回建链时交换的协议私有数据
├─ L165  Prepare()  —  筛选 Provider 并校验控制 URL，缓存后续握手参数
├─ L196  UpdateRankOptions()  —  刷新已知对端的传输配置
├─ L200  ConnectRank()  —  建立或确认到指定 rank 的连接
├─ L240  RunHandshake()  —  发起 Hello、接收 Offer 并确认通道就绪
├─ L259  AcceptProviderOffer()  —  校验 Provider 提议并导入远端池与端点
├─ L280  CompleteReadyAck()  —  完成 READY 确认后使连接可用
├─ L307  AbortRankConnect()  —  建链中止时撤销该 rank 的临时资源
├─ L329  Drain()  —  阻止继续提交并等待在途操作完成
├─ L350  RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L387  ControlLoop()  —  监视控制连接并响应静默、断开和清理请求
├─ L433  GetConnectedProtocols()  —  返回与该 rank 实际连通的协议集合
├─ L437  QueryConnectedProtocols()  —  结合控制会话和设备状态判定连通协议
├─ L459  ReadRemote()  —  同步把远端数据读到本地
├─ L464  WriteRemote()  —  同步把本地数据写到远端
├─ L469  ReadRemoteAsync()  —  提交远端读取，完成状态由同步接口处理
├─ L476  WriteRemoteAsync()  —  提交远端写入，完成状态由同步接口处理
├─ L483  ReadRemoteBatchAsync()  —  校验链路再转发旧批读接口，底层要求改走多 rank
├─ L490  WriteRemoteBatchAsync()  —  校验链路再转发旧批写接口，底层要求改走多 rank
├─ L497  Synchronize()  —  等待指定对端的在途操作
├─ L502  SynchronizeRanks()  —  等待一组对端的在途操作
└─ L507  TransferRemoteBatchAsync()  —  按 rank 分组提交批次并标出需另行处理的条目
~~~

</details>

### `device_urma_transport_manager.h`

声明共享的设备 URMA transport。Provider 注册内存和 Proxy 提交读写最终都会使用它。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L74)

~~~text
DeviceUrmaTransportManager
├─ RegisterMemoryRegion() / RegisterMappedHostMemory()
├─ ReadRemoteBatchAsync() / WriteRemoteBatchAsync()
└─ TransferRemoteBatchAsync() / Synchronize()
~~~

<details>
<summary>逐函数说明（119 项，按源码行号）</summary>

~~~text
DeviceUrmaTransportManager
├─ L76   DeviceUrmaTransportManager()  —  初始化 URMA 传输管理状态
├─ L78   ~DeviceUrmaTransportManager()  —  析构时关闭传输设备
├─ L80   OpenDevice()  —  按传输选项打开本地通信资源
├─ L82   CloseDevice()  —  关闭设备通信并回收已建资源
├─ L83   OpenDeviceOnUserDevice()  —  按调用方指定的设备号建立传输环境
├─ L84   RegisterMappedHostMemory()  —  将已有 Host 映射交给设备传输层注册
├─ L85   WaitRankReady()  —  等指定 rank 的设备通道就绪
├─ L86   GetConnectedProtocols()  —  返回与该 rank 实际连通的协议集合
├─ L87   CleanupComplete()  —  确认设备和连接资源已全部回收
├─ L88   CurrentThreadPendingCount()  —  统计当前线程仍未完成的传输
├─ L89   CanConnectPeer()  —  根据端点与协议判断能否连接对端
├─ L90   GetPhysicalDeviceId()  —  取当前物理设备编号
├─ L94   EnableStandaloneLifecycle()  —  启用独立部署的资源生命周期并记录是否被动建链
├─ L95   SetProtocolOverride()  —  指定协议选择的覆盖值
├─ L99   GetSelectedProtocol()  —  返回最终选中的传输协议
├─ L103  BeginRankDrain()  —  阻止向目标 rank 继续提交并开始排空
├─ L104  IsRankDrained()  —  确认该对端不再有未完成请求
├─ L107  ReleaseThreadLocalBuffers()  —  释放当前线程使用的临时传输缓冲区
├─ L109  RegisterMemoryRegion()  —  向传输后端登记内存范围和访问权限
├─ L111  UnregisterMemoryRegion()  —  按地址撤销内存注册
├─ L113  QueryHasRegistered()  —  检查请求区间是否已完整注册
├─ L115  QueryMemoryKey()  —  取得目标地址对应的传输 key
├─ L117  UpdateMemoryKey()  —  把映射后的地址更新到传输 key
├─ L119  Prepare()  —  用默认通道端口 0 进入准备流程
├─ L120  Prepare()  —  按指定设备通道端口导入 key 并准备对端通道
├─ L122  ConnectRank()  —  建立或确认到指定 rank 的连接
├─ L124  RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L126  UpdateRankOptions()  —  刷新已知对端的传输配置
├─ L128  GetNic()  —  返回本端对外公布的网卡或端点
├─ L130  GetPrivateData()  —  返回建链时交换的协议私有数据
├─ L132  ReadRemote()  —  同步把远端数据读到本地
├─ L134  WriteRemote()  —  同步把本地数据写到远端
├─ L136  ReadRemoteAsync()  —  提交远端读取，完成状态由同步接口处理
├─ L138  WriteRemoteAsync()  —  提交远端写入，完成状态由同步接口处理
├─ L140  WriteRemoteBatchAsync()  —  旧单 rank 批写入口报错，使用 TransferRemoteBatchAsync
├─ L142  PrepareDeviceGather()  —  按布局预备设备侧聚集资源
├─ L143  DeviceGather()  —  发起设备侧聚集操作
├─ L145  PrepareDeviceCopy()  —  按规模预建设备侧拷贝资源
├─ L146  DeviceCopy()  —  执行已准备的设备侧拷贝
├─ L148  ReadRemoteBatchAsync()  —  旧单 rank 批读入口报错，使用 TransferRemoteBatchAsync
├─ L150  TransferRemoteBatchAsync()  —  按 rank 分组提交批次并标出需另行处理的条目
├─ L154  Synchronize()  —  等待指定对端的在途操作
└─ L156  SynchronizeRanks()  —  等待一组对端的在途操作

PinnedHostBufferDeleter
├─ L199  PinnedHostBufferDeleter()  —  将待同步的流初始化为空
├─ L201  Synchronize()  —  等待锁页缓冲区关联流完成后清空待同步标记
└─ L202  operator()()  —  同步后回收锁页 Host 缓冲区

ThreadContext
├─ L250  ThreadContext()  —  构造线程私有的流、通知和请求状态
└─ L251  ~ThreadContext()  —  释放该线程持有的传输上下文资源

DeviceUrmaTransportManager
├─ L261  GetContextRegistry()  —  取线程上下文的注册表
├─ L280  PrepareGatherPeer()  —  准备聚集操作所依赖的对端信息
├─ L281  AllocateGatherStorage()  —  分配聚集描述符与临时区
├─ L283  SubmitGather()  —  向设备提交聚集任务
├─ L284  ReleaseGatherResources()  —  释放聚集使用的存储和句柄
├─ L298  BindDeviceCopyPoolLocked()  —  持锁关联设备拷贝所用的内存池
├─ L299  AllocateDeviceCopyStorage()  —  预分配设备拷贝的工作区
├─ L300  InitDeviceCopyLanes()  —  初始化并行拷贝通道
├─ L301  ReleaseDeviceCopyResources()  —  归还设备拷贝相关存储与句柄
├─ L302  CleanupDeviceCopyResourcesLocked()  —  持锁清理设备拷贝的资源状态
├─ L305  RegisterMemoryRegionLocked()  —  持锁执行内存登记并记录导出信息
├─ L306  InitLocalDeviceInfoLocked()  —  获取本端设备、拓扑与网络标识
├─ L307  OpenEndpointResourcesLocked()  —  打开通信端点及其关联资源
├─ L308  BuildLocalEndpointDescLocked()  —  根据选定协议生成本地端点描述
├─ L309  BuildLocalEidEndpointDescLocked()  —  用 EID 构造本地端点
├─ L310  BuildLocalUboeEndpointDescLocked()  —  构造 UBoE 协议的本地端点
├─ L311  BuildLocalEndpointsDescLocked()  —  生成本机多个可选端点的描述
├─ L312  CreateEndpointAndInitResourcesLocked()  —  创建单个端点并准备附属资源
├─ L313  CreateEndpointsAndInitResourcesLocked()  —  逐个创建端点并初始化通信资源
├─ L314  InitDeviceTransferFlagLocked()  —  初始化设备传输使用的标志区
├─ L315  RollbackOpenDeviceLocked()  —  逆序释放未完成打开流程创建的资源
├─ L316  EnsureDeviceKernelLoadedLocked()  —  按需加载传输所需的设备内核
├─ L317  DestroyRankChannelsAndThread()  —  销毁目标 rank 的通道和通信线程
├─ L318  UnimportPeerImportsAndFlag()  —  撤销对端内存和传输标志的导入
├─ L319  CleanupPeerRankState()  —  统一回收一个对端的通信状态
├─ L320  CleanupLocalRegistrationsLocked()  —  清理本端注册过的内存区域
├─ L322  FindLocalRegistrationLocked()  —  查找覆盖本地地址的注册项
├─ L323  CorrectLocalRegAddressLocked()  —  将本地地址修正到注册使用的地址空间
├─ L324  FindRemoteRegistrationLocked()  —  按对端和地址查询远端注册区
├─ L326  ImportRemoteMemKeysLocked()  —  导入远端 key 并记录可访问区间
├─ L329  PreparePeerChannelsLocked()  —  为待连接成员准备通道资源
├─ L331  BuildPeerChannelDesc()  —  组合两端端点和通道参数
├─ L333  CreatePeerChannelsLocked()  —  创建面向对端的设备通信通道
├─ L335  RollbackPendingPrepareResourcesLocked()  —  撤销本轮 Prepare 尚未生效的资源
├─ L336  RemoveRankLocked()  —  持锁移除成员并清理已导入的状态
├─ L338  RemoteIo()  —  执行单个对端的读取或写入
├─ L339  StageAndLaunchTransfer()  —  将传输描述送入设备并启动任务
├─ L343  ValidateMultiRankBatchLocked()  —  检查多 rank 批次的索引和地址输入
├─ L345  ResolveMultiRankGroupLocked()  —  解析一个 rank 分组内的请求
├─ L349  ResolveMultiRankIoLocked()  —  解析批次中的一笔传输及其注册情况
├─ L353  ResolveLocalAddressLocked()  —  把本地指针换成设备可用地址
├─ L354  ResolveRemoteAddressLocked()  —  将对端地址映射到已导入的内存
├─ L356  BuildTransferDesc()  —  把解析后的地址与长度组合成传输描述符
├─ L358  PrepareMultiRankMarkersLocked()  —  为参与本批次的各 rank 准备完成标记
├─ L361  FlattenMultiRankDescriptorsLocked()  —  把各组描述符连续排列供设备读取
├─ L367  ResolveAndFlattenMultiRankBatchLocked()  —  解析多 rank 请求并合并可直传的描述符
├─ L375  LaunchMultiRankBatchLocked()  —  启动已经整理好的多 rank 传输
├─ L380  StageAndLaunchMultiTransfer()  —  搬运合并后的描述符并发射设备任务
├─ L390  GetTlsContext()  —  取得当前线程的传输上下文
├─ L392  GetCompletionContext()  —  定位等待完成事件需要的上下文
├─ L394  LookupOrCreateContextLocked()  —  持锁复用或创建线程上下文
├─ L395  InitThreadContextLocked()  —  关联线程的 ACL 流及传输资源
├─ L398  MarkRanksFaulted()  —  标记本次失败涉及的对端
├─ L399  UnmarkRankFaulted()  —  清除指定对端的故障标志
├─ L400  IsRankFaulted()  —  查询指定对端是否处于故障状态
├─ L403  InitNotifyPoolLocked()  —  初始化可复用的 Notify 资源池
├─ L404  GrowNotifyPool()  —  在可用通知不足时扩容
├─ L405  InitNotifyResource()  —  创建单个完成通知资源
├─ L406  CleanupNotifyResource()  —  销毁一个通知的设备资源
├─ L407  CleanupNotifyPoolLocked()  —  持锁释放整个通知池
├─ L408  AcquireNotifyResource()  —  从空闲池取出一个完成通知
├─ L409  ReleaseNotifyResource()  —  归还可复用的完成通知
├─ L411  CloseDeviceCleanupResourcesLocked()  —  关闭设备时集中清理注册、通道与工作区
├─ L413  GetDeviceKernelFunc()  —  查找待发射的设备内核函数
├─ L414  ReleaseDeviceTransferBuffers()  —  释放内核传输所用的设备缓冲区
├─ L415  EnsureKernelLaunchBufferCapacity()  —  确保内核参数缓冲区能容纳本次批量
├─ L416  ReleasePendingTransfersLocked()  —  清理仍在跟踪的传输与完成资源
├─ L418  ExtractRankPending()  —  取出指定 rank 的待完成记录
├─ L420  SynchronizePreSubmittedNotifiesLocked()  —  同步已提前提交的通知
├─ L422  PrepareKernelLaunchBuffers()  —  准备内核启动所需的主机和设备缓冲区
└─ L428  LaunchDeviceKernelBatch()  —  按批把传输内核提交到设备流
~~~

</details>

### `device_urma_transport_manager.cpp`

执行设备端内存注册、批量描述转换、提交和完成同步。这是远端 D2rH/rH2D 的数据路径。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2977)

~~~text
DeviceUrmaTransportManager
├─ RegisterMemoryRegion() / RegisterMappedHostMemory()
├─ TransferRemoteBatchAsync()
├─ ReadRemoteBatchAsync() / WriteRemoteBatchAsync()
└─ Synchronize() / SynchronizeRanks()
~~~

<details>
<summary>逐函数说明（138 项，按源码行号）</summary>

~~~text
文件级函数
├─ L74   GetHcommChannelQos()  —  读取并校验 HCOMM 通道 QoS
├─ L91   GetUboeEnabled()  —  读取是否启用 UBoE
├─ L105  PackNotifyFreeHead()  —  把通知空闲链表头的索引和版本打包
├─ L110  NotifyFreeHeadIndex()  —  提取空闲表头索引
├─ L115  NotifyFreeHeadVersion()  —  提取空闲表头版本号
├─ L120  ToUrmaMemoryType()  —  把注册标志换成 URMA 内存类型
├─ L128  ToUrmaMem()  —  生成 URMA 内存描述
├─ L133  IsValidMem()  —  检查内存描述是否有效
├─ L139  IsEmptyMemoryKey()  —  判断导出的内存 key 是否为空
├─ L144  SameMem()  —  比较两段内存是否完全一致
├─ L149  Overlaps()  —  检测两个内存区间是否重叠
├─ L157  ToUrmaCommMem()  —  转换为通信库接受的内存描述
├─ L166  IsFM16Product()  —  识别 FM16 产品型号
├─ L177  CheckAndGetUrmaExportDescInfo()  —  校验导出 key 并提取端点所需描述
├─ L217  IsSupportedMemoryFlags()  —  筛选允许注册的内存标志
├─ L224  RecordUrmaIoMetrics()  —  记录本轮 URMA 读写指标
├─ L238  ParsePrivateDataToEndpointDesc()  —  从私有数据还原对端端点描述
├─ L304  ProtocolMatchesRequestedBits()  —  判断协议是否命中用户请求位
├─ L312  IsHostPeerScene()  —  识别目标为 Host 的通信场景
├─ L317  FindUrmaProtocolTableEntry()  —  从协议表查找匹配的拓扑组合
├─ L327  SelectUrmaProtocol()  —  按场景、拓扑和配置选择 URMA 协议
├─ L370  FormatEid()  —  把 EID 编码为可读文本
└─ L382  FormatIpAddress()  —  将端点 IP 转成可读字符串

DeviceUrmaTransportManager
├─ L402  GetContextRegistry()  —  取线程上下文的注册表
└─ L408  GetTlsContext()  —  取得当前线程的传输上下文

ThreadContext
├─ L414  ThreadContext()  —  构造线程私有的流、通知和请求状态
└─ L422  ~ThreadContext()  —  释放该线程持有的传输上下文资源

DeviceUrmaTransportManager
├─ L442  ReleaseThreadLocalBuffers()  —  释放当前线程使用的临时传输缓冲区
├─ L459  GetCompletionContext()  —  定位等待完成事件需要的上下文
├─ L474  ~DeviceUrmaTransportManager()  —  析构时关闭传输设备
├─ L479  InitLocalDeviceInfoLocked()  —  获取本端设备、拓扑与网络标识
├─ L535  InitDeviceTransferFlagLocked()  —  初始化设备传输使用的标志区
├─ L576  DeviceUrmaTransportManager()  —  初始化 URMA 传输管理状态
├─ L583  BuildLocalEndpointDescLocked()  —  根据选定协议生成本地端点描述
├─ L608  BuildLocalEidEndpointDescLocked()  —  用 EID 构造本地端点
├─ L636  BuildLocalUboeEndpointDescLocked()  —  构造 UBoE 协议的本地端点
├─ L654  BuildLocalEndpointsDescLocked()  —  生成本机多个可选端点的描述
├─ L691  CreateEndpointAndInitResourcesLocked()  —  创建单个端点并准备附属资源
├─ L720  CreateEndpointsAndInitResourcesLocked()  —  逐个创建端点并初始化通信资源
├─ L751  RollbackOpenDeviceLocked()  —  逆序释放未完成打开流程创建的资源
├─ L760  OpenEndpointResourcesLocked()  —  打开通信端点及其关联资源
├─ L807  EnableStandaloneLifecycle()  —  启用独立部署的资源生命周期并记录是否被动建链
├─ L814  BeginRankDrain()  —  阻止向目标 rank 继续提交并开始排空
├─ L820  IsRankDrained()  —  确认该对端不再有未完成请求
├─ L827  OpenDeviceOnUserDevice()  —  按调用方指定的设备号建立传输环境
├─ L842  WaitRankReady()  —  等指定 rank 的设备通道就绪
├─ L882  GetConnectedProtocols()  —  返回与该 rank 实际连通的协议集合
├─ L900  CanConnectPeer()  —  根据端点与协议判断能否连接对端
├─ L914  CurrentThreadPendingCount()  —  统计当前线程仍未完成的传输
├─ L922  CleanupComplete()  —  确认设备和连接资源已全部回收
├─ L929  OpenDevice()  —  按传输选项打开本地通信资源
├─ L975  EnsureDeviceKernelLoadedLocked()  —  按需加载传输所需的设备内核
├─ L997  LookupOrCreateContextLocked()  —  持锁复用或创建线程上下文
├─ L1011 InitThreadContextLocked()  —  关联线程的 ACL 流及传输资源
├─ L1023 InitNotifyResource()  —  创建单个完成通知资源
├─ L1076 CleanupNotifyResource()  —  销毁一个通知的设备资源
├─ L1109 InitNotifyPoolLocked()  —  初始化可复用的 Notify 资源池
├─ L1142 GrowNotifyPool()  —  在可用通知不足时扩容
├─ L1170 CleanupNotifyPoolLocked()  —  持锁释放整个通知池
├─ L1190 AcquireNotifyResource()  —  从空闲池取出一个完成通知
├─ L1217 ReleaseNotifyResource()  —  归还可复用的完成通知
├─ L1235 CloseDeviceCleanupResourcesLocked()  —  关闭设备时集中清理注册、通道与工作区
├─ L1309 ReleasePendingTransfersLocked()  —  清理仍在跟踪的传输与完成资源
├─ L1315 ExtractRankPending()  —  取出指定 rank 的待完成记录
├─ L1329 CloseDevice()  —  关闭设备通信并回收已建资源
├─ L1359 DestroyRankChannelsAndThread()  —  销毁目标 rank 的通道和通信线程
├─ L1400 UnimportPeerImportsAndFlag()  —  撤销对端内存和传输标志的导入
├─ L1465 CleanupPeerRankState()  —  统一回收一个对端的通信状态
├─ L1483 CleanupLocalRegistrationsLocked()  —  清理本端注册过的内存区域
├─ L1508 FindLocalRegistrationLocked()  —  查找覆盖本地地址的注册项
├─ L1531 CorrectLocalRegAddressLocked()  —  将本地地址修正到注册使用的地址空间
├─ L1557 FindRemoteRegistrationLocked()  —  按对端和地址查询远端注册区
├─ L1578 RegisterMemoryRegion()  —  向传输后端登记内存范围和访问权限
├─ L1584 RegisterMappedHostMemory()  —  将已有 Host 映射交给设备传输层注册
├─ L1592 RegisterMemoryRegionLocked()  —  持锁执行内存登记并记录导出信息
├─ L1685 UnregisterMemoryRegion()  —  按地址撤销内存注册
├─ L1732 QueryHasRegistered()  —  检查请求区间是否已完整注册
├─ L1738 QueryMemoryKey()  —  取得目标地址对应的传输 key
├─ L1832 UpdateMemoryKey()  —  把映射后的地址更新到传输 key
├─ L1843 ImportRemoteMemKeysLocked()  —  导入远端 key 并记录可访问区间
├─ L2011 Prepare()  —  用默认通道端口 0 进入准备流程
├─ L2016 Prepare()  —  按指定设备通道端口导入 key 并准备对端通道
├─ L2067 PreparePeerChannelsLocked()  —  为待连接成员准备通道资源
├─ L2095 BuildPeerChannelDesc()  —  组合两端端点和通道参数
├─ L2116 CreatePeerChannelsLocked()  —  创建面向对端的设备通信通道
├─ L2157 ConnectRank()  —  建立或确认到指定 rank 的连接
├─ L2181 RollbackPendingPrepareResourcesLocked()  —  撤销本轮 Prepare 尚未生效的资源
├─ L2199 MarkRanksFaulted()  —  标记本次失败涉及的对端
├─ L2209 UnmarkRankFaulted()  —  清除指定对端的故障标志
├─ L2217 IsRankFaulted()  —  查询指定对端是否处于故障状态
├─ L2223 RemoveRankLocked()  —  持锁移除成员并清理已导入的状态
├─ L2256 RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L2302 UpdateRankOptions()  —  刷新已知对端的传输配置
├─ L2361 GetNic()  —  返回本端对外公布的网卡或端点
├─ L2367 GetPrivateData()  —  返回建链时交换的协议私有数据
├─ L2385 StageAndLaunchTransfer()  —  将传输描述送入设备并启动任务
├─ L2427 RemoteIo()  —  执行单个对端的读取或写入
├─ L2473 ReadRemote()  —  同步把远端数据读到本地
├─ L2482 WriteRemote()  —  同步把本地数据写到远端
├─ L2491 ReadRemoteAsync()  —  提交远端读取，完成状态由同步接口处理
├─ L2499 WriteRemoteAsync()  —  提交远端写入，完成状态由同步接口处理
├─ L2507 ValidateMultiRankBatchLocked()  —  检查多 rank 批次的索引和地址输入
├─ L2544 ResolveLocalAddressLocked()  —  把本地指针换成设备可用地址
├─ L2581 ResolveRemoteAddressLocked()  —  将对端地址映射到已导入的内存
├─ L2606 BuildTransferDesc()  —  把解析后的地址与长度组合成传输描述符
├─ L2621 PrepareMultiRankMarkersLocked()  —  为参与本批次的各 rank 准备完成标记
├─ L2655 ResolveMultiRankIoLocked()  —  解析批次中的一笔传输及其注册情况
├─ L2710 ResolveMultiRankGroupLocked()  —  解析一个 rank 分组内的请求
├─ L2741 FlattenMultiRankDescriptorsLocked()  —  把各组描述符连续排列供设备读取
├─ L2787 ResolveAndFlattenMultiRankBatchLocked()  —  解析多 rank 请求并合并可直传的描述符
├─ L2818 StageAndLaunchMultiTransfer()  —  搬运合并后的描述符并发射设备任务
├─ L2920 LaunchMultiRankBatchLocked()  —  启动已经整理好的多 rank 传输
├─ L2977 TransferRemoteBatchAsync()  —  按 rank 分组提交批次并标出需另行处理的条目
├─ L3007 WriteRemoteBatchAsync()  —  旧单 rank 批写入口报错，使用 TransferRemoteBatchAsync
├─ L3014 ReadRemoteBatchAsync()  —  旧单 rank 批读入口报错，使用 TransferRemoteBatchAsync
└─ L3021 GetDeviceKernelFunc()  —  查找待发射的设备内核函数

PinnedHostBufferDeleter
├─ L3026 Synchronize()  —  等待锁页缓冲区关联流完成后清空待同步标记
└─ L3040 operator()()  —  同步后回收锁页 Host 缓冲区

DeviceUrmaTransportManager
├─ L3052 ReleaseDeviceTransferBuffers()  —  释放内核传输所用的设备缓冲区
├─ L3073 EnsureKernelLaunchBufferCapacity()  —  确保内核参数缓冲区能容纳本次批量
├─ L3121 PrepareKernelLaunchBuffers()  —  准备内核启动所需的主机和设备缓冲区
├─ L3211 LaunchDeviceKernelBatch()  —  按批把传输内核提交到设备流
├─ L3281 Synchronize()  —  等待指定对端的在途操作
├─ L3286 SynchronizePreSubmittedNotifiesLocked()  —  同步已提前提交的通知
├─ L3370 SynchronizeRanks()  —  等待一组对端的在途操作
├─ L3411 PrepareDeviceCopy()  —  按规模预建设备侧拷贝资源
├─ L3435 BindDeviceCopyPoolLocked()  —  持锁关联设备拷贝所用的内存池
├─ L3477 AllocateDeviceCopyStorage()  —  预分配设备拷贝的工作区
├─ L3498 InitDeviceCopyLanes()  —  初始化并行拷贝通道
├─ L3545 DeviceCopy()  —  执行已准备的设备侧拷贝
├─ L3584 ReleaseDeviceCopyResources()  —  归还设备拷贝相关存储与句柄
├─ L3600 CleanupDeviceCopyResourcesLocked()  —  持锁清理设备拷贝的资源状态
├─ L3608 PrepareGatherPeer()  —  准备聚集操作所依赖的对端信息
├─ L3640 AllocateGatherStorage()  —  分配聚集描述符与临时区
├─ L3704 PrepareDeviceGather()  —  按布局预备设备侧聚集资源
├─ L3752 DeviceGather()  —  发起设备侧聚集操作
├─ L3786 SubmitGather()  —  向设备提交聚集任务
└─ L3804 ReleaseGatherResources()  —  释放聚集使用的存储和句柄
~~~

</details>

## 8. Host RDMA

### `host_rdma_provider_service.h`

声明 Host RDMA Provider 服务，持有独立部署 HCOM transport、服务端点和池 key。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.h#L19)

~~~text
HostRdmaProviderService
├─ Init() / RegisterMemory() / Start()
└─ GetControlUrl() / ExportMemoryKey() / Stop()
~~~

<details>
<summary>逐函数说明（10 项，按源码行号）</summary>

~~~text
HostRdmaProviderService
├─ L21   Init()  —  打开原生 HCOM 服务并生成 Host 端点
├─ L22   RegisterMemory()  —  注册完整 DRAM 池，将 Host key 中的地址更新为 GVA
├─ L23   Start()  —  检查池 key 已就绪，无需另起控制监听线程
├─ L24   ExportMemoryKey()  —  将已缓存的池 key 交给切片导出流程
├─ L25   Stop()  —  清空池 key 并关闭 HCOM 后端
├─ L26   CleanupComplete()  —  报告上一次关闭是否已完成
├─ L27   GetControlUrl()  —  返回格式化的 HCOM 端点
├─ L28   RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L29   GetConnectedProtocols()  —  返回与该 rank 实际连通的协议集合
└─ L30   GetPeerRanks()  —  列出当前服务掌握的对端 rank
~~~

</details>

### `host_rdma_provider_service.cpp`

打开 HCOM 服务，注册池并把 key 对齐 Provider GVA。endpoint 和 memory key 经 entity 与 Store 成员交换交给 Proxy。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.cpp#L20)

~~~text
HostRdmaProviderService
├─ Init() → transportManager_.OpenDevice()
├─ RegisterMemory()
│  ├─ → RegisterMemoryRegion() / QueryMemoryKey()
│  └─ → UpdateMemoryKey()        将 key 对齐到池 GVA
├─ Start() / ExportMemoryKey()
└─ Stop()
~~~

<details>
<summary>逐函数说明（10 项，按源码行号）</summary>

~~~text
HostRdmaProviderService
├─ L20   Init()  —  打开原生 HCOM 服务并生成 Host 端点
├─ L30   RegisterMemory()  —  注册完整 DRAM 池，将 Host key 中的地址更新为 GVA
├─ L48   Start()  —  检查池 key 已就绪，无需另起控制监听线程
├─ L53   ExportMemoryKey()  —  将已缓存的池 key 交给切片导出流程
├─ L61   Stop()  —  清空池 key 并关闭 HCOM 后端
├─ L69   CleanupComplete()  —  报告上一次关闭是否已完成
├─ L74   GetControlUrl()  —  返回格式化的 HCOM 端点
├─ L79   RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L84   GetConnectedProtocols()  —  返回与该 rank 实际连通的协议集合
└─ L89   GetPeerRanks()  —  列出当前服务掌握的对端 rank
~~~

</details>

### `standalone_host_rdma_transport_manager.h`

声明继承自 HcomTransportManager 的独立部署实现，提供显式连接、通道状态与拷贝保护。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/host/standalone_host_rdma_transport_manager.h#L19)

~~~text
StandaloneHostRdmaTransportManager : HcomTransportManager
├─ Prepare() / ConnectRank()
├─ LockForCopy()
└─ RemoveRanks() / CloseDevice()
~~~

<details>
<summary>逐函数说明（16 项，按源码行号）</summary>

~~~text
StandaloneHostRdmaTransportManager
├─ L21   OpenDevice()  —  按传输选项打开本地通信资源
├─ L22   CloseDevice()  —  关闭设备通信并回收已建资源
├─ L23   UnregisterMemoryRegion()  —  按地址撤销内存注册
├─ L24   Prepare()  —  转给 UpdateRankOptions，先缓存对端资料
├─ L25   UpdateRankOptions()  —  校验 rank 并刷新对端 MR 和网卡信息
├─ L26   RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L27   ConnectRank()  —  仅 Proxy 主动拨号，先检查 Provider 端点和池 MR
├─ L28   GetConnectedProtocols()  —  返回与该 rank 实际连通的协议集合
├─ L29   GetPeerRanks()  —  列出当前服务掌握的对端 rank
├─ L30   ReadRemote()  —  同步把远端数据读到本地
├─ L31   WriteRemote()  —  同步把本地数据写到远端
├─ L33   LockForCopy()  —  获取拷贝期间的共享锁，避免通道被并发拆除
├─ L39   IsPeerReady()  —  检查对端通道和所需资源是否就绪
├─ L40   ReleaseRankChannel()  —  摘除指定 rank 的通道并断开连接
├─ L41   HcomChannelDisconnected()  —  记录断开的通道，避免误清理重连后的新连接
└─ L42   PublishConnectedChannel()  —  检查建链期间是否已断开，再发布有效通道
~~~

</details>

### `standalone_host_rdma_transport_manager.cpp`

先导入 endpoint 和池 MR，之后由 Proxy 主动拨通道，Provider 接受连接。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/host/standalone_host_rdma_transport_manager.cpp#L50)

~~~text
StandaloneHostRdmaTransportManager
├─ OpenDevice() → OpenService(..., EXPLICIT)
├─ Prepare() → UpdateRankOptions() / UpdateRankMrInfos()
├─ ConnectRank() → ConnectHcomChannel()   Proxy 拨号
├─ PublishConnectedChannel()             登记 native HCOM 通道
└─ RemoveRanks() → ReleaseRankChannel()
~~~

<details>
<summary>逐函数说明（15 项，按源码行号）</summary>

~~~text
StandaloneHostRdmaTransportManager
├─ L19   OpenDevice()  —  按传输选项打开本地通信资源
├─ L29   CloseDevice()  —  关闭设备通信并回收已建资源
├─ L44   UnregisterMemoryRegion()  —  按地址撤销内存注册
├─ L50   Prepare()  —  转给 UpdateRankOptions，先缓存对端资料
├─ L55   UpdateRankOptions()  —  校验 rank 并刷新对端 MR 和网卡信息
├─ L74   RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L95   ConnectRank()  —  仅 Proxy 主动拨号，先检查 Provider 端点和池 MR
├─ L121  ReleaseRankChannel()  —  摘除指定 rank 的通道并断开连接
├─ L137  HcomChannelDisconnected()  —  记录断开的通道，避免误清理重连后的新连接
├─ L157  PublishConnectedChannel()  —  检查建链期间是否已断开，再发布有效通道
├─ L175  IsPeerReady()  —  检查对端通道和所需资源是否就绪
├─ L191  GetConnectedProtocols()  —  返回与该 rank 实际连通的协议集合
├─ L196  GetPeerRanks()  —  列出当前服务掌握的对端 rank
├─ L208  ReadRemote()  —  同步把远端数据读到本地
└─ L214  WriteRemote()  —  同步把本地数据写到远端
~~~

</details>

### `host_hcom_transport_manager.h`

声明 HCOM 基础 transport。独立部署沿用底层 MR、通道和读写实现。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.h#L62)

~~~text
HcomTransportManager
├─ OpenService() / RegisterMemoryRegion()
├─ ConnectHcomChannel()
└─ ReadRemoteBatchAsync() / WriteRemoteBatchAsync()
~~~

<details>
<summary>逐函数说明（65 项，按源码行号）</summary>

~~~text
HcomMemoryRegion
└─ L46   operator<()  —  按起始地址对 HCOM 注册区排序

HcomTransportManager
├─ L66   GetInstance()  —  返回进程共享的 HCOM 传输管理器
├─ L72   OpenDevice()  —  按传输选项打开本地通信资源
├─ L74   CloseDevice()  —  关闭设备通信并回收已建资源
├─ L76   RegisterMemoryRegion()  —  向传输后端登记内存范围和访问权限
├─ L78   UnregisterMemoryRegion()  —  按地址撤销内存注册
├─ L80   QueryHasRegistered()  —  检查请求区间是否已完整注册
├─ L82   QueryMemoryKey()  —  取得目标地址对应的传输 key
├─ L84   UpdateMemoryKey()  —  把映射后的地址更新到传输 key
├─ L86   Prepare()  —  载入对端端点和内存 key，为建链做准备
├─ L88   RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L90   ConnectRank()  —  建立或确认到指定 rank 的连接
├─ L91   WaitChannelReady()  —  等待目标网卡对应的通道出现或超时
├─ L93   UpdateRankOptions()  —  刷新已知对端的传输配置
├─ L95   GetNic()  —  返回本端对外公布的网卡或端点
├─ L97   GetPrivateData()  —  本实现不附加私有数据，返回空结构
├─ L99   ReadRemote()  —  同步把远端数据读到本地
├─ L101  ReadRemoteBatchAsync()  —  异步提交一批远端读请求
├─ L103  WriteRemote()  —  同步把本地数据写到远端
├─ L105  WriteRemoteBatchAsync()  —  异步提交一批远端写请求
├─ L107  ReadRemoteAsync()  —  提交远端读取，完成状态由同步接口处理
├─ L109  WriteRemoteAsync()  —  提交远端写入，完成状态由同步接口处理
├─ L111  Synchronize()  —  等待指定对端的在途操作
├─ L115  OpenService()  —  配置回调并打开 HCOM 通信服务
├─ L116  ConnectHcomChannel()  —  组装连接负载并向对端发起 HCOM 连接
├─ L117  DisConnectHcomChannel()  —  通知服务断开指定 HCOM 通道
├─ L118  HcomChannelDisconnected()  —  记录断开的通道，避免误清理重连后的新连接
├─ L119  PublishConnectedChannel()  —  持锁把已连接的句柄写入对应 rank 的通道表
├─ L120  UpdateRankMrInfos()  —  解析各 rank 的 MR key 并刷新缓存
├─ L123  InnerReadRemote()  —  查找本地和远端 MR 后发起单边读
├─ L125  InnerWriteRemote()  —  校验通道和两端 key 后发起单边写
├─ L127  CheckTransportOptions()  —  验证网卡和端口参数并构造本机端点
├─ L131  CreateAndBindHcomServiceOnPort()  —  在一个候选端口创建并绑定服务实例
├─ L132  StartHcomServiceWithPortRetry()  —  端口冲突时在允许的范围内换端口重试
├─ L143  NewEndPointTramp()  —  把新端点回调转到槽位对应的服务实例
├─ L150  EndPointBrokenTramp()  —  把断链事件转给正确的实例
├─ L157  MakeNewEndPointTramps()  —  为各实例槽位生成新连接回调数组
├─ L163  MakeEndPointBrokenTramps()  —  为各槽位生成断开回调数组
├─ L170  NewEndPointTramps()  —  取新连接回调表
├─ L179  EndPointBrokenTramps()  —  取断链回调表
├─ L186  OnNewEndPoint()  —  把新通道绑定到对端，信息不足时暂存
├─ L188  OnEndPointBroken()  —  按负载和通道句柄处理断链
├─ L190  ClaimPendingChannel()  —  对端网卡明确后认领暂存连接
├─ L192  DropPendingChannel()  —  移除未正式绑定的通道
├─ L194  CheckPeerNicUnique()  —  检查不同 rank 是否错误共用同一对端网卡
├─ L196  InitRankTables()  —  按 rank 数分配连接、锁及 MR 表
├─ L198  ReleaseRankTables()  —  释放按 rank 建立的状态表
├─ L200  EncodeConnectPayload()  —  把本端身份写入建链负载
├─ L202  BindSlot()  —  为当前实例分配回调槽位
├─ L204  ReleaseSlot()  —  归还回调槽位并解除实例关联
├─ L206  TransportRpcHcomRequestReceived()  —  记录收到 HCOM 请求的事件
├─ L208  TransportRpcHcomRequestPosted()  —  记录 HCOM 请求提交事件
├─ L210  TransportRpcHcomOneSideDone()  —  记录单边操作完成事件
├─ L212  GetMemoryRegionByAddr()  —  按地址在对应成员的 MR 缓存中查找
├─ L216  HandleExistingMemoryRegion()  —  复用相同注册并计数，拒绝部分重叠
├─ L218  StorePeerMemoryRegion()  —  登记或替换某个对端的 MR
├─ L220  UpdateRankConnectInfos()  —  更新对端网卡并按需建立连接
├─ L222  GetCACallBack()  —  向通信库提供 CA 相关配置
├─ L225  GetCertCallBack()  —  向通信库提供本端证书
├─ L227  GetPrivateKeyCallBack()  —  为 TLS 加载私钥及其配套信息
├─ L229  CertVerifyCallBack()  —  证书校验回调在本版本直接返回 0
├─ L231  KeyPassEraseCallBack()  —  清除口令缓冲区中的敏感数据
├─ L233  ChannelAsyncCallback()  —  读取异步结果并更新所属流的完成或失败状态
├─ L235  PrepareThreadLocalStream()  —  为当前线程创建或复用 HCOM 流
└─ L237  SetHcomServiceConfig()  —  将运行参数与回调配置到 HCOM 服务
~~~

</details>

### `host_hcom_transport_manager.cpp`

实现 HCOM 的 MR 注册、实际通道连接与批量数据传输，上一层决定独立部署中谁发起连接。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L1315)

~~~text
HcomTransportManager
├─ OpenService() / RegisterMemoryRegion()
├─ ConnectHcomChannel()
│  └─ EncodeConnectPayload()
├─ ReadRemoteBatchAsync() / WriteRemoteBatchAsync()
└─ Synchronize()
~~~

<details>
<summary>逐函数说明（65 项，按源码行号）</summary>

~~~text
文件级函数
├─ L59   DecodeHcomPayload()  —  解析建链消息中的身份数据
├─ L73   LoadHcomRuntimeConfig()  —  读取 HCOM 运行参数
├─ L83   HcomExternalLoggerAdapter()  —  把 HCOM 日志级别和文本转给 HYBM
├─ L111  CopyHcomOneSideKey()  —  把 HCOM 的 OneSideKey 打包成传输 key
├─ L126  CopyHcomLocalKeyWords()  —  复制本地注册所需的 key 字段
└─ L134  CopyHcomOneSideKey()  —  校验传输 key 长度，恢复 HCOM 的 OneSideKey

HcomTransportManager
├─ L151  OpenDevice()  —  按传输选项打开本地通信资源
├─ L156  OpenService()  —  配置回调并打开 HCOM 通信服务
├─ L203  InitRankTables()  —  按 rank 数分配连接、锁及 MR 表
├─ L213  CloseDevice()  —  关闭设备通信并回收已建资源
├─ L263  ReleaseRankTables()  —  释放按 rank 建立的状态表
├─ L280  HandleExistingMemoryRegion()  —  复用相同注册并计数，拒绝部分重叠
├─ L296  RegisterMemoryRegion()  —  NPU 或 GPU 构建按内存类型和协议登记可用的 HBM 或 DRAM
├─ L354  RegisterMemoryRegion()  —  其他构建只处理带 DRAM 标志的注册请求
├─ L411  UnregisterMemoryRegion()  —  按地址撤销内存注册
├─ L441  QueryHasRegistered()  —  检查请求区间是否已完整注册
├─ L452  QueryMemoryKey()  —  取得目标地址对应的传输 key
├─ L473  UpdateMemoryKey()  —  把映射后的地址更新到传输 key
├─ L489  CheckPeerNicUnique()  —  检查不同 rank 是否错误共用同一对端网卡
├─ L507  Prepare()  —  载入对端端点和内存 key，为建链做准备
├─ L535  RemoveRanks()  —  移除离组成员的连接及其传输状态
├─ L580  WaitChannelReady()  —  等待目标网卡对应的通道出现或超时
├─ L605  ClaimPendingChannel()  —  对端网卡明确后认领暂存连接
├─ L624  DropPendingChannel()  —  移除未正式绑定的通道
├─ L637  ConnectRank()  —  建立或确认到指定 rank 的连接
├─ L662  UpdateRankMrInfos()  —  解析各 rank 的 MR key 并刷新缓存
├─ L694  StorePeerMemoryRegion()  —  登记或替换某个对端的 MR
├─ L707  UpdateRankConnectInfos()  —  更新对端网卡并按需建立连接
├─ L730  UpdateRankOptions()  —  刷新已知对端的传输配置
├─ L753  GetNic()  —  返回本端对外公布的网卡或端点
├─ L758  InnerReadRemote()  —  查找本地和远端 MR 后发起单边读
├─ L798  InnerWriteRemote()  —  校验通道和两端 key 后发起单边写
├─ L838  PrepareThreadLocalStream()  —  为当前线程创建或复用 HCOM 流
├─ L851  ReadRemoteAsync()  —  提交远端读取，完成状态由同步接口处理
├─ L920  WriteRemoteAsync()  —  提交远端写入，完成状态由同步接口处理
├─ L989  WriteRemoteBatchAsync()  —  异步提交一批远端写请求
├─ L1063 Synchronize()  —  等待指定对端的在途操作
├─ L1071 CheckTransportOptions()  —  验证网卡和端口参数并构造本机端点
├─ L1099 CreateAndBindHcomServiceOnPort()  —  在一个候选端口创建并绑定服务实例
└─ L1139 StartHcomServiceWithPortRetry()  —  端口冲突时在允许的范围内换端口重试

文件级函数
└─ L1201 PeerRankFromPayload()  —  从连接负载取得对端 rank

HcomTransportManager
├─ L1206 OnNewEndPoint()  —  把新通道绑定到对端，信息不足时暂存
├─ L1236 PublishConnectedChannel()  —  持锁把已连接的句柄写入对应 rank 的通道表
├─ L1243 OnEndPointBroken()  —  按负载和通道句柄处理断链
├─ L1278 TransportRpcHcomRequestReceived()  —  记录收到 HCOM 请求的事件
├─ L1284 TransportRpcHcomRequestPosted()  —  记录 HCOM 请求提交事件
├─ L1290 TransportRpcHcomOneSideDone()  —  记录单边操作完成事件
├─ L1296 EncodeConnectPayload()  —  把本端身份写入建链负载
├─ L1315 ConnectHcomChannel()  —  组装连接负载并向对端发起 HCOM 连接
├─ L1364 HcomChannelDisconnected()  —  记录断开的通道，避免误清理重连后的新连接
├─ L1391 DisConnectHcomChannel()  —  通知服务断开指定 HCOM 通道
├─ L1406 BindSlot()  —  为当前实例分配回调槽位
├─ L1418 ReleaseSlot()  —  归还回调槽位并解除实例关联
├─ L1427 ReadRemote()  —  同步把远端数据读到本地
├─ L1432 ReadRemoteBatchAsync()  —  异步提交一批远端读请求
├─ L1507 WriteRemote()  —  同步把本地数据写到远端
├─ L1512 GetMemoryRegionByAddr()  —  按地址在对应成员的 MR 缓存中查找
├─ L1525 GetCACallBack()  —  向通信库提供 CA 相关配置
├─ L1539 GetCertCallBack()  —  向通信库提供本端证书
├─ L1549 GetPrivateKeyCallBack()  —  为 TLS 加载私钥及其配套信息
├─ L1592 CertVerifyCallBack()  —  证书校验回调在本版本直接返回 0
├─ L1597 KeyPassEraseCallBack()  —  清除口令缓冲区中的敏感数据
├─ L1605 ChannelAsyncCallback()  —  读取异步结果并更新所属流的完成或失败状态
├─ L1621 GetPrivateData()  —  本实现不附加私有数据，返回空结构
└─ L1626 SetHcomServiceConfig()  —  将运行参数与回调配置到 HCOM 服务
~~~

</details>

## 9. 一笔业务拷贝如何分流

### `hybm_data_op_entry.cpp`

接收 HYBM 拷贝请求，做参数检查和方向推导，再转交 entity。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/hybm_data_op_entry.cpp#L230)

~~~text
hybm_data_copy() → MemEntityDefault::CopyData()
hybm_data_batch_copy() → MemEntityDefault::BatchCopyData()
~~~

<details>
<summary>逐函数说明（8 项，按源码行号）</summary>

~~~text
文件级函数
├─ L23   CheckGlobalCopyRegistrations()  —  检查全局拷贝依赖的地址注册是否齐全
├─ L39   DirectionToStr()  —  把方向枚举格式化为可读字符串
├─ L73   MaskToCategoryStr()  —  将地址掩码转换成内存类别名称
├─ L106  hybm_data_copy()  —  检查参数与地址，确定方向后调用实体单笔拷贝
├─ L149  hybm_wait()  —  把异步完成等待交给实体
├─ L160  BatchCopyByAutoGroup()  —  按自动推断的方向拆分并执行批次
├─ L204  DiagnoseBatchCopyAddresses()  —  诊断批次中异常地址的类别与位置
└─ L230  hybm_data_batch_copy()  —  校验地址数组与批量，按显式或自动方向分派
~~~

</details>

### `hybm_copy_group_classifier.h`

声明地址窗口解析器和批量划分的输入输出。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/entity/hybm_copy_group_classifier.h#L30)

~~~text
GvaWindowResolver / CopyGroupClassifyContext
└─ BuildCopyGroupMaps()
~~~

<details>
<summary>逐函数说明（5 项，按源码行号）</summary>

~~~text
GvaWindowResolver
├─ L32   Init()  —  记录 GVA 基址、每 rank 跨度和总范围，重置命中缓存
└─ L35   Resolve()  —  根据窗口基址和跨度求所属 rank，复用最近一次命中

文件级函数
├─ L54   IsLocalAddressScope()  —  识别本地 Host 地址和本机 Provider 共享区
├─ L62   ClassifyCopyAddress()  —  结合地址范围和窗口解析结果确定 rank 与本地性
└─ L66   BuildCopyGroupMaps()  —  按源和目的的归属把下标放入本地或远端分组
~~~

</details>

### `hybm_copy_group_classifier.cpp`

根据源、目的地址的 rank 窗口和归属对 batch 拆组。已映射的本机 Provider 池在 Proxy 侧进入本地分组。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L45)

~~~text
BuildCopyGroupMaps()
├─ ClassifyCopyAddress() → GvaWindowResolver::Resolve()
├─ localGroupMap                   两端都可本地访问
└─ remoteGroupMap                  需要跨 rank 传输
~~~

<details>
<summary>逐函数说明（4 项，按源码行号）</summary>

~~~text
GvaWindowResolver
├─ L17   Init()  —  记录 GVA 基址、每 rank 跨度和总范围，重置命中缓存
└─ L26   Resolve()  —  根据窗口基址和跨度求所属 rank，复用最近一次命中

文件级函数
├─ L45   ClassifyCopyAddress()  —  结合地址范围和窗口解析结果确定 rank 与本地性
└─ L63   BuildCopyGroupMaps()  —  按源和目的的归属把下标放入本地或远端分组
~~~

</details>

### `hybm_compose_data_op.h`

声明组合数据算子，持有配置开启的各协议 operator。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/data_operation/host/hybm_compose_data_op.h#L27)

~~~text
HostComposeDataOp
├─ DataCopy() / BatchDataCopy()
└─ BatchDataCopyByGroup()
~~~

<details>
<summary>逐函数说明（16 项，按源码行号）</summary>

~~~text
HostComposeDataOp
├─ L29   HostComposeDataOp()  —  构造多协议数据算子
├─ L30   ~HostComposeDataOp()  —  析构组合算子对象
├─ L32   Initialize()  —  按启用的协议创建并初始化子算子
├─ L33   UnInitialize()  —  逐个释放已初始化的子算子
├─ L34   DataCopy()  —  按优先级尝试适合本次访问的算子
├─ L36   BatchDataCopy()  —  检查整批能否统一走 SDMA 或 URMA，否则按组分派
├─ L38   DataCopyAsync()  —  按协议优先级尝试异步入口并返回实际结果
├─ L40   CacheRankProtocols()  —  缓存每个 rank 能使用的协议
├─ L41   Wait()  —  若启用 SDMA 则交给它等待，否则直接成功
├─ L42   TransformVa()  —  组合层不转换地址，由具体算子处理
├─ L47   SetImportedGvaResolver()  —  接入已导入 GVA 的归属查询函数
├─ L60   GetPrioritedDataOperators()  —  按可达性和优先级生成候选算子
├─ L61   FindOperatorByType()  —  按协议类型查找具体数据算子
├─ L62   AllSupportSdma()  —  判断整组对端是否都支持 SDMA
├─ L63   AllPreferDeviceUrma()  —  判断该组是否整体优先采用 Device URMA
└─ L64   BatchDataCopyByGroup()  —  按已划分的地址组选择并执行批量算子
~~~

</details>

### `hybm_compose_data_op.cpp`

为每个分组选算子。已映射的同机池走本地分支。A5 URMA 符合条件可试已注册共享池的本地路径。远端按协议交给对应算子。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L267)

~~~text
HostComposeDataOp
├─ DataCopy() / BatchDataCopy()
└─ BatchDataCopyByGroup()
   ├─ → TryLocalUrmaBatch()        已注册同机共享池条件满足时
   └─ → 协议 DataOperator::BatchDataCopy()
~~~

<details>
<summary>逐函数说明（14 项，按源码行号）</summary>

~~~text
HostComposeDataOp
├─ L29   HostComposeDataOp()  —  构造多协议数据算子
├─ L34   ~HostComposeDataOp()  —  析构组合算子对象
├─ L36   Initialize()  —  按启用的协议创建并初始化子算子
├─ L151  UnInitialize()  —  逐个释放已初始化的子算子
├─ L185  DataCopy()  —  按优先级尝试适合本次访问的算子
├─ L216  BatchDataCopy()  —  检查整批能否统一走 SDMA 或 URMA，否则按组分派
├─ L267  BatchDataCopyByGroup()  —  按已划分的地址组选择并执行批量算子
├─ L324  DataCopyAsync()  —  按协议优先级尝试异步入口并返回实际结果
├─ L349  Wait()  —  若启用 SDMA 则交给它等待，否则直接成功
├─ L359  AllSupportSdma()  —  判断整组对端是否都支持 SDMA
├─ L377  AllPreferDeviceUrma()  —  判断该组是否整体优先采用 Device URMA
├─ L395  GetPrioritedDataOperators()  —  按可达性和优先级生成候选算子
├─ L472  CacheRankProtocols()  —  缓存每个 rank 能使用的协议
└─ L518  FindOperatorByType()  —  按协议类型查找具体数据算子
~~~

</details>

### `hybm_data_op_host_shm.cpp`

在同机共享池映射上完成 H2H、D2H 和 H2D。调用方传入的池 GVA 先转换为本进程可用地址。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/data_operation/host/hybm_data_op_host_shm.cpp#L72)

~~~text
HostDataOpHostShm
├─ DataCopy() → TryTransformVa()
│  ├─ CopyHostToHost()
│  ├─ CopyDeviceToHost()
│  └─ CopyHostToDevice()
└─ BatchDataCopy() → 本地批量提交
~~~

<details>
<summary>逐函数说明（17 项，按源码行号）</summary>

~~~text
HostDataOpHostShm
├─ L22   HostDataOpHostShm()  —  保存共享内存算子需要的配置
├─ L24   ~HostDataOpHostShm()  —  释放共享内存算子资源
├─ L29   Initialize()  —  将共享内存算子置为已初始化，可重复调用
├─ L38   UnInitialize()  —  清除算子的初始化状态
├─ L43   IsSupportedDirection()  —  检查该方向能否由 Host SHM 处理
├─ L57   CopyHostToHost()  —  在本地 Host 地址间复制数据
├─ L62   CopyDeviceToHost()  —  将设备数据拷入本机映射的 Host 内存
├─ L67   CopyHostToDevice()  —  从 Host 映射读取数据到设备
├─ L72   DataCopy()  —  按方向选择 Host 内部复制或设备与 Host 间的本地搬运
├─ L106  DataCopyAsync()  —  此算子不支持单笔异步入口，返回错误
├─ L117  BatchCopyHostToHost()  —  批量执行 Host 地址间的本机拷贝
├─ L132  BatchDataCopyLocalBatch()  —  将同类本地请求合并交给批量拷贝路径
├─ L156  BatchCopyDeviceToHost()  —  把一批设备缓冲区写到 Host 目标
├─ L177  BatchCopyHostToDevice()  —  把一批 Host 源数据读入设备
├─ L198  BatchCopyRegisteredAsync()  —  为已注册的区间提交异步批量操作
├─ L224  BatchDataCopy()  —  按方向和注册状态选择本机批量搬运方式
└─ L271  Wait()  —  确认已初始化后立即成功
~~~

</details>

### `hybm_data_op_device_rdma.cpp`

处理拷贝方向、注册地址、设备 RDMA 直传与 staging，再将组请求交给选中的 RDMA transport。独立部署使用 Proxy 的直连。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L1670)

~~~text
DataOpDeviceRDMA
├─ TransformVa()
├─ BatchDataCopy()
│  ├─ BatchDataCopyDefault()
│  └─ 批量 staging 路径
└─ → RdmaProxyTransportManager::RemoteBatchIO()
~~~

<details>
<summary>逐函数说明（74 项，按源码行号）</summary>

~~~text
DataOpDeviceRDMA
├─ L77   DataOpDeviceRDMA()  —  保存 RDMA 数据路径的配置
├─ L81   Initialize()  —  初始化 RDMA 本地拷贝接口及中转资源
├─ L109  InitLocalCopyWrapper()  —  初始化本地拷贝使用的封装接口
├─ L128  UnInitialize()  —  释放 RDMA 中转资源并退出已初始化状态
├─ L136  TransformVa()  —  按方向把可解析的 GVA 转为 HVA 或 DVA
├─ L152  RegisterSwapMemory()  —  将中转内存注册到传输后端
├─ L172  PrepareSwapMemory()  —  按设备和配置选择中转区
├─ L191  PrepareHbmSwapMemory()  —  准备 HBM 中转缓冲区
├─ L212  PrepareA5SwapMemory()  —  为 A5 路径准备中转资源
├─ L228  FreeHbmSwapMemory()  —  解除注册并释放 HBM 中转区
├─ L251  AllocSwapMemory()  —  按容量申请传输中转内存
├─ L316  FreeSwapMemory()  —  回收分配的中转内存
├─ L347  ~DataOpDeviceRDMA()  —  销毁算子并释放 RDMA 辅助资源
├─ L352  DataCopy()  —  根据拷贝方向选择 RDMA 单笔处理函数
├─ L440  CopyLH2LH()  —  本机 Host 到 Host 复制
├─ L451  CopyLD2LD()  —  本机设备内存之间复制
├─ L463  CopyLH2LD()  —  本地 Host 数据写入设备
├─ L475  CopyLD2LH()  —  本地设备数据读回 Host
├─ L487  CopyLH2GH()  —  把本地 Host 数据写到全局 Host，按目标 rank 分流
├─ L501  CopyLH2GD()  —  把本地 Host 数据写到全局设备内存
├─ L516  CopyLD2GH()  —  把本地设备数据写到全局 Host，远端走写入路径
├─ L530  CopyLD2GD()  —  从本地设备写入全局设备内存
├─ L544  CopyRDMA()  —  按哪一端属于本 rank 决定发起远端写或读
├─ L565  CopyGH2GH()  —  按源和目标 rank 在全局 Host 区间间复制
├─ L591  CopyGD2GH()  —  从全局设备内存拷到全局 Host
├─ L605  CopyGH2GD()  —  把全局 Host 数据拷到全局设备内存
├─ L620  CopyGD2GD()  —  在全局设备区间间按所属 rank 分流
├─ L635  CopyGH2LH()  —  从全局 Host 读到本地 Host
├─ L649  CopyGD2LH()  —  从全局设备读到本地 Host
├─ L663  CopyGH2LD()  —  从全局 Host 读到本地设备，远端走读取路径
├─ L677  CopyGD2LD()  —  从全局设备读到本地设备
├─ L691  DataCopyAsync()  —  单笔异步入口不支持，直接报错
├─ L698  Wait()  —  本算子无需额外等待，直接成功
├─ L704  BatchMergedWrite()  —  合并写描述并提交批量写
├─ L730  BatchMergedRead()  —  合并读描述并提交批量读
├─ L752  BuildMergedDescriptor()  —  把可合并的地址段组织成传输描述
├─ L772  CopySwapStaging()  —  在业务内存和中转区间搬运数据
├─ L787  BatchDataCopyDefault()  —  对无法走专用批量路径的请求逐项处理
├─ L863  BatchCopyLH2GD()  —  批量从本地 Host 写到全局设备
├─ L868  BatchCopyGD2LH()  —  批量从全局设备读回本地 Host
├─ L873  BatchDataCopyLocal()  —  为本地批次选择同步或异步执行方式
├─ L901  BatchDataCopyLocalSync()  —  按同步方式完成本地批次
├─ L919  BatchDataCopyLocalAsync()  —  在流上调度本地批量拷贝
└─ L938  BatchDataCopyLocalBatch()  —  将同类本地请求合并交给批量拷贝路径

文件级函数
└─ L956  AppendCopyDescriptor()  —  把一组源地址、目的地址和长度加入描述符

RegisteredRangeCache
├─ L977  RegisteredRangeCache()  —  缓存最近查询过的内存注册范围
└─ L982  IsRegistered()  —  先查缓存，必要时向传输层确认区间注册

文件级函数
└─ L1014 DecideCopyRoute()  —  按地址归属与注册状态选择本地、直传或中转

DataOpDeviceRDMA
├─ L1027 ClassifyDataAddr()  —  识别数据地址的内存类型和归属
├─ L1049 BatchCopyWrite()  —  按写入路径拆分并执行一批传输
├─ L1110 BatchCopyRead()  —  按读取路径拆分并执行一批传输
├─ L1167 PrepareSwapBatch()  —  规划可放入本轮中转区的分块与地址
├─ L1196 TransferSwapBatch()  —  提交已准备的中转批次
├─ L1219 RunDirectSwapBatch()  —  执行一批使用直接中转的请求
├─ L1243 RunDirectSingleShot()  —  一次处理能放入中转区的传输
├─ L1271 ResolveDirectChunkSize()  —  根据可用空间确定本轮直传块大小
├─ L1292 BatchCopyViaSwapDirect()  —  通过直接中转方式完成批量传输
├─ L1349 BatchCopyViaA5Swap()  —  使用 A5 对应的中转方案
└─ L1379 BatchCopyViaHbmPipeline()  —  使用 HBM 缓冲区流水处理批次

文件级函数
└─ L1459 AllLocalAddrsRegistered()  —  检查全部本地地址能否直接用于传输

DataOpDeviceRDMA
├─ L1474 BatchCopyLD2GD()  —  批量把本地设备数据写到全局设备
├─ L1483 BatchCopyLD2GH()  —  从本地设备批量写全局 Host，A5 远端源未全注册时走中转
├─ L1492 BatchCopyGH2LD()  —  批量从全局 Host 读到本地设备，如 rH2D
├─ L1501 BatchCopyGD2LD()  —  批量从全局设备读到本地设备
├─ L1510 BatchCopyLH2GH()  —  批量从本地 Host 写到全局 Host
├─ L1515 BatchCopyG2G()  —  按两端 rank 组织全局地址间的批量搬运
├─ L1569 SafePut()  —  源区已注册时直接写，否则分块经中转区写入
├─ L1607 SafeGet()  —  目的区已注册时直接读，否则分块中转后拷回
├─ L1645 BatchCopyGH2GH()  —  批量在全局 Host 区间间搬运
├─ L1650 BatchCopyGH2GD()  —  批量将全局 Host 数据写到全局设备
├─ L1655 BatchCopyGH2LH()  —  批量从全局 Host 读到本地 Host
├─ L1660 BatchCopyGD2GH()  —  批量从全局设备复制到全局 Host
├─ L1665 BatchCopyGD2GD()  —  批量在全局设备区间间搬运
└─ L1670 BatchDataCopy()  —  按方向和地址注册情况选择批量直传、本地复制或中转
~~~

</details>

### `hybm_data_op_device_urma.cpp`

处理 URMA 本地及远端 batch、地址转换、已注册和未注册 buffer 路径。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L887)

~~~text
DataOpDeviceURMA
├─ TransformVa()
└─ BatchDataCopy()
   ├─ BatchDataCopyDefault()
   └─ BatchDataCopyMultiRank() → URMA transport
~~~

<details>
<summary>逐函数说明（41 项，按源码行号）</summary>

~~~text
文件级函数
├─ L38   UsesProxy()  —  判断当前传输是否通过独立 Proxy
└─ L44   IsSupportedUrmaDirection()  —  检查拷贝方向是否在 URMA 支持集合内

DataOpDeviceURMA
├─ L55   DataOpDeviceURMA()  —  构造 URMA 数据算子
├─ L59   Initialize()  —  初始化 URMA 算子并准备中转资源
├─ L92   UnInitialize()  —  清理 URMA 拷贝状态
├─ L98   TransformVa()  —  按方向把可解析的 GVA 转为 HVA 或 DVA
├─ L114  AllocSwapMemory()  —  按容量申请传输中转内存
├─ L139  FreeSwapMemory()  —  回收分配的中转内存
├─ L160  ~DataOpDeviceURMA()  —  析构并释放 URMA 拷贝资源
├─ L166  DataCopy()  —  按方向选择本地拷贝或 URMA 读写方法
├─ L261  CopyLH2LH()  —  本机 Host 到 Host 复制
├─ L272  CopyLD2LD()  —  本机设备内存之间复制
├─ L284  CopyLH2LD()  —  本地 Host 数据写入设备
├─ L296  CopyLD2LH()  —  本地设备数据读回 Host
├─ L308  CopyLH2GH()  —  把本地 Host 数据写到全局 Host，按目标 rank 分流
├─ L322  CopyLH2GD()  —  把本地 Host 数据写到全局设备内存
├─ L336  CopyLD2GH()  —  把本地设备数据写到全局 Host，远端走写入路径
├─ L350  CopyLD2GD()  —  从本地设备写入全局设备内存
├─ L364  CopyURMA()  —  根据源和目标的归属执行 URMA 读写
├─ L385  CopyGH2GH()  —  按源和目标 rank 在全局 Host 区间间复制
├─ L400  CopyGD2GH()  —  从全局设备内存拷到全局 Host
├─ L414  CopyGH2GD()  —  把全局 Host 数据拷到全局设备内存
├─ L429  CopyGD2GD()  —  在全局设备区间间按所属 rank 分流
├─ L444  CopyGH2LH()  —  从全局 Host 读到本地 Host
├─ L458  CopyGD2LH()  —  从全局设备读到本地 Host
├─ L472  CopyGH2LD()  —  从全局 Host 读到本地设备，远端走读取路径
├─ L486  CopyGD2LD()  —  从全局设备读到本地设备
├─ L500  DataCopyAsync()  —  本版本单笔异步入口不支持，直接报错
├─ L507  Wait()  —  本算子无需额外等待，直接成功
├─ L513  BatchDataCopyDefault()  —  对无法走专用批量路径的请求逐项处理
├─ L530  BatchDataCopyLocal()  —  为本地批次选择同步或异步执行方式
├─ L558  BatchDataCopyLocalSync()  —  按同步方式完成本地批次
├─ L576  BatchDataCopyLocalAsync()  —  在流上调度本地批量拷贝
├─ L606  BatchDataCopyLocalBatch()  —  将同类本地请求合并交给批量拷贝路径
├─ L640  CopyMultiRankLocal()  —  处理多 rank 批次中留在本地的条目
├─ L687  CopyMultiRankUnregistered()  —  用回退路径搬运未注册地址对应的条目
├─ L711  BatchDataCopyMultiRank()  —  按对端提交可直传部分，再处理本地与未注册分组
├─ L797  CopyWithSwap()  —  经中转块提交拷贝，异常时根据待完成数保护在途内存
├─ L813  SafePut()  —  源区已注册时直接写，否则分块经中转区写入
├─ L850  SafeGet()  —  目的区已注册时直接读，否则分块中转后拷回
└─ L887  BatchDataCopy()  —  校验方向和分组，纯本地批次走本地复制，其余交给多 rank 路径
~~~

</details>

### `hybm_data_op_host_rdma.h`

声明 Host RDMA 算子、换入换出缓冲区以及批量操作。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.h#L28)

~~~text
HostDataOpRDMA
├─ DataCopy() / BatchDataCopy()
└─ standaloneTransport_            拷贝期间使用的独立部署通道保护
~~~

<details>
<summary>逐函数说明（39 项，按源码行号）</summary>

~~~text
HostDataOpRDMA
├─ L30   HostDataOpRDMA()  —  构造基于 HCOM 的 Host RDMA 数据算子
├─ L32   ~HostDataOpRDMA()  —  析构时回收 Host RDMA 拷贝资源
├─ L34   Initialize()  —  准备 Host RDMA 传输和中转空间
├─ L35   UnInitialize()  —  释放 Host RDMA 工作区并重置状态
├─ L37   DataCopy()  —  转换地址并按拷贝方向路由到 Host RDMA 读写方法
├─ L39   DataCopyAsync()  —  本版本单笔异步入口不支持，返回错误
├─ L41   BatchDataCopy()  —  按地址归属拆分本地与远端批次并交给 HCOM 等路径
├─ L43   TransformVa()  —  将可解析的全局地址转成 HVA，未命中则保留原地址
├─ L44   Wait()  —  检查初始化状态后直接成功
├─ L47   CopyTransformedBatch()  —  对已经完成地址转换的批次按方向执行
├─ L49   CopyHost2Gva()  —  把本地 Host 地址的数据写入 GVA
├─ L50   CopyGva2Host()  —  把 GVA 数据取回本地 Host
├─ L51   CopyDevice2Gva()  —  由设备缓冲区向 GVA 写入
├─ L52   CopyGva2Device()  —  从 GVA 读取到设备缓冲区
├─ L53   CopyGva2Gva()  —  按源和目标归属在两个 GVA 间搬运
├─ L54   SafePut()  —  源区已注册时直接写，否则分块经中转区写入
├─ L55   SafeGet()  —  目的区已注册时直接读，否则分块中转后拷回
├─ L56   BatchCopyLH2LH()  —  批量完成本地 Host 间拷贝
├─ L57   BatchCopyLD2LH()  —  批量把本地设备数据复制到本地 Host
├─ L59   BatchCopyLH2LD()  —  批量把本地 Host 数据复制到本地设备
├─ L61   BatchCopyLD2LD()  —  批量完成本地设备区间间拷贝
├─ L63   BatchCopyLD2GH()  —  批量从本地设备写到全局 Host，如 D2rH
├─ L65   BatchCopyLD2GD()  —  批量把本地设备数据写到全局设备
├─ L67   BatchCopyGD2LD()  —  批量从全局设备读到本地设备
├─ L69   BatchCopyGH2LD()  —  批量从全局 Host 读到本地设备，如 rH2D
├─ L71   BatchCopyLH2GH()  —  批量从本地 Host 写到全局 Host
├─ L73   BatchCopyGH2LH()  —  批量从全局 Host 读到本地 Host
├─ L75   BatchCopyGH2GH()  —  批量在全局 Host 区间间搬运
├─ L78   ClassifyDataAddr()  —  识别数据地址的内存类型和归属
├─ L82   BatchWriteLD2RH()  —  将本地设备数据分批写入远端 Host
├─ L83   BatchReadRH2LD()  —  从远端 Host 批量读取到本地设备
├─ L84   BatchReadRH2LDWithoutSwap()  —  中转不可用时检查独立部署能否直接读取剩余条目
├─ L87   BatchWriteRemote()  —  向远端通道批量提交写描述
├─ L88   BatchReadRemote()  —  向远端通道批量提交读描述
├─ L90   BatchReadRH2LH()  —  批量读取远端 Host 到本地 Host
├─ L91   BatchWriteLH2RH()  —  批量把本地 Host 缓冲区写向远端 Host
├─ L94   InnerBatchReadRH2LH()  —  执行 Host 批量读的注册检查与传输
├─ L96   InnerBatchWriteLH2RH()  —  执行 Host 批量写的注册检查与传输
└─ L98   GetLocalMrAddr()  —  取得供 HCOM 查询本端 MR 的地址
~~~

</details>

### `hybm_data_op_host_rdma.cpp`

组织 Host RDMA 读写。独立部署中，已注册 HBM 的写入可直传，批量读可通过 Host swap buffer 回到 HBM。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L383)

~~~text
HostDataOpRDMA
├─ Initialize()                    准备 swap buffer
├─ DataCopy()                      在独立通道的拷贝保护下提交
└─ BatchDataCopy()
   └─ CopyTransformedBatch()       根据方向与注册状态选择路径
~~~

<details>
<summary>逐函数说明（39 项，按源码行号）</summary>

~~~text
HostDataOpRDMA
├─ L36   HostDataOpRDMA()  —  构造基于 HCOM 的 Host RDMA 数据算子
├─ L41   Initialize()  —  准备 Host RDMA 传输和中转空间
├─ L87   UnInitialize()  —  释放 Host RDMA 工作区并重置状态
├─ L103  ~HostDataOpRDMA()  —  析构时回收 Host RDMA 拷贝资源
├─ L108  TransformVa()  —  将可解析的全局地址转成 HVA，未命中则保留原地址
├─ L122  GetLocalMrAddr()  —  取得供 HCOM 查询本端 MR 的地址
├─ L138  DataCopy()  —  转换地址并按拷贝方向路由到 Host RDMA 读写方法
├─ L171  DataCopyAsync()  —  本版本单笔异步入口不支持，返回错误
├─ L179  Wait()  —  检查初始化状态后直接成功
├─ L185  CopyHost2Gva()  —  把本地 Host 地址的数据写入 GVA
├─ L199  CopyGva2Host()  —  把 GVA 数据取回本地 Host
├─ L213  CopyDevice2Gva()  —  由设备缓冲区向 GVA 写入
├─ L227  CopyGva2Device()  —  从 GVA 读取到设备缓冲区
├─ L241  CopyGva2Gva()  —  按源和目标归属在两个 GVA 间搬运
├─ L260  SafePut()  —  源区已注册时直接写，否则分块经中转区写入
├─ L320  SafeGet()  —  目的区已注册时直接读，否则分块中转后拷回
├─ L383  BatchDataCopy()  —  按地址归属拆分本地与远端批次并交给 HCOM 等路径
├─ L402  CopyTransformedBatch()  —  对已经完成地址转换的批次按方向执行
├─ L453  BatchCopyLD2LH()  —  批量把本地设备数据复制到本地 Host
├─ L484  BatchCopyLH2LD()  —  批量把本地 Host 数据复制到本地设备
├─ L514  ClassifyDataAddr()  —  识别数据地址的内存类型和归属
├─ L546  BatchWriteLD2RH()  —  将本地设备数据分批写入远端 Host
├─ L610  BatchReadRH2LDWithoutSwap()  —  中转不可用时检查独立部署能否直接读取剩余条目
├─ L633  BatchReadRH2LD()  —  从远端 Host 批量读取到本地设备
├─ L687  BatchWriteRemote()  —  向远端通道批量提交写描述
├─ L712  BatchReadRemote()  —  向远端通道批量提交读描述
├─ L737  BatchCopyLD2GD()  —  批量把本地设备数据写到全局设备
├─ L773  BatchCopyGD2LD()  —  批量从全局设备读到本地设备
├─ L809  BatchCopyLD2LD()  —  批量完成本地设备区间间拷贝
├─ L834  BatchCopyLD2GH()  —  批量从本地设备写到全局 Host，如 D2rH
├─ L873  BatchCopyGH2LD()  —  批量从全局 Host 读到本地设备，如 rH2D
├─ L922  BatchCopyLH2LH()  —  批量完成本地 Host 间拷贝
├─ L937  InnerBatchReadRH2LH()  —  执行 Host 批量读的注册检查与传输
├─ L971  BatchReadRH2LH()  —  批量读取远端 Host 到本地 Host
├─ L1026 InnerBatchWriteLH2RH()  —  执行 Host 批量写的注册检查与传输
├─ L1058 BatchWriteLH2RH()  —  批量把本地 Host 缓冲区写向远端 Host
├─ L1114 BatchCopyLH2GH()  —  批量从本地 Host 写到全局 Host
├─ L1160 BatchCopyGH2LH()  —  批量从全局 Host 读到本地 Host
└─ L1198 BatchCopyGH2GH()  —  批量在全局 Host 区间间搬运
~~~

</details>

## 10. 和源码配套看的 UT

### `smem_bm_test.cpp`

覆盖独立部署入口校验与 Provider 主动拷贝规则。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/smem/smem_bm_test.cpp#L1333)

~~~text
SmemBmTest
└─ smem_bm_create2_standalone_derives_host_shm
SmemBmProviderCopyTest
├─ RejectsClientReadsAndWritesBeforeDispatch
└─ AllowsSynchronousUrmaMigration
~~~

<details>
<summary>逐函数说明（166 项，按源码行号）</summary>

~~~text
FakeStoreManager
├─ L124  Set()  —  向模拟表写值并返回预设结果
├─ L130  Add()  —  在内存表累加 64 位整数
├─ L146  Remove()  —  删除模拟键并返回预设状态
├─ L152  QueryAlive()  —  把查询的成员视作存活
├─ L158  PrefixGet()  —  收集内存表中前缀相符的项
├─ L169  Append()  —  模拟追加并报告新长度或注入错误
├─ L182  Cas()  —  比较旧字节串，匹配后替换
├─ L198  Watch()  —  模拟键监听失败
├─ L204  Watch()  —  模拟 rank 监听失败
├─ L209  Unwatch()  —  模拟取消订阅失败
├─ L214  Write()  —  按偏移扩展并写入模拟值
├─ L225  GetCompleteKey()  —  直接返回原键
├─ L229  GetCommonPrefix()  —  使用空前缀
├─ L234  GetCoreStore()  —  把模拟对象作为底层 Store 返回
├─ L239  GetReal()  —  查询内存表并支持注入读取失败
├─ L252  RegisterReconnectHandler()  —  忽略重连注册
├─ L253  ReConnectAfterBroken()  —  模拟重连成功
├─ L257  GetConnectStatus()  —  固定报告连接正常
├─ L261  SetConnectStatus()  —  忽略连接状态更新
├─ L262  RegisterClientBrokenHandler()  —  忽略客户端断链回调
└─ L263  RegisterServerBrokenHandler()  —  忽略服务端断链回调

文件级函数
├─ L270  HybmImportCaptureFlagsOk()  —  捕获 HYBM 导入标志并返回成功
└─ L276  HybmImportCaptureFlagsFail()  —  捕获导入标志并模拟失败

文件级回调
└─ L282  K_BACKEND_GET  —  模拟键不存在，把返回长度置零

文件级函数
├─ L289  MakeFakeStorePtr()  —  构造可传给 BM 的假 Store
├─ L296  BackendDistributed()  —  模拟分布式后端
├─ L302  BackendCreate()  —  返回可用的模拟后端句柄
├─ L313  BackendDestroy()  —  空操作模拟销毁
├─ L318  BackendPut()  —  模拟写入成功
├─ L328  BackendRemove()  —  模拟删除成功
├─ L336  BackendLock()  —  模拟加锁成功
├─ L344  BackendTryLock()  —  模拟尝试加锁成功
├─ L352  BackendUnlock()  —  模拟解锁成功
├─ L360  BackendPrefixGet()  —  模拟按前缀读取成功
└─ L368  MakeBackendOp()  —  拼装后端回调表供注册测试

SmemBmTest
├─ L387  SetUpTestCase()  —  声明套件启动钩子
├─ L388  TearDownTestCase()  —  声明套件退出钩子
├─ L389  SetUp()  —  声明每条用例的准备动作
├─ L390  TearDown()  —  声明每条用例的清理动作
├─ L393  SetUpTestCase()  —  套件开始时无需额外准备
├─ L395  TearDownTestCase()  —  套件结束时无需额外清理
├─ L397  SetUp()  —  重置测试替身及初始环境
└─ L404  TearDown()  —  验证并重置替身，释放 BM 与 SMEM

文件级函数
└─ L412  CheckMem()  —  逐项比较两段整数数据

SmemBmTest · 测试用例
├─ L424  smem_bm_config_init_success  —  核对配置默认值
├─ L440  smem_bm_config_init_invalid_param  —  检查配置指针无效的错误
├─ L446  smem_bm_init_invalid_params  —  覆盖非法初始化参数
├─ L462  smem_bm_create_before_init  —  检查初始化前创建句柄的行为
├─ L468  smem_bm_create2_before_init  —  检查初始化前调用 create2 的行为
├─ L474  smem_bm_ptr_by_mem_type_invalid  —  检查非法参数下的池指针查询
├─ L484  smem_bm_copy_invalid_params  —  拒绝无效单笔拷贝参数
├─ L499  smem_bm_copy_batch_invalid_params  —  拒绝无效批量拷贝参数
├─ L514  smem_bm_entry_register_mem_basic  —  覆盖实例登记内存的基本路径
├─ L539  smem_bm_entry_unregister_mem_basic  —  覆盖实例注销内存的基本路径
├─ L564  smem_bm_entry_get_rank_id_by_gva  —  检查由 GVA 推断 rank
├─ L591  smem_bm_entry_data_copy_batch_basic  —  覆盖实例批量拷贝入口
├─ L624  smem_bm_entry_trans_to_hybm_direction_switch_cases  —  核对多种方向的 HYBM 转换
├─ L651  smem_bm_entry_join_leave_not_initialized  —  检查未初始化时入组和离组
├─ L663  smem_bm_entry_data_copy_success  —  验证实例单笔拷贝成功
├─ L683  smem_bm_entry_data_copy_invalid_src  —  拒绝无效源地址
├─ L695  smem_bm_entry_data_copy_invalid_dest  —  拒绝无效目的地址
├─ L707  smem_bm_entry_data_copy_invalid_size  —  拒绝无效拷贝长度
├─ L720  smem_bm_entry_data_copy_invalid_type  —  拒绝无效拷贝类型
├─ L733  smem_bm_entry_data_copy_not_initialized  —  检查初始化前提交单笔拷贝的错误
├─ L746  smem_bm_entry_data_copy_not_joined  —  检查未入组时提交单笔拷贝的错误
├─ L759  smem_bm_entry_data_copy_batch_success  —  验证实例批量拷贝成功
├─ L791  smem_bm_entry_data_copy_batch_not_joined  —  检查未入组时拒绝批次
├─ L814  smem_bm_entry_wait_success  —  验证等待接口可正常返回
├─ L828  smem_bm_entry_wait_not_initialized  —  检查初始化前等待的错误
├─ L839  smem_bm_entry_manager_get_entry_by_id_not_initialized  —  检查管理器初始化前按 ID 查询
├─ L847  smem_bm_entry_manager_get_entry_by_id_not_exists  —  查询不存在的实例编号
├─ L864  smem_bm_entry_manager_get_entry_by_id_success  —  按编号取得已有实例
├─ L886  smem_bm_entry_manager_racing_for_store_server  —  覆盖竞争 Store 服务端角色的流程
├─ L904  smem_bm_entry_manager_auto_ranking  —  检查自动分配 rank 的流程
├─ L922  smem_bm_entry_manager_update_store_url_not_initialized  —  检查初始化前更新地址
├─ L929  smem_bm_entry_manager_update_store_url_empty_url  —  拒绝空 Store 地址
├─ L945  smem_bm_entry_manager_update_store_url_same_url  —  检查重复设置相同地址
├─ L961  smem_bm_entry_manager_update_store_url_conf_store_null  —  检查 Store 为空时更新地址
├─ L974  smem_bm_entry_manager_update_store_url_not_tcp_store  —  检查非 TCP 后端的地址更新限制
└─ L992  smem_bm_entry_manager_update_store_url_success  —  确认有效 Store 地址能更新

文件级函数
├─ L1008 GenerateData()  —  按 rank 生成可重复的测试数据
├─ L1029 PresetFakeStore()  —  预置测试用 Store
└─ L1036 EnsureSmemBmInited()  —  确保当前测试已有 BM 环境

SmemBmTest · 测试用例
├─ L1051 smem_bm_init_success  —  验证 BM 初始化成功
├─ L1075 smem_bm_create_success  —  验证传统参数可创建池
├─ L1089 smem_bm_create2_total_exceed_32t_without_enable56bits_gva_failed  —  未开启 56 位 GVA 时拒绝超过 32 TiB
├─ L1112 smem_bm_create_total_exceed_32t_failed  —  验证旧创建接口的 32 TiB 上限
├─ L1125 smem_bm_create2_total_exceed_32t_with_enable56bits_gva_success  —  开启 56 位 GVA 后允许超过 32 TiB
└─ L1148 smem_bm_create2_total_at_32t_boundary_without_enable56bits_gva_success  —  验证默认模式恰好 32 TiB 的边界

文件级函数
└─ L1170 MockInitAndCreateHandle()  —  预置依赖并创建测试句柄

SmemBmTest · 测试用例
├─ L1196 smem_bm_join_failed  —  模拟入组失败
├─ L1206 smem_bm_join_success  —  验证正常入组
├─ L1224 smem_bm_ptr_by_mem_type_failed  —  检查池指针查询失败
└─ L1253 smem_batch_copy_success  —  验证批量拷贝和数据结果

SmemBmProviderCopyTest
├─ L1302 SetUp()  —  准备 Provider 拷贝限制测试的句柄
└─ L1319 TearDown()  —  释放 Provider 测试句柄并清理环境

SmemBmProviderCopyTest · 测试用例
├─ L1333 RejectsClientReadsAndWritesBeforeDispatch  —  验证 Provider 在分发前拒绝普通客户端读写
├─ L1358 AllowsSynchronousUrmaMigration  —  允许同步 URMA 池间迁移
├─ L1371 RejectsUnsupportedMigrationBeforeDispatch  —  禁止不支持的迁移进入底层
├─ L1383 RejectsAutoWithLocalBufferBeforeDispatch  —  AUTO 使用本地缓冲区时提前拦截
└─ L1401 ProxyAndInProcessRankCanInitiateCopy  —  允许 Proxy 与进程内成员主动拷贝

SmemBmTest · 测试用例
├─ L1414 smem_bm_copy_batch_not_joined  —  验证公开批量接口拒绝未入组请求
├─ L1451 smem_bm_wait_success  —  验证公开等待接口成功
├─ L1460 smem_bm_register_user_mem_success  —  验证用户内存注册成功
├─ L1479 smem_set_extern_logger_failed  —  覆盖外部日志回调设置失败
├─ L1485 smem_set_extern_logger_success  —  验证外部日志回调可注册
├─ L1494 smem_set_log_level_failed  —  检查无效日志级别
├─ L1500 smem_set_log_level_success  —  验证可设置合法日志级别
├─ L1506 smem_get_last_err_code_from_create2_exceeds_32t  —  核对容量超限时的最近错误码
├─ L1528 smem_get_last_err_code_from_create2_before_init  —  核对初始化前建池的错误码
├─ L1537 smem_get_last_err_msg  —  验证最近错误文本可读取
├─ L1543 smem_bm_get_rank_id_by_gva_success  —  核对由有效全局地址查询 rank
├─ L1554 smem_create_config_store_success  —  验证配置存储可创建
├─ L1564 smem_config_store_set_backend_op_failed_with_null  —  拒绝空的后端操作表
├─ L1569 smem_config_store_set_backend_op_overwrite_success  —  验证后端操作表可更新
├─ L1576 smem_create_config_store_reg_success  —  验证 reg 后端的创建路径
├─ L1589 smem_bm_copy_failed  —  覆盖单笔拷贝错误传播
├─ L1610 smem_bm_copy_success  —  核对单笔拷贝成功与数据一致性
├─ L1635 smem_bm_copy_not_joined  —  验证未入组时拒绝公开拷贝
├─ L1660 smem_bm_get_local_mem_size_invalid_handle  —  检查无效句柄的容量查询
├─ L1666 smem_bm_get_local_mem_size_by_mem_type  —  检查各内存类型在测试句柄中的返回容量
├─ L1683 smem_bm_wait_invalid_params  —  检查等待接口的非法参数
├─ L1693 smem_bm_get_rank_id_by_gva_invalid_params  —  检查地址反查 rank 的无效参数
├─ L1703 smem_bm_register_user_mem_invalid_params  —  检查用户注册的无效参数
├─ L1717 smem_bm_unregister_user_mem_invalid_params  —  检查用户注销的无效参数
├─ L1731 smem_bm_uninit_without_init_safe  —  验证未初始化也能安全反初始化
├─ L1736 smem_bm_gva_to_va_nullptr  —  检查空 GVA 的转换结果
├─ L1751 smem_bm_gva_to_va_not_initialized  —  检查初始化前转换地址
├─ L1762 smem_bm_gva_to_va_invalid_mem_type  —  拒绝非法内存类型转换
├─ L1776 smem_bm_gva_to_va_valid_address  —  验证有效 GVA 能转换
├─ L1796 smem_bm_extend_local_mem_param_error  —  检查扩容接口参数错误
├─ L1817 CheckRankConfigConsistency_all_matches  —  一致性字段全部相同时通过
├─ L1835 CheckRankConfigConsistency_max_hbm_size_non_matches  —  检查 HBM 上限不一致
├─ L1854 CheckRankConfigConsistency_max_dram_size_non_matches  —  检查 DRAM 上限不一致
├─ L1873 CheckRankConfigConsistency_enable_56_bits_gva_non_matches  —  检查 56 位地址开关不一致
├─ L1892 smem_bm_entry_addr_in_host_gva_null  —  检查 Host 窗口为空的判断
├─ L1902 smem_bm_entry_addr_in_host_gva_in_range  —  验证命中 Host 窗口
├─ L1917 smem_bm_entry_addr_in_host_gva_out_of_range  —  验证 Host 窗口外地址被排除
├─ L1932 smem_bm_entry_addr_in_device_gva_null  —  检查设备窗口为空
├─ L1942 smem_bm_entry_addr_in_device_gva_in_range  —  验证命中设备窗口
├─ L1956 smem_bm_entry_addr_in_device_gva_out_of_range  —  排除设备窗口外地址
├─ L1970 smem_bm_entry_check_joined_not_inited  —  检查未初始化时的入组状态
├─ L1980 smem_bm_entry_get_hybm_mem_type_from_gva  —  根据窗口识别 GVA 内存类型
├─ L2001 smem_bm_get_rank_id_before_init_returns_ok  —  覆盖初始化前查询 rank 的调用
├─ L2010 smem_bm_create2_null_option  —  拒绝空创建选项
├─ L2020 smem_bm_create2_option_max_size_zero  —  检查容量上限全零的情况
├─ L2041 smem_bm_create2_option_invalid_deployment_mode  —  检查无效部署模式
├─ L2063 smem_bm_create2_standalone_derives_host_shm  —  核对独立部署自动补充 HOST_SHM 的条件
├─ L2085 smem_bm_create2_option_local_dram_exceeded  —  检查本地 DRAM 超限
├─ L2104 smem_bm_create2_option_max_less_than_local  —  拒绝上限小于本地容量
├─ L2123 smem_bm_extend_local_mem_invalid_handle  —  检查无效句柄上的扩容
├─ L2130 smem_bm_entry_initialize_entity_create_fails  —  模拟实体创建失败
├─ L2161 smem_bm_entry_initialize_reserve_mem_fails  —  模拟地址空间预留失败
├─ L2194 smem_bm_entry_initialize_alloc_device_mem_fails  —  模拟设备内存分配失败
├─ L2234 smem_bm_entry_unregister_mem_free_fails  —  检查注销时释放失败的传播
├─ L2257 smem_bm_get_rank_id_simple  —  覆盖当前 rank 查询
├─ L2264 smem_bm_extend_local_mem_zero_size  —  检查零长度扩容
├─ L2271 smem_bm_entry_data_copy_batch_null_data_sizes  —  拒绝缺少长度数组的批次
├─ L2292 smem_bm_entry_uninitialize_cleans_up  —  检查反初始化后的资源状态
├─ L2312 smem_bm_entry_leave_not_initialized  —  覆盖初始化前离组
├─ L2324 smem_bm_entry_data_copy_auto_direction  —  验证单笔自动推断拷贝方向
├─ L2351 smem_bm_entry_data_copy_batch_auto  —  验证批量 AUTO 路径
├─ L2387 smem_bm_entry_get_rank_id_by_gva_host_past_end  —  检查超过 Host 窗口末端的地址
├─ L2406 smem_bm_get_bindable_leader_address_null_params  —  拒绝为空的 Leader 地址查询参数
├─ L2414 NodeIdentityIpEncoding  —  核对节点 IP 的编码方式
└─ L2437 NodeIdentityStandaloneNodeGroup  —  核对独立部署测试中的节点分组
~~~

函数式宏 `MOCKER_CPP`（L46）按指定函数指针类型选中待替换的接口，供测试注入模拟行为。

</details>

### `smem_bm_entry_test.cpp`

核对 Group Manager 角色推导读取的是实际配置的本地池容量。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/smem/smem_bm_entry_test.cpp#L950)

~~~text
SmemBmEntryTest
└─ DeriveRankRole_FromLocalMemory
~~~

<details>
<summary>逐函数说明（117 项，按源码行号）</summary>

~~~text
TestConfigStoreManager
├─ L32   RegisterReconnectHandler()  —  忽略重连回调
├─ L33   ReConnectAfterBroken()  —  模拟重连成功
├─ L37   GetConnectStatus()  —  固定返回已连接
├─ L41   SetConnectStatus()  —  忽略连接状态修改
├─ L42   RegisterClientBrokenHandler()  —  忽略客户端断链注册
├─ L43   RegisterServerBrokenHandler()  —  忽略服务端断链注册
├─ L44   Set()  —  模拟设值成功
├─ L48   Add()  —  模拟累加成功
├─ L52   Remove()  —  模拟删除成功
├─ L56   QueryAlive()  —  模拟成员在线
├─ L61   PrefixGet()  —  模拟前缀查询成功
├─ L65   Append()  —  模拟追加成功
├─ L69   Cas()  —  模拟比较交换成功
├─ L74   Watch()  —  模拟键监听成功
├─ L80   Watch()  —  模拟 rank 监听成功
├─ L85   Unwatch()  —  模拟取消订阅成功
├─ L89   Write()  —  模拟按偏移写入成功
├─ L93   GetCompleteKey()  —  返回原始键名
├─ L97   GetCommonPrefix()  —  返回空前缀
├─ L101  GetCoreStore()  —  返回当前模拟 Store
└─ L107  GetReal()  —  模拟读取成功

SmemBmEntryTest
├─ L129  SetUp()  —  创建模拟 Store 和待测 BM 实例
└─ L145  TearDown()  —  释放测试对象并恢复替身

SmemBmEntryTest · 测试用例
├─ L159  AddrInHostGva_NullHostGva_ReturnsFalse  —  Host 基址为空时判为不命中
├─ L165  AddrInHostGva_AddressAtStart_ReturnsTrue  —  Host 窗口起点有效
├─ L170  AddrInHostGva_AddressInMiddle_ReturnsTrue  —  Host 窗口中间地址有效
├─ L175  AddrInHostGva_AddressAtEnd_ReturnsTrue  —  包含末端但未越界的区间有效
├─ L181  AddrInHostGva_AddressBeforeRange_ReturnsFalse  —  排除低于 Host 起点的地址
├─ L186  AddrInHostGva_SizeExceedsRange_ReturnsFalse  —  排除长度跨越 Host 末端的区间
├─ L193  AddrInHostGva_AddressAfterRange_ReturnsFalse  —  排除高于 Host 末端的地址
├─ L198  AddrInHostGva_ZeroSize_ReturnsTrue  —  检查 Host 窗口内零长度区间
├─ L203  AddrInDeviceGva_NullDeviceGva_ReturnsFalse  —  设备基址为空时判为不命中
├─ L209  AddrInDeviceGva_AddressAtStart_ReturnsTrue  —  设备窗口起点有效
├─ L214  AddrInDeviceGva_AddressInMiddle_ReturnsTrue  —  设备窗口中间地址有效
├─ L219  AddrInDeviceGva_AddressBeforeRange_ReturnsFalse  —  排除低于设备起点的地址
├─ L224  AddrInDeviceGva_SizeExceedsRange_ReturnsFalse  —  排除越过设备末端的长度
├─ L230  AddrInDeviceGva_AddressAfterRange_ReturnsFalse  —  排除设备窗口之后的地址
├─ L235  GetHybmMemTypeFromGva_HostAddress_ReturnsHost  —  把 Host GVA 识别为 Host
├─ L240  GetHybmMemTypeFromGva_DeviceAddress_ReturnsDevice  —  把设备 GVA 识别为 Device
├─ L245  GetHybmMemTypeFromGva_UnknownAddress_ReturnsButt  —  未知地址返回无效类型
├─ L250  GetHybmMemTypeFromGva_NullHost_ReturnsButt  —  缺少 Host 基址时不误判为 Host
├─ L257  GetRankIdByGva_HostGva_ReturnsCorrectRank  —  按 Host 窗口跨度计算 rank
├─ L267  GetRankIdByGva_DeviceGva_ReturnsCorrectRank  —  按设备窗口跨度计算 rank
├─ L277  GetRankIdByGva_UnknownGva_ReturnsUint32Max  —  未知 GVA 返回 UINT32_MAX
├─ L282  TransToHybmDirection_H2G_DeviceToGlobalHost  —  核对 H2G 在给定地址组合下能解析
├─ L289  TransToHybmDirection_G2L_HostToDevice  —  检查全局到本地设备的方向转换
├─ L296  TransToHybmDirection_G2G_GlobalToGlobal  —  检查两个全局地址之间的方向转换
├─ L303  TransToHybmDirection_L2G_DeviceToGlobalDevice  —  检查本地设备到全局设备的转换
├─ L310  TransToHybmDirection_G2H_GlobalToLocalHost  —  检查全局地址到本地 Host 的转换
├─ L317  TransToHybmDirection_L2GH_DeviceToGlobalHost  —  检查本地设备写全局 Host 的方向
├─ L324  TransToHybmDirection_GH2L_GlobalHostToDevice  —  检查全局 Host 读到设备的方向
├─ L331  TransToHybmDirection_GH2H_GlobalHostToLocalHost  —  检查全局 Host 读到本地 Host 的方向
├─ L338  TransToHybmDirection_H2GH_LocalHostToGlobalHost  —  检查本地 Host 到全局 Host 的方向
├─ L345  TransToHybmDirection_UnrecognizedAddress_ReturnsButt  —  无法识别地址时返回无效方向
├─ L352  Id_ReturnsConfiguredId  —  取回配置的实例 ID
├─ L357  GetCoreOptions_ReturnsConfiguredOptions  —  取回实体核心选项
├─ L363  GetGvaAddress_ReturnsDeviceGva  —  确认默认 GVA 返回设备基址
├─ L368  GetHostGvaAddress_ReturnsHostGva  —  确认 Host 基址查询
├─ L373  GetDeviceGvaAddress_ReturnsDeviceGva  —  确认设备基址查询
├─ L378  DataCopy_NullSrc_ReturnsInvalidParam  —  单笔拷贝拒绝空源指针
├─ L384  DataCopy_NullDest_ReturnsInvalidParam  —  拒绝空目的指针
├─ L390  DataCopy_ZeroSize_ReturnsInvalidParam  —  拒绝零长度拷贝
├─ L397  DataCopy_InvalidType_ReturnsInvalidParam  —  拒绝无效拷贝类型
├─ L404  DataCopy_NotInited_ReturnsNotInitialized  —  未初始化返回对应错误
├─ L412  DataCopy_NotJoined_ReturnsNotStarted  —  未入组返回未启动
├─ L420  DataCopyBatch_NullSources_ReturnsInvalidParam  —  批量拒绝空源数组
├─ L431  DataCopyBatch_NullDestinations_ReturnsInvalidParam  —  批量拒绝空目的数组
├─ L442  DataCopyBatch_ZeroBatchSize_ReturnsInvalidParam  —  拒绝批次数为零
├─ L453  DataCopyBatch_NullDataSizes_ReturnsInvalidParam  —  拒绝空长度数组
├─ L464  DataCopyBatch_InvalidType_ReturnsInvalidParam  —  批量拒绝无效类型
├─ L475  DataCopyBatch_NotInited_ReturnsNotInitialized  —  未初始化时禁止提交批次
├─ L487  ExtendLocalMem_InvalidMemType_ReturnsInvalidParam  —  扩容拒绝非法内存类型
├─ L494  ExtendLocalMem_ZeroSize_ReturnsInvalidParam  —  拒绝零长度扩容
├─ L501  ExtendLocalMem_NotInited_ReturnsNotInitialized  —  初始化前禁止扩容
├─ L508  RegisterMem_DuplicateAddr_ReturnsOk  —  重复注册同一地址仍成功
├─ L517  UnRegisterMem_AddrNotFound_ReturnsOk  —  注销不存在的地址仍成功
├─ L524  RegisterMem_NotInited_ReturnsError  —  未初始化时注册失败
├─ L531  UnRegisterMem_NotInited_ReturnsError  —  未初始化时注销失败
├─ L538  Wait_NotInited_ReturnsNotInitialized  —  未初始化时等待失败
├─ L545  CheckJoined_NullGroup_ReturnsNotStarted  —  组对象为空时尚未启动
├─ L551  Wait_Success_ReturnsOk  —  正常等待成功
├─ L560  RegisterMem_Success_ReturnsOk  —  登记业务内存成功
├─ L571  UnRegisterMem_Success_ReturnsOk  —  撤销业务内存成功
├─ L581  UnRegisterMem_FreeFail_ReturnsError  —  注销时底层释放失败向上传递
├─ L591  DataCopy_FullPath_Success  —  验证单笔完整成功路径
├─ L603  DataCopy_WithExternalStream_Success  —  单笔拷贝可传外部流
├─ L616  DataCopy_NotConnected_ReturnsNotConnected  —  断链时返回未连接
├─ L628  DataCopy_InvalidDirection_ReturnsInvalidParam  —  拒绝无效方向
├─ L638  DataCopyBatch_FullPath_Success  —  验证批量完整成功路径
├─ L656  DataCopyBatch_UseExternalStream  —  检查批次使用外部流
├─ L676  AllocDramMemBySlice_Exact32GB_OneSlice  —  32 GiB 正好一片
├─ L687  AllocDramMemBySlice_64GB_TwoSlices  —  64 GiB 划为两片
├─ L698  AllocDramMemBySlice_33GB_FullSliceAndRemainder  —  33 GiB 拆为整片与尾片
├─ L709  AllocDramMemBySlice_LessThan32GB_OneSlice  —  不足 32 GiB 仍分一片
├─ L720  AllocDramMemBySlice_AllocFail_ReturnsError  —  分片分配失败时报错
├─ L729  AllocDramMemBySlice_ExportFail_ReturnsError  —  切片导出失败时报错
├─ L740  AllocDramMemBySlice_96GB_ThreeSlices  —  96 GiB 划为三片
├─ L751  GetRealDRAMSize_DefaultZero  —  初始 DRAM 实际容量为零
├─ L756  GetRealHBMSize_DefaultZero  —  初始 HBM 实际容量为零
├─ L761  GetRealDRAMSize_AfterSet  —  读回设置后的 DRAM 容量
├─ L767  GetRealHBMSize_AfterSet  —  读回设置后的 HBM 容量
├─ L773  AllocDramMemBestEffort_SuccessOneSlice  —  尽力分配可完成单片
├─ L785  AllocDramMemBestEffort_MultipleSlices  —  尽力分配可完成多片
├─ L797  AllocDramMemBestEffort_AllocFail_RecoversGracefully  —  分配不足时允许按实际容量收尾
├─ L807  AllocDramMemBestEffort_ExportFail_ReturnsError  —  尽力分配下导出失败仍报错
├─ L819  AllocDramMemBestEffort_MaxSizeZero_ReturnsOk  —  上限为零时无需申请
├─ L829  AllocDramMemBestEffort_NonAlignedSize_CorrectSliceCount  —  非对齐容量也能正确计算片数
├─ L840  AllocDramMem_ZeroMaxDRAMSize_ReturnsOk  —  没有 DRAM 需求时直接成功
├─ L848  AllocDramMem_BestEffortFlag_UsesBestEffort  —  检查标志能切换到尽力分配
├─ L863  AllocDramMem_DefaultPath_Success  —  验证默认分配路径成功
├─ L878  AllocDramMem_DefaultAllocFail_ReturnsError  —  默认分配失败向上传递
├─ L890  AllocDramMem_DefaultExportFail_ReturnsError  —  默认路径导出失败向上传递
├─ L905  ExtendLocalMem_AllocFail_NoSizeUpdate  —  扩容分配失败不增加容量
├─ L917  ExtendLocalMem_ExportFail_NoSizeUpdate  —  扩容导出失败不增加容量
├─ L934  OnEstablishConnection_DoesNotImportSlicesAgain  —  确认建链阶段不会重复导入切片
├─ L950  DeriveRankRole_FromLocalMemory  —  用本地容量区分 Provider 与 Proxy
└─ L960  MissingGlobalRegistrationReturnsPublicErrorForSingleAndBatchCopy  —  全局地址缺少注册时单笔和批量均返回公开错误码
~~~

函数式宏 `MOCKER_CPP`（L17）按指定函数指针类型选中待替换的接口，供测试注入模拟行为。

</details>

### `test_group_manager.cpp`

验证 Proxy–Proxy 被剪枝、Proxy 仍能进入 Active，以及恢复后剪枝保留。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/smem/store/test_group_manager.cpp#L747)

~~~text
GmGroupManagerTest
├─ ProxyProxyPair_NoLinkEstablished
├─ ProxyPromotesToActive_WithoutProxyProxyLink
└─ RestoreProxyPair_ForcesIdleAndStaysIdle
~~~

<details>
<summary>逐函数说明（69 项，按源码行号）</summary>

~~~text
GmGroupManagerTest
├─ L48   MakeSender()  —  构造可记录或模拟失败的发送回调
├─ L58   SetUp()  —  准备有后台发送任务的 GM
├─ L66   TearDown()  —  停止后台任务并清理状态
├─ L72   GetLink()  —  读取一条有向链路的状态
├─ L77   GetRank()  —  取指定成员状态
├─ L82   MakeInfo()  —  构造签入描述
└─ L94   MakeInfoWithRole()  —  构造带角色标签的成员描述

GmGroupManagerTest · 测试用例
├─ L102  CheckIn_ThenSendWorker_AddToWhitelistFails_AndDegrades  —  验证白名单发送失败后链路降级
├─ L119  CheckIn_AddAndEstConBothSucceed_LinksReachConnected  —  交换和建链都成功时进入 CONNECTED
└─ L148  DrivePendingScansAndEnqueues_EstConFailsThenDegrades  —  建链连续失败后触发降级

GroupManagerTest
├─ L177  SetUp()  —  准备状态机测试对象
├─ L188  TearDown()  —  释放状态机测试资源
├─ L193  MakeInfo()  —  为状态迁移构造成员信息
├─ L204  GetLink()  —  读取待断言的矩阵元素
└─ L209  GetRank()  —  读取待断言的成员状态

GroupManagerTest · 测试用例
├─ L215  InitialStateAllIdle  —  检查初始成员均空闲
├─ L228  CheckInSingleRank  —  单成员可以签入
├─ L234  CheckInDoubleFails  —  重复签入失败
├─ L240  CheckInInvalidRank  —  拒绝越界 rank
├─ L245  CheckInCreatesExchangingLinks  —  签入后相关链路开始交换
├─ L253  CheckInNoPeersNoLinks  —  没有对端时不创建连接
├─ L263  CheckInAndGetAliveRanks  —  签入成员出现在存活集合
├─ L271  CheckoutSuccess  —  正常签出成功
├─ L278  CheckoutFromIdleFails  —  空闲成员不能再次签出
├─ L283  CheckoutSendsRemoveFromWhitelist  —  退出时通知对端移除白名单
├─ L294  AckAddToWhitelistAdvancesLink  —  白名单确认推进交换阶段
├─ L302  AckEstablishConnectionAdvancesLink  —  建链确认推进连接阶段
├─ L317  AckUnknownOpNoChange  —  未知操作确认不改变状态
├─ L324  AcK_INVALID_RANKIgnored  —  忽略无效 rank 的确认
├─ L331  GetAliveRanksExcludesIdle  —  存活列表排除空闲成员
├─ L339  GetAliveRanksExcludesLeaving  —  存活列表排除正在退出的成员
└─ L349  CheckInTriggersStateTransitions  —  签入驱动成员与链路迁移

GmGroupManagerTest · 测试用例
├─ L357  OnLinkBroken_ClearsAllLinksAndDegradedLeavingRank  —  断链后清理相关边及降级退出状态
├─ L378  OnLinkBroken_LeavingRankBecomesIdle  —  正在退出的成员断链后回到空闲
├─ L398  CheckInReconnected_PromotesToActiveAndQueriesLinkState  —  重连签入后激活并查询链路
├─ L424  MarkRankReconnected_NonIdleStateSkips  —  非空闲成员跳过重复重连标记
├─ L431  CheckIn_TransOverridesNonIdleState  —  TRANS 签入允许覆盖旧状态
├─ L447  CheckIn_TransClearsGhostLinks  —  TRANS 再签入清除残留链路
├─ L465  PromoteCheckedInRanks_AllIdleLinksPromotesToActive  —  无必需连接时可直接激活
├─ L494  PromoteCheckedInRanks_WaitsForActivePeerReverseLink  —  等活跃对端的反向连接就绪
├─ L524  PromoteCheckedInRanks_AllPeersConnectedPromotesToActive  —  所需连接齐备后进入 ACTIVE
└─ L551  QueryLinkStates_WithAliveRanks  —  对存活成员查询连接

GroupManagerTest · 测试用例
└─ L573  MultipleCheckoutAndCheckin_ResetRankStateClearsLinks  —  反复退组入组不会沿用旧连接

GmGroupManagerTest · 测试用例
├─ L592  MarkRankReconnected_RankIdle_SetsActiveAndEnqueuesQuery  —  空闲 rank 重连后激活并安排探测
├─ L603  MarkRankReconnected_WithPeers_StaysActive  —  有对端时重连后保持激活
├─ L615  QueryLinkStates_CallsControllerForAliveRanks  —  控制器只向存活成员发出探测
├─ L635  OnLinkStateResponse_OutOfRangeIgnored  —  忽略越界来源的状态回报
├─ L644  OnLinkStateResponse_UpdatesLinks  —  用回报刷新有向连接
└─ L666  OnLinkStateResponse_UnknownDstIgnored  —  忽略未知目标成员

GroupManagerTest · 测试用例
├─ L681  SetRankBase_OutOfRangeNoOp  —  越界写基础描述无效
├─ L687  SetRankExternal_OutOfRangeNoOp  —  越界写扩展描述无效
└─ L693  RestoreState_WithLinksAndAlive  —  联合恢复成员、存活集合及矩阵

GmGroupManagerTest · 测试用例
└─ L703  DelayedRemovesRetainEachDepartedInstanceAcrossRejoin  —  延迟删除仍指向每次离开的旧实例

GroupManagerTest · 测试用例
└─ L739  RebuildActiveLinks_NoCrash  —  重建活跃索引可安全完成

GmGroupManagerTest · 测试用例
├─ L747  ProxyProxyPair_NoLinkEstablished  —  两个 Proxy 不建立连接
├─ L760  ProxyDefaultPair_LinksEstablished  —  Proxy 与普通角色仍需建链
├─ L770  ProxyPromotesToActive_WithoutProxyProxyLink  —  缺少 Proxy 互连不妨碍激活
├─ L796  RestoreProxyPair_ForcesIdleAndStaysIdle  —  恢复时强制清除 Proxy 间的旧边
├─ L823  IdleRetry_KeepsPrunedPairIdleButArmsOtherLinks  —  空闲重试只重新激活必需连接
├─ L852  ShouldLink_ProxyPairPruned  —  检查角色筛选明确排除 Proxy 对
├─ L860  ShouldLink_SameNodeRequiresSameNodeLayer  —  同机成员需要匹配同机协议层
├─ L879  ShouldLink_RemoteNodeRequiresRemoteLayer  —  跨机成员需要远端协议层
├─ L897  ShouldLink_UnlayeredRanksAreNotPruned  —  双方无分层信息时保留默认连接
├─ L915  ShouldLink_OneSideUnlayeredIsNotPruned  —  单侧无分层信息时兼容默认连接
├─ L928  ShouldLink_UnlayeredFallbackKeepsProxyPairPruned  —  即使缺少分层配置仍排除 Proxy 互连
├─ L938  ShouldLink_SdmaLayerReachesSameSuperPodOnly  —  SDMA 层仅到达同一超节点
├─ L957  ResetRankState_ClearsRole  —  重置成员时清除角色
├─ L967  PeriodicProbesFollowRecoveredProviderMetadata  —  周期探测遵循恢复的 Provider 信息
└─ L996  OnLinkStateResponse_BackfillsRoleFromPeer  —  从对端回报补全角色
~~~

</details>

### `test_etcd_state_store.cpp`

覆盖 etcd 角色快照的持久化和恢复。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/smem/store/test_etcd_state_store.cpp#L222)

~~~text
EtcdStateStoreTest
├─ PersistRankRolesRoundTripSharesSingleKey
└─ RecoverRestoresRolesAndLinksAtMatchingCapacity
~~~

<details>
<summary>逐函数说明（39 项，按源码行号）</summary>

~~~text
RecordingMockBackend
├─ L52   BackendName()  —  返回模拟后端名称
├─ L57   Get()  —  从记录表取值或返回不存在
├─ L67   PrefixGet()  —  按预设结果模拟前缀查询
├─ L74   Put()  —  记录持久化的键值供断言
├─ L83   Delete()  —  模拟删除持久化项
├─ L90   Exist()  —  用模拟表是否为空来模拟存在性判断
├─ L96   Clear()  —  测试替身保留空的清理钩子
├─ L98   IsDistributed()  —  返回测试指定的分布式开关
├─ L103  SupportsTTL()  —  声明支持过期时间
├─ L108  AcquireDistributedLock()  —  模拟获取分布式锁
├─ L114  ReleaseDistributedLock()  —  模拟归还分布式锁
├─ L120  TryAcquireDistributedLock()  —  模拟尝试获取分布式锁
├─ L127  Initialize()  —  初始化测试后端
└─ L135  UnInitialize()  —  释放测试后端

EtcdStateStoreTest
├─ L140  SetUp()  —  建立记录型后端及待测状态存储
├─ L146  TearDown()  —  清理后端和后台任务
└─ L152  MakeBytes()  —  构造字节序列供序列化测试

EtcdStateStoreTest · 测试用例
├─ L165  DisabledBackendShortCircuitsPersistAndLoad  —  后端禁用时跳过读写
├─ L197  PersistStatesWritesSerializedData  —  成员状态以序列化形式落盘
├─ L222  PersistRankRolesRoundTripSharesSingleKey  —  角色表共用一个键并可完整读回
├─ L241  PersistAliveRanksSortsAndJoins  —  存活编号排序后拼接保存
├─ L253  PersistAliveRanksEmptyDeletesKey  —  空存活集合删除原键
├─ L260  PersistRankBaseRoundTrip  —  基础描述存取一致
├─ L272  PersistRankBaseEmptyDeletesKey  —  基础描述为空时删键
├─ L279  PersistRankExternalRoundTrip  —  多段扩展信息存取一致
├─ L294  PersistRankExternalEmptyDeletesKey  —  空扩展信息触发删键
├─ L301  DeleteRankDeletesBothKeys  —  删除成员时同时清理两类记录
├─ L313  LoadStatesFailsOnTruncatedData  —  拒绝截断的状态数据
├─ L321  LoadAliveRanksIgnoresInvalidEntries  —  读存活列表时跳过非法项
├─ L329  LoadLinksRoundTrip  —  连接矩阵可完整读回
├─ L352  LoadRankExternalFailsOnTruncatedData  —  拒绝不完整的扩展数据
├─ L359  FlushThreadWritesOnlyWhenDirty  —  仅当链路状态变更时刷写
├─ L374  FlushThreadDisabledBackendDoesNotStart  —  禁用后端时不启动刷写线程
├─ L382  RecoverSkipsWhenNotDistributed  —  非分布式环境跳过恢复
├─ L390  RecoverFreshStartWhenNoEpoch  —  没有 epoch 时按新集群启动
├─ L397  RecoverPreservesRolePrefixWhenRolesSnapshotHasLargerCapacity  —  较大的角色快照保留有效前缀
├─ L416  RecoverRestoresRolesAndLinksAtMatchingCapacity  —  规模相同时恢复角色和连接
├─ L438  RecoverIgnoresRolesSnapshotShorterThanStates  —  忽略比成员表更短的角色快照
└─ L454  RecoverDiscardsLinksWhenServerMatrixStrideDiffers  —  矩阵跨度变化时丢弃旧链路
~~~

</details>

### `hybm_conn_based_segment_test.cpp`

验证池导入与地址映射生命周期、大页 memfd、A5 URMA 本地池注册条件。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L205)

~~~text
HybmConnBasedSegmentTest
├─ RemoteProviderVaRegistrationFollowsImportLifetime
├─ ProviderMemfdPoolExportsProcHandleAndReleasesHugePages
└─ LocalProviderRegistrationIsLimitedToA5Urma
~~~

<details>
<summary>逐函数说明（62 项，按源码行号）</summary>

~~~text
HybmConnBasedSegmentTest
├─ L52   MakeOptions()  —  构造段类型、容量与 rank 选项
├─ L64   MakeIdentity()  —  生成可比较的节点身份
├─ L72   MakeHostSlice()  —  建立带地址的 Host 切片
├─ L77   AddHostVaInfo()  —  向 VA 管理器加入 Host 映射
├─ L87   SetUp()  —  准备段和地址测试环境
└─ L93   TearDown()  —  释放映射并还原测试状态

HybmConnBasedSegmentTest · 测试用例
├─ L101  ValidateOptions_ChecksTypeAlignAndOverflow  —  检查类型、对齐和溢出约束
├─ L124  ReserveAndUnreserveMemorySpace_ManageAddressWindow  —  预留和归还地址窗口
├─ L145  ClassifyGvaBatch_MatchesPerItemClassification  —  批量分类与逐个分类结果相同
├─ L185  FixedAddressCanBeRetriedAfterMmapConflict  —  固定地址映射冲突后可重试
├─ L205  RemoteProviderVaRegistrationFollowsImportLifetime  —  远端池的 VA 登记随导入和移除变化
├─ L244  FailedProviderImportPreservesReservedWindow  —  导入失败时保留预留窗口
├─ L263  LvaShmReservePhysicalMemory_TouchesEachLargePage  —  逐个触碰大页以落实物理内存
├─ L275  AllocLocalMemory_MapsOneSliceAndTracksVa  —  分配一个切片并跟踪其地址
├─ L300  Export  —  检查整段和切片的导出内容
├─ L339  Export_AfterRereserveUsesCurrentSlice  —  重新预留后导出当前切片
├─ L362  Import_StoresDeserializedHostExportInfo  —  保存反序列化后的 Host 描述
├─ L385  MmapAndUnmap_RegisterAndClearImportedGva  —  映射时登记、解映射时清除导入 GVA
├─ L424  GetMemSlice_ValidatesIdBeforeReturningSlice  —  取切片前校验 ID
├─ L438  MemoryInRange_ChecksBeginAndEndBounds  —  检查区间首尾都在窗口内
├─ L454  FreeMemory_ReleasesSlicesAndReservedWindow  —  释放内存时清理切片和预留区
├─ L476  PrepareShareMemoryFd_ExpandsBackingFileToRequestedSize  —  按目标容量增大后备文件
├─ L500  MapSlice_SizeZeroReturnsOk  —  零长度映射直接成功
├─ L510  RemoveImported_RemovesSpecifiedRanksFromMapAndImports  —  从映射和导入表移除指定对端
├─ L561  RegisterMemory_AddsDeviceSliceIntoSegment  —  设备内存注册后进入切片表
├─ L579  ReleaseSliceMemory_RemovesRegisteredSliceAndVaInfo  —  释放注册切片时移除 VA 记录
├─ L596  ReleaseRegisteredHostMemory_UnregistersDeviceForProviderAndProxy  —  两种角色释放注册 Host 区时都撤销设备登记
├─ L624  ReleaseProviderPoolAndProxyDeviceSlice_DoesNotUnregisterHost  —  释放池或 Proxy 设备切片不误注销 Host
├─ L642  GetExportSliceSize_ReturnsHostExportInfoSize  —  导出长度等于 Host 描述所需大小
├─ L651  UnReserveMemorySpace_NoInit_NoCrash  —  未初始化也能安全撤销预留
├─ L658  CheckSdmaReaches_Default_ReturnsFalse  —  默认不判定 SDMA 可达
├─ L664  MemoryInRange_NullAddr_ReturnsFalse  —  空指针不属于有效范围
├─ L670  Export_Empty_ReturnsOk  —  整段无内容可导出时仍成功
└─ L677  Export_NullSlice_ReturnsInvalidParam  —  显式传空切片返回参数错误

文件级函数
└─ L693  ObserveProviderMmap()  —  记录 Provider 映射时的 NUMA 策略

HybmProviderNumaPolicyTest
├─ L712  SetUp()  —  准备 NUMA 映射测试
├─ L761  TearDown()  —  恢复线程策略与映射环境
├─ L772  MapProvider()  —  按测试条件映射 Provider 池
└─ L783  CurrentPolicy()  —  读取当前线程的 NUMA 策略

HybmProviderNumaPolicyTest · 测试用例
├─ L798  ProviderInterleavesPoolAndRestoresThreadPolicy  —  池按节点交错分配后恢复策略
├─ L806  FailedMappingRestoresThreadPolicy  —  即使映射失败也恢复策略
├─ L814  PerformanceModeKeepsOriginalAllocation  —  性能模式保留原分配行为
├─ L821  ExplicitBindingIsPreserved  —  显式 NUMA 绑定不会被覆盖
└─ L837  UrmaAllocationIsUnchanged  —  不改变 URMA 的分配方式

文件级函数
└─ L847  UseTemporaryProviderPoolPath()  —  切换到隔离的测试池路径

HybmConnBasedSegmentTest · 测试用例
├─ L861  ReplacedInodeRemapsNewPoolDespitePreopenedOldDescriptor  —  文件被替换后重新映射新 inode
├─ L929  LocalProviderRegistrationIsLimitedToA5Urma  —  同机池注册限于 A5 URMA 条件
├─ L983  ProviderPoolFilesDistinguishNotReadyLiveAndStalePools  —  区分未就绪、使用中和残留池文件
├─ L1016 NodeIdentity_LayoutEqualityAndHash  —  核对节点标识布局、比较和哈希
├─ L1045 NodeIdentity_HashIsStable  —  相同节点标识的哈希稳定
├─ L1056 ValidateOptions_RejectsInvalidNodeIdentityForHostCombo  —  Host 组合拒绝无效节点身份
├─ L1076 ValidateOptions_HostComboOnlyValidatesInStandaloneMode  —  仅独立部署执行 Host 组合约束
├─ L1093 ProviderShmPathIsStablePerIdentity  —  相同节点身份得到稳定池路径
├─ L1117 IsSameNodeOnlyMatchesFullIdentity  —  完整身份相同才判为同节点
└─ L1135 HostExportInfoIdentitySurvivesSerializeDeserialize  —  节点身份经过序列化往返仍一致

文件级函数
├─ L1167 ReadHugePages()  —  读取当前大页统计
└─ L1185 ReserveAlignedVa()  —  预留按指定粒度对齐的地址

HybmConnBasedSegmentTest · 测试用例
├─ L1204 ProviderMemfdPoolExportsProcHandleAndReleasesHugePages  —  memfd 可导出进程句柄且回收大页
├─ L1300 PreOpenProviderShmIsRemoteUnlessFullIdentityMatches  —  身份不完整匹配时不预开本机池
├─ L1323 LocalUrmaBatchTranslatesImportedShmSlice  —  本地 URMA 批次能转换导入的共享切片
├─ L1365 LocalUrmaBatchKeepsUnsupportedShmBatchesUnchanged  —  不适用本机转换时保留原批次
└─ L1400 UnmappingLocalShmReleasesLocalUrmaRegistration  —  解映射时释放本机 URMA 注册
~~~

函数式宏 `MOCKER_CPP`（L46）按指定函数指针类型选中待替换的接口，供测试注入模拟行为。

</details>

### `provider_rdma_path_test.cpp`

验证 Device RDMA 握手、同一 rank 重入、批量提交等待与失败链路隔离。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp#L217)

~~~text
ProviderRdmaPathTest
├─ HandshakeUsesProxyGvaAndReconnectsSameRankTwice
├─ AsyncAndBatchTransfersWaitOncePerSubmissionGroup
└─ TransferFailureInvalidatesOnlyFailedLink
~~~

<details>
<summary>逐函数说明（16 项，按源码行号）</summary>

~~~text
文件级函数
└─ L43   AscendRtApi()  —  获取 Ascend 运行时实现供替换

ProviderRdmaPathTest
├─ L69   Hook()  —  记录 API 钩子以便统一撤销
├─ L80   SetUp()  —  准备 RDMA 设备替身与控制环境
├─ L171  TearDown()  —  关闭链路并恢复运行时 API
├─ L180  StartProvider()  —  启动测试 Provider 并登记池
├─ L190  ConnectProxy()  —  建立 Proxy 到 Provider 的连接
└─ L207  RegisterProxyMemory()  —  登记 Proxy 的测试缓冲区

ProviderRdmaPathTest · 测试用例
├─ L217  HandshakeUsesProxyGvaAndReconnectsSameRankTwice  —  握手使用 Proxy GVA，同 rank 可连续重连
├─ L248  NewHandshakeSkipsDownPortAndRejectsWhenNoActivePort  —  跳过失效端口，无活动端口时拒绝握手
├─ L287  PortQueryFailureSkipsOnlyTheAffectedDevice  —  端口查询失败只跳过相关设备
├─ L305  AsyncAndBatchTransfersWaitOncePerSubmissionGroup  —  异步与批量提交按组等待一次
├─ L332  InvalidRangesAreRejectedBeforeSubmittingAnyWr  —  地址越界时不提交任何工作请求
├─ L358  TransferFailureInvalidatesOnlyFailedLink  —  传输失败只使对应链路失效
├─ L376  FailedQpRemovalRetainsResourcesAndSuppressesLinkReadiness  —  销毁 QP 失败时保留资源并隐藏就绪状态
├─ L393  ChangedProviderDescriptionInvalidatesCachedLink  —  Provider 描述变化时旧链路失效
└─ L413  ProviderRejectsUnregisteredPoolAndStaleHandshake  —  拒绝未注册的池及过期握手
~~~

</details>

### `rdma_provider_completion_test.cpp`

验证每 QP 的完成资源、信号等待和清理顺序。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L307)

~~~text
ProviderRdmaCompletionTest
├─ EachQpUsesItsOwnNotifyAndStreamWithoutPollingCq
└─ OwnedNativeStreamOrdersDoorbellsBeforeNotifyWithoutRuntimeWait
~~~

<details>
<summary>逐函数说明（17 项，按源码行号）</summary>

~~~text
ProviderRdmaCompletionTest
├─ L73   SetUp()  —  准备 RDMA 完成通知替身
├─ L235  PrepareNativeStream()  —  配置原生流和门铃测试路径
└─ L259  TearDown()  —  恢复流、通知与设备替身

ProviderRdmaCompletionTest · 测试用例
├─ L265  SignalPublishesOneAndUnregistersBeforeFree  —  信号值为 1 且先注销再释放
├─ L276  SignalAllocationFailureDoesNotRegisterOrFree  —  分配信号失败后不再注册或重复释放
├─ L285  SignalRegistrationFailureReleasesAllocation  —  注册失败时释放已分配信号
├─ L294  FailedDeregistrationRetainsSignalUntilRetry  —  注销失败保留信号以便重试
├─ L307  EachQpUsesItsOwnNotifyAndStreamWithoutPollingCq  —  各 QP 独享流和通知，无需轮询 CQ
├─ L322  OffsetFallbackUsesExplicitLogicDevice  —  偏移回退路径使用指定逻辑设备
├─ L331  InitializationFailureCleansPrivateResources  —  初始化失败释放私有资源
├─ L340  NotifyCreationFailureClosesStream  —  通知创建失败时关闭流
├─ L349  FailedWaitCannotReuseNotifyAndFailedStreamDestroyPreservesIt  —  等待失败后通知不可复用，销毁流失败时保留通知
├─ L367  FailedNotifyDestructionRetainsItWithoutDestroyingStreamTwice  —  通知销毁失败不会导致重复销毁流
├─ L381  OwnedNativeStreamOrdersDoorbellsBeforeNotifyWithoutRuntimeWait  —  原生流保证门铃先于通知，无需运行时等待
├─ L405  FailedNativeWaitCannotSucceedOrReuseCompletion  —  原生等待失败不能误报成功或复用完成对象
├─ L418  FailedNativeCleanupRetainsNotifyUntilStreamReleased  —  流释放前保留通知以便重试
└─ L431  NativeInitializationFailureDoesNotAllocateNotify  —  原生初始化失败时不分配通知
~~~

函数式宏 `MOCKER_CPP`（L25）按指定函数指针类型选中待替换的接口，供测试注入模拟行为。

</details>

### `provider_urma_path_test.cpp`

验证 Device URMA 的 TCP 控制端口和设备通道端口独立，以及重入和失败清理。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L244)

~~~text
ProviderUrmaPathTest
├─ RealControlHandshakeKeepsDeviceChannelPortIndependentOfTcpPort
├─ SameRankRejoinsTwiceWithoutDrainingSurvivingRank
└─ FailedPrepareCleansUpAndAllowsFreshHandshake
~~~

<details>
<summary>逐函数说明（15 项，按源码行号）</summary>

~~~text
文件级函数
├─ L42   AscendRtApi()  —  获取用于注入测试行为的 Ascend 接口
└─ L61   Await()  —  限时轮询指定条件

ProviderUrmaPathTest
├─ L76   Hook()  —  安装并保存运行时替身
├─ L87   SetUp()  —  准备 URMA 测试设备和协议环境
├─ L209  TearDown()  —  关闭会话并移除测试钩子
├─ L218  StartProvider()  —  拉起 URMA 控制服务并准备池
└─ L229  PrepareProxy()  —  为 Proxy 预备目标端点和设备通道

ProviderUrmaPathTest · 测试用例
├─ L244  RealControlHandshakeKeepsDeviceChannelPortIndependentOfTcpPort  —  真实控制握手保持 TCP 端口与设备通道端口独立
├─ L274  SameRankRejoinsTwiceWithoutDrainingSurvivingRank  —  同 rank 两次重入不排空仍在线的对端
├─ L293  ReconnectsAfterPeerControlSocketCloses  —  控制套接字断开后可重新建立会话
├─ L315  IncompatibleEndpointAndMalformedPoolOfferNeverExposeLink  —  不兼容端点或非法池描述不发布可用链路
├─ L332  FailedPrepareCleansUpAndAllowsFreshHandshake  —  准备失败能清理并重新握手
├─ L347  FailedRankCleanupIsRetriedBeforeClosingDevice  —  关闭设备前重试未完成的成员清理
├─ L366  ProviderRegistrationAndPrepareRejectInvalidState  —  无效状态下拒绝注册和传输准备
└─ L388  RemovalGenerationRejectsAnEarlierAcceptedHandshake  —  按移除代次阻止旧握手重新生效
~~~

</details>

### `host_hcom_transport_manager_test.cpp`

验证 Host RDMA 的连接方向、pool MR 和 Provider 服务的 key 生命周期。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L1835)

~~~text
StandaloneHostRdmaTransportManagerTest
├─ LowerRankProxyUsesNativeHcomConnectWithPoolMr
├─ ProviderReportsNativeHcomChannelAndDoesNotDial
└─ ProviderExportsOnePoolKeyUntilTeardown
~~~

<details>
<summary>逐函数说明（121 项，按源码行号）</summary>

~~~text
DlHcomApiFnGuard
└─ L59   ~DlHcomApiFnGuard()  —  恢复替换前的 HCOM 函数指针

文件级函数
├─ L86   FakeServiceCreate()  —  模拟创建服务实例
├─ L91   FakeServiceBind()  —  模拟服务绑定端口
├─ L98   FakeServiceBindFailFirst()  —  模拟首次绑定端口失败
├─ L106  FakeServiceStart()  —  模拟服务启动成功
├─ L113  FakeServiceStartFailFirst()  —  仅首次启动服务失败
├─ L121  FakeServiceDestroy()  —  模拟服务销毁
├─ L125  FakeSetTlsOptions()  —  模拟设置 TLS 选项
├─ L128  FakeRegisterChannelBrokerHandler()  —  模拟注册通道代理回调
├─ L129  FakeRegisterHandler()  —  模拟安装服务处理函数
├─ L130  FakeSetDeviceIpMask()  —  模拟配置设备 IP 掩码
├─ L131  FakeSetExternalLogger()  —  模拟接入外部日志
├─ L136  FakeRegisterAssignMr()  —  模拟登记并分配 MR
├─ L141  FakeGetMrInfo()  —  返回测试 MR 的信息
├─ L151  FakeServiceDestroyMemoryRegion()  —  模拟销毁注册区
├─ L157  FakeServiceDisConnect()  —  模拟断开通道
├─ L163  FakeServiceConnectOk()  —  模拟主动建链成功
├─ L169  FakeServiceConnectFail()  —  模拟主动建链失败
├─ L174  FakeImportUrmaSegOk()  —  模拟导入 URMA 段成功
├─ L179  FakeContextGetResultOk()  —  模拟查询到操作成功
├─ L187  FakeContextGetResultFail()  —  模拟查询到操作失败
├─ L195  FakeContextGetResultApiError()  —  模拟结果查询接口自身报错
├─ L200  FakeChannelGetFail()  —  模拟单次 GET 失败
├─ L209  FakeChannelPutFail()  —  模拟单次 PUT 失败
├─ L218  FakeChannelPutVFail()  —  模拟向量 PUT 失败
├─ L226  FakeChannelGetVFail()  —  模拟向量 GET 失败
├─ L236  SetupManager()  —  设置测试管理器及成员表
├─ L260  MakePeerMemKey()  —  构造对端内存 key
└─ L273  MakeRankOptions()  —  组合指定 rank 的端点和 MR 参数

HcomTransportManagerStateCleaner
└─ L296  OnTestEnd()  —  每个测试结束后清理共享管理状态

HcomTransportManagerStateCleanerRegistrar
└─ L306  HcomTransportManagerStateCleanerRegistrar()  —  注册测试结束时的清理监听器

HcomTransportManagerTest · 测试用例
├─ L315  IndirectlyCoversRuntimeConfigAndLoggerAdapterViaOpenDevice  —  通过打开设备覆盖配置加载和日志适配
├─ L349  IndirectlyCoversCopyHcomOneSideKeyViaRegisterMemoryRegion  —  通过注册内存验证单边 key 复制
├─ L374  RegisterMemoryRegion_DuplicateSameRange_ReusesAndRefCounts  —  重复注册相同区间复用 MR 并增加引用
├─ L405  RegisterMemoryRegion_PartialOverlap_Rejected  —  拒绝部分重叠的注册
├─ L436  IndirectlyCoversCopyHcomOneSideKeyToOneSideViaQueryMemoryKey  —  通过查询 key 验证单边结构转换
├─ L465  CloseDeviceWithoutServiceReturnsOk  —  没有服务也可关闭设备
├─ L472  RemoveRanksReturnsOk  —  移除成员返回成功
├─ L478  CheckTransportOptionsValidNicBuildsLocalNic  —  合法网卡可生成本地端点
├─ L492  EndPointBrokenValidPayloadDisconnectsChannel  —  有效断链负载触发通道断开
├─ L507  ChannelDisconnectedStaleHandleKeepsCurrentChannel  —  过期断链句柄不影响当前通道
├─ L521  ChannelDisconnectedCurrentHandleClearsChannel  —  当前句柄断开时清空对应通道
├─ L535  InnerReadWriteRemoteNotConnectedOrMissingKeysReturnError  —  断链或缺 key 时拒绝读写
├─ L548  ChannelAsyncCallbackFinishesOrFailsBasedOnContextResult  —  异步回调按上下文结果标记成功或失败
├─ L573  SynchronizeReturnsErrorWhenStreamFailed  —  流失败时同步返回错误
├─ L586  UpdateRankMrInfosSkipsSelfAndZeroSizeAndStoresMr  —  刷新 MR 时跳过自身与零长度项
├─ L635  UpdateRankMrInfosSameGvaNewKeyReplacesStaleMr  —  相同 GVA 的新 key 替换旧注册
├─ L658  RemoveRanksDropsCachedMrAndChannel  —  移除对端后清理 MR 与通道
├─ L680  RemoveRanksKeepsLocalMrCache  —  移除对端保留本地 MR
├─ L702  UpdateRankConnectInfosConnectsWhenChannelEmptyAndOptionProvided  —  有配置但缺少通道时触发连接
├─ L720  UpdateRankConnectInfosStoresNic  —  缓存对端网卡信息
├─ L734  UpdateRankOptionsInvalidRankReturnsInvalidParam  —  更新配置时越界 rank 返回参数错误
├─ L746  UpdateRankOptionsSucceeds  —  正常更新 rank 参数
├─ L761  ConnectHcomChannelAlreadyConnectedReturnsOkWithoutServiceConnect  —  已有连接时不重复拨号
├─ L776  ConnectHcomChannelSetsLinkCountAndPayload  —  建链时设置连接数与身份负载
├─ L807  ConnectHcomChannelAppendsNicInTransScene  —  TRANS 场景在负载中附加网卡
├─ L834  PrepareRejectsDuplicatedPeerNic  —  准备阶段拒绝重复对端网卡
├─ L851  UpdateRankConnectInfosRejectsDuplicatedPeerNic  —  刷新连接信息时拒绝重复网卡
├─ L867  ConnectHcomChannelPropagatesServiceConnectFailure  —  传递底层连接失败
├─ L879  HcomChannelDisconnectedClearsMatchingChannelOnly  —  断链只移除句柄匹配的通道
├─ L892  GetNicDefaultEmpty  —  未配置时网卡为空
├─ L902  NewEndPointCallbackHandlesNullAndNonNull  —  检查新端点回调的空值与有效参数
├─ L926  NewEndPointParksPayloadIdentityUntilPeerNicIsKnown  —  对端网卡未知时暂存连接身份
├─ L949  WaitChannelReadyTimesOutForUnmatchedPeerNic  —  等待不匹配的网卡会超时
├─ L967  EndPointBrokenClearsChannelByHandle  —  按句柄清除已断通道
├─ L978  EndPointBrokenDropsParkedChannel  —  断链移除暂存通道
├─ L995  RemoveRanksDropsParkedChannel  —  退组同时清理暂存通道
├─ L1015 EndPointBrokenCallbackInvalidPayload  —  检查非法断链负载
├─ L1031 SimpleCallbacksReturnOk  —  基础通信回调返回成功
├─ L1043 MultiInstanceOpenClose_IndependentServiceAndSlot  —  多实例各自管理服务和回调槽
├─ L1086 OpenDevice_BindPortConflict_RetriesWithOffset  —  绑定冲突后换端口重试
├─ L1114 OpenDevice_ServiceStartPortConflict_RetriesWithOffset  —  启动冲突后换端口重试
├─ L1141 OpenDevice_OccupiedBasePort_SkipsToNextPort  —  基础端口被占时跳至下一端口
├─ L1196 OpenDevice_RejectsBasePortWithoutRetryHeadroom  —  拒绝无剩余重试空间的起始端口
├─ L1213 OpenDevice_UnbindableAddressFailsFast  —  无法绑定的地址快速失败
├─ L1237 PrepareThreadLocalStreamCreatesOnce  —  同一线程仅创建一次流
├─ L1253 InnerReadRemoteRejectsTooLargeSize  —  拒绝超长单次底层读取
├─ L1264 InnerWriteRemoteRejectsTooLargeSize  —  拒绝超长单次底层写入
├─ L1277 OpenDeviceInvalidOptions  —  打开设备时检查非法配置
├─ L1292 UpdateRankOptionsInvalidRank  —  检查更新成员时的非法编号
├─ L1305 RegisterMemoryRegionInvalidAddrOrSize  —  拒绝非法注册地址或长度
├─ L1321 ReadWriteRemoteWithoutRpcService  —  检查没有 RPC 服务时的同步读写
├─ L1333 ReadRemoteBatchAsyncEmptyDescriptor  —  处理空批量读描述
├─ L1341 ReadRemoteBatchAsyncChannelGetVFailAfterKeyLookup  —  找到 key 后向量读仍可能失败
├─ L1384 ReadWriteRemoteAsyncWithoutRpcService  —  检查没有 RPC 服务时的异步读写
├─ L1398 ReadWriteRemoteAsyncChannelGetPutFailAfterKeyLookup  —  验证命中 key 后 GET 或 PUT 失败的传播
├─ L1443 WriteRemoteBatchAsyncCheckTransportOptions  —  批量写检查传输选项
├─ L1460 WriteRemoteBatchAsyncEmptyCountsReturnsOk  —  空写批次直接成功
├─ L1475 WriteRemoteBatchAsyncChannelPutVFailAfterKeyLookup  —  验证向量写失败的传播
├─ L1518 GetCACallBackInvalidArgs  —  检查 CA 回调的无效参数
├─ L1531 GetCACallBackSuccessBasic  —  验证 CA 正常返回路径
├─ L1550 GetPrivateKeyCallBackInvalidArgs  —  检查私钥回调非法参数
├─ L1556 KeyPassEraseCallBackZeroizesBuffer  —  确认口令缓冲区被清零
├─ L1565 ChannelAsyncCallbackBasic  —  覆盖异步通道回调
├─ L1572 SynchronizeWithoutStreamReturnsOk  —  没有流时无需等待
├─ L1581 SubmitTasksAndFinishThenSynchronizeOkViaManager  —  任务完成后通过管理器同步成功
├─ L1595 GetCertCallBackInvalidArgs  —  检查证书回调非法参数
├─ L1601 GetCertCallBackSuccessBasic  —  检查证书回调正常路径
├─ L1613 GetMemoryRegionByAddrNotFound  —  检查未命中 MR 的返回值
├─ L1623 GetMemoryRegionByAddrHit  —  按区间查到正确 MR
├─ L1640 QueryHasRegisteredBasic  —  核对基本注册范围查询
├─ L1654 UnregisterMemoryRegionZeroAddr  —  检查注销零地址
├─ L1662 UnregisterMemoryRegionAddrNotFound  —  检查注销未登记地址
├─ L1671 UnregisterMemoryRegionWithoutServiceReturnsError  —  没有服务时注销失败
├─ L1680 QueryMemoryKeyNoRegion  —  没有 MR 时取 key 失败
├─ L1692 QueryMemoryKeyFallsBackToHvaWhenTransformMisses  —  地址转换未命中时改用 HVA 查询
├─ L1714 UpdateMemoryKeyRewritesGvaForHostKey  —  Host key 可写入新 GVA
├─ L1734 UpdateMemoryKeySkipsNonHostKey  —  非 Host key 保持不变
├─ L1746 UpdateMemoryKeyNullAddrKeepsGva  —  地址为空时保留原 GVA
├─ L1764 CloseDeviceWithoutService  —  覆盖无服务时的关闭流程
├─ L1772 GetPrivateKeyCallBackFileOpenFail  —  覆盖无法打开私钥文件的错误
├─ L1789 CertVerifyCallBackReturnsZero  —  确认校验回调当前返回 0
├─ L1795 CheckTransportOptionsInvalidNic  —  非法网卡不能通过校验
├─ L1808 PrepareInvalidRankInOptions  —  准备参数中的 rank 必须有效
└─ L1823 HcomChannelDisconnectedNoMatchChannel  —  无句柄匹配时不误删通道

StandaloneHostRdmaTransportManagerTest · 测试用例
├─ L1835 LowerRankProxyUsesNativeHcomConnectWithPoolMr  —  低编号 Proxy 也会用池 MR 主动建立原生 HCOM 连接
├─ L1896 ProviderReportsNativeHcomChannelAndDoesNotDial  —  Provider 报告可用通道但不主动拨号
├─ L1928 ProviderRemovalKeepsLocalPoolRegistration  —  移除对端保留本地池注册
├─ L1945 ProviderExportsOnePoolKeyUntilTeardown  —  池 key 只导出一份并保留到服务销毁
├─ L1997 BrokenCallbackBeforeConnectReturnsCannotPublishChannel  —  建链返回前若已断开则禁止发布通道
└─ L2033 ScalarTransfersSliceBuffersLargerThanFourGiB  —  单笔超过 4 GiB 时拆分底层传输
~~~

</details>

## 从一笔 D2rH 定位到源码

1. 在 `benchmark/bm/pairwise.py` 找 `_Case.prepare_initiator()`。目的地址等于 Provider DRAM 的 GVA 基址加本 Proxy 的分片偏移。
2. 从 `copy_data_batch()` 进入 `pymf_hybrid.cpp`、`smem_bm.cpp`、`smem_bm_entry.cpp`，最后进入 `hybm_data_batch_copy()`。
3. 在 `hybm_entity_default.cpp` 的 `BatchCopyData()` 看本地和远端批次的分组，再到 `hybm_compose_data_op.cpp` 看实际选中的算子。
4. 同机 SHM 路径看 `hybm_conn_based_provider.cpp` 的映射和 `hybm_data_op_host_shm.cpp` 的拷贝。Device RDMA 网络路径看 `RdmaProxyTransportManager::RemoteBatchIO()`，Device URMA 看 `UrmaProxyTransportManager::TransferRemoteBatchAsync()`，Host RDMA 看 `HostDataOpRDMA::BatchDataCopy()`。

在装有 MemFabric Hybrid 的 A2 单卡环境，可使用下面的 workload 沿同一条路径观察。本文依据该提交的源码与 UT 用例编写，未执行 UT 或 Ascend 实机传输。

~~~bash
mfcli benchmark bm --deployment-mode standalone --protocol device_rdma \
  --device 0 --direction D2rH,rH2D --block-size 64K \
  --transfer-size 8M --copy-count 1 --log 1
~~~
