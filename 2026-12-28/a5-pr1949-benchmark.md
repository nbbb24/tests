# A5 · MemFabric Hybrid PR #1949 拷贝验证

[GitCode PR #1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) · [aab316f5](https://gitcode.com/Ascend/memfabric_hybrid/commit/aab316f5170e139b4aeab9059d64125ffa3abd5b) · 2026-12-28

**融合部署通过。独立部署在本机默认配置下无法建池。** 关闭大页 memfd，使用私有 tmpfs，并让每端的 Provider 看到两张可用卡后，同机和模拟跨机的独立读写都通过了数据校验。单卡入组、本地 URMA 加速和退出清理仍有问题。

**本次只有一台 A5。** 两端使用不同物理卡与独立进程，独立部署还设置不同节点身份。对端数据仍走本机硬件，结果不能作为两台 A5 的网络带宽或跨机可用性证明。此前的 [A2 报告](../2026-12-25/a2-pr1949-benchmark.md) 对应其他提交及 `device_rdma`，不与本次 A5 结果合并。

## 验证结果

| 场景 | 物理卡 | 默认配置 | 关闭 memfd 并用 tmpfs | 64 MiB D2rH / rH2D（GB/s） |
|---|---|---|---|---:|
| 同机融合 | 4、5 | 152/152 | — | 46.274 / 30.478 |
| 双端融合模拟 | 4 和 5，各端 1 张 | 152/152 | — | 46.388 / 36.054 |
| 同机独立 | 4、5 | 建池失败 | 38/38 | 39.561 / 33.419 |
| 双端独立模拟，每端 1 卡 | 4 和 5 | 两端建池失败 | 选卡失败 | — |
| 双端独立模拟，每端 2 卡 | 4、5 和 6、7 | 未重复测试 | 38/38 | 37.984 / 23.937 |
| 融合本地读写 | 4、5 | 38/38 | — | LD2LH 41.818 / LH2LD 41.657 |

完成的五次扫描共 **418 个测点**，其中默认融合 342 个，调整配置的独立部署 76 个。表中只统计完成扫描的数据校验，不能将 418 个测点解读为默认配置全通过。所有完成扫描的进程均返回 0，独立部署的 Provider 依然记录 ERROR。双端表格以组 0 汇总结果为准，组 1 的本端输出未重复计入。

| 测试标签和端口 | 进程布局 | 补充配置 |
|---|---|---|
| `ip2` 39410 | 同机，2 rank | in_process，all |
| `cip` 39418 | 双端，每端 1 rank | in_process，all |
| `local` 39446 | 同机，2 rank | in_process，local |
| `st` 39414、`stfile2` 39442 | 同机，1 Provider、2 Proxy | standalone，all，后者关闭 memfd |
| `cdef` 39434、`cfile` 39438 | 双端，每端 1 Provider、1 Proxy | 两组分别指定节点身份，后者关闭 memfd |
| `cfile4` 39450 | 双端，每端 1 Provider、2 Proxy | 关闭 memfd，指定节点身份，`--log 1`，入组超时参数 35 秒 |

双端独立使用 `--group 0` 和 `--group 1`，并在对应端分别导出 `TEST_MF_STANDALONE_NODE_GROUP=0` 和 `1`。四卡日志确认组 0 为 rank 0–2，组 1 为 rank 3–5，节点身份分别为 127.0.0.1 和 127.0.0.2。两个 Provider 在退出时各有 2 个引用未清零。

## 失败与对照

### 1. 默认独立部署在 Provider 建池时失败

**直接原因是 4 GiB 的大页 memfd 映射无法满足。** 在同机和双端模拟中均复现。机器普通可用内存约 1.37 TiB，`HugePages_Total=0`、`HugePages_Free=0`，64 KiB、2 MiB、32 MiB、1 GiB 四种大页的空闲数也均为 0。默认大页 2 MiB，单个池需要 2048 页。

| 日志 | 机器时间 | 首个失败点 |
|---|---|---|
| `st.log` | 15:41:23 | rank 0，`size=4294967296 hugepage=1 errno=12` |
| `cdef1.log` | 15:45:38 | rank 2，`TryMapMemfd` 同样返回 ENOMEM |
| `cdef0.log` | 15:45:40 | rank 0，`TryMapMemfd` 同样返回 ENOMEM |

[MapProviderShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1366) 默认把 `MF_HOST_SHM_USE_MEMFD` 读作 1。[TryMapMemfd](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/common/hybm_host_shm_util.h#L35) 默认参数 `hugepage=true`，调用 [CreateHugeMemfd](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/common/hybm_host_shm_util.cpp#L113) 设置 `MFD_HUGETLB`。映射失败后，259 行记录 errno，调用方立即返回错误。随后出现的 `ReserveMemorySpace`、`bm.create2` 和 Proxy 的 peer failed 都是连带失败。上游共同基线 [7ced4c66 的 CreateProviderMemfd](https://gitcode.com/Ascend/memfabric_hybrid/blob/7ced4c6688c8d9ca693bf5e69bceca397b80cf81/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L822) 已有大页要求。基线归属来自源码比对，未另跑 master。

**无大页机器的复测方式**为在独立部署各端设置 `MF_HOST_SHM_USE_MEMFD=0`，提供容量足够的私有 tmpfs 作为 `/dev/shm`。本轮在工作目录的独立挂载命名空间内使用 12 GiB 上限，每组只需一个 4 GiB 池。该设置不改变系统大页池。产品侧可在启动前展示大页需求和可用量，并给出支持的配置选项。

### 2. 同机共享内存的文件系统对照

第一次关闭 memfd 时，我将工作目录的普通 ext4 子目录映射到测试环境的 `/dev/shm`。两个 Proxy 在 256 B D2rH 预热失败。15:42:31 的 CANN plog 记录 `sqe_type=9(ubdma)`、`task_id=0`、`retCode=0x20b`、`MEMCPY_DIR_D2H`。上层 `stfile.log` 在 `i=1024` 收到 507001。异步错误上报位置不能视作首个错误任务。

[SmemBmNeedsLocalShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm.cpp#L471) 给 A5 独立模式补充同机 HOST_SHM。[RegisterLocalShmForUrma](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1213) 用 `HOST_MEM_MAP_DEV` 注册 Proxy 的共享映射，[BatchCopyRegisteredAsync](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_data_op_host_shm.cpp#L202) 对该映射异步拷贝并同步。改用私有 tmpfs 后，1 MiB 单批和原始 256 B 预热均通过。这个差异定位到测试环境的共享内存后端。没有证据证明驱动内部的具体失败机制。

### 3. 各端单卡时，模拟跨节点的独立部署无法完成入组

BM 的 `--group` 决定 benchmark 的 rank 布局。两组都用回环时，还要在各端分别设 `TEST_MF_STANDALONE_NODE_GROUP=0` 和 `1`。该提交的 [SmemBm 逻辑](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/smem/csrc/smem_bm/smem_bm.cpp#L460) 用这个测试开关给两端不同的节点身份。双端使用独立的设备视图、私有共享内存和不同的 Provider 控制端口。只模拟进程、身份和对端路径，不能覆盖真实的跨机链路。

- 关闭大页 memfd 后，各端只有一张卡时，15:45:56 起 `cfile0.log` 与 `cfile1.log` 反复报告 `no compatible provider card`，发起 rank 分别为 1、3，物理卡为 4、5。随后 `Prepare` 返回 −101，白名单交换重试。15:47:34 只结束本轮两个等待进程，退出码均为 143，未运行拷贝。
- [SelectProviderCard](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/common/urma_card_selector.cpp#L49) 会先筛选 `CanConnectPeer`，再优先选同物理编号。选中 UBC_CTP 时，本机 [CanConnectPeer](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L814) 要求双向端点匹配。实机 `atlas_850_2.json` 的 PEER2PEER 拓扑没有自环，日志对物理 4、5 各列出 7 个可达对端。同一节点只有一张可见卡时，本地 Proxy 与 Provider 都在这张卡上，没有第二张候选卡。该限制发生在建链阶段。
- 在 `solofile.log` 中去掉第二端，只用物理 4 运行单机 1 MiB、每批一块的对照，rank 0、1 都记录 `localId=4` 和 `peerCount=7`。15:53:23 两侧同时报相同首错，35 秒入组超时后 `handle.join` 失败。故障不依赖第二个节点、块大小扫描或实际传输。
- 改为每组两张卡后，组 0 使用 4、5，组 1 使用 6、7，按组隔离。两端正常完成入组和拷贝，38/38 通过。建议检查同卡本地关系是否应跳过对端 URMA 建链，至少应在缺少可用候选卡时提前返回清晰的拓扑限制。

### 4. 设备引用未配对归还

`trace1.log` 的双卡单批 D2rH 返回 0。15:45:20，rank 0 的 `SmemBmEntry::Uninitialize` 完成。15:45:21，主线程 2648545 执行 `ResetDevice(0)` 后设备 0 还剩 1 个引用，全局剩 2 个。`stfile2.log` 全量扫描在主线程 2671164 上也剩 2 个。

CANN plog 中线程 2648545 成功执行 `aclrtSetDevice` 的顺序为 0、0、1。对应 [GVA 初始化](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/driver/hybm_gva.cpp#L84)、[内存段强制绑定](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_mem_segment.cpp#L406) 和 [URMA 逐卡打开](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L864)。[AscendApiImpl](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/under_api/vendor/ascend/ascend_api_impl.cpp#L232) 在每次实际绑定成功后增加线程和全局引用。[hybm_uninit](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/hybm_entry.cpp#L140) 最后只归还一次初始化设备引用，随后检查计数并清理动态库。该函数返回 void，因而 benchmark 能成功退出并同时记录 ERROR。

建议在卸载动态库前，由持有引用的线程逐卡配对归还 HyBM 获得的引用，并检查每次 reset 的结果。同时增加同一常驻进程内重复建池和销毁的计数断言。本次检查到的是进程退出前的引用残留。

### 5. 同机独立的本地 URMA 加速未生效

**独立查询 DCMI 就能复现索引 3 的错误。** `stfile2.log` 在 15:48:33 记录 `stage=dcmi_eid_list nativeCode=-8005`。两条 Proxy 进程的驱动日志均有 DSMI opcode 0x63f、返回 7。随后在相同 4、5 号卡视图中不加载 MemFabric，直接调用 `libdcmi.so`，`dcmiv2_init` 成功，`dcmiv2_get_urma_device_cnt` 都返回 4。对每个索引调用 `dcmiv2_get_eid_list_by_urma_dev_index`，结果见 `dcmi.log`。

| 物理卡 | 索引 0 | 索引 1 | 索引 2 | 索引 3 |
|---|---:|---:|---:|---|
| 4 | 1 个 EID | 1 个 EID | 8 个 EID | −8005 |
| 5 | 1 个 EID | 1 个 EID | 8 个 EID | −8005 |

本机 `dcmi_interface_api.h` 将 −8005 定义为 `DCMI_ERR_CODE_INNER_ERR`。[GetDevices](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/transport/hybm_urma_eid_query.cpp#L293) 遍历设备，任一索引失败即结束查询。日志里的 `eid_count=32` 是输入缓冲区容量，不能据此认定返回了 32 个 EID。当前证据把失败定位到 DCMI 接口，驱动内部为什么拒绝索引 3 仍需进一步确认。

[TryLocalUrmaBatch](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L945) 只在每批 64 到 65536 块期间尝试本地 URMA，对应本轮的 2 KiB 到 2 MiB。对照结果如下。

| 日志 | 块大小 × 每批数量 | 实测路径 | D2rH / rH2D（GB/s） |
|---|---|---|---:|
| `trace2.log` | 64 MiB × 2 | 批量低于门槛，无 EID 首错 | 38.539 / 32.384 |
| `trace64.log` | 2 MiB × 64 | 两卡均重现 −8005，回退 ACL | 35.154 / 29.182 |

15:54:45 的 `trace64.log` 明确记录 `localCopy=1` 及 `local copy degrades to acl`。[HybmLocalCopyWrapper::Init](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/common/hybm_local_copy_wrapper.cpp#L38) 保留回退路径，[HostComposeDataOp](https://gitcode.com/Ascend/memfabric_hybrid/blob/aab316f5170e139b4aeab9059d64125ffa3abd5b/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L314) 继续调用 HOST_SHM。ptracer 也记录成功的 `TP_HYBM_HOST_SHM_BATCH`。该组结果能证明拷贝正确，不能用于宣称本机 URMA 加速已验证。建议先核查本机 HDK 对 EID 索引 3 的支持，再以无回退日志及实际传输路径为验收条件。

## 复现条件与判断标准

- 2026-12-28，北京时间。单台 openEuler 24.03 LTS-SP4，aarch64，Ascend 950DT，ACL 报告 `Ascend950DT_9572`。驱动 26.3.0.b050、CANN 9.3.0.P253、GCC 12.3.1、Python 3.12.13、pybind11 3.1.0、Torch 2.10.0+cpu、torch_npu 2.10.0.post7、MemFabric Hybrid 1.6.0。
- 宿主机未找到配套的 torch_npu 和 pybind11。将本机已有的 Python、CANN 依赖复制到 `/home/sxy/pr1949-aab316f-1228`。运行时只读加载，使用私有 venv、CANN 配置、OPP vendors、临时目录及日志。隔离环境中 CANN 提示无法在只读目录创建 snapshot，未放开系统写权限。未改系统大页配置或 PR 源码。
- 启动前用 `npu-smi info` 检查健康和进程列表。首次在全设备视图中设置可见卡 3、4，ACL 返回 `soc=None`，未开始拷贝。相同视图下 `npu-smi` 返回 −8020，系统调用跟踪显示打开 `/dev/davinci0` 返回 `EBUSY`。已有容器映射 0–3 号设备。隔离至 4、5 后 ACL 获得正确型号和设备数。双卡进程中逻辑 0、1 对应物理 4、5，TDT 日志分别记录 `physicalDeviceId[4]`、`physicalDeviceId[5]`。四卡双端测试的另一组逻辑 0、1 对应物理 6、7，单卡组使用逻辑 0。设备视图只映射表中各组的物理卡，`ASCEND_RT_VISIBLE_DEVICES` 与逻辑卡号一致。最后的 `after.npu` 确认 4–7 号卡均为 OK 且无运行进程。
- 构建顺序如下。命令在隔离环境内执行，`P` 指向工作目录的 `install`，私有 CANN 目录的基础组件链接到只读 CANN。构建前核对源码 HEAD，安装后核对包内 VERSION 与结果 JSON 的提交号。

```bash
W=/home/sxy/pr1949-aab316f-1228
cd "$W/src"
git switch -c codex/pr1949-a5-validation aab316f5170e139b4aeab9059d64125ffa3abd5b
source /usr/local/Ascend/cann/set_env.sh
export MF_BUILD_JOBS=24
bash script/build_and_pack_run.sh
P="$W/install"
python3 -m venv --system-site-packages "$P/venv"
source "$P/venv/bin/activate"
export PIP_NO_INDEX=1 PIP_NO_DEPS=1
bash output/memfabric_hybrid-1.6.0_linux_aarch64.run --install-path="$P"
source "$P/memfabric_hybrid/set_env.sh"
export ASCEND_HOME_PATH="$P/cann" ASCEND_TOOLKIT_HOME="$P/cann"
export ASCEND_AICPU_PATH="$P/cann" ASCEND_OPP_PATH="$P/cann/opp"
TORCH_DEVICE_BACKEND_AUTOLOAD=0 mfcli kernel install --soc-version A5
TORCH_DEVICE_BACKEND_AUTOLOAD=0 mfcli kernel info
```

AICPU 显示 installed，AccOffload、Copy Extend 均已安装。实验时将私有 vendors 只读映射进原版 OPP，`ASCEND_OPP_PATH` 指回 `/usr/local/Ascend/cann/opp`。每个命令由新进程启动。

```bash
mfcli benchmark --device "$DEV" --direction "$DIR" --block-size 256B:64M \
  --warmup-count 5 --copy-count 5 --deployment-mode "$MODE" \
  --ip "tcp://127.0.0.1:$PORT" "${GROUP_ARGS[@]}" --result "$W/$LABEL.json"
```

`--copy-count` 沿用前轮默认值 5。块大小每次翻倍，每档预热 5 批、计时 5 批，目标每批 128 MiB。单机 `GROUP_ARGS=()`，双端同时执行 `GROUP_ARGS=(--group 0)` 和 `GROUP_ARGS=(--group 1)`。各端的 `MEMFABRIC_PROVIDER_PORT` 取主端口加 2、加 3。所有扫描使用 BM 自动识别的 `device_urma`。融合 `all` 覆盖 8 个对端方向，`local` 单列 2 个。独立 `all` 只支持 D2rH 和 rH2D。

计数单位为场景内唯一的方向与块大小组合。要求参与端全部正常退出，JSON 的版本、方向、19 档块大小、预热和计时次数一致，无重复或缺失，带宽为有限正数。Benchmark 在写入前清除预热数据，写后读回，按预期数据检查错误字节数。未执行到的测点不判为校验失败。

## 已完成扫描的全量带宽

<details>
<summary>同机融合 · 152 个测点（GB/s）</summary>

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.290 | 0.285 | 0.289 | 0.288 | 0.288 | 0.287 | 0.289 | 0.287 |
| 512 B | 0.576 | 0.570 | 0.580 | 0.577 | 0.579 | 0.574 | 0.580 | 0.576 |
| 1 KiB | 1.162 | 1.146 | 1.162 | 1.153 | 1.160 | 1.145 | 1.159 | 1.150 |
| 2 KiB | 2.324 | 2.285 | 2.316 | 2.306 | 2.308 | 2.270 | 2.310 | 2.288 |
| 4 KiB | 4.601 | 4.545 | 4.632 | 4.602 | 4.617 | 4.556 | 4.585 | 4.564 |
| 8 KiB | 9.123 | 9.067 | 9.145 | 9.083 | 9.238 | 9.086 | 9.206 | 9.119 |
| 16 KiB | 18.103 | 17.916 | 18.108 | 18.024 | 18.234 | 17.970 | 18.264 | 18.045 |
| 32 KiB | 35.551 | 35.042 | 21.529 | 21.298 | 35.738 | 25.863 | 35.703 | 25.576 |
| 64 KiB | 44.163 | 39.953 | 22.825 | 22.705 | 44.573 | 27.683 | 40.035 | 27.471 |
| 128 KiB | 46.676 | 42.379 | 23.504 | 23.455 | 47.021 | 28.717 | 42.172 | 28.562 |
| 256 KiB | 46.882 | 43.592 | 23.924 | 23.913 | 48.348 | 29.265 | 43.399 | 29.174 |
| 512 KiB | 48.215 | 44.105 | 24.077 | 23.930 | 48.994 | 29.544 | 44.080 | 29.480 |
| 1 MiB | 49.290 | 44.250 | 24.148 | 24.145 | 49.415 | 29.652 | 44.301 | 29.418 |
| 2 MiB | 50.303 | 44.477 | 24.369 | 24.420 | 50.452 | 30.083 | 45.323 | 30.010 |
| 4 MiB | 50.882 | 45.639 | 24.472 | 22.977 | 51.158 | 30.071 | 45.596 | 30.100 |
| 8 MiB | 51.216 | 46.030 | 24.608 | 24.621 | 51.287 | 30.157 | 45.445 | 30.289 |
| 16 MiB | 51.286 | 45.964 | 24.576 | 24.725 | 51.403 | 30.224 | 45.889 | 30.301 |
| 32 MiB | 51.321 | 45.524 | 24.597 | 24.636 | 51.401 | 30.466 | 46.038 | 30.341 |
| 64 MiB | 51.436 | 46.274 | 24.684 | 24.668 | 51.427 | 30.478 | 46.115 | 30.333 |

`ip2.json` 的 SHA-256 为 `c72210bc10f803ce20af9f2425e52df24c463393acf18b6afdbac776df8e14cf`。

</details>

<details>
<summary>双端融合模拟 · 152 个测点（GB/s）</summary>

| 块大小 | D2rD | D2rH | H2rD | H2rH | rD2D | rH2D | rD2H | rH2H |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 256 B | 0.290 | 0.289 | 0.291 | 0.290 | 0.291 | 0.288 | 0.290 | 0.288 |
| 512 B | 0.582 | 0.579 | 0.582 | 0.579 | 0.581 | 0.576 | 0.580 | 0.578 |
| 1 KiB | 1.160 | 1.158 | 1.164 | 1.158 | 1.157 | 1.153 | 1.160 | 1.153 |
| 2 KiB | 2.294 | 2.289 | 2.299 | 2.289 | 2.310 | 2.311 | 2.321 | 2.310 |
| 4 KiB | 4.571 | 4.561 | 4.600 | 4.566 | 4.639 | 4.614 | 4.634 | 4.604 |
| 8 KiB | 9.155 | 9.077 | 9.109 | 9.051 | 9.228 | 9.140 | 9.206 | 9.125 |
| 16 KiB | 18.232 | 18.219 | 18.124 | 18.115 | 18.190 | 18.041 | 18.253 | 18.060 |
| 32 KiB | 35.512 | 34.860 | 23.996 | 23.871 | 35.561 | 29.790 | 35.730 | 29.345 |
| 64 KiB | 44.085 | 39.959 | 25.680 | 25.668 | 44.517 | 32.302 | 40.369 | 31.963 |
| 128 KiB | 46.909 | 42.442 | 26.607 | 26.685 | 46.913 | 33.640 | 42.617 | 33.372 |
| 256 KiB | 48.248 | 43.637 | 27.131 | 27.080 | 48.209 | 34.390 | 43.849 | 34.111 |
| 512 KiB | 48.828 | 44.217 | 27.340 | 27.455 | 49.050 | 34.762 | 44.438 | 34.641 |
| 1 MiB | 49.275 | 44.423 | 27.476 | 27.593 | 49.440 | 34.930 | 44.778 | 34.822 |
| 2 MiB | 50.185 | 45.356 | 27.819 | 27.900 | 50.532 | 35.328 | 45.553 | 35.321 |
| 4 MiB | 50.928 | 45.841 | 27.986 | 28.036 | 51.023 | 35.721 | 45.808 | 35.687 |
| 8 MiB | 51.193 | 45.898 | 28.092 | 28.141 | 51.358 | 35.928 | 46.188 | 35.636 |
| 16 MiB | 51.196 | 46.172 | 28.111 | 28.171 | 51.532 | 36.014 | 46.269 | 35.856 |
| 32 MiB | 51.411 | 46.212 | 28.103 | 28.187 | 51.599 | 36.037 | 46.376 | 35.962 |
| 64 MiB | 51.556 | 46.388 | 28.073 | 28.229 | 51.673 | 36.054 | 46.395 | 35.888 |

`cip0.json` 的 SHA-256 为 `ef6601efbc2cfe989c6d7253b3483d9abaa2a4287d1d39a0ed58643836845fad`。

</details>

<details>
<summary>同机独立，tmpfs · 38 个测点（GB/s）</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.064 | 0.064 |
| 512 B | 0.131 | 0.131 |
| 1 KiB | 0.238 | 0.263 |
| 2 KiB | 0.520 | 0.524 |
| 4 KiB | 1.055 | 1.050 |
| 8 KiB | 2.100 | 1.906 |
| 16 KiB | 4.186 | 3.931 |
| 32 KiB | 7.936 | 7.471 |
| 64 KiB | 14.808 | 14.456 |
| 128 KiB | 23.483 | 19.933 |
| 256 KiB | 28.632 | 24.729 |
| 512 KiB | 33.426 | 28.142 |
| 1 MiB | 36.698 | 30.352 |
| 2 MiB | 37.974 | 31.787 |
| 4 MiB | 38.562 | 32.196 |
| 8 MiB | 38.295 | 32.726 |
| 16 MiB | 38.675 | 32.888 |
| 32 MiB | 39.481 | 33.232 |
| 64 MiB | 39.561 | 33.419 |

`stfile2.json` 的 SHA-256 为 `e608a471c4314efef0ee6e03386dc1d2e252a13b2c363d92b80038ffef681ded`。

</details>

<details>
<summary>双端独立模拟，每端双卡，tmpfs · 38 个测点（GB/s）</summary>

| 块大小 | D2rH | rH2D |
|---|---:|---:|
| 256 B | 0.287 | 0.286 |
| 512 B | 0.571 | 0.570 |
| 1 KiB | 1.143 | 1.138 |
| 2 KiB | 2.293 | 2.278 |
| 4 KiB | 4.570 | 4.553 |
| 8 KiB | 9.093 | 9.053 |
| 16 KiB | 18.030 | 17.845 |
| 32 KiB | 31.651 | 20.936 |
| 64 KiB | 34.152 | 22.126 |
| 128 KiB | 35.785 | 22.831 |
| 256 KiB | 36.192 | 23.214 |
| 512 KiB | 36.643 | 23.370 |
| 1 MiB | 36.731 | 23.453 |
| 2 MiB | 37.452 | 23.682 |
| 4 MiB | 37.744 | 23.849 |
| 8 MiB | 37.644 | 23.882 |
| 16 MiB | 37.937 | 23.922 |
| 32 MiB | 37.694 | 23.905 |
| 64 MiB | 37.984 | 23.937 |

`cfile40.json` 的 SHA-256 为 `7e6a5af5a97dc863a2bae491a8b3613b5c8e48f4cba0fe3b7c8b4ec4e4a30501`。

</details>

<details>
<summary>融合本地读写 · 38 个测点（GB/s）</summary>

| 块大小 | LD2LH | LH2LD |
|---|---:|---:|
| 256 B | 0.054 | 0.069 |
| 512 B | 0.119 | 0.169 |
| 1 KiB | 0.185 | 0.339 |
| 2 KiB | 0.375 | 0.683 |
| 4 KiB | 0.796 | 1.377 |
| 8 KiB | 1.510 | 2.337 |
| 16 KiB | 3.043 | 4.150 |
| 32 KiB | 6.103 | 8.120 |
| 64 KiB | 12.123 | 14.460 |
| 128 KiB | 21.966 | 24.297 |
| 256 KiB | 29.478 | 31.760 |
| 512 KiB | 34.066 | 35.691 |
| 1 MiB | 37.719 | 38.121 |
| 2 MiB | 39.649 | 39.682 |
| 4 MiB | 40.765 | 40.237 |
| 8 MiB | 40.781 | 41.109 |
| 16 MiB | 41.071 | 40.881 |
| 32 MiB | 41.766 | 41.317 |
| 64 MiB | 41.818 | 41.657 |

`local.json` 的 SHA-256 为 `b0691bae87905ceafb438b8c3888c0b2fb33103910c055382780a7c02e1d144b`。

</details>
