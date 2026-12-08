# A5 standalone KV transfer 双向临时链路测试报告

## 2026-12-09 最新复测｜OCI 容器内一次 batch 写 B 和 C

**通过。** 在一台 Ascend 950DT 实机上模拟三个 A5 standalone 节点，共 3 个 provider 和 4 个 proxy，分布为 A/B/C 各 2/1/1 个 proxy。启用 `TEST_MF_TRANSPORT_FULL_MESH=1`。从 GitCode 拉取并快进到 `kv_trans` 的 `893f4645c4bb9c3580f504aa672be6ce74cc0dea`。构建时核对了本地 HEAD、远端跟踪引用及 GitCode 实时引用。测试前后再次核对 GitCode 实时引用，提交一致。SDK `version.info` 与运行时日志均报告这个提交。 [GitCode 提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/893f4645c4bb9c3580f504aa672be6ce74cc0dea?ref=kv_trans)

### 容器环境

- 宿主 Docker 数据目录为 `/home/docker`。这次用 `runc` 启动 OCI 容器，将状态目录、SDK、CANN 可写覆盖层和测试日志都放在 `/home/sxy`。CANN 9.2.1 在容器内以 `/opt/cann` 加载。构建容器无 NPU 映射。
- 构建容器中按以下顺序部署：切换 `kv_trans` 并快进 → `bash script/build_and_pack_run.sh` → 用 `bash output/memfabric_hybrid-1.5.0_linux_aarch64.run --install --install-path=/work/sdk` 安装 → `mfcli kernel install --soc-version A5` → `mfcli kernel info` 确认 HYBM AICPU 为 `state: installed` → 启动测试。安装包 SHA-256 为 `065f5845f6204eed4dd6f3e6adf9d0035d06307343f0a32f01859b888f98ee02`。
- 每个 rank 在单独的 OCI 容器内运行，容器的 capabilities 集为空。设备 cgroup 允许该 rank 独占使用的一个测试卡和所需驱动节点。三组 rank 加入各自的网络 namespace，连接同一个 TCP Store。运行前及各 rank 启动前用 `npu-smi info` 核对选中卡为空闲。

| 逻辑节点 | Provider rank / 物理卡 | Proxy rank / 物理卡 |
|---|---|---|
| A | 0 / 2 | 3 / 3，4 / 4 |
| B | 1 / 5 | 5 / 6 |
| C | 2 / 7 | 6 / 1 |

### 实测步骤与结果

| 阶段 | 操作和观测 |
|---|---|
| 正常业务 | 两个 A proxy 互相发送 64 KiB，经 A provider 写入和读回。两个方向的 provider 检查和接收 proxy 逐字节检查均通过。 |
| 临时建链 | A → B 和 A → C 各调用一次 `smem_config_store_create_link`，均返回 0，得到不同句柄 1 和 4。目标缓冲区提前确认仍为哨兵值。 |
| 一次 batch 写两个目的地 | 在 A provider 只调用一次 `smem_bm_copy_batch(..., SMEMB_COPY_G2G, 0)`。两项源地址均为 `0x360000000000`，B 和 C 的目标地址分别为 `0x3600040c0000`、`0x3600080c0000`，每项 64 KiB。调用返回 0。B、C 的 provider 直接逐字节检查，两个本地 proxy 再分别读回并逐字节检查，四次均通过。SHA-256 均为 `92b41e1b0bbadd3802c48ca63c91ff2d75d56ce77c6632fa353c3818bb331b4d`。 |
| 单目标对照 | 分别向 B 和 C 另做单目标双项 batch，两条链路均返回 0，四块目标区域逐字节校验通过。 |
| 单边关闭 | 关闭句柄 1 后，A → B 返回 `-2014`，目标保留哨兵值。A → C 继续通过句柄 4 拷贝，C provider 和本地 proxy 校验通过。 |
| 全部关闭 | 关闭句柄 4 后，A → B、A → C 都返回 `-2014`，两个新目标区域均保留哨兵值。 |
| 退场 | 七个 rank 都返回 0。01:34:56（UTC+8）输出 `PASS`。测试后 `npu-smi info` 显示八张卡均无运行进程，`runc list` 为空。 |

### 容器启动与一键运行

在同一台 A5 主机上执行。启动器将现有构建依赖挂载到构建容器，Python 脚本按六阶段输出，并在卡不足时中止。

