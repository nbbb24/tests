# A2 Standalone 功能回归

验证日期为 2026-12-12（UTC+8）。本次在一台 910B3 测试主机的 `vllm-sxy` 容器中先验证原始版本，再对齐源仓 `master` 并复测。两个进程分别绑定宿主物理卡 4、5，容器内使用逻辑卡 0、1。

## 版本和结果

| 版本 | 同机 | 模拟跨机 |
| --- | --- | --- |
| 原始 `A5_standalone` `33e266ea8c30a24d6218ff51e7d1d4fc40b5758c` | 通过，`LOCAL` | 通过，`REMOTE`，Proxy 无远端池的 HVA |
| 收敛后 `A5_standalone` `c4211aefa8c645f73ac31ca71adbf06f531bfdda` | 通过，`LOCAL` | 通过，`REMOTE`，Proxy 无远端池的 HVA |

表中四次成功运行的 Provider 和 Proxy 退出码均为 0。每次单向传输 65,536 字节，`H2G` 和 `G2H` 均返回 0，接收端 CPU 逐字节验证均为 `mismatched=0/65536`。两次同机运行中，Proxy 也通过 HVA 直接读到了 Provider 写入的初始填充值。

## 测试配置

- 系统为 Linux aarch64，Ascend 芯片 910B3，驱动 `26.3.0.b071`，CANN `9.2.1`，GCC `11.4`，Python `3.12.16`，容器镜像 `quay.io/ascend/vllm-ascend:v0.30.0`。
- 两个 Git 提交均独立构建，使用 `MF_BUILD_JOBS=4 bash script/build_and_pack_run.sh --build_mode DEBUG`，在内存盘安装到独立的 Python venv，并为各自的 CANN 私有配置执行 `mfcli kernel install --soc-version A2`。
- 使用 `host_shm:device_rdma` 和 56 位 GVA。Provider 提供 2 MiB DRAM，Proxy 本地池为 0。`MF_HYBM_RDMA_USE_HCOMM=0`、`MF_HYBM_RDMA_USE_AICPU=0`、`MF_HYBM_ENABLE_4K_PAGE=1`。同机的 `MF_HYBM_RDMA_SWAP_SPACE_SIZE=0`，模拟跨机设为 `64`。
- 原版模拟跨机使用只监听 loopback 的临时 TCP 中继，两端以 `127.0.0.1` 和 `127.0.0.2` 访问同一个 store，让节点判定进入 `REMOTE`。收敛版两端共享同一个 loopback store，分别设置 `TEST_MF_STANDALONE_NODE_GROUP=0`、`1`。同机用例不设置该变量。
- 收敛版显式传入 `bm.create2(..., deployment_mode=bm.BmDeploymentMode.STANDALONE)`。最终复测等 Provider 加入并用 CPU 写初值后再初始化 Proxy。Proxy 验证映射行为并执行 `H2G`，Provider 用 CPU 校验并写入第二组数据，Proxy 执行 `G2H` 并用 CPU 校验。工作缓冲区由匿名 `mmap` 分配。
- 数据按字节生成。初值为 `0xA5`，`H2G` 的第 `i` 个字节为 `(31*i + 7) % 256`，`G2H` 为 `(17*i + 71) % 256`。原版和收敛版得到的 SHA-256 一致。

| 校验 | 字节差异 | SHA-256 |
| --- | ---: | --- |
| 同机 Proxy 直接读 Provider 初值 | 0 / 65536 | `77007cd74a06dc54e5114d01a41d2721679d5668a0c20022fe102c87ad4d65b8` |
| Provider CPU 校验 `H2G` | 0 / 65536 | `ef4636928161808e87035fa51983821677527ccd9661991c5d0126a778b2268a` |
| Proxy CPU 校验 `G2H` | 0 / 65536 | `b124d9bf96470fe85036a6c6a3fe3468b58ba0b592a59e04dd8bbe0a48d927ce` |

## 收敛版运行证据

```text
import provider rank=0 identity=127.0.0.1/127.0.0.1 verdict=LOCAL
proxy sees provider pages: mismatched=0/65536
proxy H2G ret=0
proxy G2H ret=0
RESULT mode=same provider=0 proxy=0

test standalone node group configured, rank=0 group=0
test standalone node group configured, rank=1 group=1
remote_pool_has_no_host_va=yes
import provider rank=0 identity=127.0.0.1/127.0.0.1 verdict=REMOTE
proxy H2G ret=0
proxy G2H ret=0
provider CPU verified PUT: mismatched=0/65536
proxy CPU verified GET: mismatched=0/65536
RESULT mode=cross provider=0 proxy=0
```

