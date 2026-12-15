# BM 独立部署 Provider / Proxy 逐文件走读

源码基线是源仓 [Ascend/memfabric_hybrid master · 49c2360e](https://gitcode.com/Ascend/memfabric_hybrid/commit/49c2360e2e5ed107b5d9673aad838a2c29a37da7)。同目录的 [重构分支走读](./refac-gate0-code-walkthrough.md) 对应草稿 PR 的单独提交。本文中的文件链接固定到源仓提交。

以 BM benchmark 单机单卡为例，**Provider（rank 0）** 创建并持有 DRAM 池，**Proxy（rank 1）** 绑定 NPU、注册业务缓冲区并发起拷贝。双机各选一张卡时，A 机为 rank 0/1，B 机为 rank 2/3。两边的 Proxy 各自访问对端 Provider。

| 术语 | 在这条链路中的含义 |
| --- | --- |
| GVA | BM 暴露给调用方的全局虚拟地址。benchmark 按 Provider rank 取池基址，再加上本 Proxy 的分片偏移。 |
| HVA / DVA | Host 或设备本地可访问的地址。GVA 在同机路径可转成本进程的 HVA，远端路径按协议使用远端地址和访问 key。 |
| Config Store / Group Manager | 收集角色和内存描述，协调导入、建链、Active 与退组。 |
| Provider 控制服务 | Device RDMA 与 Device URMA 在 Store 交换描述后使用的协议控制端点。Host RDMA 使用 HCOM 端点和池 key。 |

## 总流程图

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

下面每个文件单列职责和函数树。树覆盖这条链路用到的主要入口，缩进也用于表示类型成员和处理阶段；箭头表示下游入口或操作。声明、协议结构与测试文件分别用接口树、字段树和用例树表示。


## 文件索引

- [1. Benchmark 入口与进程生命周期](#1-benchmark-入口与进程生命周期)
- [2. SMEM 接口、角色与 BM 实例](#2-smem-接口、角色与-bm-实例)
- [3. Config Store 与 Group Manager](#3-config-store-与-group-manager)
- [4. HYBM Entity、共享池与地址映射](#4-hybm-entity、共享池与地址映射)
- [5. 公共传输层](#5-公共传输层)
- [6. Device RDMA](#6-device-rdma)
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

### `cli.py`

读取部署模式、协议、设备与数据量参数，把 BM 子命令交给 benchmark。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/cli.py#L190)

~~~text
_register_benchmark_command()
├─ _add_benchmark_transport_args()   --deployment-mode、--protocol 等
└─ _add_benchmark_workload_args()    方向与数据量
_run_benchmark() → BenchmarkRunner
~~~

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

### `runtime.py`

管理子进程。Provider 在设定所选可见设备后启动，随后逐卡启动 Proxy。父进程跟踪 Proxy 退出并通知 Provider。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/common/runtime.py#L97)

~~~text
BenchmarkRunner
├─ _spawn()
│  ├─ Provider worker + proxies_exited 事件
│  └─ 每张选中卡一个 Proxy worker
└─ _step_standalone_teardown()       通知本机 Proxy 退出
~~~

### `sync.py`

管理 benchmark 自己的同步和失败传播。跨机时 benchmark 还使用 Store 端口加一的同步端口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/common/sync.py#L26)

~~~text
BenchmarkSync
├─ agree() / _agree_group()         检查测试参数一致
├─ barrier()                        对齐工作阶段
└─ wait_event() / wait_keys()        等待本地事件与跨机信号
~~~

### `rank.py`

将进程角色转为 BM 参数。Provider 设置非零本地 DRAM，Proxy 把本地池容量置零；业务 buffer 由 Proxy 单独分配。Device RDMA 的测试 buffer 在 Join 前准备并注册。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/bm/rank.py#L51)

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

### `smem_bm.h`

公共 C API。业务把 handle 用于加入共享池、查询对端池地址与提交拷贝。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/include/host/smem_bm.h#L154)

~~~text
BM API
├─ smem_bm_init() → smem_bm_create2()
├─ smem_bm_join()
├─ smem_bm_ptr_by_mem_type() / smem_bm_copy_batch()
└─ smem_bm_leave() / smem_bm_destroy()
~~~

### `smem_bm.cpp`

执行入口校验与角色推导。独立部署中有本地 DRAM 的 rank 成为 Provider，零本地 DRAM 和 HBM 的 rank 成为 Proxy。纯 Device RDMA 保留同机 RDMA；Device URMA 与 Host RDMA 会带上 HOST_SHM。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm.cpp#L295)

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

### `smem_bm_entry_manager.h`

声明进程级 BM 管理器。将 rank、设备、Store 等初始化状态与按 BM ID 管理的实例关联。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry_manager.h#L26)

~~~text
SmemBmEntryManager
├─ Instance() / Initialize()
├─ CreateEntryById() / GetEntryByPtr() / RemoveEntryByPtr()
└─ GetRankId() / GetWorldSize() / GetDeviceId()
~~~

### `smem_bm_entry_manager.cpp`

实际完成进程级初始化，并维护 BM handle 对应的 entry。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry_manager.cpp#L49)

~~~text
SmemBmEntryManager
├─ Initialize()                     准备 Store 与本进程的设备和 rank
├─ CreateEntryById()               创建单个 BM 池的 entry
└─ GetEntryByPtr()                  用公共 handle 查找内部实例
~~~

### `smem_hybm_helper.h`

转换 SMEM options 到 HYBM 语义。SMEM 角色标志在入口核对后从下传 flags 中剥离，HYBM 读独立的 clusterRole。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_hybm_helper.h#L97)

~~~text
SmemHybmHelper
├─ TransHybmDataOpType()
├─ TransHybmDeploymentMode()
└─ FillIpAddr()
~~~

### `smem_bm_entry.h`

声明 BM 池实例及其回调。DeriveRankRole() 产出的角色用在 Group Manager 的成员管理和链路剪枝。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/smem_bm/smem_bm_entry.h#L102)

~~~text
SmemBmEntry
├─ Initialize() / Join() / Uninitialize()
├─ DeriveRankRole()                 两种本地池容量均为零时上报 Proxy
└─ IsStandaloneProvider()          按 HYBM 部署模式与角色判断
~~~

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

## 3. Config Store 与 Group Manager

### `smem_group_manager_def.h`

定义 Join 要携带的数据。角色用于成员关系，entity 描述与 slice 描述用于后续导入。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/smem_group_manager_def.h#L32)

~~~text
RankFullInfo
├─ RankBaseInfo / baseInfo          entity 描述
├─ externalInfo                    slice 描述列表
└─ role                            Provider / Proxy / Unknown
~~~

### `smem_group_manager.h`

BM 面向 Store 的分组抽象。把单个 BM 对组的操作定义为接口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/smem_group_manager.h#L27)

~~~text
SmemGroupManager
├─ Join()                          提交 RankFullInfo
├─ Leave()                         退出组
└─ localRankInfo_                  保存本地 rank 描述
~~~

### `smem_message_packer.h`

声明 Store 消息结构和序列化入口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_message_packer.h#L52)

~~~text
SmemMessage
├─ PackJoin()
├─ UnpackAddToWhitelist()
└─ UnpackPromoteToActive()
SmemMessagePacker                  传输帧编解码
~~~

### `smem_message_packer.cpp`

把 rank、entity、slice、协议和角色编码为 Join 消息。解包允许旧消息缺省角色并使用 UNKNOWN。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L362)

~~~text
SmemMessage
├─ PackJoin() / UnpackJoin()
├─ UnpackAddToWhitelist()
└─ UnpackPromoteToActive()
~~~

### `smem_tcp_config_store.h`

声明 TCP Store 客户端，同时实现 BM 所使用的分组接口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store.h#L46)

~~~text
TcpConfigStore
├─ ConfigStoreManager              Store 能力
├─ SmemGroupManager                 分组接口
└─ Join() / HandleControlMessage()  发送和接收控制消息
~~~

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

### `smem_group_command_async_dispatcher.h`

声明异步命令队列与回调签名，覆盖白名单、连接、链路查询和增量 slice。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.h#L27)

~~~text
SmemGroupCommandAsyncDispatcher
├─ WhitelistCallback / ConnectionCallback
├─ LinkStateQueryCallback / AddSlicesCallback
└─ SendAckBatchFunc
~~~

### `smem_group_command_async_dispatcher.cpp`

执行 Store 下发的本地命令，汇总每个 rank 的回调结果并发 ACK。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_command_async_dispatcher.cpp#L100)

~~~text
SmemGroupCommandAsyncDispatcher
├─ EnqueueAddToWhitelist() / EnqueueEstablishConnection()
├─ ProcessDrainedJobs()             执行批次内命令
└─ SendAck()                        把回调结果回传服务端
~~~

### `smem_group_manager_client.h`

保存 BM 注册的本地事件回调，管理回调的存续期。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_client.h#L37)

~~~text
SmemGroupManagerClient
├─ AddToWhitelist() / RemoveFromWhitelist()
├─ EstablishConnection() / PromoteToActive()
└─ QueryLinkState() / DetachCallbacks()
~~~

### `smem_group_manager_client.cpp`

调用注册好的 BM 回调。PromoteToActive() 最终使 BM Join 的等待完成。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_client.cpp#L47)

~~~text
SmemGroupManagerClient
├─ AddToWhitelist() → onAddToWhitelist_()
├─ EstablishConnection() → onEstablishConnection_()
├─ PromoteToActive() → onPromoteToActive_()
└─ DetachCallbacks() → 等待正在执行的回调退出
~~~

### `smem_tcp_config_store_server.h`

声明 Store 服务端。它持有 Group Manager，负责 TCP 消息路由、状态保存和诊断输出。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.h#L91)

~~~text
AccStoreServer
├─ SendControlToRank()
└─ GetClusterStatusJson()
~~~

### `smem_tcp_config_store_server.cpp`

服务端收发 Join、建链回执等控制消息，转给 Group Manager 驱动状态机。集群状态 JSON 会输出角色并跳过被剪枝的连接对。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2068)

~~~text
AccStoreServer
├─ CONTROL_JOIN → Group Manager::CheckIn()
├─ SendControlToRank() → TCP 下发控制命令
└─ GetClusterStatusJson()          输出 rank、角色和链接状态
~~~

### `smem_group_manager_server.h`

定义 rank 状态、连接状态以及服务端维护的角色和 Provider 集合。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h#L64)

~~~text
SmemGroupManagerServer
├─ RankState                        CHECKED_IN / ACTIVE 等
├─ LinkState                        各方向连接状态
└─ rankRole_ / providerRanks_       角色表与 Provider 池拥有者
~~~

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

### `etcd_state_store.h`

声明启用 etcd 时使用的角色持久化与读取接口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/etcd_state_store.h#L41)

~~~text
EtcdStateStore
├─ PersistRankRoles()
└─ LoadRankRoles()
~~~

### `etcd_state_store.cpp`

在启用 etcd 状态持久化时保存角色。恢复时把角色还原到相同 rank 索引，使 Proxy–Proxy 剪枝在恢复后依然成立。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/smem/csrc/config_store/tcp_store/etcd_state_store.cpp#L240)

~~~text
EtcdStateStore
├─ PersistRankRoles()              保存角色与容量
├─ LoadRankRoles()                读取角色快照
└─ 恢复流程 → SmemGroupManagerServer::SetRankRoles()
~~~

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

### `hybm_entity_factory.h`

按 entity ID 获取或构造默认 entity。Provider 和 Proxy 都通过 MemEntityDefault 实现。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/entity/hybm_entity_factory.h#L32)

~~~text
GetOrCreateEngine()
└─ MemEntityDefault                默认实例类型
~~~

### `hybm_entity_default.h`

声明实体内的各侧资源和操作入口。通过 Provider 服务与 Proxy 传输管理器分别持有各自的链路资源。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/entity/hybm_entity_default.h#L129)

~~~text
MemEntityDefault
├─ providerServer_ / transportManager_
├─ dramSegment_ / hbmSegment_
└─ IsStandaloneRdmaOnly() / IsStandaloneTransportPath()
~~~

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

### `hybm_mem_common.h`

定义 HYBM_DRAM_PROVIDER 等段类型和 segment 参数。还提供按本地池容量推导角色的内部入口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/mm/hybm_mem_common.h#L34)

~~~text
内存段公共定义
├─ HYBM_DRAM_PROVIDER              Provider 池描述类型
├─ MemSegmentOptions               传给内存段的参数
└─ ResolveHostComboRole()          读取显式角色或由容量推导
~~~

### `hybm_mem_segment.h`

声明 segment 公共操作。entity 用同一组接口创建、预留、导入和映射不同种类的段。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/mm/hybm_mem_segment.h#L84)

~~~text
MemSegment
├─ Create() / SelectDramSegmentKind()
├─ ReserveMemorySpace() / AllocLocalMemory()
└─ Import() / Mmap()
~~~

### `hybm_mem_segment.cpp`

决定 DRAM segment 类型。独立部署的 DRAM 走 ConnBased，包括协议位里带 HOST_SHM 的配置。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/mm/hybm_mem_segment.cpp#L155)

~~~text
MemSegment
├─ Create()
└─ SelectDramSegmentKind()
   └─ STANDALONE → DramSegmentKind::ConnBased
~~~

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

### `hybm_conn_based_segment.cpp`

预留 GVA 窗口、分配及导出 Provider 本地 slice。Proxy 保留地址窗口并导入 Provider 池条目；同机能否建立本地映射由后续的池导入路径判断。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L121)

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

### `hybm_host_shm_util.h`

声明共享池需要的底层工具。Provider 建大页匿名池时通过这里取得 fd。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/common/hybm_host_shm_util.h#L28)

~~~text
共享池工具接口
└─ CreateHugeMemfd()
~~~

### `hybm_host_shm_util.cpp`

实现匿名大页 fd 创建与容量设置。池映射由上层 Provider 完成。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/common/hybm_host_shm_util.cpp#L105)

~~~text
CreateHugeMemfd()
├─ MemfdCreate()                   请求 MFD_HUGETLB
└─ ftruncate()                     设置池容量
~~~

### `hybm_networks_common.h`

定义用于匹配同机 Provider 池的节点身份，包含路由选出的本机 IP 与 Store IP。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/common/hybm_networks_common.h#L24)

~~~text
NodeIdentity
├─ localIp / metaIp
├─ operator==()
└─ IsIdentityValid() / IdentityHash()
~~~

### `hybm_networks_common.cpp`

实现节点身份比较及哈希。两侧节点身份都匹配时，结合协议才能决定是否走同机映射。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/common/hybm_networks_common.cpp#L76)

~~~text
NodeIdentity
└─ operator==() / operator!=()
IsIdentityValid() / IdentityHash()
~~~

### `hybm_va_manager.h`

定义 GVA、Host VA、Device VA 的记录与所有权。Proxy 映射 Provider 池时，条目标记为 Imported。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/mm/hybm_va_manager.h#L183)

~~~text
HybmVaManager
├─ AllocReserveGva()
└─ AddVaInfo()
   └─ AddressOwnership            Local / Imported
~~~

### `hybm_va_manager.cpp`

负责窗口预留、地址登记和拷贝方向推导。同机池的地址转换在此关联 Provider GVA 和 Proxy 进程 Host VA。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/mm/hybm_va_manager.cpp#L166)

~~~text
HybmVaManager
├─ AllocReserveGva()               保留全局与本地窗口
├─ AddVaInfo()                     登记映射和所有权
└─ InferCopyDirection()            从地址归属推导拷贝方向
~~~

## 5. 公共传输层

### `provider_service.h`

定义三种 Provider 服务共有的生命周期。Provider 的控制 URL 通过这层暴露给 entity。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/common/provider_service.h#L14)

~~~text
ProviderService
├─ Init() / RegisterMemory() / Start()
├─ GetControlUrl() / ExportMemoryKey()
└─ RemoveRanks() / Stop() / CleanupComplete()
~~~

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

### `hybm_transport_manager.h`

声明组合传输和各协议实现共同遵守的接口。Proxy 以统一方式提交注册、建链、读写和同步。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/hybm_transport_manager.h#L40)

~~~text
TransportManager
├─ Create() / OpenDevice()
├─ Prepare() / ConnectRank()
└─ ReadRemoteBatchAsync() / WriteRemoteBatchAsync() / Synchronize()
~~~

### `hybm_transport_manager.cpp`

实现传输工厂和公共默认操作。entity 在 Proxy 分支请求组合传输，由工厂创建。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/hybm_transport_manager.cpp#L25)

~~~text
TransportManager::Create()
└─ TT_COMPOSE → ComposeTransportManager
TransportManager::TransferRemoteBatchAsync()
└─ 通用批量传输接口
~~~

### `compose_transport_manager.h`

声明组合传输和按协议、rank 查询底层 transport 的接口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L34)

~~~text
ComposeTransportManager
├─ OpenDevice() / Prepare() / ConnectRank()
└─ GetConnectedProtocols() / TransferRemoteBatchAsync()
~~~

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

### `provider_control_io.h`

声明 Device RDMA 和 Device URMA 共用的协议 Socket 原语。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/common/provider_control_io.h#L18)

~~~text
provider_control
├─ SendAll() / RecvAll()
├─ CreateListenSocket() / ConnectToHost()
└─ ParseUrl() / SocketAlive()
~~~

### `provider_control_io.cpp`

实现带截止时间的 TCP 控制通道读写、监听和连接。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/common/provider_control_io.cpp#L91)

~~~text
provider_control
├─ SendAll() / RecvAll() → Wait()
├─ CreateListenSocket() → ListenOnPort()
└─ ConnectToHost() / ParseUrl()
~~~

### `provider_device_context.h`

管理设备上下文。URMA 切换 ACL context 并刷新 HCCL 当前设备；RDMA 把设备和完成通知状态放在可共享的上下文里。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/common/provider_device_context.h#L28)

~~~text
UrmaProviderContext
└─ SetCurrentContext() → 刷新 HCCL 当前设备
RdmaProviderDeviceContext
├─ Open() / OpenStream()
└─ completions / CloseCompletionResources()
~~~

## 6. Device RDMA

### `rdma_provider_control_server.h`

声明 Device RDMA Provider 服务及连接状态，提供池注册和会话清理入口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.h#L33)

~~~text
RdmaProviderControlServer
├─ Init() / RegisterMemory() / Start()
├─ HandleClient()
└─ RemoveRanks() / Stop()
~~~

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

### `rdma_provider_link.h`

声明 Device RDMA Provider 与 Proxy 的握手消息。MR 消息交付远端池地址、大小、访问 key，以及完成路径所需的信息。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_link.h#L34)

~~~text
Device RDMA 控制协议
├─ RdmaProviderLinkHello / RdmaProviderLinkHelloAck
├─ RdmaProviderLinkQpInfo
├─ RdmaProviderLinkMrInfo
└─ RdmaProviderLinkDone
~~~

### `rdma_provider_device.h`

声明双方复用的 RDMA 设备级封装。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.h#L32)

~~~text
RdmaProviderDevice
├─ RegisterMr() / RegisterMemory()
├─ CreateQp() / CreateAiQp() / ModifyQp()
└─ SubmitTransfer() / WaitTransfer() / DestroyQp()
~~~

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

### `rdma_provider_completion.h`

声明远端 signal 及本地完成等待对象，组织 stream、notify 等完成资源。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_completion.h#L26)

~~~text
RdmaProviderSignal
└─ Init() / Close()
RdmaProviderCompletion
├─ Init() / Close()
└─ SubmitFenceRead() / WaitFenceNotify()
~~~

### `rdma_provider_completion.cpp`

实现 signal 注册、fence read、doorbell 和完成等待，按提交路径选用对应的通知资源。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_completion.cpp#L210)

~~~text
RdmaProviderSignal::Init() / Close()
RdmaProviderCompletion
├─ SubmitFenceRead() / WaitFenceNotify()
├─ SubmitNativeDoorbell() / WaitNativeNotify()
└─ Close()
~~~

### `rdma_proxy_transport_manager.h`

声明 Proxy 直连管理器及每个 Provider 的连接信息，包括本地 MR 记录与批量 I/O 入口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.h#L36)

~~~text
RdmaProxyTransportManager
├─ Prepare() / ConnectRank()
├─ RegisterMemoryRegion()
├─ ReadRemoteBatchAsync() / WriteRemoteBatchAsync()
└─ Synchronize() / RemoveRanks()
~~~

### `rdma_proxy_transport_manager.cpp`

从 Provider 控制 URL 发起连接并交换 QP、MR。读写时以池内偏移换算远端地址，使用本地 buffer 的注册信息提交；AICPU 初始化成功时可走 AI QP。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L390)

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

## 7. Device URMA

### `urma_provider_control_server.h`

声明 Provider 服务、peer 会话、握手和同步池间拷贝入口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h#L33)

~~~text
UrmaProviderControlServer
├─ Init() / RegisterMemory() / Start()
├─ HandleClient() / RemoveRanks()
└─ DataCopy() / BatchDataCopy()
~~~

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

### `urma_provider_protocol.h`

声明消息类型、消息结构和收发接口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.h#L18)

~~~text
UrmaProviderMessageType
├─ HELLO → OFFER → READY → ACK
└─ DRAIN → QUIESCED
UrmaProviderMessage
└─ SendUrmaProviderMessage() / ReceiveUrmaProviderMessage()
~~~

### `urma_provider_protocol.cpp`

实现控制消息编解码。OFFER 附带池描述、设备通道端口、传输私有信息与 memory key。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp#L51)

~~~text
SendUrmaProviderMessage()
└─ → provider_control::SendAll()
ReceiveUrmaProviderMessage()
└─ → provider_control::RecvAll()   检查格式并还原描述
~~~

### `urma_provider_device.h`

声明 Provider 的单设备包装及其底层 URMA transport。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h#L18)

~~~text
UrmaProviderDevice
├─ RegisterMemory()
└─ DeviceUrmaTransportManager
~~~

### `urma_provider_device.cpp`

打开对应设备上下文，通过该设备的 transport 注册同一 Host DRAM 池。Provider 可由多个此类对象服务不同设备。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp#L57)

~~~text
UrmaProviderDevice
└─ RegisterMemory() → DeviceUrmaTransportManager 的内存注册
设备上下文 → UrmaProviderContext
~~~

### `urma_proxy_transport_manager.h`

声明 Proxy 端的直连会话、握手和数据面转发接口。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.h#L21)

~~~text
UrmaProxyTransportManager
├─ Prepare() / ConnectRank()
├─ RunHandshake() / AcceptProviderOffer()
└─ TransferRemoteBatchAsync() / RemoveRanks()
~~~

### `urma_proxy_transport_manager.cpp`

Proxy 发起 HELLO，用 OFFER 中的 key 和设备通道信息准备传输；READY/ACK 完成才标记链路可用，数据提交交给设备 transport。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L200)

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

### `device_urma_transport_manager.h`

声明共享的设备 URMA transport。Provider 注册内存和 Proxy 提交读写最终都会使用它。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L74)

