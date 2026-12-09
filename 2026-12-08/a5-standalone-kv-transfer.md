# A5 standalone 三逻辑节点单次 batchcopy 验证

## 结果

**通过。** 2026-12-09 在一台 Ascend 950DT 主机上运行 3 个 Provider 和 4 个 Proxy，按 A/B/C 各 1/1/2 个 Proxy 分布。Provider C 仅调用一次 `smem_bm_copy_batch`，同一批共 32,761 个描述符，交替指向 A 和 B。接口返回 `0`（`SMEM_OK`）。A 和 B 独立逐字节核对，两个目的端均为 0 个不匹配字节。

测试使用 fork 的 `provider_link` 提交 `41ea19d3244d5502f4653a0b19fbf43c09da94db`（`feat(smem): prebuild bidirectional provider links in TCP store`）。测试前后核对 GitCode 分支引用，均为该提交。构建源码 HEAD 和已安装 SDK 的 `version.info` 同样匹配。 [GitCode 提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/41ea19d3244d5502f4653a0b19fbf43c09da94db)

## 拓扑和资源

| 逻辑节点 | Provider rank / 物理 NPU | Proxy rank / 物理 NPU | NodeIdentity 的 localIp / metaIp |
| --- | --- | --- | --- |
| A | 0 / 0 | 3 / 3 | `127.0.0.1` / `127.0.0.1` |
| B | 1 / 1 | 4 / 5 | `::1` / `::1` |
| C | 2 / 2 | 5 / 6，6 / 7 | `127.0.0.1` / `127.0.0.2` |

七个角色各自运行在独立进程，每个进程使用 ACL 确认仅有一张可见卡且物理 ID 与上表一致。进程通过三个 loopback 地址接入同一个 TCP config store。每个 Proxy 将所属节点的 Provider 判为 `LOCAL`，将另外两个判为 `REMOTE`，共核对 12 条身份判定。Provider 各用 64 MiB Host DRAM，配置 `HOST_SHM | DEVICE_URMA`，关闭测试用的 full-mesh 环境开关。该拓扑覆盖单机三逻辑节点的 MemFabric 数据面。

容器使用 vLLM Ascend A5 nightly 镜像 `nightly-ci-main-a5-openeuler-cann9.3.0_20261203200000-20261205-r228`，镜像 ID 为 `sha256:25cdfc19e13a8e3e7c7cbf9138fca0a005dbd93b2b7ef1149ceff8f9e85a4ff0`。容器 CANN 版本为 `9.3.0.P253`，宿主 `npu-smi` 和驱动版本为 `26.3.0.b070`。14:31:07 创建测试容器前、14:31:16 启动探针前各运行一次 `npu-smi info`，确认卡 0、1、2、3、5、6、7 健康且无运行进程。卡 4 状态为 `Critical`，未映射到测试容器。测试结束后七张卡均无残留进程。

## 构建和运行顺序

1. 执行 `git switch provider_link`，核对 HEAD。
2. 在构建容器执行 `MF_BUILD_JOBS=12 bash script/build_and_pack_run.sh`。14:27:31 开始本地盘构建，采用默认 RELEASE、NPU 和 Python ON，生成 `output/memfabric_hybrid-1.5.0_linux_aarch64.run`。产物 SHA-256 为 `09ddcaeb786006452f97bdddbda5dbf74a44a720d7f4fa9aa0fa09b8f5d15222`。
3. 14:28:20 通过 `bash output/memfabric_hybrid-1.5.0_linux_aarch64.run` 安装到测试专用 SDK 路径。核对 `version.info`，并在同一路径下的 Python venv 安装本次构建的 wheel。
4. 14:31:09 执行 `mfcli kernel install --soc-version A5`，再执行 `mfcli kernel info`，确认 HYBM AICPU 显示 `state: installed`。通过 `ldd` 确认探针加载本次安装的 `libmf_smem.so`、`libmf_hybm_core.so` 和镜像里的 `libascendcl.so`。隔离 venv 中缺少 `torch/torch_npu`，安装器跳过了 `AccOffload`，本轮走 C++ SDK 的 URMA 路径。
5. 14:31:17 启动探针。四个 Proxy 各对所属 Provider 做 64 KiB 的 `H2GH` 写入和 `GH2H` 读回。四组读写均返回 0，Proxy 和对应 Provider 校验均为 0 个不匹配字节。

