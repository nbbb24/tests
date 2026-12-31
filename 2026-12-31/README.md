# 2026-12-31 · MemFabric Hybrid 独立部署重构待办

目标是让同机和跨机访问都走配置的传输协议，让独立部署与融合部署共用一套建链、读写和退组流程。参考 [Device URMA 重构 !1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) 和 [上一轮 A5 / A2 验证记录](../2026-12-30/a5-pr1949-benchmark.md)。

## 1. 彻底移除 BM 独立部署的 SHM 路径

- [ ] 清理独立部署的 `HOST_SHM` 配置、示例和文档。明确旧配置的兼容策略和迁移方式。
- [ ] 让 Provider 直接分配和注册 DRAM 池，移除独立部署专用的共享文件或 memfd 创建、描述符交换、Proxy 映射及回收逻辑。
- [ ] 删除同机 SHM 选路、跳过建链、地址分类及 `TryLocalUrmaBatch` 分支。同机 Proxy 通过配置的传输协议访问 Provider，保留协议所需的拓扑和可达性判断。
- [ ] 回归同机和跨机的建池、读写、退组与重新入组。确认 Proxy 无需映射 Provider 的共享内存，无法建链时能从日志定位原因。

范围仅限 BM 独立部署。保留融合部署的 `HOST_SHM`、独立的 SHM API，以及 Device RDMA 本地中转等场景仍在使用的 Local Copy 和 Device Copy 能力。

## 2. RDMA 独立部署复用融合部署流程

- [ ] 对照 Device URMA，分别梳理 Device RDMA 和 Host RDMA 的独立部署路径，标出重复流程和协议必须保留的差异。
- [ ] 通过 Config Store 交换端点和内存 Key，复用融合部署的导入、建链、单次及批量读写、退组和资源回收流程。
- [ ] 逐项迁移 `RdmaProxyTransportManager` 和 `StandaloneHostRdmaTransportManager` 的职责，移除替代后不再使用的专用握手、控制服务和重复状态。
- [ ] 让主流程按执行顺序可读。Entity 管理 rank 和生命周期，Compose 按协议分发，具体传输层负责选卡、内存注册和建链。集中处理角色差异，避免各层重复判断部署模式。
- [ ] 补齐两种 RDMA 的同机、跨机、断链重连和退组重入验证，回归融合部署及 Device URMA。记录测试环境、执行命令、结果和未验证项。
