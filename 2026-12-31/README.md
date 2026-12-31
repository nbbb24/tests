# 2026-12-31 · MemFabric Hybrid 独立部署重构待办

目标是让同机和跨机访问都走配置的传输协议，让独立部署与融合部署共用一套建链、读写和退组流程。参考 [Device URMA 重构 !1949](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949) 和 [上一轮 A5 / A2 验证记录](../2026-12-30/a5-pr1949-benchmark.md)。

[阅读完整设计报告](bm-standalone-design.md) · [实施顺序与验证](bm-standalone-design.md#合入顺序与验证)

**实施顺序**　先移除 Proxy 的同机 SHM 访问，再迁移 Host RDMA 和 Device RDMA，最后删除 Provider 的共享池分配。旧 RDMA 服务依赖共享池基址，必须先完成注册路径迁移。

## 1. 彻底移除 BM 独立部署的 SHM 路径

[展开设计一 · 建池、地址归属和删除边界](bm-standalone-design.md#移除独立部署-shm)

Provider 复用普通 DRAM 切片分配。Proxy 只登记对端 GVA 和内存 Key，同机也按池所属 rank 读写。保留融合 SHM 和协议自身的拓扑约束，单独验证 A5 只有一张可见卡时的迁移提示。

- [ ] 清理独立部署的 `HOST_SHM` 配置、示例和文档。明确旧配置的兼容策略和迁移方式。
- [ ] 让 Provider 直接分配和注册 DRAM 池，移除独立部署专用的共享文件或 memfd 创建、描述符交换、Proxy 映射及回收逻辑。
- [ ] 删除同机 SHM 选路、跳过建链、地址分类及 `TryLocalUrmaBatch` 分支。同机 Proxy 通过配置的传输协议访问 Provider，保留协议所需的拓扑和可达性判断。
- [ ] 回归同机和跨机的建池、读写、退组与重新入组。确认 Proxy 无需映射 Provider 的共享内存，无法建链时能从日志定位原因。

范围仅限 BM 独立部署。保留融合部署的 `HOST_SHM`、独立的 SHM API，以及 Device RDMA 本地中转等场景仍在使用的 Local Copy 和 Device Copy 能力。

## 2. RDMA 独立部署复用融合部署流程

[展开设计二 · 共用主流程与后端职责](bm-standalone-design.md#rdma-复用融合部署) · [Host RDMA](bm-standalone-design.md#host-rdma-先迁移) · [Device RDMA](bm-standalone-design.md#device-rdma-再迁移)

沿用 master 融合部署的实体导入、切片导入、建链、读写和退组顺序。Host RDMA 先统一双端建链与重连。Device RDMA 先验证无池 Proxy 能参与建链，再复用多卡管理，确保端点与 Key 一一对应。

- [ ] 对照 Device URMA，分别梳理 Device RDMA 和 Host RDMA 的独立部署路径，标出重复流程和协议必须保留的差异。
- [ ] 通过 Config Store 交换端点和内存 Key，复用融合部署的导入、建链、单次及批量读写、退组和资源回收流程。
- [ ] 逐项迁移 `RdmaProxyTransportManager` 和 `StandaloneHostRdmaTransportManager` 的职责，移除替代后不再使用的专用握手、控制服务和重复状态。
- [ ] 让主流程按执行顺序可读。Entity 管理 rank 和生命周期，Compose 按协议分发，具体传输层负责选卡、内存注册和建链。集中处理角色差异，避免各层重复判断部署模式。
- [ ] 补齐两种 RDMA 的同机、跨机、断链重连和退组重入验证，回归融合部署及 Device URMA。记录测试环境、执行命令、结果和未验证项。
