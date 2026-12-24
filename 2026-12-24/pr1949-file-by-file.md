# PR 1949 逐文件精读

[原 walkthrough](https://github.com/nbbb24/tests/blob/main/2026-12-24/pr1949-code-walkthrough.md) · [PR 差异](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949/diffs) · [下载带完整 diff 的离线 HTML](https://github.com/nbbb24/tests/raw/refs/heads/main/2026-12-24/pr1949-file-by-file.html) · [原讲义](https://github.com/nbbb24/tests/blob/main/2026-12-24/pr1949-code-reader.html)

这份讲义沿着原文的旧实现、多卡、拷贝、同机共享内存、退出五个问题，把 47 个改动文件的 248 个 Git 代码块拆成 470 段。文件号按 diff 路径顺序固定，目录按阅读依赖分组。每段标出对应版本和行号，节选代码保留原行。离线版可同时查看增删行与相邻源码。

**第一遍建议拿一笔写入练习。** 先读 [04 地址分类](#f04) 的 14 行，把源和目的各算一次。接着用 [09 池地址](#f09) 查出 scope 的来源，到 [06 实体](#f06) 看谁调用，再读 [18 多卡](#f18) 和 [20 单卡](#f20)。最后用 [43 双卡测试](#f43) 的故障场景反推实现。

**沿原讲义复习**　[旧服务握手](#f24) → [多卡选路](#f18) → [单笔与批量](#f04) → [同机共享池](#f09) → [退出应答](#f35)。

**读法**　每段先看代码，试着说出谁写了哪个变量、下一次谁读、失败后谁还要清理。每个文件末尾都有一道折叠答案的自测。新旧行号按两个固定提交计算，范围包含少量未改上下文。新增和删除行数分别为 3,699 和 4,606。

**验证范围**　按 Git 对象逐行核对全部差异。算例用于帮助理解，测试段落解释用例输入与预期，未在 Linux / Ascend 环境跑完整测试。预打开旧文件后发生路径替换的情形请对照 [09](#f09) 和 [42](#f42)。

## 文件索引

**实体与参数**

[14 hybm_transport_common.h](#f14)　·　[32 hybm_transport_manager.h](#f32)　·　[07 hybm_entity_default.h](#f07)　·　[06 hybm_entity_default.cpp](#f06)

**设备号与线程流**

[13 device_kernel_helper.h](#f13)　·　[23 urma_topo_manager.h](#f23)　·　[22 urma_topo_manager.cpp](#f22)　·　[34 hybm_stream_manager.h](#f34)　·　[33 hybm_stream_manager.cpp](#f33)　·　[15 provider_device_context.h](#f15)

**协议、选卡与通道**

[17 compose_transport_manager.h](#f17)　·　[16 compose_transport_manager.cpp](#f16)　·　[19 multi_device_transport_manager.h](#f19)　·　[18 multi_device_transport_manager.cpp](#f18)　·　[21 device_urma_transport_manager.h](#f21)　·　[20 device_urma_transport_manager.cpp](#f20)

**地址分类与拷贝**

[05 hybm_copy_group_classifier.h](#f05)　·　[04 hybm_copy_group_classifier.cpp](#f04)　·　[03 hybm_data_op_device_urma.cpp](#f03)

**主机共享内存**

[02 hybm_host_shm_util.h](#f02)　·　[01 hybm_host_shm_util.cpp](#f01)　·　[12 hybm_host_shm_segment.h](#f12)　·　[11 hybm_host_shm_segment.cpp](#f11)　·　[10 hybm_conn_based_segment.h](#f10)　·　[09 hybm_conn_based_segment.cpp](#f09)

**成员退出**

[36 smem_group_manager_server.h](#f36)　·　[35 smem_group_manager_server.cpp](#f35)　·　[38 smem_tcp_config_store_server.h](#f38)　·　[37 smem_tcp_config_store_server.cpp](#f37)

**旧实现去向**

[29 urma_provider_protocol.h](#f29)　·　[28 urma_provider_protocol.cpp](#f28)　·　[27 urma_provider_device.h](#f27)　·　[26 urma_provider_device.cpp](#f26)　·　[25 urma_provider_control_server.h](#f25)　·　[24 urma_provider_control_server.cpp](#f24)　·　[31 urma_proxy_transport_manager.h](#f31)　·　[30 urma_proxy_transport_manager.cpp](#f30)　·　[08 hybm_conn_based_provider.cpp](#f08)

**测试里的证据**

[39 hybm_compose_data_op_test.cpp](#f39)　·　[40 hybm_copy_group_classifier_test.cpp](#f40)　·　[41 hybm_entity_default_test.cpp](#f41)　·　[42 hybm_conn_based_segment_test.cpp](#f42)　·　[43 compose_transport_manager_test.cpp](#f43)　·　[44 device_urma_transport_manager_test.cpp](#f44)　·　[45 provider_urma_path_test.cpp](#f45)　·　[46 smem_bm_test.cpp](#f46)　·　[47 test_group_manager.cpp](#f47)

<a id="f14"></a>

## 14　hybm_transport_common.h

**读懂四个跨层传递的字段**　实体与参数 · 修改 · +4 / −0

`src/hybm/csrc/transport/common/hybm_transport_common.h`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/common/hybm_transport_common.h) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/common/hybm_transport_common.h) · [回到目录](#文件索引)

把结构体当作函数间传递的参数。实体填 `TransportOptions`，多卡层逐卡复制 `TransportMemoryRegion`，导出端构造 `TransportPrivateData`。每个新增字段都要能找到写入者和读取者。

**1　两个布尔量分别控制什么**　[新 L54–61](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/common/hybm_transport_common.h#L54) / [旧 L54–59](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/common/hybm_transport_common.h#L54)

> 新 L58 `bool allVisibleDevices{false};`

`standalone` 决定单卡层使用独立部署的设备、端口和生命周期规则。`allVisibleDevices` 只决定 `Compose` 要装单卡还是多卡。`Proxy` 填 `true` / `false`，`Provider` 填 `true` / `true`。`MultiDevice` 再给每个子对象传 `true` / `false`，所以子对象仍按独立模式工作。

**2　一次调用携带本卡 DVA**　[新 L81–87](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/common/hybm_transport_common.h#L81) / [旧 L79–84](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/common/hybm_transport_common.h#L79)

> 新 L84 `uint64_t deviceVa = 0;`

`mr.addr` 保留原始内存地址，`mr.deviceVa` 另放这张卡的设备映射地址。`Binding::Register` 按值接收 `region`，给卡 2 写入的 `DVA` 不会留给下一张卡。0 表示让单卡层尝试查已有地址转换。

**3　让单卡也有物理卡号**　[新 L155–161](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/common/hybm_transport_common.h#L155) / [旧 L152–157](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/common/hybm_transport_common.h#L152)

> 新 L158 `uint32_t phyDevId{UINT32_MAX};`

默认值 `UINT32_MAX` 避免和物理卡 0 冲突。`Compose::GetPrivateData` 给单卡补上编号，导出时借用 `EntityExportInfo` 既有的 `phyDevId` 字段传递，导入时再填回。多卡各自的编号还在 `CARD_LIST` 内。

<details>
<summary>自测 · phyDevId 为 0 和 UINT32_MAX 有什么区别？</summary>

0 是一张真实物理卡。`UINT32_MAX` 表示尚未提供卡号，导出实体时不会拿它覆盖已有值。

</details>

**对照阅读**　[06 hybm_entity_default.cpp](#f06) · [16 compose_transport_manager.cpp](#f16) · [18 multi_device_transport_manager.cpp](#f18) · [20 device_urma_transport_manager.cpp](#f20)

---

<a id="f32"></a>

## 32　hybm_transport_manager.h

**从类型判断改成能力查询**　实体与参数 · 修改 · +30 / −0

`src/hybm/csrc/transport/protocol/hybm_transport_manager.h`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/hybm_transport_manager.h) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/hybm_transport_manager.h) · [回到目录](#文件索引)

先找基类的缺省返回值，再看子类是否覆盖。旧代码需要知道对象是否为某个特定 `Proxy` 类。现在调用方按决策所需的信息提问。

**1　把协议列表变成集合**　[新 L84–98](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/hybm_transport_manager.h#L84) / [旧 L84–89](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/hybm_transport_manager.h#L84)

> 新 L89 `uint32_t mask = 0;`

`mask` 从 0 开始。假设列表是 0010 与 1000，逐项按位或得到 1010。空列表结果为 0。`Compose` 再用候选集合做按位与，避免把没有请求的协议报告为可用。

**2　谁来决定能否连接和释放**　[新 L111–125](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/hybm_transport_manager.h#L111) / [旧 L102–104](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/hybm_transport_manager.h#L102)

> 新 L114 `virtual bool CanConnectPeer(const TransportPrivateData &privateData) const`

`CanConnectPeer` 缺省 `true`，不了解选卡的实现不会额外过滤。`RetainsRegistration` 缺省 `false`，持有注册记录的管理器需要覆盖它。前者在候选筛选时调用，后者在注销失败的清理路径使用。

**2·2　谁能用中转区，谁仍有任务**　[新 L126–137](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/hybm_transport_manager.h#L126) / [旧 L105–107](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/hybm_transport_manager.h#L105)

> 新 L126 `virtual bool SupportsHbmSwap() const`

`SupportsHbmSwap` 缺省 `true`，多卡层覆盖为 `false`。`CurrentThreadPendingCount` 缺省 0，单卡按线程查，组合层可累加。比较提交前后的差值，才能区分旧任务和本次刚占用的中转块。

<details>
<summary>自测 · 为什么 GetConnectedMask 本身不写 virtual 仍能返回各个子类的实时结果？</summary>

内部调用虚函数 `GetConnectedProtocols`，实际对象决定协议列表，普通函数统一把列表做按位或。

</details>

**对照阅读**　[03 hybm_data_op_device_urma.cpp](#f03) · [16 compose_transport_manager.cpp](#f16) · [18 multi_device_transport_manager.cpp](#f18) · [20 device_urma_transport_manager.cpp](#f20)

---

<a id="f07"></a>

## 07　hybm_entity_default.h

**从成员变量看谁拥有连接**　实体与参数 · 修改 · +12 / −38

`src/hybm/csrc/entity/hybm_entity_default.h`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.h) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.h) · [回到目录](#文件索引)

先在头文件里找成员，再去实现里认函数。旧版实体保有一条 `URMA` 专用外连通路。新版把选卡、连接和读写下放给 `transportManager_`，实体仍持有导入数据。

**1　类型依赖减少**　[新 L27–40](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.h#L27) / [旧 L27–44](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.h#L27)

> 新 L37 `uint16_t phyDevId{0};`

只需前置声明仍使用的设备类。`phyDevId` 的类型和默认值都没变，去掉的是把用途限定为 `Proxy` 同卡筛选的注释。

**2　谁负责序列化**　[新 L42–49](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.h#L42) / [旧 L46–51](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.h#L46)

> 新 L46 `int AppendTo(ExchangeInfoWriter &desc) const;`

`AppendTo` 是 `EntityExportInfo` 的只读成员。写入器通过引用传入，调用后写入器前进，原对象不变。和第 6 号文件的 `ReadEntityExportInfo` 对照检查顺序。

**3　从声明找替代路径**　[新 L114–141](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.h#L114) / [旧 L116–166](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.h#L116)

> 新 L118 `int32_t ImportForTransport(bool includeMemoryKeys) noexcept;`

`ImportForTransport`(`bool`) 合并两次准备。`ResolveCopyRank` 只接一个地址。池场景经 `GetPoolSegment` 拿连接段，单条与批量共用分类器。`EraseImportedRankInfo` 统一收尾。`InitProviderService` 只是挪位置，`RDMA` 仍用它。

**4　哪个指针消失了**　[新 L158–166](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.h#L158) / [旧 L183–192](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.h#L183)

> 新 L161 `mutable std::mutex importMutex_;`

删除 `providerPeerClient_` 后，实体无需再创建一个以 `Proxy` 身份发起访问的客户端。读链路时 `importMutex_` 保护导入表，`transportMutex_` 则保护传输准备过程。

<details>
<summary>自测 · 为什么 importMutex_ 改成 mutable？</summary>

`QueryDataLinkStates` 是 `const`，但遍历 `importedRanks_` 仍需加锁。锁的内部状态可变，导入表没有因此获得写权限。

</details>

**对照阅读**　[06 hybm_entity_default.cpp](#f06) · [10 hybm_conn_based_segment.h](#f10) · [17 compose_transport_manager.h](#f17)

---

<a id="f06"></a>

## 06　hybm_entity_default.cpp

**实体里走一遍初始化、导入、拷贝和退出**　实体与参数 · 修改 · +260 / −645

`src/hybm/csrc/entity/hybm_entity_default.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp) · [回到目录](#文件索引)

建议从改动 34 → 35 → 4 → 9 → 18 → 29 → 30 → 15 → 23 → 20 读。假设本端 `Proxy` 是 `rank` 0，对端 `Provider` 是 `rank` 1。全程盯住 `importedRanks_[1]`、`importedMemories_[1]` 和 `transportPrepared_`。

### 同一名对端，两次导入

只列 rank 1 的内容。假设启动时尚未准备传输，使用独立 DEVICE_URMA，实体信息有效，且未选择 AIV_SDMA。K1 表示一份非空池 Key。

```
1604          for (const auto &[rank, info] : importedRanks_) {
1605              if (!CanPrepareTransportPeer(info)) {
1606                  continue;
1607              }
1608              auto &peer = options.options[rank];
1609              peer.nic = info.nic;
1610              peer.privateData = info.transportPrivateData;
1611              if (includeMemoryKeys) {
1612                  auto it = importedMemories_.find(rank);
1613                  if (it != importedMemories_.end()) {
1614                      peer.memKeys.assign(it->second.begin(), it->second.end());
1615                  }
1616              }
1617          }
1618      }
1619      std::lock_guard<std::mutex> lock(transportMutex_);
1620      auto ret = transportPrepared_ ? transportManager_->UpdateRankOptions(options) : transportManager_->Prepare(options);
1621      if (ret != BM_OK) {
1622          BM_LOG_ERROR("prepare transport failed, rank=" << options_.rankId << " update=" << transportPrepared_
1623                                                         << " ret=" << ret);
1624          return ret;
1625      }
1626      transportPrepared_ = true;
1627      return BM_OK;
1628  }
```

- **L954–959**　实体表 [1] ← {`nic`, `privateData`}。内存表 [1] 尚无内容。`ImportForTransport`(`false`) 进入循环。
- **L1604–1618**　筛选通过后总是写入端点。本次 `includeMemoryKeys`=`false`，跳过查找内存表。`peer.memKeys` 为空。
- **L1619–1627**　`transportPrepared_`=`false`，调用 `Prepare`。成功才把标志置为 `true`。此刻还没有因这个布尔量自动调用 `ConnectRank`。
- **L1540–1570、840**　切片入口先预检。池 `Key` 被读出，内存表 [1] ← {`K1`}，然后调用 `ImportForTransport`(`true`)。
- **L1611–1620**　这次进入 `if`，复制 [`K1`] 进 `peer.memKeys`。因为之前成功过，调用 `UpdateRankOptions`。两个 `bool` 各管一件事。
- **反例**　若第一次 `Prepare` 失败，标志仍为 `false`。下一次就算带着 `K1` 进入，也会调用 `Prepare`。测试见 41 号文件 `L2317`–2322。

### 逐段对照

**1　哪几种头文件消失**　[新 L30–36](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L30) / [旧 L30–39](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L30)

实体不再直接构造 `URMA` 专用客户端和服务端。删除 `RDMA` `Proxy` 的直接 `include` 也不意味着 `RDMA` 功能消失，继续追 `InitProviderService` 和 `Compose`。

**2　保留给服务端的校验**　[新 L201–207](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L201) / [旧 L204–210](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L204)

> 新 L204 `if (conn == nullptr || conn->GetClusterRole() != HYBM_CLUSTER_ROLE_PROVIDER) {`

只在 `providerServer_` 存在时执行。动态转换失败或段角色不是 `PROVIDER` 时先撤销预留再报错。通过后才会把共享内存基址、长度、`GVA` 和 `rank` 交给服务注册。

**3　谁不需要单独关了**　[新 L235–240](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L235) / [旧 L238–251](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L238)

> 旧 L241 `if (providerPeerClient_ != nullptr) {`

原先 `UnReserveMemorySpace` 关掉 `providerPeerClient_`。这个成员已删除，独立 `URMA` 的设备关闭见改动 40。仅凭这处删除不能推断内存可以提前释放。

**4　让独立 URMA 的内存进入注册流程**　[新 L291–299](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L291) / [旧 L302–316](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L302)

> 新 L296 `if (transportManager_ != nullptr && size > 0 && !standaloneDeviceRdma &&`

把条件代值。独立、仅 `DEVICE_URMA`、`size` 为正、有 `manager`、未置 `AIV_SDMA` 时，`standaloneDeviceRdma` 为 `false`，执行 `RegisterMemoryRegion`。旧 `HOST` 路径会因设备协议掩码跳过。新条件也去掉了 `mType` 判断。注册失败会尝试释放刚分配的 `slice`。

**5　逐字段写入，遇错停止**　[新 L496–520](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L496) / [旧 L513–537](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L513)

> 新 L509 `ret = (ret != 0) ? ret : desc.Append(devicePhyId);`

对照红绿行可见 `magic` → `rankId` → `phyDevId` → `nic` → 层级与服务器信息 → `devicePhyId` → `ip` → `keys` 的次序没变。`ret` 非 0 后，三元表达式保留第一次错误，后续 `Append` 不执行。把写函数移入结构体不会自动序列化新增成员。

**6　为什么用剩余字节除以 8**　[新 L526–533](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L526) / [旧 L543–549](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L543)

> 新 L529 `const size_t maxWords = multiDevice ? reader.LeftBytes() / sizeof(uint64_t) : MAX_TRANSPORT_KEY_WORDS;`

`keys` 的元素是 `uint64_t`。剩余 82 字节最多容纳 10 个完整的 `word`，这是读取上界。普通格式有单份长度上限，多卡总数可能超过单份上限。卡内长度还要在解包处验证。

**7　实体 Key 与切片 Key 分别读**　[新 L538–550](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L538) / [旧 L554–565](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L554)

> 新 L541 `int ReadSliceTransportKey(const ExchangeInfoReader &reader, SliceExportTransportKey &key, bool multiDevice)`

上一处读设备端点，这一处读内存信息。两个向量都有可能装多份资料，只放宽其中一个会出现端点读得出、内存导入失败的情况。是否允许多卡由各自调用点传入。

**8　先保留初始物理号**　[新 L569–574](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L569) / [旧 L584–590](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L584)

删的是过窄的用途说明。初值仍按实体已有逻辑取得。等传输层给出更具体的设备号，才有下面的覆盖。

**9　单卡怎样告诉对端自己是哪张卡**　[新 L587–599](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L587) / [旧 L603–612](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L603)

> 新 L590 `if (privateData.phyDevId != UINT32_MAX) {`

`privateData.phyDevId` 为 2 时窄化写进已有的 `uint16_t` 字段。为 `UINT32_MAX` 时不写，保留原值。最后调用 `AppendTo`。注意名字相似的 `devicePhyId` 另有独立序列化位置。

**10　查不到池 Key 是否还能导出**　[新 L630–640](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L630) / [旧 L643–648](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L643)

> 新 L634 `(options_.bmDataOpType & HYBM_DOP_TYPE_DEVICE_URMA) != 0U) {`

正长度切片且需要传输时，独立 `URMA` 查 `Key` 失败就返回原错误。其他路径仍可告警并写空 `Key`。这样能把错误定位在导出端，避免远端拿到空凭据才发现问题。

**11　删掉提前准备 Provider 链路的函数**　[新 L802–807](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L802) / [旧 L810–843](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L810)

> 旧 L817 `if (item.first == connSegment.GetLocalProviderRank()) {`

旧函数单独遍历已导入的 `Provider`，生成用于控制连接的参数。新版将仍需的 `DEVICE_RDMA` 控制 `URL` 和池区基址放进改动 30 的统一选项，`URMA` 则使用端点与切片信息。

**12　看清切片导入的先后**　[新 L830–835](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L830) / [旧 L866–880](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L866)

> 旧 L872 `ret = PrepareDeviceProviderLinks(*connSegment);`

先 `ImportForSegment` 建立地址和条目类型。旧 `Proxy` 在此另走 `PrepareDeviceProviderLinks`。移走该分支后，大家接着走 `ImportForTransportPrecheck`，先检查 `Key` 再交给传输层。

**13　切片入口传 true**　[新 L837–843](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L837) / [旧 L882–888](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L882)

> 新 L840 `ret = ImportForTransport(true);`

假设 `rank` 1 的实体资料已入表，预检再把 `K1` 放入 `importedMemories_[1]`。`true` 表示允许从该表取出 `K1`。若并无对应条目，不会凭空添加一份 `Key`。

**14　Provider 也经公共连接入口**　[新 L885–890](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L885) / [旧 L930–939](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L930)

> 旧 L935 `return ConnectProviderPeers(ranks, count);`

删掉只为 `URMA` `Provider` 返回 `ConnectProviderPeers` 的捷径。接下来按公共入口检查 `manager`，再按传入的 `ranks` 请求连接。准备通道和等待就绪是两个不同步骤。

**15　哪些 rank 被跳过**　[新 L893–903](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L893) / [旧 L942–953](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L942)

> 新 L899 `if (isProxy && ((!localShmUrmaEnabled_ && ranks[i] == conn->GetLocalProviderRank()) ||`

仅 `Proxy` 执行括号里的过滤。未导入的 `Provider` 总跳过。本机 `Provider` 且未启用 `localShmUrmaEnabled_` 也跳过。其他目标执行 `ConnectRank`，有数据算子就更新协议缓存，再检查错误。缓存更新本身不代表成功。

**16　哪些端点值得下发**　[新 L918–925](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L918) / [旧 L968–975](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L968)

> 新 L922 `options_.clusterRole == HYBM_CLUSTER_ROLE_PROXY && (options_.bmDataOpType & HYBM_DOP_TYPE_DEVICE_RDMA) != 0U;`

先看 `nic` 是否为空。只有配置为 `Proxy` 且带 `DEVICE_RDMA` 时才在这里要求 `phyDevId` 相等。`URMA` 可以继续把多卡描述交给 `SelectMatchedCards`，根据双方信息决定。

**16·2　旧 Provider 为什么还要创建客户端**　[旧 L976–1028](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L976)

> 旧 L976 `Result MemEntityDefault::ConnectProviderPeers(const uint32_t *ranks, uint32_t count)`

旧 `ConnectProviderPeers` 第一次使用时手动构造设备 0 的 `Proxy` 客户端，再 `Prepare`、逐 `rank` `Connect`，失败尝试移除该 `rank`。新路由表按目标选择本地卡，发起传输不再总绑定首卡。

**16·3　旧控制参数从哪来**　[旧 L1029–1062](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1029)

> 旧 L1029 `Result MemEntityDefault::PrepareProviderPeerOptions(const uint32_t *ranks, uint32_t count,`

旧 `PrepareProviderPeerOptions` 单独为外连获取 `Provider` 信息。读到控制 `URL` 时对照新导入循环，确认 `DEVICE_RDMA` 专用字段仍有来源，`URMA` 现在交换的是传输端点。

**16·4　两套准备逻辑合并**　[新 L926–928](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L926) / [旧 L1063–1102](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1063)

> 旧 L1063 `int32_t MemEntityDefault::ImportForTransportManager()`

旧 `ImportForTransportManager` 负责只含实体的阶段，另一个 `ImportForTransport` 负责切片阶段。新版共用一次组装与提交逻辑，以布尔参数控制是否复制内存集合。

**17　读入多卡端点的门槛**　[新 L935–945](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L935) / [旧 L1109–1117](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1109)

> 新 L939 `(options_.bmDataOpType & HYBM_DOP_TYPE_DEVICE_URMA) != 0U;`

部署模式为独立且有 `DEVICE_URMA` 才把 `multiDevice` 传 `true`。这个标志允许读取聚合长度，实际是否带卡表仍要看载荷标记。普通单卡同样可经此入口读取。

**18　实体入口传 false**　[新 L951–962](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L951) / [旧 L1123–1133](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1123)

> 新 L954 `deserializedInfo.transportPrivateData.phyDevId = deserializedInfo.phyDevId;`

把外层 `phyDevId` 还原进 `transportPrivateData`，再存入 `importedRanks_`。以首次添加 `rank` 1 为例，此时表中已有 `nic` 与端点，切片 `Key` 尚未附带。`ImportForTransport`(`false`) 可以先准备通道。一次成员加入回调可以依次触发两次导入。

**19　删除旧判断并区分单 rank 移除策略**　[新 L1055–1092](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1055) / [旧 L1226–1290](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1226)

> 新 L1066 `return RemoveImported(ranks);`

旧 `IsImportedProvider` 和专用移除逻辑退出。独立模式把一个 `rank` 包成向量交给 `RemoveImported`，沿用严格错误处理。普通路径分别尝试移除传输、`HBM`、`DRAM`，失败记告警，最后清记录。

**20　什么情况下必须中止移除**　[新 L1095–1110](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1095) / [旧 L1293–1308](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1293)

> 新 L1098 `auto ret = providerServer_->RemoveRanks(ranks);`

先处理仍存在的 `RDMA` 服务，再执行 `transportManager_`->`RemoveRanks`。若池段存在而底层返回失败，立即返回，因此后面的地址解映射和资料删除都还没发生。否则传输失败可只告警。后面的段移除也会检查返回值。

**21　最后才删索引**　[新 L1130–1150](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1130) / [旧 L1328–1362](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1328)

> 新 L1146 `importedRanks_.erase(rank);`

完成段移除和算子清理以后，`EraseImportedRankInfo` 先清 `tag`，再持 `importMutex_` 清 `importedRanks_` 和 `importedMemories_`。只删其中一张会在同 `rank` 重入时留下旧端点或旧 `Key`。

**21·2　构造地址分类上下文**　[新 L1151–1161](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1151) / [旧 L1363–1397](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1363)

> 新 L1154 `ctx.selfRank = selfRank;`

`selfRank` 总会设置。有 `HBM` 段才记录起点、每 `rank` 窗口大小、总大小。`DRAM` 归属由段本身提供，后面无需再建第二个窗口解析器。旧的路径判断散到具体调用点。

**22　去掉 URMA Provider 的算子旁路**　[新 L1185–1190](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1185) / [旧 L1421–1439](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1421)

> 旧 L1431 `transport::device::UrmaProviderCopyOptions MemEntityDefault::ProviderCopyOptions(void *stream,`

以前通过 `GetUrmaProvider` 和 `ProviderCopyOptions` 取得专用服务及复制参数。现在普通 `ExtOptions` 保存 `stream`、`flags`、`rank` 和共享内存策略，后续交数据算子。

**23　单条拷贝先判整个地址区间**　[新 L1195–1215](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1195) / [旧 L1444–1469](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1444)

> 新 L1205 `const auto srcInfo = conn->GetAddressInfo(src, params.dataSize);`

用 `dataSize` 分别询问源、目的。只要一个 `UNKNOWN` 就返回 `BM_GVA_NOT_FOUND`。检查的是整段长度，起始地址合法也可能越界。这个分支先于对数据算子的调用。

**23·2　分别算 rank 与本地性**　[新 L1216–1227](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1216) / [旧 L1470–1472](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1470)

> 新 L1218 `ClassifyCopyAddress(ctx, src, srcInfo, options.srcRankId, isSrcLocal);`

两次 `ClassifyCopyAddress` 用引用写回四个输出。两端都本地并且不是同节点 `RDMA` 路径才 `PREFER`，否则 `EXCLUDE`。非池路径直接 `ResolveCopyRank` 两次。最后仍由 `DataCopy` 选择具体算子。

**24　旧的组装入口为什么删掉**　[新 L1237–1239](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1237) / [旧 L1482–1494](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1482)

> 旧 L1487 `ExtOptions &remoteOptions) noexcept`

原来 `BuildBatchCopyGroupMaps` 先根据段分流。现在分支就在 `BatchCopyData` 内，方便直接把局部 `ExtOptions` 交给同一个提交循环。

**24·2　旧 HostCombo 做的事拆到哪里**　[旧 L1495–1543](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1495)

> 旧 L1517 `connSegment->ClassifyGvaBatch(srcVas.data(), count, srcWindowRanks.data(), srcScopes.data());`

检查 `UNKNOWN` 的责任迁入 `BuildCopyGroupMaps`。`DRAM` 归属由 `ClassifyGvaBatch` 生成，`HBM` 窗口在 `MakeCopyContext` 初始化。旧路径已有无效地址检查，改动改变了检查位置。

**24·3　旧 P2P 分组如何替代**　[新 L1240–1242](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1240) / [旧 L1544–1566](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1544)

> 旧 L1551 `if (ret != BM_OK) {`

旧函数逐项寻找源和目的的 `rank`。新代码在非池分支用 `ResolveCopyRank` 对两个地址独立查询，沿用原数组下标作为分组值。

**25　两套 ExtOptions 怎样填**　[新 L1247–1270](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1247) / [旧 L1571–1598](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1571)

> 新 L1269 `localOptions.registeredHostShm = localShmUrmaEnabled_;`

`local` 默认 `PREFER`，`remote` 默认 `EXCLUDE`，均带 `stream` 和 `flags`。同节点 `RDMA` 可将 `local` 也改成 `EXCLUDE`。只有 `localShmUrmaEnabled_` 成立时才给本地算子传注册标志和段指针。

**25·2　批量输入不复制数据本体**　[新 L1271–1282](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1271)

> 新 L1271 `thread_local std::vector<HybmConnBasedSegment::AddressInfo> sources;`

`thread_local` 的两个向量按批量长度 `resize`，保存各地址的 `AddressInfo`。先一次性分类，再把原 `params` 和两组信息交给 `BuildCopyGroupMaps`。失败会结束打点并返回，前面已分到组的下标也不会提交。

**25·3　非池路径的 local 取名容易误读**　[新 L1283–1293](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1283) / [旧 L1599–1602](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1599)

> 新 L1287 `localOptions.groupMap[{src, dst}].push_back(i);`

例如 `ResolveCopyRank` 得到 0 和 3，仍放入 `localOptions.groupMap`[{0,3}]。这里表示共用这一套分发选项，不保证所有地址都在本机。读后面的算子才能确定实际协议。

**26　两组提交后的尾部**　[新 L1305–1312](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1305) / [旧 L1614–1622](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1614)

> 新 L1308 `TP_TRACE_END(TP_HYBM_BATCH_DISPATCH_DATA_OP, BM_OK);`

未改的循环依次处理非空 `local`、`remote`，任一 `BatchDataCopy` 失败提前返回。到这两行已经成功，直接把 `BM_OK` 交给追踪并返回。两个组之间没有撤销第一组的代码。

**27　Provider 能不能 Wait**　[新 L1354–1359](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1354) / [旧 L1664–1670](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1664)

这里只删除旧注释。实际判断仍取决于 `dataOperator_`。独立 `URMA` `Provider` 现在可以创建它，不能再按角色直接断定没有待完成任务。

**28　移除旧 Key 类型判断**　[新 L1530–1535](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1530) / [旧 L1841–1852](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1841)

> 旧 L1847 `(kind == ImportEntryKind::ProviderPool && (dataOpType & HYBM_DOP_TYPE_HOST_RDMA) != 0U);`

旧 `HasImportedTransportKey` 允许 `PeerSlice` 和带 `HOST_RDMA` 的 `ProviderPool`。继续按旧条件，纯 `URMA` 池的 `Key` 会被跳过。

**29　预检把哪些资料写入表**　[新 L1537–1553](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1537) / [旧 L1854–1867](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1854)

> 新 L1541 `(options_.bmDataOpType & (HYBM_DOP_TYPE_DEVICE_URMA | HYBM_DOP_TYPE_HOST_RDMA)) != 0U;`

`PeerSlice` 或带 `DEVICE_URMA` / `HOST_RDMA` 的 `ProviderPool` 会读 `Key`。只有带 `URMA` 的池允许聚合长度。空 `Key` 跳过，`TRANS` 场景可重写地址，存在 `overrideRank` 时按覆盖后的 `rank` 插入集合，确保和实体表同键。

**30　第一部分，收集控制资料**　[新 L1575–1603](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1575) / [旧 L1889–1922](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1889)

> 新 L1600 `peer.providerControlUrl = it->second.nic;`

无 `manager` 或 `AIV_SDMA` 直接成功。带 `Key`、池段为 `Proxy` 且协议含 `DEVICE_RDMA` 才补 `Provider` 控制信息。跳过本地 `Provider`，远端缺实体或 `nic` 返回 `BM_NOT_INITIALIZED`。这个分支的 `providerControlUrl` 不属于 `URMA` 选卡输入。

**30·2　第二部分，按 rank 合并两张表**　[新 L1604–1618](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1604) / [旧 L1923–1929](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1923)

> 新 L1611 `if (includeMemoryKeys) {`

每个通过筛选的 `rank` 总是带 `nic` 和 `privateData`。`includeMemoryKeys` 为 `true` 且找到该 `rank` 的集合才复制 `memKeys`。循环在 `importMutex_` 保护下构造本次快照，离开花括号后释放这把锁。

**30·3　第三部分，决定首次还是更新**　[新 L1619–1629](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1619) / [旧 L1930–1934](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1930)

> 旧 L1934 `const HybmConnBasedSegment *connSegment) noexcept`

在 `transportMutex_` 内看 `transportPrepared_`。初始 `false` → `Prepare` 成功 → `true`。随后切片导入走 `UpdateRankOptions`。失败直接返回，第一次失败不会置 `true`，更新失败也没有把旧 `true` 清零。

**30·4　非池地址反查**　[新 L1630–1641](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1630) / [旧 L1935–1958](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L1935)

> 新 L1633 `uint32_t rank = 0;`

逻辑或短路，先 `HBM` 后 `DRAM`，任一命中就返回输出参数 `rank`。都不命中回退到本 `rank`。与池内 `UNKNOWN` 报错是两种不同的适用场景。

**31　剩余的控制服务是谁**　[新 L1747–1753](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1747) / [旧 L2064–2074](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L2064)

> 新 L1750 `providerServer_ = std::make_shared<transport::device::RdmaProviderControlServer>();`

进入 `InitProviderService` 时只构造 `RdmaProviderControlServer`。`URMA` 的 `Provider` 分流发生在调用方，不能只凭这个函数误判 `URMA` 被禁用。

**32　为什么单 rank 也可能要开设备**　[新 L1763–1771](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1763) / [旧 L2084–2122](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L2084)

> 新 L1768 `if (options_.rankCount <= 1 && !localAicpuSdma && options_.deploymentMode != HYBM_DEPLOYMENT_MODE_STANDALONE) {`

单 `rank`、无需本地 `AICPU` `SDMA`、并且非独立模式时才走这处提前返回。独立模式可能需要导出有效的端点和池注册信息。旧的独立模式大分支在此移除。

**33　推迟构造管理器**　[新 L1777–1782](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1777) / [旧 L2128–2140](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L2128)

> 旧 L2131 `if (options_.bmDataOpType & HYBM_DOP_TYPE_AIV_SDMA) {`

`TT_SDMA` 与 `TT_COMPOSE` 的选择移到填完 `options` 之后。某些独立 `Provider` 会直接启动服务返回，提前构造一个 `Compose` 没有用途。

**34　从配置推导出两个布尔量**　[新 L1785–1800](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1785) / [旧 L2143–2145](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L2143)

> 新 L1798 `options.isProxy = true;`

独立模式填 `deviceId`，再用 `ResolveHostComboRole` 求角色。`URMA` `Provider` 给出 `standalone`=`true`、`allVisibleDevices`=`true`。`URMA` `Proxy` 为 `true`、`false`。无 `URMA` 时 `Provider` 直接进服务，其余设置 `isProxy`。

**34·2　哪一步真正打开设备**　[新 L1801–1810](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1801) / [旧 L2146–2148](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L2146)

> 新 L1804 `transportManager_ = transport::TransportManager::Create(transport::TT_COMPOSE, tagManager_);`

按 `AIV_SDMA` 位创建 `TT_SDMA` 或 `TT_COMPOSE`。`Create` 得到的只是对象，`OpenDevice`(`options`) 才消费前面的布尔量。失败后清空 `transportManager_`，错误向上返回。

**35　算子何时创建，何时能用本机快速路径**　[新 L1816–1836](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1816) / [旧 L2154–2172](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L2154)

> 新 L1833 `VendorApi::Api()->GetSocName() == AscendSocType::ASCEND_950;`

有专用 `server` 或 `AI` `Core` 发起时跳过。其余先剪枝 `SDMA`。独立、解析角色为 `Proxy`、含 `DEVICE_URMA`、芯片 `ASCEND_950` 四项同时成立才置 `localShmUrmaEnabled_`。此时段尚可能未预留，所以使用配置求角色。

**36　何时可以相信段角色**　[新 L1862–1871](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1862) / [旧 L2198–2208](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L2198)

> 新 L1868 `return conn && conn->GetClusterRole() != HYBM_CLUSTER_ROLE_DEFAULT ? conn : nullptr;`

`GetPoolSegment` 同时检查动态类型和非 `DEFAULT` 角色。转换成功但角色 `DEFAULT` 时也返回 `nullptr`。此函数用在段角色已可查询的运行期，和初始化时读取配置的时机不同。

**37　QueryDataLinkStates 到底在枚举谁**　[新 L1881–1915](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1881) / [旧 L2218–2284](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L2218)

> 新 L1907 `for (auto rank : conn->GetImportedProviderRanks()) {`

`RDMA` `server` 枚举服务端 `peers`。池 `Provider` 在锁下遍历已导入实体，过滤自身和不可准备项；`Proxy` 遍历导入的 `Provider`。本地 `Provider` 或没有 `Compose` 时走能力查询，其他情况对已有协议掩码查实时可用性。函数返回 `true` 只表示这条查询路径适用。

**38　CanReachDataOperators 返回协议位**　[新 L1917–1936](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1917) / [旧 L2286–2292](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L2286)

> 新 L1929 `uint32_t reachable = HYBM_DOP_TYPE_DEVICE_TRANSPORT_MASK | HYBM_DOP_TYPE_HOST_RDMA;`

服务端按位或。池 `Provider` 从设备协议和 `HOST_RDMA` 候选开始，查实时状态后与配置取交。返回值是掩码，例如同时允许两种协议时可能有两个位为 1。

**38·2　Proxy 对本地和远端的判断不同**　[新 L1937–1952](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1937) / [旧 L2293–2313](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L2293)

> 新 L1939 `const auto scope = conn->GetAddressInfo(conn->GetProviderGvaBase(remoteRank), 1U).scope;`

本机 `Provider` 用基址查一字节的 `scope`，确实是 `LOCAL_PROVIDER_SHM` 才报 `HOST_SHM`。远端要求已导入、有 `manager`，以连接掩码和配置取交。含 `HOST_RDMA` 但 `Compose` 查不到该实时协议时，此分支返回整个 0。

**39　部分初始化失败也可能需要清理**　[新 L1990–2002](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1990) / [旧 L2351–2372](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L2351)

> 新 L1998 `if (!initialized_ && !standaloneTransportStarted) {`

独立且含受支持的传输位时，即使 `initialized_` 仍为 `false` 也不会在这里提前返回。专用 `RDMA` `server` 会 `Stop` 并检查 `CleanupComplete`。未彻底清理时保留其依赖的后备内存。

**40　为什么 CloseDevice 失败不能继续析构**　[新 L2007–2017](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L2007) / [旧 L2377–2402](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L2377)

> 新 L2011 `if (standaloneTransport) {`

独立且有 `manager` 时先关闭。失败就把 `DRAM`、`manager`、算子、`HBM`、分配记录一起 `move` 给 `RetainUnreleasedTransport`，标记未初始化并返回。硬件仍可能持有注册，这里以延长资源寿命换取安全，不等价于清理成功。

**41　为什么后面还有一次 CloseDevice**　[新 L2020–2026](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_entity_default.cpp#L2020) / [旧 L2405–2411](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_entity_default.cpp#L2405)

> 新 L2023 `if (!standaloneTransport && transportManager_ != nullptr) {`

独立路径已在上面关闭，只有不满足 `standaloneTransport` 的对象才进入这里。接着清映射，避免下一次在同一进程初始化时复用旧地址记录。

<details>
<summary>自测 · 如果第一次收到的就是带 Key 的选项，一定调用 UpdateRankOptions 吗？</summary>

看 `transportPrepared_`。它仍为 `false` 就调用 `Prepare`。反过来，已有成功准备记录时，即使 `includeMemoryKeys` 为 `false` 也会走 `UpdateRankOptions`。

</details>

**对照阅读**　[07 hybm_entity_default.h](#f07) · [16 compose_transport_manager.cpp](#f16) · [18 multi_device_transport_manager.cpp](#f18) · [04 hybm_copy_group_classifier.cpp](#f04) · [09 hybm_conn_based_segment.cpp](#f09) · [41 hybm_entity_default_test.cpp](#f41)

---

<a id="f13"></a>

## 13　device_kernel_helper.h

**把用户设备号也带回调用者**　设备号与线程流 · 修改 · +5 / −1

`src/hybm/csrc/transport/common/device_kernel_helper.h`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/common/device_kernel_helper.h) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/common/device_kernel_helper.h) · [回到目录](#文件索引)

`InitLocalDeviceInfo` 同时查询物理设备号、`SDID`、服务器和超节点。`URMA` 初始化拓扑还需要用户设备号，既有 `RDMA` 调用只要前四项。

**1　为什么最后是指针**　[新 L161–168](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/common/device_kernel_helper.h#L161) / [旧 L161–167](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/common/device_kernel_helper.h#L161)

> 新 L165 `int32_t *userDeviceId = nullptr)`

前四个引用都是必需输出，新增 `int32_t` 指针是可选输出。`URMA` 传本地变量的地址，已有四参调用点可以原样保留。

**2　写回的是哪个 ID**　[新 L176–184](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/common/device_kernel_helper.h#L176) / [旧 L175–180](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/common/device_kernel_helper.h#L175)

> 新 L179 `if (userDeviceId != nullptr) {`

`GetDevice` 得到 `userId`，由它查询 `phyId`。这里写回 `userId`，物理号另存到 `phyDeviceId`。后续查询仍可能失败，调用方要先检查整个函数的返回值再消费结果。

<details>
<summary>自测 · 如果调用方不传第五个参数，是否会解引用空指针？</summary>

不会。声明给了 `nullptr` 默认值，写回前还判断非空。原四参数调用仍合法。

</details>

**对照阅读**　[20 device_urma_transport_manager.cpp](#f20) · [23 urma_topo_manager.h](#f23)

---

<a id="f23"></a>

## 23　urma_topo_manager.h

**逻辑设备号与端点 localId**　设备号与线程流 · 修改 · +6 / −1

`src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.h`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.h) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.h) · [回到目录](#文件索引)

拓扑对象保存设备和端点信息。`GetLogicDeviceId` 用于取线程流，`GetLocalId` 用于解析通信端点。二者即使偶尔数值相同，用途也不同。

**1　按哪张卡取执行流**　[新 L52–62](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.h#L52) / [旧 L52–57](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.h#L52)

> 新 L57 `return static_cast<uint32_t>(logicDeviceId_);`

返回拓扑对象已经解析的 `logicDeviceId_`，转换成调用方使用的 `uint32_t`。单卡完成上下文和内核发射的备用取流点都用它，省去另存一份逻辑设备号。

**2　只读对象也可以查询端点**　[新 L67–73](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.h#L67) / [旧 L62–68](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.h#L62)

> 新 L70 `Result GetLocalId(int32_t &localId) const;`

返回类型仍为 `Result`，输出参数仍是引用。结尾 `const` 约束当前拓扑对象本身，允许给调用者提供的局部变量赋值。

<details>
<summary>自测 · CanConnectPeer 是 const 函数，调用 GetLocalId 为什么以前会有问题？</summary>

成员对象在该调用中被当作只读对象，原先未标 `const` 的成员函数不能直接在它上面调用。

</details>

**对照阅读**　[22 urma_topo_manager.cpp](#f22) · [20 device_urma_transport_manager.cpp](#f20) · [33 hybm_stream_manager.cpp](#f33)

---

<a id="f22"></a>

## 22　urma_topo_manager.cpp

**定义也要带 const**　设备号与线程流 · 修改 · +1 / −1

`src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.cpp) · [回到目录](#文件索引)

这个文件在两个固定提交间只有一个签名变化。拿它练习区分 `Git` 最终差异和开发过程中曾发生过的改动。

**1　让声明与定义匹配**　[新 L601–607](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.cpp#L601) / [旧 L601–607](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.cpp#L601)

> 新 L604 `Result UrmaTopoManager::GetLocalId(int32_t &localId) const`

声明和定义的尾部 `const` 必须一致。`localId` = `localId_` 修改外面的输出变量，不改成员。最终差异没有更改 `EID` 查询算法或添加额外重试。

<details>
<summary>自测 · 改了 const 会导致 localId_ 重新计算吗？</summary>

不会。函数仍然只复制已有值并返回成功。

</details>

**对照阅读**　[23 urma_topo_manager.h](#f23) · [20 device_urma_transport_manager.cpp](#f20)

---

<a id="f34"></a>

## 34　hybm_stream_manager.h

**给线程流接口一个设备参数**　设备号与线程流 · 修改 · +1 / −1

`src/hybm/csrc/ts_engine/hybm_stream_manager.h`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/ts_engine/hybm_stream_manager.h) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/ts_engine/hybm_stream_manager.h) · [回到目录](#文件索引)

调用者包括只用初始化卡的老路径，以及一个线程会轮流操作多卡的新路径。

**1　为什么不把默认参数写成 0**　[新 L22–28](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/ts_engine/hybm_stream_manager.h#L22) / [旧 L22–28](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/ts_engine/hybm_stream_manager.h#L22)

> 新 L25 `static void *GetThreadAclStream(uint32_t devId = UINT32_MAX);`

0 是合法设备号。`UINT32_MAX` 表示让实现选择初始化逻辑设备。保留无参调用的源代码兼容性，同时让单卡 `URMA` 能显式指定设备。

<details>
<summary>自测 · 不传 devId 是否总能得到当前切换到的卡的流？</summary>

不能这样推断。默认值会解析为初始化逻辑设备号。已明确操作另一张卡时，应传它的逻辑设备号。

</details>

**对照阅读**　[33 hybm_stream_manager.cpp](#f33) · [20 device_urma_transport_manager.cpp](#f20)

---

<a id="f33"></a>

## 33　hybm_stream_manager.cpp

**同一线程如何保有两条不同的流**　设备号与线程流 · 修改 · +36 / −18

`src/hybm/csrc/ts_engine/hybm_stream_manager.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp) · [回到目录](#文件索引)

先区分两张表。`thread_local` 的 `streams` 给本线程复用，进程级 `g_threadAclStreams` 供其他线程在故障时枚举。两张表存的用途不同。

**1　补充默认设备号的声明**　[新 L13–19](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L13) / [旧 L13–18](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L13)

实现现在会调用 `HybmGetInitedLogicDeviceId`，因此引入 `hybm_gva.h`。这个 `include` 服务于省略 `devId` 的老调用点。

**2　一个线程对应多个句柄**　[新 L88–108](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L88) / [旧 L87–101](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L87)

> 新 L97 `AclrtStream() = default;`

原 `map` 对同一 `tid` 赋值会覆盖旧句柄。`multimap` 能容纳同一线程的多条记录。`AclrtStream` 默认构造用于按键创建空槽，禁止复制和移动，避免同一底层句柄被两个对象析构。

**2·2　析构在哪个上下文里做**　[新 L109–129](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L109) / [旧 L102–120](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L102)

> 新 L112 `previous != context_ && VendorApi::Api()->SetCurrentContext(context_) == BM_OK;`

先从全局登记表摘掉句柄，再检查创建时保存的 `context_`。切换成功就能在对应上下文销毁，随后尽量恢复先前上下文。即使没切换成功，第 113 行仍会调用 `DestroyStream`。短路与运算保证前面的条件失败后，不会继续执行后面的切换。

**2·3　第一次与第二次调用**　[新 L130–159](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L130) / [旧 L121–144](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L121)

> 新 L132 `static thread_local std::unordered_map<uint32_t, AclrtStream> streams;`

`static` `thread_local` 使每个线程有自己的 `map`。`streams`[`devId`] 首次插入默认对象，已有 `stream_` 就直接返回。首次创建成功后保存上下文、登记 `tid` 和句柄。创建失败返回空指针，空槽下次仍能重试。

**3　为什么不直接 erase(tid)**　[新 L186–197](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L186) / [旧 L171–179](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L171)

> 新 L189 `auto range = g_threadAclStreams.equal_range(tid);`

同一个 `tid` 可能有多个键值对。`equal_range` 得到左闭右开的迭代区间，逐个比较指针。找到目标就删除并 `break`，既不删同线程的其他流，也不再使用失效迭代器。

<details>
<summary>自测 · 线程 T 连续访问设备 0、3、0，要创建多少条流？销毁 3 的流后还能找到 0 吗？</summary>

正常创建两条，第三次命中 0。注销时先查同一个 `tid` 的范围，再按具体句柄删除，0 的条目仍然在。

</details>

**对照阅读**　[34 hybm_stream_manager.h](#f34) · [20 device_urma_transport_manager.cpp](#f20) · [18 multi_device_transport_manager.cpp](#f18)

---

<a id="f15"></a>

## 15　provider_device_context.h

**旧的 URMA 上下文守卫去哪了**　设备号与线程流 · 修改 · +0 / −38

`src/hybm/csrc/transport/common/provider_device_context.h`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/common/provider_device_context.h) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/common/provider_device_context.h) · [回到目录](#文件索引)

这个头文件服务过两种传输。只把 `URMA` 的上下文职责移入多卡实现，`RDMA` 的设备状态仍留在这里。

**1　识别迁移和保留**　[新 L19–29](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/common/provider_device_context.h#L19) / [旧 L19–67](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/common/provider_device_context.h#L19)

> 旧 L39 `if (previous_ != nullptr && SetCurrentContext(previous_) != BM_OK)`

旧 `UrmaProviderContext` 构造时保存调用者上下文，`SetCurrentContext` 同时刷新 `HCOMM`，析构时尝试恢复。新实现要在一次循环中多次 `Switch`，因此把守卫放在 `multi_device_transport_manager.cpp` 内部。旧头不再依赖 `dl_hcomm_api.h`。

<details>
<summary>自测 · 只调用 SetCurrentContext 是否完整？</summary>

新 `DeviceContext::Switch` 在 `ACL` 切换成功后还要调用 `RefreshCurrentDevice`，使 `HCOMM` 也更新该线程的当前设备。

</details>

**对照阅读**　[18 multi_device_transport_manager.cpp](#f18) · [33 hybm_stream_manager.cpp](#f33)

---

<a id="f17"></a>

## 17　compose_transport_manager.h

**Compose 管哪些公共状态**　协议、选卡与通道 · 修改 · +19 / −10

`src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h) · [回到目录](#文件索引)

这份头文件给出两种对象。`ComposeMemoryRegion` 是持久的登记信息，`TransportBatch` 是一次批处理期间引用输入和输出的临时对象。

**1　精简登记信息、借用结果容器**　[新 L27–44](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L27) / [旧 L27–40](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L27)

> 新 L34 `struct TransportBatch {`

地址已经用作 `mrs_` 的键，底层负责检查范围。这里只保留 `flags` 和初值为 1 的 `references`。`TransportBatch` 借用整批输入、局部索引、未注册分组和已提交 `rank` 集合，引用要求它们的生命周期覆盖 `Submit`。

**2　两种汇总语义**　[新 L54–61](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L54) / [旧 L50–55](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L50)

> 新 L57 `bool RetainsRegistration(uint64_t addr) const override;`

任意子管理器仍保留注册就要保留内存。本线程任务数则需要累加。两个 `override` 都通过统一接口暴露给上层。

**3　连过与现在还能用**　[新 L67–73](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L67) / [旧 L61–66](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L61)

> 新 L70 `uint32_t GetLiveProtocols(uint32_t rankId, uint32_t candidates) const;`

`GetConnectedProtocols` 可读缓存，`GetLiveProtocols` 接受候选掩码，再向底层查询实时协议状态。重连或探活时这两个问题可能得到不同答案。

**4　允许准备参数失败**　[新 L113–121](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L113) / [旧 L106–113](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L106)

> 新 L117 `Result GetTransportPrepareOptions(const HybmTransPrepareOptions &param, uint32_t protocolMask,`

`GetTransportPrepareOptions` 从 `void` 变成 `Result`，因为从多卡描述中取出一张卡时可能失败。`GetRankDeviceTransport` 返回协议号和管理器成对的结果，批量提交与同步共享这一步。

**5　谁会设置 singlePhyId_**　[新 L129–135](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L129) / [旧 L121–126](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L121)

> 新 L132 `uint32_t singlePhyId_{UINT32_MAX};`

`UINT32_MAX` 表示本实例不走单卡投影分支。只有独立单卡 `URMA` 成功打开后才写入真实值，关闭成功清回默认值。

<details>
<summary>自测 · Submit 是 const，为什么仍能追加 localIndices？</summary>

`const` 限制 `Submit` 改变自身成员。成员是对外部容器的引用，容器本身没有变为 `const`。

</details>

**对照阅读**　[16 compose_transport_manager.cpp](#f16) · [18 multi_device_transport_manager.cpp](#f18) · [43 compose_transport_manager_test.cpp](#f43)

---

<a id="f16"></a>

## 16　compose_transport_manager.cpp

**把通用输入翻译成某个协议的输入**　协议、选卡与通道 · 修改 · +124 / −48

`src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp) · [回到目录](#文件索引)

建议先读第 2、3、12、20 段串起单卡投影，再读登记与批量。`Compose` 决定协议，`MultiDevice` 决定物理卡。两次分组使用不同的键。

**1　头文件体现了哪些类还存在**　[新 L20–34](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L20) / [旧 L20–34](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L20)

加入 `multi_device_transport_manager.h`，删除 `URMA` 专用代理依赖。`RDMA` 代理头只是移动位置，下面的 `RDMA` 专用分支依旧存在。

**2　分叉条件从身份换成设备数量策略**　[新 L152–160](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L152) / [旧 L152–159](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L152)

> 新 L155 `singlePhyId_ = UINT32_MAX;`

进入 `URMA` 分支先清 `singlePhyId_`。要求管理所有可见卡时构造 `MultiDevice`，否则构造普通 `DeviceUrma`。即使 `Provider` 当前只见一张卡，仍先经过多卡管理器。

**3　为什么要等 OpenDevice 成功**　[新 L202–210](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L202) / [旧 L201–206](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L201)

> 新 L207 `std::static_pointer_cast<device::DeviceUrmaTransportManager>(transportManager)->GetPhysicalDeviceId();`

打开后才有实际物理号。前面的构造分支已经决定这是普通单卡对象，因此此处可做 `static_pointer_cast`。这个值后来同时用于导出自身卡号和筛选对端卡。

**4　关闭失败时为什么提前返回**　[新 L279–293](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L279) / [旧 L275–281](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L275)

> 新 L282 `if (finalRet != BM_OK && options_.standalone) {`

逐协议关闭后，如果独立模式有失败就保留子对象和外层记录，交给实体决定保活。正常路径清 `transports_`、物理号、注册表及协议缓存。这里保留引用不能理解成所有已关设备都能恢复工作。

**5　锁向前移动的原因**　[新 L297–303](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L297) / [旧 L285–290](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L285)

> 新 L300 `std::unique_lock<std::mutex> uniqueLock{mrsMutex_};`

以前接近写 `mrs_` 时才锁。现在先锁，再调用各协议的注册、失败回滚以及本地记账。另一个反注册线程不会只看到底层成功一半的中间状态。代价是锁覆盖的工作更多。

**6　try_emplace 返回什么**　[新 L318–327](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L318) / [旧 L305–313](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L305)

> 新 L321 `auto [it, inserted] = mrs_.try_emplace(mr.addr, ComposeMemoryRegion{mr.flags});`

[`it`, `inserted`] 里 `it` 指向最终条目，`inserted` 表示是否新建。成功注册同一地址两次，第一次 `references` 为 1，第二次加成 2。子对象注册仍然会被调用，底层也有自己的登记。

**7　用同一份 flags 决定撤销范围**　[新 L335–341](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L335) / [旧 L321–327](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L321)

> 新 L338 `if ((pos->second.flags & REG_MR_FLAG_HOST_ONLY) != 0U && (protocol & HOST_PROTOCOL) == 0U) {`

`pos` 已经定位到该地址，直接读 `pos`->`second.flags`。仅供 `Host` 使用的区域在注册时跳过设备协议，反注册也必须跳过相同对象。

**8　两次注册，一次释放**　[新 L344–352](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L344) / [旧 L330–336](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L330)

> 新 L348 `mrs_.erase(pos);`

先执行各子管理器的反注册。只有全部成功才执行前置递减。2 变 1 保留外层记录，1 变 0 才 `erase`。若某个子对象报错，不能把整次撤销记成完成。

**9　保活用或，pending 用和**　[新 L361–387](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L361) / [旧 L345–350](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L345)

> 新 L367 `if (manager && manager->RetainsRegistration(addr)) {`

若子管理器 `A` 回 `false`、`B` 回 `true`，`RetainsRegistration` 结果为 `true`。同线程在两者的 `pending` 分别为 1、2，则 `CurrentThreadPendingCount` 为 3。查询针对调用线程，不是全机任务总数。

**10　为什么移除 options 的副本**　[新 L432–445](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L432) / [旧 L395–409](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L395)

> 新 L442 `for (const auto &item : param.options) {`

只读遍历 `param.options` 并为每个协议重建 `info`，避免复制整张含 `Key` 的映射。增加 `Result` 是为了把候选卡解析或选择错误交回上层。

**11　为什么 std::move(tmp)**　[新 L462–468](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L462) / [旧 L426–432](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L426)

> 新 L465 `info.memKeys.emplace_back(std::move(tmp));`

`tmp` 已经包含本协议拆出的 `Key`，后面不用其原内容。将可移动的 `vector` 交给 `info.memKeys`，减少复制变长载荷的开销。

**12　Proxy 单卡如何处理远端八张卡**　[新 L471–486](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L471) / [旧 L435–442](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L435)

> 新 L475 `auto ret = MultiDeviceTransportManager::ProjectPeerCard(options_.rankId, singlePhyId_,`

三个门槛同时成立才调用 `ProjectPeerCard`。物理号有效，当前是 `Device` `URMA`，且对方不是自己。成功后 `info` 只描述被选远端卡，失败则立即返回。普通单卡对端由 `ProjectPeerCard` 直接放行。

**13　第一次 Prepare 的错误边界**　[新 L492–501](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L492) / [旧 L448–454](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L448)

> 新 L495 `ret = GetTransportPrepareOptions(options, protocol, transportOptions);`

先构造本协议的参数。如果拿不到合法卡对就返回，不能让该 `manager` 用半成品建通道。这里也没有对先前处理的其他协议作整体事务回滚的承诺。

**14　动态可用掩码**　[新 L570–586](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L570) / [旧 L523–528](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L523)

> 新 L577 `if ((protocol & candidates) != 0U && manager) {`

假设 `candidates` 为 0110，底层报告 1010，交集为 0010。对所有相关 `manager` 的交集再按位或。不同协议的候选互不覆盖，未请求的位不会泄入返回值。

**15　统一批次结果**　[新 L792–812](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L792) / [旧 L734–736](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L734)

> 新 L804 `localIndices.insert(localIndices.end(), local.begin(), local.end());`

每个子管理器先写局部容器。成功才把 `local` 下标追加，把同一 `rank` 对的未注册下标按向量追加，把待同步 `rank` 用集合 `merge` 去重。基线就已经追加向量，本次把逻辑提取出来共用。

**15·2　选出 rank 能用的设备协议**　[新 L813–825](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L813) / [旧 L737–739](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L737)

> 新 L816 `if ((transport.first & DEVICE_PROTOCOL) != 0U) {`

按 `GetRankTransports` 的既有顺序返回第一个带 `DEVICE_PROTOCOL` 位的二元组。未找到时返回空结果，调用者检查指针。这里不做物理卡号匹配。

**16　先读懂 groupedTransfers 的类型**　[新 L827–833](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L827) / [旧 L741–747](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L741)

> 新 L830 `std::map<uint32_t, std::pair<TransManagerPtr, RankGroupMap>> groupedTransfers;`

外层 `map` 的键是协议掩码，值的第一项是管理器，第二项是 `rank` 对到原数组下标的映射。`TransManagerPtr` 是共享指针别名，替换拼写没有引入一次额外构造。

**17　先按协议分组，再提交**　[新 L841–867](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L841) / [旧 L755–795](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L755)

> 新 L850 `auto &groupedTransfer = groupedTransfers[protocol];`

用远端 `rank` 选设备协议。无可用 `manager` 就在组装阶段报错。有则把原索引收进 `groupedTransfers`。循环调用 `TransportBatch::Submit`，内部若恰好是 `MultiDevice`，还会按本地卡拆一次。

**18　为什么同步也改**　[新 L884–899](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L884) / [旧 L812–830](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L812)

> 新 L889 `auto [protocol, manager] = GetRankDeviceTransport(rankId);`

提交给哪个协议，完成时就要找到对应管理器。这里同样用 `GetRankDeviceTransport`，将多个 `rank` 聚成集合交给 `SynchronizeRanks`。若两个函数各自维护挑选规则，就容易在多协议场景下选出不同对象。

**19　后续 Update 同样先投影**　[新 L915–926](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L915) / [旧 L846–854](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L846)

> 新 L918 `auto ret = GetTransportPrepareOptions(options, protocol, transportOptions);`

切片 `Key` 往往在更新阶段才出现。如果只改 `Prepare`，更新就可能把八份 `Key` 一起交给单卡。因此复用参数转换并传播错误。

**20　导出自己的卡号给对端**　[新 L937–947](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L937) / [旧 L865–871](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L865)

> 新 L941 `if (singlePhyId_ != UINT32_MAX) {`

先从子对象取得端点，再用缓存的 `singlePhyId_` 覆盖有效字段。`Provider` 的多卡信息由其自身编码，这里不能再把空哨兵写进去。回看第 3、12 段，形成双向对应。

<details>
<summary>自测 · 单卡 Proxy 首次 Prepare 成功，后来收到被截断的多卡 Key，单卡的 UpdateRankOptions 会执行吗？</summary>

不会。`GetTransportPrepareOptions` 在 `ProjectPeerCard` 时失败，外层直接返回，未把不完整参数交给该子对象。

</details>

**对照阅读**　[17 compose_transport_manager.h](#f17) · [18 multi_device_transport_manager.cpp](#f18) · [20 device_urma_transport_manager.cpp](#f20) · [43 compose_transport_manager_test.cpp](#f43)

---

<a id="f19"></a>

## 19　multi_device_transport_manager.h

**先在纸上画出三组容器**　协议、选卡与通道 · 新增 · +95 / −0

`src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.h`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.h) · [回到目录](#文件索引)

看实现前先区分三类下标。`cards_`[`i`] 找本地卡，`routes_`[`rank`] 找这名对端要用的本地下标 `i`，`registrations_`[`addr`].`bindings`[`i`] 找该地址在这张卡上的登记状态。

**1　从对外接口找调用方**　[新 L1–32](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.h#L1)

> 新 L29 `bool SupportsHbmSwap() const override`

`final` 限制继续派生，`override` 要求和基类签名一致。静态 `ProjectPeerCard` 让单卡 `Compose` 复用匹配算法，无需为了选远端而真的打开一组本地卡。`SupportsHbmSwap` 明确返回 `false`。

**1·2　同一套对外协议**　[新 L33–54](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.h#L33)

> 新 L42 `Result ConnectRank(uint32_t rankId) override;`

外部按 `rank` 调 `Prepare`、`ConnectRank`、读写和同步。单 `rank` 读写可以共用 `Dispatch`。跨 `rank` 的批次则必须自己拆分，输出原下标、未注册组和待同步集合。

**1·3　一张卡与一段内存的关系**　[新 L55–75](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.h#L55)

> 新 L70 `struct Registration {`

`Card` 有物理号、逻辑号、上下文和子管理器。`Binding` 用两个布尔量分别记录本层是否建立了 `HAL` 映射、子层是否仍有登记。`Registration` 保存一次区域描述、逻辑引用数和逐卡 `Binding`。

**1·4　两种回滚看参数就能区分**　[新 L76–86](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.h#L76)

> 新 L80 `void RollbackPreparedCardsLocked(const std::vector<HybmTransPrepareOptions> &groups, size_t preparedCount) const;`

注册回滚传 `failedIndex`，失败卡也可能已经映射。准备连接回滚传 `preparedCount`，只覆盖已成功返回的前缀。模板 `Dispatch` 让调用者传成员函数和不同实参。

**1·5　共用的锁保护什么**　[新 L87–95](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.h#L87)

> 新 L90 `std::vector<Card> cards_;`

`mutex_` 保护 `cards_`、地址表和路由等共享状态。`shared_lock` 用来取得目标快照，`unique_lock` 修改表。是否持锁执行子调用要逐个函数观察。

<details>
<summary>自测 · 物理号为 2、本地下标为 1、对端 rank 为 0 时，routes_ 存什么？</summary>

`routes_[0]` = 1。以 1 查 `cards_` 才拿到 `phyId` 为 2 的对象。若直接拿 2 当下标，很可能选到另一张卡。

</details>

**对照阅读**　[18 multi_device_transport_manager.cpp](#f18) · [16 compose_transport_manager.cpp](#f16) · [21 device_urma_transport_manager.h](#f21)

---

<a id="f18"></a>

## 18　multi_device_transport_manager.cpp

**823 行多卡实现，从两张表推回每个函数**　协议、选卡与通道 · 新增 · +823 / −0

`src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp) · [回到目录](#文件索引)

先读 489–600 行，看一条路由怎样出现，再读 643–660 行看它怎样被消费。第二遍单看 242–378 行，在纸上为每张卡画 `mapped` 和 `registered` 两格。第三遍把端点、`Key`、批量和关闭接回去。

### 在纸上跑两层 for 循环

从 Provider 1 看 Proxy 0。本地 cards_ 的物理号按序为 [1,2,5]，远端只有 [2]。假设三对都满足 CanConnectPeer。i、j 都是下标。

```
 501      const bool localFirst = count == 1 || (remote.size() > 1 && localRank < rank);
 502      size_t first = SIZE_MAX;
 503      for (size_t i = 0; i < count; ++i) {
 504          for (size_t j = 0; j < remote.size(); ++j) {
 505              if (local[i].manager && !local[i].manager->CanConnectPeer(remote[j].privateData)) {
 506                  continue;
 507              }
 508              if (local[i].phyId == remote[j].privateData.phyDevId) {
 509                  common.emplace_back(i, j);
 510              }
 511              const auto primary = localFirst ? i : j;
 512              if (primary < first) {
 513                  first = primary;
 514                  fallback.clear();
 515              }
 516              if (primary == first) {
 517                  fallback.emplace_back(i, j);
 518              }
 519          }
 520      }
 521      if (fallback.empty()) {
 522          BM_LOG_ERROR("no compatible card pair, local=" << localRank << " peer=" << rank);
 523          return BM_NOT_CONNECTED;
 524      }
 525      const auto pair = common.empty() ? fallback[(localFirst ? localRank : rank) % fallback.size()]
 526                                       : common[(localRank + rank) % common.size()];
 527      index = pair.first;
 528      selected = std::move(remote[pair.second]);
 529      return BM_OK;
```

- **L501**　`count`=3，`remote.size()`=1，`localFirst`=`false`。于是 `primary` 取 `j`，始终为 0。
- **i=0，j=0**　物理号 1 和 2 不同。`first` 从 `SIZE_MAX` 变成 0。`fallback` 收到 (0,0)，`common` 仍为空。
- **i=1，j=0**　两个物理号都是 2。`common` 收到 (1,0)，`fallback` 也追加 (1,0)。此时循环仍不会提前结束。
- **i=2，j=0**　物理号 5 和 2 不同。`fallback` 再追加 (2,0)，`common` 仍只有 (1,0)。
- **L525–529**　`common` 非空，(1+0)%1=0，取第 0 对即 (1,0)。`index`=1，`selected` 来自远端下标 0。
- **L569、590、654**　`groups[1]` 收到 `rank` 0 的资料。各卡准备都成功后写 `routes_[0]`=1。真正访问时查 `cards_[1]`，这才得到物理卡 2。
- **反向再验**　`Proxy` 0 以本地 [2]、远端 [1,2,5] 调 `ProjectPeerCard`，得到 (0,1)。只保留远端第 1 份端点及其各段 `Key`。单卡 `Proxy` 自己不维护多卡 `routes_`。

### 逐段对照

**1　先分清两种线上的数据**　[新 L1–35](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L1)

> 新 L28 `constexpr uint64_t CARD_LIST = 0x4D46434152445301ULL;`

`CARD_LIST` 是端点向量首字的格式标记。`Endpoint` 记录 `phyId`、紧跟在头之后的端点载荷长度 `words`、`nic`、`ip`。内存 `Key` 走另一条向量，仅靠顺序和每份长度与端点对应。所有 `pos` 都按 64 位 `word` 计数。

**1·2　守卫保存谁的上下文**　[新 L36–68](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L36)

> 新 L44 `if (previous_ && current_ != previous_) {`

构造时取调用线程原先的 `previous_`。`Switch` 先 `SetCurrentContext`，再 `RefreshCurrentDevice`，任何一步失败就返回 `false`。析构时仅在原上下文非空且与记下的目标不同时尝试恢复，析构没有把恢复错误再返回给调用者。

**1·3　DecodeCards 先还原端点**　[新 L69–94](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L69)

> 新 L69 `bool DecodeCards(const TransportRankPrepareInfo &peer, std::vector<TransportRankPrepareInfo> &cards)`

空向量或首字不匹配就按普通单卡把 `peer` 整体放入。看到标记从 `pos`=1 开始。先验证能读完整个定长头，再检查载荷长度、`nic` 和 `ip` 末字节为零、物理号严格递增。然后复制这一卡的载荷并推进 `pos`。

**1·4　再按相同顺序分内存 Key**　[新 L95–117](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L95)

> 新 L105 `if (words > TRANS_KEY_MAX_WORDS || words > key.keys.size() - pos) {`

每个非空 `Key` 都从 `pos`=0 重新扫。两卡示例 [2,`A`,`B`,1,`C`] 得到卡 0 的 [`A`,`B`] 和卡 1 的 [`C`]。少 `C`、多尾字、单份超过 `TRANS_KEY_MAX_WORDS` 都失败。带 `CARD_LIST` 的列表最终还要求卡数大于 1。

**1·5　工厂和析构分别保证什么**　[新 L118–133](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L118)

> 新 L120 `if ((options.protocol & HYBM_DOP_TYPE_DEVICE_URMA) != 0U) {`

`CreateSingleCardManager` 仅在协议含 `DEVICE_URMA` 时构造单卡实现，后面的静态转换依赖这个约定。析构发现 `opened_` 仍为真会再尝试 `CloseDevice`，显式关闭才能让上层处理返回值。

**1·6　用用户设备号枚举**　[新 L134–162](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L134)

> 新 L134 `Result MultiDeviceTransportManager::OpenDevice(const TransportOptions &options)`

独占锁下先拒绝重复开启。枚举失败或数量为零报错。复制 `options`，关闭 `allVisibleDevices`，再把每个用户设备号 `id` 交给一次单卡 `OpenDevice`。构造不支持就报参数错误，某张卡打开失败则跳过继续。

**1·7　打开成功后还缺两个条件**　[新 L163–180](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L163)

> 新 L168 `if (ctxRet != BM_OK || context == nullptr || logicRet != BM_OK || logic < 0) {`

取实际 `phyId`、当前 `ACL` `context` 和由用户号换来的 `logicId`。上下文或逻辑号不可用会尝试关闭当前和此前已开的卡，清列表并返回错误。因为这些卡若留在列表，将无法可靠切换或映射内存。

**1·8　排序决定了三个地方的次序**　[新 L181–192](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L181)

> 新 L183 `if (cards_.empty()) {`

按物理号升序。例如依次打开 5、1、2，最终 `cards_` 是 [1,2,5]。导出端点、导出内存 `Key`、选卡都沿用这一顺序。没有可用卡时失败，否则缓存首卡 `NIC`，置 `opened_`。

**1·9　遍历助手遇错即停**　[新 L193–207](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L193)

> 新 L194 `Result MultiDeviceTransportManager::ForEachCard(const char *operation, Func visit) const`

`ForEachCard` 切换卡后将 `card` 和下标 `i` 交给 `visit`。任一步失败便停止，因此前面的卡可能已处理，后面的卡还没动。关闭和逆序回滚需要尽量继续，所以没有套用这段循环。

**1·10　CloseDevice 尽量清更多卡**　[新 L208–230](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L208)

> 新 L215 `Result status = ctx.Switch(card.context) ? card.manager->CloseDevice() : BM_ERROR;`

逐卡切换并调用子对象 `CloseDevice`。某卡失败记录错误并跳过对它的映射释放，其他卡仍尝试。成功卡的子登记已经由 `CloseDevice` 处理，先把 `registered` 清零，再释放本层拥有的映射。

**1·11　什么时候允许清空所有表**　[新 L231–241](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L231)

> 新 L234 `registrations_.clear();`

只要有错误就返回 `BM_ERROR`，保留容器和尚未清理的状态。全部完成后才清 `registrations_`、`routes_`、`cards_`、`nic_` 并重置 `opened_`。失败保留的容器中可能包含已经关闭的卡。

**1·12　Binding::Register 两步可能只完成一步**　[新 L242–260](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L242)

`mapHost` 为真时用 `HVA`、`size`、`logicId` 调 `HalHostRegister`，成功置 `mapped` 并填入按值传递的 `region.deviceVa`。再调子管理器注册。即便返回失败，若子层仍保有记录，`registered` 也必须置真，方便后续撤销。

**1·13　Binding::Release 先撤登记再撤映射**　[新 L261–283](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L261)

> 新 L263 `if (registered) {`

先处理 `registered`，失败马上返回避免把子层还用着的地址拆掉。成功改为 `false` 再处理 `mapped`。若第二步失败，状态为 `true` / `false`（按 `mapped`、`registered` 顺序），重试只需解映射。

**1·14　回滚为什么从 failedIndex + 1 起步**　[新 L284–298](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L284)

> 新 L289 `for (size_t idx = failedIndex + 1; idx > 0; --idx) {`

假设第 2 张卡失败，下标为 1。`idx` 从 2 到 1，`i`=`idx`-1 依次为 1、0。包括失败卡，且 `size_t` 不需减到负数。有一张失败就把 `released` 记为 `false`，仍尝试其余卡。

**1·15　重复登记和冲突如何区别**　[新 L299–319](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L299)

> 新 L310 `if (!entry.references || old.size != mr.size || old.flags != mr.flags || old.access != mr.access ||`

`try_emplace` 以 `addr` 为键。旧条目只有 `references` 非零，且 `size`、`flags`、`access`、`deviceVa` 都一致才递增后直接成功。地址相同而长度不同会报错。零引用的残留记录也不能拿来复用。

**1·16　谁负责把主机地址转成设备地址**　[新 L320–327](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L320)

> 新 L322 `bool mapHost = (mr.flags & REG_MR_FLAG_DRAM) && !mr.deviceVa;`

`DRAM` 且没有显式 `deviceVa` 时通常逐卡建立映射。只有一张卡、逻辑号与初始化卡一致、已有有效转换时可复用。`TransformVa` 返回 0 或 `HVM_INVALID_VA` 都视为无可用映射。

**1·17　注册失败时表里发生什么**　[新 L328–348](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L328)

> 新 L337 `entry.references = 0;`

每卡切上下文再登记。第一次失败将 `references` 改为 0，回滚含本卡的前缀。全部撤销才 `erase`，反之保留。这个 0 表示没有成功用户，但清理责任还在。

**1·18　正常注销也能重试**　[新 L349–368](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L349)

不存在直接成功。引用从 2 减成 1 时不触碰设备。最后一次置 0 并逐卡 `Release`，全部成功才删表。上次失败留下的 0 再次调用也会进入清理分支。

**1·19　两个看似相似的查询**　[新 L369–380](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L369)

> 新 L372 `return !cards_.empty() && cards_.front().manager->QueryHasRegistered(addr, size);`

`QueryHasRegistered`(`addr`,`size`) 用首卡判断区间覆盖。`RetainsRegistration`(`addr`) 只检查本层精确起始地址是否还在表里。部分回滚后首卡可能已无登记，而本层仍有待释放资源。

**1·20　GetNic 返回的引用来自哪里**　[新 L381–390](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L381)

> 新 L388 `return (cards_.empty() || !cards_.front().manager) ? empty : cards_.front().manager->GetNic();`

优先返回已缓存字符串，未缓存则看首卡。无卡或无管理器时返回静态空串，避免返回一个临时字符串的引用。单个 `NIC` 字符串无法表达所有端点，所以还需要下面的载荷。

**1·21　端点导出的三种情况**　[新 L391–405](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L391)

> 新 L405 `words.push_back(CARD_LIST);`

无卡返回空对象。一张卡沿用原载荷并补 `phyDevId`。多张卡先写首卡物理号和 `CARD_LIST`，再逐卡追加。单卡对端因此无需伪造只有一项的多卡包。

**1·22　每个端点头怎么写**　[新 L406–419](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L406)

> 新 L414 `std::memcpy(words.data() + offset, &desc, sizeof(desc));`

`desc` 初始化时数组置零，`nic` 最多复制容量减一，`ip` 按固定大小复制。记住旧长度 `offset`，扩容后再按新 `data()` 写头，最后追加该卡端点数据。`DecodeCards` 以同样单位反向读。

**1·23　QueryMemoryKey 如何拼接**　[新 L420–441](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L420)

> 新 L430 `auto ret = card.manager->QueryMemoryKey(addr, part);`

先清调用方输出。逐卡取得 `part`，多卡时先写 `WordCount`，再追加内容。三卡长度 2、1、2 会产生 [2,`A`,`B`,1,`C`,2,`D`,`E`]。中途失败可能已有前缀，调用者必须看返回码。

**1·24　UpdateMemoryKey 怎么原地修改**　[新 L442–466](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L442)

> 新 L449 `cards_.front().manager->UpdateMemoryKey(key, addr);`

一张卡直接转发。多卡先验证下一份长度没有超过剩余空间，再切出一份交子对象更新并写回。函数返回 `void`，遇到坏长度会记错返回，之前已写回的部分没有统一回滚。

**1·25　两个公共入口共用实现**　[新 L467–476](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L467)

> 新 L472 `Result MultiDeviceTransportManager::UpdateRankOptions(const HybmTransPrepareOptions &options)`

`Prepare` 传 `false`，`UpdateRankOptions` 传 `true`。两者都要完成同一套选卡与路由提交，区别在循环里调用每张卡的哪个函数。

**1·26　单卡也能借用匹配逻辑**　[新 L477–488](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L477)

`ProjectPeerCard` 检查远端标记，普通描述直接返回。多卡描述则用本端 `phyId` 和 `manager` 临时构造一张 `Card`，`count`=1，`peer` 同时当输入与输出。下一段先解出独立的 `remote` 变量，末尾才覆盖 `peer`。

**1·27　匹配函数有两个输出**　[新 L489–500](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L489)

> 新 L491 `size_t &index, TransportRankPrepareInfo &selected)`

`index` 要交本地 `cards_` 使用，`selected` 是从远端挑出的一份端点和对应的各段 `Key`。解码失败返回 `BM_INVALID_PARAM`，和解码正确但无可连接卡对的 `BM_NOT_CONNECTED` 可以区分。

**1·28　先过滤，再找同物理号**　[新 L501–510](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L501)

> 新 L505 `if (local[i].manager && !local[i].manager->CanConnectPeer(remote[j].privateData)) {`

外层 `i` 遍历本地，内层 `j` 遍历远端。`CanConnectPeer` 为 `false` 的卡对直接跳过，哪怕物理号相同。`Proxy` 本地 [2]、对面 [1,2,5] 且全兼容时，`common` 只有 (0,1)。`localFirst` 决定备用候选以哪侧为主。

**1·29　fallback 为什么会 clear**　[新 L511–520](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L511)

> 新 L514 `fallback.clear();`

单卡对多卡时固定单卡侧，双方多卡时以小 `rank` 侧为主。`primary` 是主侧下标。出现更小的可用下标就清掉此前较大下标的候选，等于最小值才追加。若主侧卡 0 全不通，卡 1 可以成为第一张可用卡。

**1·30　模运算选择哪一对**　[新 L521–531](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L521)

> 新 L527 `index = pair.first;`

无候选报未连接。有同号时用双方 `rank` 之和取模，否则用主侧 `rank` 取模。例中 `Proxy` 得到 `index`=0、远端第 1 项。反向 `Provider` 得到 `index`=1、远端第 0 项。双方都选物理号 2，本地下标却不同。

**1·31　准备失败只撤销哪些 rank**　[新 L532–554](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L532)

> 新 L541 `newlyPrepared.push_back(rank);`

遍历 [0,`preparedCount`) 中已成功的卡。对照旧 `routes_`，此前没有或原来走别卡才列为 `newlyPrepared`。原本就在该卡的不删。这里不恢复同卡已更新的全部内部资料，也不对失败卡做整体快照恢复。

**1·32　第一轮只分组**　[新 L555–570](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L555)

> 新 L569 `groups[index].options.emplace(rank, std::move(selected));`

独占锁下建与 `cards_` 等长的 `groups`，跳过自己。逐 `rank` 选卡，把精简后的 `selected` 放进 `groups`[`index`].`options`。若此时发现某个坏载荷，子卡尚未开始本轮 `Prepare`。

**1·33　第二轮逐卡准备**　[新 L571–582](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L571)

> 新 L577 `if (ret != BM_OK) {`

即便某卡这一轮分组为空也会进入调用。若 `i`=2 失败，回滚已完成的 0、1，返回原错误。到此还没有把新路由写入 `routes_`。

**1·34　第三轮发布路由并清旧卡**　[新 L583–602](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L583)

> 新 L588 `staleOnOldCards[old->second].push_back(rank);`

假设旧 `routes_[0]`=0，新选 `i`=1。记录 `staleOnOldCards[0]` 含 `rank` 0，再写 `routes_[0]`=1，最后通知旧卡移除。旧卡清理失败只告警。循环只更新本轮出现的 `rank`，缺席者要靠显式 `RemoveRanks` 删除。

**1·35　移除前先拍下目标**　[新 L603–615](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L603)

> 新 L605 `std::vector<std::tuple<uint32_t, size_t, Card>> targets;`

读锁内把 `rank`、旧下标和 `Card` 一起保存。无路由的 `rank` 被略过。`Card` 里复制了共享指针，离开锁后可以调用子对象，无需继续引用 `vector` 内部元素。

**1·36　锁外移除，逐个记结果**　[新 L616–630](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L616)

> 新 L620 `const auto ret = ctx.Switch(card.context) ? card.manager->RemoveRanks({rank}) : BM_ERROR;`

每个目标单独切换并调用 `RemoveRanks`({`rank`})。遇错记第一个错误并继续，成功的才加入 `removed`。因此一个批次里可能部分成功，不能一律清空路由。

**1·37　写锁下再次核对**　[新 L631–642](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L631)

> 新 L634 `auto it = routes_.find(rank);`

旧下标为 0，锁外执行期间若 `routes_`[`rank`] 已改成 1，条件不成立，新路由保留。这里只比较下标，没有检测先移走又回到相同下标的版本变化。

**1·38　把模板还原成普通调用**　[新 L643–662](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L643)

> 新 L660 `return std::invoke(func, *card.manager, rank, args...);`

`Dispatch` 读锁内查 `routes_` 并复制目标卡，锁外切上下文。以 `WriteRemote` 为例，`std::invoke` 等价于在选中的 `manager` 上调用 `WriteRemote`(`rank`,`lAddr`,`rAddr`,`size`)。缺路由和切卡失败返回不同错误。

**1·39　查询连接状态时的差别**　[新 L663–680](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L663)

> 新 L669 `if (it == routes_.end()) {`

和 `Dispatch` 一样先查表再切卡，但返回类型是协议向量。缺路由或切换失败都返回空向量。存在路由只说明选了卡，实际连接状态还要问子管理器。

**1·40　当前线程有多少未完成任务**　[新 L681–690](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L681)

> 新 L684 `size_t count = 0;`

把各卡管理器对调用线程报告的计数累加。这里按线程统计，不能据此证明另一个线程也已结束所有读写。

**1·41　六种单 rank 调用**　[新 L691–720](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L691)

> 新 L693 `return Dispatch(rankId, __func__, &TransportManager::ConnectRank);`

`ConnectRank` 只传目标，读写再传本地地址、远端地址、长度，同步与异步选不同成员函数。`Synchronize` 同样按目标走 `Dispatch`。选卡已经在准备阶段完成，发起 `IO` 时不会重跑两重选择循环。

**1·42　多 rank 同步先去重分卡**　[新 L721–746](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L721)

> 新 L732 `auto it = routes_.find(rank);`

输入为空成功。按 `routes_` 把 `rank` 分到各卡的 `set`。缺路由记 `BM_NOT_CONNECTED`，继续为其余目标建组。例如 3、4 走卡 0，7 丢失，仍要等卡 0 的 {3,4}。

**1·43　不因一张卡出错而放弃等待**　[新 L747–760](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L747)

> 新 L749 `const auto ret = ctx.Switch(card.context) ? card.manager->SynchronizeRanks(ranks) : BM_ERROR;`

锁外切换并逐卡调用 `SynchronizeRanks`。第一次错误保留，后续卡仍尝试。这样已提交的工作仍有机会完成。

**1·44　单目标批量读写**　[新 L761–770](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L761)

> 新 L763 `return Dispatch(rankId, __func__, &TransportManager::WriteRemoteBatchAsync, descriptor);`

`descriptor` 包含多笔拷贝，但目标 `rank` 唯一，一次 `Dispatch` 即可。下一函数的 `groupMap` 才需要考虑多个目标。

**1·45　跨目标批量的输入约束**　[新 L771–792](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L771)

> 新 L781 `if (cards_.empty()) {`

先清三个输出容器。假设本端 1，(1,3) 和 (4,1) 取另一端 3、4，(2,3) 不含 1 直接报 `BM_INVALID_PARAM`。无卡返回 `BM_NOT_INITIALIZED`。

**1·46　锁内生成每张卡的工作单**　[新 L793–805](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L793)

> 新 L801 `targets.reserve(groups.size());`

自拷贝 (1,1) 约定放第 0 张卡。其他目标缺路由返回 `BM_NOT_CONNECTED`。`groups` 的第一层按本地下标，第二层保留原 `rank` 对与原输入下标。把每组连同 `Card` 移入 `targets` 后释放锁。

**1·47　第三组提交失败，前两组怎么办**　[新 L806–823](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L806)

> 新 L813 `const auto syncRet = SynchronizeRanks(batchRanks);`

每次 `Submit` 合并成功组的结果。后续出错时对已汇入 `batchRanks` 的目标做同步，清该集合，返回原始提交错误。同步错误另记日志。代码没有撤回已经写入的数据，也没有在此清空另外两个输出容器。

<details>
<summary>自测 · 卡 0 注册成功，卡 1 映射成功但注册失败且未残留，卡 1 解映射又失败。最终哪些状态必须留住？</summary>

回滚仍尝试撤销卡 0。若卡 0 清理成功，两位都为 `false`。卡 1 为 `mapped`=`true`、`registered`=`false`。整条记录 `references`=0 仍留表，`RetainsRegistration` 为 `true`，重试注销时还要处理卡 1。

</details>

**对照阅读**　[19 multi_device_transport_manager.h](#f19) · [16 compose_transport_manager.cpp](#f16) · [20 device_urma_transport_manager.cpp](#f20) · [43 compose_transport_manager_test.cpp](#f43)

---

<a id="f21"></a>

## 21　device_urma_transport_manager.h

**一张卡需要暴露哪些操作**　协议、选卡与通道 · 修改 · +6 / −16

`src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h) · [回到目录](#文件索引)

把这份头文件当作调用点迁移表。原来必须拿到 `DeviceUrma` 具体类型才能设置的东西，现在通过通用的配置、内存区域和虚函数进入。

**1　对外入口的替换**　[新 L80–93](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L80) / [旧 L80–97](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L80)

> 新 L84 `size_t CurrentThreadPendingCount() override;`

`OpenDeviceOnUserDevice` 的设备号进 `TransportOptions`。`RegisterMappedHostMemory` 的额外地址进 `region`。`CanConnectPeer`、`CurrentThreadPendingCount`、`RetainsRegistration` 可经基类调用。专用等待与被动模式开关一起退出。

**2　Prepare 只保留通用签名**　[新 L113–118](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L113) / [旧 L117–123](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L117)

> 旧 L120 `Result Prepare(const HybmTransPrepareOptions &options, uint16_t channelPort);`

调用方只交 `HybmTransPrepareOptions`。连接双方从 `rank` 得出端口，不用控制服务再传一份。

**3　减去内部转接层**　[新 L297–302](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L297) / [旧 L302–308](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L302)

> 旧 L305 `Result RegisterMemoryRegionLocked(const TransportMemoryRegion &mr, uint64_t deviceVa);`

两个注册入口合一以后，不再需要额外接收 `deviceVa` 的 `RegisterMemoryRegionLocked`。锁仍在公共入口获取。

**4　三处参数要同时消失**　[新 L320–330](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L320) / [旧 L326–337](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L326)

> 新 L325 `HcommChannelDesc BuildPeerChannelDesc(uint32_t peerRank, const UrmaHostEndpointDesc &peer) const;`

沿 `PreparePeerChannelsLocked` → `CreatePeerChannelsLocked` → `BuildPeerChannelDesc` 追踪。前两处保留用于回滚的 `pendingRanks`，描述符在最后一处自己决定端口。

**5　删除被动开关**　[新 L423–428](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L423) / [旧 L430–436](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L430)

> 旧 L433 `bool passive_{false};`

后续初始化内核、分配通知池、发起单笔和批量 `IO` 都不能再根据 `passive_` 走捷径。改动并未删除所有独立场景限制。

**6　设备身份只保留必要成员**　[新 L430–435](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L430) / [旧 L438–445](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L438)

> 旧 L441 `uint32_t userDeviceId_{0};`

去掉重复保存的用户号和逻辑号。用户号用于开卡与拓扑初始化，执行期逻辑号由 `topoManager_` 给出，物理号仍要导出用于选卡。

<details>
<summary>自测 · 删除 passive_ 以后还保留 standalone_ 做什么？</summary>

它仍决定设备选择、端口算法、`Key` 实际长度以及部分功能限制。是否独立部署和能否主动发起 `IO` 是两个问题。

</details>

**对照阅读**　[20 device_urma_transport_manager.cpp](#f20) · [32 hybm_transport_manager.h](#f32) · [14 hybm_transport_common.h](#f14)

---

<a id="f20"></a>

## 20　device_urma_transport_manager.cpp

**单卡如何判断候选、建通道、等待和提交**　协议、选卡与通道 · 修改 · +65 / −151

`src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp) · [回到目录](#文件索引)

`MultiDevice` 把目标缩到一张卡以后，真正操作 `HCOMM` 的是这里。读时把端点筛选 `CanConnectPeer`、准备阶段的建通道、`ConnectRank` 的等待分成三步。

### 一个条件不满足，为什么没有继续清理

下面是关联的原有代码，位置在本版 RemoveRanks 内，不属于新增差异。设本地尚有一笔针对 rank 1 的任务。

```
2187      if (standalone_) {
2188          for (auto rank : removedRanks) {
2189              BeginRankDrain(rank);
2190              if (!IsRankDrained(rank)) {
2191                  BM_LOG_ERROR("device_urma rank still has pending transfers, rank=" << rank);
2192                  return BM_ERROR;
2193              }
2194          }
2195      } else {
2196          MarkRanksFaulted(removedRanks);
2197          HybmStreamManager::AbortAllThreadAclStreams();
2198      }
2199  
2200      std::lock_guard<std::shared_mutex> guard(mutex_);
2201      Result finalRet = BM_OK;
2202      for (auto rankId : removedRanks) {
2203          BM_LOG_INFO("device_urma RemoveRanks calling RemoveRankLocked, rankId: " << rankId);
2204          auto ret = RemoveRankLocked(rankId);
2205          if (ret != BM_OK) {
```

- **L2187–2189**　独立模式执行 `BeginRankDrain`(1)，开始阻止新的相关提交。
- **L2190–2192**　`IsRankDrained`(1) 为假，这次调用立即返回 `BM_ERROR`。此处没有循环等到 `pending` 清零，也不会进入后面的 `RemoveRankLocked`。
- **返回到上层**　第 18 号文件不会把失败的目标记入 `removed`。第 6 号文件的池路径随后提前返回，不会照常清掉该 `rank` 的所有资料。
- **另一条时间线**　第 35 号文件的服务端用 `pendingLeaves_` 等待 `peer` 的 `REMOVE` 结果，达到截止时间可结束等待。这个计时器不会替单卡完成那笔 `IO`。

### 逐段对照

**1　看见常量先找两个使用点**　[新 L61–67](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L61) / [旧 L61–66](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L61)

> 新 L64 `constexpr uint32_t STANDALONE_PORT_BASE = 60001;`

60001 同时参与打开阶段的端口上界校验和建通道时的端口计算。若只调整计算点，边界判断就可能失配。

**2　匹配失败为什么只打 DEBUG**　[新 L298–304](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L298) / [旧 L297–303](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L297)

选卡会主动试探多组端点。匹配数不为一可能只是淘汰一个候选。这里只降低日志等级，解析失败仍会阻止该候选进入匹配结果。

**3　复用查设备过程**　[新 L480–492](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L480) / [旧 L479–518](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L479)

> 新 L483 `auto ret = InitLocalDeviceInfo(phyDeviceId_, sdid_, serverId_, superPodId_, &userId);`

原来的多次查询收拢到 `InitLocalDeviceInfo`。前四个输出落在成员里，额外的 `userId` 在栈上给后续拓扑初始化使用。公共查询失败立即返回。

**4　只有一个端点也要有内核**　[新 L682–688](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L682) / [旧 L708–714](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L708)

> 新 L685 `ret = EnsureDeviceKernelLoadedLocked();`

旧被动服务端可以跳过 `EnsureDeviceKernelLoadedLocked`。现在 `Provider` 也可主动读写，单端点路径同样要确保内核就绪。`Ensure` 的语义允许复用已加载资源。

**5　多端点做相同处理**　[新 L713–719](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L713) / [旧 L739–745](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L739)

> 新 L716 `ret = EnsureDeviceKernelLoadedLocked();`

`CreateEndpointsAndInitResourcesLocked` 是复数版本。这里的多个端点仍可能属于同一张卡，和外层枚举多张设备是两个层次。

**6　独立性什么时候确定**　[新 L778–783](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L778) / [旧 L804–816](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L804)

> 旧 L810 `standalone_ = true;`

删除额外的 `EnableStandaloneLifecycle`。以后在 `OpenDevice` 一次读取 `options.standalone`，避免对象打开前后还要另调一次 `setter`。

**7　用户设备号如何传进去**　[新 L791–793](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L791) / [旧 L824–841](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L824)

> 旧 L827 `Result DeviceUrmaTransportManager::OpenDeviceOnUserDevice(const TransportOptions &options, uint32_t userDeviceId)`

旧 `OpenDeviceOnUserDevice` 接单独参数，负责选择设备和刷新当前状态。现在多卡循环每次设置 `single.deviceId` 再走普通 `OpenDevice`。

**7·2　旧等待路径等什么**　[新 L794–796](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L794) / [旧 L842–884](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L842)

> 旧 L842 `Result DeviceUrmaTransportManager::WaitRankReady(uint32_t rankId, std::chrono::milliseconds timeout)`

旧 `WaitRankReady` 定时轮询，关注首个通道以及等待期间是否被替换。新路径组装目标的所有有效 `lane`，交 `WaitForChannelsReady`。旧函数中的轮询间隔不能直接套到新实现。

**8　CanConnectPeer 如何排除歧义**　[新 L815–829](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L815) / [旧 L903–914](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L903)

> 新 L825 `return desc.localId == localId && (desc.remoteId == peer.localId || desc.remoteId == -1);`

先要求对象已开、无清理失败、存在端点。按拓扑 `localId` 解析出对端且协议相同。再数本地同时满足 `localId` 一致和 `remoteId` 匹配或为 -1 的项。必须恰好 1 条。精确项与通配项都命中时，2 条也失败。

**9　对象级清理检查移除**　[新 L834–839](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L834) / [旧 L919–931](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L919)

> 旧 L922 `bool DeviceUrmaTransportManager::CleanupComplete() const`

旧 `CleanupComplete` 综合检查多个资源指针与容器。现在关设备的返回值决定外层能否继续释放，某块地址是否残留另有 `RetainsRegistration`(`addr`) 判断。

**10　独立开卡如何做边界检查**　[新 L857–879](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L857) / [旧 L949–954](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L949)

> 新 L862 `if (options.rankCount > UINT16_MAX - STANDALONE_PORT_BASE + 1) {`

`uint16_t` 最大值 65535。65535−60001+1=5535，`rankCount` 超过 5535 直接拒绝。随后按用户设备号 `SetDevice` 并刷新 `HCOMM`，成功后才查拓扑。非独立跳过这一段。

**11　为什么准备通知池**　[新 L885–891](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L885) / [旧 L960–966](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L960)

> 新 L888 `ret = InitNotifyPoolLocked();`

去掉 `passive_` 短路后调用 `InitNotifyPoolLocked`。允许主动提交的对象也需要完成通知资源。失败路径要依赖后续清理，不能仅凭端点已建就当作已打开。

**12　完成上下文从哪条流取**　[新 L935–941](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L935) / [旧 L1010–1016](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1010)

> 新 L938 `void *stream = HybmStreamManager::GetThreadAclStream(topoManager_.GetLogicDeviceId());`

`GetThreadAclStream` 显式传本卡逻辑号。同一个线程先在设备 0、后在设备 3 创建完成上下文，第二次不能沿用设备 0 的流。

**13　注册公共入口直接执行**　[新 L1503–1508](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1503) / [旧 L1578–1596](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1578)

> 旧 L1581 `return RegisterMemoryRegionLocked(mr, 0);`

删除两种转发和额外的锁内函数。原来的互斥保护仍包住后续注册过程。传入参数 `mr` 现在同时装地址与可选 `DVA`。

**14　同一主机地址在两张卡上怎么用**　[新 L1544–1550](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1544) / [旧 L1632–1638](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1632)

> 新 L1547 `mr.deviceVa != 0 ? mr.deviceVa : HybmVaManager::GetInstance().TransformVa(mr.addr, HVM_HVA, HVM_DVA);`

例如 `mr.addr` 都是 `H`，卡 0 和卡 1 分别传 `D0`、`D1`。显式非零时直接使用本卡地址，缺省时才从 `HybmVaManager` 查 `HVA` → `DVA`。`H` 仍用于注销时定位记录。

**15　错误后谁还持有地址**　[新 L1647–1658](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1647) / [旧 L1735–1740](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1735)

> 新 L1653 `return localRegistrations_.count(addr) != 0U;`

共享锁内查 `localRegistrations_.count`(`addr`)。这回答精确地址的登记是否仍存在。上层可以据此决定是否保留映射，不能拿它替代读写时的完整范围检查。

**16　独立 Key 只导出有效长度**　[新 L1740–1748](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1740) / [旧 L1822–1827](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1822)

> 新 L1744 `key.ResizeBytes(DEVICE_URMA_EXPORT_KEY_HEADER_SLOTS * sizeof(uint64_t) + totalPayloadLen);`

头占固定槽数乘以 8 字节，载荷使用 `totalPayloadLen`。`ResizeBytes` 把输出收至实际用量，外层 `WordCount` 于是可按实际大小拼接各卡。非独立保留原行为。

**17　Prepare 不再传默认端口 0**　[新 L1930–1935](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1930) / [旧 L2009–2019](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2009)

> 旧 L2016 `Result DeviceUrmaTransportManager::Prepare(const HybmTransPrepareOptions &options, uint16_t channelPort)`

旧公共函数把参数转发到带 `channelPort` 的重载。移除转发后，原重载主体成为公共 `Prepare` 的主体。

**18　逐个准备 peer**　[新 L1950–1956](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1950) / [旧 L2034–2040](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2034)

> 新 L1953 `auto ret = PreparePeerChannelsLocked(peerRank, item.second.privateData, pendingCreatedPeerRanks);`

准备每个目标时传 `rank`、私有数据和 `pendingCreatedPeerRanks`。最后一项记录本轮刚创建的资源，方便途中失败时撤销。这里已经进入建通道阶段。

**19　辅助函数签名同步**　[新 L1981–1987](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1981) / [旧 L2065–2071](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2065)

> 新 L1984 `std::set<uint32_t> &pendingRanks)`

`PreparePeerChannelsLocked` 无需接收外部端口。远端 `privateData` 依然必需，双方需要解析可用的端点信息。

**20　两处调用连起来读**　[新 L2005–2015](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2005) / [旧 L2089–2099](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2089)

> 新 L2008 `return CreatePeerChannelsLocked(state, peerRank, peer, pendingRanks);`

端点解析完成后交 `CreatePeerChannelsLocked`，后者调用 `BuildPeerChannelDesc`。通过 `peerRank` 就能计算角色与独立端口，所以整条链无需转发 `port`。

**21　双方为什么算得出同一个端口**　[新 L2019–2028](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2019) / [旧 L2103–2111](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2103)

> 新 L2025 `static_cast<uint16_t>(standalone_ ? STANDALONE_PORT_BASE + std::min(rankId_, peerRank) : peer.listenPort);`

`rankId_` 大的一侧为 `client`，小的一侧为 `server`。独立端口为 60001 + `min`(双方 `rank`)，非独立仍读 `peer.listenPort`。2 与 7、2 与 9 都得到 60003，因此端口本身不唯一标识一个 `rank` 对。

**22　构造参数只剩目标与端点**　[新 L2031–2040](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2031) / [旧 L2114–2123](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2114)

> 新 L2037 `const auto desc = BuildPeerChannelDesc(peerRank, peer);`

`CreatePeerChannelsLocked` 从目标 `rank` 和 `peer` 得到 `desc`，再用于通道创建。创建后的状态与待回滚集合仍由函数管理。

**23　ConnectRank 缩小等待范围**　[新 L2080–2096](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2080) / [旧 L2163–2178](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2163)

> 新 L2086 `channelPeers.reserve(it->second.channels.size());`

排除 `self`，`find` 指定 `rank`，遍历其 `channels`，将非零句柄放入 `channelPeers`，用基础时间加每项预算算超时。找不到时这里形成空列表，最终结果看等待函数。不要把多卡 `Dispatch` 缺路由的错误直接套过来。

**24　单笔 IO 的角色限制消失**　[新 L2354–2359](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2354) / [旧 L2436–2443](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2436)

> 旧 L2439 `BM_VALIDATE_RETURN(!passive_, "device_urma passive provider cannot initiate transfers, rank=" << rankId_,`

去掉 `passive_` 对发起方的禁止。地址范围、是否注册和连接状态仍需检查。能进入 `RemoteIo` 只表示可以尝试，不能保证本次发送成功。

**25　批量也允许主动发起**　[新 L2900–2905](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2900) / [旧 L2984–2991](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2984)

> 旧 L2987 `BM_VALIDATE_RETURN(!passive_, "device_urma passive provider cannot initiate batches, rank=" << rankId_,`

同样去掉 `passive_` 检查。跨 `rank` 的组仍需包含本地一端。即使本地是 `Provider`，也不能把两个完全无关的远端 `rank` 组成一笔替它们拷贝。

**26　内核发射时的备用流**　[新 L3156–3162](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3156) / [旧 L3242–3248](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3242)

> 新 L3159 `stream = HybmStreamManager::GetThreadAclStream(topoManager_.GetLogicDeviceId());`

需要回退取流时也传 `topoManager_` 的逻辑号。和改动 12 对读，确保创建完成上下文与实际发射这两个入口都按卡找流。

**27　Gather 的能力边界**　[新 L3618–3626](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3618) / [旧 L3704–3712](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3704)

> 新 L3621 `if (protocol_ != UrmaProtocol::UBC_CTP || standalone_) {`

删除 `passive_` 条件和日志字段后，仍要求协议为 `UBC_CTP` 且 `standalone_` 为 `false`。独立 `URMA` 获得主动读写能力并不自动获得 `gather` 能力。

<details>
<summary>自测 · rank 2 与 7 独立互连，谁做客户端，用什么端口？若还在准备 rank 9，连接 7 会一起等 9 吗？</summary>

7 为客户端，2 为服务端，双方端口都是 60003。`rank` 2 调 `ConnectRank`(7) 只收集 7 的非零通道，不把 9 放进等待列表。

</details>

**对照阅读**　[21 device_urma_transport_manager.h](#f21) · [18 multi_device_transport_manager.cpp](#f18) · [23 urma_topo_manager.h](#f23) · [33 hybm_stream_manager.cpp](#f33) · [44 device_urma_transport_manager_test.cpp](#f44)

---

<a id="f05"></a>

## 05　hybm_copy_group_classifier.h

**地址分类器接收什么，返回什么**　地址分类与拷贝 · 修改 · +5 / −12

`src/hybm/csrc/entity/hybm_copy_group_classifier.h`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_copy_group_classifier.h) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_copy_group_classifier.h) · [回到目录](#文件索引)

先把 `AddressInfo` 理解为段给出的两项事实，即 `scope` 和 `rank`。分类器还要结合 `HBM` 窗口算出最终的 `rank` 与 `isLocal`。

**1　上下文只剩两样**　[新 L43–51](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_copy_group_classifier.h#L43) / [旧 L43–54](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_copy_group_classifier.h#L43)

> 旧 L49 `bool hostProxy{false};`

去掉 `hostProxy` 和 `DRAM` 窗口，保留 `selfRank` 与 `hbm`。段已经知道哪些池实际导入、可见长度是多少、是否映射在本机。单凭固定窗口无法恢复这些事实。

**2　哪些参数是输入，哪些会被写回**　[新 L54–65](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_copy_group_classifier.h#L54) / [旧 L57–72](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_copy_group_classifier.h#L57)

> 新 L60 `int32_t BuildCopyGroupMaps(const hybm_batch_copy_params &params, const HybmConnBasedSegment::AddressInfo *sources,`

`ClassifyCopyAddress` 按值接收 `dram`，用引用写 `rank` 和 `isLocal`。`BuildCopyGroupMaps` 接收原批量参数和两组 `AddressInfo`，写两张 `map`，新增 `int32_t` 返回码让调用方可以中止派发。

<details>
<summary>自测 · 为什么 rank 和 isLocal 都要返回？</summary>

`HBM` 可能恰好属于本 `rank`，但不能单凭这一点走本地共享内存。`rank` 用于分组，`isLocal` 用于选择哪一张分组表。

</details>

**对照阅读**　[04 hybm_copy_group_classifier.cpp](#f04) · [09 hybm_conn_based_segment.cpp](#f09) · [06 hybm_entity_default.cpp](#f06) · [40 hybm_copy_group_classifier_test.cpp](#f40)

---

<a id="f04"></a>

## 04　hybm_copy_group_classifier.cpp

**逐行手算 ClassifyCopyAddress**　地址分类与拷贝 · 修改 · +33 / −30

`src/hybm/csrc/entity/hybm_copy_group_classifier.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp) · [回到目录](#文件索引)

设 `selfRank`=0。分别输入普通主机地址、已映射的本地 `Provider` 1、远端 `Provider` 3、仅命中 `HBM` 的地址。每次先求 `rank`，再独立求 `isLocal`。

### 先跑一遍 14 行代码

设 selfRank=0，源是普通 Host 指针，目的在远端 Provider 1 的池中。两个地址均不命中 HBM。下表的 rank 是当前这一端的输出参数。

```
  46  void ClassifyCopyAddress(CopyGroupClassifyContext &ctx, uint64_t va, HybmConnBasedSegment::AddressInfo dram,
  47                           uint32_t &rank, bool &isLocal) noexcept
  48  {
  49      using Scope = HybmConnBasedSegment::AddressScope;
  50      const bool isDramHit = dram.scope != Scope::LOCAL_HOST;
  51      const bool isHbmHit = ctx.hbm.Resolve(va, rank);
  52      if (!isHbmHit) {
  53          rank = isDramHit ? dram.rank : ctx.selfRank;
  54      }
  55      if (dram.scope == Scope::LOCAL_PROVIDER_SHM) {
  56          rank = ctx.selfRank;
  57      }
  58      isLocal = (!isHbmHit || isDramHit) && IsLocalAddressScope(dram.scope);
  59  }
```

- **第 46–47 行**　两个 & 声明输出引用。源调用把 `rank` 绑定到 `ranks.first`，目的调用绑定到 `ranks.second`。方法返回 `void`，结果直接写在调用者的变量里。
- **第 50 行**　源的 `scope` 为 `LOCAL_HOST`，`isDramHit`=`false`。目的为 `REMOTE_PROVIDER`，因此 `isDramHit`=`true`。这里的 `hit` 只表示段提供了池归属。
- **第 51–54 行**　`Resolve` 在两次调用中都返回 `false`。源在三元式选 `selfRank`=0，目的选 `dram.rank`=1。此时 `pair` 变成了 (0,1)。
- **第 55–57 行**　两端均无 `LOCAL_PROVIDER_SHM`，所以这里不覆盖任何 `rank`。
- **第 58 行**　因为两次 `isHbmHit` 都是假，左侧括号都为真。源的 `scope` 被 `IsLocalAddressScope` 接受，目的不被接受。得到 `true` 和 `false`。
- **第 81–82 行**　两端没有同时为真，`groups` 引用 `remoteGroupMap`。若本笔 `i`=7，执行后 `remoteGroupMap`[{0,1}] 含 7。数字 7 是原输入下标。
- **只换一个条件**　若目的换成已映射的本机 `Provider` 1，前半仍得到目的 `rank` 1，第 56 行会重写成 0。第 58 行为真，最后下标 7 进入 `localGroupMap`[{0,0}]。

### 逐段对照

**1　新日志从哪来**　[新 L10–16](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L10) / [旧 L10–15](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L10)

现在批量函数自己报告非法地址所在的下标、大小和 `scope`，因此需要 `hybm_logger.h`。调用者收到错误就停止提交。

**2　第 49 至 54 行，rank 初值谁填**　[新 L43–54](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L43) / [旧 L42–57](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L42)

> 新 L53 `rank = isDramHit ? dram.rank : ctx.selfRank;`

上层已拦截 `UNKNOWN`。`LOCAL_HOST` 表示未命中已知池，因此 `isDramHit` 为假。`Resolve` 命中 `HBM` 就通过引用写 `rank`。只有未命中 `HBM` 才执行三元式，有池取 `dram.rank`，否则取 `selfRank`。

**2·2　第 55 至 58 行，为什么还要覆盖**　[新 L55–60](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L55) / [旧 L58–66](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L58)

> 新 L55 `if (dram.scope == Scope::LOCAL_PROVIDER_SHM) {`

本机已映射 `Provider` 1 的共享内存可以由 `Proxy` 0 本地访问，故 `rank` 重写为 0。`isLocal` 另算。仅 `HBM` 为 `false`，`LOCAL_HOST` 且 `HBM` 未命中为 `true`，`LOCAL_PROVIDER_SHM` 为 `true`，远端池为 `false`。

**2·3　先挡掉不能分类的项**　[新 L61–74](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L61) / [旧 L67–80](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L67)

> 新 L67 `destinations[i].scope == HybmConnBasedSegment::AddressScope::UNKNOWN) {`

`BuildCopyGroupMaps` 按原数组顺序遍历。第 `i` 项任一地址 `UNKNOWN` 都打印上下文并返回 `BM_GVA_NOT_FOUND`。前几项已经写入的 `map` 没有回滚，实体根据返回码整批不发。

**2·4　引用如何把下标写入正确容器**　[新 L75–87](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L75) / [旧 L81–84](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L81)

> 新 L81 `auto &groups = isSrcLocal && isDstLocal ? localGroupMap : remoteGroupMap;`

两次调用直接写 `ranks.first` 和 `ranks.second`。`auto` &`groups` 绑定到一张真实的 `map`。假设第 2 和第 5 笔都是 0 → 3，就把 [2,5] 存进 `remoteGroupMap`[{0,3}]。这里没有复制任何用户数据。

<details>
<summary>自测 · 只命中本 rank 的 HBM，段给 LOCAL_HOST，最后 rank=0，为什么还会进 remoteGroupMap？</summary>

`isHbmHit` 为真而 `isDramHit` 为假，第一对括号计算为 `false`。任意一端 `isLocal` 为 `false`，整笔进入 `remoteGroupMap`。

</details>

**对照阅读**　[05 hybm_copy_group_classifier.h](#f05) · [09 hybm_conn_based_segment.cpp](#f09) · [06 hybm_entity_default.cpp](#f06) · [40 hybm_copy_group_classifier_test.cpp](#f40)

---

<a id="f03"></a>

## 03　hybm_data_op_device_urma.cpp

**中转块何时能还给分配器**　地址分类与拷贝 · 修改 · +23 / −30

`src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp) · [回到目录](#文件索引)

`HostComposeDataOp` 初始化时通过 `GetTransport` 取得对应的 `URMA` 子管理器，再交给 `DataOpDeviceURMA`。注意一个是协议组合算子，一个是协议组合管理器。此文件只负责具体 `URMA` 算子的中转区使用。

**1　头文件不再绑定专用 Proxy**　[新 L10–15](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L10) / [旧 L10–16](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L10)

旧代码需要看到具体类定义才能做动态转换。现在使用 `TransportManager` 虚函数，经基类接口就能问是否支持中转区及是否有残留任务。

**2　删除 UsesProxy**　[新 L34–39](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L34) / [旧 L35–46](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L35)

> 旧 L38 `bool UsesProxy(const ock::mf::transport::TransManagerPtr &transport)`

原判断把类型转换成功当作特殊处理条件。实际有三件独立的事要问，即能不能分配中转区、注销后还有没有注册、失败后 `pending` 是否增多。下面三处各问一个问题。

**3　初始化何时跳过分配**　[新 L56–63](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L56) / [旧 L63–70](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L63)

> 新 L59 `if (urmaSwapSpaceSize_ == 0 || (transportManager_ != nullptr && !transportManager_->SupportsHbmSwap())) {`

配置大小为 0，或存在 `manager` 且其 `SupportsHbmSwap` 为 `false`，都会提前跳过。`MultiDevice` 明确返回 `false`。单卡可沿用基类默认能力，仍要满足其他初始化条件。

**4　错误日志补充什么**　[新 L72–79](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L72) / [旧 L79–85](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L79)

注册失败除了打印 `size`，还打印 `rankId` 和底层 `ret`。相同大小的池在不同进程都可能存在，定位失败时先按 `rank` 和返回码缩小范围。

**5　注销失败不一定还能释放**　[新 L132–148](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L132) / [旧 L138–157](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L138)

> 新 L144 `if (transportManager_->RetainsRegistration(addr)) {`

空地址直接返回。`UnregisterMemoryRegion` 出错后再问 `RetainsRegistration`。如果底层仍有记录，函数立即返回，保留原指针和 `VA` 条目，防止设备继续用已释放的内存。

**5·2　释放与本地索引清理**　[新 L149–157](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L149) / [旧 L158–160](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L158)

> 新 L153 `HybmVaManager::GetInstance().RemoveOneVaInfo(addr, HVM_DVA);`

能继续时调用 `Free`，再从 `HybmVaManager` 移除 `DVA` 记录并置空指针。留意这里 `Free` 自身报错只写日志，后两句仍执行，不要把两种错误路径混为一谈。

**6　CopyWithSwap 的差值判断**　[新 L794–803](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L794) / [旧 L797–810](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L797)

> 新 L800 `if (ret != BM_OK && transportManager_->CurrentThreadPendingCount() > pending) {`

先保存当前线程 `pending`，调用 `CopyURMA` 后仅在失败且计数增长时 `Reset` 这个块，避免作用域退出就把仍在使用的块归还。4 → 4 表示没有新增占用，4 → 5 才触发保护。

<details>
<summary>自测 · 当前线程原来就有 4 笔 pending，本次报错后仍为 4，是否调用 block.Reset()？</summary>

不会。只有返回失败且计数大于提交前才会 `Reset`。先前的 4 笔没有占用本次刚借的块。

</details>

**对照阅读**　[32 hybm_transport_manager.h](#f32) · [19 multi_device_transport_manager.h](#f19) · [20 device_urma_transport_manager.cpp](#f20) · [39 hybm_compose_data_op_test.cpp](#f39)

---

<a id="f02"></a>

## 02　hybm_host_shm_util.h

**抽出两种共享内存都需要的接口**　主机共享内存 · 修改 · +13 / −0

`src/hybm/csrc/common/hybm_host_shm_util.h`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/common/hybm_host_shm_util.h) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/common/hybm_host_shm_util.h) · [回到目录](#文件索引)

普通 `HostShmSegment` 和独立部署的 `ConnBasedSegment` 都要建文件、打开对端、放到给定虚拟地址。`HostShmPool` 把这几步拆成可复用的静态函数。

**1　字符串由谁声明**　[新 L13–19](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/common/hybm_host_shm_util.h#L13) / [旧 L13–18](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/common/hybm_host_shm_util.h#L13)

`MemfdPath` 的返回值及多个入参直接使用 `std::string`，头文件自行引入定义，避免依赖别的头文件恰好先被包含。

**2　从参数认出调用策略**　[新 L25–42](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/common/hybm_host_shm_util.h#L25) / [旧 L24–29](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/common/hybm_host_shm_util.h#L24)

> 新 L32 `static int CreateFile(const std::string &path, bool allowMissing) noexcept;`

`Directory` 选目录，`MemfdPath` 构造路径，`OpenPeer` 打开已有文件，`CreateFile` 创建并锁定。`MapFile` 可选预分配，`TryMapMemfd` 缺省大页，`Map` 处理最后的映射及可选 `NUMA` 策略。

<details>
<summary>自测 · 为什么 MapFile 取 int &amp;fd，TryMapMemfd 却返回 int？</summary>

前者消费调用者已创建的文件，分配或映射失败后会把原变量改成 -1。后者自己创建，成功才把新描述符交给调用方。

</details>

**对照阅读**　[01 hybm_host_shm_util.cpp](#f01) · [09 hybm_conn_based_segment.cpp](#f09) · [11 hybm_host_shm_segment.cpp](#f11)

---

<a id="f01"></a>

## 01　hybm_host_shm_util.cpp

**文件描述符何时有效，映射失败谁清理**　主机共享内存 · 修改 · +164 / −0

`src/hybm/csrc/common/hybm_host_shm_util.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/common/hybm_host_shm_util.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/common/hybm_host_shm_util.cpp) · [回到目录](#文件索引)

先看调用者传来的 `fd` 和 `base`，再顺着失败出口逐个确认 `close`、`unlink`、`munmap`。文件名、打开的描述符、已映射的地址有各自的寿命。

**1　依赖随实现一起移动**　[新 L11–21](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L11) / [旧 L11–16](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/common/hybm_host_shm_util.cpp#L11)

补齐文件操作、文件锁、映射和固定长度数组等依赖。后面 `nodes` 是 `NUMA` 节点位图，不能根据数组元素个数直接当成节点数。

**2　重试预算怎样读**　[新 L35–42](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L35) / [旧 L30–35](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/common/hybm_host_shm_util.cpp#L30)

> 新 L38 `constexpr uint32_t SHM_OPEN_MAX_ATTEMPTS = 100U;`

最多 100 次尝试，间隔 10000 微秒即 10 毫秒。最后一次失败后不再睡眠，最多 99 次间隔。它与 `Provider` 的具名文件查找使用不同的计时参数。

**3　两种路径怎样定位文件**　[新 L147–159](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L147) / [旧 L140–142](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/common/hybm_host_shm_util.cpp#L140)

> 新 L157 `return "/proc/" + std::to_string(pid) + "/fd/" + std::to_string(fd);`

具名文件从大页或普通目录构造。`memfd` 通过 /`proc`/进程号/`fd`/描述符号 定位，例如 `pid`=42、`fd`=7 对应 /`proc`/42/`fd`/7。对端需要自己 `open` 取得本进程的 `fd`。

**3·2　OpenPeer 只重试哪种失败**　[新 L160–176](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L160)

> 新 L167 `if (errno != ENOENT || i + 1 == SHM_OPEN_MAX_ATTEMPTS) {`

成功立即返回。`ENOENT` 表示暂时没有该文件，次数尚有剩余才 `usleep`。权限等其他错误立即结束，最后记录 `rank` 和 `errno`。

**3·3　创建时先避免覆盖**　[新 L177–192](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L177)

> 新 L180 `int fd = open(path.c_str(), O_CREAT | O_EXCL | O_RDWR, S_IRUSR | S_IWUSR);`

`O_CREAT` 和 `O_EXCL` 组合要求新建，文件权限仅所有者读写。成功后取非阻塞排他锁，取不到就关 `fd` 并失败。只有首轮遇见 `EEXIST` 才进入旧文件处理。

**3·4　如何判断能否回收旧文件**　[新 L193–215](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L193)

> 新 L206 `if (unlink(path.c_str()) != 0 && !(allowMissing && errno == ENOENT)) {`

重新打开旧文件并尝试加锁。锁拿不到就保留旧文件。拿到后 `unlink` 再关闭，进入第二轮创建。`allowMissing` 允许旧文件在检查期间已消失，不会跳过锁失败。

**3·5　MapFile 分成哪两步**　[新 L216–237](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L216)

> 新 L225 `const int ret = preallocate ? fallocate(fd, 0, 0, length) : ftruncate(fd, length);`

先排除无效 `fd` 与地址，再按 `preallocate` 选择 `fallocate` 或 `ftruncate`。只有大小设置成功才 `Map`。成功还要求映射恰好等于 `base`，否则走后续清理。参数无效时的早退没有同样的清理。

**3·6　匿名文件的不同之处**　[新 L238–260](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L238)

> 新 L239 `bool hugepage) noexcept`

`hugepage` 选择大页或普通 `memfd`。创建失败返回 -1，映射失败关闭本次新建的 `fd`。成功时保留 `fd` 供导出。这里没有具名文件的 `unlink`。

**3·7　用固定地址映射**　[新 L261–276](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L261)

> 新 L264 `return mmap(base, size, PROT_READ | PROT_WRITE, MAP_FIXED | MAP_SHARED | MAP_POPULATE, fd, 0);`

`lambda` 封装 `MAP_FIXED`、`MAP_SHARED` 和 `MAP_POPULATE` 的 `mmap`。`interleave` 为假直接调用。为真时先查询线程策略，查询失败或已经有非默认策略就沿用原方式映射。

**3·8　什么时候真的尝试交错分配**　[新 L277–286](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L277)

> 新 L283 `if (syscall(SYS_set_mempolicy, MPOL_INTERLEAVE, nodes.data(), maxNodes) != 0) {`

读取线程允许使用的节点集合，再请求 `MPOL_INTERLEAVE`。任何一步失败只发告警并回到普通映射。设置成功才进入下一段的恢复逻辑。

**3·9　为什么先保存 errno**　[新 L287–308](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L287) / [旧 L143–144](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/common/hybm_host_shm_util.cpp#L143)

> 新 L293 `if (mapped != MAP_FAILED && munmap(mapped, size) != 0) {`

映射后还要执行恢复策略的系统调用，可能覆盖 `errno`。恢复失败时尝试撤销刚得到的映射，返回 `MAP_FAILED` 并保留恢复错误。恢复成功才将映射时的 `errno` 还原。

<details>
<summary>自测 · 文件创建成功、大小设置成功，固定地址映射失败，调用者手里的 fd 最后是多少？</summary>

`MapFile` 走后半段失败清理，删除路径、关闭描述符，再通过引用写 -1。入口参数本来就无效的早退另当别论。

</details>

**对照阅读**　[02 hybm_host_shm_util.h](#f02) · [11 hybm_host_shm_segment.cpp](#f11) · [09 hybm_conn_based_segment.cpp](#f09)

---

<a id="f12"></a>

## 12　hybm_host_shm_segment.h

**普通共享段删掉了两个声明**　主机共享内存 · 修改 · +0 / −2

`src/hybm/csrc/mm/hybm_host_shm_segment.h`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_host_shm_segment.h) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_host_shm_segment.h) · [回到目录](#文件索引)

先在类中找留下的本地映射入口。场景决定是否回退的策略仍留在段里，实际建 `memfd` 和 `mmap` 移交公共工具。

**1　两个旧私有方法一起删除**　[新 L83–88](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_host_shm_segment.h#L83) / [旧 L83–90](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_host_shm_segment.h#L83)

> 旧 L86 `bool TryMapLocalMemfdWithFallback() noexcept;`

`TryMapLocalMemfdWithFallback` 负责决策，`TryMapLocalMemfd`(`bool`) 负责执行。一个变为调用点上的条件，另一个变为 `HostShmPool::TryMapMemfd`。

<details>
<summary>自测 · 删掉 WithFallback 后普通页回退还在吗？</summary>

在。下一文件本地映射入口检查 `OFFLOAD`，再传 `hugepage`=`false` 重试。

</details>

**对照阅读**　[11 hybm_host_shm_segment.cpp](#f11) · [01 hybm_host_shm_util.cpp](#f01)

---

<a id="f11"></a>

## 11　hybm_host_shm_segment.cpp

**普通共享段怎样调用公共工具**　主机共享内存 · 修改 · +17 / −143

`src/hybm/csrc/mm/hybm_host_shm_segment.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_host_shm_segment.cpp) · [回到目录](#文件索引)

普通段主要管理名字、场景和状态标志。和第 9 号文件的 `Provider` 分支对照看最后几个布尔参数，就能看出两种策略的差别。

**1　移出系统调用依赖**　[新 L11–20](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L11) / [旧 L11–26](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L11)

本文件不再自己做文件锁和重试等待，对应头文件随实现移走。段仍然负责保管最终 `fd`。

**2　路径常量集中**　[新 L28–33](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L28) / [旧 L34–47](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L34)

> 旧 L38 `constexpr const char *HOST_SHM_HUGEPAGE_DIR = "/dev/hugepages";`

大页目录和回退目录放到了公共工具，普通段继续拼自己的文件名。共用目录不表示各个池使用同一文件。

**3　本地优先 memfd 的分支**　[新 L343–364](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L343) / [旧 L357–410](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L357)

> 新 L359 `if (localShmFd_ < 0 && options_.scene == HYBM_SCENE_OFFLOAD) {`

`size` 为零直接成功。开关允许时用实体号和 `rank` 构造名称，先试大页。只有 `OFFLOAD` 才在失败后再试普通 `memfd`。该分支当场返回，不会接着试具名文件。

**3·2　具名文件分支**　[新 L365–375](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L365) / [旧 L411–488](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L411)

> 新 L368 `localShmFd_ = HostShmPool::CreateFile(path, false);`

先选目录再 `CreateFile`(`path`,`false`)，拿到 `fd` 后 `MapFile` 的末两个参数为 `true`、`false`，表示预分配、不请求 `NUMA` 交错。`Provider` 的具名池则会传不同参数。

**4　导入端统一重试**　[新 L406–420](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L406) / [旧 L519–546](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L519)

> 新 L409 `shmPath = HostShmPool::MemfdPath(remotePid, remoteFd);`

拿到远端 `pid` 和 `fd` 时拼 `MemfdPath`，其他场景使用既定路径。然后交 `OpenPeer` 重试。函数返回的是本进程刚打开的 `fd`。

<details>
<summary>自测 · OFFLOAD 下大页 memfd 失败，普通页 memfd 成功，两个标志各为多少？</summary>

`useHugetlbfs_` 为 `false`，`useMemfd_` 为 `true`。前者记录大页尝试结果，后者在重试后按最终 `fd` 赋值。

</details>

**对照阅读**　[12 hybm_host_shm_segment.h](#f12) · [01 hybm_host_shm_util.cpp](#f01) · [09 hybm_conn_based_segment.cpp](#f09)

---

<a id="f10"></a>

## 10　hybm_conn_based_segment.h

**看懂段能提供的地址事实**　主机共享内存 · 修改 · +24 / −30

`src/hybm/csrc/mm/hybm_conn_based_segment.h`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.h) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.h) · [回到目录](#文件索引)

重点看 `AddressInfo` 和 `ProviderShmFile`。前者沿拷贝路径传递，后者沿同机池导入路径传递。一个描述地址归属，一个记录实际打开的文件。

**1　哪些文件操作离开了段**　[新 L104–109](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L104) / [旧 L104–111](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.h#L104)

> 旧 L107 `Result OpenAndLockLocalShm(const std::string &shmPath, int &fd) noexcept;`

移除 `OpenAndLockLocalShm` 和 `CleanupStaleLocalShm`。公共 `CreateFile` 接管文件级加锁和旧文件处理，`Provider` 仍通过 `AcquireProviderShm` 处理目录锁。

**2　为什么让文件对象记住目录**　[新 L111–133](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L111) / [旧 L113–137](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.h#L113)

> 新 L114 `bool useHugetlbfs{false};`

实际打开成功的目录可能与首选不同。`useHugetlbfs` 随文件携带，`ReadMetadata` 统一取设备号、`inode` 和可映射长度。注册函数只需要 `base` 和 `mapSize`，重复的打开及映射入口减少。

**3　角色和地址分开表达**　[新 L138–158](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L138) / [旧 L142–164](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.h#L142)

> 新 L141 `struct AddressInfo {`

`GetClusterRole` 直接返回角色。`IsSameNodeRdmaPath` 要求非默认角色、含设备或主机 `RDMA`、且无 `URMA` 和 `HOST_SHM`。`AddressInfo` 将 `rank` 与 `scope` 放在同一个结果里。

**4　单笔和批量都能看到长度**　[新 L179–196](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L179) / [旧 L185–196](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.h#L185)

> 新 L183 `void ClassifyGvaBatch(const hybm_batch_copy_params &params, AddressInfo *sources,`

`GetAddressInfo` 接地址与长度，`ClassifyGvaBatch` 直接看原 `params` 的 `dataSizes`。`GetImportedProviderRanks` 在锁内只复制 `rank` 列表，调用者不需要拿走整张描述表。

**5　调用者负责持锁**　[新 L203–210](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L203) / [旧 L203–210](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.h#L203)

> 新 L206 `std::pair<uint64_t, uint64_t> LocalSliceRangeLocked() const noexcept;`

`LocalSliceRangeLocked` 返回起点和实际长度。`ClassifyGvaLocked` 明确接收这两个量和待查地址、长度。批量可以复用同一份范围，避免反复取锁。

**6　memfd 字段直接在导出处填**　[新 L217–222](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L217) / [旧 L217–228](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.h#L217)

> 旧 L223 `return IsProviderMemfd() ? localShmFd_ : -1;`

去掉简单 `getter` 与专用创建入口。`Export` 依据模式写 `localShmFd_` 或 -1，创建由公共 `TryMapMemfd` 执行。

<details>
<summary>自测 · return {} 在 ClassifyGvaLocked 里意味着 UNKNOWN 吗？</summary>

默认成员初始化得到 `LOCAL_HOST` 和 0。分类器在未命中 `HBM` 和池时再使用 `selfRank`。`UNKNOWN` 是显式返回的另一种状态。

</details>

**对照阅读**　[09 hybm_conn_based_segment.cpp](#f09) · [05 hybm_copy_group_classifier.h](#f05) · [06 hybm_entity_default.cpp](#f06)

---

<a id="f09"></a>

## 09　hybm_conn_based_segment.cpp

**地址为何属于本地、远端或未知**　主机共享内存 · 修改 · +629 / −98

`src/hybm/csrc/mm/hybm_conn_based_segment.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.cpp) · [回到目录](#文件索引)

先看改动 13 中的 `LocalSliceRangeLocked`、`ClassifyGvaLocked`，再回头追 `localShmBase_` 和 `importedProviders_` 从哪里来。拿本机切片 [1000,1100) 做例子，起点 1096 时，读 4 字节和读 5 字节会走不同分支。

### 分清窗口、映射和切片

假设 Proxy 0 看到本机 Provider 1。窗口从 960 开始，文件映射 200 字节，导出的切片从 1000 开始，长度 100。这里只用十进制小数值演算。

```
1275  HybmConnBasedSegment::AddressInfo HybmConnBasedSegment::ClassifyGvaLocked(uint64_t gva, uint64_t size,
1276                                                                            uint64_t localBase,
1277                                                                            uint64_t localSize) const noexcept
1278  {
1279      uint32_t rank = 0;
1280      if (clusterRole_ == HYBM_CLUSTER_ROLE_DEFAULT || !FindRemoteRankByVa(gva, rank)) {
1281          return {};
1282      }
1283      const auto localRank = clusterRole_ == HYBM_CLUSTER_ROLE_PROVIDER ? options_.rankId : localProviderRank_;
1284      if (rank == localRank && gva >= localBase && gva - localBase < localSize && size <= localSize - (gva - localBase)) {
1285          return {AddressScope::LOCAL_PROVIDER_SHM, rank};
1286      }
1287      if (rank != localProviderRank_ && importedProviders_.count(rank) != 0U) {
1288          return {AddressScope::REMOTE_PROVIDER, rank};
1289      }
1290      const auto windowBase = GetProviderGvaBase(rank);
```

- **文件偏移**　1000−960=40。映射基址若为 8000，切片主机起点为 8040。对切片 `GVA` 1016 的访问落在 8056。
- **1096、4 字节**　起点偏移 96，小于 100。长度 4 ≤ 100−96，整个区间在切片内，得到 `LOCAL_PROVIDER_SHM` 和 `rank` 1。
- **1096、5 字节**　5 > 4，本机分支失败。同一个 `rank` 1 不会降为远端，最终返回 `UNKNOWN`。虽然文件中尚有空间，业务切片已经到头。
- **另一远端窗口**　落入已导入远端 `rank` 的窗口时，1275–1290 行这个分支只检查 `rank` 和导入关系。不能把本地切片的完整长度检查推及远端。

### 逐段对照

**1　新增 array 的用途**　[新 L17–23](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L17) / [旧 L17–22](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L17)

打开具名池时一次生成普通目录和大页目录下的两个候选路径。用布尔量索引固定长度数组，`false` 对应 0，`true` 对应 1。

**2　池管理实现并入本文件**　[新 L37–51](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L37) / [旧 L36–41](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L36)

现在需要在本文件使用 `open`、`flock`、`fstat` 等接口。`scope` `guard` 在成功打开目录后接管目录 `fd`，使错误返回也能关闭。

**3　Provider 为什么不能连续分两片**　[新 L218–231](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L218) / [旧 L208–229](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L208)

> 新 L226 `const auto limit = isProvider ? options_.size : options_.maxSize;`

只允许一份池，`slices_` 非空再申请会拒绝。`Provider` 的容量界限取 `options_.size`，其他角色取 `maxSize`。先确认 `allocatedSize_` 不超过 `limit`，再做减法比较，避免无符号下溢。

**3·2　同一片内存有两种地址**　[新 L232–249](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L232) / [旧 L230–264](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L230)

> 新 L233 `void *sliceAddr = (isProvider ? localShmBase_ : localVirtualBase_) + allocatedSize_;`

`gva` 是本 `rank` 窗口基址加已用长度。`sliceAddr` 用 `Provider` 的 `localShmBase_` 或普通段的 `localVirtualBase_` 加同样偏移。`Provider` 已经映射整池，这里只登记 `VA` 关系；其他路径调 `MapSlice`。

**3·3　什么时候算分配成功**　[新 L250–256](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L250) / [旧 L265–269](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L265)

> 新 L252 `allocatedSize_ += size;`

前面映射或登记失败会提前返回。成功后在写锁下累加 `allocatedSize_`，使并发地址查询能读取已分配范围。`MemSlice` 同时保留 `GVA` 和实际映射地址。

**4　fd 为 -1 表示什么**　[新 L294–300](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L294) / [旧 L307–313](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L307)

> 新 L297 `info.memfdFd = IsProviderMemfd() ? localShmFd_ : -1;`

只有 `memfd` 模式才能把自己的 `fd` 号配合 `pid` 导出。具名池填 -1，接收方需要从目录和节点身份找文件。

**5　导入先排除不参与的描述**　[新 L362–377](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L362) / [旧 L375–390](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L375)

> 新 L373 `ret = PreOpenLocalProviderShm(infos, preopened);`

非默认角色先把结果数组填为 `IgnoredProxy`。非 `URMA` 的 `Provider` 走提前成功。`Proxy` 在加写锁前预开本机池，避免等待文件就绪时一直挡住 `GetAddressInfo`。

**5·2　哪些描述可变成 ProviderPool**　[新 L378–400](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L378) / [旧 L391–400](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L391)

> 新 L384 `const uint64_t windowBase = GetProviderGvaBase(info.rankId);`

跳过非 `Provider` 和自己。`Provider` 接受的对方池必须从窗口起点开始。`Proxy` 允许偏移，要求起点和长度一起落在窗口中。两者还检查 `rank` 上界、非零长度和 `maxSize`。最后由 `ImportHostProvider` 标记成功。

**6　为什么删掉 ImportProviderPools**　[新 L413–418](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L413) / [旧 L413–443](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L413)

> 旧 L432 `const auto [it, inserted] = importedProviders_.try_emplace(info.rankId, info);`

`Provider` 和 `Proxy` 现在在同一个循环校验，再调用同一登记函数。只有同机且使用 `SHM` 的 `Proxy` 需要实际映射，`Provider` 之间可以只记对方的描述。

**7　解映射失败后哪些清理还会做**　[新 L476–494](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L476) / [旧 L501–518](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L501)

> 新 L489 `localProviderRank_ = std::numeric_limits<uint32_t>::max();`

保存恢复预留区的返回值。即使出错也会关导入 `fd`、移除记录并清 `mappedGvaMem_`。只有成功才重置 `localProviderRank_`，末尾把保存的结果返回。

**8　删掉的置空操作去了哪里**　[新 L537–542](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L537) / [旧 L561–568](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L561)

> 旧 L564 `localShmBase_ = nullptr;`

`FreeMemory` 仍会处理预留范围外的 `Provider` 映射。`localShmBase_` 和 `localShmSize_` 在共同尾部统一清空，避免只在某个角色分支重置。

**9　即便没有分配过切片也重置**　[新 L544–550](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L544) / [旧 L570–578](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L570)

> 新 L547 `localVirtualBase_ = nullptr;`

以前根据 `allocatedSize_` 决定是否清 `localVirtualBase_`。预留后从未分配也可能存在基址，现在直接清掉，避免留下已失效的地址。

**10　重建之前清哪些状态**　[新 L555–572](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L555) / [旧 L583–588](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L583)

> 新 L561 `importedProviders_.clear();`

持写锁重置已分配量、已导入 `Provider`、导入导出表、本地 `Provider` 哨兵以及 `dev`、`ino`、模式和 `pid`。相同 `rank` 再次加入时不能沿用上一个池的身份。

**11　角色检查替换旧函数**　[新 L709–715](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L709) / [旧 L725–731](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L725)

> 新 L712 `if (clusterRole_ != HYBM_CLUSTER_ROLE_DEFAULT) {`

原 `IsHostCombo` 在这里用非 `DEFAULT` 角色表达。读这一段时先确定当前段的 `clusterRole_`，再决定是否进入池分支。

**12　释放后缩小有效范围**　[新 L784–793](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L784) / [旧 L800–805](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L800)

> 新 L789 `allocatedSize_ = allocatedSize_ >= slice->size_ ? allocatedSize_ - slice->size_ : 0UL;`

`Provider` 在锁下从 `allocatedSize_` 扣掉切片长度，长度过大则归零。`LocalSliceRangeLocked` 读这个值，释放后不应继续把原切片当有效本地范围。

**13　释放映射后还要保留地址吗**　[新 L835–860](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L835) / [旧 L847–849](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L847)

> 新 L852 `if (munmap(base, mapLen) != 0) {`

`ReleaseProviderMapping` 在非 56 位路径用固定地址、`PROT_NONE` 的匿名映射恢复预留区，失败报错。56 位路径直接 `munmap`，失败仅告警。两条路径对错误的处理不同。

**13·2　路径如何做到同机一致**　[新 L861–870](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L861)

> 新 L867 `static_cast<unsigned long long>(IdentityHash(selfIdentity_)));`

节点身份经 `IdentityHash` 变成 16 位十六进制后缀，加到目录与固定池名前面。路径相同只表示名字相同，稍后要验证打开的具体文件。

**13·3　具名文件是否就绪**　[新 L871–888](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L871)

> 新 L875 `if (errno == ENOENT || errno == ENXIO) {`

`ENOENT` 或 `ENXIO` 返回 `BM_NOT_INITIALIZED`，让外层继续重试。读到零长度也关 `fd` 并返回未就绪。其他打开错误直接失败。

**13·4　元数据怎样进入临时对象**　[新 L889–907](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L889)

> 新 L902 `mapSize = std::min(static_cast<uint64_t>(info.st_size), maxSize);`

`fstat` 查询当前 `fd`。失败或负长度会 `close` 并置 -1。`mapSize` 取文件长度与 `maxSize` 的较小值，再记 `dev` 和 `ino`。这里保存的是打开时的文件身份。

**13·5　memfd 的错误语义**　[新 L908–928](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L908)

> 新 L920 `const auto ret = file.ReadMetadata(path, options_.maxSize);`

验证 `pid` 大于 0、`fd` 非负，再由 `OpenPeer` 打开。与具名池不同，打开后发现零长度直接报 `BM_ERROR`。两条路径共用 `ReadMetadata`。

**13·6　具名池的第二种重试预算**　[新 L929–959](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L929)

> 新 L950 `if (ret != BM_NOT_INITIALIZED) {`

先看是否属于 `memfd`。具名池按可用性决定首选目录，每轮尝试两种目录。最多 50 轮，轮间等待 2 秒，首轮不等待。只有 `BM_NOT_INITIALIZED` 继续，其他错误直接返回。

**13·7　查询路径与删除路径**　[新 L960–980](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L960)

> 新 L962 `if (IsProviderMemfdImport(info)) {`

`memfd` 的定位通过 `pid` 和 `fd`，具名池按实际使用的目录。只有拥有具名池的 `Provider` 执行 `unlink`。`Proxy` 关自己的 `fd`，不能删别人的池。

**13·8　本机 URMA 批量能否尝试**　[新 L981–989](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L981)

> 新 L981 `std::optional<Result> HybmConnBasedSegment::TryLocalUrmaBatch(hybm_batch_copy_params &params,`

`TryLocalUrmaBatch` 的返回类型是 `optional`。只有全局主机与本地设备之间的双向拷贝且批量规模合适才尝试。`nullopt` 给调用方继续选择其他实现的机会；已调用 `BatchCopy` 后返回的错误有具体含义。

**13·9　读写方向决定检查哪一边**　[新 L990–1003](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L990)

> 新 L997 `auto **host = read ? params.sources : params.destinations;`

读时 `host` 是 `sources`，写时是 `destinations`。共享锁保护本地映射和引擎使用期。必须是 `Proxy`、映射存在、能查到描述。逐项判断偏移、长度能否装进 `uint32_t` 以及是否跨出切片。

**13·10　什么时候初始化本机引擎**　[新 L1004–1025](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1004)

> 新 L1004 `if (stream == nullptr) {`

未提供 `stream` 就取线程流。`hostBase` 从本地映射加切片在窗口内的偏移得到。初始化锁保护首次构造，配置要求 `URMA`、真实主机起点及切片长度。无可用引擎仍可返回 `nullopt`。

**13·11　从全局地址变成主机指针**　[新 L1026–1032](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1026)

> 新 L1030 `params.batchSize, read ? HYBM_COPY_HOST_TO_DEVICE : HYBM_COPY_DEVICE_TO_HOST, stream);`

假设 `slice.gva`=1000，`hostBase`=8000，输入 1016 会改写成 8016。这里直接改写 `host` 数组的相应元素，再按读写选择 `HOST_TO_DEVICE` 或 `DEVICE_TO_HOST`，交回 `BatchCopy` 的实际结果。

**13·12　撤销本机注册的顺序**　[新 L1033–1057](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1033)

> 新 L1049 `auto ret = ReleaseProviderMapping(base, mapLen, options_.enable56BitsGva);`

先 `reset` 本地拷贝对象，再尝试 `HAL` 注销，然后恢复预留或释放映射。留意 `HAL` 注销失败只记日志，标志仍被清掉。`ReleaseProviderMapping` 返回错误才会阻止后面的基址置空。

**13·13　关闭描述符和撤映射是两件事**　[新 L1058–1077](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1058)

> 新 L1058 `void HybmConnBasedSegment::CloseImportedShmFd() noexcept`

`CloseImportedShmFd` 检查非负再 `close` 并置 -1。`TeardownLocalProviderShm` 先拆映射，成功才关 `fd` 并重置 `rank`，地址表由调用者清理。它的提前返回行为与改动 7 不同。

**13·14　为什么预打开移到锁外**　[新 L1078–1103](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1078)

> 新 L1081 `ProviderShmFile &file) noexcept`

扫描本批，第一个同机且走 `SHM` 的 `Provider` 才打开。没有就直接成功。临时 `ProviderShmFile` 析构时自动关闭尚未移交的 `fd`，覆盖导入途中的各种提前返回。

**13·15　重复导入如何判断是否冲突**　[新 L1104–1124](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1104)

> 新 L1111 `auto [it, inserted] = importedProviders_.try_emplace(info.rankId, info);`

`try_emplace` 按 `rank` 查找或新增。旧项的 `gva`、`size`、`sliceIndex` 或 `identity` 不一致就拒绝。同机 `Proxy` 重复收到同一描述还要验证文件身份，通过才可以复用映射并标记 `ProviderPool`。

**13·16　旧池失效如何换新**　[新 L1125–1151](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1125)

> 新 L1125 `if (LocalProviderMapped()) {`

记住旧 `rank`，拆旧映射。拆卸失败时只撤销本次新插入项。成功后删除旧 `VA` 登记，再映射新文件。新映射失败连本次目标表项一起删，不继续把它冒充有效池。

**13·17　哪种文件替换可能检测不到**　[新 L1152–1174](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1152)

> 新 L1165 `if (file.dev != providerShmDev_ || file.ino != providerShmIno_ || file.mapSize != localShmSize_) {`

比较 `file.dev`、`ino` 和 `mapSize`。只有 `fd` 小于 0 才重新打开。若锁外预开 `A` 后同名路径被替换成 `B`，预开 `fd` 仍指 `A`，与旧映射可能完全一致。对照第 42 号文件中替换文件的测试，注意区分测试意图和实际分支。

**13·18　映射前算两次边界**　[新 L1175–1208](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1175)

> 新 L1203 `if (offset > mapSize || info.size > mapSize - offset) {`

验证 `localVirtualBase_` 非空和 `gva` 不低于窗口起点，再计算 `offset`。若没有预开 `fd` 就打开。最后按真实 `mapSize` 检查 `offset` 和 `size`，窗口足够大不保证文件也足够大。

**13·19　先映射整个文件，再登记切片**　[新 L1209–1223](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1209)

> 新 L1209 `if (mmap(base, mapSize, PROT_READ | PROT_WRITE, MAP_FIXED | MAP_SHARED, file.fd, 0) != base) {`

`mmap` 从文件偏移 0 开始，占 `mapSize`。写入 `VA` 管理器的却是 `info.gva` 对应 `base`+`offset`，长度为 `info.size`，所有权是 `Imported`。登记失败时撤销整个文件映射。

**13·20　最后才移交 fd**　[新 L1224–1244](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1224)

> 新 L1239 `importedShmFd_ = std::exchange(file.fd, -1);`

`HAL` 注册失败要同时撤 `VA` 记录和映射。成功再提交基址、大小、文件身份、`rank` 与 `GVA`。`std::exchange`(`file.fd`,-1) 把原 `fd` 给 `importedShmFd_`，避免临时对象析构重复关闭。

**13·21　哪个场景要做 HAL 注册**　[新 L1245–1261](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1245)

> 新 L1248 `(options_.dataOpType & HYBM_DOP_TYPE_DEVICE_URMA) == 0U) {`

`ASCEND_950`、独立部署、含 `DEVICE_URMA` 才进入。按逻辑卡号注册整个 `mapSize`，成功记 `localShmHalRegistered_`。这是 `Proxy` 使用同机映射的登记，另有 `Provider` 逐卡导出内存 `Key` 的登记。

**13·22　本地有效长度来自谁**　[新 L1262–1274](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1262)

> 新 L1265 `return {GetProviderGvaBase(options_.rankId), allocatedSize_};`

`Provider` 取自己窗口起点和 `allocatedSize_`。`Proxy` 必须已经映射且能找到本地 `Provider` 的描述，取其实际 `gva` 与 `size`。查不到就返回空范围。不能直接把整个 `maxSize` 当有效切片。

**13·23　按顺序判断四类地址**　[新 L1275–1289](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1275)

> 新 L1287 `if (rank != localProviderRank_ && importedProviders_.count(rank) != 0U) {`

默认角色或不落入 `DRAM` 窗口返回默认 `LOCAL_HOST`。属于本地且整个请求在切片内才是 `LOCAL_PROVIDER_SHM`。其余若 `rank` 不等于 `localProviderRank_` 且已导入则返回 `REMOTE_PROVIDER`。远端这一步没有再次按真实切片长度检查。

**13·24　为什么窗口里的洞必须报错**　[新 L1290–1300](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1290)

> 新 L1298 `return {AddressScope::UNKNOWN, rank};`

已进入 `rank` 窗口却无法归入有效池时，返回 `UNKNOWN` 并携带 `rank`。原子比较交换抑制重复告警，即使没有第二条日志，后续查询仍会返回 `UNKNOWN`。

**13·25　单笔和批量共享分类函数**　[新 L1301–1316](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1301)

> 新 L1305 `return ClassifyGvaLocked(gva, size, localBase, localSize);`

单笔在读锁下拿本地范围再 `ClassifyGvaLocked`。批量同样只获取一次范围，用同一个 `lambda` 分别扫源和目的。每次调用 `lambda` 都有独立的 `begin`、`length`、`last`。

**13·26　连续地址怎样命中缓存**　[新 L1317–1336](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1317)

> 新 L1328 `begin = scope == AddressScope::REMOTE_PROVIDER ? GetProviderGvaBase(last.rank) : localBase;`

起点和整个长度都落入上次有效区间时直接复用 `last`。未命中再完整分类。缓存本地时用真实切片，缓存远端时用 `rank` 窗口。`LOCAL_HOST` 和 `UNKNOWN` 不会写入新缓存。

**13·27　Provider 为什么还要目录锁**　[新 L1337–1354](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1337)

> 新 L1351 `localShmFd_ = HostShmPool::CreateFile(shmPath, true);`

新文件尚未创建时无从锁定新 `inode`。先打开目录并加排他锁，再执行 `CreateFile`(`path`,`true`)，把旧文件回收与新建串行化。作用域守卫在函数退出时关目录 `fd`。

**13·28　创建本地池的两条路线**　[新 L1355–1380](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1355)

> 新 L1372 `!HostShmPool::MapFile(path, localVirtualBase_, options_.size, localShmFd_, false, interleave)) {`

设备 `RDMA` 且未启用指定性能标志时才请求交错分配。`memfd` 分支尝试大页，失败直接报错，成功保存 `pid` 和模式。具名文件分支用目录锁创建，再 `MapFile` 且 `preallocate`=`false`。最终把虚拟基址和申请大小记作本地池。

<details>
<summary>自测 · 已正确映射本机池，1096 读 5 字节能被当成远端池吗？</summary>

不能。只剩 4 字节，未通过本机范围检查；`rank` 又等于 `localProviderRank_`，进不了远端分支。若仍位于该 `rank` 的窗口内，结果就是 `UNKNOWN`。

</details>

**对照阅读**　[10 hybm_conn_based_segment.h](#f10) · [01 hybm_host_shm_util.cpp](#f01) · [04 hybm_copy_group_classifier.cpp](#f04) · [06 hybm_entity_default.cpp](#f06) · [42 hybm_conn_based_segment_test.cpp](#f42) · [08 hybm_conn_based_provider.cpp](#f08)

---

<a id="f36"></a>

## 36　smem_group_manager_server.h

**Provider 离开时服务端记住什么**　成员退出 · 修改 · +8 / −0

`src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h) · [回到目录](#文件索引)

以 `Provider` 1 等待两个 `peer` 0、3 为例。主表的键是离开的 1，内表的键分别是 0 与 3，值是对应的 `REMOVE` 请求号。

**1　接口为什么接一个函数**　[新 L253–259](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h#L253) / [旧 L253–258](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h#L253)

> 新 L256 `void ReplyAfterRemoval(uint32_t rank, std::function<void()> reply);`

`ReplyAfterRemoval` 接收 `rank` 和稍后执行的动作。组管理器决定何时可以回，实际回复内容仍由 `TCP` 服务提供。

**2　如何表达某个参与者已经离开**　[新 L309–315](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h#L309) / [旧 L308–313](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h#L308)

> 新 L312 `void ClearPeerFromPendingLeavesLocked(uint32_t peerRank) noexcept;`

`ClearPeerFromPendingLeavesLocked` 从所有待退出项中去掉这个 `peer`。后缀 `Locked` 提示读调用方是否已经持有 `mutex_`。

**3　三项状态各自的生命周期**　[新 L396–407](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h#L396) / [旧 L394–399](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h#L394)

> 新 L404 `std::unordered_map<uint32_t, PendingLeave> pendingLeaves_;`

`peers` 记录还在等谁，`deadline` 限定最长等到何时，`reply` 保存一次回复动作。`pendingLeaves_` 外层按离开的 `Provider` `rank` 索引。

<details>
<summary>自测 · peers[0]=0 可以确认请求号为 0 的 ACK 吗？</summary>

不可以。0 是尚未填入有效请求号的占位值，`OnControlAck` 要求非零且完全相等。

</details>

**对照阅读**　[35 smem_group_manager_server.cpp](#f35) · [37 smem_tcp_config_store_server.cpp](#f37) · [47 test_group_manager.cpp](#f47)

---

<a id="f35"></a>

## 35　smem_group_manager_server.cpp

**手推一次 REMOVE 应答**　成员退出 · 修改 · +101 / −3

`src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp) · [回到目录](#文件索引)

假设 `rank` 1 正常请求退出，与 0、3 有连接。`Checkout` 先写 {0→0,3→0}。发送时填 {0→41,3→52}。0 对 41 回复成功，3 随后断链，看下面哪些路径会让回调执行。

### 三次 ACK，只有一次删表

Provider 0 发出 LEAVE 17。服务端向 peer 1 发出 REMOVE 42。假设没有超时和断链。

```
1048      for (auto &kv : targetRankRes) {
1049          uint32_t targetRankId = kv.first;
1050          if (kv.second != 0) {
1051              STORE_LOG_INFO("[GM][Server][Event] ackOp=" << tag << " src=" << senderRankId << " tgt=" << targetRankId);
1052              continue;
1053          }
1054          if (ackOp == CONTROL_REMOVE_FROM_WHITELIST_ACK) {
1055              auto leave = pendingLeaves_.find(targetRankId);
1056              if (leave != pendingLeaves_.end()) {
1057                  auto &peers = leave->second.peers;
1058                  auto it = peers.find(senderRankId);
1059                  if (it != peers.end() && requestId != 0 && it->second == requestId) {
1060                      peers.erase(it);
1061                      if (peers.empty()) {
1062                          driverCond_.notify_one();
1063                      }
1064                  }
1065              }
1066              continue;
1067          }
```

- **Checkout**　`pendingLeaves_[0].peers[1]` 初值为 0，`SendBatchAddRemove` 将它改为 42。
- **收到 41，结果成功**　`senderRankId` 为 1，`targetRankId` 为 0。编号不符，保留 42。
- **收到 42，结果失败**　`kv.second` 非零，在进入 `REMOVE` 分支前 `continue`。仍保留 42。
- **收到 42，结果成功**　编号相符，删除 `peer` 1。内表空，唤醒驱动。驱动移出回复并删掉外层项，锁外执行回调。

### 逐段对照

**1　防止旧身份尚未收尾时重新加入**　[新 L204–213](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L204) / [旧 L204–209](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L204)

> 新 L207 `if (pendingLeaves_.count(info.rankId)) {`

当 `pendingLeaves_` 还含这个 `rank`，新加入直接返回 `SM_ERROR`。等驱动线程清掉旧项，才有机会复用这个 `rank`。

**2　重连入口也检查**　[新 L346–355](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L346) / [旧 L342–347](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L342)

> 新 L349 `if (pendingLeaves_.count(rankId) != 0U) {`

即使没有走全新加入流程，标记重连时也会忽略仍在退出的 `rank`，避免刚下线的连接状态被重新置回。

**3　清理别人的等待项**　[新 L373–391](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L373) / [旧 L365–370](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L365)

> 新 L380 `if (leave.peers.erase(peerRank) > 0 && leave.peers.empty()) {`

逐个遍历待退出的 `Provider`，删除对应 `peer`。只有本次确实删掉并让某一内表为空才唤醒驱动。这里没有在锁内调用网络回复。

**4　哪些人需要等**　[新 L433–452](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L433) / [旧 L412–422](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L412)

> 新 L445 `leave.deadline = std::chrono::steady_clock::now() + std::chrono::seconds(5);`

`reqId` 非零且角色为 `Provider` 才创建等待项。把自己从别人的等待集合中清掉，再为自己的 `connectedPeers` 写入 0 占位，以 `steady_clock` 设置 5 秒截止时间。

**5　回调可能晚于等待结束**　[新 L457–474](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L457) / [旧 L427–432](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L427)

> 新 L464 `if (it != pendingLeaves_.end()) {`

加锁找到条目就保存回调并返回。若根本无需等待，或驱动已删掉该项，解锁后立刻调用。两种顺序都有回复路径。

**6　忽略旧链路状态包**　[新 L611–620](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L611) / [旧 L569–574](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L569)

> 新 L614 `if (pendingLeaves_.count(rankId) != 0U) {`

旧 `LNKSRSP` 在退出途中迟到时，按 `pendingLeaves_` 拒绝。否则一条旧响应可能改变正在拆除的关系。

**7　何时把回复移出表**　[新 L908–931](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L908) / [旧 L862–869](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L862)

> 新 L924 `if (leave.reply) {`

还有 `peer` 且未到期就跳过。否则若仍有 `peer`，记录超时告警。把存在的 `reply` 移入局部向量，再 `erase` 这一项。5 秒是判断阈值，实际执行还受驱动调度影响。

**8　解锁后执行回调**　[新 L949–957](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L949) / [旧 L887–892](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L887)

> 新 L952 `for (auto &reply : replies) {`

驱动退出内部临界区再遍历 `replies`，避免网络发送时一直持有组管理锁。移出后表里已经没有同一份回调。

**9　ACK 四项对齐才删除**　[新 L1051–1070](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1051) / [旧 L986–991](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L986)

> 新 L1054 `if (ackOp == CONTROL_REMOVE_FROM_WHITELIST_ACK) {`

前文已跳过 `kv.second` 非零的失败结果。`REMOVE` 成功应答还要求目标 `rank` 命中外表、发送者命中内表、请求号非零且相等。例如 0 发来 40 不能清掉 41。删至空只唤醒驱动。

**10　peer 突然断线**　[新 L1131–1137](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1131) / [旧 L1052–1057](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1052)

> 新 L1134 `ClearPeerFromPendingLeavesLocked(rankId);`

在示例中若 3 断线，`ClearPeerFromPendingLeavesLocked`(3) 会让最后一项消失，驱动可处理回复。服务端没有收到 3 的成功证明。

**11　请求号在哪填**　[新 L1197–1206](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1197) / [旧 L1117–1122](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1117)

> 新 L1202 `leave->second.peers[srcRank] = reqId;`

循环中的 `t`->`dstRank` 是离开的目标，`srcRank` 是接收 `REMOVE` 指令的 `peer`。发送前填本批 `reqId`，与 `OnControlAck` 中的 `targetRankId`、`senderRankId` 正好对应。

**12　连指令也没发出怎么办**　[新 L1208–1229](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1208) / [旧 L1124–1133](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1124)

> 新 L1212 `if (op == SendOp::REMOVE && sendRet != 0) {`

打包为空视作 -1，否则使用 `sender_` 的返回值。仅 `REMOVE` 发送失败时去掉该 `peer` 对应的等待项，必要时唤醒驱动。函数仍把真实发送结果交回调用者。

**13　Stop 清理剩余等待**　[新 L1473–1480](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1473) / [旧 L1377–1382](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1377)

> 新 L1477 `pendingLeaves_.clear();`

停止时在锁下清 `pendingLeaves_`。直接 `clear` 会销毁未移出的回调，此行没有逐一发送成功消息。正常退出和服务停止要分开推理。

<details>
<summary>自测 · 收到退出成功，能否推出每个 peer 都成功完成了 RemoveRanks？</summary>

不能。匹配的成功 `ACK` 可以消项，发送失败、`peer` 离开或断链也会消项，超时还能结束等待。成功回复说明服务端结束了这次等待。

</details>

**对照阅读**　[36 smem_group_manager_server.h](#f36) · [37 smem_tcp_config_store_server.cpp](#f37) · [47 test_group_manager.cpp](#f47) · [20 device_urma_transport_manager.cpp](#f20)

---

<a id="f38"></a>

## 38　smem_tcp_config_store_server.h

**延迟发送为什么要改成 static**　成员退出 · 修改 · +2 / −1

`src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.h`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.h) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.h) · [回到目录](#文件索引)

查看调用方的 `lambda` 捕获列表。回调可能晚于请求处理函数执行，若只需要 `context` 就可以避免捕获服务实例。

**1　保留参数，去掉隐式对象**　[新 L209–216](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.h#L209) / [旧 L209–215](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.h#L209)

> 新 L212 `static void ReplyWithMessage(const ock::acc::AccTcpRequestContext &ctx, int16_t code,`

请求上下文、状态码和消息仍是原来的参数。加 `static` 后可以在仅捕获 `context` 的回调里直接调用。

<details>
<summary>自测 · static 成员函数还能直接访问实例的 groupManager_ 吗？</summary>

不能。选择延迟时间的工作由外面的 `HandleControlLeave` 完成，回调只需要执行 `ReplyWithMessage`。

</details>

**对照阅读**　[37 smem_tcp_config_store_server.cpp](#f37) · [35 smem_group_manager_server.cpp](#f35)

---

<a id="f37"></a>

## 37　smem_tcp_config_store_server.cpp

**TCP 请求在哪一行真正回复**　成员退出 · 修改 · +8 / −2

`src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp) · [回到目录](#文件索引)

把 `HandleControlLeave` 的成功分支和组管理器的 `ReplyAfterRemoval` 放在一起读。服务先把退出工作交给管理器，再让管理器决定何时执行发送。

**1　关闭 TCP 前先停什么**　[新 L200–208](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L200) / [旧 L200–205](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L200)

> 新 L203 `if (!afterFork && groupManager_ != nullptr) {`

正常 `Shutdown` 且 `groupManager_` 存在时先 `Stop`，再检查 `TCP` 服务是否为空。让可能仍会发送回复的管理器先停下来。`afterFork` 会跳过这处提前停止。

**2　为什么仍能看到第二次 Stop**　[新 L223–231](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L223) / [旧 L220–226](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L220)

> 新 L227 `groupManager_->Stop();`

后面的调用加了空指针保护。普通路径在 `TCP` 对象存在时可能两次到达 `Stop`，阅读时不要把两个 `if` 当作互斥分支。`afterFork` 路径也可能到达此处。

**3　成功回复变成一个动作**　[新 L2024–2031](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2024) / [旧 L2019–2025](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2019)

> 新 L2028 `[context] { ReplyWithMessage(context, StoreErrorCode::SUCCESS, "success"); });`

`lambda` 按值捕获 `context`，待执行时仍发送 `SUCCESS`。此处没把超时原因编码到消息里。配合第 35 号文件就能解释为什么成功回复无法逐个证明 `peer` 的清理结果。

<details>
<summary>自测 · 没有建立 pendingLeaves_ 条目的普通退出会多等 5 秒吗？</summary>

不会。`ReplyAfterRemoval` 查不到条目就解锁并立刻执行回调。

</details>

**对照阅读**　[38 smem_tcp_config_store_server.h](#f38) · [35 smem_group_manager_server.cpp](#f35) · [47 test_group_manager.cpp](#f47)

---

<a id="f29"></a>

## 29　urma_provider_protocol.h

**被删除的六类专用消息**　旧实现去向 · 删除 · +0 / −34

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.h`

[基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.h) · [回到目录](#文件索引)

按一次连接的时间顺序看 `HELLO`、`OFFER`、`READY`、`ACK`，再看 `DRAIN`、`QUIESCED`。它们是旧 `URMA` 专用控制连接上的消息。`SMEM` 的 `REMOVE` `ACK` 属于另一套协议。

**1　哪些字段只在旧握手中流动**　[旧 L1–30](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.h#L1)

> 旧 L28 `TransportPrivateData privateData{};`

`rank`、`phyId`、协议位和 `privateData` 用于商量端点。`OFFER` 还带池信息、端口字段和 `memoryKey`。新实现不再用一个 `OFFER` 集中携带这些内容。

**1·2　消失的是专用编解码入口**　[旧 L31–34](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.h#L31)

> 旧 L31 `ProviderDeadline UrmaProviderDeadline();`

截止时间、发送和接收函数对应旧控制 `socket`。新选卡直接处理 `TransportRankPrepareInfo`。不能把旧消息的网络字节格式当作 `CARD_LIST` 的布局。

<details>
<summary>自测 · 删掉此头文件意味着不用交换端点了吗？</summary>

仍要交换。端点随实体，内存 `Key` 随切片，单卡层根据 `rank` 构造通道描述。

</details>

**对照阅读**　[28 urma_provider_protocol.cpp](#f28) · [24 urma_provider_control_server.cpp](#f24) · [30 urma_proxy_transport_manager.cpp](#f30) · [06 hybm_entity_default.cpp](#f06)

---

<a id="f28"></a>

## 28　urma_provider_protocol.cpp

**读懂删掉的报文编解码**　旧实现去向 · 删除 · +0 / −147

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp`

[基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp) · [回到目录](#文件索引)

把旧发送端和接收端对照。先写定长报头，再按消息种类选前缀，最后检查变长载荷。新版端点和内存分别有自己的长度检查。

**1　旧报头的单位是字节**　[旧 L1–27](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp#L1)

> 旧 L22 `constexpr uint16_t VERSION = 1U;`

`MAGIC` 和 `VERSION` 区分格式。报头 16 字节，`HELLO` 与 `OFFER` 的固定载荷前缀分别为 16 和 38 字节。根据两份 `Key` 的最大长度限制总载荷。

**1·2　Append 与 Read 是逆操作**　[旧 L28–50](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp#L28)

> 旧 L46 `ProviderDeadline UrmaProviderDeadline()`

前者从高字节到低字节追加，后者每步左移 8 位再放入下一字节。`Invalid` 负责报错，`UrmaProviderDeadline` 从配置读取等待预算。

**1·3　Send 先检查消息种类与长度**　[旧 L51–80](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp#L51)

> 旧 L66 `if (message.type == UrmaProviderMessageType::OFFER) {`

成功的 `HELLO` 和 `OFFER` 才携带端点资料。`OFFER` 还写池地址、大小和内存 `Key` 等。把固定字段和变长部分拼好后才能知道总长度。

**1·4　先发头再发载荷**　[旧 L81–93](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp#L81)

> 旧 L85 `Append(header, static_cast<uint32_t>(message.status), 4);`

写入种类、状态和实际长度。非空载荷才需要第二次发送，两次共用截止时间。旧控制连接的发送失败属于握手错误。

**1·5　Receive 先验证报头**　[旧 L94–119](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp#L94)

> 旧 L94 `Result ReceiveUrmaProviderMessage(int fd, UrmaProviderMessage &message, ProviderDeadline deadline)`

读取固定长度后检查标记、版本、消息类型及长度上限。空载荷还要结合状态和种类判断是否合法，不能看到长度 0 就当握手成功。

**1·6　拆载荷时为什么校验对齐**　[旧 L120–147](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp#L120)

> 旧 L121 `if (!provider_control::RecvAll(fd, payload.data(), payload.size(), deadline)) {`

端点和池 `Key` 以 `uint64_t` 存，收到的长度按字节给出。要校验前缀、两段长度、总长和 8 字节对齐，再复制进对应对象。新版每卡内存段改用 `word` 计数。

<details>
<summary>自测 · 旧 OFFER_PREFIX_SIZE 能不能拿来定位新版第二张卡？</summary>

不能。新版跳过 `CARD_LIST` 首字后，每张卡按 `sizeof`(`Endpoint`) 和该卡 `words` 前进。

</details>

**对照阅读**　[29 urma_provider_protocol.h](#f29) · [18 multi_device_transport_manager.cpp](#f18) · [06 hybm_entity_default.cpp](#f06)

---

<a id="f27"></a>

## 27　urma_provider_device.h

**旧设备对象同时保管了哪两种状态**　旧实现去向 · 删除 · +0 / −64

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h`

[基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h) · [回到目录](#文件索引)

旧 `UrmaProviderDevice` 既绑定一张物理卡，又持有一段主机池的映射。新实现拆成 `Card` 和按地址索引的 `Registration`。

**1　对外能拿到哪些信息**　[旧 L1–52](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h#L1)

> 旧 L24 `Result Open(uint32_t userDeviceId, const TransportOptions &options, bool passive);`

旧类暴露 `Transport`、物理号、上下文和注册状态。服务端选卡和 `Proxy` 转发都直接依赖这个包装类。

**1·2　拆分成员的去向**　[旧 L53–64](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h#L53)

> 旧 L59 `void *hostAddr_{nullptr};`

`manager_`、`context_`、`logicId_`、`phyId_` 对应新 `Card`。`hostAddr_` 和映射、注册责任分散到区域记录与逐卡 `Binding`。清理是否完整由关闭结果和具体地址的残留查询表达。

<details>
<summary>自测 · 旧 mapped_ 在新代码里对应什么？</summary>

映射这一责任对应 `Binding.mapped`，设备地址在注册当次放入 `region.deviceVa`。一个是布尔状态，一个是地址值。

</details>

**对照阅读**　[26 urma_provider_device.cpp](#f26) · [19 multi_device_transport_manager.h](#f19) · [18 multi_device_transport_manager.cpp](#f18)

---

<a id="f26"></a>

## 26　urma_provider_device.cpp

**旧设备打开、映射和关闭怎样迁移**　旧实现去向 · 删除 · +0 / −121

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp`

[基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp) · [回到目录](#文件索引)

按顺序把这里的 `Open`、`RegisterMemory`、`Close` 对到多卡管理器的 `OpenDevice`、`Binding::Register` 和 `Binding::Release`。

**1　析构失败保活**　[旧 L1–31](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp#L1)

> 旧 L28 `retained->push_back(std::move(manager_));`

旧包装尝试清理，发现仍有资源时保留 `manager` 的所有权。新版实体在独立关闭失败时会连同后备内存一并保留。

**1·2　Open 先决定被动身份**　[旧 L32–56](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp#L32)

> 旧 L32 `Result UrmaProviderDevice::Open(uint32_t userDeviceId, const TransportOptions &options, bool passive)`

旧对象传 `passive`，再调用指定用户号的开卡入口，记录上下文及逻辑、物理设备号。现在通过 `options` 传用户号，按卡保存上下文，移除被动身份。

**1·3　池只注册一次的模型**　[旧 L57–82](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp#L57)

> 旧 L76 `if (manager_->RegisterMappedHostMemory(mr, reinterpret_cast<uint64_t>(mapped_)) != BM_OK) {`

旧代码用 `logicId_` 调 `HAL` 得到 `mapped_`，再调用 `RegisterMappedHostMemory`。新版用 `region.deviceVa` 传入普通 `RegisterMemoryRegion`，外层按地址逐卡追踪。

**1·4　Close 的先后依赖**　[旧 L83–121](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp#L83)

> 旧 L85 `if (closeFailed_) {`

先保证传输侧已关闭，再到正确的设备上下文撤 `HAL` 映射。旧 `closeFailed_` 与 `CleanupComplete` 组合记录异常。新版逐卡关闭后按 `Binding` 的剩余标志处理。

<details>
<summary>自测 · 为什么新代码需要每个地址各自有一个 bindings 数组？</summary>

一张卡只记录一个 `mapped_` 无法区分多个区域在不同卡上的成功、失败与重试状态。

</details>

**对照阅读**　[27 urma_provider_device.h](#f27) · [18 multi_device_transport_manager.cpp](#f18) · [20 device_urma_transport_manager.cpp](#f20)

---

<a id="f25"></a>

## 25　urma_provider_control_server.h

**旧控制服务为什么牵涉拷贝、连接和退出**　旧实现去向 · 删除 · +0 / −111

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h`

[基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h) · [回到目录](#文件索引)

从成员反推该类的四项职责。既维护监听与会话，又保管设备集合和池地址，还接受 `Provider` 主动拷贝请求。

**1　拷贝选项为什么带 peerClient**　[旧 L1–53](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h#L1)

> 旧 L28 `UrmaProxyTransportManager *peerClient;`

旧 `Provider` 主动复制需要额外的外连客户端，所以专用参数同时携带 `segment`、`peerClient`、`stream` 和 `flags`。新版由实体构造 `ExtOptions` 给普通算子。

**1·2　会话旗标读法**　[旧 L54–67](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h#L54)

> 旧 L63 `std::atomic<bool> quiesced{false};`

`ready` 允许对外报告可用，`closing` 阻止继续使用，`exposed` 跟踪是否已对外暴露，`quiesced` 与退出握手有关，`ended` 标记会话工作结束。多个原子量表达不同阶段。

**1·3　从函数名读旧状态变化**　[旧 L68–89](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h#L68)

> 旧 L68 `void HandleClient(std::shared_ptr<Session> session, uint64_t removalGeneration);`

接受会话、筛选卡、准备 `OFFER`、完成握手、进入退出监听、释放会话。每步都可能失败，旧控制服务要维护这些阶段之间的衔接。

**1·4　容器和线程**　[旧 L90–111](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h#L90)

> 旧 L94 `uint64_t removalGeneration_{0};`

`cards_` 管设备，`sessions_` 按 `rank` 查找，`accepted_` 与 `workers_` 管已接受的会话和线程。`removalGeneration_` 区分旧握手，`listenFd_` 用于接收连接。删除的是这套专用服务的状态。

<details>
<summary>自测 · sessions_ 的键与新 routes_ 一样是 rank，值有什么差别？</summary>

旧值是带 `socket`、状态和卡的 `Session`，新值只是 `cards_` 的本地下标。通道状态由单卡层维护。

</details>

**对照阅读**　[24 urma_provider_control_server.cpp](#f24) · [19 multi_device_transport_manager.h](#f19) · [06 hybm_entity_default.cpp](#f06) · [35 smem_group_manager_server.cpp](#f35)

---

<a id="f24"></a>

## 24　urma_provider_control_server.cpp

**旧 Provider 服务的每项工作去了哪里**　旧实现去向 · 删除 · +0 / −639

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp`

[基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp) · [回到目录](#文件索引)

建议与第 30 号文件交叉读。服务端收到 `HELLO` 后选卡并回 `OFFER`，客户端处理后回 `READY`，服务端才回 `ACK`。新实现把选卡放在两端的传输准备阶段，成员退出协调放在 `SMEM`。

**1　Init 在传输设备之外还建了什么**　[旧 L1–77](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L1)

> 旧 L28 `UrmaProviderControlServer::Session::~Session()`

旧服务逐设备打开并保存可用卡，还创建监听 `socket` 和控制 `URL`。`Session` 析构处理自己的 `fd`。新版多卡管理器仍枚举设备，但不再为这次 `URMA` 握手创建该监听服务。

**1·2　一次登记与启动**　[旧 L78–114](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L78)

> 旧 L88 `rank_ = providerRank;`

保存池地址、大小、`rank` 和 `GVA`，给每张卡注册池。`Start` 开启接受连接的线程，`Send` 用会话内互斥锁串行化发送。新版注册入口来自实体分配切片。

**1·3　AcceptLoop 如何管理生命周期**　[旧 L115–147](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L115)

> 旧 L115 `void UrmaProviderControlServer::AcceptLoop()`

接收时保存移除代次，回收已经结束的工作线程，限制同时保管的会话数量，然后分配新的工作线程。它服务于旧控制连接。

**1·4　HandleClient 串起握手**　[旧 L148–175](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L148)

> 旧 L148 `void UrmaProviderControlServer::HandleClient(std::shared_ptr<Session> session, uint64_t removalGeneration)`

读取 `HELLO`、准备 `OFFER`、完成握手并处理退出消息。中途失败要根据已暴露的状态选择回复或清理，最后标记会话结束。

**1·5　如何拒绝过期会话**　[旧 L176–211](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L176)

> 旧 L209 `return !accepting_ || expired || sessions_.count(rank) != 0;`

检查 `HELLO` 字段、`rank`、当前会话与移除代次。若连接先被 `accept`，随后该 `rank` 被移除，迟到的工作线程不能再把旧请求当新会话。对应旧测试第 45 号。

**1·6　旧选卡只在服务端进行**　[旧 L212–236](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L212)

> 旧 L217 `if (card->Transport().CanConnectPeer(privateData))`

先按 `CanConnectPeer` 过滤，再找与来访者物理号相同的卡。找不到就按来访 `rank` 对候选数取模。新 `SelectMatchedCards` 把本地和对端的下标都考虑在内。

**1·7　OFFER 内发生了真正的 Prepare**　[旧 L237–265](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L237)

> 旧 L254 `ret = manager.Prepare(prepare);`

切到选中的卡，读取端点和池 `Key`，把 `HELLO` 里的端点放进 `prepare.options`。先调用 `manager.Prepare`，再发 `OFFER`，随后按剩余预算等就绪。新版实体导入也可能在 `ConnectRank` 之前就建通道。

**1·8　最后一次确认**　[旧 L266–296](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L266)

> 旧 L273 `if (ret == BM_OK && (ready.type != UrmaProviderMessageType::READY || ready.status != BM_OK)) {`

接收 `READY` 并检查成功状态，再检查本端是否正在关闭，回 `ACK`。更新 `ready` 还要满足会话没在并发退出。

**1·9　谁在等待 QUIESCED**　[旧 L297–334](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L297)

> 旧 L310 `if (message.type != UrmaProviderMessageType::QUIESCED || message.status != BM_OK) {`

握手后轮询 `socket`。接收对端停止使用的通知并更新会话状态。`DrainPeerSession` 在单卡移除后再次检查会话身份。新 `URMA` 已无这段专用收发循环。

**1·10　主动移除一批 rank**　[旧 L335–379](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L335)

> 旧 L340 `if (!ranks.empty()) {`

推进移除代次，逐 `rank` 标记关闭、发送 `DRAIN`、等待答复并尝试释放。新版要分开看单卡阻止新提交和 `SMEM` 有期限地等 `REMOVE` `ACK`，两层的返回值不等价。

**1·11　回收已经结束的会话**　[旧 L380–423](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L380)

> 旧 L408 `ret = session->card->Transport().RemoveRanks({rank});`

在锁内找到旧 `Session`，锁外处理底层 `RemoveRanks`，再按会话身份处理容器。新多卡 `RemoveRanks` 也有重新核对步骤，但核对的是路由下标。

**1·12　连接状态和清卡**　[旧 L424–463](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L424)

> 旧 L430 `if (it == sessions_.end() || !it->second->ready || it->second->closing ||`

查询先验证会话状态，再切上下文查底层，最后再次看 `ready` 和 `closing`。枚举 `peer` 与清理卡也基于 `sessions_`。新版从导入表、路由和子对象查询协议。

**1·13　旧 Provider 允许哪些请求**　[旧 L464–478](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L464)

> 旧 L467 `BM_ASSERT_LOG_AND_RETURN(direction == HYBM_GLOBAL_HOST_TO_GLOBAL_HOST && options.stream == nullptr &&`

限定同步 `GLOBAL_HOST_TO_GLOBAL_HOST`、空 `stream`、`flags` 为 0，同时必须有外连客户端和内存段。新入口经实体分类后交算子，具体支持范围还要看实际算子。

**1·14　单条判断读或写**　[旧 L479–515](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L479)

> 旧 L480 `const UrmaProviderCopyOptions &options) noexcept`

检查哪端在本池，找出另一端的 `Provider`，验证范围，按读写方向交给客户端。新代码把地址分类与传输调用分开，见 9、4、6、18 号文件。

**1·15　把批次切成小组**　[旧 L516–556](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L516)

> 旧 L520 `if (prepare != BM_OK) {`

旧实现依照数量上限切块，逐项检查源、目的和对端池并保留分组下标。新版先由实体按作用域分组，再经 `Compose` 按协议、`MultiDevice` 按卡拆分。

**1·16　提交后还要等完成**　[旧 L557–605](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L557)

> 旧 L588 `Result UrmaProviderControlServer::RegisterPeerPool(UrmaProxyTransportManager &client) const`

构造子批次，异步提交并对需要等待的 `rank` 做同步。`RegisterPeerPool` 为 `Provider` 的专用外连客户端补注册。新版相应工作分到批量提交与标准区域注册。

**1·17　Stop 为什么这么长**　[旧 L606–639](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L606)

> 旧 L611 `if (listenFd_ >= 0)`

停监听、移除 `peers`、打断剩余会话、等待工作线程、关闭 `fd` 并检查卡清理。新版 `URMA` 不再维护这些专用线程，单卡清理和实体保活仍不能省略。

<details>
<summary>自测 · 旧 SelectCard 只拿一名来访者的 phyId 和 rank，为什么新函数要拿两边的完整候选？</summary>

双方都可能是多卡 `Provider`，都要独立选出相容的同一对卡。新函数还要返回本地下标与裁剪后的远端资料。

</details>

**对照阅读**　[25 urma_provider_control_server.h](#f25) · [30 urma_proxy_transport_manager.cpp](#f30) · [18 multi_device_transport_manager.cpp](#f18) · [35 smem_group_manager_server.cpp](#f35)

---

<a id="f31"></a>

## 31　urma_proxy_transport_manager.h

**旧 Proxy 的状态怎么读**　旧实现去向 · 删除 · +0 / −89

`src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.h`

[基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.h) · [回到目录](#文件索引)

当时一份 `providers_` 描述可以先存在，真正连上要再有一个 `ready` 的 `Link`。不要把知道对端和已经能读写对端混在一起。

**1　对外看起来像普通传输管理器**　[旧 L1–58](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.h#L1)

> 旧 L28 `return device_->Transport().CurrentThreadPendingCount();`

它实现注册、准备、连接、同步与读写，却还提供若干具体类型专用入口。现在大部分调用直接落到 `DeviceUrma` 或 `MultiDevice`，能力由通用接口表达。

**1·2　Link 如何表达退出中**　[旧 L59–79](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.h#L59)

> 旧 L64 `std::atomic<bool> draining{false};`

除了 `fd`，还有 `ready`、`draining`、`quiesced`、`failed`。旧握手和退出函数分别改变这些位，读写前会查它们。新实现不再保有这条专用 `TCP` 链路。

**1·3　两张旧表与控制线程**　[旧 L80–89](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.h#L80)

> 旧 L86 `std::thread controlThread_;`

`providers_` 保存准备资料，`links_` 对应连接对象，`controlThread_` 接收服务端主动消息。新版对应资料在实体表与传输层，连接生命周期由单卡和组管理共同处理。

<details>
<summary>自测 · 旧 links_ 非空能保证对外报告连接成功吗？</summary>

不能。还要检查 `ready`、`draining` 等状态以及底层协议。新机制同样要区分存在路由与实时连通。

</details>

**对照阅读**　[30 urma_proxy_transport_manager.cpp](#f30) · [24 urma_provider_control_server.cpp](#f24) · [16 compose_transport_manager.cpp](#f16) · [20 device_urma_transport_manager.cpp](#f20)

---

<a id="f30"></a>

## 30　urma_proxy_transport_manager.cpp

**逐段还原旧 Proxy 客户端**　旧实现去向 · 删除 · +0 / −523

`src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp`

[基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp) · [回到目录](#文件索引)

这份文件最值得追的是 165–350 行。它把准备资料、建立 `TCP`、协商端点、创建设备通道、允许发 `IO` 分成几步。新版本能在导入端点时就准备通道。

**1　ValidPoolOffer 检查什么**　[旧 L1–60](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L1)

> 旧 L27 `bool ValidPoolOffer(const UrmaProviderMessage &offer)`

旧代码先检查池及导出 `Key` 的布局，再按描述头和段长度推进指针。任何一项越过剩余空间就拒收。新版本要分别看多卡外层解码与 `DeviceUrma` 内层导入。

**1·2　旧资源在哪析构**　[旧 L61–81](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L61)

> 旧 L61 `UrmaProxyTransportManager::Link::~Link()`

`Link` 关闭 `socket`，`Proxy` 尝试关闭设备并结束控制线程。清理不完整时保留设备对象。旧类消失后，这些专用 `socket` 与线程不再创建。

**1·3　OpenDevice 与 CloseDevice**　[旧 L82–123](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L82)

> 旧 L88 `if (closed_) {`

打开时记录选项、启动单设备生命周期。关闭时收集链接、移除 `rank`、结束控制线程和关设备。旧 `closed_` 还控制实例能否再次打开。

**1·4　登记与查询如何转发**　[旧 L124–164](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L124)

> 旧 L132 `if (!context.Valid()) {`

区域注册可额外传映射地址，先切入设备上下文再委托。反注册、区间查询、`Key` 查询和改写、`NIC` 与私有数据也通过底层取得。现在 `DVA` 通过通用 `region` 传递。

**1·5　Prepare 为什么不等于连接成功**　[旧 L165–199](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L165)

> 旧 L196 `Result UrmaProxyTransportManager::UpdateRankOptions(const HybmTransPrepareOptions &options)`

仅处理 `isProvider` 条目，补齐 `URL`，比较控制地址与池基址是否变化，必要时移除旧链接，再写入 `providers_`。`UpdateRankOptions` 复用准备逻辑。

**1·6　ConnectRank 先找到资料再发起连接**　[旧 L200–239](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L200)

> 旧 L211 `if (it == providers_.end() || closed_) {`

在已有 `provider` 描述上检查旧链接，准备本次 `Link` 和控制连接地址，再进入 `RunHandshake`。旧方案多了一条控制面的 `socket`。

**1·7　握手第一半**　[旧 L240–258](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L240)

> 旧 L253 `ret = AcceptProviderOffer(offer, info, rank, prepared);`

客户端构造 `HELLO`，附本端 `rank` 与传输资料。发出后等待 `OFFER`，交 `AcceptProviderOffer` 校验。两端可对照第 24 号文件的 `PrepareOffer`。

**1·8　接受 OFFER 时如何处理地址**　[旧 L259–279](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L259)

> 旧 L264 `offer.rank == rank && (offer.protocols & HYBM_DOP_TYPE_DEVICE_URMA) != 0U;`

确认消息类型、状态、目标 `rank`、`URMA` 协议以及池信息。把内存 `Key` 中用于访问的地址调整到本地视角，准备对端并记录是否进入已准备阶段。

**1·9　READY 和 ACK 谁先发**　[旧 L280–306](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L280)

> 旧 L295 `if (ret == BM_OK && (ack.type != UrmaProviderMessageType::ACK || ack.status != BM_OK)) {`

客户端将准备结果放入 `READY` 发送，等待服务端 `ACK`。返回成功前还要检查消息语义与当前状态，不能只看到一次 `send` 返回成功就宣布连接建立。

**1·10　握手失败如何收尾**　[旧 L307–328](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L307)

> 旧 L313 `if (prepared) {`

`prepared` 决定是否还需清理设备端已创建的资源。必要时通知 `QUIESCED`、移除 `rank`、关停连接。新实现把相应的部分失败处理放到各层 `Prepare` 回滚。

**1·11　退出先拦住新的 IO**　[旧 L329–349](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L329)

> 旧 L337 `if (!device_->Transport().IsRankDrained(rank))`

标记 `draining` 并清 `ready`，调用 `BeginRankDrain`。若 `IsRankDrained` 为假，旧函数当场返回 `BM_TIMEOUT`。确认本地没有在途 `IO` 后才尝试发送 `QUIESCED`。新单卡 `RemoveRanks` 的未排空分支要另读。

**1·12　RemoveRanks 负责收回什么**　[旧 L350–386](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L350)

> 旧 L375 `ret = device_->Transport().RemoveRanks({rank});`

逐个目标处理描述、链接、设备状态和 `socket`。失败路径可能需要后续清理。新版 `MultiDevice` 只在子层移除成功且路由下标仍一致时删路由。

**1·13　控制线程的工作**　[旧 L387–432](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L387)

> 旧 L414 `if (ret != BM_OK || message.type != UrmaProviderMessageType::DRAIN || message.status != BM_OK)`

轮询连接读取 `DRAIN`，更新状态，再尝试拿操作锁并确认 `Link` 仍是原对象，避免清理一个已经替换的连接。新版本不再维护这条 `URMA` 控制线程。

**1·14　为什么查询前后都检查**　[旧 L433–458](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L433)

> 旧 L450 `if (activeContext == nullptr) {`

先排除未就绪或正在退出的 `Link`，切上下文查询设备支持的协议，回到锁下复查状态。查询期间可能发生退出。

**1·15　单笔同步与异步读写**　[旧 L459–482](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L459)

> 旧 L461 `auto ret = ReadRemoteAsync(rank, local, remote, size);`

各包装函数围绕单卡调用做上下文和连接检查。新版单卡入口直接执行，多卡入口由 `Dispatch` 查路由并切上下文。读和写仍然使用不同成员函数。

**1·16　单目标批量与等待**　[旧 L483–506](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L483)

> 旧 L488 `: device_->Transport().ReadRemoteBatchAsync(rank, descriptor);`

旧包装按同一设备转交 `descriptor` 和同步请求。新单目标仍能走 `Dispatch`，多目标同步需要先按 `routes_` 聚合。

**1·17　跨目标提交前检查连接**　[旧 L507–523](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L507)

> 旧 L517 `if (rank != options_.rankId && QueryConnectedProtocols(rank, &context).empty())`

按 `rank` 对检查涉及的对端，再委托底层批量。新代码由 `Compose` 按协议、`MultiDevice` 按设备再次分组，保留原数组的下标。

<details>
<summary>自测 · 为什么旧 ConnectRank 很长，新单卡的 ConnectRank 看起来只剩等待？</summary>

旧客户端还要连控制 `URL`、收池资料、准备设备、完成握手。新版资料由导入流程提供，建通道在 `Prepare`，等待指定目标才留给 `ConnectRank`。

</details>

**对照阅读**　[31 urma_proxy_transport_manager.h](#f31) · [24 urma_provider_control_server.cpp](#f24) · [28 urma_provider_protocol.cpp](#f28) · [16 compose_transport_manager.cpp](#f16) · [20 device_urma_transport_manager.cpp](#f20)

---

<a id="f08"></a>

## 08　hybm_conn_based_provider.cpp

**删掉 861 行，哪些算法其实保留下来**　旧实现去向 · 删除 · +0 / −861

`src/hybm/csrc/mm/hybm_conn_based_provider.cpp`

[基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp) · [回到目录](#文件索引)

这个文件与旧服务端不同。大部分池操作仍存在，主去向是第 9 号文件 839 行以后和第 1 号文件 150 行以后。最值得对比的实质变化是本地有效区间按实际切片与本次长度判断。

**1　依赖搬到哪里**　[旧 L1–56](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L1)

> 旧 L53 `constexpr const char *HOST_PROVIDER_HUGEPAGE_DIR = "/dev/hugepages";`

头文件和路径常量随具体职责拆开。具名池固定前缀仍在连接段，目录、大页、文件锁和映射工具在 `HostShmPool`。

**1·2　恢复预留区与生成文件名**　[旧 L57–85](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L57)

> 旧 L67 `if (munmap(base, mapLen) != 0) {`

`ReleaseProviderMapping` 区分恢复预留和直接 `munmap`。节点身份后缀继续用于命名。新位置分别是连接段 842、861 行。

**1·3　打开具名文件**　[旧 L86–118](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L86)

> 旧 L86 `Result HybmConnBasedSegment::OpenProviderShm(const std::string &shmPath, ProviderShmFile &file) noexcept`

旧代码在函数中查询文件大小、设备号与 `inode`。新版 `OpenProviderShm` 处理打开和就绪状态，`ReadMetadata` 统一从 `fd` 查询身份。

**1·4　打开匿名文件**　[旧 L119–160](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L119)

> 旧 L131 `const std::string memfdPath = GetProviderMemfdPath(info);`

旧常量、路径拼接和重试改由 `HostShmPool::MemfdPath`、`OpenPeer` 处理。新连接段保留 `pid` 和 `fd` 校验及零长度处理。

**1·5　查找本机池**　[旧 L161–229](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L161)

> 旧 L167 `if (ret == BM_OK) {`

旧版把路径重试和选择目录分散在多个函数。新版 `OpenLocalProviderPool` 两种目录逐轮尝试，成功时把实际目录记在临时文件对象。

**1·6　选择路径与删除规则**　[旧 L230–269](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L230)

> 旧 L238 `std::string HybmConnBasedSegment::GetLocalProviderPoolPath(const HostExportInfo &info) const noexcept`

具名文件按路径管理，`memfd` 从进程描述符打开。新版仍保留 `GetLocalProviderPoolPath` 和 `UnlinkProviderShmFile`，固定地址 `mmap` 并入实际映射函数。

**1·7　本机批量快速路径仍然存在**　[旧 L270–321](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L270)

> 旧 L286 `auto **host = read ? params.sources : params.destinations;`

`TryLocalUrmaBatch` 的方向、条数、切片范围、流与引擎检查可以在新文件 981 行找到。`host` 数组中的全局地址仍按实际基址和偏移重写。

**1·8　映射和描述符分别撤销**　[旧 L322–368](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L322)

> 旧 L347 `void HybmConnBasedSegment::CloseImportedShmFd() noexcept`

重置本机拷贝器、撤 `HAL`、释放映射，再由 `CloseImportedShmFd` 关闭 `fd`。看新文件 1033–1075 行，不要因整个旧文件显示红色就推断流程被移除。

**1·9　预开与临时对象析构**　[旧 L369–395](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L369)

> 旧 L373 `if (info.memSegType != HYBM_DRAM_PROVIDER || !IsSameNodeShmPath(info.identity)) {`

锁外打开文件、由临时对象关闭未消费 `fd` 的模式仍保留。成功移交用 `exchange` 置 -1，避免错误路径或析构重复关闭。

**1·10　处理重复 Provider**　[旧 L396–455](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L396)

> 旧 L396 `Result HybmConnBasedSegment::ImportHostProvider(uint32_t index, const HostExportInfo &info,`

旧入口检查已导入描述，对本机映射进一步核对身份。新 `ImportHostProvider` 同时接受来自 `Provider` 与 `Proxy` 导入循环的调用，只有同机 `SHM` 的 `Proxy` 做映射。

**1·11　为什么必须比较文件身份**　[旧 L456–478](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L456)

> 旧 L461 `if (file.fd >= 0) {`

同名文件重建后原有映射仍可指向旧对象。新文件 1154 行仍需看预打开的 `fd` 何时取得，特别是路径在预打开之后才被替换的场景。

**1·12　把切片偏移加回实际基址**　[旧 L479–548](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L479)

> 旧 L482 `if (base == nullptr) {`

映射文件和登记切片是两个操作。新 1175–1243 行组织地址下界、文件长度检查、`VA` 登记、`HAL` 登记以及失败时逐步撤销。

**1·13　本机 URMA 注册**　[旧 L549–569](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L549)

新 `RegisterLocalShmForUrma` 只接收 `base` 和 `mapSize`，按设备与部署模式决定是否做 `HAL` 注册。调用者负责前后 `VA` 管理。

**1·14　旧单地址分类缺了哪个量**　[旧 L570–617](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L570)

> 旧 L588 `if (gva < windowBase + localShmSize_) {`

输入有 `gva`、`rank` 输出和窗口提示，没有本次 `size`。旧本机判断以 `localShmSize_` 为界，远端按已导入窗口判断。新代码显式传入 `localBase`、`localSize` 和 `size`。

**1·15　旧批量怎样减少查询**　[旧 L618–682](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L618)

> 旧 L621 `uint32_t rank = 0;`

通过窗口提示和已导入 `rank` 快照加速一串地址。新代码一次持有读锁，按地址与长度检查缓存，直接写出源和目的的 `AddressInfo`。

**1·16　回收旧文件**　[旧 L683–726](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L683)

> 旧 L683 `Result HybmConnBasedSegment::OpenAndLockLocalShm(const std::string &shmPath, int &fd) noexcept`

旧 `OpenAndLockLocalShm` 与 `CleanupStaleLocalShm` 负责创建、加锁、处理旧文件。新 `CreateFile` 复用这一职责，`Provider` 在外面再持目录锁。

**1·17　NUMA 交错映射**　[旧 L727–768](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L727)

> 旧 L733 `if (syscall(SYS_get_mempolicy, &policy, nullptr, 0, nullptr, 0) != 0) {`

设置临时线程内存策略、执行映射和恢复策略移到 `HostShmPool::Map`。新调用者通过 `interleave` 参数决定是否提出交错请求。

**1·18　锁目录再建文件**　[旧 L769–792](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L769)

> 旧 L769 `Result HybmConnBasedSegment::AcquireProviderShm(const std::string &shmPath) noexcept`

`AcquireProviderShm` 保留在连接段。新实现用作用域守卫保证目录 `fd` 退出时关闭，实际文件创建交给公共工具。

**1·19　旧匿名池创建助手**　[旧 L793–821](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L793)

> 旧 L793 `Result HybmConnBasedSegment::CreateProviderMemfd(bool interleave) noexcept`

`CreateProviderMemfd` 的分配与映射换成 `TryMapMemfd`。`Provider` 的 `pid`、模式及大页标志仍由上层 `MapProviderShm` 保存。

**1·20　总入口合并后的差异**　[旧 L822–861](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L822)

> 旧 L822 `Result HybmConnBasedSegment::MapProviderShm() noexcept`

新 `MapProviderShm` 使用公共工具处理匿名或具名后备，最后统一设置 `localShmBase_` 与 `localShmSize_`。普通段 `OFFLOAD` 的普通页重试不能照搬到 `Provider`。

<details>
<summary>自测 · 若旧映射长 4096，实际导出的本机切片只有前 2048，访问偏移 3000，为什么新旧可能不同？</summary>

旧 `ClassifyGvaLocked` 比较映射长度，可能判本机。新版 `Proxy` 比较切片长度，且排除同一个本地 `rank` 落入远端分支，在该窗口内得到 `UNKNOWN`。

</details>

**对照阅读**　[09 hybm_conn_based_segment.cpp](#f09) · [01 hybm_host_shm_util.cpp](#f01) · [10 hybm_conn_based_segment.h](#f10) · [42 hybm_conn_based_segment_test.cpp](#f42)

---

<a id="f39"></a>

## 39　hybm_compose_data_op_test.cpp

**同一批量接口为何会调用四次**　测试里的证据 · 修改 · +9 / −3

`test/ut/testcase/hybm/data_operator/hybm_compose_data_op_test.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/data_operator/hybm_compose_data_op_test.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/data_operator/hybm_compose_data_op_test.cpp) · [回到目录](#文件索引)

`HostComposeDataOp` 的快速路径有三种结果。读 `mock` 的 `will` 和 `then`，再数普通 `HostShm` 算子真正被调用的次数。

**1　四次输入只尝试三次快速路径**　[新 L1157–1176](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/data_operator/hybm_compose_data_op_test.cpp#L1157) / [旧 L1157–1170](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/data_operator/hybm_compose_data_op_test.cpp#L1157)

> 新 L1161 `.will(returnValue(std::optional<ock::mf::Result>{BM_ERROR}))`

前三次模拟返回错误、成功、空 `optional`，外层结果分别为错误、成功、成功，普通算子的累计次数依次为 0、0、1。第四次把本次 `localShmSegment` 设为空，直接走普通算子，累计为 2。这也检查没有沿用上次的段指针。

<details>
<summary>自测 · 第一次快速路径返回 BM_ERROR，为什么普通算子的计数仍是 0？</summary>

有值意味着这一实现已经接手请求，错误直接向上返回。只有 `nullopt` 代表没接手，可以选择普通路径。

</details>

**对照阅读**　[09 hybm_conn_based_segment.cpp](#f09) · [06 hybm_entity_default.cpp](#f06) · [03 hybm_data_op_device_urma.cpp](#f03)

---

<a id="f40"></a>

## 40　hybm_copy_group_classifier_test.cpp

**用五个数组下标验算分组**　测试里的证据 · 修改 · +37 / −77

`test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp) · [回到目录](#文件索引)

这份测试能脱离设备运行逻辑来读。先在纸上写 `i`、源 `rank`、目的 `rank`、双方是否本地四列，再核对最后的 `expectedLocal` 和 `expectedRemote`。

**1　MakeContext 删掉两个设置**　[新 L25–35](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L25) / [旧 L25–37](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L25)

> 新 L28 `CopyGroupClassifyContext MakeContext()`

`DRAM` 归属已随每个 `AddressInfo` 传入，所以测试只初始化自身 `rank` 和 `HBM` 窗口，不需要伪造一个 `Proxy` 标志或第二套窗口。

**2　人为制造 HBM 与 DRAM 同时命中**　[新 L57–73](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L57) / [旧 L59–72](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L59)

> 新 L66 `ClassifyCopyAddress(ctx, hbm, {Scope::LOCAL_HOST, 0U}, rank, isLocal);`

地址落在 `HBM` 的 2 号窗口，即使另传远端池 3，预期 `rank` 仍为 2。只标 `LOCAL_HOST` 也不能让 `HBM` 变成本地共享内存。

**2·2　对比四种 scope**　[新 L74–90](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L74) / [旧 L73–101](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L73)

> 新 L82 `ClassifyCopyAddress(ctx, DRAM_BASE + WINDOW * 3U + 8U, {Scope::UNKNOWN, 3U}, rank, isLocal);`

远端池用传入 `rank`，本地池归为 `SELF_RANK`。测试直接传 `UNKNOWN` 给底层函数会得到所带 `rank` 且 `isLocal`=`false`。真实批量入口在此之前会拒绝 `UNKNOWN`。默认信息配普通地址才回本机。

**2·3　五笔输入的答案**　[新 L91–116](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L91) / [旧 L102–156](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L102)

> 新 L95 `using Info = HybmConnBasedSegment::AddressInfo;`

只有下标 1 是本机池到本机池。远端三组为 (2,0) 收 [0,4]，(3,`self`) 收 [2]，(`self`,0) 收 [3]。这一测试直接向分类器提供 `AddressInfo`，未走段对长度的检查。

<details>
<summary>自测 · 第 0 与第 4 笔为什么会留在同一组，数组下标还不连续？</summary>

两笔都是 `HBM` 的 2 → 远端池 0。同一键下追加输入原下标得到 [0,4]，中间几笔不会改变编号。

</details>

**对照阅读**　[04 hybm_copy_group_classifier.cpp](#f04) · [05 hybm_copy_group_classifier.h](#f05) · [41 hybm_entity_default_test.cpp](#f41)

---

<a id="f41"></a>

## 41　hybm_entity_default_test.cpp

**从实体测试倒推真实调用顺序**　测试里的证据 · 修改 · +335 / −19

`test/ut/testcase/hybm/hybm_entity_default_test.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp) · [回到目录](#文件索引)

看假对象收到的 `options` 和调用计数。若不确定某一行只是记资料，还是已经发起连接，找 `connectedRanks` 何时第一次非空。

**1　可控的移除错误**　[新 L170–180](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L170) / [旧 L170–177](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L170)

> 新 L174 `return removeResult;`

把固定成功替换成 `removeResult`，并增加 `removeCalls`。测试可以区分根本没调用、调用成功、调用失败后三种状态。

**2　记录具体连接了谁**　[新 L342–354](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L342) / [旧 L339–344](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L339)

> 新 L349 `connectedRanks.push_back(rankId);`

`ConnectRank` 把目标编号逐次存入 `connectedRanks`。检查整个向量比只看是否调用一次更能发现本机 `Provider` 过滤错误。

**3　捕获所有批次**　[新 L483–489](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L483) / [旧 L473–480](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L473)

> 新 L486 `batches.push_back(options);`

假算子每次 `push_back` 一份 `options`。即便第二次派发覆盖了最后结果，第一次本地派发的策略与下标也保留在向量中。

**4　为什么删掉布尔标志**　[新 L502–509](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L502) / [旧 L493–501](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L493)

> 新 L505 `std::vector<ock::mf::ExtOptions> batches;`

`batches.empty()` 表示从未调用，`size()` 是次数，`front()` 和下标可以分别检查参数。旧的最后一次结果无法区分一次与两次调用。

**5　对照两种移除 API**　[新 L951–988](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L951) / [旧 L943–948](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L943)

> 新 L970 `EXPECT_EQ(entity.RemoveImported({TEST_RANK_1}), BM_ERROR);`

循环分别让 `HBM` 或 `DRAM` 移除失败。`RemoveImported` 返回失败，导入表保留，若先在 `HBM` 失败就不会继续到 `DRAM`。融合模式 `UnmapRank` 即使某段失败仍尝试其余段，最终两表清空。注意测试还要求算子未被 `CleanUp`。

**6　测试名称为什么改**　[新 L1028–1034](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1028) / [旧 L988–994](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L988)

> 新 L1031 `TEST_F(HybmEntityDefaultTest, CopyData_TransScene_ResolvesWindowRanks)`

原名绑定已删除的 `LocateAddrAndRank`。新名字指向可观察结果，即 `TRANS` 场景下源和目的分别被解析到正确的窗口 `rank`。

**7　融合模式单条与批量一致到哪里**　[新 L1316–1361](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1316) / [旧 L1276–1278](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1276)

> 新 L1348 `ASSERT_EQ(entity.CopyData(single, HYBM_DATA_COPY_DIRECTION_AUTO, nullptr, 0), BM_OK);`

每条先单独 `CopyData`，记下得到的 `rank` 对。再整批调用，要求只派发一次，`groupMap` 与按原下标汇总的结果完全一致。单条策略为 `DEFAULT`，批量这组为 `PREFER`，测试没有要求二者策略相等。

**7·2　Proxy 用什么输入构造两种环境**　[新 L1362–1412](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1362)

> 新 L1382 `options.segType = HYBM_MST_DRAM;`

建立 `Proxy` 的 `DRAM` 窗口、`HBM` 段和捕获算子，分别覆盖有本地映射与另一种路径。先构造窗口内却不属于有效池的输入，保证能够检查错误出口。

**7·3　错误返回前绝不能派发**　[新 L1413–1421](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1413)

> 新 L1414 `EXPECT_FALSE(op->dataCopyCalled);`

单条返回 `BM_GVA_NOT_FOUND` 且 `dataCopyCalled` 为假，批量同样返回且 `batches` 为空。两种检查合起来可以排除先执行部分拷贝再返回错误。

**7·4　有效请求按两个维度对账**　[新 L1422–1465](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1422) / [旧 L1279–1281](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1279)

> 新 L1456 `EXPECT_EQ(op->batches[0].hostShmPolicy, mapped ? HostShmPolicy::PREFER : HostShmPolicy::EXCLUDE);`

逐笔求出 `rank` 和策略，再核对批量的原始下标。例如 (2,0) 收到 [1]。检查 `batches[0]` 本地组和 `batches[1]` 远端组，远端策略总为 `EXCLUDE`。本地组在同节点 `RDMA` 时也可 `EXCLUDE`。

**8　先覆盖没有管理器的空操作**　[新 L1617–1627](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1617) / [旧 L1433–1443](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1433)

> 新 L1620 `auto ret = entity.ImportForTransport(false);`

旧的无参实体导入调用改为 `false`。无 `manager` 预期成功，紧接着的测试才开始比较两个真实阶段的下发内容。

**9　两个对端都准备，只有一个附 Key**　[新 L1639–1665](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1639) / [旧 L1455–1467](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1455)

> 新 L1660 `ASSERT_EQ(peers.at(TEST_RANK_0).memKeys.size(), 1U);`

第一次 `false` 后两个 `peer` 的 `memKeys` 都空。再向 `rank` 0 加一份 `Key`，调用 `true`。预期一次 `Prepare`、一次 `Update`，两名 `peer` 仍存在，只有 0 的集合里有那一份资料。

**10　已经准备过但本次不带 Key**　[新 L1675–1681](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1675) / [旧 L1477–1483](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1477)

> 新 L1678 `auto ret = entity.ImportForTransport(false);`

入口参数仍为 `false`，测试却期待更新。直接验证是否带 `Key` 和是否首次调用是互相独立的判断。

**11　DEVICE_RDMA 的控制 URL 何时出现**　[新 L1711–1743](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1711) / [旧 L1513–1515](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1513)

> 新 L1719 `entity.options_.bmDataOpType = HYBM_DOP_TYPE_DEVICE_RDMA;`

模拟设备号筛选后首次 `options` 为空。导入池后出现 `isProvider`、控制 `URL` 和池基址，`memKeys` 为空。此时 `connectedRanks` 仍为空，显式调用 `ConnectTransportRanks` 才有记录。

**11·2　怎样证明某个协议根本没读 Key**　[新 L1744–1772](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1744)

> 新 L1762 `if (protocol == HYBM_DOP_TYPE_DEVICE_RDMA) {`

相同序列化输入交给不同协议。设备 `RDMA` 保持剩余字节数不变，表也为空。设备 `URMA` 与主机 `RDMA` 消费这份池 `Key`，剩余字节为零且表中能查到它。

**11·3　聚合长度与单份长度有何区别**　[新 L1773–1803](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1773)

> 新 L1794 `entity.options_.bmDataOpType = HYBM_DOP_TYPE_HOST_RDMA;`

造超过单份上限的组合 `Key`。主机 `RDMA` 预检拒绝，设备 `URMA` 的池预检接受。这只覆盖外层读取，卡内每份是否有效还要由 `DecodeCards` 检查。

**11·4　本地 Provider 是否也连**　[新 L1804–1827](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1804) / [旧 L1516–1518](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1516)

> 新 L1818 `EXPECT_EQ(transport->connectedRanks, std::vector<uint32_t>{2});`

第一次 `connectedRanks` 只有 [2]。启用本机 `SHM` `URMA` 后预期 [0,2]。输入里不应连接的其他 `rank` 仍要过滤。

**12　切片导入显式传 true**　[新 L1843–1849](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1843) / [旧 L1534–1540](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1534)

> 新 L1846 `auto ret = entity.ImportForTransport(true);`

旧 `ImportForTransport()` 对应允许附加内存资料的路径。新测试保留对 `Prepare` 所收到选项的验证。

**13　补上 Provider 反例**　[新 L2087–2098](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L2087) / [旧 L1778–1786](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1778)

> 新 L2094 `{ock::mf::AscendSocType::ASCEND_950, shmUrma, HYBM_DEPLOYMENT_MODE_STANDALONE, false,`

以前表格默认为 `Proxy`。新加 `ASCEND_950`、独立、含 `URMA` 但角色为 `Provider` 的组合，预期优化开关关闭。借此发现漏判角色的实现。

**14　什么时候设置段的角色**　[新 L2121–2133](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L2121) / [旧 L1809–1819](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1809)

> 新 L2125 `entity.options_.hostVASpace = testCase.role == HYBM_CLUSTER_ROLE_PROVIDER ? TEST_PAGE_SIZE : 0U;`

先写 `options_` 的角色及 `hostVASpace`，再构造段并安排角色。对应真实初始化次序，不能只靠测试提前修改段成员来伪造配置。

**15　检查优化是否真的传到算子**　[新 L2139–2147](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L2139) / [旧 L1825–1834](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1825)

> 新 L2144 `EXPECT_EQ(capture->batches.front().registeredHostShm, testCase.optimized);`

先断言只发了一批，再核对 `localShmSegment` 指针和 `registeredHostShm` 两个字段。开关、段指针和实际派发必须一致。

**16　失败后的重试证据**　[新 L2314–2325](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L2314) / [旧 L2001–2009](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L2001)

> 新 L2320 `EXPECT_FALSE(entity.transportPrepared_);`

首次准备失败后断言 `transportPrepared_` 为假，再调一次并检查 `Prepare` 计数。错误不能被记为已经准备好，否则第二次会错误进入 `Update`。

<details>
<summary>自测 · 第一次 Prepare 失败，下一次 ImportForTransport(true) 应调哪个入口？</summary>

第一次失败不会置 `transportPrepared_`，因此重试仍调 `Prepare`。末尾检查 `prepareCalled` 到 2。

</details>

**对照阅读**　[06 hybm_entity_default.cpp](#f06) · [04 hybm_copy_group_classifier.cpp](#f04) · [09 hybm_conn_based_segment.cpp](#f09) · [43 compose_transport_manager_test.cpp](#f43)

---

<a id="f42"></a>

## 42　hybm_conn_based_segment_test.cpp

**从 fd、inode 和边界断言核对段代码**　测试里的证据 · 修改 · +186 / −81

`test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp) · [回到目录](#文件索引)

对照第 9 号文件阅读。特别留意替换旧文件的用例，先把 `preopened.fd` 指向谁写在纸上，再看路径何时被替换。下面是测试意图与静态分析，未在硬件环境确认运行结果。

**1　环境与 HAL 依赖**　[新 L41–49](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L41) / [旧 L41–48](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L41)

引入环境读取工具以便按实际 `memfd` 开关安排断言。`HAL` 接口仍需用来模拟注册与解除注册，`include` 的位置变化本身不改变行为。

**2　构造切片实际边界**　[新 L160–174](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L160) / [旧 L159–170](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L159)

> 新 L163 `segment.importedProviders_[1U].size = segment.localShmSize_;`

显式写入导入记录的 `size`，并加入本机范围内部和边缘的样本。仅设置映射总长度不足以模拟新版 `LocalSliceRangeLocked`。

**3　让源和目的反向排列**　[新 L176–200](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L176) / [旧 L172–186](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L172)

> 新 L194 `EXPECT_EQ(src[i].scope, scope);`

组装有长度的批量参数。源按原顺序，目的反向。逐项比较标量结果与批量 `src`[`i`]、`dst`[`n`-1-`i`] 的 `scope` 和 `rank`，检查缓存没有串到另一侧。

**4　释放后再用同一虚拟地址**　[新 L487–496](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L487) / [旧 L473–478](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L473)

> 新 L492 `ASSERT_EQ(segment.ReserveMemorySpace(&reused), BM_OK);`

显式指定原地址重新 `Reserve`，期望返回相同地址。比只看指针置空多验证了下一次预留能否成功。

**5　mock 的边界随工具迁移**　[新 L772–779](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L772) / [旧 L754–767](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L754)

> 新 L775 `auto createFile = static_cast<int (*)(const std::string &, bool)>(&HostShmPool::CreateFile);`

旧类内方法已移除，改对 `HostShmPool::CreateFile` 指定函数类型并返回 123。这里用来控制上层分支，不能把 123 当真实操作系统资源。

**6　同一个映射只导出一半**　[新 L914–920](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L914) / [旧 L902–908](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L902)

> 新 L917 `info.size = size / 2U;`

令 `info.size` 等于后备文件大小的一半，保留一段已映射但不应交给拷贝的范围。这是验证切片末尾检查的关键输入。

**7　先预开再替换的时序**　[新 L929–935](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L929) / [旧 L917–923](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L917)

> 新 L932 `ASSERT_EQ(segment.OpenLocalProviderPool(info, preopened), BM_OK);`

用统一 `OpenLocalProviderPool` 在路径被替换前取得 `preopened`。这里应同时跟踪旧映射、预开 `fd` 和当前路径三者。名称替换只改变后续按路径打开的对象。

**8　最后一个合法字节**　[新 L944–955](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L944) / [旧 L932–939](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L932)

> 新 L950 `EXPECT_EQ(segment.GetAddressInfo(lastByte, 1U).scope, Scope::LOCAL_PROVIDER_SHM);`

从 `lastByte` 读 1 字节仍本地，读 2 字节越界，`lastByte`+1 已经在切片外。测试同时期望替换后的新池生效，需与实现 1158 行仅在 `fd` 无效时重开这一条件对照。

**9　区分未就绪、正在使用、遗留文件**　[新 L1029–1048](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1029) / [旧 L1013–1035](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1013)

> 新 L1037 `EXPECT_EQ(HostShmPool::CreateFile(path, true), -1);`

`Pool` 文件可打开读取不等于允许接管。锁仍被持有时 `CreateFile` 期望 -1，锁释放后才可清理并重建。比较元数据与返回的 `fd`。

**10　同一组选项在哪种模式解析为角色**　[新 L1112–1123](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1112) / [旧 L1099–1109](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1099)

> 新 L1115 `EXPECT_EQ(inProcess.GetClusterRole(), HYBM_CLUSTER_ROLE_DEFAULT);`

进程内模式期望 `DEFAULT`，独立配置期望 `PROXY`。测试由旧布尔接口改为直接看枚举，能区分角色值。

**10·2　显式要求 SHM 的影响**　[新 L1124–1145](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1124) / [旧 L1110–1112](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1110)

> 新 L1130 `for (auto protocol : {HYBM_DOP_TYPE_HOST_RDMA, HYBM_DOP_TYPE_DEVICE_RDMA}) {`

对 `HOST_RDMA` 和 `DEVICE_RDMA` 各跑两次。单独使用时同机也走 `RDMA`。加 `HOST_SHM` 后 `IsSameNodeRdmaPath` 变假，同节点身份可走共享内存。

**11　哪种环境才需要检查大页余量**　[新 L1252–1266](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1252) / [旧 L1219–1233](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1219)

> 新 L1257 `const bool useMemfd = MfEnvUtil::GetOptionalUintOrDefault(env::MF_HOST_SHM_USE_MEMFD, 1U) == 1U;`

新测试根据 `MF_HOST_SHM_USE_MEMFD` 读取模式，只有走 `memfd` 时才按空闲大页数判断是否跳过相关准备。测试结果要结合实际开关解释。

**12　测试入口改用 MapProviderShm**　[新 L1270–1284](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1270) / [旧 L1237–1272](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1237)

> 新 L1277 `ASSERT_EQ(segment.MapProviderShm(), BM_OK);`

节点身份引入进程信息，调用实际分流入口，再核对 `IsProviderMemfd` 与配置一致。直接调用旧创建助手无法验证上层是否选对后备。

**13　两套后备分支分别查什么**　[新 L1288–1326](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1288) / [旧 L1276–1288](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1276)

> 新 L1295 `EXPECT_EQ(info.memfdFd, -1);`

具名池要求另一创建者不能接管，但可打开并读到同一 `dev`、`ino` 和大小。`memfd` 分支要求记录正确 `pid`，两种目录没有具名文件，再核对 /`proc` 链接。

**14　释放改为调用真实入口**　[新 L1348–1356](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1348) / [旧 L1310–1318](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1310)

> 新 L1352 `EXPECT_EQ(segment.localShmFd_, -1);`

用 `FreeMemory` 代替测试手工 `close` 和 `munmap`，之后检查 `localShmFd_` 为 -1、`localShmBase_` 为空。这样才会暴露产品清理函数漏改状态的问题。

**15　创建成功但映射失败**　[新 L1376–1400](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1376) / [旧 L1338–1343](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1338)

> 新 L1391 `EXPECT_EQ(segment.MapProviderShm(), BM_ERROR);`

模拟 `Map` 返回 `MAP_FAILED`，要求 `CreateFile` 一次也不调用。`MapProviderShm` 报错且不留下基址，`fcntl` 获取描述符标记失败并给 `EBADF`，验证新建 `fd` 已真正关闭。

**16　两种批量规模乘两个方向**　[新 L1442–1469](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1442) / [旧 L1385–1405](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1385)

> 新 L1464 `EXPECT_EQ(hosts, std::vector<void *>(count, supported ? backing.data() + 288U : host));`

对两种 `count` 分别执行读和写共四次。逐项比较整个地址数组，主机端按切片偏移转换，设备端地址保持原值。只检查首元素会漏掉循环少处理一项的错误。

**17　比合法窗口低 64 字节**　[新 L1516–1544](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1516) / [旧 L1452–1454](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1452)

> 新 L1543 `EXPECT_EQ(proxy.Import({serialized}, nullptr, HYBM_IMPORT_RANK_INVALID, kinds), BM_INVALID_PARAM);`

构造 `Provider` 1 的 `gva` 等于窗口基址减 64，序列化再给 `Proxy.Import`。应返回 `BM_INVALID_PARAM`，防止直接相减导致无符号偏移绕回。

**17·2　释放量是否真正归零**　[新 L1545–1559](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1545)

> 新 L1555 `ASSERT_EQ(provider.ReleaseSliceMemory(slice), BM_OK);`

`Provider` 的 `allocatedSize_` 初始恰好为一片。插入真实切片对象再 `ReleaseSliceMemory`，断言计数归零，关联 `LocalSliceRangeLocked` 的下一次分类。

<details>
<summary>自测 · 看到测试名 ReplacedInodeRemapsNewPoolDespitePreopenedOldDescriptor 就能断定一定读到新文件吗？</summary>

不能。若预开的是 `A`，随后才把路径换成 `B`，已开的 `fd` 不会随路径改指向 `B`。`VerifyMappedProviderShm` 对有效 `fd` 不重新打开，因而有可能继续接受 `A`。

</details>

**对照阅读**　[09 hybm_conn_based_segment.cpp](#f09) · [01 hybm_host_shm_util.cpp](#f01) · [10 hybm_conn_based_segment.h](#f10) · [04 hybm_copy_group_classifier.cpp](#f04)

---

<a id="f43"></a>

## 43　compose_transport_manager_test.cpp

**用两张假卡读懂真实多卡逻辑**　测试里的证据 · 修改 · +384 / −7

`test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp) · [回到目录](#文件索引)

这是第 18 号文件最好的练习。先手算两卡的 `registerCalls`、`unregisterCalls`、`unmapped`、`routes_`，再对照 `EXPECT`。测试里会直接安排私有状态，因此要看清哪些步骤跳过了真实开卡。

**1　测试需要真实类定义**　[新 L16–27](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L16) / [旧 L16–23](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L16)

引入多卡管理器和硬件 `API` 等依赖，便于给子管理器与 `HAL` 安排可控返回值。头文件被包含并不代表测试用到了真实 `NPU`。

**2　记录传给子卡的区域**　[新 L68–74](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L68) / [旧 L64–70](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L64)

> 新 L71 `lastRegion = mr;`

假管理器把每次收到的 `mr` 复制进 `lastRegion`，可以在外部检查两张卡最终得到的 `deviceVa` 是否不同。

**3　可配置的实时协议**　[新 L116–126](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L116) / [旧 L112–117](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L112)

> 新 L119 `std::vector<uint32_t> GetConnectedProtocols(uint32_t) const override`

`GetConnectedProtocols` 直接返回可控列表，用于模拟连接报告的协议与配置候选不同。

**4　模拟批量三类输出**　[新 L197–204](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L197) / [旧 L188–195](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L188)

> 新 L200 `localIndices = transferLocal;`

原来忽略的 `localIndices` 和 `unregisteredGroups` 现在由测试配置填入。配合已提交集合才能检查多卡合并是否丢失下标。

**5　保存最后一次输入**　[新 L210–216](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L210) / [旧 L201–206](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L201)

> 新 L213 `TransportMemoryRegion lastRegion{};`

`lastRegion` 是前面赋值的存储位置。只凭 `registerCalls` 无法验证注册时传的 `DVA` 属于哪张设备。

**6　保存批量预设结果**　[新 L228–235](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L228) / [旧 L218–223](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L218)

> 新 L231 `std::vector<uint32_t> transferLocal;`

`transferLocal` 和 `transferUnregistered` 由每个假管理器分别保存，再由共同接口写给调用者。可以让两卡各贡献不同的下标。

**7　保存协议列表**　[新 L254–260](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L254) / [旧 L242–247](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L242)

> 新 L257 `std::vector<uint32_t> connectedProtocols;`

`connectedProtocols` 是用例输入，空向量模拟没有实时协议。后面可改变它而不需要建立真实链路。

**8　设备反注册失败的前置数据**　[新 L415–421](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L415) / [旧 L402–408](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L402)

> 新 L418 `mgr.mrs_.emplace(mr.addr, ComposeMemoryRegion{mr.flags});`

`mrs_` 改为按地址索引、值保存 `flags` 和引用计数。此处以实际区域标志造一条记录，让失败后是否保留的断言仍有意义。

**9　主机反注册失败也用新结构**　[新 L439–445](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L439) / [旧 L426–432](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L426)

> 新 L442 `mgr.mrs_.emplace(mr.addr, ComposeMemoryRegion{mr.flags});`

主机分支使用相同的登记格式。应检查失败时条目仍在，不能因为只改了设备路径而漏掉主机。

**10　设备 RDMA 保留控制资料**　[新 L641–667](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L641) / [旧 L628–633](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L628)

> 新 L644 `TEST(ComposeTransportManagerTest, DeviceRdmaProxyKeepsProviderControlUrlAndPoolBase)`

构造 `Provider` 选项，调用 `Compose` 的参数转换，检查控制 `URL` 和池基址仍在，内存 `Key` 列表为空。对应第 6 号文件中给 `RDMA` 补字段的分支。

**11　仅设备协议**　[新 L1087–1093](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1087) / [旧 L1053–1059](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1053)

> 新 L1090 `mgr.mrs_.emplace(mr.addr, ComposeMemoryRegion{mr.flags});`

显式把测试区域 `flags` 写入 `ComposeMemoryRegion`，保证测试真的执行设备协议对应的撤销路径。

**12　仅主机协议**　[新 L1107–1113](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1107) / [旧 L1073–1079](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1073)

> 新 L1110 `mgr.mrs_.emplace(mr.addr, ComposeMemoryRegion{mr.flags});`

同一张表通过 `flags` 确定注销范围。与上一组对读，理解为什么值里可以不再重复存一份地址。

**13　双卡测试环境怎么搭**　[新 L1958–2003](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1958) / [旧 L1924–1926](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1924)

> 新 L1966 `DlHcommApi::gHrtGetDeviceRefresh = [](int32_t *) -> int32_t { return BM_OK; };`

替换切上下文、设备刷新和 `HAL` 注册、注销入口。映射按设备号返回不同地址，并记录调用顺序。测试结束要恢复这些全局函数指针，防止污染其他用例。

**13·2　同一区域注册两次**　[新 L2004–2029](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2004)

> 新 L2022 `EXPECT_TRUE(unmapped.empty());`

两张卡实际收到 0`x100000` 与 0`x101000`，重复注册不再次映射。冲突登记失败。第一次注销 `unmapped` 为空，第二次才是 [0,1]，外层 `mrs_` 也清空。

**13·3　第二张卡登记失败**　[新 L2030–2046](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2030)

> 新 L2040 `EXPECT_EQ(first->lastRegion.deviceVa, mr.deviceVa);`

第二卡已建立映射但没有成功登记。预期第一卡反注册 1 次，第二卡 0 次，两卡都解映射。再传显式 `deviceVa`，子卡得到同一传入值，`HAL` 映射次数不增长。

**13·4　反注册本身失败**　[新 L2047–2059](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2047)

> 新 L2049 `ASSERT_EQ(manager.RegisterMemoryRegion(mr), BM_OK);`

第一次只有卡 0 解映射。重试成功后卡 0 的注销次数为 1、卡 1 为 2，解映射记录为 [0,1]。与下个用例区别在于失败发生在子层注销。

**13·5　仅 HAL 撤销失败**　[新 L2060–2079](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2060)

> 新 L2062 `ASSERT_EQ(manager.RegisterMemoryRegion(mr), BM_OK);`

相同区域共享引用，冲突区域拒绝。最终注销时给 `HAL` 注入一次失败。重试后 `HAL` 调用轨迹为 [0,1,1]，两个子管理器却都只反注册一次。对应 `Binding` 的两位状态。

**13·6　关闭只撤销自己建立的映射**　[新 L2080–2091](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2080)

> 新 L2086 `ASSERT_EQ(manager.CloseDevice(), BM_OK);`

分别登记本层创建映射和已有设备地址的区域。`CloseDevice` 各调用一次，解映射只有两次。外部提供的 `DVA` 不由本层重复拆除。

**13·7　路由失败不自动换卡**　[新 L2092–2104](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2092)

> 新 L2096 `EXPECT_EQ(manager.WriteRemoteAsync(2, 1, 2, 3), BM_NOT_CONNECTED);`

写目标 2 从第二卡返回 `BM_NOT_CONNECTED`，第一卡写调用为 0。目标 1 的读走第一卡。目标 3 没路由，两卡的批量读计数都不增加。

**13·8　准备失败不能覆盖旧路由**　[新 L2105–2126](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2105)

> 新 L2113 `EXPECT_EQ(manager.routes_.at(1), 1U);`

旧 `routes_[1]`=1。两轮错误后 1 仍走卡 1，2 仍无路由，同步也落在第二卡。重试全部成功才变成 1→0、2→1。

**13·9　原输入下标能否完整合并**　[新 L2127–2148](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2127)

> 新 L2139 `ASSERT_EQ(`

两卡分别收到不同组数。核对未注册组 (0,1) 的 [3,5] 和 (2,0) 的 [4]，待同步集合是 {1,2}。这些数属于不同空间，不能把 5 当 `rank`。

**13·10　后一张卡提交失败**　[新 L2149–2169](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2149)

> 新 L2165 `EXPECT_TRUE(unregistered.empty());`

已提交的第一卡被同步一次，第二卡同步计数为 0，提交集合清空。此用例另外两项也为空，不能据此推断函数会清除任意先前合并的非空 `local` 或 `unregistered`。

**13·11　三个 rank 只需两次同步**　[新 L2170–2183](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2170)

> 新 L2177 `EXPECT_EQ(manager.SynchronizeRanks({kPeerA, kPeerB, kPeerC}), BM_OK);`

同卡 `rank` 合并为 `set`，两个子对象各调用一次。查未知 `rank` 得空协议列表，且多卡不支持 `HBM` `swap`。

**13·12　准备回滚与空 Key**　[新 L2184–2204](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2184)

> 新 L2202 `EXPECT_EQ(manager.Prepare(withEmptyKey), BM_OK);`

一次失败后检查第一卡收到 `RemoveRanks`。再构造空内存 `Key`，期望 `Prepare` 成功。空向量有明确跳过分支，非空但截断的 `Key` 则必须拒绝。

**13·13　双方独立算卡对**　[新 L2205–2231](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2205)

> 新 L2224 `EXPECT_EQ(select(1, 4, {1, 3, 5}, {3, 5}), std::make_pair(5U, 5U));`

`rank` 1 与 4 的共同物理号为 [3,5]，(1+4)%2=1，选 (5,5)。无同号时示例输出 (2,3)，交换双方输入得到 (3,2)。测试比较物理号，避免把本地下标误认为物理号。

**13·14　单卡只得到选中的端点与 Key**　[新 L2232–2268](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2232)

> 新 L2255 `EXPECT_EQ(selected.nic, "urma3");`

本地卡 3 对远端多卡，预期 `nic` 为 `urma3`，`Key` 为 [43,44]。构造坏数据后 `Prepare` 与 `Update` 都拒绝，子管理器两类调用各保持 1 次，说明错误挡在转换层。

**13·15　截断检测**　[新 L2269–2285](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2269)

> 新 L2280 `EXPECT_EQ(receiver.Prepare(options), BM_INVALID_PARAM);`

分别破坏端点描述和内存 `Key`，接收方 `Prepare` 均应返回 `BM_INVALID_PARAM`。与合法端点但拓扑不可达时返回 `BM_NOT_CONNECTED` 对照。

**13·16　实时协议与引用计数**　[新 L2286–2303](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2286)

> 新 L2291 `host->connectedProtocols = {HYBM_DOP_TYPE_HOST_RDMA};`

即使候选包含多种主机协议，实时结果只保留 `HOST_RDMA`。相同 `MR` 注册两次，第一次注销 `mrs_` 还在，第二次注销才清空。

<details>
<summary>自测 · 第二张卡反注册成功但 HAL 解映射失败，重试为什么第 2 张卡的 unregisterCalls 仍为 1？</summary>

`Binding` 成功反注册时已经清掉 `registered`，留下 `mapped`。重试只需再次调用 `HAL`，所以 `unmapped` 记录为 [0,1,1]。

</details>

**对照阅读**　[16 compose_transport_manager.cpp](#f16) · [18 multi_device_transport_manager.cpp](#f18) · [19 multi_device_transport_manager.h](#f19) · [20 device_urma_transport_manager.cpp](#f20)

---

<a id="f44"></a>

## 44　device_urma_transport_manager_test.cpp

**从单卡测试找四条硬条件**　测试里的证据 · 修改 · +119 / −97

`test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp) · [回到目录](#文件索引)

目标通道的等待范围、端点的唯一性、端口双方一致、中转内存仍被占用时不能释放。对照每个用例是替换了硬件接口，还是直接构造了内部状态。

**1　测试直接构造单卡实现**　[新 L40–45](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L40) / [旧 L40–46](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L40)

去掉旧 `URMA` `Proxy` 头文件。后面直接在 `core` 上模拟连接与未完成任务，减少与旧控制 `socket` 的耦合。

**2　为什么原来的一次改成循环**　[新 L1700–1708](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L1700) / [旧 L1701–1707](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L1701)

> 新 L1704 `ASSERT_EQ(manager.ConnectRank(peerRank), BM_OK);`

单次 `ConnectRank` 只等待指定 `peer`。若测试目标是检查所有已准备通道，就要逐一调用，不能把连接 1 成功视作所有目标都已就绪。

**3　一个故障 peer 是否会拖累另一个**　[新 L1710–1757](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L1710) / [旧 L1709–1714](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L1709)

> 新 L1751 `EXPECT_EQ(manager.ConnectRank(kBrokenRank), BM_NOT_CONNECTED);`

模拟两条通道，让状态查询按句柄返回不同状态。`Prepare` 统一成功后，健康目标返回 `BM_OK`，异常目标返回 `BM_NOT_CONNECTED`。最后两者均执行移除。

**4　取流参数也要被验证**　[新 L2201–2210](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L2201) / [旧 L2158–2164](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L2158)

> 新 L2205 `.expects(atLeast(1))`

`mock` 从任意调用都返回固定流改为至少一次以逻辑号 1 调用。能发现代码只在当前默认设备上拿到某条流却忘记传指定设备的情况。

**5　Key 何时缩短**　[新 L3519–3530](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L3519) / [旧 L3473–3478](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L3473)

> 新 L3524 `ASSERT_EQ(manager.QueryMemoryKey(MOCK_LOCAL_ADDR, key), BM_OK);`

普通路径预期固定最大槽数。切到 `standalone_` 后重新 `QueryMemoryKey`，期望头槽数加上载荷字节数向上取整除以 8。最后恢复模式，防止影响后续断言。

**6　端点方向与唯一性**　[新 L5364–5392](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5364) / [旧 L5312–5315](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5312)

> 新 L5380 `EXPECT_FALSE(manager.CanConnectPeer(MakePrivateData(peer)));`

本地 3→1 无法匹配 2→3。追加 3→2 后成功。对端改成 2→4 失败，改成通配恢复成功。再加一个相同本地端点反而失败。旧按被动身份决定角色的用例被替代。

**6·2　两端角色相反，端口相同**　[新 L5393–5413](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5393) / [旧 L5316–5380](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5316)

> 新 L5404 `ASSERT_EQ(manager.Prepare(MakeSingleRankPrepareOptions(peerRank)), BM_OK);`

循环改变独立模式和 `rank` 大小。`client` 当且仅当本 `rank` 更大。包含 0 的独立卡对用 60001，另一组用 60001 加较小 `rank`。普通模式的 0 来自此用例的端点设置。

**6·3　中转块改用单卡 core 测试**　[新 L5414–5426](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5414) / [旧 L5381–5395](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5381)

> 新 L5423 `DataOpDeviceURMA op(0, core);`

直接给 `DataOpDeviceURMA` 传单卡管理器。已有任务与本次失败后新增任务共同决定分配器能否再次把整块借出。

**7　删掉的断言少覆盖了什么**　[新 L5431–5436](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5431) / [旧 L5400–5416](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5400)

> 旧 L5404 `EXPECT_EQ(op.SafeGet(remote, &local, sizeof(local), options, true), BM_NOT_CONNECTED);`

旧用例会先在无有效 `Proxy` 链接时多次拒绝 `SafeGet`，并检查可复用性，还手工插入 `Link`。新版移除专用包装准备和这段前置断言，不能宣称旧 `socket` 行为仍由本例验证。

**8　直接移除单卡连接**　[新 L5438–5444](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5438) / [旧 L5418–5426](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5418)

> 新 L5441 `EXPECT_EQ(core->RemoveRanks({peer}), BM_OK);`

同步完成后通过 `core`->`RemoveRanks` 清理目标，去掉旧 `socket` 的收尾。前面的断言关注本线程 `pending` 增加后中转块不可立即复用。

**8·2　在途任务期间和关设备之后各释放一次**　[新 L5445–5477](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5445) / [旧 L5427–5455](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5427)

> 新 L5466 `EXPECT_EQ(freeCount, 0U);`

先异步读入中转区，第一次 `FreeSwapMemory` 后 `freeCount` 仍为 0，指针保留。同步、移除目标并关闭设备，再次调用才释放一次并清空指针。对应第 3 号文件的 `RetainsRegistration`。

<details>
<summary>自测 · 本地有两条完全相同、都能命中对端的端点，会更容易连上吗？</summary>

不会。`CanConnectPeer` 要求恰好一条可用的本地描述，重复也会失败。

</details>

**对照阅读**　[20 device_urma_transport_manager.cpp](#f20) · [03 hybm_data_op_device_urma.cpp](#f03) · [18 multi_device_transport_manager.cpp](#f18)

---

<a id="f45"></a>

## 45　provider_urma_path_test.cpp

**旧测试删掉了哪些验证**　测试里的证据 · 删除 · +0 / −411

`test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp`

[基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp) · [回到目录](#文件索引)

这些用例依赖专用控制 `socket` 和已删类。对照新 43、44、47 号文件，可找到选卡、连接、撤销和退出各自的断言。新测试覆盖的层次不同，不能认作逐条等效替换。

**1　旧夹具建立的观察点**　[旧 L1–86](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L1)

> 旧 L58 `constexpr uint64_t URMA_POOL_GVA = 0x1000000;`

用独立的池和 `Proxy` `GVA` 常量模拟地址视角，以 `Await` 轮询异步变化。测试目标是旧控制协议与设备接口之间的协作。

**1·2　可控的硬件返回**　[旧 L87–173](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L87)

> 旧 L90 `compatible = validKey = transportReady = true;`

`SetUp` 重置端点兼容、`Key` 合法性、就绪、准备和清理结果，再替换上下文、`HAL` 和传输函数。不同测试通过开关制造失败。

**1·3　退出和 IO 同样被替换**　[旧 L174–217](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L174)

> 旧 L209 `void TearDown() override`

模拟查询连接状态和排空行为，记录读写。`TearDown` 恢复接口。读后面的控制测试时要区分真实 `socket` 与替代的设备操作。

**1·4　公共准备步骤**　[旧 L218–243](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L218)

> 旧 L218 `void StartProvider(UrmaProviderControlServer &server)`

`StartProvider` 组装服务并注册池。`PrepareProxy` 配置客户端、对端资料和池地址。每个用例从这套专用环境起步。

**1·5　控制端口与设备端口**　[旧 L244–273](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L244)

> 旧 L250 `ASSERT_EQ(proxy.ConnectRank(0), BM_OK);`

旧用例核对一次真实控制握手及所传设备参数，并验证访问使用正确的地址视角。新端口公式由第 44 号文件直接检查。

**1·6　相同 rank 再次加入**　[旧 L274–292](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L274)

> 旧 L280 `ASSERT_EQ(survivor.ConnectRank(0), BM_OK);`

旧测试让同一成员反复加入，观察存活的另一成员没有因此被排空。新版的按目标等待、移除和重入门槛要分开验证。

**1·7　控制连接意外断开**　[旧 L293–314](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L293)

> 旧 L301 `ASSERT_EQ(proxy.ConnectRank(providerRank), BM_OK);`

旧客户端观察 `socket` 关闭并尝试重新建立会话。这一专用 `socket` 已移除。新第 47 号文件对断链后退出等待的测试回答的是另一个问题。

**1·8　不兼容和坏 OFFER**　[旧 L315–331](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L315)

> 旧 L324 `EXPECT_EQ(proxy.ConnectRank(0), BM_INVALID_PARAM);`

让端点不兼容或池描述异常，确保不会对外报告就绪。新版分别在单卡 `CanConnectPeer` 与多卡载荷解码处检查。

**1·9　准备失败再重试**　[旧 L332–346](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L332)

> 旧 L339 `EXPECT_EQ(proxy.ConnectRank(0), BM_ERROR);`

旧握手中途失败后要求能发起新握手。新多卡的测试更直接地检查失败前后 `routes_` 和重试时的更新。

**1·10　清理失败再关闭**　[旧 L347–365](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L347)

> 旧 L359 `EXPECT_EQ(proxy.CloseDevice(), BM_OK);`

模拟移除失败并检查重试。新版重点观察失败时保留路由、映射和后备资源，不能只比较 `CloseDevice` 最后是否成功。

**1·11　无效状态的保护**　[旧 L366–387](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L366)

> 旧 L369 `EXPECT_FALSE(server.Start());`

旧对象尚未满足条件时不能注册和准备。新实现分层处理未开卡、重复登记、冲突区域与端点解析错误。

**1·12　旧连接迟到**　[旧 L388–411](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L388)

> 旧 L392 `EXPECT_EQ(server.RemoveRanks({1}), BM_OK);`

`accept` 时保存的代次早于移除代次，旧会话不得生效。新版 `pendingLeaves_` 的重入拦截与 `ACK` 请求号匹配解决的是成员退出过程中的时序问题。

<details>
<summary>自测 · 旧握手测试明明使用真实控制连接，能否据此说明使用了真实设备传输？</summary>

不能。夹具替换了设备和厂商接口，能观察控制消息与调用关系，无法据此判断硬件是否实际完成 `IO`。

</details>

**对照阅读**　[24 urma_provider_control_server.cpp](#f24) · [30 urma_proxy_transport_manager.cpp](#f30) · [43 compose_transport_manager_test.cpp](#f43) · [44 device_urma_transport_manager_test.cpp](#f44) · [47 test_group_manager.cpp](#f47)

---

<a id="f46"></a>

## 46　smem_bm_test.cpp

**哪些公开调用仍必须拒绝**　测试里的证据 · 修改 · +5 / −3

`test/ut/testcase/smem/smem_bm_test.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/smem/smem_bm_test.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/smem/smem_bm_test.cpp) · [回到目录](#文件索引)

这个文件只改一个循环。无论底层接口看起来多通用，用户入口仍会先检查 `Provider` 迁移的协议限制。

**1　两种协议乘两种入口**　[新 L1570–1580](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/smem/smem_bm_test.cpp#L1570) / [旧 L1570–1578](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/smem/smem_bm_test.cpp#L1570)

> 新 L1574 `entry->coreOptions_.bmDataOpType = protocol;`

循环把 `bmDataOpType` 分别置为设备和主机 `RDMA`。每轮都验证单条 `G2G` `pull` 和批量 `AUTO` `push` 被拒绝，共四个结果。它没有测试所有 `RDMA` 读写都应被禁止。

<details>
<summary>自测 · 新增 HOST_RDMA 是表示该迁移现在受支持吗？</summary>

恰好相反，该测试要求与 `DEVICE_RDMA` 一样在派发前返回 `SMEM_INVALID_PARAM`。

</details>

**对照阅读**　[06 hybm_entity_default.cpp](#f06) · [41 hybm_entity_default_test.cpp](#f41)

---

<a id="f47"></a>

## 47　test_group_manager.cpp

**用请求号 17 和 42 看懂退出等待**　测试里的证据 · 修改 · +110 / −0

`test/ut/testcase/smem/store/test_group_manager.cpp`

[PR 源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/smem/store/test_group_manager.cpp) · [基线源文件](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/smem/store/test_group_manager.cpp) · [回到目录](#文件索引)

17 是 `Provider` 的 `LEAVE`，42 是发给 `peer` 的 `REMOVE`。读测试时区分两个操作的请求号，并观察回调计数何时从 0 变 1。

**1　创建等待项并验证不能重入**　[新 L303–328](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/smem/store/test_group_manager.cpp#L303) / [旧 L303–305](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/smem/store/test_group_manager.cpp#L303)

> 新 L326 `gm_->MarkRankReconnected(kProviderRank);`

`Provider` 0 与 `Proxy` 1 有连接。带请求号 17 退出后登记回调，`replies`=0。重新 `CheckIn` 被拒，`MarkRankReconnected` 也不改变空闲状态。测试手动填入内表的 `REMOVE` 请求号 42。

**1·2　两个错误 ACK 与两种完成路径**　[新 L329–344](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/smem/store/test_group_manager.cpp#L329)

> 新 L334 `leave.deadline = {};`

依次送入旧请求号和失败结果，驱动后仍未回。分支一直接把 `deadline` 设成过去，分支二给正确确认。连续驱动两次后都只回一次。这个测试没有真实睡眠 5 秒。

**1·3　等待的 peer 自己退出或断链**　[新 L345–371](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/smem/store/test_group_manager.cpp#L345)

> 新 L358 `ASSERT_EQ(gm_->Checkout(kProviderRank, kLeaveReqId), 0);`

用布尔循环轮换 `OnLinkBroken` 和 `peer` `Checkout`。原 `Provider` 的等待项都可被清空，`DrivePendingTransitions` 后回调次数为 1。

**1·4　Proxy 退出无需等**　[新 L372–386](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/smem/store/test_group_manager.cpp#L372)

> 新 L384 `EXPECT_TRUE(gm_->pendingLeaves_.empty());`

场内有 `Provider`，但退出者是 `Proxy`。回调立即执行，`pendingLeaves_` 为空。决定是否延迟的是退出者角色。

**1·5　恢复链路时角色要能还原**　[新 L387–401](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/smem/store/test_group_manager.cpp#L387)

> 新 L397 `EXPECT_EQ(gm_->GetRankRole(kProviderRank), SMEM_GROUP_RANK_ROLE_PROVIDER);`

把 `Provider` 的链路响应打包再解包，经过重连与响应处理后仍为 `PROVIDER`；`Checkout` 后应恢复 `UNKNOWN`。这个测试验证后续分支赖以判断的角色数据。

**1·6　融合成员直接回复**　[新 L402–418](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/test/ut/testcase/smem/store/test_group_manager.cpp#L402) / [旧 L306–308](https://gitcode.com/Ascend/memfabric_hybrid/blob/207e07494fe56e4f14f14d0da431177d4f608d11/test/ut/testcase/smem/store/test_group_manager.cpp#L306)

> 新 L407 `ASSERT_EQ(gm_->CheckIn(MakeInfo(kRankZero)), 0);`

两个普通成员处于已交换状态。一个带有效请求号退出，回调仍立即执行。`reqId` 非零只是启动等待所需条件之一。

<details>
<summary>自测 · 先收到请求号 41 的成功 ACK，再收到 42 的失败 ACK，回复次数是多少？</summary>

仍为 0。前者编号不符，后者结果失败。之后给正确成功 `ACK` 或让 `deadline` 到期，再驱动两次也只回复一次。

</details>

**对照阅读**　[35 smem_group_manager_server.cpp](#f35) · [36 smem_group_manager_server.h](#f36) · [37 smem_tcp_config_store_server.cpp](#f37)

---

## 版本与来源

Ascend/memfabric_hybrid，基线 `207e07494fe56e4f14f14d0da431177d4f608d11`，PR `a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a`。[原仓库许可](https://gitcode.com/Ascend/memfabric_hybrid/blob/a8365f07f8f5b05701caf3f7ad01b5a35fb47f2a/LICENSE)。代码版权归原作者所有，代码片段按木兰宽松许可证第 2 版提供。

<details><summary>原仓库 LICENSE</summary>

```
木兰宽松许可证， 第2版
2020年1月 http://license.coscl.org.cn/MulanPSL2

  您对“软件”的复制、使用、修改及分发受木兰宽松许可证，第2版（“本许可证”）的如下条款的约束：

0. 定义

“软件” 是指由“贡献”构成的许可在“本许可证”下的程序和相关文档的集合。

“贡献” 是指由任一“贡献者”许可在“本许可证”下的受版权法保护的作品。

“贡献者” 是指将受版权法保护的作品许可在“本许可证”下的自然人或“法人实体”。

“法人实体” 是指提交贡献的机构及其“关联实体”。

“关联实体” 是指，对“本许可证”下的行为方而言，控制、受控制或与其共同受控制的机构，此处的控制是指有受控方或共同受控方至少50%直接或间接的投票权、资金或其他有价证券。

1. 授予版权许可

每个“贡献者”根据“本许可证”授予您永久性的、全球性的、免费的、非独占的、不可撤销的版权许可，您可以复制、使用、修改、分发其“贡献”，不论修改与否。

2. 授予专利许可

每个“贡献者”根据“本许可证”授予您永久性的、全球性的、免费的、非独占的、不可撤销的（根据本条规定撤销除外）专利许可，供您制造、委托制造、使用、许诺销售、销售、进口其“贡献”或以其他方式转移其“贡献”。前述专利许可仅限于“贡献者”现在或将来拥有或控制的其“贡献”本身或其“贡献”与许可“贡献”时的“软件”结合而将必然会侵犯的专利权利要求，不包括对“贡献”的修改或包含“贡献”的其他结合。如果您或您的“关联实体”直接或间接地，就“软件”或其中的“贡献”对任何人发起专利侵权诉讼（包括反诉或交叉诉讼）或其他专利维权行动，指控其侵犯专利权，则“本许可证”授予您对“软件”的专利许可自您提起诉讼或发起维权行动之日终止。

3. 无商标许可

“本许可证”不提供对“贡献者”的商品名称、商标、服务标志或产品名称的商标许可，但您为满足第4条规定的声明义务而必须使用除外。

4. 分发限制

您可以在任何媒介中将“软件”以源程序形式或可执行形式重新分发，不论修改与否，但您必须向接收者提供“本许可证”的副本，并保留“软件”中的版权、商标、专利及免责声明。

5. 免责声明与责任限制

“软件”及其中的“贡献”在提供时不带任何明示或默示的担保。在任何情况下，“贡献者”或版权所有者不对任何人因使用“软件”或其中的“贡献”而引发的任何直接或间接损失承担责任，不论因何种原因导致或者基于何种法律理论,即使其曾被建议有此种损失的可能性。

6. 语言

“本许可证”以中英文双语表述，中英文版本具有同等法律效力。如果中英文版本存在任何冲突不一致，以中文版为准。

条款结束


如何将木兰宽松许可证，第2版，应用到您的软件

如果您希望将木兰宽松许可证，第2版，应用到您的新软件，为了方便接收者查阅，建议您完成如下三步：

1,  请您补充如下声明中的空白，包括软件名、软件的首次发表年份以及您作为版权人的名字；
2,  请您在软件包的一级目录下创建以“LICENSE”为名的文件，将整个许可证文本放入该文件中；
3,  请将如下声明文本放入每个源文件的头部注释中。

Copyright (c) Huawei Technologies Co., Ltd. [Year of First Publication]-[Year of Latest Update]. All Rights Reserved.
memfabric_hybrid is licensed under Mulan PSL v2.
You can use this software according to the terms and conditions of the Mulan PSL v2.
You may obtain a copy of Mulan PSL v2 at:
         http://license.coscl.org.cn/MulanPSL2
THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND,
EITHER EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT,
MERCHANTABILITY OR FIT FOR A PARTICULAR PURPOSE.
See the Mulan PSL v2 for more details.

注意： 模板中的[Year of First Publication]、[Year of Latest Update]需要更改为贡献者首次创建年份和最近更新年份

Mulan Permissive Software License，Version 2
Mulan Permissive Software License，Version 2 (Mulan PSL v2)

January 2020 http://license.coscl.org.cn/MulanPSL2

Your reproduction, use, modification and distribution of the Software shall be subject to Mulan PSL v2 (this License) with the following terms and conditions:

0. Definition

Software means the program and related documents which are licensed under this License and comprise all Contribution(s).

Contribution means the copyrightable work licensed by a particular Contributor under this License.

Contributor means the Individual or Legal Entity who licenses its copyrightable work under this License.

Legal Entity means the entity making a Contribution and all its Affiliates.

Affiliates means entities that control, are controlled by, or are under common control with the acting entity under this License, ‘control’ means direct or indirect ownership of at least fifty percent (50%) of the voting power, capital or other securities of controlled or commonly controlled entity.

1. Grant of Copyright License

Subject to the terms and conditions of this License, each Contributor hereby grants to you a perpetual, worldwide, royalty-free, non-exclusive, irrevocable copyright license to reproduce, use, modify, or distribute its Contribution, with modification or not.

2. Grant of Patent License

Subject to the terms and conditions of this License, each Contributor hereby grants to you a perpetual, worldwide, royalty-free, non-exclusive, irrevocable (except for revocation under this Section) patent license to make, have made, use, offer for sale, sell, import or otherwise transfer its Contribution, where such patent license is only limited to the patent claims owned or controlled by such Contributor now or in future which will be necessarily infringed by its Contribution alone, or by combination of the Contribution with the Software to which the Contribution was contributed. The patent license shall not apply to any modification of the Contribution, and any other combination which includes the Contribution. If you or your Affiliates directly or indirectly institute patent litigation (including a cross claim or counterclaim in a litigation) or other patent enforcement activities against any individual or entity by alleging that the Software or any Contribution in it infringes patents, then any patent license granted to you under this License for the Software shall terminate as of the date such litigation or activity is filed or taken.

3. No Trademark License

No trademark license is granted to use the trade names, trademarks, service marks, or product names of Contributor, except as required to fulfill notice requirements in section 4.

4. Distribution Restriction

You may distribute the Software in any medium with or without modification, whether in source or executable forms, provided that you provide recipients with a copy of this License and retain copyright, patent, trademark and disclaimer statements in the Software.

5. Disclaimer of Warranty and Limitation of Liability

THE SOFTWARE AND CONTRIBUTION IN IT ARE PROVIDED WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED. IN NO EVENT SHALL ANY CONTRIBUTOR OR COPYRIGHT HOLDER BE LIABLE TO YOU FOR ANY DAMAGES, INCLUDING, BUT NOT LIMITED TO ANY DIRECT, OR INDIRECT, SPECIAL OR CONSEQUENTIAL DAMAGES ARISING FROM YOUR USE OR INABILITY TO USE THE SOFTWARE OR THE CONTRIBUTION IN IT, NO MATTER HOW IT’S CAUSED OR BASED ON WHICH LEGAL THEORY, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGES.

6. Language

THIS LICENSE IS WRITTEN IN BOTH CHINESE AND ENGLISH, AND THE CHINESE VERSION AND ENGLISH VERSION SHALL HAVE THE SAME LEGAL EFFECT. IN THE CASE OF DIVERGENCE BETWEEN THE CHINESE AND ENGLISH VERSIONS, THE CHINESE VERSION SHALL PREVAIL.

END OF THE TERMS AND CONDITIONS


How to Apply the Mulan Permissive Software License，Version 2 (Mulan PSL v2) to Your Software

To apply the Mulan PSL v2 to your work, for easy identification by recipients, you are suggested to complete following three steps:

  i. Fill in the blanks in following statement, including insert your software name, the year of the first publication of your software, and your name identified as the copyright owner;
  ii. Create a file named "LICENSE" which contains the whole context of this License in the first directory of your software package;
  iii. Attach the statement to the appropriate annotated syntax at the beginning of each source file.

Copyright (c) Huawei Technologies Co., Ltd. [Year of First Publication]-[Year of Latest Update]. All Rights Reserved.
memfabric_hybrid is licensed under Mulan PSL v2.
You can use this software according to the terms and conditions of the Mulan PSL v2.
You may obtain a copy of Mulan PSL v2 at:
         http://license.coscl.org.cn/MulanPSL2
THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND,
EITHER EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT,
MERCHANTABILITY OR FIT FOR A PARTICULAR PURPOSE.
See the Mulan PSL v2 for more details.

```


</details>
