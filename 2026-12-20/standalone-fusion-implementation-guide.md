# BM 独立部署实现指南 · 让 Provider 和 Proxy 复用融合 rank

**当前代码导读**　[下载 PR1949.html](https://github.com/nbbb24/tests/raw/refs/heads/main/2026-12-20/PR1949.html)，用浏览器打开后选择「44 个阅读点」，即可左右对照 `master 86e4ccd5` 和 `refac c27a073a` 的源码。按顺序读代码可从[系列讲义](./standalone-fusion-lectures.md)开始。

> **Provider 就是一个支持多卡、提供共享内存池的融合 rank。**
>
> **Proxy 就是一个本地容量为零、可以导入其他 rank 内存的融合 rank。**

**Join 时把资源和可达性准备好，Copy 时按地址和已建链的协议执行。** 如果一笔拷贝已经知道源、目的和可用路径，就不该再靠角色猜一次该怎么拷。

本文对照 [12 月 15 日原设计](https://github.com/nbbb24/tests/blob/main/2026-12-15/standalone-provider-config-store-design.md) 和 [PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949/diffs) 的 [`c27a073a` 快照](https://gitcode.com/nbbb24/memfabric_hybrid/tree/c27a073aba62ace9dae209524b3b4f52b2ee469a)。范围是 BM 独立部署的 DRAM 池与网络传输。多卡指 Device RDMA / URMA 的可选能力，单卡 Provider 同样成立。Host RDMA 使用一个主机端点。

**从哪里看多卡开关**　[InitTransManager](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1656-L1663) 中的 `isProvider` 参与设置 Host RDMA 的 `listenOnly` 和设备传输的 `allVisibleDevices`。这次改名只涉及该函数。见[第二讲的双端推导](./standalone-fusion-lectures.md#is-provider)和[第三讲的建池流程](./standalone-fusion-lectures.md#lesson-3)。

**初始化时就要确定的一件事**　A5 独立部署的 Proxy 启用 Device URMA 时，要为同机池保留设备建链。创建 Entity 时，内存段还没有预留地址，段角色仍为 DEFAULT。[InitDataOperator](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1686-L1689) 从已经就绪的配置判断角色，建链和批量拷贝沿用这个开关。见[第二讲的时序与回归测试](./standalone-fusion-lectures.md#a5-fix)和离线阅读点 44。

## 1. Join 只需解释三件事

| 问题 | Provider | Proxy |
| --- | --- | --- |
| 谁提供内存？ | 持有一份 DRAM 池，导出池切片和共享映射所需信息 | 不分配池，不导出本地切片，仍要发布自己的实体和端点 |
| 哪张卡通信？ | 同一份池在可用卡上分别注册，导出各卡端点及对应的内存访问 Key | 使用自己的单卡端点，和 Provider 按同一规则算出卡对 |
| 哪些地址可以本地访问？ | 自己的池可本地访问。迁移时还要导入对端 Provider 的实体和切片 | 同机且路径允许时映射共享池。跨机或同机纯 RDMA 时使用远端窗口和网络路径 |

**实体描述怎样和这个 rank 通信，切片描述它提供了哪块内存。** 因此参加建链的双方都要导入对端实体。Provider 能收到 Proxy 的端点，但没有 Proxy 池可导入。多张卡共享一个 rank、一份池，不按卡复制切片或增加成员。

1. **Join 前**，创建实体、打开传输设备，按本地容量分配和注册内存，准备实体与切片描述。[BM 初始化和导出](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L142-L213) 已经负责这些工作。
2. **JOIN → ADD**，复用 Config Store。沿用 [Proxy 之间不建链的规则](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L428-L459)。[ADD 回调](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L872-L896) 先导入实体，再导入实际存在的切片。卡表和 Key 由 Transport 解读。
3. **准备与建链**，Device 两端在准备阶段用[同一选卡规则](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L381-L464) 确定卡对。准备成功后记录对端 rank 对应的本地卡。[ESTABLISH](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L990-L1031) 复用映射和连接入口。Host RDMA 保留 Provider 监听、Proxy 主动连接的策略。

**建链完成后，稳态读写应直接使用现有路由，无需访问 Config Store。**多卡层按已建路由切换上下文，复用单卡读写与同步。不要在 Entity、DataOperator 各保存一份卡表，也不要让一次传输失败触发换卡重放。

## 2. Copy 共用一条主流程

`Copy / BatchCopy → 解析地址和可达性 → HostComposeDataOp → 本地拷贝或已有网络连接`

**内存归谁，和当前进程能否直接访问，是两个问题。** 假设 Proxy 的 rank 是 1，同机 Provider 是 0，跨机 Provider 是 2。Proxy 从自己的设备缓冲区依次写入池 0、池 2、池 0。若池 0 已映射且允许 SHM，原索引 `[0, 2]` 进入本地组，`[1]` 进入远端组。

| 目标 | 内存归属 | 这笔操作怎么走 |
| --- | --- | --- |
| 已映射且允许 SHM 的池 0 有效切片 | rank 0 | Proxy 可在本机直接访问，按本地路径分组。拷贝分组可使用 Proxy 的 rank 1，池的归属不变 |
| 池 2 的有效切片 | rank 2 | 进入对端 rank 2 的网络组，使用已建立的连接 |
| 改为同机纯 RDMA 后的池 0 | rank 0 | 仍走网络。同机不能单独作为走 SHM 的条件 |
| 窗口内、有效切片外的地址 | 仅凭窗口无法确认有效映射 | 禁止当成本地 SHM，保留原有边界检查和错误处理 |

单笔和批量应遵守同一套地址判定规则。批量还要保留原索引和组内顺序，每项只执行一次。**可以保留两种查找方式。** 融合沿用原来的窗口查找，Proxy 可在一次共享锁内批量检查映射范围。融合路径无需为 Proxy 增加临时数组和映射检查。

Provider 之间的 KV 迁移也走同一个 DataOperator。当前 [BM 入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L484-L504) 对 Device RDMA / URMA 放行同步的全局主机内存到全局主机内存拷贝（G2G）。共用执行路径不扩大允许的方向、异步能力或 Host RDMA 迁移范围。

## 3. 和 12 月 15 日相比，哪里有出入？

**核心目标一致。** 原设计的三项差异都保留。复用的重点是建链和拷贝主流程。资源准备和地址查找可以按实际需求采用不同实现。

| 原设计 | 当前实现与建议 |
| --- | --- |
| §2.1 复用组管理，扩展多卡描述 | 共用 JOIN、ADD、ESTABLISH、REMOVE。原稿设想在实体尾部追加卡表，PR 通过[传输私有数据和 Key](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L308-L349)携带多卡信息，并给 JOIN 标记独立部署。保留现有编码，不为贴合草图再次改格式 |
| §2.2 薄适配器复用单卡传输 | 适配器负责选卡、逐卡映射和注册、失败回滚。单卡 Provider 也可沿用适配器。只要读写、批量提交和同步仍由单卡实现承担，就无需追求原估算的 150～200 行 |
| §2.3 拷贝全部进入 DataOperator | Provider 的专属迁移旁路已删除。[本机 URMA 批量执行](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L295-L310) 仍回调内存段，[Host RDMA](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L36-L43) 仍依赖具体传输类。保留原稿的分层目标，先证明替换后不会重复提交或提前解注册 |
| §2.4 统一共享池和地址分类 | 建池工具和窗口查找已部分共用。[批量入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1150-L1215) 仍按映射需求分开查找。继续共用判断规则，允许保留必要的映射检查和资源生命周期差异 |
| §2.1、§5 掉卡重选与退组排空 | 启动时筛选可用卡不能证明运行中自动换卡。[GM 退组等待](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L366-L407) 在独立部署正常退组时有条件地等待 REMOVE ACK，期限为 5 秒。超时不代表设备已排空。两项仍按原设计单列验证 |

## 4. 下一步做什么，何时停手

**先补 A2 同卡跨进程建链和双向读写的实机证据，暂停扩大重构范围。** 原设计要求先完成 Gate 0 真机验证再删除旧实现。PR 已删除原清单中的 26 个专属源文件，现有记录还不足以确认该门槛已通过。不要根据文件数或分支数决定是否继续改。

| 触发条件 | 最小动作 | 停手条件 |
| --- | --- | --- |
| 单笔和批量已共用地址分类，后续若发现结果不一致 | 先用上面的混合批次复现，再定位归属、映射或分组差异 | rank、路径、索引、提交次数和错误码符合各自约定。没有差异就保留现状 |
| 准备迁移 A5 本机 URMA 拷贝 | 先分别证明加速实际命中和未接管回退，再把执行移到 HOST_SHM DataOp，MM 保证映射有效 | 只有未接管才回退。接管后成功或失败都结束该组，完成前不得撤销映射 |
| 准备继续精简多卡或 HCOM | 先验证 A2 同卡跨进程建链、多卡地址与释放，或 HCOM 整批保护、断链和退组 | 只有能删除重复工作且不改变同步、失败清理和重连行为时才改对应模块 |

本轮不新增握手协议、公共 API、环境变量或通用框架。保持原设计按组升级、回滚的约束。动态换卡、混合版本互通和性能结论需各自有实机证据。

**评审时问自己，如果融合 rank 也具备这项资源或访问能力，这段代码还需要知道它叫 Provider 还是 Proxy 吗？** 如果不需要，优先复用现有路径。如果确实需要，说明省略判断会导致哪一笔操作出错，把判断留在拥有该信息的那一层。

---

**验证范围**　`c27a073a` 只修改了变量名称，本次未重跑单测。以下结果对应 `c337150b`。测试使用 Linux aarch64、DEBUG 和 CANN 桩。Entity 74 项全部通过。全量测试设置 `MF_HCOM_MAX_SEND_RECV_DATA_CNT=512`，2,904 项通过、13 项跳过、0 项失败。文件池专项 82 项通过、5 项跳过、0 项失败，和全量有重叠。尚未实测 A5 本机 URMA、双节点数据通路、故障恢复或吞吐。

**历史依据**　[12 月 20 日实施计划](https://github.com/nbbb24/tests/blob/3bcda6f75f963953195000c364a3783e5a526290/2026-12-20/standalone-fusion-reuse-plan.md) · [融合复用记录](https://github.com/nbbb24/tests/blob/3bcda6f75f963953195000c364a3783e5a526290/2026-12-20/standalone-fusion-reuse-results.md) · [多卡复用记录](https://github.com/nbbb24/tests/blob/3bcda6f75f963953195000c364a3783e5a526290/2026-12-20/standalone-multi-device-reuse-results.md)。这些记录对应早期实现，最后一份的版本为 `58a3248e`。
