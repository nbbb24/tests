# Issue #831：A5 device_urma 复用通道写新远端 HBM 返回 507018

## 结论

根因已确认在 MemFabric 的 device_urma 复用路径。接收端注册新 HBM 后，发送端收到增量 slice 并完成 HcommMemImport，但已有 HCOMM channel 的设备侧内存表没有同步更新。随后旧 channel 访问新远端地址时，AICPU kernel HybmBatchTransfer 异常，主机侧最终看到 `507018`。

A5 的 HCOMM 接口已经提供 HcommMemGetAllMemHandles 和 HcommChannelUpdateMemInfo。当前 upstream/master 的 DeviceUrmaTransportManager::Prepare 在复用 channel 时只导入新远端内存，没有调用这两个接口。

## 复现结果

在 Ascend950DT、CANN 9.2.x、device_urma、UBC_CTP 的空闲双卡环境完成原生 C API 复现。

1. 接收端注册区域 A，建立发送端到接收端的 channel，写入 A，1,600 字节校验通过。
2. 接收端注册区域 B，发送端收到 `ImportIncrementalSlices`，继续通过旧 channel 写入 A，1,600 字节校验通过。
3. 保持接收进程、区域 B 和旧 channel 不变，发送端把目的地址改成 B。提交和查询返回 0，但批次结果为 `507018`。
4. 保持接收端和区域 B 不变，建立新 channel，再写 B，1,600 字节校验通过。

首错调用链是 `LaunchDeviceKernelBatch` → `Synchronize` → `StageAndLaunchMultiTransfer` → `BatchDataCopyMultiRank` → `BatchSyncTransfer`。CANN runtime 报告的首个设备侧异常是 `HybmBatchTransfer` AICPU kernel exception。

## 源码证据

- `src/smem/csrc/smem_trans/smem_trans_connection.cpp:545` 的 `ImportIncrementalSlices` 只把新导入地址加入远端地址映射。
- `src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp:1818` 的 `ImportRemoteMemKeysLocked` 执行 HcommMemImport 并保存远端 view。
- 同一文件 `Prepare` 的已有 channel 分支复用 `state.channel` 和 `state.thread`，没有调用 `HcommMemGetAllMemHandles`、`HcommChannelUpdateMemInfo`。
- `src/hybm/csrc/under_api/vendor/ascend/dl_hcomm_api.h` 已声明这两个函数，CANN HCOMM 库也导出了它们。
- HCOMM A5 的 `AicpuTsUrmaChannel::UpdateMemInfo` 会把新增内存加入 channel 的内存传输表，并通过控制面同步到对端。

## 最小修复方向

在 `DeviceUrmaTransportManager::Prepare` 复用已有 channel、完成 `ImportRemoteMemKeysLocked` 后，调用 `HcommMemGetAllMemHandles`，再对该 peer 的每个已有 channel 调用 `HcommChannelUpdateMemInfo`。任一接口失败时记录 peer、channel、handle 数量和返回码，并向上返回错误。

仓库历史中已有同类修复提交 `980db4533`，其核心改动正是为复用 channel 更新全部内存句柄。当前 upstream/master 尚未把该逻辑合入现用的 A5 `DeviceUrmaTransportManager` 实现。

## 验证状态

- 原始问题：空闲双卡环境复现。
- 对照：新 channel 写新增区域成功。
- 上游源码：已同步到官方 `upstream/master`，创建了 `role_sw` 分支。
- 修复源码：已定位到最小修改点，A/B 编译验证尚未完成。
- 目标机持久化业务文件未修改，实验使用的临时 mount namespace 已随进程退出销毁。
