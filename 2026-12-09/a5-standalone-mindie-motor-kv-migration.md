# MindIE Motor + MemCache 的 A5 standalone KV 迁移验证

## 验证结论

| 场景 | 实测结果 |
| --- | --- |
| 原版 Motor | A5 被切回 `inprocess`，独立 LocalService 未启动 |
| `.87` 单机模拟 | 测试副本中开启 A5 standalone 后，迁移 4 个对象、512 KiB，目标端逐字节校验通过 |
| `.86 → .87` 双机 | 两台机各运行一个 LocalService。迁移 4 个对象、512 KiB，drain 终态为 `done`。目标读回因测试卡被占用而中止 |
| `.78 → .79` 双机 | Motor drain 迁移 4 个对象、512 KiB。停掉源 LocalService 后，目标 rank 1 逐字节读回，4/4 零失配 |

## 版本与验证过程

| 组件 | 提交和环境 |
| --- | --- |
| MindIE Motor | 官方 `master` `5d2a14e32e573ee67bb525581873b7ca24734965` |
| MemCache | 官方 `master` `4555c221255372ebe5343f51cfa8fdf6fbfaeedc`，用固定第三方依赖源码构建，Release、DRAM 路径 |
| MemFabric | PR #1867 `a29ad6671bf8feaf1da17b587b1f707f4dd7246c`，A5 CANN 9.2.1 |
| MemCache 安装包 SHA-256 | `e0d341015451b5e64600fcaf3c14ede6fa08470ebbee988c05cf6da948d052a4` |

### 原版 Motor 实际启动结果

