# BM 独立部署如何继续复用融合部署

2026-12-20 · 实施计划，待验证 · [GitCode PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · [12 月 15 日原设计](../2026-12-15/standalone-provider-config-store-design.md)

**建议下一次提交先补两种部署的对照测试，随后只改独立部署的批量地址分类。** 先证明相同输入得到相同的 rank、协议、完成状态和错误码，再把同机拷贝、Host RDMA 和多卡资源管理分开处理。融合部署保持原有默认值、调用顺序和性能。独立部署需要额外的内存映射、角色判断或选卡时，尽量在进入公共流程前准备好这些信息。

| 建议批次 | 实际操作 | 可以交付的条件 |
| --- | --- | --- |
| 当前 PR 先做 | 建立融合对照，删除无效的 rank 数组，验证共享代码已经带来的风险 | 有对应测试，归属和路由结果不变，已复现的回归单独修复 |
| 后续逐项提交 | 有条件地共用清理末尾、把本机加速迁到数据操作层、复用 HCOM 准备逻辑 | 每项有独立的错误路径测试和回退办法。A5 加速迁移还需实机命中证据 |
| 另行设计 | 单卡 Provider 绕过适配器、故障自动换卡、统一排空与异常中止 | 先明确资源所有权和故障契约，保持当前融合行为可用 |

## 1. 比较基线和验收范围

| 对象 | 固定版本 | 用途 |
| --- | --- | --- |
| M · 融合参照 | [上游 master 86e4ccd5](https://gitcode.com/Ascend/memfabric_hybrid/commit/86e4ccd57361c54b5b8848861658b47199ed28c2) | 验证最终合入结果是否改变已有用户行为 |
| P · 当前实现 | [refac 36e44803](https://gitcode.com/nbbb24/memfabric_hybrid/commit/36e44803b4223e0a28676be835fc7fc2000952b8) | 核对现有独立部署功能和 PR 已引入的公共代码变化 |
| B · 集成基线 | 在隔离工作树合并 M 和 P，记录实际提交与 tree SHA | 先对照运行 M 与 B，识别 PR 已有偏差。后续每一步在 B 上单独比较 |
| C · 候选版本 | B 加本次提交，逐步累积 | B 与 C 检查新增回归，M 与最终 C 再做全量对照 |

**本次核查是源码和历史证据审阅。** 已核对远端分支、PR 头和共同祖先 `e36f87d2`。P 相对共同祖先的生产源码增加 2,369 行、删除 8,296 行，测试增加 697 行、删除 2,201 行。原设计的 26 个专用源文件已从 HYBM 删除。迁移旧代码也会计入新增行，后续按消除的重复工作和行为对照验收。B 和 C 尚未构建，本计划没有新增实机成绩。

### 先解决基线错位

- 共同祖先之后，M 和 P 同时修改的文件只有 `src/smem/csrc/smem_bm/smem_bm_entry.cpp`。集成时同时保留上游导入、映射的跟踪包装，以及 P 的 JOIN 标记与 Provider 拷贝限制。路径重叠少不能证明行为兼容。
- M 的 [177f97ee](https://gitcode.com/Ascend/memfabric_hybrid/commit/177f97ee81aded15c07cbcd051742bc8825b4898) 已修复普通 HOST_SHM 的批量上限和失败重试。[CopyBatchPrefix](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/data_operation/host/hybm_data_op_host_shm.cpp#L135-L179) 每次最多提交 4,096 项，已成功的整块不能重放。P 单独检出时没有这项修复，改 SHM 前先在 B 上固定该行为。
- [12 月 16 日测试记录](../2026-12-15/PR1949-A2-A5-benchmark.md) 的 760 个组合来自较早提交加补丁，A5 同机独立部署的本地 URMA 通道超时后经 ACL 完成。该结果证明当次数据校验通过，不能证明 P 的性能或 URMA 加速命中。P 之前的相关 UT 为 965 通过、6 跳过，缺少大页和 NUMA 条件，未覆盖本计划的新用例。

## 2. 哪些地方已经共用，哪些地方需要改

```mermaid
flowchart TD
    G["Config Store · JOIN / ADD / ESTABLISH / REMOVE"] --> E["Entity · 导入实体与内存 Key"]
    E --> T["ComposeTransportManager"]
    T --> S["单卡传输实现"]
    T --> M["Device Provider · 枚举 / 选卡 / 按卡注册"]
    M --> S
    E --> A["解析地址与 rank，决定是否允许 SHM"]
    A --> D["HostComposeDataOp · 按协议分发"]
    D --> H["HostDataOpHostShm"]
    D --> N["Device RDMA / URMA 或 Host RDMA DataOp"]
    H --> L["普通拷贝或受保护的本地加速"]
    N --> T
```

上图是目标调用关系。当前同机加速仍从 Compose 回调 MM。**同机、同 rank、已有本地映射必须分别判断。** 例如两个融合 rank 在同一台服务器上，选到 Device URMA 时，只有源和目的都解析为本 rank 的分组才走本地分支。物理同机本身不会改变 rank。

| 场景 | 当前入口与可复用主体 | 必须保持的行为 |
| --- | --- | --- |
| 融合部署 | [段选择](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/mm/hybm_mem_segment.cpp#L155-L176)、[协议优先级](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L395-L470) | 由配置和拓扑选段、选协议。纯 Device URMA 不自动增加 HOST_SHM，不引入 Provider 查找或额外设备切换 |
| A2 独立部署，纯 Device RDMA 或 Host RDMA | [同机 RDMA 判断](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/mm/hybm_conn_based_segment.h#L144-L159) | 未显式配置 SHM 时同机也走 RDMA，保留 Provider rank。不得因为主机相同就把对端改为自己 |
| A5 独立部署，Device URMA | [SMEM 补入 HOST_SHM](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/smem/csrc/smem_bm/smem_bm.cpp#L354-L394)、[本地加速条件](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/entity/hybm_entity_default.cpp#L1792-L1797) | Proxy 访问已映射的本机池才可改写为本 rank。跨机继续走网络。未命中加速时保留注册 SHM 的原有回退 |
| Proxy 与 Provider 发起 G2G | [Provider 检查](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L483-L501)、[12 月 18 日地址分析](../2026-12-18/standalone-proxy-g2g-a2-a5.md) | 分开发起者。Proxy 的两端均为远端时不能伪造本地端点。Provider 继续遵守同步、方向、stream 和 flags 限制 |
| 单卡 Proxy 与多卡 Provider | [共用开卡入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L142-L166)、[双端选卡](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L322-L405) | 维持相同的单卡协议实现。多卡选择结果、NIC、私有数据和所有切片 Key 必须属于同一卡 |
| 管理与退组 | [JOIN 和角色](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L297-L305)、[Checkout](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L355-L408) | 继续用原有消息。保留 Proxy 间剪枝、独立部署有界等待和旧响应过滤。融合 BM、TRANS 不新增等待或握手 |

## 3. 建议的提交顺序

每步独立提交。先用相同用例跑旧实现和新实现，保留能单独回退的提交边界。第 1、2 步可直接开始，第 3、4 步按验证结果决定是否随 #1949 合入，第 5 步的风险验证现在就做，架构变更单独评审。

### 第 1 步 · 先把融合行为写成测试

- [ ] 对同一组单笔和批量输入，记录最终 rank 对、原始索引、候选协议顺序、选中后端、提交次数、同步次数和返回值。使用现有 fake、mock 和跟踪点，避免在生产热路径新增日志或统计。
- [ ] 在 M、B 上分别验证同 rank、同机跨 rank、跨机、混合批次。融合分组不依赖 Proxy 的地址分类。Device URMA 的 [本地分组](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L887-L902) 和 [本地批量执行](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L567-L628) 保持异步提交、批末同步和 ACL 回退顺序。不要把这个路径替换为独立部署的本地 URMA 引擎。融合 Device RDMA 的 [本地引擎初始化](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L109-L126) 绑定 swap 区。可复用 wrapper 的实现，不能把该实例直接借给映射不同池的 Proxy。
- [ ] 先审查 P 已影响融合部署的公用代码，尤其是 [BM HCCP tag](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L967-L985)、[RDMA 设备状态](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L685-L716) 和 [URMA 取流](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L936-L945)。BM tag 已由固定值改成 rank 对加服务端端口。验证双方顺序、同 IP 多进程、端口递增、逻辑卡号与物理卡号不同、两个实体先后关闭。需要混版本互通时单独验证旧端与新端白名单匹配，未验证前不承诺滚动升级兼容。
- [ ] 用相同的普通文件池输入验证 [融合建池](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L350-L364) 与 [Provider 建池](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1273-L1295)。共用创建、锁和映射函数，保留融合 fallocate、Provider ftruncate、目录锁和按条件 NUMA 交织。分别断言文件占用时不删他人文件、分配失败后可重试、卸载时只释放本方资源。
- [ ] 将 M 和 B 间已有差异单列。若融合默认路径出现非预期协议切换、建链失败、错卡、重复 IO 或资源未释放，先修复并单独回归，再开展对应模块的复用。

### 第 2 步 · 消除重复计算，保留融合入口

**2A · 先改独立部署批量分组。** [Entity](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/entity/hybm_entity_default.cpp#L1201-L1255) 分配六个线程局部数组，其中 `srcWindowRanks`、`dstWindowRanks` 只写不读。[MM](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1190-L1254) 已算出 DRAM 窗口 rank，[分组器](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L45-L84) 又单独解析 HBM 和 DRAM 窗口。

1. 第一笔改动只删两个未消费的 rank 数组及写回。MM 内部保留上一个命中区间的缓存，保留整批一次共享锁。保留原有 scope 和 rank 测试，使用逐条结果作对照。这个小改动只消除无效输出，尚未消除二次解析。
2. 再评估让 MM 输出同时包含 scope 和有效 DRAM rank 的分类结果，分组器仅在已证明命中 DRAM 窗口时复用。保留 HBM 优先、普通地址归本 rank、已映射本机池改写、窗口内空洞禁止 SHM 的规则。窗口未命中与 rank 0 必须可区分。若需要额外长期保留的数组或对融合增加锁，保留第一笔改动即可。
3. 融合继续走 [LocateAddrAndRank](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/entity/hybm_entity_default.cpp#L1575-L1599)。只共用最终 rank 判定规则。批量、单笔的 SHM 优先级分别和旧版对照，不强行统一两种 API 的默认策略。

**验收**　对有效切片起点、非零切片偏移、最后一个有效字节、池尾空洞、远端窗口、普通本地地址、交错 rank、HBM 与 DRAM 组合逐项比较。每个索引恰好出现一次，分组内顺序保持。增加纯 RDMA 同机和显式 SHM 的反例。融合热路径不新增分配或逐条加锁。

**2B · 仅复用清理末尾。** [UnmapRank 和 RemoveImported](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/entity/hybm_entity_default.cpp#L986-L1078) 对失败的处理不同。融合单 rank 路径会记录告警后继续，批量路径在部分错误时提前返回并在成功路径调用 `dataOperator_->CleanUp()`。独立部署的 `UnmapRank` 已直接委托给 `RemoveImported`。

- [ ] 若能减少重复，仅提取删除 Tag、`importedRanks_`、`importedMemories_` 的共同步骤，保留原有锁范围、清理顺序、返回码和是否调用 `CleanUp`。禁止让融合单 rank 路径无条件调用批量清理。
- [ ] 分别注入 Transport、HBM、DRAM 失败，断言后续调用、剩余缓存和返回码。若提取后需要多组布尔开关，保留现状。

### 第 3 步 · 让同机加速回到 DataOperator

[Compose 分发](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L296-L315) 当前回调 [TryLocalUrmaBatch](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L927-L1003)。对比 [master 原实现](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L270-L321)，函数体只有 Proxy 判断写法变化。这项工作旨在让同步拷贝复用 [#1844](https://gitcode.com/Ascend/memfabric_hybrid/pull/1844) 的加速能力，同时减少跨层依赖。

- [ ] **先固定结果语义。** 仅 `HOST_SHM + PREFER` 且存在有效本机池时尝试。当前 `nullopt` 表示未接管，仍可走普通 SHM。返回具体结果时，成功或失败都会结束本组尝试。迁移后保持这三种结果，尤其禁止把已提交后的同步失败交给下一个协议重放。
- [ ] **再迁移执行。** 由 HOST_SHM DataOp 侧负责方向和批量门槛、stream、引擎选择及 [HybmLocalCopyWrapper::BatchCopy](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/common/hybm_local_copy_wrapper.cpp#L171-L207)。Compose 仅保留是否继续尝试的判断。保持普通 SHM 与注册 SHM 两条现有回退路径，融合无映射时直接走旧实现，不初始化新引擎。
- [ ] **将资源有效期绑定到映射。** MM 提供仅在本次同步调用有效的映射访问，包含切片 GVA、映射基址、长度及读锁保护。保留切片相对池起点的偏移。引擎注册与该次映射同生共灭，先完成同步，再释放引擎、注销 HAL、解除映射。不得把裸地址存到下一批，不能持锁等待 Provider 就绪。若暂时无法保证重映射和销毁顺序，先保留 MM 的资源持有与释放，单独迁移执行逻辑。
- [ ] **保留逐项边界检查。** [公共引擎的资格检查](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/common/hybm_local_copy_urma_engine.cpp#L108-L121) 只检查首个 Host 地址。末项越界、大小超限等仍须在任何地址改写前整批判断。未接管时原数组不变，已接管时只改分组副本。

**验收**　按 [批量阈值](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/common/hybm_local_copy_define.h#L32-L33) 覆盖 63、64、65,536、65,537 项。单独测试融合普通批量的 4,095、4,096、4,097 项和第二块失败。旧 MM 用例的地址转换、非零偏移、未命中不修改输入、解映射释放注册等断言迁到对应层。再覆盖同路径新 inode、同地址重新注册、拷贝期间退组、stream 获取失败、引擎初始化失败、提交失败和同步失败。用跟踪点或 mock 证明加速命中与回退各执行一次独立测试。只看到数据正确不能判定加速通过。

### 第 4 步 · Host RDMA 共用数据操作，保留连接策略

[HostDataOpRDMA](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L35-L44) 仍强转具体 HCOM 类并维护 `standaloneTransport_`。[批量提交](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L387-L405) 和 [无 swap 读取](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L645-L668) 还依赖该指针，直接删除会同时改变锁、失败同步和回退资格。

1. 先移除 [UpdateRankOptions](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L760-L791) 中只为遍历而复制的完整 options，在原来的校验位置共用 rank 范围检查。对照 [Prepare](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L521-L551) 保持首次准备与增量更新的 NIC 唯一性、MR 写入和重连注册顺序。不要把整个 Prepare 直接替换成 Update。
2. 由 Transport 在初始化阶段提供必要的 IO 保护和已注册 HBM 直读能力。普通融合传输默认沿用无额外锁的行为。保留独立部署从地址转换到整批结束的保护，避免退组成批操作中途撤销 MR。避免在每次分片提交时单独加锁。
3. 在覆盖以下场景后再删除强转。无 swap 时，融合原错误码不变，独立部署仅在余下 HBM 全部已注册时直读。部分已提交后出错，先同步已提交工作，再返回原始错误。保留 [融合后台重连和独立显式建链](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L643-L689)、Provider 只监听、断链回调过滤旧 channel 的现有策略。

若能力抽象需要扩大所有 Transport 的公共接口，或给融合热路径增加额外虚调用和锁，先只交付第 1 项。后两项以独立提交评估。

### 第 5 步 · 先验证多卡资源，再决定能否减薄适配器

保留现有 `OpenSingleDevice`、`SelectMatchedCards`、每卡真实 Transport 及按 rank 路由。多卡适配器 cpp 546 行、头文件 77 行。原方案的 150～200 行是估算。单纯搬动编解码函数、合并行或让单卡 Provider 直接绕过适配器，都不能证明复用增加。

| 核查点 | 已看到的代码 | 要补的复现与处理 |
| --- | --- | --- |
| 单卡和多卡注册 | [适配器注册](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L176-L211) 还承担 DVA 映射；[A2 swap](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/data_operation/host/hybm_data_op_device_rdma.cpp#L172-L186) 使用 ACL_DRAM，[底层转换](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1032-L1051) 接受 DRAM 和 ACL_DRAM | 同一 HVA 在两张卡返回不同 DVA，核对真实注册参数与释放次数。覆盖已有映射、重复注册和第二张卡失败。先确定 ACL 分配本身是否提供目标卡可用地址，避免盲目重复注册 |
| 失败回滚 | [多卡 Prepare](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L377-L408) 按卡更新路由；注册失败会调用按地址注销 | 模拟第二卡开卡、注册、Prepare 和批量提交失败。验证旧 MR 引用、旧路由仍有效，本轮新资源可重试，已提交的请求被正确同步。按复现结果单独修复 |
| 同线程多设备 | [HCOMM TLS 查找](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L1411-L1467) 遍历存活的绑定，需核实 owner 和当前实例是否一致 | 同线程交替访问两个存活的 Transport 实例，分别提交、同步、关闭再打开。验证上下文、通知、stream 和 pending 不串用。仅在复现后收紧当前实例匹配 |
| 卡掉线 | [枚举](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L109-L150) 在开卡阶段，[重新选卡](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L334-L405) 使用现有卡表，[RDMA 探活](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L448-L473) 另有端口和 QP 检查 | 用两张以上卡让当前选中卡下线，记录探活、成员更新、双方重新选卡和恢复后读写。尚未确认运行中自动更新活跃卡列表的完整路径。若无法切换，列为原设计缺口，单独决定修复或明确限制 |
| 退组与重入 | [URMA 移除](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2175-L2201) 在独立部署检查排空，融合走故障中止；[RDMA 移除](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L405-L422) 等待超时后记录告警并返回成功 | 分别覆盖正常退出、进程异常消失、双方同时退组、延迟 ACK 和原 rank 快速重入。核对旧 QP、MR、通知、在途 IO 和新链接。不能靠删除 `standalone_` 来统一这些结果 |

以上是待验证风险，未判为已复现故障。优先复用已有下层能力。只有单卡路径也能承担注册、切卡、回滚和导出兼容时，才考虑单卡 Provider 直连。动态换卡、URMA 排空策略和 GM 退组策略如需改变，单独立项，避免影响融合业务。

## 4. 怎么验证融合部署不受影响

### 4.1 按修改范围选择 UT

下列是拟执行命令。各版本在独立工作树运行，先检查子模块和依赖。AArch64 本地使用 DEBUG 规避 mockcpp 与 ASAN 冲突。脚本给过滤串首尾补 `*`。核对输出的实际 suite、用例数量与跳过原因，过滤结果为空不能算通过。首次或指纹变化的 `--fast` 会清理当前工作树的 build 和 output。

```bash
git submodule update --recursive --init
export MF_UT_BUILD_TYPE=DEBUG

# 地址、分组、清理与本机加速
bash script/run_ut.sh --fast 'HybmEntityDefaultTest*:*HybmCopyGroupClassifierTest*:*HybmConnBasedSegmentTest*:*HybmHostShmSegmentTest*:*HybmProviderNumaPolicyTest*:*HybmComposeDataOpTest*:*HybmDataOpHostShmTest*:*HybmDataOpDeviceUrmaTest*:*LocalCopy*'
MF_HOST_SHM_USE_MEMFD=0 bash script/run_ut.sh --fast 'HybmConnBasedSegmentTest*:*HostShm*:*HybmProviderNumaPolicyTest*'

# Host RDMA、设备传输、组管理
bash script/run_ut.sh --fast 'HybmDataOpHostRdmaTest*:*HcomTransportManagerTest*:*HostHcom*:*ComposeTransportManagerTest*:*HybmDataOpDeviceRdmaTest*:*RdmaTransportManagerTest*:*RdmaAicpu*:*JoinableRanksQpManagerTest*:*DeviceUrmaTransportManagerTest*:*DeviceRdmaHcomm*:*GroupManagerTest*:*SmemBm*:*SmemTransTest*'

# 最终集成版本，另按仓库 CI 的受支持环境执行完整检查
bash script/run_ut.sh
```

已有用例可作为起点，不能代替新增断言。

- [共享池重启与旧描述符](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L857-L922)、[本机 URMA 地址及释放](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1336-L1426)。
- [双端选卡和 Key](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1928-L2006)、[本地和远端混合提交](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/test/ut/testcase/hybm/data_operator/hybm_data_op_device_urma_test.cpp#L577-L620)。
- [GM 元数据和同机剪枝](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/test/ut/testcase/smem/store/test_group_manager.cpp#L1032-L1130)。保留 M 中 `DeviceBatchRespectsAclLimitAndRetriesOnlyUnfinishedCopies`、`RegisteredAsyncSubmissionFailureDrainsStreamAndReturnsOriginalError` 等断言。

### 4.2 实机和故障验证矩阵

| 环境 | 两种部署都要跑 | 重点观察 |
| --- | --- | --- |
| A2 Device RDMA | 同机跨进程、物理双机、同 IP 多 rank、两种 rank 顺序、native 和 AICPU | HCCP tag、端口递增、QP ready、notify、逻辑号和物理号映射。独立另测纯 RDMA 与显式 SHM |
| A5 Device URMA | 同 rank、同机跨 rank、物理双机、混合批量和失败同步 | 融合不新增 SHM 加速分支。独立测本地引擎成功、强制不可用和提交失败。记录实际 engine、ACL、网络提交次数及同步结果 |
| Host RDMA | 正常读写、大于 4 GiB 切片、断链、同 rank 重入、同进程多实体 | 融合后台重连保持有效。独立显式建链、无 swap、已注册和未注册 HBM 分别验证 |
| 共享内存与 SDMA | 文件、memfd、无大页回退、NUMA 默认和显式策略、56 位 GVA、支持 SDMA 的平台 | 融合原有选段和映射不变。独立 SDMA 保持原有选段，Proxy 退出不释放 Provider 自有池 |
| 多卡 Provider | 单卡对单卡、单卡对多卡、多卡对多卡，双向 G2G 单笔与批量，故障后重入 | 选卡一致、分卡 Key 正确、每次切卡后上下文恢复。Proxy 发起与 Provider 发起单列 |
| 公共接口与组管理 | 融合 BM、独立 BM、TRANS 重连、旧消息无扩展字段、同时离组 | 协议布局、控制消息数、重复 JOIN、过期响应、REMOVE_ACK 和有界等待。分别记录 GM 回复时间及资源清理完成时间 |

### 4.3 性能对照和放行规则

复用 [12 月 16 日复现条件](../2026-12-15/PR1949-A2-A5-benchmark.md) 的设备映射与命令。先以当前 CLI 的 `--help` 确认参数，在各自支持的方向上比较同一部署前后。下例对应 [BM benchmark 说明](https://gitcode.com/nbbb24/memfabric_hybrid/blob/36e44803b4223e0a28676be835fc7fc2000952b8/src/smem/python/memfabric_hybrid/memfabric_hybrid/benchmark/README.md#L54-L83)。先固定 PROTOCOL 为 A2 的 `device_rdma` 或 A5 的 `device_urma`。单机可用本机回环地址和空闲端口，物理双机按同一报告指定组和 Store 地址。

```bash
mfcli benchmark bm --protocol "$PROTOCOL" --device 0,1 --direction all --block-size 256B:64M \
  --warmup-count 5 --copy-count 5 --deployment-mode "$MODE" \
  --ip "tcp://$ADDR:$PORT" --result "$RESULT" --log 1
```

- `MODE` 分别取 `in_process`、`standalone`，每轮使用独立 RESULT，确保上级目录存在。独立部署的 CLI 覆盖 D2rH 和 rH2D，不能代替 Provider G2G、显式 SHM 组合、故障恢复与同 rank 用例，这些要用对应接口的专项 ST 验证。记录 commit、构建参数、SOC、CANN、驱动、内核、卡号、可见设备、协议、NUMA、大页和加载的库。确认结果文件、方向和大小集合完整，数据校验通过。未配置的能力标为未覆盖。
- 先以同机同卡、同配置交替跑至少 3 轮作为建议起点。按方向和块大小分别比较吞吐中位数，另记入组耗时、恢复耗时、稳态控制消息量与失败率。建议将吞吐下降超过 5% 作为复测触发线，结合基线波动定位。该数值是建议值，不代表已有 CI 规则或实测结果。
- **停止条件**　数据错误、重复提交、错误码或同步语义改变、非预期后端切换、融合新增超时或可重复的性能退化，都暂停对应提交。新增跳过和不可用硬件单列。大页、NUMA、A2、A5 等环境缺口不能用 mock 结果代替。
- 每次交付附 M/B/C 对照表，记录场景、版本、预期与实际路径、正确性、性能、失败日志和复现命令。复查 `git diff --check`、生产与测试增删行及公共头文件变化。保留独立提交，发现回退时先撤销对应步骤，恢复并复测上一个通过的版本。

## 5. 兼容性、风险与决策

- 本轮计划不新增 C 或 Python 接口、环境变量、控制消息类型和多卡编码版本。内部接口变更需核对导出符号与 ABI。错误日志应带 rank、设备、阶段和返回码，不打印内存内容、完整 Key 或凭据。
- 首选小范围共享已有实现。直接把所有部署导向同一条路径会混淆映射与所有权、显式连接与后台重连、正常退组与故障中止。另建一整套适配层也会增加维护成本。只有多处确实共用且调用者变简单时才提取公共函数。
- **合入前待确认**　A5 本地引擎能否在目标环境真实命中，A2 同卡跨进程与多卡 DVA 是否通过，运行中单卡失效能否完成双端切换，以及新旧版本是否要求混部。未覆盖的场景应在 PR 中逐项写明。原设计、[上一版代码走读](../2026-12-15/refac-gate0-code-walkthrough.md) 和历史测试记录继续保留，最终结果另附新版本证据。
