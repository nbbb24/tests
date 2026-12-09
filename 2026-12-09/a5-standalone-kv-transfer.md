# A5 standalone 三逻辑节点 Provider 拷贝验证

## 结果

**构建失败，运行验证未执行。** 2026-12-09 北京时间，在 `141.61.133.129` 复测 GitCode fork 的 `provider_link_master`，验证提交 `0fbc0fdfbeb5848fd5da5d4e688598f356ecbfb7`（`fix(hybm): reuse provider copy paths and recover URMA links`）。远端查询、检出的源码 HEAD 和构建配置中的 `GIT_LAST_COMMIT` 均指向该提交。C++ 编译在 `MemEntityDefault::ProviderReachTypes()` 处退出，未生成安装包，因此 Proxy 基线、Provider 自动建链、批量与单条拷贝及目标端数据一致性均无本轮结果。[GitCode 提交](https://gitcode.com/nbbb24/memfabric_hybrid/commit/0fbc0fdfbeb5848fd5da5d4e688598f356ecbfb7?ref=provider_link_master)

## 环境与空闲卡

| 项目 | 实际情况 |
| --- | --- |
| 测试主机 | `141.61.133.129`，Ascend 950PR，`npu-smi` 版本 `26.3.0.b060` |
| 构建镜像 | vLLM Ascend A5 `nightly-ci-main-a5-openeuler-cann9.3.0_20261203200000-20261207-r246` |
| 镜像 ID | `sha256:8ef3ed64eede4930c5c6ac47c298551278aa97030aba537f2c701dc2de675f12` |
| 编译器与构建参数 | GCC 12.3.1（openEuler `12.3.1-110.oe2403sp4`），RELEASE、NPU、Python ON，CMake + Ninja，`MF_BUILD_JOBS=6` |
| 实验目录 | `/mnt/share/sxy/a5-provider-link-master-0fbc0fdf-129-20261209-180524-PbvuFz` |

18:04:24 登录后先运行 `npu-smi info`，8 张卡均无运行进程。NPU 0 为 `Critical`，详情含 `80E3A201`（电压调节异常）和 `8F180215`（`thermal_trip`）。NPU 1–7 为 `Warning`，均报告 `8F19A017` 至 `8F19A021` 的 `AO / Power` 电压传感数据转换失败。NPU 1 另外报告 `81B18605`（`UB_PORT`，port lane drop）。开始拉取源码前再次将卡状态记录到 `logs/npu-pre-build.log`。本轮未分配测试卡，构建容器和语法复现容器均未映射 NPU。

## 构建及实验顺序

| 顺序 | 步骤 | 结果 |
| ---: | --- | --- |
| 1 | 拉取远端分支，在独立目录切换到 `provider_link_master` 并固定完整 SHA | 18:06:29 成功 |
| 2 | `MF_BUILD_JOBS=6 bash script/build_and_pack_run.sh` | 18:06:29 开始，编译在 Ninja 的第 53 项失败，退出码 1 |
| 3 | `bash output/memfabric_hybrid-*.run` | 未执行，`output` 中无对应安装包 |
| 4 | `mfcli kernel install --soc-version A5`，随后 `mfcli kernel info` | 未执行 |
| 5 | 启动 3 个 Provider 和 4 个 Proxy，验证建链、批量与单条拷贝 | 未执行 |

时间均为北京时间（UTC+08:00）。原始构建日志在实验目录的 `logs/build-install.log`，构建前的卡状态在 `logs/npu-pre-build.log`。18:07:16 复核时，源码工作区无已跟踪文件改动，远端 HEAD 仍为本轮提交。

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

`HYBM_DOP_TYPE_DEVICE_URMA` 来自 `hybm_data_op_type` 枚举，另一分支的 `0U` 是 `unsigned int`。外层转换发生在条件表达式确定类型之后，所以该写法仍会触发 GCC 的 `-Wextra` 诊断。正式构建启用了 `-Werror`，因此编译终止。这是新提交引入的源码构建缺陷。卡状态检查和源码构建是两个独立的验证步骤。本轮在编译阶段停止，未取得运行时日志。

`src/hybm/include/hybm_def.h` 已定义同一枚举中的 `HYBM_DOP_TYPE_DEFAULT = 0U`。将两个分支统一为枚举值，已建链时仍返回 URMA 位，未建链时仍返回零。

```cpp
return connected ? HYBM_DOP_TYPE_DEVICE_URMA : HYBM_DOP_TYPE_DEFAULT;
```

在同一镜像中使用实际的 `hybm_def.h`，以 `-std=gnu++17 -Wextra -Werror -fsyntax-only` 分别验证两种表达式。原表达式重现同一错误并返回 1，使用 `HYBM_DOP_TYPE_DEFAULT` 的表达式返回 0，并通过了枚举零值的 `static_assert`。这项验证覆盖该行的编译诊断。分支源码保持原样，未对候选修复执行完整构建。

## 用例状态

计划在单台物理服务器上模拟 A、B、C 三个 A5 standalone 逻辑节点，每个节点 1 个 Provider。A、B 各有 1 个 Proxy，C 有 2 个 Proxy。由于构建失败，本轮未启动角色进程或绑定物理卡。

| 用例 | 验证内容 | 本轮结果 |
| --- | --- | --- |
| Proxy 基线与自动建链 | 四个 Proxy 向归属 Provider 写入并读回 64 KiB，确认 C→A、C→B 两条 Provider 链路 | 未执行 |
| C 单次批量拷贝到 A 与 B | 一次 `smem_bm_copy_batch` 提交 32,761 个交错描述符，A 收 16,381 项，B 收 16,380 项。A、B 独立逐字节校验载荷、槽尾与首尾保护区 | 未执行，无接口返回码或校验数据 |
| C→A 单条拷贝 | 一次 `smem_bm_copy` 传输 65,536 字节。A 校验载荷和首尾保护区，同时确认 B 的目标区仍为预填值 | 未执行，无接口返回码或校验数据 |
| C→B 单条拷贝 | 一次 `smem_bm_copy` 传输 131,072 字节。B 校验载荷和首尾保护区，同时复核 A 的接收区 | 未执行，无接口返回码或校验数据 |