在 .87 的真实 A5 主机直接执行原版 Motor 的 `LocalService.prepare()`，传入 `Ascend950` 和 `local_service_mode=standalone`。2026-12-09 23:37:33（UTC+8）的运行日志显示，Motor 将模式改回 `inprocess`。随后 `should_launch()` 返回 `False`，调用 `pull()` 未拉起独立 LocalService。官方 Motor 的准入规则只保留 A3 的 standalone 模式；MemCache 的迁移需要能够识别独立 LocalService 的存储 rank。日志见 .87 的 `/home/sxy/a5-motor-migration-20261209/logs/motor-official-gate.log`。 [官方 Motor 的模式判断](https://gitcode.com/Ascend/MindIE-Motor/blob/5d2a14e32e573ee67bb525581873b7ca24734965/motor/node_manager/core/services/memcache/lifecycle.py#L175)

为验证底层路径，仅在测试副本中把 `Ascend950` 加到该分支的允许项。在同一台 A5 主机重新运行，Motor 保留了 standalone 并写入 Provider 的 drain 标签。官方 MemCache master 的 MetaService 随后实际启动，REST 容量接口返回 `data_source_ready=true`、`degraded=false`。Python wheel 中的 `libmf_smem.so`、`libmf_hybm_core.so` 与已安装 PR SDK 的 SHA-256 均一致。

### .87 单机两逻辑节点的实际迁移

在 .87 上用 **两个独立 LocalService 进程** 模拟迁移源和目标，各自使用 1 GiB DRAM 池和独占的空闲 NPU。源为 `a5-lab-0`、rank 0、NPU 2，目标为 `a5-lab-1`、rank 1、NPU 4；测试客户端分别使用 NPU 3 和 5。两份 Worker 实际加载的 SMEM/HYBM 库经进程映射和哈希确认，均与 PR SDK 一致。节点身份用 `TEST_MF_STANDALONE_NODE_GROUP=0/1` 区分，使用真实 A5 URMA 数据路径。

1. 用官方 MemCache Python API 写入 4 个确定性测试键，按元数据确认每个键唯一副本位于 rank 0，再逐字节读回。
2. 通过 Motor 原有的 `MemcacheMigration.submit_directed_drain()` 发起对 `a5-lab-1` 的定向迁移，MetaService 返回 `512fe5ad-8d32-f67c-01ad-383a8d98d1b1`。
3. drain 进入 `done`，Motor 状态为 `migration_completed`。成功 4/4，迁移 4 个 blob、524,288 字节，失败、跳过、OOM、取消均为 0。
4. 从目标侧客户端查询四个键，确认唯一副本均在 rank 1。逐字节读回均零失配，对应 SHA-256 与迁移前一致。控制器输出 `MOTOR_MEMCACHE_DRAIN_PASS`，随后关闭两个本轮 LocalService 和 MetaService。

| 测试键尾号 | 字节 | 迁移前后 SHA-256 |
| ---: | ---: | --- |
| 0 | 65,536 | `80470cf2be0966f6e43785df2cdc0c7ef242b1232e362b43e1f507c2b4719be4` |
| 1 | 65,536 | `6287396a7f02b34c065b31fdab1ce13c27fd62a64e2a53b720b54cbf53d4e35d` |
| 2 | 131,072 | `b3e27e2858abbe804a91559c33ec3900e2a720df7dc9a988d1ce604299f488e7` |
| 3 | 262,144 | `7585d2a089327764454e0dc8c96fb3f9139830cbcabcd4b7e46013f6a3f1927f` |

首轮探针把 SMEM 底层的 `H2GH` 方向号直接传给 MemCache Python `put_from`，公共入口拒绝该参数。改用公开 API 默认的 `H2G/G2H` 后迁移通过。通过轮日志在 .87 的 `/home/sxy/a5-motor-migration-20261209/logs/drain-20261209-235208-ec030fd570fd/`，包含 `drain-terminal.json`、迁移前后的 `seed-0.log` 和 `read-1.log`。本轮覆盖 Motor 的 LocalService 与定向 drain 控制路径、MemCache 实际搬运和目的池校验。载荷由探针生成，模型推理中的前缀命中仍需另测。

### .86 → .87 双物理机 drain

2026-12-10 00:06（UTC+8）用上述相同提交和 Motor 测试副本，在 `.86` 和 `.87` **各启动一个** standalone LocalService，分别是源 rank 0 和目标 rank 1，均使用各自主机的 NPU 2。两个进程均加载经 SHA-256 验证的 PR 库。Store 在 `.86`，两个 Provider 的 `localIp` 分别为 `192.168.45.86`、`192.168.45.87`，各自的出向 URMA 链路均建立。节点身份取物理网络地址。

源端把 4 个测试键固定放在 rank 0 并逐字节读回。Motor 提交的 drain ID 为 `e22cbaf0-147a-4065-e5b6-15e38e50e06d`。MetaService 返回 `done` 和 `migration_completed`，记录成功 4/4、迁移 4 个 blob、524,288 字节，失败、OOM、跳过和取消均为 0。随后确认源 LocalService 已停止。目标 Proxy 在启动前发现 `.87` 的 NPU 3 已被 vLLM 占用，按占卡保护中止，因此这一轮的目标读回和逐字节复核待验证。

日志位于两机的 `/home/sxy/a5-motor-migration-20261209` 下。源端为 `logs/dual-drain-0-20261210-000536-ebe137e227cb/`，终态在 `drain-terminal.json`。目标端为 `logs/dual-drain-1-20261210-000603-ebe137e227cb/`。本轮属于定量测试对象迁移，模型推理的真实前缀复用待验证。

### .78 → .79 双物理机迁移与目标读回

2026-12-10 09:40（UTC+8），在两台 Ascend 950DT 主机上各启动一个由 Motor 管理的 standalone LocalService。源为 `192.168.45.78`、rank 0，目标为 `192.168.45.79`、rank 1。两台本机 NPU 2 运行 LocalService，各提供 1 GiB DRAM 池，NPU 3 运行本机测试客户端。MetaService 和 TCP Store 在 .78。Provider 的 `localIp` 分别是两台机器的真实地址，日志中可见双端 URMA 链路建立。测试进程设置 `TEST_MF_TRANSPORT_FULL_MESH=1` 和 `MF_HYBM_URMA_SWAP_SPACE_SIZE=16`。

测试前用 GitCode 远端引用核对 PR #1867 和官方 Motor、MemCache 的 `master`，三个提交均与上面的版本表一致。两机复用该 PR 提交已构建的 SDK，安装包 SHA-256 为 `df98a6dcd3951ab20e640cb2b55ff18baba439c4894590fe737ba135d27e6fd2`。先安装 SDK，再在各自的私有 CANN 9.2.1 覆盖层执行 `mfcli kernel install --soc-version A5`，两边 `mfcli kernel info` 都返回 `state: installed`。两进程加载的 `libmf_smem.so` 和 `libmf_hybm_core.so` 哈希均与 PR SDK 一致。.79 的系统 Python 缺少 `pydantic` 等依赖，补到测试目录后通过导入检查。

原版 Motor 在两台主机都将 `Ascend950` 的模式改成 `inprocess`，并返回 `should_launch=False`。实迁移沿用测试副本中扩大准入列表的一行改动，让 `LocalService.prepare()` 保留 standalone，再由 `LocalService.pull()` 拉起真实进程。

1. 目标读回客户端在迁移前初始化，日志输出 `MOTOR_PROXY_READY`。源客户端写入 4 个测试键，查询确认每个键唯一副本位于 rank 0，并逐字节读回。
2. 源 Motor 调用 `MemcacheMigration.submit_directed_drain()`，定向迁移到 `a5-lab-1`。drain ID 为 `e2d921fd-904f-b500-9621-7f12901941c2`。
3. MetaService 返回 `status=done`，Motor 返回 `state=migration_completed`。成功 4/4，移动 4 个 blob、524,288 字节，失败、跳过、OOM 和取消均为 0。
4. 源 Motor 停掉源 LocalService 后，.79 客户端查询到四个键的唯一副本均位于 rank 1，并逐字节读取。四项失配数均为 0，迁移前后 SHA-256 一致。控制器退出码为 0，输出 `MOTOR_DUAL_HOST_DRAIN_PASS`。结束后两机的 NPU 2 和 3 均查无本轮进程。

| 测试键尾号 | 字节 | 源 → 目标唯一副本 | 目标失配字节 | 迁移前后 SHA-256 |
| ---: | ---: | --- | ---: | --- |
| 0 | 65,536 | rank 0 → rank 1 | 0 | `80470cf2be0966f6e43785df2cdc0c7ef242b1232e362b43e1f507c2b4719be4` |
| 1 | 65,536 | rank 0 → rank 1 | 0 | `6287396a7f02b34c065b31fdab1ce13c27fd62a64e2a53b720b54cbf53d4e35d` |
| 2 | 131,072 | rank 0 → rank 1 | 0 | `b3e27e2858abbe804a91559c33ec3900e2a720df7dc9a988d1ce604299f488e7` |
| 3 | 262,144 | rank 0 → rank 1 | 0 | `7585d2a089327764454e0dc8c96fb3f9139830cbcabcd4b7e46013f6a3f1927f` |

原始日志和脚本在两台机器的 `/home/sxy/a5-motor-migration-20261210-7879`。两台各有 `logs/motor-official-gate.log` 和 `logs/kernel-info.log`。

- .78 的 `logs/dual-drain-0-20261210-094029-70ea66cff21d/` 含 `seed-0.log`、`meta.log`、`motor.log` 和 `drain-terminal.json`。
- .79 的 `logs/dual-drain-1-20261210-094041-70ea66cff21d/` 含 `motor.log` 和 `target-proxy.log`，后者包含四个对象的完整校验结果。两端均有迁移前后的 `npu-smi info` 快照。

从已配置两机 SSH 密钥和主机公钥的控制机复跑时，可直接取回两机共用的控制脚本。脚本按阶段打印启动、源端写入与复核、Motor drain、关源和目标校验。

```bash
scp root@192.168.45.78:/home/sxy/a5-motor-migration-20261210-7879/motor-drain-dual.py .
python3 -u motor-drain-dual.py
```

本轮载荷是探针生成的确定性测试对象。真实模型推理的 KV 前缀复用待验证。

对照测试见 [A5 standalone Provider 与 Proxy 测试报告](a5-standalone-kv-transfer.md)。
