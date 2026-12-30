# A5 上 memfabric_hybrid PR #1949 正常拷贝验证

## 2026-12-30 · [2db3ab57](https://gitcode.com/Ascend/memfabric_hybrid/commit/2db3ab5797f2ba27ae21e81d50d090f73b0c0562)

[PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) 最新一轮调整了独立部署 URMA Provider 的主机内存映射。**101 + 104 真实双机 Provider G2G 逐字节校验通过 228/228，同机模拟另通过 456/456。** 最新原版 C++ 相关 UT 37/38，Python 3/3。独立部署退出时设备引用仍未归零。以下先列最新版本，前一版单独记录，两个版本的测点不合计。

### 真实双机

101 和 104 的物理卡 3 同时空闲后，两台各使用一张卡，容器中均为逻辑卡 0。`superPodId` 同为 0，`serverId` 分别为 1、0，拓扑 `localId` 分别为 11、3。两台使用真实节点身份、命名共享内存和独立 Provider，未设置模拟节点变量。双方分别向对方建立一条 URMA 通道，常规和混合批次均完成清理，进程退出码为 0。

随后在 101 使用物理卡 3、4，在 104 使用卡 2、3，执行两种部署的真实双机 2+2 benchmark。**独立部署 38/38，融合部署 152/152，双方退出码均为 0。** 独立部署的每台机器各有一个 Provider 和两个 Proxy。每台均记录两次 `proxy mapped local provider shm`。101 只向 rank 3–5 建立 URMA 通道，104 只向 rank 0–2 建立通道。没有本机 Provider 与 Proxy 互建 URMA 数据通道的记录。

