# BM 独立部署多卡复用单卡 Transport

2026-12-20 · [实施计划](./standalone-fusion-reuse-plan.md) · [上一轮记录](./standalone-fusion-reuse-results.md) · [本轮提交与完整差异](https://gitcode.com/nbbb24/memfabric_hybrid/commit/58a3248e9bd2768b1f0de13e3e1bf7016b3465a4) · [GitCode PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949/diffs)

每张卡继续通过 [OpenSingleDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/58a3248e9bd2768b1f0de13e3e1bf7016b3465a4/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L156) 使用与融合部署相同的 RDMA、AICPU、HCOMM 或 URMA 实现。多卡层决定把请求发给哪张卡，并在该卡的设备上下文中调用单卡实现。本轮把读写、同步入口和批量结果处理合并，减少了多卡层保存的重复注册信息。

## 代码量怎么变了

只改了 PR 已涉及的 4 个生产文件和 1 个单测文件。基线为 [a2b89d5ff](https://gitcode.com/nbbb24/memfabric_hybrid/commit/a2b89d5ffe55560c96464ab4853976608b6a16fd)，本次为 [58a3248e9](https://gitcode.com/nbbb24/memfabric_hybrid/commit/58a3248e9bd2768b1f0de13e3e1bf7016b3465a4)，tree 为 `9da0de64e8cd88d30102952331f93f540fe4389b`。

| 统计范围 | 上一版行数 | 本版行数 | 净变化 |
| --- | ---: | ---: | ---: |
| MultiDeviceTransportManager，含头文件 | 683 | 649 | −34 |
| ComposeTransportManager 及公共实现，含头文件 | 1,061 | 1,022 | −39 |
| 以上生产代码合计 | 1,744 | 1,671 | **−73** |
| 相关单测文件 | 2,156 | 2,216 | +60 |

本次提交生产代码 +285 / −358，测试 +87 / −27，合计净减 13 行。以 [master 86e4ccd57](https://gitcode.com/Ascend/memfabric_hybrid/commit/86e4ccd57361c54b5b8848861658b47199ed28c2) 为参照，整个 PR 的文件数仍为 98。部分原有实现改写成共用入口，Git 会把原文计入删除、新入口计入新增。生产代码累计差异从 +2,530 / −8,412 变为 +2,601 / −8,556，累计新增多了 71 行，删除多了 144 行。

## 调用路径与边界

| 路径 | 本次处理 |
| --- | --- |
| [读写与同步入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/58a3248e9bd2768b1f0de13e3e1bf7016b3465a4/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L47) | 同步读写、异步读写、批量异步读写和同步共 7 个入口共用。融合按原协议顺序尝试，独立部署按 rank 选择已建链的卡，透传单卡返回码。 |
| [设备分发](https://gitcode.com/nbbb24/memfabric_hybrid/blob/58a3248e9bd2768b1f0de13e3e1bf7016b3465a4/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.h#L90) | 查询路由、持有读锁、切换设备上下文并调用对应单卡。没有路由时返回未连接，选中卡失败时不把请求转到另一张卡重放。 |
| [批量提交](https://gitcode.com/nbbb24/memfabric_hybrid/blob/58a3248e9bd2768b1f0de13e3e1bf7016b3465a4/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L693) | [按卡分组](https://gitcode.com/nbbb24/memfabric_hybrid/blob/58a3248e9bd2768b1f0de13e3e1bf7016b3465a4/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L505) 后复用相同的单卡提交与结果合并逻辑。每个 rank 对只进入一组，只有成功组的本地索引、未注册分组和待同步 rank 才会合并。后续卡失败时同步已提交的卡。 |
| [多卡注册](https://gitcode.com/nbbb24/memfabric_hybrid/blob/58a3248e9bd2768b1f0de13e3e1bf7016b3465a4/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L226) | 每个多卡管理器按地址保存一份原始 MR 和引用计数。每卡保留是否持有映射、是否完成注册两项状态。各卡使用自己的设备地址注册，调用方提供的设备地址不由适配器解除映射。 |
| [释放与回滚](https://gitcode.com/nbbb24/memfabric_hybrid/blob/58a3248e9bd2768b1f0de13e3e1bf7016b3465a4/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L203) | 失败时逆序回滚已取得的资源。注销成功后解除映射失败，重试只补做解除映射。关闭单卡后仅释放适配器拥有的映射。 |
| [建链与路由](https://gitcode.com/nbbb24/memfabric_hybrid/blob/58a3248e9bd2768b1f0de13e3e1bf7016b3465a4/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L428) | 复用逐卡切换上下文的流程。连接准备与更新交给各卡的 Transport，所有卡成功后再发布路由。 |

保留多卡端点和密钥编码、匹配规则、每卡映射所有权与失败清理进度。设备拷贝模块可绕过上层 Compose 直接注册，原生 RDMA 也不保证为重复注册维护引用计数，因此多卡入口仍需按地址管理引用。没有新增公共 C 或 Python 接口、环境变量或控制消息。内部 C++ 类布局和方法归属发生变化，相关库需配套重编。

## 验证

在 openEuler aarch64、GCC 12.3.1、CMake 3.31.12、Ninja 环境用 DEBUG 模式测试。依赖版本沿用[上一轮记录](./standalone-fusion-reuse-results.md)。最终两轮分别在独立网络和挂载命名空间中执行，使用 CANN 测试桩。已比对全部 5 个变更文件的 SHA-256，测试源码与提交一致。

- 在原提交上先验证已有 5 项多卡用例。补入直接重复注册、解映射失败重试和读写错误分发对照后，原提交与第一版修改分别通过 111/111。
- 最终版本相关模块 13 个套件通过 528/528，包含 [9 项多卡测试](https://gitcode.com/nbbb24/memfabric_hybrid/blob/58a3248e9bd2768b1f0de13e3e1bf7016b3465a4/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1932)。新增用例还验证关闭只释放自有映射，以及两张卡的本地索引、未注册项和待同步 rank 如何合并。
- 全量 DEBUG 单测共 154 个套件、2,917 项，2,910 项通过，7 项跳过，0 项失败。与上一轮跳过清单一致，涉及 Ascend 950 运行时 1 项、容器回环地址 2 项、ARM 下 mockcpp 成员函数替换 3 项和链路本地 IPv6 地址 1 项。各轮用例有重叠，不能相加。
- 本次增量与对 master 的差异均通过 `git diff --check`，改动行通过 clang-format 18.1.8 检查。动态库的 `hybm_`、`smem_` C 导出名称数量分别为 40、113，未做跨版本 ABI 兼容性验证。

在已初始化子模块的独立 Linux 工作树中复现相关回归与全量单测。

```bash
export MF_UT_BUILD_TYPE=DEBUG MF_BUILD_JOBS=10
filter='MultiDeviceTransportManagerTest*:*ComposeTransportManagerTest*:*DeviceRdmaHcomm*:*'
filter+='DeviceUrmaTransportManagerTest*:*RdmaTransportManagerTest*:*RdmaAicpu*:*'
filter+='HybmComposeDataOpTest*:*HybmDataOpDeviceRdmaTest*:*HybmDataOpDeviceUrmaTest*:*'
filter+='HybmEntityDefaultTest'
bash script/run_ut.sh --fast "$filter"
bash script/run_ut.sh --fast
git diff --stat a2b89d5ff 58a3248e9 -- src test
git diff --check 86e4ccd57 58a3248e9
```

**验证边界**　测试机的 `hccn_tool` 报驱动动态库缺少 `dms_get_util_from_udis` 符号。上述测试覆盖软件分发、错误返回和资源释放，未验证真实两卡 DVA、跨节点 RDMA 或 URMA 数据通路、运行中掉卡恢复及吞吐。未执行 ASAN 和覆盖率门限检查。