```bash
BASE=/home/sxy/a5-kv-transfer-87eee5963
RUN="$BASE/a5-oci-893f4645"

# 启动构建容器，拉取最新版并配置 CANN、SDK 和 AICPU。
bash "$RUN/launch_a5_kv_container.sh" "$RUN/runtime" "$BASE" "$RUN/a5_kv_three_nodes.py" setup

# 一键验证已安装的最新版本。若远端已经变化，则提示先运行 setup。
bash "$RUN/launch_a5_kv_container.sh" "$RUN/runtime" "$BASE" "$RUN/a5_kv_three_nodes.py" test-only

# 合并以上两步，从拉取最新代码开始运行。
bash "$RUN/launch_a5_kv_container.sh" "$RUN/runtime" "$BASE" "$RUN/a5_kv_three_nodes.py" test
```

### 初次失败的根因与日志

1. 构建容器的 GCC 链接器通过 `/etc/alternatives` 解析。初次容器缺少该目录的映射，补加只读映射后构建成功。
2. 首次初始化时 `strace` 发现 `openat("/dev/davinci_manager", O_RDWR)` 返回 `EPERM`，导致 DCMI 枚举失败、`rtSetDevice` 返回 `507899`。仅挂载设备节点不足以授予访问，显式添加每 rank 的设备 cgroup 白名单后，设备节点访问与枚举恢复。
3. 第二次初始化时驱动枚举出一张卡。CANN 日志明确显示 `ASCEND_RT_VISIBLE_DEVICES:[2]` 超出容器内逻辑编号范围 `[0,1)`，导致 `rtSetDevice` 返回 `107001`。按容器逻辑编号设置为 `0` 后，七个 rank 完成初始化及后续数据验证。

运行根目录为 `/home/sxy/a5-kv-transfer-87eee5963/a5-oci-893f4645/runtime`。构建控制台位于 `container-setup.log`，测试控制台位于 `container-test.log`。通过那轮的逐 rank 日志和选卡快照位于 `work/a5-kv-three-14mig5zx/`。设备访问和逻辑编号两次失败的日志分别位于 `work/a5-kv-three-2uoilupj/` 与 `work/a5-kv-three-uvzyj6d9/`。本次启动器 SHA-256 为 `ed7b46007e22e8a3ea982c096311d1d173cc11bb43baa98e99dc65fbcf398afa`，Python 脚本 SHA-256 为 `59e904fcbf0c783c93ce78b113274c92b2fab84d2f3e428ca9384121d82bef45`。

## 前一轮宿主机补测 一次 G2G batch 写两个目标 Provider

测试前重新执行 `git fetch`，核对 `HEAD`、`origin/kv_trans` 与 GitCode 实时远端引用均为 `b651e527f2226bd193df54d7b14f6e1bc5acdb3a`。2026-12-09（UTC+8）00:26:34 完成重新构建，00:27:04 安装 .run，00:27:06 运行 `mfcli kernel install --soc-version A5`，00:27:12 启动更新的 Python 探针。本轮安装包 SHA-256 为 `d0a6b7f210e601ef48936e50e323cf9021c849cb104246303087b4a5dd29d6e9`。 [GitCode 提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/b651e527f2226bd193df54d7b14f6e1bc5acdb3a?ref=kv_trans)

沿用三个模拟节点、三个 provider、四个 proxy，脚本设置 `TEST_MF_TRANSPORT_FULL_MESH=1`。A 的两个 proxy 完成双向正常拷贝后，A → B 建链返回 ID 1，A → C 返回 ID 4。两条链路都有效时，rank 0 只调用一次 `smem_bm_copy_batch(bm_a, &params, SMEMB_COPY_G2G, 0)`。对照用例之后再按目标各调用一次，使用不同的目的槽。

| 单次调用的条目 | 源 GVA | 目标 GVA | 长度 |
| --- | --- | --- | ---: |
| A → B（rank 1，slot 12） | `0x360000000000` | `0x3600040c0000` | 65,536 B |
| A → C（rank 2，slot 12） | `0x360000000000` | `0x3600080c0000` | 65,536 B |

两个目的槽提交前均为全量 `0xA5`。该调用返回 **0**。B、C 的 provider 和本地 proxy 各自读取目标区，四次逐字节校验均通过，SHA-256 均为 `92b41e1b0bbadd3802c48ca63c91ff2d75d56ce77c6632fa353c3818bb331b4d`。校验先于后续的按目标分开拷贝。阶段 `[4/6]` 打印 `mixed_batch` 的目标 rank、链路 ID、源和目标 GVA。

