# PR #1949 逐文件核查与测试迁移清单

[十二讲](./standalone-fusion-lectures.md) · [第十二讲复盘](./standalone-fusion-lectures.md#lesson-12) · [目录](#index) · [旧池文件 30 个函数](#moves) · [旧测试去向](#old-tests) · [新测试入口](#new-tests) · [复核方法](#method)

**结论**　十二讲已直接链接全部 98 个改动文件。按固定版本重新生成差异，逐文件比对离线页中的两侧源码及零上下文差异块，741 块均一致。下文给出每块的两侧行号。讲义按职责解释主线，未逐行讲解每一行。测试场景的等价性仍有待验证。

比较 [master 86e4ccd5](https://gitcode.com/Ascend/memfabric_hybrid/tree/86e4ccd57361c54b5b8848861658b47199ed28c2) 和 [PR c27a073a](https://gitcode.com/nbbb24/memfabric_hybrid/tree/c27a073aba62ace9dae209524b3b4f52b2ee469a)。[GitCode 在线差异](https://gitcode.com/Ascend/memfabric_hybrid/pull/1949/diffs) 会随推送变化。这里固定两个提交。

| 范围 | 新增文件 | 修改文件 | 删除文件 | 加行 | 减行 | 差异块 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 实现和声明 | 2 | 49 | 26 | 2656 | 8555 | 530 |
| 单测和桩 | 0 | 18 | 3 | 1289 | 2339 | 211 |
| 合计 | 2 | 67 | 29 | 3945 | 10894 | 741 |

### 讲义补齐了什么

按正文中指向源码文件和行号的 GitCode 链接去重。前八讲直接指向 31 个文件，前十一讲累计 49 个，第十二讲补齐另外 49 个。头文件和实现文件分别计数。早先在正文中提到概念但没有链接的文件不提前计入。讲到的上下文文件如 `hybm_compose_data_op.cpp`、`smem_bm.cpp` 在这两个版本间没改动，不计入 98 个文件。

### 评审时优先拿哪几条证据

| 要回答的问题 | 已定位的证据 | 仍需验收 |
| --- | --- | --- |
| 相同 rank 重新加入会串到旧实例吗 | F97 的请求号、超时及旧描述测试，F77 的旧 ESTABLISH 过滤 | 两节点连续退出再加入，旧任务迟到，新池数据校验，检查其他 peer 是否仍可访问 |
| 整批失败意味着一个字节也没写吗 | F85 第二张卡失败后尝试同步首卡，F82 对照有效范围和空洞 | 注入提交中途失败，记录已提交项、目标数据和重试行为。分别观察提交前拒绝和部分完成 |
| 设备等待或清理失败还能复用资源吗 | F86、F87 区分卡与打开代次，F88 检查 QP 引用 | 注入等待、注销、关闭失败，观察是否错误报告完成或过早释放后备内存 |
| 旧融合用户会受影响吗 | F85 的公共 HCOM，F94、F95 的端口与标签，F97 的立即回复 | 无独立角色时做并发建链、断链、重入，检查同 IP 多 rank、端口冲突和共享设备引用 |

<a id="index"></a>

## 1　按 Git 路径顺序定位文件

编号和[离线源码对照页](./PR1949.html)相同。点击编号进入该文件的原职责、变化、关联文件和差异块。讲次按源码链接出现位置标记，某讲可能只引用其中一个函数。旧文件看 master，新文件看 PR。

| 编号 | 文件 | 变化 | 加 / 减 | 块 | 讲次 |
| --- | --- | --- | ---: | ---: | --- |
| [F01](#f1) | `hybm_define.h` | 修改 | 0 / 2 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F02](#f2) | `hybm_host_shm_util.cpp` | 修改 | 150 / 0 | 3 | [2](./standalone-fusion-lectures.md#lesson-2)、[3](./standalone-fusion-lectures.md#lesson-3)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F03](#f3) | `hybm_host_shm_util.h` | 修改 | 12 / 0 | 2 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F04](#f4) | `hybm_data_op_device_urma.cpp` | 修改 | 3 / 16 | 6 | [10](./standalone-fusion-lectures.md#lesson-10) |
| [F05](#f5) | `hybm_data_op_host_rdma.cpp` | 修改 | 7 / 3 | 2 | [10](./standalone-fusion-lectures.md#lesson-10)、[11](./standalone-fusion-lectures.md#lesson-11) |
| [F06](#f6) | `hybm_data_op_host_rdma.h` | 修改 | 2 / 2 | 2 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F07](#f7) | `hybm_copy_group_classifier.cpp` | 修改 | 21 / 29 | 5 | [10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F08](#f8) | `hybm_copy_group_classifier.h` | 修改 | 3 / 10 | 5 | [10](./standalone-fusion-lectures.md#lesson-10) |
| [F09](#f9) | `hybm_entity_default.cpp` | 修改 | 173 / 687 | 88 | [1](./standalone-fusion-lectures.md#lesson-1)、[2](./standalone-fusion-lectures.md#lesson-2)、[3](./standalone-fusion-lectures.md#lesson-3)、[4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9)、[10](./standalone-fusion-lectures.md#lesson-10)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F10](#f10) | `hybm_entity_default.h` | 修改 | 8 / 34 | 12 | [5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7) |
| [F11](#f11) | `hybm_big_mem_entry.cpp` | 修改 | 0 / 11 | 1 | [2](./standalone-fusion-lectures.md#lesson-2)、[3](./standalone-fusion-lectures.md#lesson-3)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[9](./standalone-fusion-lectures.md#lesson-9) |
| [F12](#f12) | `hybm_conn_based_provider.cpp` | 删除 | 0 / 862 | 1 | [2](./standalone-fusion-lectures.md#lesson-2)、[3](./standalone-fusion-lectures.md#lesson-3)、[7](./standalone-fusion-lectures.md#lesson-7)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F13](#f13) | `hybm_conn_based_segment.cpp` | 修改 | 554 / 99 | 18 | [2](./standalone-fusion-lectures.md#lesson-2)、[3](./standalone-fusion-lectures.md#lesson-3)、[4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[9](./standalone-fusion-lectures.md#lesson-9)、[10](./standalone-fusion-lectures.md#lesson-10)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F14](#f14) | `hybm_conn_based_segment.h` | 修改 | 23 / 38 | 14 | [2](./standalone-fusion-lectures.md#lesson-2)、[3](./standalone-fusion-lectures.md#lesson-3)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[10](./standalone-fusion-lectures.md#lesson-10) |
| [F15](#f15) | `hybm_host_shm_segment.cpp` | 修改 | 13 / 137 | 14 | [3](./standalone-fusion-lectures.md#lesson-3) |
| [F16](#f16) | `hybm_host_shm_segment.h` | 修改 | 0 / 1 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F17](#f17) | `hybm_mem_common.h` | 修改 | 0 / 1 | 1 | [2](./standalone-fusion-lectures.md#lesson-2) |
| [F18](#f18) | `hybm_mem_segment.h` | 修改 | 2 / 2 | 2 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F19](#f19) | `device_kernel_helper.h` | 修改 | 5 / 1 | 2 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F20](#f20) | `hybm_transport_common.h` | 修改 | 6 / 6 | 5 | [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7) |
| [F21](#f21) | `provider_control_io.cpp` | 删除 | 0 / 211 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F22](#f22) | `provider_control_io.h` | 删除 | 0 / 38 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F23](#f23) | `provider_device_context.h` | 删除 | 0 / 88 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F24](#f24) | `provider_service.h` | 删除 | 0 / 38 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F25](#f25) | `hybm_urma_eid_query.cpp` | 修改 | 7 / 1 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F26](#f26) | `compose_transport_manager.cpp` | 修改 | 149 / 92 | 40 | [1](./standalone-fusion-lectures.md#lesson-1)、[2](./standalone-fusion-lectures.md#lesson-2)、[4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F27](#f27) | `compose_transport_manager.h` | 修改 | 17 / 10 | 4 | [4](./standalone-fusion-lectures.md#lesson-4) |
| [F28](#f28) | `multi_device_transport_manager.cpp` | 新增 | 594 / 0 | 1 | [1](./standalone-fusion-lectures.md#lesson-1)、[2](./standalone-fusion-lectures.md#lesson-2)、[4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9)、[10](./standalone-fusion-lectures.md#lesson-10)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F29](#f29) | `multi_device_transport_manager.h` | 新增 | 93 / 0 | 1 | [4](./standalone-fusion-lectures.md#lesson-4)、[8](./standalone-fusion-lectures.md#lesson-8) |
| [F30](#f30) | `device_rdma_aicpu_transport_manager.cpp` | 修改 | 55 / 105 | 28 | [10](./standalone-fusion-lectures.md#lesson-10) |
| [F31](#f31) | `device_rdma_aicpu_transport_manager.h` | 修改 | 9 / 7 | 5 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F32](#f32) | `device_rdma_hcomm_transport_manager.cpp` | 修改 | 45 / 8 | 8 | [9](./standalone-fusion-lectures.md#lesson-9)、[10](./standalone-fusion-lectures.md#lesson-10) |
| [F33](#f33) | `device_rdma_hcomm_transport_manager.h` | 修改 | 2 / 0 | 2 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F34](#f34) | `device_rdma_transport_manager.cpp` | 修改 | 289 / 161 | 81 | [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F35](#f35) | `device_rdma_transport_manager.h` | 修改 | 16 / 10 | 12 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F36](#f36) | `rdma_provider_completion.cpp` | 删除 | 0 / 390 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F37](#f37) | `rdma_provider_completion.h` | 删除 | 0 / 96 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F38](#f38) | `rdma_provider_control_server.cpp` | 删除 | 0 / 464 | 1 | [8](./standalone-fusion-lectures.md#lesson-8) |
| [F39](#f39) | `rdma_provider_control_server.h` | 删除 | 0 / 95 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F40](#f40) | `rdma_provider_device.cpp` | 删除 | 0 / 783 | 1 | [4](./standalone-fusion-lectures.md#lesson-4) |
| [F41](#f41) | `rdma_provider_device.h` | 删除 | 0 / 85 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F42](#f42) | `rdma_provider_link.h` | 删除 | 0 / 126 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F43](#f43) | `rdma_proxy_transport_manager.cpp` | 删除 | 0 / 1195 | 1 | [1](./standalone-fusion-lectures.md#lesson-1)、[8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9) |
| [F44](#f44) | `rdma_proxy_transport_manager.h` | 删除 | 0 / 169 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F45](#f45) | `device_urma_transport_manager.cpp` | 修改 | 48 / 143 | 30 | [8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F46](#f46) | `device_urma_transport_manager.h` | 修改 | 4 / 19 | 10 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F47](#f47) | `urma_topo_manager.cpp` | 修改 | 1 / 1 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F48](#f48) | `urma_topo_manager.h` | 修改 | 6 / 1 | 2 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F49](#f49) | `urma_provider_control_server.cpp` | 删除 | 0 / 639 | 1 | [8](./standalone-fusion-lectures.md#lesson-8) |
| [F50](#f50) | `urma_provider_control_server.h` | 删除 | 0 / 111 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F51](#f51) | `urma_provider_device.cpp` | 删除 | 0 / 121 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F52](#f52) | `urma_provider_device.h` | 删除 | 0 / 64 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F53](#f53) | `urma_provider_protocol.cpp` | 删除 | 0 / 147 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F54](#f54) | `urma_provider_protocol.h` | 删除 | 0 / 34 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F55](#f55) | `urma_proxy_transport_manager.cpp` | 删除 | 0 / 523 | 1 | [9](./standalone-fusion-lectures.md#lesson-9) |
| [F56](#f56) | `urma_proxy_transport_manager.h` | 删除 | 0 / 89 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F57](#f57) | `host_hcom_transport_manager.cpp` | 修改 | 158 / 24 | 22 | [9](./standalone-fusion-lectures.md#lesson-9)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F58](#f58) | `host_hcom_transport_manager.h` | 修改 | 18 / 0 | 4 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F59](#f59) | `host_rdma_provider_service.cpp` | 删除 | 0 / 92 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F60](#f60) | `host_rdma_provider_service.h` | 删除 | 0 / 39 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F61](#f61) | `standalone_host_rdma_transport_manager.cpp` | 删除 | 0 / 218 | 1 | [9](./standalone-fusion-lectures.md#lesson-9) |
| [F62](#f62) | `standalone_host_rdma_transport_manager.h` | 删除 | 0 / 49 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F63](#f63) | `hybm_transport_manager.h` | 修改 | 13 / 0 | 2 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F64](#f64) | `device_qp_manager.cpp` | 修改 | 12 / 0 | 1 | [9](./standalone-fusion-lectures.md#lesson-9) |
| [F65](#f65) | `device_qp_manager.h` | 修改 | 1 / 0 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F66](#f66) | `joinable_ranks_qp_manager.cpp` | 修改 | 5 / 8 | 6 | [7](./standalone-fusion-lectures.md#lesson-7)、[9](./standalone-fusion-lectures.md#lesson-9) |
| [F67](#f67) | `hybm_stream_manager.cpp` | 修改 | 20 / 15 | 13 | [10](./standalone-fusion-lectures.md#lesson-10) |
| [F68](#f68) | `hybm_stream_manager.h` | 修改 | 1 / 1 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F69](#f69) | `dl_hccp_api.cpp` | 修改 | 2 / 18 | 4 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F70](#f70) | `dl_hccp_api.h` | 修改 | 0 / 31 | 4 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F71](#f71) | `smem_group_manager_def.h` | 修改 | 1 / 0 | 1 | [6](./standalone-fusion-lectures.md#lesson-6) |
| [F72](#f72) | `smem_group_manager_server.cpp` | 修改 | 85 / 47 | 24 | [6](./standalone-fusion-lectures.md#lesson-6)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F73](#f73) | `smem_group_manager_server.h` | 修改 | 7 / 1 | 3 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F74](#f74) | `smem_message_packer.cpp` | 修改 | 4 / 0 | 2 | [6](./standalone-fusion-lectures.md#lesson-6) |
| [F75](#f75) | `smem_tcp_config_store_server.cpp` | 修改 | 2 / 1 | 1 | [6](./standalone-fusion-lectures.md#lesson-6)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F76](#f76) | `smem_tcp_config_store_server.h` | 修改 | 2 / 1 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F77](#f77) | `smem_bm_entry.cpp` | 修改 | 8 / 5 | 4 | [1](./standalone-fusion-lectures.md#lesson-1)、[2](./standalone-fusion-lectures.md#lesson-2)、[3](./standalone-fusion-lectures.md#lesson-3)、[4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[6](./standalone-fusion-lectures.md#lesson-6)、[7](./standalone-fusion-lectures.md#lesson-7)、[9](./standalone-fusion-lectures.md#lesson-9)、[10](./standalone-fusion-lectures.md#lesson-10)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F78](#f78) | `dcmi_stub.cpp` | 修改 | 26 / 5 | 6 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F79](#f79) | `hybm_compose_data_op_test.cpp` | 修改 | 9 / 3 | 3 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F80](#f80) | `hybm_data_op_host_rdma_test.cpp` | 修改 | 8 / 2 | 2 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F81](#f81) | `hybm_copy_group_classifier_test.cpp` | 修改 | 31 / 71 | 15 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F82](#f82) | `hybm_entity_default_test.cpp` | 修改 | 224 / 109 | 29 | [2](./standalone-fusion-lectures.md#lesson-2)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F83](#f83) | `hybm_entry_test.cpp` | 修改 | 2 / 2 | 2 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F84](#f84) | `hybm_conn_based_segment_test.cpp` | 修改 | 133 / 87 | 35 | [3](./standalone-fusion-lectures.md#lesson-3) |
| [F85](#f85) | `compose_transport_manager_test.cpp` | 修改 | 304 / 14 | 15 | [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F86](#f86) | `device_rdma_aicpu_transport_manager_test.cpp` | 修改 | 39 / 28 | 20 | [10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F87](#f87) | `device_rdma_hcomm_transport_manager_test.cpp` | 修改 | 48 / 0 | 2 | [10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F88](#f88) | `device_rdma_transport_manager_test.cpp` | 修改 | 181 / 576 | 27 | [9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F89](#f89) | `provider_rdma_path_test.cpp` | 删除 | 0 / 433 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F90](#f90) | `rdma_provider_completion_test.cpp` | 删除 | 0 / 440 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F91](#f91) | `device_urma_transport_manager_test.cpp` | 修改 | 58 / 101 | 16 | [8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F92](#f92) | `provider_urma_path_test.cpp` | 删除 | 0 / 411 | 1 | [12](./standalone-fusion-lectures.md#lesson-12) |
| [F93](#f93) | `host_hcom_transport_manager_test.cpp` | 修改 | 56 / 38 | 23 | [9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F94](#f94) | `fixed_ranks_qp_manager_test.cpp` | 修改 | 20 / 0 | 1 | [9](./standalone-fusion-lectures.md#lesson-9) |
| [F95](#f95) | `joinable_ranks_qp_manager_test.cpp` | 修改 | 20 / 4 | 2 | [9](./standalone-fusion-lectures.md#lesson-9) |
| [F96](#f96) | `smem_bm_test.cpp` | 修改 | 37 / 11 | 3 | [10](./standalone-fusion-lectures.md#lesson-10) |
| [F97](#f97) | `test_group_manager.cpp` | 修改 | 81 / 4 | 5 | [6](./standalone-fusion-lectures.md#lesson-6)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F98](#f98) | `mf_net_test.cpp` | 修改 | 12 / 0 | 2 | [12](./standalone-fusion-lectures.md#lesson-12) |

<a id="moves"></a>

## 2　原 hybm_conn_based_provider.cpp 的 30 个函数

这里专门回答“直接搬过去了，还是改了名”。比较提取出的函数定义文本，7 个原样、14 个同名调整、9 个合并或替换。合并项给出最相关的新入口，同一新入口可以承接几个旧函数。相同源码的上下文也可能变化。

| 原函数 | 当前入口 | 判定 | 阅读要点 |
| --- | --- | --- | --- |
| [ReleaseProviderMapping](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L57) | [ReleaseProviderMapping](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L811) | 原样 | 恢复保留地址或释放映射。 |
| [GetProviderShmFilePath](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L76) | [GetProviderShmFilePath](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L830) | 同名调整 | 复用目录选择，保留池路径的身份信息。 |
| [OpenProviderShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L86) | [OpenProviderShm](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L840) | 同名调整 | 提取元数据读取，减少文件与 memfd 的重复检查。 |
| [GetProviderMemfdPath](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L123) | [HostShmPool::MemfdPath](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L136) | 合并或替换 | 路径拼接改为接受 pid 和 fd，复用同一工具。 |
| [OpenProviderMemfd](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L129) | [OpenProviderMemfd](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L872) | 同名调整 | 路径拼接和元数据检查转入公共逻辑。 |
| [OpenProviderShmWithRetry](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L161) | [OpenLocalProviderPool](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L879) | 合并或替换 | 重试和普通文件、大页文件的选择收进一个循环。 |
| [OpenLocalProviderShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L193) | [OpenLocalProviderPool](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L879) | 合并或替换 | 合并两类后备路径的选择。 |
| [OpenLocalProviderPool](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L230) | [OpenLocalProviderPool](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L879) | 同名调整 | 文件和 memfd 的选择与重试在这里汇合。 |
| [GetLocalProviderPoolPath](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L238) | [GetLocalProviderPoolPath](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L908) | 同名调整 | 调用共享路径工具。 |
| [UnlinkProviderShmFile](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L247) | [UnlinkProviderShmFile](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L917) | 原样 | 只由拥有者清理池文件。 |
| [MapProviderShmAt](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L259) | [MapLocalProviderShmInternal](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1116) | 合并或替换 | 导入方直接调用 mmap，创建方则走 HostShmPool::Map。 |
| [TryLocalUrmaBatch](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L270) | [TryLocalUrmaBatch](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L929) | 同名调整 | 保留本机 URMA 接管语义，角色判断改为直接读取 clusterRole_。 |
| [UnmapLocalProviderRegionAsReserved](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L322) | [UnmapLocalProviderRegionAsReserved](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L981) | 原样 | 解除本地注册并恢复地址预留。 |
| [CloseImportedShmFd](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L347) | [CloseImportedShmFd](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1006) | 原样 | 关闭导入方持有的描述符。 |
| [TeardownLocalProviderShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L356) | [TeardownLocalProviderShm](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1015) | 原样 | 统一清理本地映射状态。 |
| [PreOpenLocalProviderShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L369) | [PreOpenLocalProviderShm](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1028) | 同名调整 | 锁外预打开，避免文件等待阻塞地址分类。 |
| [ProviderShmFile](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L386) | [ProviderShmFile](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1045) | 原样 | 未消费的描述符随对象清理。 |
| [ImportHostProvider](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L396) | [ImportHostProvider](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1055) | 同名调整 | 重复导入先比较描述，必要时重建同机映射。 |
| [VerifyMappedProviderShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L456) | [VerifyMappedProviderShm](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1093) | 原样 | 设备号、inode 和映射长度共同判断是否仍是同一池。 |
| [MapLocalProviderShmInternal](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L479) | [MapLocalProviderShmInternal](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1116) | 同名调整 | 入口已校验窗口基址，映射处校验切片长度并登记 VA。 |
| [RegisterLocalShmForUrma](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L549) | [RegisterLocalShmForUrma](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1174) | 同名调整 | 按逻辑设备号注册，错误带入具体参数。 |
| [ClassifyGvaLocked](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L570) | [ClassifyGvaLocked](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1203) | 同名调整 | 区分映射长度和有效切片，返回类别及 rank。 |
| [GetAddressScope](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L618) | [GetAddressInfo](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1229) | 合并或替换 | 除了地址类别，同时返回 rank，入参增加传输长度。 |
| [ClassifyGvaBatch](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L626) | [ClassifyGvaBatch](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1235) | 同名调整 | 持共享锁检查源和目的，缓存命中也要校验长度。 |
| [OpenAndLockLocalShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L683) | [HostShmPool::CreateFile](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L160) | 合并或替换 | 把独占创建和加锁放在同一条路径。 |
| [CleanupStaleLocalShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L702) | [HostShmPool::CreateFile](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L160) | 合并或替换 | 尝试加锁确认旧文件可回收，清理后重试。 |
| [MapInterleavedProviderShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L727) | [HostShmPool::Map](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L230) | 合并或替换 | 原交织映射增加开关，成为两种部署共享的映射操作。 |
| [AcquireProviderShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L769) | [AcquireProviderShm](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1264) | 同名调整 | 保留目录锁，把文件创建和回收交给共享工具。 |
| [CreateProviderMemfd](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L793) | [HostShmPool::TryMapMemfd](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L213) | 合并或替换 | 工具返回文件描述符，段负责记录归属和导出信息。 |
| [MapProviderShm](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L820) | [MapProviderShm](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L1282) | 同名调整 | 保留选择与归属，映射实现由工具提供。 |

<a id="old-tests"></a>

## 3　旧测试全名的去向

统计 21 个变更测试或桩文件，按 `套件名.方法名` 比较 TEST、TEST_F 和 TEST_P 定义。旧侧独有 65 个全名，其中 31 个来自整文件删除，34 个来自保留文件。后者包含 6 个 HCOM 测试套件变更。新侧独有 49 个全名。两组数字均包含改名，不能相减得出行为覆盖率。未改名但修改断言的用例也要看第 5 节。

“相关”给出可继续查的证据，只能说明指定环节。旧对象退出表示该对象专属的检查前提已变化。待验表示还不能从所列证据推导同一行为得到保证。

### [F89](#f89)　provider_rdma_path_test.cpp　共 9 项

| 旧测试 | 检查重点与边界 | 相关入口 |
| --- | --- | --- |
| [ProviderRdmaPathTest.HandshakeUsesProxyGvaAndReconnectsSameRankTwice](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp#L217) | 相关。新旧成员描述有区分。连续两次重入并写入有效 GVA 待验 | [F97 L883](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L883) |
| [ProviderRdmaPathTest.NewHandshakeSkipsDownPortAndRejectsWhenNoActivePort](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp#L248) | 待验。设备端口全失效与单口失效时分别检查选卡 | [F35 L50](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L50) |
| [ProviderRdmaPathTest.PortQueryFailureSkipsOnlyTheAffectedDevice](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp#L287) | 待验。RDMA 端口状态查询单卡失败不能靠 URMA 桩证明 | [F69 L125](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.cpp#L125) |
| [ProviderRdmaPathTest.AsyncAndBatchTransfersWaitOncePerSubmissionGroup](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp#L305) | 相关。多卡部分失败同步一次。异步成功路径每组等待次数另验 | [F85 L2116](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2116) |
| [ProviderRdmaPathTest.InvalidRangesAreRejectedBeforeSubmittingAnyWr](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp#L332) | 相关。跨尾部不能归本地。所有越界提交前无 WR 待验 | [F82 L1275](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1275) |
| [ProviderRdmaPathTest.TransferFailureInvalidatesOnlyFailedLink](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp#L358) | 待验。故障只影响目标链路，其他 rank 应继续可写 | [F88 L553](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L553) |
| [ProviderRdmaPathTest.FailedQpRemovalRetainsResourcesAndSuppressesLinkReadiness](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp#L376) | 待验。QP 删除失败时的资源保留和就绪状态需联合验证 | [F88 L531](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L531) |
| [ProviderRdmaPathTest.ChangedProviderDescriptionInvalidatesCachedLink](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp#L393) | 相关。ESTABLISH 校验最近 ADD 描述，缓存失效另验 | [F77 L1034](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1034) |
| [ProviderRdmaPathTest.ProviderRejectsUnregisteredPoolAndStaleHandshake](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp#L413) | 旧握手退出。新端点与 Key 拒绝截断，不等于覆盖未注册池 | [F85 L2201](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2201) |

### [F90](#f90)　rdma_provider_completion_test.cpp　共 14 项

| 旧测试 | 检查重点与边界 | 相关入口 |
| --- | --- | --- |
| [ProviderRdmaCompletionTest.SignalPublishesOneAndUnregistersBeforeFree](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L265) | 旧信号对象退出。核对现行注册资源与后备内存的释放顺序 | [F9 L1844](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1844) |
| [ProviderRdmaCompletionTest.SignalAllocationFailureDoesNotRegisterOrFree](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L276) | 旧信号分配入口退出。另查申请失败后是否重复释放 | [F88 L920](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L920) |
| [ProviderRdmaCompletionTest.SignalRegistrationFailureReleasesAllocation](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L285) | 旧信号注册入口退出。相关通知缓冲初始化失败路径 | [F88 L920](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L920) |
| [ProviderRdmaCompletionTest.FailedDeregistrationRetainsSignalUntilRetry](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L294) | 待验。信号注销失败保留与重试。多卡注销只说明相邻场景 | [F85 L2014](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2014) |
| [ProviderRdmaCompletionTest.EachQpUsesItsOwnNotifyAndStreamWithoutPollingCq](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L307) | 待验。同卡多个 QP 的通知和流隔离。跨卡隔离粒度不同 | [F86 L647](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L647) |
| [ProviderRdmaCompletionTest.OffsetFallbackUsesExplicitLogicDevice](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L322) | 相关。Hcomm 完成流按逻辑设备取得，旧 offset 分支已变化 | [F87 L879](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager_test.cpp#L879) |
| [ProviderRdmaCompletionTest.InitializationFailureCleansPrivateResources](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L331) | 旧初始化对象退出。另查现行通知资源清理 | [F88 L920](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L920) |
| [ProviderRdmaCompletionTest.NotifyCreationFailureClosesStream](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L340) | 待验。创建通知失败后是否关闭已打开的流 | [F88 L920](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L920) |
| [ProviderRdmaCompletionTest.FailedWaitCannotReuseNotifyAndFailedStreamDestroyPreservesIt](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L349) | 待验。等待失败后不得复用通知，流销毁失败时保持所有权 | [F88 L958](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L958) |
| [ProviderRdmaCompletionTest.FailedNotifyDestructionRetainsItWithoutDestroyingStreamTwice](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L367) | 待验。通知销毁失败重试时防止二次销毁流 | [F83 L164](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entry_test.cpp#L164) |
| [ProviderRdmaCompletionTest.OwnedNativeStreamOrdersDoorbellsBeforeNotifyWithoutRuntimeWait](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L381) | 待验。原生流 doorbell 与通知先后，跨设备批次隔离仅为相关证据 | [F86 L647](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L647) |
| [ProviderRdmaCompletionTest.FailedNativeWaitCannotSucceedOrReuseCompletion](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L405) | 待验。原生等待失败后的结果传播及后续复用 | [F88 L958](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L958) |
| [ProviderRdmaCompletionTest.FailedNativeCleanupRetainsNotifyUntilStreamReleased](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L418) | 待验。原生流未释放时保持通知资源有效 | [F88 L920](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L920) |
| [ProviderRdmaCompletionTest.NativeInitializationFailureDoesNotAllocateNotify](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L431) | 旧初始化路径退出。新后端初始化失败时检查分配次数 | [F88 L920](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L920) |

### [F92](#f92)　provider_urma_path_test.cpp　共 8 项

| 旧测试 | 检查重点与边界 | 相关入口 |
| --- | --- | --- |
| [ProviderUrmaPathTest.RealControlHandshakeKeepsDeviceChannelPortIndependentOfTcpPort](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L244) | 旧控制握手退出。新端口由双方按服务端 rank 推导 | [F91 L5360](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5360) |
| [ProviderUrmaPathTest.SameRankRejoinsTwiceWithoutDrainingSurvivingRank](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L274) | 待验。连续重入两次且存活 rank 无需排空。旧描述测试仅为局部证据 | [F97 L883](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L883) |
| [ProviderUrmaPathTest.ReconnectsAfterPeerControlSocketCloses](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L293) | 私有连接退出。现经 GM 的链路报告发现故障，恢复后读写另验 | [F97 L1182](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L1182) |
| [ProviderUrmaPathTest.IncompatibleEndpointAndMalformedPoolOfferNeverExposeLink](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L315) | 相关。要求唯一互配，损坏 Key 还需结合 F85 | [F91 L5334](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5334) |
| [ProviderUrmaPathTest.FailedPrepareCleansUpAndAllowsFreshHandshake](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L332) | 相关。准备失败保留旧路由，新通道能否再次正常打开另验 | [F85 L2072](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2072) |
| [ProviderUrmaPathTest.FailedRankCleanupIsRetriedBeforeClosingDevice](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L347) | 待验。rank 清理失败重试与 Close 的先后 | [F91 L5189](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5189) |
| [ProviderUrmaPathTest.ProviderRegistrationAndPrepareRejectInvalidState](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L366) | 相关。实体和 Key 的准备顺序有检查，异常状态矩阵仍需验证 | [F82 L1513](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1513) |
| [ProviderUrmaPathTest.RemovalGenerationRejectsAnEarlierAcceptedHandshake](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L388) | 相关。旧 ESTABLISH 过滤有条件，晚到的各类任务仍需联合验 | [F77 L1034](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L1034) |

### [F82](#f82)　hybm_entity_default_test.cpp　共 3 项

| 旧测试 | 检查重点与边界 | 相关入口 |
| --- | --- | --- |
| [HybmEntityDefaultTest.ProviderStartFailureReleasesOnlyAfterCleanupCompletes](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L664) | 旧服务启动入口退出。关闭失败时保留已注册后备，仍需验失败后释放时机 | [F9 L1844](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1844) |
| [HybmEntityDefaultTest.CopyData_TransScene_UsesLocateAddrAndRank](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L991) | 改查窗口解析。核对 Trans 场景的两端 rank | [F82 L944](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L944) |
| [HybmEntityDefaultTest.ImportForTransportManager_PrepareConnect_FirstTime](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1440) | 准备拆成端点与 Key 两步。关注零容量端不追加池 Key | [F82 L1513](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1513) |

### [F84](#f84)　hybm_conn_based_segment_test.cpp　共 1 项

| 旧测试 | 检查重点与边界 | 相关入口 |
| --- | --- | --- |
| [HybmConnBasedSegmentTest.ProviderMemfdPoolExportsProcHandleAndReleasesHugePages](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1204) | 扩展为按后备配置导出与释放。大页与文件两种环境要分别观察 | [F84 L1237](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1237) |

### [F85](#f85)　compose_transport_manager_test.cpp　共 1 项

| 旧测试 | 检查重点与边界 | 相关入口 |
| --- | --- | --- |
| [ComposeTransportManagerTest.HostRdmaProxyAndFusionSelectDifferentTransports](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1905) | 期望改变。两者共用 HCOM，再由独立开关区分 | [F85 L1910](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1910) |

### [F88](#f88)　device_rdma_transport_manager_test.cpp　共 18 项

| 旧测试 | 检查重点与边界 | 相关入口 |
| --- | --- | --- |
| [RdmaProxyTransportManagerTest.RegisteredHostMappingRemainsOwnedByCaller](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L54) | 相关。多卡 Close 只解除本方持有的映射，仍需检查单卡调用者所有权 | [F85 L2047](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2047) |
| [RdmaTransportManagerTest.WaitQpReadyNullQpManagerAndOkPath](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L596) | 相关。连接改为按目标等待，空管理器的原分支需单独核对 | [F88 L593](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L593) |
| [RdmaTransportManagerTest.RemoteIOReturnsErrorWhenNoQpAndWhenNoStreamAndShowsMissingPut](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1013) | 期望改变。无可用流时也应归还 QP 引用 | [F88 L1124](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1124) |
| [ProviderControlPortTest.RequiresACompleteDecimalPortInRange](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1032) | 旧控制端口十进制解析入口退出。新路径检查真实监听端口 | [F94 L340](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/wrapper/hccp/fixed_ranks_qp_manager_test.cpp#L340) |
| [ProviderControlPortTest.CommonRandomSelectionSkipsExcludedCandidates](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1042) | 选择工具的排除项和耗尽返回值移入工具测试 | [F98 L62](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/utils/mf_net_test.cpp#L62) |
| [ProviderControlPortTest.AutoSelectionSkipsReservedPorts](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1053) | 旧控制端口自动选择退出。保留候选跳过的局部证据 | [F98 L62](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/utils/mf_net_test.cpp#L62) |
| [ProviderControlUrlTest.RandomPortIsReachableAndExplicitPortDoesNotFallBack](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1068) | 旧控制 URL 退出。监听冲突的处理取决于当前 QP 实现 | [F94 L340](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/wrapper/hccp/fixed_ranks_qp_manager_test.cpp#L340) |
| [ProviderControlUrlTest.RequiresExplicitPortAndIpv4Host](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1088) | 旧 IPv4 控制 URL 解析入口退出，现看 GM 的成员信息 | [F72 L411](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L411) |
| [ProviderControlSocketTest.DistinguishesIdleFromPendingDataAndClosedPeer](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1104) | 旧控制 socket 探测退出。GM 周期检查的是数据链路 | [F72 L891](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L891) |
| [ProviderDeviceCleanupTest.OldProviderWireVersionIsRejectedBeforeCreatingQp](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1137) | 旧握手版本退出。新描述截断检查不能证明版本互通 | [F85 L2201](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2201) |
| [ProviderDeviceCleanupTest.PendingCleanupPreventsCreatingAnotherQp](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1158) | 待验。旧清理未完成时，新建 QP 是否被正确限制 | [F88 L531](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L531) |
| [ProviderDeviceCleanupTest.FailedQpCleanupIsNotRetriedByCloseOrOtherInstances](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1173) | 待验。QP 删除失败后关闭与跨实例重试的所有权 | [F88 L531](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L531) |
| [ProviderDeviceHcclBootstrapTest.HcclFirstBootstrapsAndBorrowsRdevWithoutDeinitializingIt](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1271) | 相关。现看进程级 HCCP 生命周期，仍需验与已有 HCCL 共存 | [F88 L793](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L793) |
| [ProviderDeviceHcclBootstrapTest.SuccessfulHcclBootstrapWithoutRdevStillFailsOpen](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1292) | 待验。已有运行环境但无可用 rdev 时如何处理失败 | [F88 L793](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L793) |
| [ProviderDeviceHcclBootstrapTest.BorrowedRdevWaitsForNotifyInsteadOfConsumingHcclCq](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1308) | 待验。借用设备时的完成通知及 CQ 消费隔离 | [F88 L761](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L761) |
| [ProviderDeviceHcclBootstrapTest.FailedCompletionCleanupBlocksOtherUsersOfTheSameContext](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1347) | 待验。完成资源未清时同一上下文能否被其他用户复用 | [F9 L1844](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1844) |
| [ProviderDeviceCleanupTest.OwnedRdevUsesNotifyAndPropagatesCompletionFailures](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1391) | 待验。自有设备的通知与完成错误传播，引用测试只能部分说明 | [F88 L1124](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1124) |
| [ProviderDeviceCleanupTest.ProviderQpUsesSameQosAsFused](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1508) | 待验。原生 QP 的 QoS 一致性不能用 Hcomm 通道 QoS 用例代替 | [F87 L1108](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager_test.cpp#L1108) |

### [F91](#f91)　device_urma_transport_manager_test.cpp　共 4 项

| 旧测试 | 检查重点与边界 | 相关入口 |
| --- | --- | --- |
| [DeviceUrmaTransportManagerTest.StandaloneChannelRoleAndPortIgnoreRankOrder](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5315) | 规则已变。双方按服务端 rank 计算相同端口 | [F91 L5360](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5360) |
| [DeviceUrmaTransportManagerTest.FusedChannelKeepsRankBasedRoleAndDefaultPort](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5335) | 待验。独立端口一致不能证明融合默认角色与端口未变 | [F91 L5360](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5360) |
| [DeviceUrmaTransportManagerTest.StandaloneOfferExchangesDefaultOrExplicitChannelPort](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5351) | 私有 offer 退出。新通道按服务端 rank 选端口 | [F91 L5360](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5360) |
| [DeviceUrmaTransportManagerTest.ProxyReopensAfterCloseWithoutOldProviderOptions](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5426) | 待验。重开不能沿用上次实例的端点或通道状态 | [F91 L5276](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5276) |

### [F93](#f93)　host_hcom_transport_manager_test.cpp　共 6 项

| 旧测试 | 检查重点与边界 | 相关入口 |
| --- | --- | --- |
| [StandaloneHostRdmaTransportManagerTest.LowerRankProxyUsesNativeHcomConnectWithPoolMr](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2124) | 方法名保留，测试套件变更。核对公共 HCOM 独立配置下的断言 | [F93 L2141](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2141) |
| [StandaloneHostRdmaTransportManagerTest.ProviderReportsNativeHcomChannelAndDoesNotDial](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2185) | 方法名保留，测试套件变更。核对公共 HCOM 独立配置下的断言 | [F93 L2202](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2202) |
| [StandaloneHostRdmaTransportManagerTest.ProviderRemovalKeepsLocalPoolRegistration](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2217) | 方法名保留，测试套件变更。核对公共 HCOM 独立配置下的断言 | [F93 L2234](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2234) |
| [StandaloneHostRdmaTransportManagerTest.ProviderExportsOnePoolKeyUntilTeardown](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2234) | 方法名保留，测试套件变更。核对公共 HCOM 独立配置下的断言 | [F93 L2252](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2252) |
| [StandaloneHostRdmaTransportManagerTest.BrokenCallbackBeforeConnectReturnsCannotPublishChannel](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2286) | 方法名保留，测试套件变更。核对公共 HCOM 独立配置下的断言 | [F93 L2303](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2303) |
| [StandaloneHostRdmaTransportManagerTest.ScalarTransfersSliceBuffersLargerThanFourGiB](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2322) | 方法名保留，测试套件变更。核对公共 HCOM 独立配置下的断言 | [F93 L2339](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2339) |

### [F96](#f96)　smem_bm_test.cpp　共 1 项

| 旧测试 | 检查重点与边界 | 相关入口 |
| --- | --- | --- |
| [SmemBmProviderCopyTest.AllowsSynchronousUrmaMigration](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/smem/smem_bm_test.cpp#L1358) | 方向范围扩至 Device RDMA 和 URMA，同步要求保留 | [F96 L1358](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/smem_bm_test.cpp#L1358) |

<a id="new-tests"></a>

## 4　新侧独有的 49 个测试全名

点击全名查看测试体。相同意图可能在新旧两张表同时出现。另有原名修改的用例，例如 F79 对本机优化返回错误、成功和空值的三次检查。

| 文件 | 新测试 | 文件阅读入口 |
| --- | --- | --- |
| [F82](#f82) | [HybmEntityDefaultTest.FusionUnmapContinuesAfterFailureButBatchKeepsImportState](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L867) | [2](./standalone-fusion-lectures.md#lesson-2)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F82](#f82) | [HybmEntityDefaultTest.CopyData_TransScene_ResolvesWindowRanks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L944) | [2](./standalone-fusion-lectures.md#lesson-2)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F82](#f82) | [HybmEntityDefaultTest.FusionSingleAndBatchKeepRankPairsAndOriginalIndices](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1232) | [2](./standalone-fusion-lectures.md#lesson-2)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F82](#f82) | [HybmEntityDefaultTest.ProxyBatchMatchesSingleCopyAcrossMappedPoolHolesAndRemoteRanks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1275) | [2](./standalone-fusion-lectures.md#lesson-2)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F82](#f82) | [HybmEntityDefaultTest.EntityImportPreparesBothPeersAndOnlyProviderAddsKeys](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1513) | [2](./standalone-fusion-lectures.md#lesson-2)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F82](#f82) | [HybmEntityDefaultTest.ProxyConnectsMappedLocalProviderOnlyForShmUrma](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1603) | [2](./standalone-fusion-lectures.md#lesson-2)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F84](#f84) | [HybmConnBasedSegmentTest.StandaloneSameNodeRdmaHonorsExplicitShm](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1106) | [3](./standalone-fusion-lectures.md#lesson-3) |
| [F84](#f84) | [HybmConnBasedSegmentTest.ProviderPoolExportsConfiguredBackingAndReleasesResources](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1237) | [3](./standalone-fusion-lectures.md#lesson-3) |
| [F85](#f85) | [ComposeTransportManagerTest.HostRdmaBothDeploymentsShareHcom](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1910) | [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F85](#f85) | [MultiDeviceTransportManagerTest.RegistrationUsesCardLocalDvaAndKeepsLiveMappings](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1971) | [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F85](#f85) | [MultiDeviceTransportManagerTest.FailedSecondRegistrationRollsBackOnlyAcquiredResources](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1997) | [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F85](#f85) | [MultiDeviceTransportManagerTest.FailedUnregisterRetriesOnlyOutstandingCard](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2014) | [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F85](#f85) | [MultiDeviceTransportManagerTest.DirectRegistrationSharesOnlyMatchingRegionsAndRetriesUnmap](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2027) | [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F85](#f85) | [MultiDeviceTransportManagerTest.CloseOnlyUnmapsCardOwnedMappings](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2047) | [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F85](#f85) | [MultiDeviceTransportManagerTest.RoutedOperationsKeepSingleCardStatusAndDoNotSwitchOnFailure](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2059) | [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F85](#f85) | [MultiDeviceTransportManagerTest.FailedSecondCardPrepareKeepsPreviousRoutesUntilRetry](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2072) | [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F85](#f85) | [MultiDeviceTransportManagerTest.BatchReturnsLocalAndUnregisteredIndicesFromBothCards](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2094) | [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F85](#f85) | [MultiDeviceTransportManagerTest.SecondCardBatchFailureSynchronizesFirstCardOnce](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2116) | [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F85](#f85) | [ComposeTransportManagerTest.BothPeersSelectSameCardPair](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2137) | [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F85](#f85) | [ComposeTransportManagerTest.SingleDeviceImportsMatchingCardAndKeys](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2164) | [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F85](#f85) | [ComposeTransportManagerTest.RejectsTruncatedMultiDeviceEndpointAndMemoryKey](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L2201) | [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F86](#f86) | [RdmaAicpuMockTest.SynchronizeDoesNotConsumePendingBatchOnAnotherDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L647) | [10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F87](#f87) | [DeviceRdmaHcommTransportManagerTest.SameThreadSynchronizesOnlyTheCurrentOpenGeneration](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager_test.cpp#L845) | [10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F87](#f87) | [DeviceRdmaHcommTransportManagerTest.CompletionStreamUsesTheTransportLogicalDevice](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager_test.cpp#L879) | [10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F88](#f88) | [RdmaTransportManagerTest.GetConnectedProtocolsChecksLiveQpAndReleasesReference](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L553) | [9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F88](#f88) | [RdmaTransportManagerTest.SameHostPoolCanUseDifferentDeviceMappings](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L577) | [9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F88](#f88) | [RdmaTransportManagerTest.ConnectRankWaitsForRequestedPeerEvenWithoutMemory](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L593) | [9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F88](#f88) | [RdmaTransportManagerTest.SharedRdevReleasedOnlyAfterLastOwner](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L761) | [9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F88](#f88) | [RdmaTransportManagerTest.StandaloneHccpUsesProcessServiceAndReleasesOnFailureAndLastClose](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L793) | [9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F88](#f88) | [RdmaTransportManagerTest.RemoteIOReleasesQpWhenStreamIsUnavailable](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1124) | [9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F91](#f91) | [DeviceUrmaEidTest.SelectsUniqueEndpointBetweenFailedQueries](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L1605) | [8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F91](#f91) | [DeviceUrmaEidTest.RejectsAllFailedOrAmbiguousQueries](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L1612) | [8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F91](#f91) | [DeviceUrmaTransportManagerTest.CardSelectionRequiresUniqueReciprocalEndpoint](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5334) | [8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F91](#f91) | [DeviceUrmaTransportManagerTest.StandalonePeersUseSamePortPerServerRank](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5360) | [8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F93](#f93) | [HcomTransportManagerTest.InvalidRankRejectsWholePrepareAndUpdateBeforeNicOrMrChanges](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L993) | [9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F93](#f93) | [HcomTransportManagerTest.LowerRankProxyUsesNativeHcomConnectWithPoolMr](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2141) | [9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F93](#f93) | [HcomTransportManagerTest.ProviderReportsNativeHcomChannelAndDoesNotDial](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2202) | [9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F93](#f93) | [HcomTransportManagerTest.ProviderRemovalKeepsLocalPoolRegistration](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2234) | [9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F93](#f93) | [HcomTransportManagerTest.ProviderExportsOnePoolKeyUntilTeardown](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2252) | [9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F93](#f93) | [HcomTransportManagerTest.BrokenCallbackBeforeConnectReturnsCannotPublishChannel](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2303) | [9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F93](#f93) | [HcomTransportManagerTest.ScalarTransfersSliceBuffersLargerThanFourGiB](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2339) | [9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F94](#f94) | [FixedRanksQpManagerTestTest.ReserveListenPortReturnsActualPortAfterConflict](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/wrapper/hccp/fixed_ranks_qp_manager_test.cpp#L340) | [9](./standalone-fusion-lectures.md#lesson-9) |
| [F95](#f95) | [JoinableRanksQpManagerTest.BmTagsMatchBothEndsAndSeparateSameIpRanksAndListeners](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/wrapper/hccp/joinable_ranks_qp_manager_test.cpp#L195) | [9](./standalone-fusion-lectures.md#lesson-9) |
| [F96](#f96) | [SmemBmProviderCopyTest.AllowsSynchronousDeviceMigration](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/smem_bm_test.cpp#L1358) | [10](./standalone-fusion-lectures.md#lesson-10) |
| [F96](#f96) | [SmemBmProviderCopyTest.AllowsSynchronousSdmaHostCopies](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/smem_bm_test.cpp#L1377) | [10](./standalone-fusion-lectures.md#lesson-10) |
| [F97](#f97) | [GroupManagerTest.StandaloneLeaveWaitsForMatchingRemovalOrTimeout](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L293) | [6](./standalone-fusion-lectures.md#lesson-6)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F97](#f97) | [GroupManagerTest.FusedLeaveRepliesWithoutWaitingForRemoval](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L326) | [6](./standalone-fusion-lectures.md#lesson-6)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F97](#f97) | [GmGroupManagerTest.CheckInUsesEntityExportBeforeSchedulingLinks](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L1032) | [6](./standalone-fusion-lectures.md#lesson-6)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12) |
| [F98](#f98) | [MfNetTest.RandomSelectionSkipsExcludedCandidates](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/utils/mf_net_test.cpp#L62) | [12](./standalone-fusion-lectures.md#lesson-12) |

<a id="files"></a>

## 5　全部 98 个文件的差异块

每个文件下按 Git 顺序列出零上下文差异块。左侧和右侧分别为两个固定提交的行号，链接跳到区间起点。空侧用横线表示。区间含首尾，纯插入或纯删除只计一块。文件名相同也请核对完整路径。关联编号可跳到承接实现、配套声明或验证用例。

<a id="f1"></a>

### F01　hybm_define.h

`src/hybm/csrc/common/hybm_define.h`

**修改**　+0 / −2　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

旧 BM 可用 HybmIsHostProviderSlice 识别专属切片。现在实体和内存段按普通 DRAM 描述导入，删去声明及实现。不要再从 magic 猜角色。

关联文件　[F17](#f17)　[F18](#f18)　[F13](#f13)　[F77](#f77)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 1 | [231–232](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/common/hybm_define.h#L231) | — |

<a id="f2"></a>

### F02　hybm_host_shm_util.cpp

`src/hybm/csrc/common/hybm_host_shm_util.cpp`

**修改**　+150 / −0　·　讲次 [2](./standalone-fusion-lectures.md#lesson-2)、[3](./standalone-fusion-lectures.md#lesson-3)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

共享内存工具原有大页探测和 memfd 创建。HostShmPool 现在统一文件创建、打开、映射和 NUMA 交织策略，供两种内存段调用。池归属和释放时机仍由段管理。

关联文件　[F12](#f12)　[F13](#f13)　[F15](#f15)　[F84](#f84)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 2 | — | [14–18](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L14) |
| 3 | — | [31–32](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L31) |
| 4 | — | [131–273](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.cpp#L131) |

<a id="f3"></a>

### F03　hybm_host_shm_util.h

`src/hybm/csrc/common/hybm_host_shm_util.h`

**修改**　+12 / −0　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

共享内存工具原有大页探测和 memfd 创建。HostShmPool 现在统一文件创建、打开、映射和 NUMA 交织策略，供两种内存段调用。池归属和释放时机仍由段管理。

关联文件　[F12](#f12)　[F13](#f13)　[F15](#f15)　[F84](#f84)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 5 | — | [16](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.h#L16) |
| 6 | — | [28–38](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/common/hybm_host_shm_util.h#L28) |

<a id="f4"></a>

### F04　hybm_data_op_device_urma.cpp

`src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp`

**修改**　+3 / −16　·　讲次 [10](./standalone-fusion-lectures.md#lesson-10)　·　[目录](#index)

URMA 以前识别 UrmaProxyTransportManager。现在通过传输接口询问当前线程未完成数，拷贝返回错误时辨别是否已经提交，避免过早归还交换缓冲。

关联文件　[F55](#f55)　[F63](#f63)　[F45](#f45)　[F28](#f28)　[F91](#f91)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 7 | [13](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L13) | — |
| 8 | [38–43](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L38) | — |
| 9 | [146–148](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L146) | [139](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L139) |
| 10 | [800–803](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L800) | — |
| 11 | [805](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L805) | [792](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L792) |
| 12 | [807](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L807) | [794](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_data_op_device_urma.cpp#L794) |

<a id="f5"></a>

### F05　hybm_data_op_host_rdma.cpp

`src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp`

**修改**　+7 / −3　·　讲次 [10](./standalone-fusion-lectures.md#lesson-10)、[11](./standalone-fusion-lectures.md#lesson-11)　·　[目录](#index)

Host RDMA 的保护对象由独立子类换成 HcomTransportManager，只有 IsStandalone() 成立才启用独立路径的保护。仍然依赖具体类型。

关联文件　[F61](#f61)　[F57](#f57)　[F80](#f80)　[F93](#f93)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 13 | [23](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L23) | [23](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L23) |
| 14 | [38–39](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L38) | [38–43](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.cpp#L38) |

<a id="f6"></a>

### F06　hybm_data_op_host_rdma.h

`src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.h`

**修改**　+2 / −2　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

Host RDMA 的保护对象由独立子类换成 HcomTransportManager，只有 IsStandalone() 成立才启用独立路径的保护。仍然依赖具体类型。

关联文件　[F61](#f61)　[F57](#f57)　[F80](#f80)　[F93](#f93)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 15 | [25](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.h#L25) | [25](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.h#L25) |
| 16 | [110](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.h#L110) | [110](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_data_op_host_rdma.h#L110) |

<a id="f7"></a>

### F07　hybm_copy_group_classifier.cpp

`src/hybm/csrc/entity/hybm_copy_group_classifier.cpp`

**修改**　+21 / −29　·　讲次 [10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

旧地址分类在多个位置解析窗口。现在 ClassifyCopyAddress 同时给出分组 rank 和本地可访问性。BuildCopyGroupMaps 复用这一规则，索引按原顺序进入对应组。

关联文件　[F09](#f9)　[F13](#f13)　[F81](#f81)　[F82](#f82)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 17 | [45](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L45) | [45](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L45) |
| 18 | [48–57](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L48) | [48–52](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L48) |
| 19 | [59–60](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L59) | [54–57](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L54) |
| 20 | [63–65](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L63) | [60–61](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L60) |
| 21 | [68–80](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L68) | [64–72](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_copy_group_classifier.cpp#L64) |

<a id="f8"></a>

### F08　hybm_copy_group_classifier.h

`src/hybm/csrc/entity/hybm_copy_group_classifier.h`

**修改**　+3 / −10　·　讲次 [10](./standalone-fusion-lectures.md#lesson-10)　·　[目录](#index)

旧地址分类在多个位置解析窗口。现在 ClassifyCopyAddress 同时给出分组 rank 和本地可访问性。BuildCopyGroupMaps 复用这一规则，索引按原顺序进入对应组。

关联文件　[F09](#f9)　[F13](#f13)　[F81](#f81)　[F82](#f82)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 22 | [46](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_copy_group_classifier.h#L46) | — |
| 23 | [49](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_copy_group_classifier.h#L49) | — |
| 24 | [51](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_copy_group_classifier.h#L51) | — |
| 25 | [60–62](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_copy_group_classifier.h#L60) | [57](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_copy_group_classifier.h#L57) |
| 26 | [65–68](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_copy_group_classifier.h#L65) | [60–61](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_copy_group_classifier.h#L60) |

<a id="f9"></a>

### F09　hybm_entity_default.cpp

`src/hybm/csrc/entity/hybm_entity_default.cpp`

**修改**　+173 / −687　·　讲次 [1](./standalone-fusion-lectures.md#lesson-1)、[2](./standalone-fusion-lectures.md#lesson-2)、[3](./standalone-fusion-lectures.md#lesson-3)、[4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9)、[10](./standalone-fusion-lectures.md#lesson-10)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

旧 Entity 创建 Provider 服务、准备专属对端并直调 URMA 迁移。现在创建通用 Transport，分两次导入，按内存段提供的可达性传给 DataOperator。InitDataOperator 在内存预留前按配置识别 A5 Proxy。

关联文件　[F77](#f77)　[F13](#f13)　[F26](#f26)　[F28](#f28)　[F07](#f7)　[F82](#f82)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 27 | [31–36](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L31) | — |
| 28 | [49](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L49) | — |
| 29 | [205–223](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L205) | — |
| 30 | [239–255](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L239) | — |
| 31 | [305–314](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L305) | [262](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L262) |
| 32 | [428](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L428) | [376](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L376) |
| 33 | [499–501](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L499) | [447](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L447) |
| 34 | [503–512](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L503) | [449–459](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L449) |
| 35 | [514](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L514) | — |
| 36 | [519–533](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L519) | — |
| 37 | [587](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L587) | — |
| 38 | [589–597](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L589) | [519](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L519) |
| 39 | — | [528–530](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L528) |
| 40 | [609](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L609) | [534](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L534) |
| 41 | — | [571–574](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L571) |
| 42 | [660–661](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L660) | — |
| 43 | [713](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L713) | [640](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L640) |
| 44 | [733](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L733) | [660](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L660) |
| 45 | [813–840](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L813) | — |
| 46 | [869–877](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L869) | — |
| 47 | [885](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L885) | [775](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L775) |
| 48 | [933–936](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L933) | — |
| 49 | [945–947](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L945) | [831–832](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L831) |
| 50 | [949–950](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L949) | [834–835](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L834) |
| 51 | [968–1097](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L968) | [853](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L853) |
| 52 | — | [882](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L882) |
| 53 | [1130](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1130) | [887](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L887) |
| 54 | [1229–1234](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1229) | — |
| 55 | [1241–1242](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1241) | [992–994](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L992) |
| 56 | [1245](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1245) | — |
| 57 | [1252](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1252) | [1003](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1003) |
| 58 | [1258](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1258) | [1009](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1009) |
| 59 | [1263–1270](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1263) | [1014](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1014) |
| 60 | [1274–1287](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1274) | — |
| 61 | [1295–1300](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1295) | — |
| 62 | [1304–1305](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1304) | [1028](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1028) |
| 63 | — | [1054–1059](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1054) |
| 64 | [1336–1354](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1336) | [1065–1068](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1065) |
| 65 | [1356](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1356) | — |
| 66 | [1359–1362](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1359) | [1072](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1072) |
| 67 | [1364–1369](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1364) | [1074–1077](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1074) |
| 68 | [1371–1394](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1371) | [1079](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1079) |
| 69 | [1424–1436](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1424) | — |
| 70 | [1447–1460](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1447) | — |
| 71 | [1464–1469](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1464) | [1122–1134](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1122) |
| 72 | [1495–1500](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1495) | — |
| 73 | [1503](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1503) | [1162](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1162) |
| 74 | [1506](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1506) | — |
| 75 | [1510](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1510) | [1168](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1168) |
| 76 | [1515–1517](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1515) | [1173](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1173) |
| 77 | [1519–1546](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1519) | [1175–1188](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1175) |
| 78 | [1549–1558](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1549) | [1191–1193](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1191) |
| 79 | [1579–1581](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1579) | [1214–1215](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1214) |
| 80 | [1629](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1629) | — |
| 81 | [1806–1811](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1806) | — |
| 82 | [1819](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1819) | [1446](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1446) |
| 83 | [1854](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1854) | [1481](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1481) |
| 84 | [1856–1866](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1856) | [1483–1484](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1483) |
| 85 | [1868–1872](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1868) | [1486–1491](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1486) |
| 86 | [1874–1884](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1874) | [1493–1500](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1493) |
| 87 | [1887–1890](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1887) | — |
| 88 | — | [1504–1511](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1504) |
| 89 | [1895–1896](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1895) | [1515](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1515) |
| 90 | [1898–1917](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L1898) | [1517–1523](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1517) |
| 91 | [2023–2046](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2023) | — |
| 92 | [2049–2078](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2049) | — |
| 93 | [2081](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2081) | [1633](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1633) |
| 94 | — | [1656–1663](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1656) |
| 95 | [2124–2128](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2124) | — |
| 96 | [2131](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2131) | [1686–1689](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1686) |
| 97 | [2163](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2163) | [1721](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1721) |
| 98 | [2165–2167](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2165) | [1723–1724](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1723) |
| 99 | [2183](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2183) | [1740](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1740) |
| 100 | [2185–2195](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2185) | [1742–1744](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1742) |
| 101 | [2197–2199](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2197) | [1746–1751](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1746) |
| 102 | [2201–2223](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2201) | — |
| 103 | [2226–2229](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2226) | — |
| 104 | [2232](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2232) | [1757](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1757) |
| 105 | [2237–2243](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2237) | [1762](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1762) |
| 106 | [2250–2251](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2250) | [1769–1778](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1769) |
| 107 | [2253–2254](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2253) | [1780](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1780) |
| 108 | [2256](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2256) | [1782](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1782) |
| 109 | [2263–2268](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2263) | [1789](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1789) |
| 110 | [2271–2272](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2271) | [1792](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1792) |
| 111 | [2316–2344](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2316) | — |
| 112 | [2353–2358](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2353) | [1844–1845](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1844) |
| 113 | [2361–2364](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2361) | [1848–1850](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1848) |
| 114 | [2370](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.cpp#L2370) | [1856](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.cpp#L1856) |

<a id="f10"></a>

### F10　hybm_entity_default.h

`src/hybm/csrc/entity/hybm_entity_default.h`

**修改**　+8 / −34　·　讲次 [5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)　·　[目录](#index)

旧 Entity 创建 Provider 服务、准备专属对端并直调 URMA 迁移。现在创建通用 Transport，分两次导入，按内存段提供的可达性传给 DataOperator。InitDataOperator 在内存预留前按配置识别 A5 Proxy。

关联文件　[F77](#f77)　[F13](#f13)　[F26](#f26)　[F28](#f28)　[F07](#f7)　[F82](#f82)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 115 | [30–37](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.h#L30) | — |
| 116 | [41](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.h#L41) | [33](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.h#L33) |
| 117 | — | [41–42](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.h#L41) |
| 118 | [119](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.h#L119) | — |
| 119 | [121–122](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.h#L121) | [114](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.h#L114) |
| 120 | [126–132](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.h#L126) | [118](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.h#L118) |
| 121 | [140–141](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.h#L140) | [126](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.h#L126) |
| 122 | [143–151](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.h#L143) | — |
| 123 | — | [131](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.h#L131) |
| 124 | [157](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.h#L157) | — |
| 125 | [180](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.h#L180) | [156](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/entity/hybm_entity_default.h#L156) |
| 126 | [182–183](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/entity/hybm_entity_default.h#L182) | — |

<a id="f11"></a>

### F11　hybm_big_mem_entry.cpp

`src/hybm/csrc/hybm_big_mem_entry.cpp`

**修改**　+0 / −11　·　讲次 [2](./standalone-fusion-lectures.md#lesson-2)、[3](./standalone-fusion-lectures.md#lesson-3)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[9](./standalone-fusion-lectures.md#lesson-9)　·　[目录](#index)

旧 BM 可用 HybmIsHostProviderSlice 识别专属切片。现在实体和内存段按普通 DRAM 描述导入，删去声明及实现。不要再从 magic 猜角色。

关联文件　[F17](#f17)　[F18](#f18)　[F13](#f13)　[F77](#f77)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 127 | [247–257](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/hybm_big_mem_entry.cpp#L247) | — |

<a id="f12"></a>

### F12　hybm_conn_based_provider.cpp

`src/hybm/csrc/mm/hybm_conn_based_provider.cpp`

**删除**　+0 / −862　·　讲次 [2](./standalone-fusion-lectures.md#lesson-2)、[3](./standalone-fusion-lectures.md#lesson-3)、[7](./standalone-fusion-lectures.md#lesson-7)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

原文件已经在实现 HybmConnBasedSegment 的成员。保留的池导入、映射、回收和本地 URMA 逻辑移回段实现，通用文件与 NUMA 操作移到 HostShmPool。[第 2 节](#moves)列出 30 个函数的对应关系。

关联文件　[F13](#f13)　[F02](#f2)　[F14](#f14)　[F84](#f84)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 128 | [1–862](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_provider.cpp#L1) | — |

<a id="f13"></a>

### F13　hybm_conn_based_segment.cpp

`src/hybm/csrc/mm/hybm_conn_based_segment.cpp`

**修改**　+554 / −99　·　讲次 [2](./standalone-fusion-lectures.md#lesson-2)、[3](./standalone-fusion-lectures.md#lesson-3)、[4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[9](./standalone-fusion-lectures.md#lesson-9)、[10](./standalone-fusion-lectures.md#lesson-10)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

现在同一个连接型内存段处理普通 rank、Provider 和 Proxy。Provider 单池，Proxy 零分配。按实际切片长度判断整笔访问，导入同机池时核对文件身份。头文件保留角色、映射和导入表。

关联文件　[F12](#f12)　[F02](#f2)　[F09](#f9)　[F07](#f7)　[F84](#f84)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 129 | — | [20](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L20) |
| 130 | — | [40–48](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L40) |
| 131 | [211–243](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L211) | [221–224](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L221) |
| 132 | [245–248](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L245) | [226–228](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L226) |
| 133 | [252–260](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L252) | [232–234](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L232) |
| 134 | [262–264](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L262) | [236–248](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L236) |
| 135 | [302](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L302) | [286](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L286) |
| 136 | [310](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L310) | [294](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L294) |
| 137 | [378–384](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L378) | [362–363](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L362) |
| 138 | [387–389](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L387) | [366–370](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L366) |
| 139 | [393](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L393) | [374](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L374) |
| 140 | [396–397](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L396) | [377–381](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L377) |
| 141 | [416–440](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L416) | — |
| 142 | [564–565](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L564) | — |
| 143 | [573–575](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L573) | [530](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L530) |
| 144 | [686–689](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L686) | [641–646](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L641) |
| 145 | [728](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L728) | [685](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L685) |
| 146 | — | [807–1304](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.cpp#L807) |

<a id="f14"></a>

### F14　hybm_conn_based_segment.h

`src/hybm/csrc/mm/hybm_conn_based_segment.h`

**修改**　+23 / −38　·　讲次 [2](./standalone-fusion-lectures.md#lesson-2)、[3](./standalone-fusion-lectures.md#lesson-3)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[10](./standalone-fusion-lectures.md#lesson-10)　·　[目录](#index)

现在同一个连接型内存段处理普通 rank、Provider 和 Proxy。Provider 单池，Proxy 零分配。按实际切片长度判断整笔访问，导入同机池时核对文件身份。头文件保留角色、映射和导入表。

关联文件　[F12](#f12)　[F02](#f2)　[F09](#f9)　[F07](#f7)　[F84](#f84)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 147 | [107–108](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.h#L107) | — |
| 148 | — | [116](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L116) |
| 149 | [121](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.h#L121) | — |
| 150 | [127](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.h#L127) | [125](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L125) |
| 151 | [130–131](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.h#L130) | — |
| 152 | [134](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.h#L134) | — |
| 153 | [145–153](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.h#L145) | [140–145](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L140) |
| 154 | [155](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.h#L155) | [147](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L147) |
| 155 | [161](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.h#L161) | [153–154](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L153) |
| 156 | [173–180](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.h#L173) | — |
| 157 | [188–190](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.h#L188) | [173–176](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L173) |
| 158 | [193](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.h#L193) | [179–184](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L179) |
| 159 | [206–207](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.h#L206) | [197–198](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_conn_based_segment.h#L197) |
| 160 | [220–225](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_conn_based_segment.h#L220) | — |

<a id="f15"></a>

### F15　hybm_host_shm_segment.cpp

`src/hybm/csrc/mm/hybm_host_shm_segment.cpp`

**修改**　+13 / −137　·　讲次 [3](./standalone-fusion-lectures.md#lesson-3)　·　[目录](#index)

原 Host SHM 段自己处理文件和 memfd。改用 HostShmPool，保留该段的地址布局和生命周期。核对失败时 fd 的所有权，不能只测独立路径。

关联文件　[F02](#f2)　[F13](#f13)　[F84](#f84)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 161 | [14–15](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L14) | — |
| 162 | [18](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L18) | — |
| 163 | [21–23](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L21) | — |
| 164 | [29–30](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L29) | — |
| 165 | [37–44](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L37) | — |
| 166 | [360](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L360) | [344](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L344) |
| 167 | [364–388](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L364) | — |
| 168 | [392](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L392) | — |
| 169 | [395–396](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L395) | [353–356](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L353) |
| 170 | [400](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L400) | — |
| 171 | [402–474](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L402) | [361–363](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L361) |
| 172 | [511](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L511) | [400](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L400) |
| 173 | [515–527](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L515) | [404–406](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L404) |
| 174 | [529–532](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L529) | [408](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_host_shm_segment.cpp#L408) |

<a id="f16"></a>

### F16　hybm_host_shm_segment.h

`src/hybm/csrc/mm/hybm_host_shm_segment.h`

**修改**　+0 / −1　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

原 Host SHM 段自己处理文件和 memfd。改用 HostShmPool，保留该段的地址布局和生命周期。核对失败时 fd 的所有权，不能只测独立路径。

关联文件　[F02](#f2)　[F13](#f13)　[F84](#f84)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 175 | [86](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_host_shm_segment.h#L86) | — |

<a id="f17"></a>

### F17　hybm_mem_common.h

`src/hybm/csrc/mm/hybm_mem_common.h`

**修改**　+0 / −1　·　讲次 [2](./standalone-fusion-lectures.md#lesson-2)　·　[目录](#index)

去掉 HYBM_DRAM_PROVIDER 专属段类型以及 ProviderPool、IgnoredProxy 导入标识。现在实际切片归入 PeerSlice，其余可忽略项归入 Ignored，供 Entity 收集 Key。

关联文件　[F13](#f13)　[F09](#f9)　[F01](#f1)　[F11](#f11)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 176 | [42](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_mem_common.h#L42) | — |

<a id="f18"></a>

### F18　hybm_mem_segment.h

`src/hybm/csrc/mm/hybm_mem_segment.h`

**修改**　+2 / −2　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

去掉 HYBM_DRAM_PROVIDER 专属段类型以及 ProviderPool、IgnoredProxy 导入标识。现在实际切片归入 PeerSlice，其余可忽略项归入 Ignored，供 Entity 收集 Key。

关联文件　[F13](#f13)　[F09](#f9)　[F01](#f1)　[F11](#f11)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 177 | [27](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_mem_segment.h#L27) | [27](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_mem_segment.h#L27) |
| 178 | [94](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/mm/hybm_mem_segment.h#L94) | [94](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/mm/hybm_mem_segment.h#L94) |

<a id="f19"></a>

### F19　device_kernel_helper.h

`src/hybm/csrc/transport/common/device_kernel_helper.h`

**修改**　+5 / −1　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

InitLocalDeviceInfo 可在原有拓扑信息之外返回用户设备号。HCOMM 与 URMA 据此确定逻辑设备，避免多张卡沿用同一线程的默认卡。

关联文件　[F32](#f32)　[F45](#f45)　[F67](#f67)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 179 | [164](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/common/device_kernel_helper.h#L164) | [164–165](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/common/device_kernel_helper.h#L164) |
| 180 | — | [179–181](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/common/device_kernel_helper.h#L179) |

<a id="f20"></a>

### F20　hybm_transport_common.h

`src/hybm/csrc/transport/common/hybm_transport_common.h`

**修改**　+6 / −6　·　讲次 [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)　·　[目录](#index)

原 isProxy 和 providerControlUrl 等专用字段退出。standalone、listenOnly、allVisibleDevices 指示打开方式，phyDevId 描述卡，deviceVa 携带本卡设备地址。

关联文件　[F09](#f9)　[F26](#f26)　[F28](#f28)　[F34](#f34)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 181 | [55](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/common/hybm_transport_common.h#L55) | [55](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/common/hybm_transport_common.h#L55) |
| 182 | [57](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/common/hybm_transport_common.h#L57) | [57–59](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/common/hybm_transport_common.h#L57) |
| 183 | — | [84](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/common/hybm_transport_common.h#L84) |
| 184 | — | [158](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/common/hybm_transport_common.h#L158) |
| 185 | [234–237](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/common/hybm_transport_common.h#L234) | — |

<a id="f21"></a>

### F21　provider_control_io.cpp

`src/hybm/csrc/transport/common/provider_control_io.cpp`

**删除**　+0 / −211　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

旧 Provider 专用控制通道的收发辅助实现和声明删除。成员信息和资源经组管理、实体与切片传播，具体设备建链仍需原生协议。没有逐行替代函数。

关联文件　[F72](#f72)　[F77](#f77)　[F09](#f9)　[F38](#f38)　[F49](#f49)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 186 | [1–211](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/common/provider_control_io.cpp#L1) | — |

<a id="f22"></a>

### F22　provider_control_io.h

`src/hybm/csrc/transport/common/provider_control_io.h`

**删除**　+0 / −38　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

旧 Provider 专用控制通道的收发辅助实现和声明删除。成员信息和资源经组管理、实体与切片传播，具体设备建链仍需原生协议。没有逐行替代函数。

关联文件　[F72](#f72)　[F77](#f77)　[F09](#f9)　[F38](#f38)　[F49](#f49)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 187 | [1–38](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/common/provider_control_io.h#L1) | — |

<a id="f23"></a>

### F23　provider_device_context.h

`src/hybm/csrc/transport/common/provider_device_context.h`

**删除**　+0 / −88　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

旧 Provider 设备上下文辅助类退出。多卡管理器保存各卡 context，操作期间由 DeviceContext 切换和恢复，底层管理器负责各自设备初始化。

关联文件　[F28](#f28)　[F32](#f32)　[F34](#f34)　[F45](#f45)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 188 | [1–88](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/common/provider_device_context.h#L1) | — |

<a id="f24"></a>

### F24　provider_service.h

`src/hybm/csrc/transport/common/provider_service.h`

**删除**　+0 / −38　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

原 ProviderService 接口把注册、启动控制服务和导出 Key 绑在一起。现在 Entity 使用 TransportManager 的通用生命周期，不再维护第二个服务对象。

关联文件　[F09](#f9)　[F63](#f63)　[F38](#f38)　[F49](#f49)　[F59](#f59)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 189 | [1–38](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/common/provider_service.h#L1) | — |

<a id="f25"></a>

### F25　hybm_urma_eid_query.cpp

`src/hybm/csrc/transport/hybm_urma_eid_query.cpp`

**修改**　+7 / −1　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

URMA 枚举遇到单个查询失败时记录并跳过，继续检查其他索引。合法数量、可用性和配对唯一性仍需检查。

关联文件　[F45](#f45)　[F78](#f78)　[F91](#f91)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 190 | [297](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/hybm_urma_eid_query.cpp#L297) | [297–303](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/hybm_urma_eid_query.cpp#L297) |

<a id="f26"></a>

### F26　compose_transport_manager.cpp

`src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp`

**修改**　+149 / −92　·　讲次 [1](./standalone-fusion-lectures.md#lesson-1)、[2](./standalone-fusion-lectures.md#lesson-2)、[4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

Compose 负责协议选择。设备路径按 allVisibleDevices 选择多卡管理器或 OpenSingleDevice，单卡也能从远端卡表投影出匹配项。TransportBatch 汇总已提交 rank、未注册组和本地项。

关联文件　[F28](#f28)　[F09](#f9)　[F63](#f63)　[F85](#f85)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 191 | [23](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L23) | [23](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L23) |
| 192 | [30–31](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L30) | — |
| 193 | [105–107](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L105) | [103](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L103) |
| 194 | — | [148–154](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L148) |
| 195 | [153](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L153) | [156–159](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L156) |
| 196 | [155–159](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L155) | [161](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L161) |
| 197 | [161–162](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L161) | [163–177](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L163) |
| 198 | [164–178](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L164) | [179–186](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L179) |
| 199 | [180–191](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L180) | [188–189](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L188) |
| 200 | [199–200](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L199) | [197–202](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L197) |
| 201 | — | [206–221](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L206) |
| 202 | [218](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L218) | [236–238](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L236) |
| 203 | — | [298–300](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L298) |
| 204 | [308](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L308) | — |
| 205 | [310](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L310) | [332–335](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L332) |
| 206 | [324](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L324) | [349](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L349) |
| 207 | [333](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L333) | [358–360](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L358) |
| 208 | [398–399](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L398) | [425–426](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L425) |
| 209 | [401](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L401) | — |
| 210 | [406](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L406) | [432](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L432) |
| 211 | [429](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L429) | [455](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L455) |
| 212 | [432–436](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L432) | [458–463](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L458) |
| 213 | [438](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L438) | [465](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L465) |
| 214 | — | [467](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L467) |
| 215 | [451](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L451) | [479–482](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L479) |
| 216 | — | [557–567](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L557) |
| 217 | — | [779–803](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L779) |
| 218 | [744](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L744) | [811](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L811) |
| 219 | [758–762](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L758) | [825–826](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L825) |
| 220 | [767–768](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L767) | [831–832](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L831) |
| 221 | — | [836](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L836) |
| 222 | [773–777](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L773) | [838](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L838) |
| 223 | [784–790](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L784) | — |
| 224 | [792](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L792) | — |
| 225 | [815](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L815) | [868](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L868) |
| 226 | [817–821](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L817) | [870–871](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L870) |
| 227 | [826–827](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L826) | [876–877](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L876) |
| 228 | [849](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L849) | [899–902](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L899) |
| 229 | [851](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L851) | [904](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L904) |
| 230 | [868](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L868) | [921–925](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.cpp#L921) |

<a id="f27"></a>

### F27　compose_transport_manager.h

`src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h`

**修改**　+17 / −10　·　讲次 [4](./standalone-fusion-lectures.md#lesson-4)　·　[目录](#index)

Compose 负责协议选择。设备路径按 allVisibleDevices 选择多卡管理器或 OpenSingleDevice，单卡也能从远端卡表投影出匹配项。TransportBatch 汇总已提交 rank、未注册组和本地项。

关联文件　[F28](#f28)　[F09](#f9)　[F63](#f63)　[F85](#f85)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 231 | [30–37](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L30) | [30–41](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L30) |
| 232 | — | [68](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L68) |
| 233 | [109–110](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L109) | [114–116](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L114) |
| 234 | — | [130](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/compose_transport_manager.h#L130) |

<a id="f28"></a>

### F28　multi_device_transport_manager.cpp

`src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp`

**新增**　+594 / −0　·　讲次 [1](./standalone-fusion-lectures.md#lesson-1)、[2](./standalone-fusion-lectures.md#lesson-2)、[4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9)、[10](./standalone-fusion-lectures.md#lesson-10)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

用多个单卡管理器表示一个多卡 rank。注册时保留每张卡的映射与引用，准备成功后更新 routes_，执行时按对端切上下文。没有额外的设备读写引擎。

关联文件　[F26](#f26)　[F43](#f43)　[F55](#f55)　[F40](#f40)　[F51](#f51)　[F85](#f85)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 235 | — | [1–594](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.cpp#L1) |

<a id="f29"></a>

### F29　multi_device_transport_manager.h

`src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.h`

**新增**　+93 / −0　·　讲次 [4](./standalone-fusion-lectures.md#lesson-4)、[8](./standalone-fusion-lectures.md#lesson-8)　·　[目录](#index)

用多个单卡管理器表示一个多卡 rank。注册时保留每张卡的映射与引用，准备成功后更新 routes_，执行时按对端切上下文。没有额外的设备读写引擎。

关联文件　[F26](#f26)　[F43](#f43)　[F55](#f55)　[F40](#f40)　[F51](#f51)　[F85](#f85)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 236 | — | [1–93](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/compose/multi_device_transport_manager.h#L1) |

<a id="f30"></a>

### F30　device_rdma_aicpu_transport_manager.cpp

`src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp`

**修改**　+55 / −105　·　讲次 [10](./standalone-fusion-lectures.md#lesson-10)　·　[目录](#index)

AICPU RDMA 复用 RDMA 基类的设备初始化，保留专门的 QP 管理器创建。线程内按卡分别保管通知、未完成批次和 doorbell，避免同步消费其他卡的工作。

关联文件　[F34](#f34)　[F67](#f67)　[F86](#f86)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 237 | [41–43](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L41) | [41–42](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L41) |
| 238 | [121–151](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L121) | [120–122](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L120) |
| 239 | [154](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L154) | [125](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L125) |
| 240 | [156–181](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L156) | [127–128](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L127) |
| 241 | [197–205](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L197) | [144](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L144) |
| 242 | [213](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L213) | — |
| 243 | — | [299–301](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L299) |
| 244 | [371–377](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L371) | [312–317](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L312) |
| 245 | [384](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L384) | [324–326](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L324) |
| 246 | [387](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L387) | [329](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L329) |
| 247 | [391](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L391) | [333](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L333) |
| 248 | [394](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L394) | [336](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L336) |
| 249 | [398](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L398) | [340](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L340) |
| 250 | — | [346](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L346) |
| 251 | [405](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L405) | [348](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L348) |
| 252 | [408](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L408) | [351](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L351) |
| 253 | [411](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L411) | [354](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L354) |
| 254 | [413–417](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L413) | [356–360](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L356) |
| 255 | [562–567](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L562) | [505–511](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L505) |
| 256 | [622](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L622) | [566](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L566) |
| 257 | [636](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L636) | [580](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L580) |
| 258 | [654](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L654) | [598–600](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L598) |
| 259 | [673](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L673) | [619](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L619) |
| 260 | [675](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L675) | [621](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L621) |
| 261 | — | [629–631](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L629) |
| 262 | [734](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L734) | [683](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L683) |
| 263 | [741](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L741) | [690](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L690) |
| 264 | [778](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L778) | [727–728](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.cpp#L727) |

<a id="f31"></a>

### F31　device_rdma_aicpu_transport_manager.h

`src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.h`

**修改**　+9 / −7　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

AICPU RDMA 复用 RDMA 基类的设备初始化，保留专门的 QP 管理器创建。线程内按卡分别保管通知、未完成批次和 doorbell，避免同步消费其他卡的工作。

关联文件　[F34](#f34)　[F67](#f67)　[F86](#f86)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 265 | [39](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.h#L39) | — |
| 266 | — | [59](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.h#L59) |
| 267 | [62](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.h#L62) | — |
| 268 | [71–72](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.h#L71) | [70–71](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.h#L70) |
| 269 | [84–86](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.h#L84) | [83–88](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager.h#L83) |

<a id="f32"></a>

### F32　device_rdma_hcomm_transport_manager.cpp

`src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp`

**修改**　+45 / −8　·　讲次 [9](./standalone-fusion-lectures.md#lesson-9)、[10](./standalone-fusion-lectures.md#lesson-10)　·　[目录](#index)

HCOMM 打开时切设备、刷新上下文，使用本卡 DVA 和逻辑设备流。区分同线程不同实例的打开代次，按通道状态报告连接。

关联文件　[F19](#f19)　[F28](#f28)　[F67](#f67)　[F87](#f87)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 270 | — | [406–409](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L406) |
| 271 | — | [416–419](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L416) |
| 272 | [432](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L432) | [440–441](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L440) |
| 273 | — | [446–456](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L446) |
| 274 | [671](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L671) | [691–692](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L691) |
| 275 | — | [1123–1140](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L1123) |
| 276 | [1392–1396](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L1392) | [1431–1433](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L1431) |
| 277 | [1421](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L1421) | [1458](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.cpp#L1458) |

<a id="f33"></a>

### F33　device_rdma_hcomm_transport_manager.h

`src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.h`

**修改**　+2 / −0　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

HCOMM 打开时切设备、刷新上下文，使用本卡 DVA 和逻辑设备流。区分同线程不同实例的打开代次，按通道状态报告连接。

关联文件　[F19](#f19)　[F28](#f28)　[F67](#f67)　[F87](#f87)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 278 | — | [186](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.h#L186) |
| 279 | — | [340](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager.h#L340) |

<a id="f34"></a>

### F34　device_rdma_transport_manager.cpp

`src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp`

**修改**　+289 / −161　·　讲次 [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

原生 RDMA 管理器承接独立部署的设备激活、进程级服务、设备引用、MR 和 QP 就绪检查。零容量对端也可能需要 QP，连接成功不能由是否有内存推断。

关联文件　[F40](#f40)　[F43](#f43)　[F64](#f64)　[F66](#f66)　[F88](#f88)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 280 | — | [31](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L31) |
| 281 | — | [57–58](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L57) |
| 282 | [68](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L68) | [71–108](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L71) |
| 283 | [70](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L70) | [110](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L110) |
| 284 | [72](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L72) | [112–115](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L112) |
| 285 | [75](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L75) | [118–120](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L118) |
| 286 | [77](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L77) | [122](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L122) |
| 287 | [80](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L80) | [125](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L125) |
| 288 | [82–84](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L82) | [127–130](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L127) |
| 289 | — | [132](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L132) |
| 290 | [87](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L87) | [134–135](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L134) |
| 291 | [90–96](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L90) | [138–152](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L138) |
| 292 | — | [165–167](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L165) |
| 293 | — | [175–192](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L175) |
| 294 | [117](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L117) | [194](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L194) |
| 295 | [122–126](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L122) | [199](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L199) |
| 296 | [134–135](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L134) | [207–216](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L207) |
| 297 | — | [218–221](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L218) |
| 298 | [138](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L138) | [223](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L223) |
| 299 | [146](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L146) | — |
| 300 | [158](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L158) | [242–248](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L242) |
| 301 | [274–275](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L274) | [364–365](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L364) |
| 302 | [279–291](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L279) | [369](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L369) |
| 303 | [293](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L293) | — |
| 304 | [296](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L296) | — |
| 305 | [311](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L311) | — |
| 306 | [325–329](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L325) | [400](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L400) |
| 307 | [359–363](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L359) | — |
| 308 | [365–375](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L365) | [431–432](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L431) |
| 309 | — | [448–473](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L448) |
| 310 | [430–433](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L430) | [513–525](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L513) |
| 311 | [435](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L435) | [527](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L527) |
| 312 | [438](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L438) | [530](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L530) |
| 313 | [440–441](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L440) | [532](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L532) |
| 314 | [443–444](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L443) | [534](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L534) |
| 315 | [446–449](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L446) | [536](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L536) |
| 316 | — | [608–610](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L608) |
| 317 | [596](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L596) | [686](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L686) |
| 318 | [598–608](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L598) | [688–694](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L688) |
| 319 | [610–612](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L610) | [696–697](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L696) |
| 320 | [615–616](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L615) | — |
| 321 | [618](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L618) | [701–703](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L701) |
| 322 | [621–629](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L621) | [706–711](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L706) |
| 323 | — | [715](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L715) |
| 324 | — | [719–750](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L719) |
| 325 | [638–640](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L638) | [753–756](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L753) |
| 326 | [651](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L651) | [767](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L767) |
| 327 | [655](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L655) | [771](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L771) |
| 328 | [657–659](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L657) | [773–774](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L773) |
| 329 | [662](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L662) | — |
| 330 | [666](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L666) | [780–790](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L780) |
| 331 | [668](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L668) | — |
| 332 | — | [794–798](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L794) |
| 333 | [672–673](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L672) | [800](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L800) |
| 334 | [678](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L678) | [805–806](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L805) |
| 335 | [684–688](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L684) | [812–813](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L812) |
| 336 | [718](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L718) | — |
| 337 | [730](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L730) | [854](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L854) |
| 338 | [748–749](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L748) | [872–873](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L872) |
| 339 | [758](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L758) | [882](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L882) |
| 340 | [761–764](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L761) | [885](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L885) |
| 341 | [767](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L767) | [888–891](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L888) |
| 342 | — | [893](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L893) |
| 343 | — | [896](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L896) |
| 344 | — | [924–926](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L924) |
| 345 | [805](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L805) | [934–935](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L934) |
| 346 | [819](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L819) | — |
| 347 | [830](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L830) | — |
| 348 | [842](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L842) | — |
| 349 | [854](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L854) | — |
| 350 | [864](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L864) | — |
| 351 | [917](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L917) | [1042](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1042) |
| 352 | — | [1068–1072](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1068) |
| 353 | [957–964](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L957) | [1087](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1087) |
| 354 | — | [1170](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1170) |
| 355 | [1063](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1063) | [1187](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1187) |
| 356 | [1075–1079](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1075) | [1199–1202](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1199) |
| 357 | — | [1204](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1204) |
| 358 | [1085](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1085) | [1209](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1209) |
| 359 | [1113](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1113) | [1237](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1237) |
| 360 | [1119](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1119) | [1243–1247](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.cpp#L1243) |

<a id="f35"></a>

### F35　device_rdma_transport_manager.h

`src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h`

**修改**　+16 / −10　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

原生 RDMA 管理器承接独立部署的设备激活、进程级服务、设备引用、MR 和 QP 就绪检查。零容量对端也可能需要 QP，连接成功不能由是否有内存推断。

关联文件　[F40](#f40)　[F43](#f43)　[F64](#f64)　[F66](#f66)　[F88](#f88)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 361 | [44–45](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L44) | — |
| 362 | [47–48](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L47) | — |
| 363 | — | [50](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L50) |
| 364 | — | [65](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L65) |
| 365 | — | [104–105](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L104) |
| 366 | [107](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L107) | [107](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L107) |
| 367 | [109](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L109) | [109](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L109) |
| 368 | [112](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L112) | [112–113](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L112) |
| 369 | [118](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L118) | — |
| 370 | [132](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L132) | [132–135](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L132) |
| 371 | [134](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L134) | [137](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L137) |
| 372 | — | [141–143](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/rdma/device_rdma_transport_manager.h#L141) |

<a id="f36"></a>

### F36　rdma_provider_completion.cpp

`src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_completion.cpp`

**删除**　+0 / −390　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

原 Provider 专属 RDMA 完成处理及接口退出。现在检查实际选择的单卡后端如何提交和同步，旧完成队列没有一一对应的新对象。

关联文件　[F34](#f34)　[F30](#f30)　[F32](#f32)　[F90](#f90)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 373 | [1–390](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_completion.cpp#L1) | — |

<a id="f37"></a>

### F37　rdma_provider_completion.h

`src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_completion.h`

**删除**　+0 / −96　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

原 Provider 专属 RDMA 完成处理及接口退出。现在检查实际选择的单卡后端如何提交和同步，旧完成队列没有一一对应的新对象。

关联文件　[F34](#f34)　[F30](#f30)　[F32](#f32)　[F90](#f90)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 374 | [1–96](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_completion.h#L1) | — |

<a id="f38"></a>

### F38　rdma_provider_control_server.cpp

`src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp`

**删除**　+0 / −464　·　讲次 [8](./standalone-fusion-lectures.md#lesson-8)　·　[目录](#index)

旧 RDMA Provider 控制服务自行处理连接请求。成员交换交给 GM，配卡交给 Transport，QP 建立交给单卡 RDMA。

关联文件　[F72](#f72)　[F09](#f9)　[F28](#f28)　[F34](#f34)　[F89](#f89)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 375 | [1–464](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.cpp#L1) | — |

<a id="f39"></a>

### F39　rdma_provider_control_server.h

`src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.h`

**删除**　+0 / −95　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

旧 RDMA Provider 控制服务自行处理连接请求。成员交换交给 GM，配卡交给 Transport，QP 建立交给单卡 RDMA。

关联文件　[F72](#f72)　[F09](#f9)　[F28](#f28)　[F34](#f34)　[F89](#f89)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 376 | [1–95](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_control_server.h#L1) | — |

<a id="f40"></a>

### F40　rdma_provider_device.cpp

`src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.cpp`

**删除**　+0 / −783　·　讲次 [4](./standalone-fusion-lectures.md#lesson-4)　·　[目录](#index)

旧 Provider 设备对象同时管卡、映射和 RDMA 资源。现在按卡映射与回滚在 Binding，设备资源和通信在单卡管理器。

关联文件　[F28](#f28)　[F34](#f34)　[F30](#f30)　[F32](#f32)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 377 | [1–783](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.cpp#L1) | — |

<a id="f41"></a>

### F41　rdma_provider_device.h

`src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.h`

**删除**　+0 / −85　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

旧 Provider 设备对象同时管卡、映射和 RDMA 资源。现在按卡映射与回滚在 Binding，设备资源和通信在单卡管理器。

关联文件　[F28](#f28)　[F34](#f34)　[F30](#f30)　[F32](#f32)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 378 | [1–85](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_device.h#L1) | — |

<a id="f42"></a>

### F42　rdma_provider_link.h

`src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_link.h`

**删除**　+0 / −126　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

原 Provider 专用链路结构移除。路由表回答选哪张卡，单卡 QP 或通道回答链路是否可用。两份状态用途不同。

关联文件　[F28](#f28)　[F34](#f34)　[F32](#f32)　[F64](#f64)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 379 | [1–126](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_provider_link.h#L1) | — |

<a id="f43"></a>

### F43　rdma_proxy_transport_manager.cpp

`src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp`

**删除**　+0 / −1195　·　讲次 [1](./standalone-fusion-lectures.md#lesson-1)、[8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9)　·　[目录](#index)

旧 RDMA Proxy 自己连接 Provider 并收发。现在 Proxy 打开一个普通设备管理器，通过 Compose 选对端卡，交给 RDMA 后端读写。Proxy 不需要创建多卡管理器。

关联文件　[F26](#f26)　[F28](#f28)　[F34](#f34)　[F85](#f85)　[F88](#f88)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 380 | [1–1195](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.cpp#L1) | — |

<a id="f44"></a>

### F44　rdma_proxy_transport_manager.h

`src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.h`

**删除**　+0 / −169　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

旧 RDMA Proxy 自己连接 Provider 并收发。现在 Proxy 打开一个普通设备管理器，通过 Compose 选对端卡，交给 RDMA 后端读写。Proxy 不需要创建多卡管理器。

关联文件　[F26](#f26)　[F28](#f28)　[F34](#f34)　[F85](#f85)　[F88](#f88)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 381 | [1–169](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/rdma/rdma_proxy_transport_manager.h#L1) | — |

<a id="f45"></a>

### F45　device_urma_transport_manager.cpp

`src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp`

**修改**　+48 / −143　·　讲次 [8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

去掉 URMA Provider 专用打开与映射接口。复用 OpenDevice、RegisterMemoryRegion 和 Prepare，按端点兼容性匹配，使用服务器 rank 决定的通道端口，按设备取流。

关联文件　[F25](#f25)　[F48](#f48)　[F28](#f28)　[F55](#f55)　[F91](#f91)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 382 | — | [64](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L64) |
| 383 | [300](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L300) | [301](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L301) |
| 384 | [482–486](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L482) | [483–486](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L483) |
| 385 | [490–515](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L490) | — |
| 386 | [711](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L711) | [685](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L685) |
| 387 | [742](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L742) | [716](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L716) |
| 388 | [807–813](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L807) | — |
| 389 | [827–881](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L827) | — |
| 390 | — | [818–819](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L818) |
| 391 | [907](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L907) | [821](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L821) |
| 392 | [911](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L911) | [825–827](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L825) |
| 393 | [922–928](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L922) | — |
| 394 | — | [861–877](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L861) |
| 395 | [963](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L963) | [889](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L889) |
| 396 | [1013](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1013) | [939](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L939) |
| 397 | [1581–1593](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1581) | — |
| 398 | [1635](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1635) | [1548](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1548) |
| 399 | [2012–2016](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2012) | — |
| 400 | [2037](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2037) | [1945](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1945) |
| 401 | [2068](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2068) | [1976](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L1976) |
| 402 | [2092](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2092) | [2000](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2000) |
| 403 | [2095–2096](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2095) | [2003–2004](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2003) |
| 404 | [2106](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2106) | [2014](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2014) |
| 405 | [2108](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2108) | [2016–2017](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2016) |
| 406 | [2117](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2117) | [2026](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2026) |
| 407 | [2120](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2120) | [2029](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2029) |
| 408 | [2439–2440](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2439) | — |
| 409 | [2987–2988](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L2987) | — |
| 410 | [3245](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3245) | [3150](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3150) |
| 411 | [3707–3709](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3707) | [3612–3614](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp#L3612) |

<a id="f46"></a>

### F46　device_urma_transport_manager.h

`src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h`

**修改**　+4 / −19　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

去掉 URMA Provider 专用打开与映射接口。复用 OpenDevice、RegisterMemoryRegion 和 Prepare，按端点兼容性匹配，使用服务器 rank 决定的通道端口，按设备取流。

关联文件　[F25](#f25)　[F48](#f48)　[F28](#f28)　[F55](#f55)　[F91](#f91)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 412 | [83–85](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L83) | — |
| 413 | [87–88](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L87) | [84](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L84) |
| 414 | [90–94](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L90) | — |
| 415 | [120](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L120) | — |
| 416 | [305](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L305) | — |
| 417 | [329](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L329) | [318](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L318) |
| 418 | [331–332](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L331) | [320](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L320) |
| 419 | [334](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L334) | [322](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L322) |
| 420 | [433](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L433) | — |
| 421 | [441–442](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.h#L441) | — |

<a id="f47"></a>

### F47　urma_topo_manager.cpp

`src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.cpp`

**修改**　+1 / −1　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

拓扑查询补充逻辑设备号访问器，GetLocalId 改为只读。调用者能在正确设备上获取执行所需资源。

关联文件　[F19](#f19)　[F45](#f45)　[F67](#f67)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 422 | [604](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.cpp#L604) | [604](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.cpp#L604) |

<a id="f48"></a>

### F48　urma_topo_manager.h

`src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.h`

**修改**　+6 / −1　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

拓扑查询补充逻辑设备号访问器，GetLocalId 改为只读。调用者能在正确设备上获取执行所需资源。

关联文件　[F19](#f19)　[F45](#f45)　[F67](#f67)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 423 | — | [55–59](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.h#L55) |
| 424 | [65](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.h#L65) | [70](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/device/urma/topo/urma_topo_manager.h#L70) |

<a id="f49"></a>

### F49　urma_provider_control_server.cpp

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp`

**删除**　+0 / −639　·　讲次 [8](./standalone-fusion-lectures.md#lesson-8)　·　[目录](#index)

旧 URMA 控制服务还承担 Provider 迁移。新路径由 GM 分发成员，Transport 建链，Entity 统一投递拷贝。旧服务不再参与稳态 I/O。

关联文件　[F77](#f77)　[F09](#f9)　[F45](#f45)　[F28](#f28)　[F96](#f96)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 425 | [1–639](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L1) | — |

<a id="f50"></a>

### F50　urma_provider_control_server.h

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h`

**删除**　+0 / −111　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

旧 URMA 控制服务还承担 Provider 迁移。新路径由 GM 分发成员，Transport 建链，Entity 统一投递拷贝。旧服务不再参与稳态 I/O。

关联文件　[F77](#f77)　[F09](#f9)　[F45](#f45)　[F28](#f28)　[F96](#f96)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 426 | [1–111](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.h#L1) | — |

<a id="f51"></a>

### F51　urma_provider_device.cpp

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp`

**删除**　+0 / −121　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

旧 URMA Provider 设备包装退出。每卡上下文和注册交给多卡管理器，端点和通道仍归单卡 URMA。

关联文件　[F28](#f28)　[F45](#f45)　[F91](#f91)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 427 | [1–121](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.cpp#L1) | — |

<a id="f52"></a>

### F52　urma_provider_device.h

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h`

**删除**　+0 / −64　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

旧 URMA Provider 设备包装退出。每卡上下文和注册交给多卡管理器，端点和通道仍归单卡 URMA。

关联文件　[F28](#f28)　[F45](#f45)　[F91](#f91)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 428 | [1–64](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_device.h#L1) | — |

<a id="f53"></a>

### F53　urma_provider_protocol.cpp

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp`

**删除**　+0 / −147　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

删除 URMA 私有控制报文编解码，改由实体私有数据与切片 Key 承载所需资源。两种格式不能仅凭用途相近推断互通。

关联文件　[F09](#f9)　[F20](#f20)　[F28](#f28)　[F45](#f45)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 429 | [1–147](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.cpp#L1) | — |

<a id="f54"></a>

### F54　urma_provider_protocol.h

`src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.h`

**删除**　+0 / −34　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

删除 URMA 私有控制报文编解码，改由实体私有数据与切片 Key 承载所需资源。两种格式不能仅凭用途相近推断互通。

关联文件　[F09](#f9)　[F20](#f20)　[F28](#f28)　[F45](#f45)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 430 | [1–34](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_provider_protocol.h#L1) | — |

<a id="f55"></a>

### F55　urma_proxy_transport_manager.cpp

`src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp`

**删除**　+0 / −523　·　讲次 [9](./standalone-fusion-lectures.md#lesson-9)　·　[目录](#index)

旧 URMA Proxy 传输类退出。单卡承接网络 I/O，公共接口查询未完成数。同机允许 SHM 时另看内存段的本地加速分支。

关联文件　[F26](#f26)　[F45](#f45)　[F04](#f4)　[F13](#f13)　[F91](#f91)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 431 | [1–523](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L1) | — |

<a id="f56"></a>

### F56　urma_proxy_transport_manager.h

`src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.h`

**删除**　+0 / −89　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

旧 URMA Proxy 传输类退出。单卡承接网络 I/O，公共接口查询未完成数。同机允许 SHM 时另看内存段的本地加速分支。

关联文件　[F26](#f26)　[F45](#f45)　[F04](#f4)　[F13](#f13)　[F91](#f91)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 432 | [1–89](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.h#L1) | — |

<a id="f57"></a>

### F57　host_hcom_transport_manager.cpp

`src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp`

**修改**　+158 / −24　·　讲次 [9](./standalone-fusion-lectures.md#lesson-9)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

HCOM 统一接收 Host RDMA 两种部署。独立部署按 listenOnly 区分监听和主动连接，处理断链、移除和显式重连。融合仍用后台重连。

关联文件　[F61](#f61)　[F59](#f59)　[F05](#f5)　[F93](#f93)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 433 | [153](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L153) | [153–158](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L153) |
| 434 | — | [220–223](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L220) |
| 435 | — | [420–426](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L420) |
| 436 | [505](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L505) | [521](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L521) |
| 437 | [507–511](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L507) | [523–525](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L523) |
| 438 | — | [529–540](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L529) |
| 439 | [517–522](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L517) | [543–546](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L543) |
| 440 | [524](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L524) | [548](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L548) |
| 441 | [530](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L530) | [554](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L554) |
| 442 | — | [559–562](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L559) |
| 443 | — | [580–582](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L580) |
| 444 | — | [650–673](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L650) |
| 445 | [712–718](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L712) | [767–769](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L767) |
| 446 | [720](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L720) | [771–775](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L771) |
| 447 | — | [780–785](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L780) |
| 448 | [1233](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L1233) | [1294](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L1294) |
| 449 | — | [1299–1305](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L1299) |
| 450 | — | [1436–1453](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L1436) |
| 451 | — | [1483–1485](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L1483) |
| 452 | — | [1538–1541](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L1538) |
| 453 | — | [1622–1625](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L1622) |
| 454 | — | [1775–1811](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.cpp#L1775) |

<a id="f58"></a>

### F58　host_hcom_transport_manager.h

`src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.h`

**修改**　+18 / −0　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

HCOM 统一接收 Host RDMA 两种部署。独立部署按 listenOnly 区分监听和主动连接，处理断链、移除和显式重连。融合仍用后台重连。

关联文件　[F61](#f61)　[F59](#f59)　[F05](#f5)　[F93](#f93)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 455 | — | [27](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.h#L27) |
| 456 | — | [115–124](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.h#L115) |
| 457 | — | [126–131](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.h#L126) |
| 458 | — | [220](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/host/host_hcom_transport_manager.h#L220) |

<a id="f59"></a>

### F59　host_rdma_provider_service.cpp

`src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.cpp`

**删除**　+0 / −92　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

去掉 Host RDMA ProviderService 外壳。通用 Entity 注册池、导出 Key，通过 HCOM 监听，生命周期随传输管理器。

关联文件　[F09](#f9)　[F57](#f57)　[F61](#f61)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 459 | [1–92](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.cpp#L1) | — |

<a id="f60"></a>

### F60　host_rdma_provider_service.h

`src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.h`

**删除**　+0 / −39　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

去掉 Host RDMA ProviderService 外壳。通用 Entity 注册池、导出 Key，通过 HCOM 监听，生命周期随传输管理器。

关联文件　[F09](#f9)　[F57](#f57)　[F61](#f61)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 460 | [1–39](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/host/host_rdma_provider_service.h#L1) | — |

<a id="f61"></a>

### F61　standalone_host_rdma_transport_manager.cpp

`src/hybm/csrc/transport/protocol/host/standalone_host_rdma_transport_manager.cpp`

**删除**　+0 / −218　·　讲次 [9](./standalone-fusion-lectures.md#lesson-9)　·　[目录](#index)

独立 Host RDMA 子类不再单独存在。连接、通道发布和存活判断在 HcomTransportManager 内保留，独立语义用开关区分。

关联文件　[F57](#f57)　[F05](#f5)　[F93](#f93)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 461 | [1–218](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/host/standalone_host_rdma_transport_manager.cpp#L1) | — |

<a id="f62"></a>

### F62　standalone_host_rdma_transport_manager.h

`src/hybm/csrc/transport/protocol/host/standalone_host_rdma_transport_manager.h`

**删除**　+0 / −49　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

独立 Host RDMA 子类不再单独存在。连接、通道发布和存活判断在 HcomTransportManager 内保留，独立语义用开关区分。

关联文件　[F57](#f57)　[F05](#f5)　[F93](#f93)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 462 | [1–49](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/protocol/host/standalone_host_rdma_transport_manager.h#L1) | — |

<a id="f63"></a>

### F63　hybm_transport_manager.h

`src/hybm/csrc/transport/protocol/hybm_transport_manager.h`

**修改**　+13 / −0　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

TransportManager 从已有协议列表得到掩码，并提供 CurrentThreadPendingCount 默认实现。支持异步计数的管理器覆盖它，调用方不再识别旧 Proxy 类型。

关联文件　[F04](#f4)　[F09](#f9)　[F28](#f28)　[F45](#f45)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 463 | — | [87–95](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/hybm_transport_manager.h#L87) |
| 464 | — | [114–117](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/protocol/hybm_transport_manager.h#L114) |

<a id="f64"></a>

### F64　device_qp_manager.cpp

`src/hybm/csrc/transport/wrapper/hccp/device_qp_manager.cpp`

**修改**　+12 / −0　·　讲次 [9](./standalone-fusion-lectures.md#lesson-9)　·　[目录](#index)

ReserveListenPort 在需要监听的 rank 上先创建服务端 socket，再把实际端口交给发布方。避免端口冲突后双方仍使用旧值。

关联文件　[F34](#f34)　[F66](#f66)　[F94](#f94)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 465 | — | [61–72](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/device_qp_manager.cpp#L61) |

<a id="f65"></a>

### F65　device_qp_manager.h

`src/hybm/csrc/transport/wrapper/hccp/device_qp_manager.h`

**修改**　+1 / −0　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

ReserveListenPort 在需要监听的 rank 上先创建服务端 socket，再把实际端口交给发布方。避免端口冲突后双方仍使用旧值。

关联文件　[F34](#f34)　[F66](#f66)　[F94](#f94)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 466 | — | [72](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/device_qp_manager.h#L72) |

<a id="f66"></a>

### F66　joinable_ranks_qp_manager.cpp

`src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp`

**修改**　+5 / −8　·　讲次 [7](./standalone-fusion-lectures.md#lesson-7)、[9](./standalone-fusion-lectures.md#lesson-9)　·　[目录](#index)

BM 不再使用固定 BM_TAG。双方按排序后的 rank 对和服务端端口构造标签，关闭时清理监听 socket。共享路径的变化也需验证融合部署。

关联文件　[F64](#f64)　[F34](#f34)　[F95](#f95)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 467 | — | [110](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L110) |
| 468 | — | [224](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L224) |
| 469 | [967](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L967) | — |
| 470 | [969–973](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L969) | [970](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L970) |
| 471 | [975](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L975) | [972–973](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L972) |
| 472 | [977](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/transport/wrapper/hccp/joinable_ranks_qp_manager.cpp#L977) | — |

<a id="f67"></a>

### F67　hybm_stream_manager.cpp

`src/hybm/csrc/ts_engine/hybm_stream_manager.cpp`

**修改**　+20 / −15　·　讲次 [10](./standalone-fusion-lectures.md#lesson-10)　·　[目录](#index)

线程流缓存从仅按线程，改为区分线程和设备。退出时按实际流删除记录，避免同一线程操作多卡时串用流。

关联文件　[F30](#f30)　[F32](#f32)　[F34](#f34)　[F45](#f45)　[F83](#f83)　[F87](#f87)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 473 | — | [16](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L16) |
| 474 | — | [21](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L21) |
| 475 | [25](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L25) | [27](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L27) |
| 476 | [30](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L30) | [32](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L32) |
| 477 | [90](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L90) | [92](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L92) |
| 478 | [96](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L96) | [98](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L98) |
| 479 | [105–107](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L105) | — |
| 480 | [114](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L114) | [113](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L113) |
| 481 | [120](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L120) | [119](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L119) |
| 482 | [122](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L122) | [121–125](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L121) |
| 483 | [137](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L137) | [140](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L140) |
| 484 | [140](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L140) | — |
| 485 | [174–176](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L174) | [176–181](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/ts_engine/hybm_stream_manager.cpp#L176) |

<a id="f68"></a>

### F68　hybm_stream_manager.h

`src/hybm/csrc/ts_engine/hybm_stream_manager.h`

**修改**　+1 / −1　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

线程流缓存从仅按线程，改为区分线程和设备。退出时按实际流删除记录，避免同一线程操作多卡时串用流。

关联文件　[F30](#f30)　[F32](#f32)　[F34](#f34)　[F45](#f45)　[F83](#f83)　[F87](#f87)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 486 | [25](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/ts_engine/hybm_stream_manager.h#L25) | [25](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/ts_engine/hybm_stream_manager.h#L25) |

<a id="f69"></a>

### F69　dl_hccp_api.cpp

`src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.cpp`

**修改**　+2 / −18　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

删去专属 Provider 依赖的 Typical QP 与发送符号封装。端口状态查询仍作为可选符号加载，供 RDMA 筛卡。

关联文件　[F34](#f34)　[F40](#f40)　[F36](#f36)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 487 | [57–59](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.cpp#L57) | — |
| 488 | [71–81](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.cpp#L71) | — |
| 489 | [139](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.cpp#L139) | [125–126](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.cpp#L125) |
| 490 | [184–186](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.cpp#L184) | — |

<a id="f70"></a>

### F70　dl_hccp_api.h

`src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.h`

**修改**　+0 / −31　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

删去专属 Provider 依赖的 Typical QP 与发送符号封装。端口状态查询仍作为可选符号加载，供 RDMA 筛卡。

关联文件　[F34](#f34)　[F40](#f40)　[F36](#f36)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 491 | [51–53](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.h#L51) | — |
| 492 | [247–270](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.h#L247) | — |
| 493 | [347](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.h#L347) | — |
| 494 | [390–392](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/hybm/csrc/under_api/vendor/ascend/dl_hccp_api.h#L390) | — |

<a id="f71"></a>

### F71　smem_group_manager_def.h

`src/smem/csrc/config_store/smem_group_manager_def.h`

**修改**　+1 / −0　·　讲次 [6](./standalone-fusion-lectures.md#lesson-6)　·　[目录](#index)

组管理增加 STANDALONE 协议标识值 2，用于区分部署模式。具体角色另有字段，标识不决定使用 RDMA 还是 URMA。

关联文件　[F77](#f77)　[F72](#f72)　[F74](#f74)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 495 | — | [29](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/smem_group_manager_def.h#L29) |

<a id="f72"></a>

### F72　smem_group_manager_server.cpp

`src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp`

**修改**　+85 / −47　·　讲次 [6](./standalone-fusion-lectures.md#lesson-6)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

用实体信息和独立标识维护成员，过滤不必要的链路。正常退出符合条件时等待匹配的 REMOVE 确认或超时，同 rank 等待期间不能重新加入。

关联文件　[F71](#f71)　[F74](#f74)　[F75](#f75)　[F77](#f77)　[F97](#f97)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 496 | — | [20](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L20) |
| 497 | [32–42](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L32) | [33–34](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L33) |
| 498 | [44](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L44) | [36](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L36) |
| 499 | [72](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L72) | — |
| 500 | [76](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L76) | [67](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L67) |
| 501 | [84–87](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L84) | [75–78](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L75) |
| 502 | [90](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L90) | [81](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L81) |
| 503 | — | [181–185](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L181) |
| 504 | [213](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L213) | — |
| 505 | — | [211](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L211) |
| 506 | [272](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L272) | — |
| 507 | — | [369–371](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L369) |
| 508 | — | [377–383](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L377) |
| 509 | — | [394–405](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L394) |
| 510 | — | [416–420](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L416) |
| 511 | [432–442](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L432) | [454–460](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L454) |
| 512 | [514](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L514) | — |
| 513 | [564–565](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L564) | [581](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L581) |
| 514 | — | [828](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L828) |
| 515 | — | [831–845](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L831) |
| 516 | — | [869–871](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L869) |
| 517 | — | [971–981](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L971) |
| 518 | — | [1113–1116](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1113) |
| 519 | [1389–1400](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.cpp#L1389) | — |

<a id="f73"></a>

### F73　smem_group_manager_server.h

`src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h`

**修改**　+7 / −1　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

用实体信息和独立标识维护成员，过滤不必要的链路。正常退出符合条件时等待匹配的 REMOVE 确认或超时，同 rank 等待期间不能重新加入。

关联文件　[F71](#f71)　[F74](#f74)　[F75](#f75)　[F77](#f77)　[F97](#f97)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 520 | — | [257](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h#L257) |
| 521 | — | [394–399](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h#L394) |
| 522 | [399](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_group_manager_server.h#L399) | — |

<a id="f74"></a>

### F74　smem_message_packer.cpp

`src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp`

**修改**　+4 / −0　·　讲次 [6](./standalone-fusion-lectures.md#lesson-6)　·　[目录](#index)

链路查询响应可附带独立部署协议字节，读不到时回退 DEFAULT。只说明这条消息的读取策略，不能外推整组支持混部。

关联文件　[F71](#f71)　[F72](#f72)　[F97](#f97)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 523 | — | [491–493](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L491) |
| 524 | — | [540](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_message_packer.cpp#L540) |

<a id="f75"></a>

### F75　smem_tcp_config_store_server.cpp

`src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp`

**修改**　+2 / −1　·　讲次 [6](./standalone-fusion-lectures.md#lesson-6)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

TCP Store 处理 LEAVE 后把成功响应交给 ReplyAfterRemoval 发送。检查服务端的延迟条件和超时，不能等同设备完成。

关联文件　[F72](#f72)　[F73](#f73)　[F97](#f97)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 525 | [2017](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2017) | [2017–2018](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.cpp#L2017) |

<a id="f76"></a>

### F76　smem_tcp_config_store_server.h

`src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.h`

**修改**　+2 / −1　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

TCP Store 处理 LEAVE 后把成功响应交给 ReplyAfterRemoval 发送。检查服务端的延迟条件和超时，不能等同设备完成。

关联文件　[F72](#f72)　[F73](#f73)　[F97](#f97)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 526 | [212](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.h#L212) | [212–213](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/config_store/tcp_store/smem_tcp_config_store_server.h#L212) |

<a id="f77"></a>

### F77　smem_bm_entry.cpp

`src/smem/csrc/smem_bm/smem_bm_entry.cpp`

**修改**　+8 / −5　·　讲次 [1](./standalone-fusion-lectures.md#lesson-1)、[2](./standalone-fusion-lectures.md#lesson-2)、[3](./standalone-fusion-lectures.md#lesson-3)、[4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[6](./standalone-fusion-lectures.md#lesson-6)、[7](./standalone-fusion-lectures.md#lesson-7)、[9](./standalone-fusion-lectures.md#lesson-9)、[10](./standalone-fusion-lectures.md#lesson-10)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

BM 在 Join 标记独立部署。Provider 迁移的同步 G2G 从 Device URMA 扩至 Device RDMA，保留已有 SDMA 条件。ADD 和 ESTABLISH 是理解该变化的上下文。

关联文件　[F72](#f72)　[F09](#f9)　[F96](#f96)　[F97](#f97)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 527 | — | [301–303](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L301) |
| 528 | [489–490](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L489) | [492–493](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L492) |
| 529 | [492](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L492) | [495](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L495) |
| 530 | [496–497](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L496) | [499–500](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L499) |

<a id="f78"></a>

### F78　dcmi_stub.cpp

`test/ut/mock/dcmi_stub.cpp`

**修改**　+26 / −5　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

让 DCMI 桩模拟部分索引查询失败、全失败及多个候选，验证选端点的容错和歧义处理。

关联文件　[F25](#f25)　[F91](#f91)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 531 | — | [19–21](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/mock/dcmi_stub.cpp#L19) |
| 532 | — | [43–54](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/mock/dcmi_stub.cpp#L43) |
| 533 | [42](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/mock/dcmi_stub.cpp#L42) | — |
| 534 | [46](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/mock/dcmi_stub.cpp#L46) | [60](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/mock/dcmi_stub.cpp#L60) |
| 535 | [52–54](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/mock/dcmi_stub.cpp#L52) | — |
| 536 | — | [69–78](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/mock/dcmi_stub.cpp#L69) |

<a id="f79"></a>

### F79　hybm_compose_data_op_test.cpp

`test/ut/testcase/hybm/data_operator/hybm_compose_data_op_test.cpp`

**修改**　+9 / −3　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

同一批量入口依次模拟本地 URMA 返回失败、成功、未接管。只有未接管允许走普通 SHM。

关联文件　[F13](#f13)　[未改动的 hybm_compose_data_op.cpp](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/src/hybm/csrc/data_operation/host/hybm_compose_data_op.cpp#L267)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 537 | [1160–1161](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/data_operator/hybm_compose_data_op_test.cpp#L1160) | [1160–1163](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/data_operator/hybm_compose_data_op_test.cpp#L1160) |
| 538 | — | [1166–1169](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/data_operator/hybm_compose_data_op_test.cpp#L1166) |
| 539 | [1167](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/data_operator/hybm_compose_data_op_test.cpp#L1167) | [1173](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/data_operator/hybm_compose_data_op_test.cpp#L1173) |

<a id="f80"></a>

### F80　hybm_data_op_host_rdma_test.cpp

`test/ut/testcase/hybm/data_operator/hybm_data_op_host_rdma_test.cpp`

**修改**　+8 / −2　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

由独立 HCOM 子类桩切换到打开 standalone 标志的公共 HCOM 桩，保持旧调用场景。

关联文件　[F05](#f5)　[F57](#f57)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 540 | [17](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/data_operator/hybm_data_op_host_rdma_test.cpp#L17) | [17](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/data_operator/hybm_data_op_host_rdma_test.cpp#L17) |
| 541 | [232](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/data_operator/hybm_data_op_host_rdma_test.cpp#L232) | [232–238](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/data_operator/hybm_data_op_host_rdma_test.cpp#L232) |

<a id="f81"></a>

### F81　hybm_copy_group_classifier_test.cpp

`test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp`

**修改**　+31 / −71　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

输入使用分段后的地址信息，检查本地与网络分组。窗口解析的部分职责转移到内存段测试。

关联文件　[F07](#f7)　[F13](#f13)　[F82](#f82)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 542 | [28](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L28) | [28](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L28) |
| 543 | [32](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L32) | — |
| 544 | [34](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L34) | — |
| 545 | [62](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L62) | [60](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L60) |
| 546 | [66–67](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L66) | [64–66](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L64) |
| 547 | [71–72](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L71) | [70–74](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L70) |
| 548 | [76–78](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L76) | [78](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L78) |
| 549 | [82–83](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L82) | [82](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L82) |
| 550 | [87–89](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L87) | [86](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L86) |
| 551 | [92–98](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L92) | — |
| 552 | [101](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L101) | — |
| 553 | [104–124](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L104) | [93–107](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L93) |
| 554 | [127–146](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L127) | [110](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L110) |
| 555 | — | [112–113](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L112) |
| 556 | [150–155](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/entity/hybm_copy_group_classifier_test.cpp#L150) | — |

<a id="f82"></a>

### F82　hybm_entity_default_test.cpp

`test/ut/testcase/hybm/hybm_entity_default_test.cpp`

**修改**　+224 / −109　·　讲次 [2](./standalone-fusion-lectures.md#lesson-2)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

检查端点先于 Key、零容量端、单笔和批量的原始索引、跨越有效切片尾部、连接选择和失败清理。A5 用例先设置 Entity 角色与容量，初始化后才写段角色。模拟传输不能代替设备实测。

关联文件　[F09](#f9)　[F07](#f7)　[F13](#f13)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 557 | [21](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L21) | [21](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L21) |
| 558 | [31](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L31) | — |
| 559 | [173](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L173) | [172–173](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L172) |
| 560 | — | [175–176](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L175) |
| 561 | [196–259](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L196) | — |
| 562 | — | [280–286](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L280) |
| 563 | [476–477](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L476) | [421](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L421) |
| 564 | [496](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L496) | [440](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L440) |
| 565 | [498](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L498) | — |
| 566 | [664–685](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L664) | — |
| 567 | — | [867–898](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L867) |
| 568 | [991](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L991) | [944](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L944) |
| 569 | — | [1232–1351](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1232) |
| 570 | [1436](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1436) | [1509](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1509) |
| 571 | [1440](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1440) | [1513](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1513) |
| 572 | [1458](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1458) | [1531](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1531) |
| 573 | — | [1538–1551](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1538) |
| 574 | [1480](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1480) | [1567](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1567) |
| 575 | — | [1603–1623](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1603) |
| 576 | [1537](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1537) | [1645](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1645) |
| 577 | — | [1889](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1889) |
| 578 | — | [1893–1894](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1893) |
| 579 | [1812–1814](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1812) | [1923–1926](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1923) |
| 580 | — | [1929](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1929) |
| 581 | [1828–1831](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1828) | [1941–1943](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1941) |
| 582 | [1867](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1867) | [1979](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1979) |
| 583 | [1869](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1869) | [1981](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L1981) |
| 584 | [2004](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L2004) | [2116](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L2116) |
| 585 | — | [2119–2121](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entity_default_test.cpp#L2119) |

<a id="f83"></a>

### F83　hybm_entry_test.cpp

`test/ut/testcase/hybm/hybm_entry_test.cpp`

**修改**　+2 / −2　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

线程通知从单对象改为按设备保存，核对反初始化能释放。

关联文件　[F34](#f34)　[F67](#f67)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 586 | [164](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entry_test.cpp#L164) | [164](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entry_test.cpp#L164) |
| 587 | [170](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/hybm_entry_test.cpp#L170) | [170](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/hybm_entry_test.cpp#L170) |

<a id="f84"></a>

### F84　hybm_conn_based_segment_test.cpp

`test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp`

**修改**　+133 / −87　·　讲次 [3](./standalone-fusion-lectures.md#lesson-3)　·　[目录](#index)

区分纯 RDMA 和显式 SHM，检查文件池或 memfd 的所有权和回收，以及文件替换后重映射。实际执行受环境限制。

关联文件　[F12](#f12)　[F13](#f13)　[F02](#f2)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 588 | — | [43–44](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L43) |
| 589 | — | [162](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L162) |
| 590 | [164–165](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L164) | [167–170](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L167) |
| 591 | [173–175](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L173) | [178–186](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L178) |
| 592 | [178–181](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L178) | [189–196](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L189) |
| 593 | [218](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L218) | [233](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L233) |
| 594 | [224](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L224) | [239](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L239) |
| 595 | — | [489–492](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L489) |
| 596 | [740–747](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L740) | [759–760](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L759) |
| 597 | [886](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L886) | [899](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L899) |
| 598 | [889](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L889) | [902](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L902) |
| 599 | [901](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L901) | [914](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L914) |
| 600 | [915–917](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L915) | [928–934](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L928) |
| 601 | [967](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L967) | [984](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L984) |
| 602 | [997](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L997) | [1014](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1014) |
| 603 | [1001–1002](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1001) | — |
| 604 | [1004](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1004) | [1019](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1019) |
| 605 | [1006–1009](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1006) | [1021](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1021) |
| 606 | [1011](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1011) | [1023](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1023) |
| 607 | [1013](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1013) | [1025–1027](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1025) |
| 608 | [1083](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1083) | [1097](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1097) |
| 609 | [1089–1090](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1089) | [1103–1124](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1103) |
| 610 | [1141](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1141) | [1175](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1175) |
| 611 | [1203–1204](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1203) | [1237](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1237) |
| 612 | — | [1239](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1239) |
| 613 | [1211](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1211) | [1245](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1245) |
| 614 | — | [1255](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1255) |
| 615 | [1224–1237](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1224) | [1259–1260](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1259) |
| 616 | [1241–1250](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1241) | — |
| 617 | — | [1273–1300](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1273) |
| 618 | [1265–1266](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1265) | — |
| 619 | [1294–1296](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1294) | [1333–1335](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1333) |
| 620 | [1310](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1310) | [1349](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1349) |
| 621 | [1347](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1347) | [1386](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1386) |
| 622 | [1349–1361](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1349) | [1388–1407](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/mm/hybm_conn_based_segment_test.cpp#L1388) |

<a id="f85"></a>

### F85　compose_transport_manager_test.cpp

`test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp`

**修改**　+304 / −14　·　讲次 [4](./standalone-fusion-lectures.md#lesson-4)、[5](./standalone-fusion-lectures.md#lesson-5)、[7](./standalone-fusion-lectures.md#lesson-7)、[8](./standalone-fusion-lectures.md#lesson-8)、[10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

检查双方选同一对卡、损坏描述拒绝、逐卡 DVA、部分失败的回滚和重试、旧路由保留、批量已提交卡同步，以及两种部署共用 HCOM。

关联文件　[F26](#f26)　[F28](#f28)　[F57](#f57)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 623 | — | [19–20](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L19) |
| 624 | [21](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L21) | [23](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L23) |
| 625 | [67](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L67) | [69](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L69) |
| 626 | [191–192](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L191) | [193–194](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L193) |
| 627 | — | [206](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L206) |
| 628 | — | [224–225](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L224) |
| 629 | [405](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L405) | [410](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L410) |
| 630 | [429](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L429) | [434](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L434) |
| 631 | [1056](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1056) | [1061](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1061) |
| 632 | [1076](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1076) | [1081](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1081) |
| 633 | [1905](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1905) | [1910](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1910) |
| 634 | [1911](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1911) | [1916](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1916) |
| 635 | [1915–1916](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1915) | [1920](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1920) |
| 636 | [1920](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1920) | [1924](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1924) |
| 637 | [1925](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1925) | [1929–2215](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/compose/compose_transport_manager_test.cpp#L1929) |

<a id="f86"></a>

### F86　device_rdma_aicpu_transport_manager_test.cpp

`test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp`

**修改**　+39 / −28　·　讲次 [10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

一张卡的 Synchronize 不能消费另一张卡的待完成批次。

关联文件　[F30](#f30)　[F31](#f31)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 638 | [152](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L152) | [152](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L152) |
| 639 | [160](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L160) | [160](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L160) |
| 640 | [349–351](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L349) | [349](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L349) |
| 641 | [365](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L365) | [363](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L363) |
| 642 | [370–372](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L370) | [368–370](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L368) |
| 643 | [555](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L555) | [553](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L553) |
| 644 | [559](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L559) | [557](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L557) |
| 645 | [565](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L565) | [563](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L563) |
| 646 | [570](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L570) | [568–570](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L568) |
| 647 | — | [647–657](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L647) |
| 648 | [664](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L664) | [675](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L675) |
| 649 | [684](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L684) | [695](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L695) |
| 650 | [690](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L690) | [701](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L701) |
| 651 | [723–728](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L723) | [734–739](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L734) |
| 652 | [762](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L762) | [773](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L773) |
| 653 | [778](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L778) | [789](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L789) |
| 654 | [798](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L798) | [809](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L809) |
| 655 | [800](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L800) | [811](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L811) |
| 656 | [922](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L922) | [933](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L933) |
| 657 | [961](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L961) | [972](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_aicpu_transport_manager_test.cpp#L972) |

<a id="f87"></a>

### F87　device_rdma_hcomm_transport_manager_test.cpp

`test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager_test.cpp`

**修改**　+48 / −0　·　讲次 [10](./standalone-fusion-lectures.md#lesson-10)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

同线程不同打开代次只同步当前实例，完成流按传输逻辑设备获取。

关联文件　[F32](#f32)　[F67](#f67)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 658 | — | [30](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager_test.cpp#L30) |
| 659 | — | [845–891](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_hcomm_transport_manager_test.cpp#L845) |

<a id="f88"></a>

### F88　device_rdma_transport_manager_test.cpp

`test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp`

**修改**　+181 / −576　·　讲次 [9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

连接零容量 rank、检查实时 QP、共享设备引用和最后一次释放、每卡 DVA 及错误释放。旧测试的删减见[第 3 节](#old-tests)。

关联文件　[F34](#f34)　[F89](#f89)　[F90](#f90)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 660 | [19](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L19) | — |
| 661 | [26–27](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L26) | — |
| 662 | [32–35](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L32) | — |
| 663 | [54–104](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L54) | — |
| 664 | — | [49–52](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L49) |
| 665 | — | [59–62](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L59) |
| 666 | — | [71–73](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L71) |
| 667 | — | [88–90](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L88) |
| 668 | — | [305](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L305) |
| 669 | [351](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L351) | [308](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L308) |
| 670 | [596](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L596) | [553](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L553) |
| 671 | — | [555](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L555) |
| 672 | — | [557–575](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L557) |
| 673 | [600](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L600) | [577–591](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L577) |
| 674 | — | [593–597](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L593) |
| 675 | [605–607](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L605) | [601–613](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L601) |
| 676 | — | [709](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L709) |
| 677 | — | [738–739](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L738) |
| 678 | — | [755–847](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L755) |
| 679 | — | [985–986](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L985) |
| 680 | [1002](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1002) | — |
| 681 | — | [1114–1121](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1114) |
| 682 | [1013](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1013) | [1124](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1124) |
| 683 | — | [1130](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1130) |
| 684 | [1024–1025](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1024) | [1136](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1136) |
| 685 | [1027](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1027) | — |
| 686 | [1029–1535](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1029) | [1139–1140](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/rdma/device_rdma_transport_manager_test.cpp#L1139) |

<a id="f89"></a>

### F89　provider_rdma_path_test.cpp

`test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp`

**删除**　+0 / −433　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

旧 Provider RDMA 专属路径随实现删除。新测试分布在设备、路由与实体层，不能据此宣称旧场景逐项等价覆盖。

关联文件　[F38](#f38)　[F40](#f40)　[F43](#f43)　[F85](#f85)　[F88](#f88)　[F82](#f82)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 687 | [1–433](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/provider_rdma_path_test.cpp#L1) | — |

<a id="f90"></a>

### F90　rdma_provider_completion_test.cpp

`test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp`

**删除**　+0 / −440　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

旧完成队列测试退出。按 AICPU、HCOMM、原生 RDMA 以及多卡失败同步分别查看新证据。

关联文件　[F36](#f36)　[F86](#f86)　[F87](#f87)　[F88](#f88)　[F85](#f85)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 688 | [1–440](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/rdma/rdma_provider_completion_test.cpp#L1) | — |

<a id="f91"></a>

### F91　device_urma_transport_manager_test.cpp

`test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp`

**修改**　+58 / −101　·　讲次 [8](./standalone-fusion-lectures.md#lesson-8)、[9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

覆盖端点部分失败、全失败、配对歧义、双向匹配以及端口选择。

关联文件　[F45](#f45)　[F25](#f25)　[F78](#f78)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 689 | — | [33](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L33) |
| 690 | [43](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L43) | — |
| 691 | — | [1605–1620](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L1605) |
| 692 | [2161](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L2161) | [2177–2180](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L2177) |
| 693 | [5315](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5315) | [5334–5360](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5334) |
| 694 | [5319–5320](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5319) | [5364](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5364) |
| 695 | — | [5368](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5368) |
| 696 | [5325](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5325) | — |
| 697 | [5327](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5327) | [5371](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5371) |
| 698 | [5329–5330](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5329) | [5373–5376](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5373) |
| 699 | [5335–5380](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5335) | — |
| 700 | [5387](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5387) | [5387](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5387) |
| 701 | [5390–5392](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5390) | [5390](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5390) |
| 702 | [5403–5413](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5403) | — |
| 703 | [5421–5422](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5421) | [5408](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5408) |
| 704 | [5426–5454](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/device_urma_transport_manager_test.cpp#L5426) | — |

<a id="f92"></a>

### F92　provider_urma_path_test.cpp

`test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp`

**删除**　+0 / −411　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

旧 URMA 专用路径测试随控制服务删除。关注新端点配对、同机批量回退和 BM 迁移测试，双节点仍需实测。

关联文件　[F49](#f49)　[F55](#f55)　[F91](#f91)　[F79](#f79)　[F96](#f96)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 705 | [1–411](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L1) | — |

<a id="f93"></a>

### F93　host_hcom_transport_manager_test.cpp

`test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp`

**修改**　+56 / −38　·　讲次 [9](./standalone-fusion-lectures.md#lesson-9)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

检查整批 rank 校验、Proxy 主动连接、Provider 监听、池 Key 生命周期和断链竞争。

关联文件　[F57](#f57)　[F61](#f61)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 706 | [28](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L28) | — |
| 707 | [32](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L32) | — |
| 708 | — | [993–1011](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L993) |
| 709 | [2124](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2124) | [2141](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2141) |
| 710 | [2138](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2138) | [2155–2156](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2155) |
| 711 | [2140](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2140) | — |
| 712 | [2185](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2185) | [2202](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2202) |
| 713 | [2195](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2195) | [2212–2213](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2212) |
| 714 | — | [2215](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2215) |
| 715 | [2203](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2203) | [2222](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2222) |
| 716 | [2207](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2207) | — |
| 717 | [2214](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2214) | — |
| 718 | [2217](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2217) | [2234](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2234) |
| 719 | [2221](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2221) | [2238–2239](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2238) |
| 720 | [2234](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2234) | [2252](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2252) |
| 721 | [2256–2269](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2256) | [2274–2290](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2274) |
| 722 | [2278–2282](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2278) | [2299](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2299) |
| 723 | [2286](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2286) | [2303](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2303) |
| 724 | [2289](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2289) | [2306–2307](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2306) |
| 725 | [2291](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2291) | — |
| 726 | [2295](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2295) | [2312](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2312) |
| 727 | [2322](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2322) | [2339](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2339) |
| 728 | [2328](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2328) | [2345–2346](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/protocol/host/host_hcom_transport_manager_test.cpp#L2345) |

<a id="f94"></a>

### F94　fixed_ranks_qp_manager_test.cpp

`test/ut/testcase/hybm/transport/wrapper/hccp/fixed_ranks_qp_manager_test.cpp`

**修改**　+20 / −0　·　讲次 [9](./standalone-fusion-lectures.md#lesson-9)　·　[目录](#index)

端口冲突后必须返回实际绑定端口，避免给对端错误地址。

关联文件　[F64](#f64)　[F34](#f34)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 729 | — | [340–359](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/wrapper/hccp/fixed_ranks_qp_manager_test.cpp#L340) |

<a id="f95"></a>

### F95　joinable_ranks_qp_manager_test.cpp

`test/ut/testcase/hybm/transport/wrapper/hccp/joinable_ranks_qp_manager_test.cpp`

**修改**　+20 / −4　·　讲次 [9](./standalone-fusion-lectures.md#lesson-9)　·　[目录](#index)

两端计算一致的 BM 标签，同 IP 不同 rank 或监听端口可以区分。

关联文件　[F66](#f66)　[F34](#f34)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 730 | — | [193](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/wrapper/hccp/joinable_ranks_qp_manager_test.cpp#L193) |
| 731 | [194–197](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/hybm/transport/wrapper/hccp/joinable_ranks_qp_manager_test.cpp#L194) | [195–213](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/hybm/transport/wrapper/hccp/joinable_ranks_qp_manager_test.cpp#L195) |

<a id="f96"></a>

### F96　smem_bm_test.cpp

`test/ut/testcase/smem/smem_bm_test.cpp`

**修改**　+37 / −11　·　讲次 [10](./standalone-fusion-lectures.md#lesson-10)　·　[目录](#index)

同步 Device RDMA 与 URMA 迁移、AUTO 和既有 SDMA 主机方向。其余不支持的请求应在派发前失败。

关联文件　[F77](#f77)　[F09](#f9)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 732 | [1358–1367](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/smem/smem_bm_test.cpp#L1358) | [1358–1373](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/smem_bm_test.cpp#L1358) |
| 733 | — | [1377–1395](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/smem_bm_test.cpp#L1377) |
| 734 | [1381](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/smem/smem_bm_test.cpp#L1381) | [1406–1407](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/smem_bm_test.cpp#L1406) |

<a id="f97"></a>

### F97　test_group_manager.cpp

`test/ut/testcase/smem/store/test_group_manager.cpp`

**修改**　+81 / −4　·　讲次 [6](./standalone-fusion-lectures.md#lesson-6)、[11](./standalone-fusion-lectures.md#lesson-11)、[12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

核对建链前读取实体、独立部署等待匹配 REMOVE 或超时、融合退组立即回复。

关联文件　[F72](#f72)　[F75](#f75)　[F77](#f77)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 735 | — | [20](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L20) |
| 736 | — | [293–336](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L293) |
| 737 | — | [1032–1063](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L1032) |
| 738 | — | [1089–1091](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L1089) |
| 739 | [1110–1113](https://gitcode.com/Ascend/memfabric_hybrid/blob/86e4ccd57361c54b5b8848861658b47199ed28c2/test/ut/testcase/smem/store/test_group_manager.cpp#L1110) | [1190](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/smem/store/test_group_manager.cpp#L1190) |

<a id="f98"></a>

### F98　mf_net_test.cpp

`test/ut/testcase/utils/mf_net_test.cpp`

**修改**　+12 / −0　·　讲次 [12](./standalone-fusion-lectures.md#lesson-12)　·　[目录](#index)

验证随机 TCP 端口选择跳过排除项，候选耗尽返回 0。该辅助函数没有在本 PR 改写，这个测试只提供局部证据。

关联文件　[F94](#f94)　[F64](#f64)

| 块序号 | master 行 | PR 行 |
| ---: | --- | --- |
| 740 | — | [18](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/utils/mf_net_test.cpp#L18) |
| 741 | — | [61–71](https://gitcode.com/nbbb24/memfabric_hybrid/blob/c27a073aba62ace9dae209524b3b4f52b2ee469a/test/ut/testcase/utils/mf_net_test.cpp#L61) |

<a id="method"></a>

## 6　如何复核

在 memfabric_hybrid 仓库且两个提交都可读时运行下列命令。关闭重命名检测以维持同一编号，零上下文使相邻但中间有未改行的修改分开。更换上下文长度会改变块数。

```sh
base=86e4ccd57361c54b5b8848861658b47199ed28c2
head=c27a073aba62ace9dae209524b3b4f52b2ee469a
git merge-base "$base" "$head"
git diff --no-renames --shortstat "$base" "$head"
git diff --no-renames --numstat "$base" "$head"
git diff --no-renames --no-color --no-ext-diff -U0 "$base" "$head" | grep -c '^@@ '
```

本次检查逐文件读取两个版本，核对每一块的增删行数之和与 numstat 相符，核对旧行数加净变化等于新行数。再比对 [PR1949.html](./PR1949.html) 保存的源码行、差异块、路径和提交号。Markdown 链接按提交、文件和行号核对，未对外部网站逐页做浏览器可用性测试。

本次范围是文档和静态对照，没有执行 UT、ST 或设备实验。讲义中的代码片段用于阅读，实际编译与运行以固定提交的完整代码为准。

[返回十二讲](./standalone-fusion-lectures.md) · [文件目录](#index) · [测试去向](#old-tests)
