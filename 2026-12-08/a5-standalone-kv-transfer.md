# A5 standalone KV transfer 验证报告

## 结果

指定提交在单台 Ascend950DT 主机上成功运行了两个独立的 standalone provider。两轮同机 proxy 写入各通过 65,536 字节的逐字节校验。两轮 provider A → provider B 临时链路均在目标端 **ARM** 阶段失败，公开接口返回 **-1**，链路句柄为 **0**。因此未完成已建链的 provider → provider 数据拷贝及关闭验证。

第三轮在建链失败后额外从 provider A 发起一次 G2G 作为负对照。拷贝返回 **-2017（SMEM_GVA_NOT_FOUND）**，provider B 的 65,536 字节仍全部为预填值 0xA5。

测试从 2026-12-08 晚间开始，最后一轮于 2026-12-09 00:00:19 结束。报告中的时间均为 UTC+8。源码为 kv_trans 的 87eee5963a773a9fc0245f56d8c6a5208fe1469e。 [GitCode 提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/87eee5963a773a9fc0245f56d8c6a5208fe1469e?ref=kv_trans)

## 环境与执行顺序

| 项目 | 实际环境 |
| --- | --- |
| 主机 | 单台 aarch64，openEuler 24.03 LTS-SP3，glibc 2.38 |
| NPU | 8 张 Ascend950DT，npu-smi info 头部的 npu-smi / Version 均为 25.6.rc3.1 |
| 软件 | CANN 9.2.1，GCC 12.3.1，CMake 3.27.9，Python 3.11.6，pybind11 2.13.6 |
| 构建 | 仓库默认 RELEASE、NPU、Python ON、HCOM OFF、etcd OFF，16 个编译任务 |
| 使用物理卡 | 2、3、4。初查发现卡 0、1 有 vLLM 进程，实验一直避开卡 0、1。每轮启动前复查卡 2、3、4，均显示无运行进程。第三轮结束后再次确认这三张卡无运行进程。 |
| 文件与进程隔离 | 实验检出、SDK、venv、日志和 CANN overlay 写层位于 /home/sxy/a5-kv-transfer-87eee5963。共享内存目录、临时目录及系统日志路径仅在本实验的私有 mount namespace 内重定向。设备数据路径仍使用实体 NPU。 |

执行顺序如下。命令中的安装目录和 CANN overlay 均为实验私有路径。

~~~bash
git switch kv_trans
git rev-parse HEAD
bash script/build_and_pack_run.sh
bash output/memfabric_hybrid-1.5.0_linux_aarch64.run --install \
  --install-path=/home/sxy/a5-kv-transfer-87eee5963/sdk
mfcli kernel install --soc-version A5
mfcli kernel info
# 然后编译探针、复查 npu-smi info、建立私有 veth 拓扑并启动实验。
~~~