关掉 A → B 后，写 B 返回 -2014，A → C 沿用 ID 4 仍能写入。关闭第二条链路后，重试两个目标均返回 -2014，目标区保持全量 0xA5。00:28:34 脚本以 0 退出，七个 rank 均正常退出，设备占用复查为空。结束时远端分支头的 SHA 与开跑时相同。

更新后的同名脚本位于 `/home/sxy/a5-kv-transfer-87eee5963/full-mesh-b651e527-mixed/a5_kv_three_nodes.py`，运行方式见下节。控制台输出在该目录的 `install-exp.log`，各 rank 日志和选卡快照位于 `a5-kv-three-jl8fc4y5/`。脚本 SHA-256 为 `d6e2bd85bdbefee098a663c358c82c491a54561f75ece70ba3bc30d4d2e57a25`。

## 前一轮复测 单文件 Python 入口

2026-12-09 在原 Ascend950DT 主机重新拉取远端 `kv_trans`，核对完整提交 `b651e527f2226bd193df54d7b14f6e1bc5acdb3a`。先切分支和快进，再按 `bash script/build_and_pack_run.sh`、安装生成的 .run、`mfcli kernel install --soc-version A5` 的顺序部署。AICPU 算子状态为 `installed`。构建于 00:08:56 完成，.run 于 00:11:28 安装，kernel 于 00:11:30 安装，00:11:36 启动 Python 入口。本轮 .run 的 SHA-256 为 `d667b4d1561d6336d841f5e93d99c2c90d7a81967bd55ae9e2e463250af2a179`。 [GitCode 提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/b651e527f2226bd193df54d7b14f6e1bc5acdb3a?ref=kv_trans)

| 脚本阶段 | 实测 |
| --- | --- |
| 1. 启动七进程 | A、B、C 共三个 provider 和四个 proxy，A 有两个，B、C 各一个。rank 0–6 的物理卡为 2、5、7、3、4、6、1。七个 rank 均完成 join。 |
| 2. A 的两个 proxy 双向读写 | 两次 64 KiB 拷贝和读回均返回 0，provider 与接收 proxy 的逐字节检查一致。 |
| 3. 建立两条 A 的出向链路 | A → B 返回 0 和 ID 1，A → C 返回 0 和 ID 4。 |
| 4. 两条链路都有效时写入 | 每个目标各提交一批 2 × 64 KiB。两个调用返回 0，B、C 的 provider 与本地 proxy 均逐字节校验通过。 |
| 5. 关闭 A → B | 关链返回 0。再写 B 返回 -2014，目标仍全为 `0xA5`。A → C 沿用 ID 4 继续写入并验证通过。 |
| 6. 关闭 A → C | 关链返回 0。再写 B 和 C 均返回 -2014，对应目标区仍全为 `0xA5`。 |

00:12:58 脚本打印 `PASS` 并退出 0，七个 rank 的退出码均为 0。试验后 `npu-smi info` 确认七张测试卡均无运行进程。

已部署 CANN、MemFabric SDK 和 AICPU 算子的 Linux A5 环境可以直接运行下面的命令。脚本只依赖 Python 标准库、SDK C API、`npu-smi` 和 Linux namespace 工具。它自动选七张空闲卡并在每个 rank 启动前复核，同时设置 `TEST_MF_TRANSPORT_FULL_MESH=1`。可通过 `--cards` 指定按 rank 排列的物理卡号。运行用户需要私有挂载和网络命名空间的权限。

~~~bash
python3 a5_kv_three_nodes.py --sdk "$MEMFABRIC_HYBRID_HOME_PATH" --work-dir /home/sxy
~~~

脚本已放在实验机 `/home/sxy/a5-kv-transfer-87eee5963/full-mesh-b651e527-python/a5_kv_three_nodes.py`。本次控制台输出为同目录的 `install-exp.log`，各 rank 日志与选卡快照位于 `a5-kv-three-wzw_a_0j/`。脚本 SHA-256 为 `304f1dc6f993435a429fcbcb1bb25fc0ea892a7a60d56e88cce5ab3ca8e9124c`。

## 前一轮三节点补测 单个 Provider 同时连接两个目标