## 单次跨两 Provider 拷贝

14:31:34 和 14:31:37，C 的日志先后出现 `URMA proxy link established`，目的 rank 分别为 0 和 1。探针没有调用手动建链 API。该分支在 TCP store 的 `AccStoreServer::PrebuildProviderLinks` 中扫描在线 Provider 有向对并预建链路。写路径 `UrmaProxyTransportManager::WriteViaTemporaryLink` 根据每个描述符的目标地址判定目的 rank，分片提交并等待相关 rank 同步。

C 为 32,761 项准备数据，每项 128、256、384 或 512 字节。偶数索引发往 A，奇数索引发往 B，每个目标预填 `0xa5`。14:31:37 发起唯一一次 `smem_bm_copy_batch(bm, &args, SMEMB_COPY_G2G, 0)`，耗时 `763368 µs`。校验覆盖每个 512 字节槽位的有效载荷和未使用尾部，以及整段首尾各一个 512 字节保护槽。

| C 发往 | 描述符数 | 有效载荷（字节） | 实际校验（字节） | 不匹配（字节） | 接收区 FNV-1a 64 |
| --- | ---: | ---: | ---: | ---: | --- |
| A | 16,381 | 5,241,728 | 8,388,096 | 0 | `6ed2aa7d8fb0be0a` |
| B | 16,380 | 5,241,600 | 8,387,584 | 0 | `fa3f6a4e790c207b` |

```text
AUTO_LINKS_READY source=2 destinations=0,1 manual_link_calls=0
PROBE copy_once rank=2 rc=0 calls=1 entries=32761 a_entries=16381 b_entries=16380 a_bytes=5241728 b_bytes=5241600 elapsed_us=763368
PROBE verify rank=0 entries=16381 checked_bytes=8388096 mismatches=0 fnv64=6ed2aa7d8fb0be0a
PROBE verify rank=1 entries=16380 checked_bytes=8387584 mismatches=0 fnv64=fa3f6a4e790c207b
BATCH_VERIFIED source=2 destinations=0,1 api_calls=1
EXPERIMENT_STATUS 0
```

## 构建与收尾现象

- NFS 共享目录上的首次构建卡在 Ninja 重新生成 `build.ninja`，累计 100 次仍判为 dirty。将同一提交移到 `/home/sxy` 下的 ext4 工作目录后，按切分支、编译、安装 SDK、安装算子、运行探针的顺序完成。该失败发生于构建阶段，尚未进入 Provider 链路代码。
- C 在 14:32:05 完成 `smem_bm_leave`。14:32:07 又收到三个临时链路控制消息（`reqId=20/21/22`），`TcpConfigStore::HandleTemporaryLink` 发现本地消费端已不可用，返回失败 ACK。服务端离组处理会触发 `CancelTemporaryLinksLocked` 并重试未完成的关闭。时间和代码路径指向离组清理期间控制消息晚到。日志未记录这三个消息的操作码，无法逐条确认具体的关闭方向。这个现象出现在两端数据校验完成之后，七个测试进程最终均以 0 退出。
- 探针返回 `EXPERIMENT_STATUS 0` 后执行 `docker stop -t 3`。用于保活的 `sleep` 进程随容器被停止，容器记录码 137，`OOMKilled=false`。14:32:34 复查 NPU 进程为空。
- 构建、环境核对、算子安装、批量拷贝和退出原始日志均在 `/home/sxy/a5-provider-link-41ea19d3-20261209/logs/`。主日志为 `three-nodes-one-batch-console.log`，各 rank 的日志在 `three-nodes-one-batch/`。