**另一组 104 卡 2 + 126 卡 3 未通过。** 两端通过 TCP 交换元数据，`superPodId` 分别为 0、2，拓扑 `localId` 分别为 2、3，协议均为 `UBC_CTP`。双方各创建一条通道且 Prepare 成功。[WaitForChannelsReady](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/transport/wrapper/hcomm/hcomm_api_wrapper.cpp#L431) 每轮约 25.1 秒仍返回状态 1，连接返回 `-7`。双方外层 140 秒超时，退出码 124，未进入数据校验。前一版相同卡位也超时。日志能定位到设备通道未就绪，尚无法确定底层链路原因或归因于 PR。同一提交在 101 + 104 可以完成拷贝。应继续检查跨超节点的 EID、网络可达性和协议配置。

### Provider 间 G2G

| 组合 | 单次推送 | 单次拉取 | 批量推送 | 批量拉取 | 批次内混合推拉 | 退出时设备引用 |
|---|---:|---:|---:|---:|---:|---|
| 101 + 104，卡 3、3 | 38/38 | 38/38 | 38/38 | 38/38 | 76/76 | 每端 1 |
| 104，卡 2、3 | 38/38 | 38/38 | 38/38 | 38/38 | 76/76 | 每端 1 |
| 126，卡 0、1 | 38/38 | 38/38 | 38/38 | 38/38 | 76/76 | 每端 1 |

各用两个独立 Provider，每端一张卡和 4 GiB DRAM，`MF_HOST_SHM_USE_MEMFD=0`，仅同机模拟时设置不同节点身份。每个用例核对双方记录，只计一次。从 256 B 至 64 MiB 每次翻倍，共 19 档。源端发起为推，目的端发起为拉。单次调用 `copy_data`，批量调用 `copy_data_batch` 传两块。每档两轮不同的随机数据，每轮连续复制 5 次，逐字节核对源、目标和前后各 64 B 保护区。混合批次的两块方向相反，双方分别发起，覆盖先推后拉和先拉后推。成功轮次双方均输出 `CLEANED`，退出码为 0。

### 全方向 benchmark

`--direction all` 在独立部署覆盖 2 个方向，融合部署覆盖 8 个方向。每个方向取 19 档，按主组输出计数，对端重复输出不重复计。五种组合共 950/950 个测点输出正且有限的带宽，126 默认匿名大页另通过 38/38。104 默认匿名池初始化失败及 104 + 126 建链超时单列，均未产生可计数的测点。benchmark 检查结果表、方向、尺寸、带宽和退出码，逐字节校验见 G2G。以下为 64 MiB 时的 GB/s。

| 独立部署 | 测点 | D2rH | rH2D | 退出时剩余引用 |
| --- | ---: | ---: | ---: | ---: |
| 101 + 104 双机 2+2 | 38/38 | 32.282 | 20.358 | 每端 2 |
| 104 同组双卡 | 38/38 | 34.942 | 20.998 | 2 |
| 126 模拟 1+1 | 38/38 | 46.084 | 41.940 | 每端 1 |
| 126 模拟 2+2 | 38/38 | 37.749 | 36.979 | 每端 2 |
| 126 同组八卡 | 38/38 | 30.889 | 22.122 | 8 |
| 126 同组双卡，默认匿名大页 | 38/38 | 38.864 | 39.623 | 2 |

双机主组为 101，104 端独立输出的 D2rH 和 rH2D 分别为 21.164、16.934 GB/s。独立部署除表中注明的默认匿名大页外使用命名共享内存。104 同组双卡、126 同组八卡和默认匿名双卡分别映射本机 Provider 2、8、2 次，均无 URMA 通道创建或 Prepare。126 模拟双组 1+1 和 2+2 分别有 2、4 次本地映射。

| 融合部署 | 测点 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 101 + 104 双机 2+2 | 152/152 | 46.135 | 45.958 | 23.746 | 23.692 | 46.288 | 34.349 | 35.807 | 35.615 |
| 104 同组双卡 | 152/152 | 51.461 | 46.154 | 27.097 | 26.774 | 50.575 | 43.149 | 44.951 | 42.195 |
| 126 模拟 1+1 | 152/152 | 235.936 | 46.148 | 45.781 | 45.178 | 238.732 | 46.101 | 43.922 | 45.908 |
| 126 模拟 2+2 | 152/152 | 234.883 | 46.119 | 35.918 | 35.119 | 238.797 | 46.079 | 36.589 | 37.282 |
| 126 同组八卡 | 152/152 | 227.893 | 43.629 | 30.426 | 28.269 | 240.041 | 45.950 | 44.659 | 45.254 |

### 未解决的问题

1. **注册与注销 UT 失败。** 101 无卡 DEBUG 容器（HCOM 关闭）中，前一版相关 C++ UT 38/38，新版 37/38。唯一失败项 [ReleaseRegisteredHostMemory_UnregistersDeviceForProviderAndProxy](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L651) 单独重跑 3 次均失败，`HalHostUnregisterEx` 预期 4 次，实测 2 次。
   - [用例构造](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L56) 保留 [默认融合部署](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/mm/hybm_mem_common.h#L70)，只覆写内部 `clusterRole_`。[注册](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/mm/hybm_mem_segment.cpp#L351) 按 options 判断，两种角色都走设备注册。[释放](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L822) 按内部角色判断，跳过 Provider 的两次注销。正常 [角色初始化](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L125) 会根据部署参数推导角色，原始用例构造出的不一致状态不能直接证明真实业务泄漏。
   - 建议用真实独立部署配置，明确设置角色和本地池大小，按角色对称断言本层注册与注销次数。Provider 由 [多卡传输层](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/transport/multi_device/multi_device_transport_manager.cpp#L260) 管理映射，需另行核对该层的释放。
   - **独立 UT 副本两次复跑均为 39/39。** 只改上述测试文件，将一个用例拆成两个，传入独立部署模式、节点身份、角色和对应池大小，调用 `ValidateOptions()` 校验实际角色。两轮注册和释放后，Provider 在该层的注册和注销均为 0 次，Proxy 均为 2 次，切片、分配量和地址记录检查通过。首次在禁网容器内两条拆分用例均通过，其他依赖路由的 SMEM 用例遇到网络不可达。恢复原测试容器的 bridge 网络后完成两次复跑。未改产品代码，未提交测试代码。
2. **退出时仍有设备引用。** [hybm_uninit](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/hybm_entry.cpp#L141) 在 G2G 两端各报告 1 个剩余引用，独立部署同组双卡报告 2 个，双组每端各剩与本端卡数相同的引用，融合部署未见。该日志在 [历史 master 207e0749 对照](https://github.com/nbbb24/tests/blob/1b8b370639ef021c73dad1ee73c295d65c63715f/2026-12-24/a5-pr1949-benchmark.md) 已出现，不是 PR #1949 首次引入。本轮未重测 master。建议按线程和设备配对释放本库取得的引用，反初始化后逐轮断言归零。此处统计的是设备引用，和上述 HAL 主机映射注销次数是两项检查。
3. **无预留大页的默认匿名池失败。** 104 同一对卡默认 `CreateProviderMemfd` [映射 4 GiB](https://gitcode.com/Ascend/memfabric_hybrid/blob/2db3ab5797f2ba27ae21e81d50d090f73b0c0562/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1606) 返回 errno 12（ENOMEM），退出码 1。使用命名共享内存后通过。126 已预留大页，默认路径 38/38，两个 Proxy 均从 `/proc/<pid>/fd/<fd>` 映射。默认路径仍直接使用大页 memfd。见下方前一版的普通页对照。


### 前一版 [97b898b9](https://gitcode.com/Ascend/memfabric_hybrid/commit/97b898b925090bc951b0cb0b2a8e32e289905766) 对照

101 与 104 当时未同时空闲，无法对这对机器做前后版本比较。104 与 126 同用拓扑 localId 3 时端点匹配失败，换成 2 和 3 后通过选卡，等待通道就绪超时。101 + 126 同样超时。126 + 127 在 127 获取逻辑设备 ID 失败，128 和 129 也遇到容器 DCMI 初始化问题。前版同机模拟 Provider G2G 通过 380/380，126 两种部署共 760/760，默认匿名大页另通过 38/38。

#### 前一版普通页匿名文件对照

| 机器和卡号 | 独立部署双卡，默认匿名大页 | 独立副本，普通页 memfd | 64 MiB 普通页 D2rH / rH2D，GB/s |
|---|---|---|---|
| 101，3、4 | 映射失败，退出码 1 | 38/38 | 34.667 / 24.603 |
| 104，2、3 | 映射失败，退出码 1 | 未测 | — |
| 126，0、1 | 38/38，38.828 / 38.716 GB/s | 38/38 | 38.055 / 30.723 |

101、104 未预留大页。默认 [MapProviderShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/97b898b925090bc951b0cb0b2a8e32e289905766/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1625) 直接返回 CreateProviderMemfd 的结果。该路径用 [MFD_HUGETLB](https://gitcode.com/Ascend/memfabric_hybrid/blob/97b898b925090bc951b0cb0b2a8e32e289905766/src/hybm/csrc/common/hybm_host_shm_util.cpp#L107) 创建文件，随后 [mmap 4 GiB](https://gitcode.com/Ascend/memfabric_hybrid/blob/97b898b925090bc951b0cb0b2a8e32e289905766/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1605) 返回 errno 12（ENOMEM），没有回退到普通页。126 有大页，原版默认路径通过。

在独立副本中依据 `TryHugetlbfsAvailable()` 切换到普通页 memfd，并同步设置 `useHugetlbfs_`。两台机器均观察到 Proxy 两次通过 `/proc/<pid>/fd/<fd>` 映射成功，未创建同机 URMA 通道。该实验说明普通页匿名文件可行。**建议先尝试实际映射大页，仅在大页不支持或资源不足时清理旧 fd 并改用普通页，按最终映射类型更新标志。** 126 容器未挂载 hugetlbfs 仍可使用大页 memfd，单看挂载点会误判。

### 复现条件

101、104 和 126 使用 Ascend950DT，前两台驱动 26.3.0.b081，126 为 26.3.0.b060，CANN 9.3.0.P253。本轮 101、104、126 均在独立目录构建 2db3ab57。切换分支后，在临时容器内按以下顺序执行，安装、临时文件和日志限定在实验目录。前一版普通页副本单独构建，未向 PR 提交源码。本轮未做故障注入。

```bash
bash script/build_and_pack_run.sh
bash output/memfabric_hybrid-*.run --install --install-path="$W/sdk"
source "$W/env.sh"
mfcli kernel install --soc-version A5
mfcli kernel info
MF_HOST_SHM_USE_MEMFD=0 mfcli benchmark bm --log 0 --protocol device_urma \
  --deployment-mode standalone --device 0-7 --direction all \
  --block-size 256B:64M --batch-size 2 --warmup-count 5 --copy-count 5 \
  --ip tcp://127.0.0.1:40771
```

融合部署传 `--deployment-mode in_process`。双卡同组传 `--device 0-1`。双组分别传 `--group 0` 和 `--group 1`，每组一张或两张可见卡，对应 `--device 0` 或 `--device 0-1`。独立部署同机模拟两节点及双 Provider 分别设置 `TEST_MF_STANDALONE_NODE_GROUP=0/1`。默认匿名路径取消设置 `MF_HOST_SHM_USE_MEMFD`。各轮使用独立空闲端口。

真实双机 2+2 的 101、104 分别用 `--group 0`、`--group 1`，均用 `--device 0-1`。独立部署传 `--ip tcp://<101地址>:40931 --nic tcp://<本端地址>:40939`，融合部署端口改为 40951、40959。真实双机不设置模拟节点身份。

前一版 101 无卡环境相关 C++ UT 38/38（DEBUG，HCOM 关闭），Python 测试 3/3。覆盖 Provider 卡及设备密钥转发、Proxy 选卡后的 Prepare 和密钥更新、本地 Provider rank 变化后旧映射释放，以及同步 URMA 主机拷贝。未跑全量 UT。

[前次复测及更早记录](https://github.com/nbbb24/tests/blob/0ade725ecbca47b8b7e609735645c9a9ce463aa5/2026-12-24/a5-pr1949-benchmark.md)