2026-12-08（UTC+8），从远端 `kv_trans` 重新拉取并核对完整提交 `7c6df11292b75c1d184f96bdd5cb169f24be1ae2`，然后按构建、安装 .run、执行 `mfcli kernel` 的顺序部署。复测启用 `TEST_MF_TRANSPORT_FULL_MESH=1`。一台 Ascend950DT 主机用三个私有网络命名空间模拟三个节点，共有 3 个 provider、4 个 proxy。 [GitCode 提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/7c6df11292b75c1d184f96bdd5cb169f24be1ae2?ref=kv_trans)

| 节点 | 控制面 IP | Provider rank／物理卡 | Proxy rank／物理卡 |
| --- | --- | --- | --- |
| A | 192.0.2.1 | 0／2 | 3／3、4／4 |
| B | 192.0.2.2 | 1／5 | 5／6 |
| C | 192.0.2.3 | 2／7 | 6／1 |

三个节点共用 A 上的 TCP store，地址为 `tcp://192.0.2.1:18742`。每个 provider 贡献 64 MiB DRAM，配置为 `HOST_SHM | DEVICE_URMA`。每个进程可见一张卡，启动前逐 rank 用 `npu-smi info` 确认空闲。三端独立的 DRAM GVA 依次为 `0x360000000000`、`0x360004000000`、`0x360008000000`。

| 阶段 | 实测 |
| --- | --- |
| A 的两个 proxy 正常业务拷贝 | rank 3 从 Host 写 A 池 slot 0，rank 4 读回。rank 4 写 slot 1，rank 3 读回。两方向每次 64 KiB，写和读均返回 0。A 的 provider 与接收 proxy 逐字节一致。 |
| A 分别建链到 B、C | `create_link(0, 1)` 返回 0、ID 1。`create_link(0, 2)` 返回 0、ID 4。两条链路均保持打开时才开始迁移。 |
| A 经两条链路拷贝 | 按目标分别提交两批，每批 2 × 64 KiB，拷贝源为 A 池 slot 0、1，写入目标池 slot 8、9。A → B 和 A → C 的 batch 均返回 0，B、C 的 provider 和本地 proxy 分别读回并逐字节验证通过。 |
| 只关 A → B | 关闭 ID 1 返回 0。A 再写 B 的 slot 10 返回 `SMEM_NOT_CONNECTED`（-2014），B 校验整段保持 0xA5。A 保持使用原 ID 4 写 C 的 slot 10，返回 0，C 的 provider 和 proxy 校验均通过。 |
| 再关 A → C | 关闭 ID 4 返回 0。A 再分别写 B、C 的 slot 11，两个调用均返回 -2014；两端均仍为全量 0xA5。 |

两组业务数据的 FNV-1a 64 为 `8fd32149804bc567` 和 `20f06d77cd5b0521`。拷贝前先确认 B、C 的验证槽为 0xA5，其校验值为 `fc760f1799472325`。该用例验证同一源 provider 持有两条不同目标的临时链路，以及按句柄关闭的隔离性。两批拷贝按顺序调用。

23:27:55 启动，23:29:14 结束。HYBM AICPU 状态为 `installed`。探针及七个 rank 的退出码均为 0，结束后复查七张测试卡均无运行进程。
日志和探针位于 `/home/sxy/a5-kv-transfer-87eee5963/full-mesh-7c6df112-three`。`experiment.log` 的 SHA-256 为 `aed3f91b68ac31f1c0284b2b88d9c9289c946dea134fc9d1b0e8878a8a784142`。本轮 .run 的 SHA-256 为 `e4cdffcd20a77f3ab81298cbe701f6b30c90351ec31d0c1b9d97ffe84e3b0e6a`。

## 双向补测 B → A 关闭后重新建链

2026-12-08 23:12:50（UTC+8）在远端 `kv_trans` 新提交 `7c6df11292b75c1d184f96bdd5cb169f24be1ae2` 上启动。此提交调整了 URMA 上下文恢复。先拉取并核对提交，再执行构建、安装 .run 和 `mfcli kernel`，HYBM AICPU 确认为 `installed`。仍使用 `TEST_MF_TRANSPORT_FULL_MESH=1`、两个逻辑节点、两个 provider 和四个 proxy。六个 rank 的最终物理卡映射为 2、5、3、4、6、7。前两次安装后的空闲复查发现目标卡上有其他进程，实验未启动。正式运行按当时的空闲快照选卡，逐 rank 再次查验。 [GitCode 提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/7c6df11292b75c1d184f96bdd5cb169f24be1ae2?ref=kv_trans)