~~~text
DeviceUrmaTransportManager
├─ RegisterMemoryRegion() / RegisterMappedHostMemory()
├─ ReadRemoteBatchAsync() / WriteRemoteBatchAsync()
└─ TransferRemoteBatchAsync() / Synchronize()
~~~

### `device_urma_transport_manager.cpp`

执行设备端内存注册、批量描述转换、提交和完成同步。这是远端 D2rH/rH2D 的数据路径。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2977)

~~~text
DeviceUrmaTransportManager
├─ RegisterMemoryRegion() / RegisterMappedHostMemory()
├─ TransferRemoteBatchAsync()
├─ ReadRemoteBatchAsync() / WriteRemoteBatchAsync()
└─ Synchronize() / SynchronizeRanks()
~~~

## 8. Host RDMA

### `host_rdma_provider_service.h`

声明 Host RDMA Provider 服务，持有独立部署 HCOM transport、服务端点和池 key。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.h#L19)

~~~text
HostRdmaProviderService
├─ Init() / RegisterMemory() / Start()
└─ GetControlUrl() / ExportMemoryKey() / Stop()
~~~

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

### `standalone_host_rdma_transport_manager.h`

声明继承自 HcomTransportManager 的独立部署实现，提供显式连接、通道状态与拷贝保护。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/host/standalone_host_rdma_transport_manager.h#L19)

