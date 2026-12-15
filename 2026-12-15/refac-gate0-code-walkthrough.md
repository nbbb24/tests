# BM 独立部署复用融合传输 | refac 代码串讲

2026-12-15 · [设计文档](./standalone-provider-config-store-design.md) · [本次单提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/49b457648f96bb6ea63c08e43ec892a262871680) · [草稿 PR !1949](https://gitcode.com/Ascend/memfabric_hybrid/merge_requests/1949) · [Issue #868](https://gitcode.com/Ascend/memfabric_hybrid/issues/868)

代码基线为 `Ascend/memfabric_hybrid master@912a0d902`。原有四次提交与本轮切换已压缩成 `49b457648`。本文沿用旧报告的文件地址，覆盖本次完整改动范围。之前的 Gate 0 指同卡跨进程建链等硬件验收项，仍需在合入前执行。

## 1. 从一次远端读看入口变化

假设一个零容量 Proxy 从 Provider 的 DRAM 池读数据。原先它在入组后还要向 Provider 专有端口发起控制请求。现在实体和切片信息随 Config Store 的 JOIN / ADD 到达对端。双方按同一规则确认卡对，底层传输直接建链。Config Store 不转发业务数据。

~~~mermaid
sequenceDiagram
    participant A as 本端 BM
    participant G as Config Store 与 GM
    participant B as 对端 BM
    A->>G: JOIN 上报实体信息与本地切片
    B->>G: JOIN 上报实体信息与本地切片
    G->>A: ADD 对端信息
    G->>B: ADD 本端信息
    A->>A: Import 与 Prepare，确定卡对和远端 MR
    B->>B: Import 与 Prepare，确定卡对和远端 MR
    A-->>G: ADD_ACK
    B-->>G: ADD_ACK
    G->>A: ESTABLISH
    G->>B: ESTABLISH
    A->>B: 共享 Transport 建链，数据直接读写
    A->>G: LEAVE
    G->>B: REMOVE
    B-->>G: REMOVE_ACK
    G-->>A: 回执收齐或达到等待上限后回复
~~~

### 打开与注册

1. [MemEntityDefault::InitTransManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/49b457648f96bb6ea63c08e43ec892a262871680/src/hybm/csrc/entity/hybm_entity_default.cpp) 创建 ComposeTransportManager。独立部署的设备列表来自 Proxy 指定设备或 Provider 可见的全部设备。Provider 和 Proxy 都会进入 InitDataOperator。
2. [ComposeTransportManager::OpenTransport](https://gitcode.com/nbbb24/memfabric_hybrid/blob/49b457648f96bb6ea63c08e43ec892a262871680/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp) 调用共享的 OpenSingleDevice。融合路径直接持有单卡管理器，独立路径用多卡适配器处理选卡、按卡注册和路由。
3. [MultiDeviceTransportManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/49b457648f96bb6ea63c08e43ec892a262871680/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp) 保存每张卡的物理编号、逻辑编号、设备上下文和管理器。对同一池的 HVA，按卡保存映射所有权并将各卡 DVA 传给对应管理器。单卡已有调用方映射时复用它。Host RoCE 使用 HVA。
4. [HostShmPool](https://gitcode.com/nbbb24/memfabric_hybrid/blob/49b457648f96bb6ea63c08e43ec892a262871680/src/hybm/csrc/common/hybm_host_shm_util.cpp) 复用大页 memfd、具名文件路径、映射和对端打开逻辑。[HybmConnBasedSegment](https://gitcode.com/nbbb24/memfabric_hybrid/blob/49b457648f96bb6ea63c08e43ec892a262871680/src/hybm/csrc/mm/hybm_conn_based_segment.cpp) 保留池所有权、同机映射、inode 重启校验与远端窗口分类。池跟随 AllocLocalMemory 注册，切片导出时使用业务 GVA。

### 交换与建立连接

[SmemBmEntry](https://gitcode.com/nbbb24/memfabric_hybrid/blob/49b457648f96bb6ea63c08e43ec892a262871680/src/smem/csrc/smem_bm/smem_bm_entry.cpp) 在 JOIN 中携带实体描述、切片、角色和部署协议。零容量 rank 可没有切片，仍然需要交换设备端点和完成通知。[SmemGroupManagerServer](https://gitcode.com/nbbb24/memfabric_hybrid/blob/49b457648f96bb6ea63c08e43ec892a262871680/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp) 跳过两个 Proxy 之间的连接。在 ADD 回调里先导入实体，再导入切片。ESTABLISH 阶段执行映射和 ConnectRank。

单卡保留原来的 NIC 与 key 布局。多卡描述封装在现有变长 key 中，设备按物理编号排序。每份切片的各卡 key 依次按长度写入。DecodeCards 检查描述长度、卡序和切片边界。SelectMatchedCards 先过滤不兼容的 URMA 端点，再选卡。

| 输入示例 | 两端各自得出的结果 |
| --- | --- |
| rank 4 只有卡 3，rank 1 有卡 1、3 | 双方选卡 3 |
| rank 1 有卡 1、3、5，rank 4 有卡 3、5 | 共同卡为 3、5。两端 rank 之和为 5，除以 2 余 1，因此选卡 5 |
| rank 1 有卡 2、4，rank 4 有卡 1、3，全部兼容 | 没有共同编号。低 rank 取首个可用卡 2，高 rank 按低 rank 取模选卡 3 |

### 数据路径

- [Device RDMA](https://gitcode.com/nbbb24/memfabric_hybrid/blob/49b457648f96bb6ea63c08e43ec892a262871680/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp) 复用 native、AICPU 和可选 HCOMM 路径。[JoinableRanksQpManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/49b457648f96bb6ea63c08e43ec892a262871680/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp) 管理动态 QP。BM 建链标签使用排序后的两端 rank 和低 rank 一侧的实际监听端口，区分同 IP 上的连接。按卡管理设备资源、流和通知。
- [Device URMA](https://gitcode.com/nbbb24/memfabric_hybrid/blob/49b457648f96bb6ea63c08e43ec892a262871680/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp) 由两端 rank 决定通道角色。保留独立部署的未完成传输跟踪和排空检查。批量请求按卡拆组，调用相同的单卡提交与同步接口。
- [Host RDMA](https://gitcode.com/nbbb24/memfabric_hybrid/blob/49b457648f96bb6ea63c08e43ec892a262871680/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp) 由 HcomTransportManager 处理独立部署的只监听、显式连接、断链回调和拷贝保护，融合部署保留原来的后台重连。
- [HostComposeDataOp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/49b457648f96bb6ea63c08e43ec892a262871680/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp) 选择实际拷贝算子。Provider 的设备间迁移允许同步 Device RDMA / URMA G2G，仍拒绝外部流、异步和普通客户端读写。Proxy 访问同机池时仍可命中 SHM，纯设备 RDMA 配置保留网络路径。

### 退组和故障

[AccStoreServer::HandleControlLeave](https://gitcode.com/nbbb24/memfabric_hybrid/blob/49b457648f96bb6ea63c08e43ec892a262871680/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp) 将正常退组的回复交给 GM。GM 记录待回复 peer，按实际批次请求号核对成功的 REMOVE_ACK。驱动线程在回执收齐或达到 5 秒上限后回复，接收线程可以继续处理回执。超时只说明不再等待，不能证明对端已完成排空。融合部署不等待这组回执。

开卡阶段会跳过不可用设备，运行中会查询已有链路。**运行中自动刷新健康卡集合、重新发布各卡密钥并重建受影响路由，仍未完成**。当前设备集合变化要重新打开设备并入组。旧版本依赖私有控制协议，部署或回滚要按组进行。

## 2. 删除了哪些实现

详细文件名和原职责见[设计文档第 3 节](./standalone-provider-config-store-design.md)。本次删除 26 个源码文件和 3 个专属 UT 文件。

| 原文件族 | 原职责 | 现在的落点 |
| --- | --- | --- |
| rdma / urma proxy transport、provider control server、control io、urma provider protocol | 独立端口、请求应答、链路表 | Config Store 的成员交换与共享传输管理器 |
| provider device、device context、rdma provider link 和 completion | 设备切换、QP、MR 和完成等待 | 多卡适配器管理资源归属，实际读写和完成由单卡管理器负责 |
| provider service、host rdma provider service、standalone host rdma transport | Host 监听、拨号与资源回收 | HcomTransportManager |
| hybm_conn_based_provider.cpp | 建池、本地映射与地址分类 | HostShmPool 与 HybmConnBasedSegment |
| provider_rdma_path_test、provider_urma_path_test、rdma_provider_completion_test | 旧协议和私有设备实现测试 | 删掉失效协议用例，在现有传输、GM 和 BM 测试中覆盖共享路径 |

## 3. 验证证据与合入前检查

- 在 Windows 上运行了改动文件的 `pre-commit run --files ...`，以及 `git diff --check upstream/master...HEAD`，均通过。
- 使用 Zig 0.13 自带 Clang，以 C++17、`ASCEND_NPU`、`x86_64-linux-gnu` 为目标，编译了 23 个改动的生产源码文件和本地 URMA 拷贝引擎，生成目标文件。使用临时 libc++ 兼容头，未链接整库。
- 14 个改动的 UT 源文件通过语法检查。Clang 不接受部分 mockcpp 的 GCC 成员函数指针转换，检查临时副本时将这些转换替换成同类型空函数指针，仓库测试保留真实 mock。此检查无法验证 mock 行为。
- 将选卡函数提取到独立 C++ 程序，用非空的 5 卡子集、0 到 6 的不同 rank 对和两种兼容关系共验证 80,724 组组合，双端选卡对称、同平面优先和兼容条件检查通过。兼容关系为模拟输入。
- 尝试通过 WSL 运行 `bash script/run_ut.sh --fast ComposeTransportManagerTest`，当前 Windows 环境未安装 WSL Linux 发行版，测试程序未启动。仓库 UT、完整构建、硬件 ST、性能对照均未完成。

建议先跑 ComposeTransportManagerTest、GroupManagerTest、SmemBmProviderCopyTest、HybmConnBasedSegmentTest 和三类协议管理器测试，再运行完整 UT。硬件验收应分别记录以下结果。

| 方向 | 验收要点 |
| --- | --- |
| A2 | 同卡跨进程、同 IP 不同 rank、零容量客户端、双多卡供池端双向 Push / Pull，逐字节核对数据 |
| A5 | 同机 SHM、跨机 URMA、单次和批量 G2G、传输中退组及重新入组 |
| Host RDMA | 正常连接、断链回调早于连接返回、重连、注销失败的内存生命周期 |
| 融合部署 | 单卡、动态入组与原有多层协议选择，核对延迟、带宽和完成语义 |