本轮同节点、跨模拟节点的 proxy 基线均为 4/4 通过。Provider A（rank 0，卡 2）和 B（rank 1，卡 5）并发建立 A → B（ID 8）和 B → A（ID 6），双方向各完成 32,761 项 G2G 写入，两个目的区逐字节检查均为 0 个不匹配。A → B 后续重建为 ID 14。接着保持 ID 14 打开，单独验证反向链路。

| 操作 | 返回值与数据校验 |
| --- | --- |
| 停用旧 B → A 句柄 ID 6，由 B 写 A | 关链返回 0。B 的 G2G 返回 `SMEM_NOT_CONNECTED`（-2014），A 的目标区全部保持预填的 0xA5。 |
| 调用 `smem_config_store_create_link(store, 1, 0, 30000, &link)` | 返回 0，得到新的反向句柄 ID 19。 |
| 由 B 使用新数据发起 G2G 批量写入 A | 32,761 项，搬运 10,483,328 B，API 返回 0。A 校验整个 16,773,632 B 目的区，含每个槽中应保持原样的尾部，结果为 0 个不匹配字节。 |
| 关闭反向 ID 19，再由 B 写 A | 关链返回 0，B 再写返回 -2014，A 的目标区仍全部为 0xA5。 |
| 继续使用 A → B 的 ID 14 | A 写 B 返回 0，B 逐字节校验一致。ID 14 最后关闭成功。 |

本轮新建反向 ID 19 后使用 seed 131，旧反向使用 seed 103。重建前后校验的字节模式不同。两次反向关链后的负对照都先复位目的区，再验证整区哨兵。

23:14:27 结束。整轮退出码及六个 rank 的进程退出码均为 0。最终 `npu-smi info` 确认六张测试卡无运行进程。
构建产物 `memfabric_hybrid-1.5.0_linux_aarch64.run` 的 SHA-256 为 `fbba4f3f8b96790ce115d0d69e7f60abd205a0c1f8ba517f0129cba46051c626`。日志位于 `/home/sxy/a5-kv-transfer-87eee5963/full-mesh-7c6df112-reverse`。`experiment.log` 的 SHA-256 为 `b39bf2f842d64cef063ab892f9f545814a7553569194c21001dbd37db07a4998`。

## 上轮结果（60900c34）

在同一台 Ascend950DT 主机上，用两个私有网络命名空间模拟节点 A、B。每个节点运行 **1 个 provider 和 2 个 proxy**，六个 rank 全程设置 `TEST_MF_TRANSPORT_FULL_MESH=1`。在指定提交 `60900c34cc8b532b244fda296858b86b58fe4088` 上依次执行了以下三步。 [GitCode 提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/60900c34cc8b532b244fda296858b86b58fe4088?ref=kv_trans)

| 阶段 | 结果 |
| --- | --- |
| 本节点两个 proxy 经本地 provider 池交换数据 | **4/4 通过**。两节点各测两个方向，写入返回 0，provider 本地读和接收 proxy 读逐字节一致。 |
| proxy 跨模拟节点写入对侧 provider | **4/4 通过**。A → B、B → A 各两组，四条 proxy → 异节点 provider 的 UBC_CTP 会话均建链成功。四次设备侧写入返回 0，目标 provider 与接收 proxy 均逐字节校验通过。 |
| Provider A → B 临时建链、搬运、关链 | **通过**。单次 64 KiB 和一批 3 × 64 KiB 均返回 0，目标逐字节一致。关链后再写按预期返回 -2014，目标保持 `0xA5`。 |
| Provider 双向并发、方向隔离与重建 | **通过**。A → B 和 B → A 并发建链，各发起 32,761 项批量写，两个目的区均为 0 个不匹配字节。关闭单侧后另一侧继续通过，A → B 重建后可恢复写入。 |

## 环境与部署顺序

执行时间为 2026-12-08 晚间，以下时间均为 UTC+8。