~~~text
StandaloneHostRdmaTransportManager : HcomTransportManager
├─ Prepare() / ConnectRank()
├─ LockForCopy()
└─ RemoveRanks() / CloseDevice()
~~~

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

### `host_hcom_transport_manager.h`

声明 HCOM 基础 transport。独立部署沿用底层 MR、通道和读写实现。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.h#L62)

~~~text
HcomTransportManager
├─ OpenService() / RegisterMemoryRegion()
├─ ConnectHcomChannel()
└─ ReadRemoteBatchAsync() / WriteRemoteBatchAsync()
~~~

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

## 9. 一笔业务拷贝如何分流

### `hybm_data_op_entry.cpp`

接收 HYBM 拷贝请求，做参数检查和方向推导，再转交 entity。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/hybm_data_op_entry.cpp#L230)

~~~text
hybm_data_copy() → MemEntityDefault::CopyData()
hybm_data_batch_copy() → MemEntityDefault::BatchCopyData()
~~~

### `hybm_copy_group_classifier.h`

声明地址窗口解析器和批量划分的输入输出。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/entity/hybm_copy_group_classifier.h#L30)

~~~text
GvaWindowResolver / CopyGroupClassifyContext
└─ BuildCopyGroupMaps()
~~~

### `hybm_copy_group_classifier.cpp`

