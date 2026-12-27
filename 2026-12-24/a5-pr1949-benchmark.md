# A5 上 memfabric_hybrid PR #1949 的 BM 拷贝与故障验证

2026-12-28（北京时间） · [PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · [本轮 cb9b8a6d](https://gitcode.com/Ascend/memfabric_hybrid/commit/cb9b8a6d4d732883f60b9b877740b5692d447427) · [master 82715849](https://gitcode.com/Ascend/memfabric_hybrid/commit/82715849c712454b161a0ea2077af20394d3f33e)

**建议先解决退组确认和协议判定，再合入。** 对照 [GitHub 的 14 项故障清单](../2026-12-27/pr1949-issue-checklist.md)，#1 的内存池保护已经进入 PR。#4 仍会因退组顺序不同而跳过确认，#13 仍可能让实际使用 URMA 的 Provider 跳过等待。Provider 间 G2G 批量拉取仍在下发前返回 `-2`。

| 本轮检查 | 结果 | 证据范围 |
|---|---|---|
| PR 原版定向 UT | 619 项，611 通过、2 失败、6 跳过 | 8 个测试文件，未跑全量 UT |
| 独立副本补测 | 20 项，5 通过、15 未满足预期 | 模拟设备、通道、应答或释放，使用项目实际的状态机和判断逻辑。多个用例可对应同一问题，部分断言检查的是拟议行为 |
| A5 benchmark | 0 个有效测点 | 单卡融合 local 一处设备忙，另一处进入拷贝后达到 250 秒测试时限，无结果文件。复查时已有业务占卡，后续测试未启动 |
| 最新 master | 构建、安装、内核安装和源码对照完成 | 本轮没有新的 master 真机数据 |

[上轮 ef3e8976 完整报告及历史对照](https://github.com/nbbb24/tests/blob/8375c89d7c1545e1e13005bacebf7ba0981813f8/2026-12-24/a5-pr1949-benchmark.md) 中融合部署 646/646、命名共享文件独立部署 190/190 均为旧版本实测。本轮尚未验证两种部署的全方向、同机双卡、模拟跨机、真实跨机及 Provider 间的数据一致性。

## 优先处理的退组问题

### #4 入组应答丢失、退组顺序和重试

让 Provider 和 Proxy 建立已交换信息的链路，整个测试不发送 REMOVE ACK。观察 Provider 的退组回调和等待列表。

| 操作顺序 | 成功回调次数 | 待确认对端数 |
|---|---:|---:|
| Provider 先退，Proxy 后断连 | 0 | 1 |
| Provider 先退，Proxy 后主动退出 | 0 | 1 |
| Proxy 先断连，Provider 后退 | 1 | 0 |
| Proxy 先主动退出，Provider 后退 | 1 | 0 |

[ResetRankState 与 Checkout](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L377) 根据退组时仍存在的链路收集对端。Proxy 先退出会先清掉链路，Provider 随后看到空列表。建议在对端完成排空前，独立保留需要确认的实例及其访问关系。

- **Join 应答丢失**。模拟服务端接受入组后客户端收到失败，随后反初始化返回成功，Leave 调用为 0，实体指针清空。[Uninitialize](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L237) 仅在 `joined_ || removalPending_` 时发起退组。建议将入组结果未知保留为待确认状态，在确认未发布或已排空之前保留资源。
- **REMOVE ACK 超时**。推进等待截止时间，再换请求号重试，返回 `-1`，仍有 1 个待确认对端。[Checkout](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L421) 发现旧请求仍有对端时拒绝重试。建议按实例幂等重发并接受匹配的确认，继续阻止未确认释放。
- 这些测试验证了回调和清理分支。没有复现真实网络丢包、释放后访问或多 Entry 销毁中断。

### #13 分层协议覆盖

在两个独立用例中分别检查 [HYBM 最终协议](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/hybm/csrc/entity/hybm_entity_default.cpp#L71) 和 [SMEM 退组判定](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L495)。两组都配置 `host_shm:device_urma`。

| 原始协议 | HYBM 生效掩码 | SMEM 按原始选项等待 ACK |
|---|---:|---|
| HOST_SHM + DEVICE_RDMA（68） | 320 | 否 |
| HOST_SHM + DEVICE_URMA（320） | 320 | 是 |

HYBM 用分层结果覆盖协议，SMEM 仍读取原始位图。建议让退组和拷贝权限共用最终协议，并加一条覆盖入组到退出的集成测试。

## 其余清单逐项核对

| 编号 | 观测与范围 | 处理建议 |
|---|---|---|
| #1 | `84a06559` 已保留反注册未完成的池。`cb9b8a6d` 在关设备前逐个排空对端。原版 UT 覆盖保留内存池、移除失败阻止关卡、等待在途传输，均通过 | 保留保护。另有 swap 释放计数用例失败，见下文 |
| #2 | 同卡两对端，一个通道失败，健康目标也返回 `-101`。移除故障对端后健康目标恢复，但再连已移除目标返回 0。[ConnectRank](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2100) 遍历所有对端 | 只等待目标通道，未准备目标应报错 |
| #3 | 工作线程依次建链、查询、移除和关闭，返回成功、1 种协议、成功、成功，观察到 HCOMM 设备刷新 0 次 | 真机检查线程 ACL 上下文和当前设备。仅凭调用次数无法判定串卡 |
| #5 | 原版 UT 证实 Provider 可见 0 卡不兼容时不会自动改选其他卡 | 明确对端可达要求，若需回退则补选卡策略 |
| #6 | 端点变化后 Prepare 拒绝，[UpdateRankOptions](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2251) 返回 0，通道句柄不变，创建累计仅 1 次。同 rank 新实例 ADD 后旧 REMOVE 返回 0，新记录被移除 | 校验端点、实例和消息代次。批量选卡中途失败未覆盖 |
| #7 | Proxy 的 transport 移除失败时，RDMA 和 URMA 的 UnmapRank 均返回 `-1`，各保留 1 个导入记录 | 验证重试成功后的释放和 RDMA 兼容性 |
| #8 | 模拟已导入本地 Provider，启用本地 URMA 后，本地建链返回 `-101`，只尝试 1 个对端，后续健康远端未执行。关闭该路径时能跳过本地并成功 | 分开处理本地和远端失败，仍需真机验证 SHM 映射、反向链路及重连 |
| #9 | 首卡已注册，第二卡设为未注册。[QueryHasRegistered](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L319) 返回真，查询次数分别为 1、0 | 明确首卡、全卡和残留注册的语义 |
| #10 | 原版 UT 通过故障标记、跳过故障 rank、重新 Prepare 清标记和重入后链路查询 | 仍需实网断连恢复和在途请求验证 |
| #11 | `7ebd3572` 后，[Import](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L382) 仅对 Provider 做这组窗口检查。Proxy 对远端合法描述、基址偏移 1、长度超上限 1、零长度均返回 0 并缓存。原版同名池替换重映射用例通过 | 明确在哪一层拒绝异常描述。本次只导入元数据，未执行越界访问 |
| #12 | 模拟 A5 融合部署，单 rank 和双 rank 分别组合 HOST_SHM + RDMA 或 URMA，4 组均未启用独立部署本地优化，模拟批量下发通过 | 保留路径选择回归，另测实际传输 |
| #14 | 换卡清理旧卡失败，或第二卡准备失败且首卡回滚失败，后续 [RemoveRanks](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L477) 均返回 0，故障卡累计移除仅 1 次 | 保留失败卡与 rank 的关联，全部清理确认后再删除。尚未证明残留通道可传输 |

## Provider 间 G2G 与设备引用

**批量 G2G**。同一组两条有效范围，先推送再交换源和目标做拉取。推送返回 0，拉取返回 `BM_INVALID_PARAM`（−2），模拟数据算子共收到 1 批。[BuildUrmaProviderBatch](https://gitcode.com/Ascend/memfabric_hybrid/blob/cb9b8a6d4d732883f60b9b877740b5692d447427/src/hybm/csrc/entity/hybm_entity_default.cpp#L1369) 要求源在本地、目标在远端。若要支持批量拉取，应识别读写方向，按方向分别校验完整区间，再按对端和方向下发。该用例验证到算子入口。

**设备引用未归零早于 PR #1949**。此前 master `207e0749` 与 PR 同参真机对照，默认独立部署单卡剩 1、双卡剩 2。最新 master 与 PR 的 `hybm_gva.cpp`、`hybm_mem_segment.cpp`、`ascend_api_impl.cpp` 和 `hybm_entry.cpp` 无差异。关卡前排空 IO 与归还设卡引用是两件事。设卡按线程和设备累计，反初始化只对初始设备归还一次。建议在释放设备相关资源后，由持有线程按设备归还本库取得的引用。此前独立修复副本双卡连续三轮均归零，详见上轮报告。

## 测试方法和原版失败项

PR 和 master 分别在独立副本中切换到对应提交，再执行 `bash script/build_and_pack_run.sh`、`bash output/memfabric_hybrid-*.run --install --install-path="$SDK"`、`mfcli kernel install --soc-version A5`、`mfcli kernel info`，随后在 PR 版本尝试单卡基线。

```bash
mfcli benchmark bm --protocol device_urma --deployment-mode in_process \
  --device 0 --direction local --block-size 256B:64M --warmup-count 5 --copy-count 5
```

一次单卡启动在 ACL 初始化报告设备忙。另一次首次设卡因隔离环境缺少 UMMU 设备节点而失败，补齐后驱动日志已记录连续 D2H 拷贝。默认每次目标传输量为 128 MiB，256 B 档每批有 524288 块。达到外层 250 秒时限时未生成汇总，无法据此判定为建链卡死或某个方向失败。后续每批两块的缩小规模方案在启动前因业务占卡取消。

UT 使用独立 DEBUG 副本，关闭 HCOM、RDMA 和 UB 构建依赖，模拟设备接口。定向范围包括 HYBM Entity、连接式内存段、Device URMA、组合传输、SMEM BM Entry、组管理、地址分类和 URMA 数据算子。先运行原版用例，再在测试副本加入故障场景。未修改产品源码。6 项跳过涉及 Provider 池及 NUMA 策略。两个原版失败均与上轮一致。

- `RemoteIoAndSynchronizeUseDeviceKernel` 对无参 `GetThreadAclStream()` 设置了参数匹配，调用未匹配。建议保留次数和返回值校验，去掉参数约束。
- `FreeSwapMemoryFreesAfterCloseAndRetainsWhenStillRegistered` 期望释放 1 次，统计为 3 次。应按 swap 地址计数，当前结果不足以证明同一地址被重复释放。