- 单台 aarch64 主机，openEuler 24.03 LTS-SP3，glibc 2.38，Ascend950DT，`npu-smi info` 头部版本 26.3.0.b070，CANN 9.2.1。构建使用 GCC 12.3.1、CMake 3.27.9、Python 3.11.6、pybind11 2.13.6，wrapper 默认 RELEASE、NPU、Python ON。
- 切换 `kv_trans` 后验证完整 SHA，再以隔离的构建依赖运行仓库 wrapper。22:52:56 构建成功，包名 `memfabric_hybrid-1.5.0_linux_aarch64.run`，大小 10,876,346 字节，SHA-256 为 `ccc06a1d05f5f36f0d252c996e030ec5f01cfdfa3998d72778dc7dc0c12ed33a`。
- 22:53:44 用本次 .run 安装到实验目录，已安装的 `version.info` 再次核对完整提交号。22:53:46 运行 `mfcli kernel install --soc-version A5`，其后的 `mfcli kernel info` 确认 HYBM AICPU 状态为 `installed`，Copy Extend 已安装。AccOffload 扩展因私有 venv 没有 torch/torch_npu 被安装器跳过。本探针调用 BM C API。
- 私有 SDK、CANN overlay 写层、探针和日志均在 `/home/sxy/a5-kv-transfer-87eee5963` 下。临时目录、共享内存和系统日志路径通过私有 mount namespace 重定向。原提交的源码文件在实验后仍无已跟踪修改。
- 六张卡先一起通过 `npu-smi info` 检查。启动每个 rank 之前都重新运行 `npu-smi info`，只在该卡报无运行进程时启动。使用物理卡 2–7，未对卡 0、1 运行测试进程。22:53:54 启动实验，22:55:27 结束。探针总退出码和六个 rank 的退出码均为 0。退出后重新确认卡 2–7 均无运行进程。实验期间卡 0 有其他 Python 进程，测试设备仍为卡 2–7。

~~~bash
git switch kv_trans
git rev-parse HEAD
export TEST_MF_TRANSPORT_FULL_MESH=1
bash script/build_and_pack_run.sh
bash output/memfabric_hybrid-1.5.0_linux_aarch64.run --install \
  --install-path=/home/sxy/a5-kv-transfer-87eee5963/sdk
mfcli kernel install --soc-version A5
mfcli kernel info
# 然后编译探针、复查目标卡并启动隔离拓扑。
~~~

## 六进程拓扑

| 模拟节点 | 控制面 IP | 角色 | Rank | 物理卡 | 本地 BM DRAM |
| --- | --- | --- | ---: | ---: | ---: |
| A | 192.0.2.1 | Provider A、TCP store 所在进程 | 0 | 2 | 64 MiB |
| A | 192.0.2.1 | Proxy A0 | 2 | 3 | 0 |
| A | 192.0.2.1 | Proxy A1 | 3 | 4 | 0 |
| B | 192.0.2.2 | Provider B | 1 | 5 | 64 MiB |
| B | 192.0.2.2 | Proxy B0 | 4 | 6 | 0 |
| B | 192.0.2.2 | Proxy B1 | 5 | 7 | 0 |

两个命名空间通过私有 veth 互通。使用 `tcp://192.0.2.1:18742`、固定 rank、world size 6、动态加入。provider 控制面在各自地址的 18743 端口监听。每个进程的 `ASCEND_RT_VISIBLE_DEVICES` 只含表中自己的卡，进程内 logic device 为 0。所有 rank 的 BM 类型为 `HOST_SHM | DEVICE_URMA`，不贡献 HBM。启动日志逐个确认六个进程收到 `full_mesh=1`、识别为 UBC_CTP、OpenDevice 成功并完成 join。节点 A 和 B 分别建立并注册各自的 DRAM 池，GVA 分别为 `0x360000000000` 和 `0x360004000000`。

`device_urma_transport_manager.cpp:743` 在默认 BM 场景的 UBC_CTP 路径读取该开关；开启后走 `BuildLocalEndpointsDescLocked`，调用 `GetPeer2PeerEids` 生成端点。普通跨节点传输的四组成功结果是在这套配置下测得。跨节点指两个模拟节点，物理设备仍在同一台主机。

## 数据校验

每组传 65,536 字节，使用不同 slot 和 seed。偏移 i 的字节为 `(17*i + 3*(i>>8) + seed) % 251`。provider 以本地 CPU 地址独立检查全部字节，接收 proxy 再调用 `SMEMB_COPY_GH2H` 读取同一 slot，逐字节检查结果。FNV-1a 64 用于对应日志。

同节点用 `SMEMB_COPY_H2GH`，发送 proxy 从本地 Host 缓冲区写自己的 provider 池，再由该节点另一 proxy 读回。跨节点从发送 proxy 的 HBM 写对端 provider 的 DRAM，源 HBM 由 `aclrtMalloc` 分配，先填入 payload，再由 `smem_bm_register_user_mem` 注册，调用 `SMEMB_COPY_L2GH`，然后注销并释放。远端节点的 proxy 通过本地共享池读回。四组跨节点写入中，分配、填充、注册、拷贝、注销、释放均返回 0。