## 复测中的失败和定位

合入新 `master` 后，首次复测沿用了旧调用，`bm.create2` 没有传 `deployment_mode`。新版 Python 绑定默认 `IN_PROCESS`。运行日志确认进入了 `clusterRole: DEFAULT, deploymentMode: 0` 和 `HybmHostShmSegment`，Provider 随后在预留内存时报告 `provider segment has no host shm.`，Proxy 的 GVA 转 HVA 返回 `-12`。同一二进制显式选择 `STANDALONE` 后，进入 `HybmConnBasedSegment`，两条用例均通过。这次修正仅改变测试调用参数。

最终包的一次并发启动重测中，Proxy 于 `02:36:24.130`（UTC+8）先收到 `PROMOTE_TO_ACTIVE` 并在尚无 Provider 的情况下查询 GVA。Provider 于 `02:36:24.563` 才发送 `JOINREQ`。测试立即将 `GVA registration not found` 判为失败，退出后 Provider 读到控制通道 EOF。这次失败发生在传输开始前。最终复测在 Provider 加入并写入初值后才启动 Proxy 的 BM 初始化，使用同一二进制验证两条路径，均通过。

## 与 master 的差异

源仓基线为 `267e7de5cf59898030a876dee7ac18eadf48f5b5`。最终只在 A5 `host_shm:device_urma` 且显式选择 `STANDALONE` 的路径切换 VMM，沿用 Conn 段、Provider 服务、同节点判定和导入清理，没有新增 segment。Proxy 导入后建立 `GVA → HVA` 映射，显式注册池内缓冲区时才授权设备访问，并交给现有 URMA 注册路径。相对该基线差异为 9 个文件、增加 381 行、删除 28 行，含 67 行回归用例。收敛前分支特性差异为增加 402 行、删除 31 行。`git diff --check` 通过。

## 定向单测

使用 aarch64 DEBUG 构建和 mock CANN/驱动，运行 `HybmConnBasedSegmentTest.*`、`ProviderUrmaPathTest.*`、`SmemBmTest.NodeIdentityStandaloneNodeGroup` 和 `HybmMemSegmentTest.*`。共 **98 项通过**，退出码 0。

- `A5VmmProxyGrantsDeviceAccessOnExplicitRegistration` 验证非 Standalone 不启用 VMM、同机导入仅有 HVA、显式注册后获得设备访问，以及在活动注册释放前拒绝拆池。
- 合入 `master` 后，旧单测 `LocalProviderRegistrationIsLimitedToA5Urma` 的 A5 正例仍用传统 SHM 描述导入精确 `host_shm:device_urma` 组合。首次运行在 `ReserveMemorySpace` 的 VMM GVA 校验报 `-2`，同批 97 项通过。把这个正例移到仍走传统 SHM 的底层 `device_urma` 配置，保留对 `HalHostRegister` 和注销的断言。精确组合由新的 VMM 用例覆盖。
- 首次 Windows 子模块快照携带 CRLF，`mockcpp_support_arm64.patch` 明确报 `different line endings`。在容器内存盘规范该第三方工作副本的行尾后，构建通过，未修改仓库依赖。

```text
[       OK ] HybmConnBasedSegmentTest.A5VmmProxyGrantsDeviceAccessOnExplicitRegistration
[       OK ] SmemBmTest.NodeIdentityStandaloneNodeGroup
[==========] 98 tests from 4 test suites ran.
[  PASSED  ] 98 tests.
```

## 验证范围与清理

实机结果覆盖 A2 `host_shm:device_rdma` 的同机 SHM 及模拟远端 Device RDMA 路由。两端位于同一主机。真实双物理机链路和 A5 的 VMM/URMA 真机验证待补。

每次实机用例前检查卡 4、5 的 `npu-smi info` 和设备打开情况，仅在确认空闲后启动。构建、安装和运行日志放在容器 `/mf-test` 的 tmpfs。验证结束后只停止了测试前处于退出状态的 `vllm-sxy`，内存盘随之释放。停止后卡 4、5 仍为 `OK`，均无运行进程。
