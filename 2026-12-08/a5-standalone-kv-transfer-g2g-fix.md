# A5 standalone Provider G2G 复制修复

代码已提交到 `kv_trans` 的 `f0c247b1`。原实测中 A→B 临时链已建立，`smem_bm_copy(..., SMEMB_COPY_G2G, 0)` 在查找 B 的全局 GVA 登记时返回 `-2017`，HCOMM 写入尚未发起。Provider 的临时主动端此前只执行握手，源 DRAM 池登记在被动端。 [修复提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/f0c247b10436275112dbc67243c4dd5e2d841204) · [原实测报告](a5-standalone-kv-transfer.md)

## 调用与数据路径

原 G2G 探针可以直接复跑。源 Provider 使用原来的 BM 句柄，传入本地 DRAM 池的源 GVA、目标 Provider 的 DRAM 池 GVA 和长度，调用顺序如下。

```c
smem_config_store_create_link(store, src_rank, dst_rank, timeout_ms, &link);
smem_bm_copy(src_handle, &params, SMEMB_COPY_G2G, 0);
smem_config_store_close_link(store, link, timeout_ms);
```

应用应检查每步返回码。创建成功后，调用方通过 `close_link` 收回该临时链；即使复制返回错误，仍需关闭已创建的链。

1. SMEM 根据 Provider 角色和 `HOST_SHM | DEVICE_URMA` 能力，将同步 G2G 派发到迁移客户端。Proxy 继续通过标准 `hybm_data_copy` 派发。 [SMEM 入口](https://gitcode.com/nbbb24/memfabric_hybrid/blob/f0c247b10436275112dbc67243c4dd5e2d841204/src/smem/csrc/smem_bm/smem_bm_entry.cpp#L523) · [HYBM 转接](https://gitcode.com/nbbb24/memfabric_hybrid/blob/f0c247b10436275112dbc67243c4dd5e2d841204/src/hybm/csrc/entity/hybm_entity_default.cpp#L590)
2. 源 Provider 在首条迁移链建链时，复用首张可见设备已有的 Host→Device 映射，将自己的 DRAM 池注册到主动 URMA 端点。复制时用源 GVA 相对本地池起点的偏移计算 HVA，再由已有 URMA 传输层转换为设备地址。 [源池校验和注册](https://gitcode.com/nbbb24/memfabric_hybrid/blob/f0c247b10436275112dbc67243c4dd5e2d841204/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp#L406)
3. 主动端从通过校验的 OFFER 保存目标池基址和大小。复制按目标 GVA 匹配已就绪的临时连接，检查整个目标范围，复用 `WriteRemote` 提交写入并同步完成。临时状态保存在独立的迁移客户端，常驻链路由原有路径管理。 [目标池匹配和同步写](https://gitcode.com/nbbb24/memfabric_hybrid/blob/f0c247b10436275112dbc67243c4dd5e2d841204/src/hybm/csrc/transport/protocol/device/urma/urma_proxy_transport_manager.cpp#L471)
4. 关链排空该临时连接。最后一条出向链关闭时释放主动端注册。主动端清理失败时保留其借用的被动端设备映射，后续清理可继续使用原有资源保留机制。 [Provider 清理](https://gitcode.com/nbbb24/memfabric_hybrid/blob/f0c247b10436275112dbc67243c4dd5e2d841204/src/hybm/csrc/transport/protocol/device/urma/urma_provider_control_server.cpp)

## 验证

| 检查 | 结果 |
| --- | --- |
| 聚焦 GoogleTest | 5 个用例通过。使用本次变更的方法体和传输桩，覆盖目标选择、偏移、越界、断链、同步错误和 Proxy 派发。 |
| Linux x86_64 目标交叉编译 | 本次修改的 5 个生产 C++ 源文件通过。 |
| 仓库 UT | 已启动 `run_ut.sh --fast`，Windows 构建在 HCOM 链接前缺少 `libboundscheck.so`，仓库测试程序未启动。Linux 测试机连接未建立。 |

仓库用例覆盖 Provider 分流、源映射复用、同步写、范围校验、关链后拒绝复制和现有 Proxy 写入。 [SMEM 回归用例](https://gitcode.com/nbbb24/memfabric_hybrid/blob/f0c247b10436275112dbc67243c4dd5e2d841204/test/ut/testcase/smem/smem_bm_entry_test.cpp#L632) · [URMA 回归用例](https://gitcode.com/nbbb24/memfabric_hybrid/blob/f0c247b10436275112dbc67243c4dd5e2d841204/test/ut/testcase/hybm/transport/protocol/device/urma/provider_urma_path_test.cpp#L372)

在 aarch64 上可运行以下命令。

```bash
MF_UT_BUILD_TYPE=DEBUG bash script/run_ut.sh --fast 'Migration*:*ProviderUrmaPathTest*:*ProxyG2GKeepsStandardCopyPath'
```

## A5 实机待确认

- 用修复后的 SDK 运行原三 rank 探针，检查 SDK 提交号、`G2G=0`、B 在关链前对 64 KiB 逐字节比对零差异，以及 FNV-1a 为 `8fd32149804bc567`。
- 核对 A 在主动端注册源 DRAM、写入使用正确的源及目的池偏移，并且同步返回后 B 的目标数据可见。原报告中 B 的目标偏移为 `0x80000`。
- 检查关链及同方向重建链，确认临时 channel 和主动端 MR 被回收，关链后的同一 GVA 复制返回 `SMEM_NOT_CONNECTED`。在建链前和关链后复跑 Proxy 的 `H2GH/GH2H` 基线并逐字节核对。