| 阶段 | 写入 rank → 池 rank → 读回 rank | Slot | Seed | 两次读回的 FNV-1a 64 |
| --- | --- | ---: | ---: | --- |
| 同节点 A | 2 → 0 → 3 | 0 | 59 | `8fd32149804bc567` |
| 同节点 A | 3 → 0 → 2 | 1 | 63 | `20f06d77cd5b0521` |
| 同节点 B | 4 → 1 → 5 | 0 | 67 | `92045440b26844a1` |
| 同节点 B | 5 → 1 → 4 | 1 | 71 | `14fe1c4b738afda5` |
| A → B | 2 → 1 → 4 | 2 | 79 | `5b7101502168a1be` |
| A → B | 3 → 1 → 5 | 3 | 83 | `8f3b74a748647243` |
| B → A | 4 → 0 → 2 | 2 | 89 | `53a07cc9a4aed219` |
| B → A | 5 → 0 → 3 | 3 | 97 | `3963414ca0f657ec` |

22:54:38.597–22:54:40.996，provider 和 proxy 两端分别记录了 rank 2 → 1、3 → 1、4 → 0、5 → 0 的 `URMA ... link established`。接下来的探针输出以 `phase=same_node failed=0`、`phase=cross_node failed=0`、`phase=provider_migration` 明确标记三阶段顺序。

## Provider 临时链路与 G2G

八组 proxy 拷贝通过后，六个 rank 保持在线。Provider B 先检查 slot 8–12 的每个字节均为 0xA5，FNV-1a 64 为 `fc760f1799472325`。Rank 0 调用 `smem_config_store_create_link(store, 0, 1, 30000, &link)`，获得临时链路 ID 1。

22:54:41.475866，目标 B 的 `UrmaProviderControlServer::HandleClient` 记录 `providerRank=1 proxyRank=0 selectedPhy=5`。22:54:41.476099，源 A 的 `UrmaProxyTransportManager::ConnectRank` 记录同一对端。日志的 `proxyRank=0` 字段描述主动连接的一端，角色与初始化日志确认 rank 0 是 provider A。随后调用方得到建链返回 0。

| 调用 | A 的源 slot → B 的目标 slot | 返回值 | B 逐字节校验及 FNV-1a 64 |
| --- | --- | ---: | --- |
| `smem_bm_copy`，G2G，flags=0 | 0 → 8 | 0 | 64 KiB 一致，`8fd32149804bc567` |
| `smem_bm_copy_batch`，G2G，flags=0 | 0 → 10 | 0 | 64 KiB 一致，`8fd32149804bc567` |
| 同一次 batch 的第二项 | 1 → 11 | 0 | 64 KiB 一致，`20f06d77cd5b0521` |
| 同一次 batch 的第三项 | 2 → 12 | 0 | 64 KiB 一致，`53a07cc9a4aed219` |
| `smem_config_store_close_link(store, 1, 30000)` | 关闭链路 1 | 0 | 关链后另选预填的 slot 9 检查 |
| 关链后再次 `smem_bm_copy`，G2G，flags=0 | 0 → 9 | -2014 | 全量 0xA5，`fc760f1799472325` |

batch 一次调用提交三条，共 192 KiB。表中三行共享同一个 API 返回值，数据由 B 分别读取校验。源地址均使用 rank 0 DRAM 池的 slot GVA，目的地址使用 rank 1 DRAM 池的 slot GVA。整个迁移方向为 A → B，普通跨节点 proxy 拷贝覆盖两个方向。

~~~text
MF_TEST open rc=0 rank=0 id=1
MF_TEST migrate rc=0 rank=0
MF_TEST migrate_batch rc=0 rank=0
MF_TEST close rc=0 rank=0 id=1
MF_TEST migrate_after_close rc=-2014 rank=0
MF_TEST verify rc=0 rank=1 pool=1 slot=9 matches=0 sentinel=1
MF_TEST complete PASS
~~~

### 与上轮故障的对应关系

