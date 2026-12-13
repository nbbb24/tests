# A2 8 卡 Standalone 与融合部署实测

测试开始于 2026-12-13（UTC+8），两台物理主机为 `192.168.41.150` 和 `192.168.41.143`，各 8 张 Ascend 910B3。对照为源仓 `master@c4e25b5aa27ce6da84d439358714effcef575de8` 和当前 `A5_standalone@144ae37232e8911121a78180a4d90bea8967dd1c`。`master` 比分支基线更新，结果反映两份实际提交的差异。两边使用相同的 `quay.io/ascend/vllm-ascend:v0.30.0` 镜像、驱动 `26.3.0.b071`、CANN `9.2.1`、Python `3.12.16` 和原生 Device RDMA。功能验证和性能首轮固定为 Host 提交，性能复测使用 AICPU 提交。

## 构建与安装

在两台机器的专用容器中对两版分别完成下列步骤后才启动对应实验。源码由固定 Git 提交导出，Windows 导出时产生的 Shell 脚本 CRLF 在内存盘转换为 LF。构建日志保留首次失败和后续完整记录。`.143` 的系统时钟比 `.150` 快约 24 小时 2 分钟，原始日志保留各机时间。

```bash
MF_BUILD_JOBS=6 bash script/build_and_pack_run.sh --build_mode RELEASE --build_python ON --xpu_type NPU
source "$VENV/bin/activate"
bash output/memfabric_hybrid-1.5.0_linux_aarch64.run --install-path="$INSTALL_PREFIX"
source "$INSTALL_PREFIX/memfabric_hybrid/set_env.sh"
mfcli kernel install --soc-version A2
```

## 功能验证

每台单机分别使用设备 `0,1`，双机使用两台各 `0,1`。每次拷贝 64 KiB、batch 1、预热 0、正式执行 1 次。功能探针复用 benchmark 的 rank 启动、池管理及逐字节校验，正式拷贝调用 `copy_data` 标量 API。原始输出里的 `SCALAR_COPY` 记录实际执行的 rank、方向和块长。写入通过读回比较确认，读取通过 Device/Host 目标缓冲区逐字节比较确认。原始功能探针附在归档中。

## 性能验证

每台单机分别测 `0-7`，双机使用两台各 `0-7`。下列命令的设备、方向、区间、预热和次数按原要求设置。batch 由 benchmark 按默认每批 128 MiB 自动计算。独立部署的 `all` 涵盖 `D2rH`、`rH2D`，融合部署的 `all` 涵盖 8 个方向。部署形态对比用两组共有的方向。

```bash
export MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU="$SUBMIT_ON_AICPU"
export MF_HYBM_ENABLE_4K_PAGE=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128
export MEMFABRIC_PROVIDER_PORT="$((PORT + 7))"
mfcli benchmark --device 0-7 --direction all --block-size 256B:64M \
  --warmup-count 5 --copy-count 100 --deployment-mode "$MODE" --protocol device_rdma \
  --ip "tcp://$STORE_IP:$PORT" --nic "tcp://$LOCAL_IP:$((PORT + 2))" --result "$JSON"
```

`SUBMIT_ON_AICPU` 首轮取 `0`，AICPU 试跑取 `1`。性能补测在 AICPU 试跑的环境上追加 `--transfer-size 64K`。`MODE` 取 `standalone` 或 `in_process`。同机用 loopback，跨机两端 `STORE_IP` 均用 `.150`，`LOCAL_IP` 用各自地址，每组使用独立端口。原始 stdout、stderr、退出码、命令、环境以及成功用例产生的 JSON 按机器和用例归档。双机性能以 `.150` 的汇总为准。

## 已完成的验证

| 拓扑 | 独立部署标量拷贝 | 融合部署标量拷贝 | 独立部署 8 卡 Host 提交 | 融合部署 8 卡 Host 提交 |
| --- | --- | --- | --- | --- |
| `.150` 同机 | 两版通过 | 两版通过 | 两版首档预热失败 | 两版首档预热失败 |
| `.143` 同机 | 两版通过 | 两版通过 | 两版首档预热失败 | 两版首档预热失败 |
| `.150` ↔ `.143` | 两版通过 | 两版通过 | 两版首档预热失败 | 两版首档预热失败 |

