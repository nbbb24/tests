# URMA `notifyPoolIndex` / `PendingTransfer` 最小复现与 A5 验证计划

## 目标

验证一次 notify wait 或 stream synchronize 失败后，失败 notify 被隔离时，失败的 `PendingTransfer` 是否仍然阻塞同一 rank 的新 IO。

验证四个基线版本和两个 PR head：

- `v1.3.1`，提交 `137c52fb9f4275c80acc51d73e09928aee86b2d5`
- `release/1.3`，提交 `140a24fdfa3fd0fa09f5080d3fd96fe0cb56d53b`
- `release/1.5`，提交 `c0b5b75ec0350de60f33591215fc1c1d7f9c41a3`
- `master`，提交 `7ced4c6688c8d9ca693bf5e69bceca397b80cf81`
- PR2081 head `pr2081`，提交 `7d50c6eeeba66bcf9ad9d101d66b9d1424c94750`（`nbbb24/not_mas`）
- PR2082 head `pr2082`，提交 `7d2030d5e38f35f39dcac61cc8a9de952433cb65`（`nbbb24/not_1.5`）

## 判定模型

先运行 `model_repro.py`。它不访问设备，默认模拟 32 轮：

1. 提交一个异步传输并成功同步。
2. 提交第二个传输，让 notify 等待入队或 stream 同步失败，隔离原 notify。
3. 在故障后连续提交 30 个新传输并同步。

预期是旧逻辑保留失败 pending，后续每一轮都申请新 notify 并被 `UINT32_MAX` 记录拦截。修复逻辑删除失败 pending，但不归还失败 notify，后续轮次复用同一个新 notify。

```bash
python3 2026-12-24/model_repro.py
```

## A5 实测步骤

1. 为每个版本分别创建干净源码工作树，并切换到上面的固定提交。
2. 对源码做测试专用插桩。插桩支持两种故障：真实 wait 成功后把第二笔 stream synchronize 的局部返回值改成 `BM_ERROR`，或把第二笔 wait 入队返回值改成 `BM_ERROR`。两种方式都不改 pending 逻辑和 notify 空闲链表。
3. 执行 `bash script/build_and_pack_run.sh`。
4. 执行 `bash output/memfabric_hybrid-*.run` 安装刚生成的包。
5. 执行 `mfcli kernel install`，再执行 `mfcli kernel info` 确认算子就绪。
6. 使用同一台机器上的两个 rank、两张可互通卡，运行 `repro.py --rounds 32` 的无注入对照组。
7. 对照组通过后运行两种注入组：`--failure sync` 和 `--failure wait`。每个版本都使用全新进程，版本之间清理进程和临时构建产物。
8. 保存标准输出、错误输出、插桩差异和版本提交号。日志只保留必要的行为证据。

## 观测项

- 32 笔 G2G 调用的返回值。
- 第二笔失败后的 `pendingTransfers` 数量。
- 每轮进入同步前的 `notifyPoolSize` 和最后一条 notify 索引。
- 失败 notify 是否被新请求复用。
- 失败后新请求是否被 `UINT32_MAX` 记录拦截。
- 所有返回成功的传输是否通过接收端数据校验。

## PR2081/2082 的第二项修改：stream 隔离

当前 A5 Python 复现只覆盖 pending 清理，不覆盖 `RemoveRanks()` 的 stream 选择。先运行 `stream_abort_model.py` 做逻辑预检查；真实代码验证使用 PR 自带的 `DeviceUrmaTransportManagerTest`/mock，或者等价的三 peer、两 stream 场景：

1. stream A 登记 rank 1，stream B 登记 rank 2，stream C 同时登记 rank 1 和 rank 3。
2. 调用 `RemoveRanks({1})`。
3. 预期只 abort A、C，B 不 abort；同一 stream 同时命中多个被移除 rank 时只 abort 一次。
4. 对部分 wait 入队失败，确认只保留至少成功入队的 rank；对 kernel 下发失败，确认 `synchronizingStreams_` 清理。

这个场景不能用当前两 rank、单 stream 的 A5 Python 测试代替，因为旧的全局 abort 和新的按 rank abort 在单 stream 下表现相同。

## 非法 notify 下标分支

PR2082 的 review 指出，`notifyPoolIndex == UINT32_MAX` 的早退分支仍可能只置非法值而不删除 pending。当前注入测试覆盖的是 wait/sync 失败分支；要验证该异常路径，需另写 UT，直接构造越界或空槽的 pending，调用 `SynchronizeRanks()`，并断言返回后 `pendingTransfers` 已为空。不能把普通注入组通过等同于该分支已修复。

## 预期结果

| 版本 | 无注入 | 注入后的第二笔 | 注入后的后续 30 笔 | notify/pending 趋势 |
|---|---|---|---|---|
| `v1.3.1` | 32 笔成功 | 第 2 笔非零 | 第 3–32 笔非零 | 池和 pending 线性增长 |
| `release/1.3` | 32 笔成功 | 第 2 笔非零 | 第 3–32 笔为 0 | 池稳定为 2，pending 为 0 |
| `release/1.5` | 32 笔成功 | 第 2 笔非零 | 第 3–32 笔非零 | 池和 pending 线性增长 |
| `master` | 32 笔成功 | 第 2 笔非零 | 第 3–32 笔非零 | 池和 pending 线性增长 |
| `pr2081` | 32 笔成功 | 第 2 笔非零 | 第 3–32 笔为 0 | pending 清零，失败 notify 不复用 |
| `pr2082` | 32 笔成功 | 第 2 笔非零 | 第 3–32 笔为 0 | pending 清零，失败 notify 不复用 |

如果无注入对照失败，结果不用于判断此缺陷。若注入组没有观察到第二笔真实同步成功后再注入，或没有 `UINT32_MAX` 记录与 pending 数量证据，则标记为证据不足。

## 通过标准

- 六个版本的无注入对照组均通过。
- `v1.3.1`、`release/1.5`、`master` 注入组确认每个被阻塞的新请求都会申请一个新 notify，池大小随轮数增长。
- `release/1.3` 注入组确认失败 notify 未被复用，失败 pending 被删除，后续请求复用同一个新 notify，池大小保持有界。
- `pr2081` 和 `pr2082` 在 `sync`、`wait` 两种注入下均应达到同样的 pending 清理结果。
- 不把资源池最终在 `CloseDevice()` 统一销毁误判为运行期间已经释放。