- 上轮 `87eee5963` 的 `MemEntityDefault::HandleProviderLink` 依赖 provider 初始化路径会跳过的 `localShmUrmaEnabled_`。`a99428c9` 移除了该条件。本轮两端建立临时链路且返回有效句柄，覆盖了上轮在目标 ARM 被拒绝的路径。
- 本轮的 `SmemBmEntry::DataCopy` 和 `BatchDataCopy` 将 standalone provider 的同步 `SMEMB_COPY_G2G` 交给 `CopyViaTemporaryLink`。实际写入和目标读回覆盖了 `f0c247b1` 与 `9333c225` 引入的单次和批量入口。
- 关链成功后，22:54:41.525795 源端在 `urma_provider_control_server.cpp:412` 打印 `URMA temporary link source has no active link, rank=0 count=1`，对应探针的预期负对照 `SMEM_NOT_CONNECTED`。目标 slot 9 的逐字节检查确认未写入。此次覆盖了正常关链路径。

## 双向并发与独立关链

补测复用同一构建产物及同一张卡到 rank 的映射，重新安装 .run、执行 `mfcli kernel` 并再次完成六进程入组和两组 proxy 基线。22:59:43 启动，23:00:49 结束，整轮及六个 rank 退出码均为 0，事后卡 2–7 均无运行进程。紧接单向临时链测试，再在 rank 0 的两个线程并发发起 0→1 和 1→0 的建链调用。两次调用重叠 372.661 ms，分别返回 ID 8 和 ID 6。

两台逻辑节点的 Provider 以共用的单调时钟期限发起各自的 `smem_bm_copy_batch`。A → B 调用耗时 631.592 ms，B → A 为 624.327 ms，两个 host API 调用重叠 624.327 ms。测试用该时序确认并发。

每方向 32,761 个描述符，槽间隔 512 B，长度循环使用 128、256、384、512 B。每方向实际搬运 10,483,328 B。源区从池内偏移 1 MiB 开始，目的区从 24 MiB 开始。接收侧检查整个 16,773,632 B，包括载荷和槽尾部未写区域。每次关链验证前重填目标区，保证可以识别残留数据。批量条目数覆盖 4 个完整的 8,190 条分片及 1 条尾片。

| 顺序 | 操作 | 实测结果 |
| --- | --- | --- |
| 1 | 并发写 A → B（ID 8）与 B → A（ID 6） | 两方向均返回 0，目标逐字节检查均为 0 个不匹配字节 |
| 2 | 关闭 A → B 后向 B 重新写 | 关链 0，写 -2014，B 的对应区域保持全量 0xA5 |
| 3 | B → A 沿用 ID 6 再写 | 返回 0，A 逐字节检查为 0 个不匹配字节 |
| 4 | 重建 A → B 并再次写入 | 获得新 ID 14，写返回 0，B 逐字节检查为 0 个不匹配字节 |
| 5 | 关闭 B → A 后向 A 重新写 | 关链 0，写 -2014，A 的对应区域保持全量 0xA5 |
| 6 | A → B 沿用 ID 14 再写并关闭 | 写和关链均返回 0，B 逐字节检查为 0 个不匹配字节 |

## 复现与日志

在 `/home/sxy/a5-kv-transfer-87eee5963/full-mesh-60900c34` 下保留本轮文件。双向补测的同名文件位于 `/home/sxy/a5-kv-transfer-87eee5963/full-mesh-60900c34-bidi`。GitHub 更新本报告。

| 文件 | 内容 |
| --- | --- |
| `build-console.log`、`install-exp.log` | 构建、包 SHA、安装版本、AICPU 状态和时间线 |
| `npu-pre.log`、`npu-pre-rank0.log` 至 `npu-pre-rank5.log`、`npu-post.log` | 全组启动前、逐 rank 启动前、实验收尾后的设备占用 |
| `experiment.log`、`rank0.log` 至 `rank5.log` | 六进程阶段、数据校验、双端建链、关链负对照和进程退出 |
| `build.sh`、`install-exp.sh`、`topology.sh`、`probe.cc`、`probe.py` | 构建、安装、拓扑和探针 |

可在已完成构建的实验目录下运行 `unshare --mount --propagation private bash install-exp.sh 2 5 3 4 6 7`。脚本在私有 mount namespace 内安装 .run、运行 mfcli kernel，然后检查目标卡并在两个私有 network namespace 内运行探针。重新运行前需确认每张卡的可用性。

常规复测 `experiment.log` 的 SHA-256 为 `5365d24ae92bdf644e4030dde3b7f8a3a50b29daa1d6a11d05aa1afa6a34e848`。
双向补测 `experiment.log` 的 SHA-256 为 `f3900a0a558e0e1dd30cb236596377c6bb382b8151d10c5d14231b5942873064`。