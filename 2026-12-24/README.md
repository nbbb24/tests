# A5 上复现 Device URMA 同步失败后旧 pending 阻塞新 IO

**测试状态**　A5 待执行。已用四个基线版本和两个 PR head 提取的 C++ 同步代码，并用模拟设备接口验证脚本判定逻辑。下表为预期结果。

只测普通 BM 的 `DEVICE_URMA`。同一台 A5 上两个进程各占一张卡。rank 0 的同一线程向 rank 1 连续写 32 笔 4 KiB G2G，使用不同地址。IO 1 预热，IO 2 触发一次错误，IO 3–32 继续提交新请求。全程不重建连接，不重启 rank，不单独重试同步。rank 1 对成功的 IO 逐字节验数。

| 来源 | 固定提交 | 无注入 | 注入时 IO 返回值 | notify 池趋势 | pending 趋势 |
|---|---|---|---|---|---|
| [v1.3.1 标签](https://gitcode.com/Ascend/memfabric_hybrid/blob/137c52fb9f4275c80acc51d73e09928aee86b2d5/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3058) | `137c52fb` | 全成功 | 0、非零、后续非零 | 线性增长 | 1 后线性增长 |
| [release/1.3 分支快照](https://gitcode.com/Ascend/memfabric_hybrid/blob/140a24fdfa3fd0fa09f5080d3fd96fe0cb56d53b/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3345) | `140a24fd` | 全成功 | 0、非零、后续为 0 | 稳定为 2 | 保持 0 |
| `release/1.5` | `c0b5b75e` | 全成功 | 0、非零、后续非零 | 线性增长 | 1 后线性增长 |
| `master` | `7ced4c66` | 全成功 | 0、非零、后续非零 | 线性增长 | 1 后线性增长 |
| PR2081 `not_mas` | `7d50c6ee` | 全成功 | 0、非零、后续为 0 | 稳定 | 保持 0 |
| PR2082 `not_1.5` | `7d2030d5` | 全成功 | 0、非零、后续为 0 | 稳定 | 保持 0 |

[PR !1865](https://gitcode.com/Ascend/memfabric_hybrid/pull/1865) 合入提交 [beb9cf2e](https://gitcode.com/Ascend/memfabric_hybrid/commit/beb9cf2e9a20d6a35f6be0d88b06bd5ea9e9a68d)。[第 3353–3356 行](https://gitcode.com/Ascend/memfabric_hybrid/blob/beb9cf2e9a20d6a35f6be0d88b06bd5ea9e9a68d/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3353) 在同步错误路径调用 `ExtractRankPending` 和 `ReleasePendingTransfersLocked`，移除本批次的 pending，保留失败 notify 到关闭设备。两个快照还包含其他差异。本测试通过记录实际分支来定位阻塞，不能据此验证整个 PR 的高可用行为。

## 为什么要构建测试包

Python BM 接口不能指定某一次原生 notify 同步失败。[instrument.py](instrument.py) 仅修改独立源码副本里的 `device_urma_transport_manager.cpp`，校验提交和文件 SHA-256 后插入观测点及一次返回值注入。普通 wheel 缺少这些记录，无法通过本测试。

启用 `--inject --failure sync` 时，rank 0 在第二次真实 wait 入队和 stream 同步都成功后，才将局部 `syncRet` 改为 `BM_ERROR`；启用 `--inject --failure wait` 时，将第二次 wait 入队返回值改为 `BM_ERROR`。两种方式都经过原有失败处理，脚本不修改 pending 或空闲链表。IO 2 的数据可能已写入，不据此判成功。IO 3–32 用于观察后续每次申请和释放。此方法不模拟真实断链、持续超时、设备未完成写入或非法槽位，也不测资源池耗尽。

PR2081 和 PR2082 还修改了故障 rank 的 stream 隔离。先运行 `python3 stream_abort_model.py` 做逻辑预检查；真实代码应运行仓库的 `DeviceUrmaTransportManagerTest` mock 场景。当前 A5 复现只有两个 rank、一个 stream，不能区分旧的全局 abort 和新的按 rank abort。

## A5 操作指导

### 1. 准备

用独立测试环境，选择同机两张空闲、可互通的 A5 逻辑卡，至少预留两份 1 GiB HOST 池及运行时开销。加载该机 CANN 环境，确认 HCOMM、UB、编译依赖和 Python 环境可用。各版本使用相同硬件、驱动、CANN、ABI 和卡号，串行执行。使用独立用户或容器隔离 AICPU 算子，避免影响现有业务。不要把测试 wheel 发到生产环境。

以下命令用 Bash，从本仓库的 `2026-12-24` 目录执行。卡号示例为 0 和 1。端口冲突时可给 [repro.py](repro.py) 传 `--store tcp://127.0.0.1:新端口` 和 `--nic tcp://127.0.0.1:另一端口`。

```bash
set -eo pipefail
npu-smi info
python3 -V
CASE="$PWD"
LAB="$(mktemp -d)"
echo "本次目录 $LAB"
git clone --no-checkout https://gitcode.com/Ascend/memfabric_hybrid.git "$LAB/mf"
git -C "$LAB/mf" fetch https://gitcode.com/nbbb24/memfabric_hybrid.git \
    refs/heads/not_mas:refs/remotes/pr/not_mas \
    refs/heads/not_1.5:refs/remotes/pr/not_1.5
```

### 2. 构建和运行

每个版本必须按固定顺序执行：切换到固定提交，执行 `bash script/build_and_pack_run.sh`，执行 `bash output/memfabric_hybrid-*.run` 安装包，执行 `mfcli kernel install` 和 `mfcli kernel info`，最后运行实验。每个版本使用独立源码树和全新进程。若平台需要新 ABI，在构建命令中增加 `--build_open_abi ON`。

```bash
run_urma_case() (
    set -eo pipefail
    ref="$1"
    rev="$2"
    dir="$LAB/${rev:0:8}"
    git -C "$LAB/mf" worktree add --detach "$dir" "$rev"
    cd "$dir"
    git submodule update --init --recursive
    python3 "$CASE/instrument.py" "$dir"
    git diff --check
    git diff > "$dir-probe.diff"
    bash script/build_and_pack_run.sh --xpu_type NPU --build_python ON 2>&1 | tee "$dir-build.log"
    run_pkg=$(find output -maxdepth 1 -type f -name 'memfabric_hybrid-*.run' | head -1)
    test -n "$run_pkg"
    bash "$run_pkg" 2>&1 | tee "$dir-install.log"
    mfcli kernel install
    mfcli kernel info
    args=(--ref "$ref" --devices 0 1 --rounds 32 --timeout 180)
    python3 -u "$CASE/repro.py" "${args[@]}" 2>&1 | tee "$dir-control.log"
    python3 -u "$CASE/repro.py" "${args[@]}" --inject --failure sync 2>&1 | tee "$dir-sync-failure.log"
    python3 -u "$CASE/repro.py" "${args[@]}" --inject --failure wait 2>&1 | tee "$dir-wait-failure.log"
)

run_urma_case v1.3.1 137c52fb9f4275c80acc51d73e09928aee86b2d5
run_urma_case release/1.3 140a24fdfa3fd0fa09f5080d3fd96fe0cb56d53b
run_urma_case release/1.5 c0b5b75ec0350de60f33591215fc1c1d7f9c41a3
run_urma_case master 7ced4c6688c8d9ca693bf5e69bceca397b80cf81
run_urma_case pr2081 7d50c6eeeba66bcf9ad9d101d66b9d1424c94750
run_urma_case pr2082 7d2030d5e38f35f39dcac61cc8a9de952433cb65
```

如果平台统一管理算子，请用已配套的独立测试镜像代替安装步骤。不要在共享环境覆盖已有算子。各版本都要先通过无注入对照。如果对照失败，先查环境、卡号、路由及加载的原生库，不能据此判断 pending 缺陷。

### 3. 看日志和判定

`enter` 后依次为源码提交前缀、TLS 上下文地址、对端 rank、pending 数量、首条索引、新条目索引和 notify 池大小。`synced N 1` 表示第 N 次真实同步成功后注入错误，末位 0 表示未注入；`waitfail N` 表示第 N 次 wait 入队被注入错误。`exit N` 是同步处理后剩余的 pending 数量。`invalid` 表示在等待前已被校验拦截。

以下为注入组的关键行示意，地址和有效槽号随环境变化。

```text
v1.3.1
synced 2 1
exit 1
enter 137c52fb <ctx> 1 2 4294967295 1 2
invalid 4294967295
enter 137c52fb <ctx> 1 3 4294967295 1 3
invalid 4294967295
PASS v1.3.1 REPRODUCED

release/1.3
synced 2 1
exit 0
enter 140a24fd <ctx> 1 1 1 1 2
synced 3 0
exit 0
rank=1 io=32 payload=OK
PASS release/1.3 RECOVERED
```

- 无注入各版本均应以 `PASS <ref> CONTROL_OK` 结束。注入组中 `REPRODUCED` 表示确认旧版本缺陷，`RECOVERED` 表示新请求成功。脚本退出 0 表示观察结果符合该版本预期。
- 如果只看到连续非零返回值，缺失 `synced 2 1` 或旧版没有 `invalid 4294967295`，则证据不足。检查是否加载了未插桩的 wheel、是否进入 Device URMA、是否混用其他版本的动态库。超时或退出非零要保存完整日志。
- 两轮间使用全新进程。若需重复，复用对应版本的测试环境及算子，每次重新运行两条 Python 命令。测试后保留日志和源码差异，退出独立测试环境。分享日志前去掉环境路径、地址及其他敏感信息。

## 真机记录表

记录设备型号和卡号、驱动、CANN、AICPU、Python、wheel 路径、提交号和执行日期。

| 版本 | 对照 / 注入 | IO 1–32 返回值 | notify 池大小 | pending 数量 | 日志 / 结论 |
|---|---|---|---|---|---|
| v1.3.1 | 对照 | | | | 待执行 |
| v1.3.1 | 注入 | | | | 待执行 |
| release/1.3 | 对照 | | | | 待执行 |
| release/1.3 | 注入 | | | | 待执行 |
| release/1.5 | 对照 | | | | 待执行 |
| release/1.5 | 注入 | | | | 待执行 |
| master | 对照 | | | | 待执行 |
| master | 注入 | | | | 待执行 |