根据源、目的地址的 rank 窗口和归属对 batch 拆组。已映射的本机 Provider 池在 Proxy 侧进入本地分组。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L45)

~~~text
BuildCopyGroupMaps()
├─ ClassifyCopyAddress() → GvaWindowResolver::Resolve()
├─ localGroupMap                   两端都可本地访问
└─ remoteGroupMap                  需要跨 rank 传输
~~~

### `hybm_compose_data_op.h`

声明组合数据算子，持有配置开启的各协议 operator。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/data_operation/host/hybm_compose_data_op.h#L27)

~~~text
HostComposeDataOp
├─ DataCopy() / BatchDataCopy()
└─ BatchDataCopyByGroup()
~~~

### `hybm_compose_data_op.cpp`

为每个分组选算子。已映射的同机池走本地分支；A5 URMA 符合条件可试已注册共享池的本地路径；远端按协议交给对应算子。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L267)

~~~text
HostComposeDataOp
├─ DataCopy() / BatchDataCopy()
└─ BatchDataCopyByGroup()
   ├─ → TryLocalUrmaBatch()        已注册同机共享池条件满足时
   └─ → 协议 DataOperator::BatchDataCopy()
~~~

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

### `hybm_data_op_device_urma.cpp`

处理 URMA 本地及远端 batch、地址转换、已注册和未注册 buffer 路径。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L887)