首轮在 256 B 使用默认 128 MiB 传输量，单批生成 524,288 个块。独立部署 `D2rH` 先在 `RdmaProviderDevice::SubmitTransfer` 记录 `RaTypicalSendWr ... ret=328100`，上层返回 `-1`。融合部署 `D2rD` 的首错是 `DeviceRdmaTransportManager::RemoteIO` 中的 `RaSendWrV2 ... ret: 328100`。源仓将该码记录为 HCCP 发送队列背压。首轮所有 12 组性能用例退出码为 `1`，失败发生在计时前。参见 [源仓 RDMA FAQ](https://gitcode.com/Ascend/memfabric_hybrid/blob/c4e25b5aa27ce6da84d439358714effcef575de8/docs/zh/wiki/FAQ/FAQ.md#rdma-copy)。

原始输出分主机存放，读取 `performance-*` 目录可查看对应 `stdout.txt`、`stderr.txt`、`command.txt`、`environment.txt` 和 `exit-code.txt`。功能用例目录为 `functional-*`，其中 `.150` 汇总双机结果。 [`.150` 原始输出](./raw/150/artifacts) · [`.143` 原始输出](./raw/143/artifacts)

## 8 卡性能补测

仅启用 AICPU、保留默认 128 MiB 批量的试跑在两机各跑了约 8 分钟。`.150` NPU 0 的 `roce_tx_rc_pkt_num` 在 65 秒内增加 1,867,947。为获得全尺寸对照，向这两个试跑进程发送 TERM，原始退出码为 `143`。补测追加 `--transfer-size 64K`，保留 8 卡、`--direction all`、256 B–64 MiB、5 次预热和 100 次正式拷贝。256 B 对应每批 256 块，64 KiB 及以上对应每批 1 块。

补测的 12 组全部通过逐字节校验。每组独立部署生成 19 档 × 2 方向，融合部署生成 19 档 × 8 方向。原始输出目录分别以 `retry-` 和 `bounded-` 开头。下表单位为十进制 GB/s，箭头从 master 指向当前分支。全量对照包含 570 个成对测点。[完整对照 CSV](./bandwidth-comparison.csv)

| 拓扑 | 部署 | 块大小 | Device → 对端 Host | 对端 Host → Device |
| --- | --- | --- | ---: | ---: |
| `.150` 同机 | standalone | 256 B | 0.318 → 0.327 | 0.052 → 0.330 |
| `.150` 同机 | standalone | 64 KiB | 0.810 → 0.841 | 0.811 → 0.836 |
| `.150` 同机 | standalone | 1 MiB | 8.723 → 8.982 | 8.501 → 8.710 |
| `.150` 同机 | standalone | 64 MiB | 21.975 → 22.099 | 22.936 → 22.979 |
| `.150` 同机 | in_process | 256 B | 0.332 → 0.323 | 0.060 → 0.319 |
| `.150` 同机 | in_process | 64 KiB | 0.816 → 0.782 | 0.769 → 0.756 |
| `.150` 同机 | in_process | 1 MiB | 8.299 → 8.015 | 7.495 → 7.955 |
| `.150` 同机 | in_process | 64 MiB | 15.626 → 10.628 | 15.614 → 23.645 |
| `.143` 同机 | standalone | 256 B | 0.331 → 0.334 | 0.056 → 0.338 |
| `.143` 同机 | standalone | 64 KiB | 0.822 → 0.834 | 0.847 → 0.839 |
| `.143` 同机 | standalone | 1 MiB | 7.809 → 8.322 | 8.328 → 8.334 |
| `.143` 同机 | standalone | 64 MiB | 17.161 → 17.217 | 20.328 → 20.412 |
| `.143` 同机 | in_process | 256 B | 0.331 → 0.335 | 0.063 → 0.325 |
| `.143` 同机 | in_process | 64 KiB | 0.798 → 0.806 | 0.737 → 0.759 |
| `.143` 同机 | in_process | 1 MiB | 8.505 → 8.454 | 8.284 → 8.176 |
| `.143` 同机 | in_process | 64 MiB | 20.462 → 20.731 | 21.180 → 21.174 |
| 真实双机 | standalone | 256 B | 0.313 → 0.311 | 0.060 → 0.279 |
| 真实双机 | standalone | 64 KiB | 0.716 → 0.733 | 0.636 → 0.635 |
| 真实双机 | standalone | 1 MiB | 7.729 → 7.791 | 7.282 → 7.259 |
| 真实双机 | standalone | 64 MiB | 18.020 → 18.154 | 21.557 → 21.667 |
| 真实双机 | in_process | 256 B | 0.317 → 0.312 | 0.052 → 0.292 |
| 真实双机 | in_process | 64 KiB | 0.729 → 0.749 | 0.634 → 0.684 |
| 真实双机 | in_process | 1 MiB | 7.965 → 7.611 | 7.285 → 7.434 |
| 真实双机 | in_process | 64 MiB | 19.683 → 18.033 | 17.430 → 18.843 |

真实双机 64 MiB 下，独立部署写/读约 18/22 GB/s，两版接近。融合部署当前分支写入约少 8.4%，读取约多 8.1%。`.150` 的同机融合也观察到读写向相反方向变化。上述差值来自同一参数下各一次完整扫点。

两端共归档 100 个原始 stdout 和 stderr 文件。归档完成后删除了专用容器和 tmpfs，复查 16 张目标卡均空闲。
