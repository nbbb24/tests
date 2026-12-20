# BM 独立部署复用融合逻辑的实施记录

2026-12-20 · [实施计划](./standalone-fusion-reuse-plan.md) · [GitCode PR #1949 差异](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949/diffs) · [本轮代码快照](https://gitcode.com/nbbb24/memfabric_hybrid/tree/a2b89d5ffe55560c96464ab4853976608b6a16fd)

**结论**　独立部署可以直接复用融合的窗口查找、退组后的缓存清理和 HCOM 建链校验。Proxy 入口仍要识别本地池、窗口空洞和远端 Provider，多卡层仍负责每张卡的映射与注册。保留这些差异，才能让相同的地址在两种部署下按各自的有效范围参与分组。

候选版本在 aarch64 隔离环境执行了 154 个测试套件，共 2,913 项，2,906 项通过，7 项按环境跳过，0 项失败。尚无本轮双节点实机结果或性能结论。

## 比较版本

| 版本 | 固定提交 | 用途 |
| --- | --- | --- |
| M | [86e4ccd57](https://gitcode.com/Ascend/memfabric_hybrid/commit/86e4ccd57361c54b5b8848861658b47199ed28c2) | 推送时核对的上游 master |
| P | [36e44803b](https://gitcode.com/nbbb24/memfabric_hybrid/commit/36e44803b4223e0a28676be835fc7fc2000952b8) | 修改前 PR 头 |
| B | [bccb1de1c](https://gitcode.com/nbbb24/memfabric_hybrid/commit/bccb1de1cbde9e99d88af7e2ce36e1e19af60b71) | P 合入 M 后的集成基线，tree 为 `e7748801ae2855348f1556158c1688783fddf702` |
| C | [a2b89d5ff](https://gitcode.com/nbbb24/memfabric_hybrid/commit/a2b89d5ffe55560c96464ab4853976608b6a16fd) | 本轮交付，tree 为 `2a56588d0f81ee15b50f14dbfd581f9f0922ae58` |

合入时保留了 master 普通 HOST_SHM 每块最多 4,096 项的处理和 SMEM 导入、映射跟踪，也保留了 PR 的 JOIN 标志和 Provider 拷贝限制。GitCode 源分支和 PR 头已核对为同一提交。

| 差异范围 | 生产源码 | 测试 |
| --- | --- | --- |
| B → C，本轮增量 | 14 个文件，+250 / −205 | 7 个文件，+488 / −125 |
| M → C，整个 PR | 77 个文件，+2,530 / −8,412 | 21 个文件，+1,184 / −2,325 |

## 按提交查看改动

| 提交 | 改动与保留的行为 |
| --- | --- |
| [f7990d04d](https://gitcode.com/nbbb24/memfabric_hybrid/commit/f7990d04db25f2494aa740b5d38ec0303a41a73c) | 增加融合、Proxy 单笔与批量分组对照，检查 rank 对、索引、顺序、映射范围、清理失败和 HCOM 非法 rank。 |
| [c9a58de0e](https://gitcode.com/nbbb24/memfabric_hybrid/commit/c9a58de0e7c2404c5033685fdf56011f6643ee5c)、[b57ad4c57](https://gitcode.com/nbbb24/memfabric_hybrid/commit/b57ad4c57c4e52865e130d25615492e651ea3ca0) | 去掉两个只写的 rank 数组，复用 `FindRemoteRankByVa`。MM 在一次共享锁内分类源和目标，返回范围和 DRAM rank。分组器保留 HBM 优先级，区分 rank 0、普通地址和窗口内空洞。线程局部临时数组从 6 个减至 2 个。融合沿用 `LocateAddrAndRank`。 |
| [e65b4157e](https://gitcode.com/nbbb24/memfabric_hybrid/commit/e65b4157ecffaed555e18390d27724e21f223975) | 只共用 Tag 和已导入 rank、内存缓存的清除。单 rank 失败后继续、批量失败提前返回和成功后的 `CleanUp` 规则保持原样。 |
| [79163c83c](https://gitcode.com/nbbb24/memfabric_hybrid/commit/79163c83ca7231a7261974f0c3758a136ba57644) | HCOM 首次准备和增量更新共用 rank 范围校验，去掉遍历用的参数深拷贝，保留 NIC、MR 和重连注册顺序。 |
| [705897167](https://gitcode.com/nbbb24/memfabric_hybrid/commit/70589716794d5cd2e8524996862e97a590482855) | HCOMM 只使用当前实例本次打开时的线程上下文，独立部署的完成 stream 绑定逻辑设备。 |
| [d0c6e2acc](https://gitcode.com/nbbb24/memfabric_hybrid/commit/d0c6e2acc4f567335e295ac9cb6d7c4d323cf2f0) | 多卡按卡管理注册引用和 DVA，第二卡失败只回滚本轮已取得的引用，注销重试跳过已完成的卡。所有卡准备或更新成功后再发布路由。单卡 Provider 继续使用适配器。 |
| [91f8daaf7](https://gitcode.com/nbbb24/memfabric_hybrid/commit/91f8daaf79b255eefd6b95e1bed3df41e7f9a3f0) | 双向覆盖本机 URMA 批量阈值 63、64、65,536、65,537。未接管才继续普通 SHM，已接管时成功或失败均结束该组，避免重放。验证依赖 mock。 |
| [e054166a6](https://gitcode.com/nbbb24/memfabric_hybrid/commit/e054166a6b0bb8fe7ef080bdf0f54c0f4c1101b5) | 仅当起始地址、长度和文件偏移都按 1 GiB 对齐时才尝试相应大页，保留原回退路径。释放后再预留原址，检查是否有残留映射。 |
| [a2b89d5ff](https://gitcode.com/nbbb24/memfabric_hybrid/commit/a2b89d5ffe55560c96464ab4853976608b6a16fd) | Provider 池测试按配置分别检查匿名 memfd 和具名文件的归属、锁和资源释放。 |

## 验证结果

| 对象与场景 | 运行 | 通过 | 跳过 | 失败 |
| --- | ---: | ---: | ---: | ---: |
| M 相关模块首轮 | 1,143 | 1,134 | 1 | 8 |
| B 相关模块首轮 | 1,155 | 1,146 | 1 | 8 |
| M 全量，162 个套件 | 2,933 | 2,919 | 7 | 7 |
| C 全量，154 个套件 | 2,913 | 2,906 | 7 | 0 |
| C 默认池与本机拷贝 | 131 | 130 | 1 | 0 |
| C 具名文件池，`MF_HOST_SHM_USE_MEMFD=0` | 87 | 87 | 0 | 0 |

M 与 C 的测试集合随整个 PR 的代码迁移而变化。全量跳过的 7 项名称完全一致，涉及缺少 Ascend 950 设备运行时的本机拷贝 1 项、容器环境的回环地址 2 项、ARM 下 mockcpp 成员函数替换不稳定的 StoreFactory 3 项、缺少链路本地 IPv6 地址 1 项。

### 基线故障和修复证据

1. M 和 B 首轮相同的 8 项失败，在各自新进程中按失败集合重跑均为 8/8。6 项涉及共享内存，另 2 项是 `SmemTransTest.smem_trans_create_success` 和 IPv6 变体。后两项在 M 和 C 全量运行中都通过，未确定首轮子进程异常的根因。
2. M 全量失败的 7 项为上述 6 个共享内存用例及 `HybmMemSegmentTest.HybmConnBasedSegment_ReserveMemorySpace`。在 M 新进程中只重跑这 7 项全部通过，在 C 全量日志中逐条核对也全部通过。
3. 在支持 1 GiB 大页的机器上，先释放 2 MiB 切片再预留原址可复现错误。内核会扩大大页映射，按原切片长度解除映射返回 `EINVAL (22)`，下一次原址预留返回 `EEXIST (17)`。修复后测试直接断言原址可重新预留。具名文件模式还暴露了旧测试固定假定匿名池的问题，现已按实际后端断言。

### 分步回归

- 向 M 移入分组和清理对照后连同窗口测试通过 4/4。B 加入 HCOM 校验对照后通过 5/5。
- 在 B 上运行 5 项多卡和 HCOMM 风险用例，复现 4 项失败，分别为重复注册丢失卡上地址或过早解映射、第二卡注册失败时注销未取得的资源、部分路由提前可见、同线程同步了另一实例的待完成任务。第二卡批量提交失败时，原实现已经会同步第一卡一次，保留该行为。
- 去掉无效 rank 输出、复用分类结果两步分别通过 118/118。清理与 HCOM 回归通过 273/273，HCOMM 通过 230/230，多卡回归通过 376/376。最终版本另覆盖注销重试和逻辑设备 stream。

## 复现方式

运行环境为 openEuler aarch64、GCC 12.3.1、CMake 3.31.12、Ninja，使用 DEBUG、UT 的 CANN 桩库和独立构建目录。GoogleTest 固定为 `15460959cbbfa20e66ef0b5ab497367e47fc0a04`，mockcpp 为 `e8d8b8fa25830b7f6b94281c5c5aee67ee87836f`，HCOM 为 `ad90db1c3c9fa2e990dbe196c826b83101727da6`。每轮使用独立网络和挂载命名空间，启用回环，隔离 /dev/shm 和 2 MiB hugetlbfs。以下命令在对应提交的独立 Linux 工作树中运行。测试脚本会管理该工作树的 build 和 output 目录。

```bash
git submodule update --recursive --init
export MF_UT_BUILD_TYPE=DEBUG MF_BUILD_JOBS=10
filter='HybmEntityDefaultTest*:*HybmCopyGroupClassifierTest*:*HybmConnBasedSegmentTest*:*'
filter+='HybmHostShmSegmentTest*:*HybmProviderNumaPolicyTest*:*HybmComposeDataOpTest*:*'
filter+='HybmDataOpHostShmTest*:*HybmDataOpDeviceUrmaTest*:*LocalCopy*:*'
filter+='HybmDataOpHostRdmaTest*:*HostHcom*:*HcomTransportManagerTest*:*'
filter+='ComposeTransportManagerTest*:*HybmDataOpDeviceRdmaTest*:*RdmaTransportManagerTest*:*'
filter+='RdmaAicpu*:*JoinableRanksQpManagerTest*:*DeviceUrmaTransportManagerTest*:*'
filter+='DeviceRdmaHcomm*:*GroupManagerTest*:*SmemBm*:*'
filter+='SmemTransTest'
bash script/run_ut.sh --fast "$filter"
bash script/run_ut.sh --fast 'HybmConnBasedSegmentTest*:*HybmHostShmSegmentTest*:*HybmProviderNumaPolicyTest*:*HybmComposeDataOpTest*:*HybmDataOpHostShmTest*:*LocalCopy'
MF_HOST_SHM_USE_MEMFD=0 bash script/run_ut.sh --fast 'HybmConnBasedSegmentTest*:*HostShm*:*HybmProviderNumaPolicyTest'
bash script/run_ut.sh --fast
```

比较时以每组实际执行的用例数为准，分组之间有重叠。各版本的快速构建复用同版本的构建目录。单独复查大页问题时，在支持 1 GiB 大页的环境中依次执行以下两个用例。

```bash
bash script/run_ut.sh --fast 'HybmConnBasedSegmentTest.FreeMemory_ReleasesSlicesAndReservedWindow:HybmConnBasedSegmentTest.ReplacedInodeRemapsNewPoolDespitePreopenedOldDescriptor'
```

## 兼容性与未完成的验证

- B → C 没有新增 C 或 Python 公共接口、环境变量或控制消息，也没有改变多卡编码格式。对比动态库中已定义的 C 导出名称，两个版本的 `hybm_` 40 项和 `smem_` 113 项分别一致。内部 C++ 方法签名和对象布局有变化，相关库应配套重编，未验证跨版本二进制兼容。
- B → C、P → C、M → C 均通过 `git diff --check`。B → C 的 C++ 改动行通过 clang-format 18.1.8 检查。测试目录的 21 个变更文件与 C 提交逐个比对 SHA-256 一致。
- A5 必须先独立证明 URMA 加速命中和回退，再迁移到 HOST_SHM DataOp，核对同步、重映射和解注册顺序。当前保留 MM 持有资源和执行拷贝的既有路径。
- Host RDMA 保留独立部署整批 IO 保护、已注册 HBM 直读与显式连接策略。后续替换具体传输类依赖前，需要验证无 swap、部分提交失败、退组并发和旧连接回调。
- 多卡验证覆盖适配器发布路由和注册回滚，尚未证明每张卡内部建链状态均可回滚。A2 跨进程 DVA、A5 真机加速、掉卡双端重选、退组排空和快速重入、混合版本均待实机验证。
- 本轮未执行双节点 ST、性能压测、ASAN 或覆盖率门限检查。性能复测沿用[计划中的硬件与工作负载矩阵](./standalone-fusion-reuse-plan.md)，在相同机器、卡、协议和 NUMA 配置下交替运行 M、B、C，分别报告方向、块大小和实际后端。