~~~text
DataOpDeviceURMA
├─ TransformVa()
└─ BatchDataCopy()
   ├─ BatchDataCopyDefault()
   └─ BatchDataCopyMultiRank() → URMA transport
~~~

### `hybm_data_op_host_rdma.h`

声明 Host RDMA 算子、换入换出缓冲区以及批量操作。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.h#L28)

~~~text
HostDataOpRDMA
├─ DataCopy() / BatchDataCopy()
└─ standaloneTransport_            拷贝期间使用的独立部署通道保护
~~~

### `hybm_data_op_host_rdma.cpp`

组织 Host RDMA 读写。独立部署中，已注册 HBM 的写入可直传，批量读可通过 Host swap buffer 回到 HBM。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L383)

~~~text
HostDataOpRDMA
├─ Initialize()                    准备 swap buffer
├─ DataCopy()                      在独立通道的拷贝保护下提交
└─ BatchDataCopy()
   └─ CopyTransformedBatch()       根据方向与注册状态选择路径
~~~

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

### `smem_bm_entry_test.cpp`

核对 Group Manager 角色推导读取的是实际配置的本地池容量。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/smem/smem_bm_entry_test.cpp#L950)

~~~text
SmemBmEntryTest
└─ DeriveRankRole_FromLocalMemory
~~~