- 初始主机缺少 CMake 和完整 Python 开发头文件。PyPI 的 CMake wheel 下载超时后，改用已验证签名的 openEuler CMake、cmake-data、jsoncpp 和 Python 开发 RPM，解包到实验目录。首次进入仓库构建脚本时，私有头文件目录缺少系统提供的 pyconfig-64.h。将该文件从现有系统头文件目录复制到私有目录后，使用同一个 wrapper 重新构建成功。 [openEuler RPM 仓](https://repo.openeuler.org/openEuler-24.03-LTS-SP3/OS/aarch64/Packages/)
- 23:54:37 构建出 memfabric_hybrid-1.5.0_linux_aarch64.run，大小 10,866,106 字节，SHA-256 为 `60b699e43859d49dea6fdc22c902df4e904ce8ef453a492675759c71aab0f6d2`。安装后的 version.info 显示 1.5.0、aarch64、linux，CommitId 与指定 SHA 一致。
- 23:54:39 首次执行 mfcli kernel install。mfcli kernel info 报告 HYBM AICPU `state: installed`，同时确认 Copy Extend 已安装。隔离环境缺少 torch/torch_npu，AccOffload 扩展按安装器逻辑跳过。本用例使用 BM 和 HYBM，调用链未引用 AccOffload。第二、三轮复用了同一 .run，并在各自私有 mount namespace 依次重新安装 .run、运行 mfcli kernel、运行探针。

## 单机模拟两个 standalone provider

| 角色 | Rank | 进程可见的物理卡 | 主机侧控制面地址 | BM DRAM |
| --- | ---: | ---: | --- | --- |
| Provider A | 0 | 2 | 192.0.2.1:18743 | 本地 64 MiB，池 GVA 0x360000000000 |
| Provider B | 1 | 3 | 192.0.2.2:18743 | 本地 64 MiB，池 GVA 0x360004000000 |
| Proxy | 2 | 4 | 第一轮与 B 同 namespace，第二、三轮与 A 同 namespace | 无本地贡献 |

Rank 0 进程承载 TCP store，地址为 `tcp://192.0.2.1:18742`。固定 rank，world size 为 3，开启动态加入。三个进程的数据操作类型均为 `HOST_SHM | DEVICE_URMA`，各自的 `ASCEND_RT_VISIBLE_DEVICES` 只含表中一张卡。日志验证三者面向 CANN 的 user device 0 分别解析为物理卡 2、3、4。URMA 设备端在三张卡上均初始化成功并选择 UBC_CTP。

两个网络命名空间经私有 veth 相连。A、B 从到同一 store 的路由分别得到本地 IP 192.0.2.1、192.0.2.2。BM 将本地 IP 与 meta IP 组成节点身份，provider 池文件名包含节点身份哈希。实际日志记录 A 和 B 分别使用 `memfabric_hybrid_provider_323ef7e91c3d8849` 和 `memfabric_hybrid_provider_6738d0a35caf26cc`。两端各自注册了 64 MiB DRAM，均完成 join 并晋升 ACTIVE。只用设备可见性划分卡时，同节点身份仍会生成相同的 provider 池文件名。相关实现位于 `smem_bm.cpp:311`、`hybm_entity_default.cpp:496` 和 `hybm_conn_based_provider.cpp:76`。这套布局验证了单机能模拟两个 provider；物理跨主机传输尚未测试。

## 用例与实测

探针使用 C API。测试 payload 为 65,536 字节，偏移 i 的取值为 `(17*i + 3*(i>>8) + 59) % 251`。目标池先填 0xA5。验收采用逐字节比较，FNV-1a 64 用于对照日志。

| 轮次 | 基线拷贝 | Provider 临时建链 | 目标数据及退出状态 |
| --- | --- | --- | --- |
| 1，23:54:48–23:56:37 | 三个角色先 join。proxy 位于 B 的 namespace，计划从卡 4 通过 DEVICE_URMA 向 A 执行 L2GH。proxy 的 join 在远端 URMA 通道就绪阶段未完成，未提交 payload。 | 未调用。 | 实验退出 1。驱动程序在等待及清理超期后终止 proxy 和 rank 0，rank 1 正常退出。 |
| 2，23:57:52–23:58:24 | A 和 proxy 先启动，proxy 经同机 HOST_SHM 执行 H2GH，返回 0。A 逐字节一致，FNV-1a 为 `8fd32149804bc567`。随后 proxy 正常离组，再启动 B。 | `create_link(0, 1, 30000, &link)` 返回 -1，link=0，目标端拒绝 ARM。 | B 在建链前为全量 0xA5。按用例依赖停止迁移，三个 rank 正常离组，实验退出 1。 |
| 3，23:59:47–次日 00:00:19 | 重复同机 HOST_SHM 写入，返回 0。A 逐字节一致，校验值相同。 | 相同调用再次返回 -1，link=0。 | 建链失败后单独调用 G2G，返回 -2017。B 前后均是全量 0xA5，FNV-1a 均为 `fc760f1799472325`。三个 rank 退出码均为 0，实验退出 1。 |

第二、三轮把 proxy 放在 A 一侧，先完成一组正常拷贝并保留 A 的进程与源池，然后让 B 加入。在此布局中首笔数据由同机 SHM 路径写入，第一轮所计划的普通 proxy → provider URMA 数据传输仍未验证。

第三轮关键调用顺序如下。探针通过 `smem_bm_ptr_by_mem_type` 获取两个 rank 的 Host GVA，通过 `smem_bm_gva_to_va` 获取本进程池的 CPU VA，用于直接验证内存。

~~~cpp
// proxy rank 2 写入 A，随后由 A 直接读取自己的池校验
smem_copy_params_t baseline{payload, gva_a, 65536, nullptr};
smem_bm_copy(proxy_bm, &baseline, SMEMB_COPY_H2GH, 0);

// B 加入且目标哨兵校验通过后，由 rank 0 所在进程的 store 发起
smem_migration_link_t link = 0;
smem_config_store_create_link(store, 0, 1, 30000, &link);

// 第三轮负对照。此时 create_link 已失败
smem_copy_params_t migrate{gva_a, gva_b, 65536, nullptr};
smem_bm_copy(provider_a_bm, &migrate, SMEMB_COPY_G2G, 0);
// B 再次直接读本地池并逐字节比对。成功建链时才调用 close_link。
~~~

## 失败定位

### 临时链路停在目标 ARM

第三轮两端日志按时间对齐。第二轮同样在 ARM 拒绝。

~~~text
00:00:04.220167  store    rank=1 type=PROMOTE_TO_ACTIVE
00:00:04.223555  rank 1   HandleProviderLink: migration link requires an A5 standalone URMA provider, rank=1 peer=0 id=1
00:00:04.224307  store    RunMigrationCommand: migration command failed, id=1 op=0 rank=1 cancelled=0
                          MF_TEST open rc=-1 rank=0 id=0
~~~

- `smem_tcp_config_store_server.cpp:2188` 的 `AccStoreServer::CreateLink` 已拿到两个活动 provider 的控制连接，先给 B 发 ARM，收到成功答复才会给 A 发 CONNECT。日志中的 op=0 对应 ARM。目标返回失败后，`RunMigrationCommand` 把失败 ACK 映射为 `SM_ERROR`（-1），未返回有效链路句柄。
- `hybm_entity_default.h:155` 将 `localShmUrmaEnabled_` 初始化为 false。`hybm_entity_default.cpp:1912` 的 `InitDataOperator` 遇到有本地 DRAM 的 HOST_SHM + Device 传输 provider，在第 1923 行打印 `provider does not create a data operator.` 并返回，跳过第 1936 行的赋值。两个 provider 的日志都记录了这条初始化分支。
- 同文件第 562 行的 `HandleProviderLink` 同时要求 `localShmUrmaEnabled_` 为 true、`providerServer_` 能转换为 `UrmaProviderControlServer`。本次 provider 已完成 UBC_CTP 设备初始化、控制端点启动、内存注册及 ACTIVE 晋升，但前一条件在该 provider 初始化路径始终为 false。因此目标 rank 在第 568 行拒绝 ARM，返回 `BM_NOT_SUPPORTED`（-100），没有进入 provider 控制服务的 ARM，也没有发起 A → B 的 HCOMM 通道创建。这个失败点位于提交新增的资格检查。
- 修复建链应让资格判断使用 provider 自身的 A5、standalone 角色及 URMA 能力，或者使用在 provider 专属初始化路径中正确赋值的状态。建链修复后仍需验证源池的传输注册、目的 GVA 可解析，以及拷贝调用是否实际接到迁移 transport。当前 commit 创建的 `migrationClient_` 位于 provider 控制服务内，普通 BM 拷贝走实体数据算子，provider 初始化会跳过该算子的创建。这是源码检查项，成功建链后的数据面行为仍待复测。

### 建链失败后的 G2G 负对照

~~~text
00:00:04.225135  rank 0   CheckGlobalCopyRegistrations: Global registration not found: src=0x360000000000 dest=0x360004000000 direction=4
                          MF_TEST migrate rc=-2017 rank=0
                          MF_TEST verify rc=0 rank=1 matches=0 sentinel=1 fnv1a=fc760f1799472325
~~~

`hybm_data_op_entry.cpp:32` 的全局地址登记检查先于实体拷贝，失败由 `smem_bm_entry.cpp:547` 映射成 `SMEM_GVA_NOT_FOUND`。日志打印了源和目的两个地址，未区分哪个登记缺失。B 的本地池在其进程内可读且保留了哨兵。这次负对照覆盖未建立迁移链接时的 API 行为，未触发迁移数据提交。

### 第一轮普通 proxy → provider URMA

23:54:59，卡 2 与卡 4 两端均创建 HCOMM channel/thread，控制握手生成同一 channel session，proxy 导入了 A 的 64 MiB MR 描述。随后 group manager 记录连接处于 CONNECTING，重试 10 次后降到 IDLE。proxy 在探针的就绪等待内未完成 join，本轮在发送第一组数据前结束。日志能够定位到通道就绪阶段，但未记录足以确定 HCOMM 底层失败原因的状态码。此轮尚未调用迁移 API，与第二、三轮有明确错误返回的 ARM 拒绝是两个不同阶段。

## 复查入口

原始测试文件和日志保留在本次实验目录，GitHub 仅收录本报告。

| 证据 | 相对路径 |
| --- | --- |
| 构建、.run 安装、kernel 状态、选卡 | `build-console.log`、`install-exp.log`、`npu-pre.log` |
| 第一轮 proxy URMA | `round1/experiment.log`、`round1/rank0.log`、`round1/rank2.log` |
| 第二轮基线与首次 ARM 拒绝 | `round2/experiment.log`、`round2/rank0.log`、`round2/rank1.log` |
| 第三轮重复与负对照 | `experiment.log`、`rank0.log`、`rank1.log`、`rank2.log` |
| 复现实验 | `build.sh`、`install-exp.sh`、`topology.sh`、`probe.cc`、`probe.py` |

验收时应在 A、B 已独立注册的前提下依次检查普通拷贝及逐字节校验、有效迁移句柄、提交后的 B 端逐字节校验、成功关链。当前仅通过普通拷贝和单机双 provider 部署，迁移用例总体失败。