# A5 standalone 三逻辑节点 Provider 拷贝验证

## 结果

**构建失败，运行验证未执行。** 2026-12-09 北京时间，GitCode fork 的 `provider_link_master` 出现新提交 `0fbc0fdfbeb5848fd5da5d4e688598f356ecbfb7`（`fix(hybm): reuse provider copy paths and recover URMA links`）。远端查询、检出的源码 HEAD 和构建配置中的 `GIT_LAST_COMMIT` 均指向该提交。C++ 编译在 `MemEntityDefault::ProviderReachTypes()` 处退出，未生成安装包，因此 Proxy 基线、Provider 自动建链、批量与单条拷贝及目标端数据一致性均无本轮结果。[GitCode 提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/0fbc0fdfbeb5848fd5da5d4e688598f356ecbfb7?ref=provider_link_master)

## 环境与空闲卡

| 项目 | 实际情况 |
| --- | --- |
| 测试主机 | `141.61.73.104`，Ascend 950DT，`npu-smi` 版本 `26.3.0.b070` |
| 构建镜像 | vLLM Ascend A5 `nightly-ci-main-a5-openeuler-cann9.3.0_20261203200000-20261205-r228` |
| 镜像 ID | `sha256:25cdfc19e13a8e3e7c7cbf9138fca0a005dbd93b2b7ef1149ceff8f9e85a4ff0` |
| 编译器与构建参数 | GCC 12.3.1（openEuler `12.3.1-110.oe2403sp4`），RELEASE、NPU、Python ON，CMake + Ninja，`MF_BUILD_JOBS=6` |
| 实验目录 | `/home/sxy/a5-provider-link-master-0fbc0fdf-20261209-174332-NjcEXL` |

17:43:33 在构建前运行 `npu-smi info`。NPU 0、1、2、3、5、6、7 的健康状态为 `OK`，NPU 4 为 `Critical`。8 张卡各有一个现有的 `VLLMWorker_DP` 进程，每个进程占用 90,016 MB。17:46:44 开始的复核仍看到相同进程占用全部 8 张卡。本轮构建和最小语法复现的容器均未映射 NPU。未启动硬件测试进程，也未停止现有任务。

## 构建及实验顺序

| 顺序 | 步骤 | 结果 |
| ---: | --- | --- |
| 1 | 拉取远端分支，在独立目录切换到 `provider_link_master` 并固定完整 SHA | 17:45:25 成功 |
| 2 | `MF_BUILD_JOBS=6 bash script/build_and_pack_run.sh` | 17:45:26 开始，17:45:47 编译失败，退出码 1 |
| 3 | `bash output/memfabric_hybrid-*.run` | 未执行，`output` 中无对应安装包 |
| 4 | `mfcli kernel install --soc-version A5`，随后 `mfcli kernel info` | 未执行 |
| 5 | 启动 3 个 Provider 和 4 个 Proxy，验证建链、批量与单条拷贝 | 未执行 |

时间均为北京时间（UTC+08:00）。原始构建日志在实验目录的 `logs/build-install.log`，构建前的卡状态在 `logs/npu-pre-build.log`。报告写入前再次查询，远端 HEAD 仍为本轮提交。

## 编译根因

首个致命错误位于 `src/hybm/csrc/entity/hybm_entity_default.cpp:2244`。用 `git blame` 核对，该行由本轮提交引入。

```text
In member function 'hybm_data_op_type ock::mf::MemEntityDefault::ProviderReachTypes(uint32_t) const':
error: enumerated and non-enumerated type in conditional expression [-Werror=extra]
cc1plus: all warnings being treated as errors
ninja: build stopped: subcommand failed.
```

```cpp
return static_cast<hybm_data_op_type>(connected ? HYBM_DOP_TYPE_DEVICE_URMA : 0U);
```

`HYBM_DOP_TYPE_DEVICE_URMA` 来自 `hybm_data_op_type` 枚举，另一分支的 `0U` 是 `unsigned int`。外层转换发生在条件表达式确定类型之后，所以该写法仍会触发 GCC 的 `-Wextra` 诊断。正式构建启用了 `-Werror`，因此编译终止。这是新提交引入的源码构建缺陷。NPU 占用另外阻止了硬件用例启动。

`src/hybm/include/hybm_def.h` 已定义同一枚举中的 `HYBM_DOP_TYPE_DEFAULT = 0U`。可将两个分支统一为枚举值，保持已建链时返回 URMA 位、未建链时返回零：

```cpp
return connected ? HYBM_DOP_TYPE_DEVICE_URMA : HYBM_DOP_TYPE_DEFAULT;
```

在同一镜像中使用实际的 `hybm_def.h`，以 `-std=gnu++17 -Wextra -Werror -fsyntax-only` 分别验证两种表达式。原表达式重现同一错误并返回 1，使用 `HYBM_DOP_TYPE_DEFAULT` 的表达式返回 0，并通过了枚举零值的 `static_assert`。这项验证覆盖该行的编译诊断。分支源码保持原样，未对候选修复执行完整构建。

## 用例状态

计划在单台物理服务器上模拟 A、B、C 三个 A5 standalone 逻辑节点，每个节点 1 个 Provider，Proxy 分配为 `1+1+2`。

| 逻辑节点 | Provider rank / 计划 NPU | Proxy rank / 计划 NPU |
| --- | --- | --- |
| A | 0 / 0 | 3 / 3 |
| B | 1 / 1 | 4 / 5 |
| C | 2 / 2 | 5 / 6，6 / 7 |

| 用例 | 验证内容 | 本轮结果 |
| --- | --- | --- |
| Proxy 基线与自动建链 | 四个 Proxy 向归属 Provider 写入并读回 64 KiB，确认 C→A、C→B 两条 Provider 链路 | 未执行 |
| C 单次批量拷贝到 A 与 B | 一次 `smem_bm_copy_batch` 提交 32,761 个交错描述符，A 收 16,381 项，B 收 16,380 项。A、B 独立逐字节校验载荷、槽尾与首尾保护区 | 未执行，无接口返回码或校验数据 |
| C→A 单条拷贝 | 一次 `smem_bm_copy` 传输 65,536 字节。A 校验载荷和首尾保护区，同时确认 B 的目标区仍为预填值 | 未执行，无接口返回码或校验数据 |
| C→B 单条拷贝 | 一次 `smem_bm_copy` 传输 131,072 字节。B 校验载荷和首尾保护区，同时复核 A 的接收区 | 未执行，无接口返回码或校验数据 |