### `test_group_manager.cpp`

验证 Proxy–Proxy 被剪枝、Proxy 仍能进入 Active，以及恢复后剪枝保留。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/smem/store/test_group_manager.cpp#L747)

~~~text
GmGroupManagerTest
├─ ProxyProxyPair_NoLinkEstablished
├─ ProxyPromotesToActive_WithoutProxyProxyLink
└─ RestoreProxyPair_ForcesIdleAndStaysIdle
~~~

### `test_etcd_state_store.cpp`

覆盖 etcd 角色快照的持久化和恢复。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/smem/store/test_etcd_state_store.cpp#L222)

~~~text
EtcdStateStoreTest
├─ PersistRankRolesRoundTripSharesSingleKey
└─ RecoverRestoresRolesAndLinksAtMatchingCapacity
~~~

### `hybm_conn_based_segment_test.cpp`

验证池导入与地址映射生命周期、大页 memfd、A5 URMA 本地池注册条件。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L205)

~~~text
HybmConnBasedSegmentTest
├─ RemoteProviderVaRegistrationFollowsImportLifetime
├─ ProviderMemfdPoolExportsProcHandleAndReleasesHugePages
└─ LocalProviderRegistrationIsLimitedToA5Urma
~~~

### `provider_rdma_path_test.cpp`

验证 Device RDMA 握手、同一 rank 重入、批量提交等待与失败链路隔离。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp#L217)

~~~text
ProviderRdmaPathTest
├─ HandshakeUsesProxyGvaAndReconnectsSameRankTwice
├─ AsyncAndBatchTransfersWaitOncePerSubmissionGroup
└─ TransferFailureInvalidatesOnlyFailedLink
~~~

### `rdma_provider_completion_test.cpp`

验证每 QP 的完成资源、信号等待和清理顺序。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L307)

~~~text
ProviderRdmaCompletionTest
├─ EachQpUsesItsOwnNotifyAndStreamWithoutPollingCq
└─ OwnedNativeStreamOrdersDoorbellsBeforeNotifyWithoutRuntimeWait
~~~

### `provider_urma_path_test.cpp`

验证 Device URMA 的 TCP 控制端口和设备通道端口独立，以及重入和失败清理。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L244)

~~~text
ProviderUrmaPathTest
├─ RealControlHandshakeKeepsDeviceChannelPortIndependentOfTcpPort
├─ SameRankRejoinsTwiceWithoutDrainingSurvivingRank
└─ FailedPrepareCleansUpAndAllowsFreshHandshake
~~~

### `host_hcom_transport_manager_test.cpp`

验证 Host RDMA 的连接方向、pool MR 和 Provider 服务的 key 生命周期。 [源码](https://gitcode.com/Ascend/memfabric_hybrid/blob/49c2360e2e5ed107b5d9673aad838a2c29a37da7/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L1835)

~~~text
StandaloneHostRdmaTransportManagerTest
├─ LowerRankProxyUsesNativeHcomConnectWithPoolMr
├─ ProviderReportsNativeHcomChannelAndDoesNotDial
└─ ProviderExportsOnePoolKeyUntilTeardown
~~~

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
