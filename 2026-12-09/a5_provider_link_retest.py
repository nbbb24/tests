"""Verify A5 standalone Proxy and Provider copies with simulated node groups."""

import argparse
import os
import re
import shlex
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BEIJING = timezone(timedelta(hours=8))
SOURCE = "https://gitcode.com/nbbb24/memfabric_hybrid.git"
BRANCH = "provider_link_master"
REPORT_REPO = "https://github.com/nbbb24/tests.git"
REPORT_NAME = "a5-standalone-kv-transfer.md"
IMAGE = "sha256:8ef3ed64eede4930c5c6ac47c298551278aa97030aba537f2c701dc2de675f12"
ROOT = Path("/home/sxy")
CARDS = (2, 3, 4, 5, 6, 7)
URMA_ENDPOINTS = (2, 3, 4, 5, 6)
PORTS = {48942, *range(48948, 48955)}
SHA = re.compile(r"[0-9a-f]{40}")
SENSOR_WARNING = re.compile(r"8F19A0(?:1[789A-F]|2[01])")
REPORT_PATH = re.compile(r"/home/sxy/a5-provider-link-[A-Za-z0-9-]+/" + re.escape(REPORT_NAME))
DRIVER_DEVICES = (
    "/dev/davinci_manager", "/dev/hisi_hdc", "/dev/ummu/tid", "/dev/hisi_soc_cache_mgmt",
    "/dev/ubagg", "/dev/ubmempfd", "/dev/ubcore/ubcore",
)
PROBE_CPP = r"""#include <acl/acl.h>
#include <array>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <iostream>
#include <string>
#include <vector>
#include "smem.h"
#include "smem_bm.h"

constexpr unsigned providerCount = 3;
constexpr unsigned world = 7;
constexpr unsigned sourceRank = 2;
constexpr size_t baselineBytes = 64U << 10;
constexpr size_t pool = 64UL << 20;
constexpr uint32_t count = 32761;
constexpr size_t stride = 512;
constexpr size_t srcOffset = 1UL << 20;
constexpr size_t dstOffset = 24UL << 20;

constexpr size_t ItemSize(uint32_t i)
{
    return 128 * (1 + (i / 2 + i % 2) % 4);
}

constexpr unsigned char ItemByte(uint32_t i, size_t offset)
{
    return (19 * i + 23 * offset + (offset >> 5) + 89 * (i % 2) + 43) % 251;
}

int main(int argc, char **argv)
{
    if (argc != 5) return 2;
    const auto rank = static_cast<unsigned>(std::stoul(argv[1]));
    const auto expected = std::stoi(argv[2]);
    uint32_t visible = 0;
    int32_t physical = -1;
    const auto countRc = aclrtGetDeviceCount(&visible);
    const auto physicalRc = aclrtGetPhyDevIdByLogicDevId(0, &physical);
    std::cout << "PROBE DEVICE rank=" << rank << " count=" << visible << " card=" << physical
              << " expected=" << expected << " rc=" << countRc << "," << physicalRc << std::endl;
    if (countRc != 0 || physicalRc != 0 || visible != 1 || physical != expected) return 3;

    const auto role = rank < providerCount ? SMEM_BM_FLAG_PROVIDER : SMEM_BM_FLAG_PROXY;
    auto rc = smem_init(0);
    if (rc != 0) {
        std::cerr << "PROBE smem_init rank=" << rank << " rc=" << rc << " error=" << smem_get_last_err_msg() << std::endl;
        return 4;
    }
    smem_set_log_level(1);
    smem_bm_config_t cfg{};
    smem_bm_config_init(&cfg);
    cfg.autoRanking = false;
    cfg.rankId = rank;
    cfg.flags = role;
    cfg.startConfigStoreServer = rank == 0;
    cfg.dynamicWorldSize = true;
    cfg.initTimeout = cfg.createTimeout = cfg.controlOperationTimeout = 30;
    std::snprintf(cfg.hcomUrl, sizeof(cfg.hcomUrl), "%s", argv[4]);
    rc = smem_bm_init(argv[3], world, 0, &cfg);
    if (rc != 0) {
        std::cerr << "PROBE bm_init rank=" << rank << " rc=" << rc << " error=" << smem_get_last_err_msg() << std::endl;
        smem_uninit();
        return 5;
    }
    smem_bm_create_option_t opt{};
    opt.maxDramSize = pool;
    opt.localDRAMSize = rank < providerCount ? pool : 0;
    opt.enable56BitsGva = true;
    opt.flags = role | 255;
    opt.dramShmFd = -1;
    opt.dataOpType = static_cast<smem_bm_data_op_type_t>(SMEMB_DATA_OP_HOST_SHM | SMEMB_DATA_OP_DEVICE_URMA);
    auto *bm = smem_bm_create2(0, &opt);
    rc = bm == nullptr ? -1 : smem_bm_join(bm, 0);
    if (rc != 0) {
        std::cerr << "PROBE create_or_join rank=" << rank << " rc=" << rc
                  << " error=" << smem_get_last_err_msg() << std::endl;
        if (bm != nullptr) smem_bm_destroy(bm);
        smem_bm_uninit(0);
        smem_uninit();
        return 6;
    }

    std::array<unsigned char *, providerCount> global{};
    for (unsigned peer = 0; peer < providerCount; ++peer) {
        global[peer] = static_cast<unsigned char *>(smem_bm_ptr_by_mem_type(bm, SMEM_MEM_TYPE_HOST, peer));
    }
    void *localAddress = nullptr;
    if (rank < providerCount) {
        rc = smem_bm_gva_to_va(bm, global[rank], SMEM_MEM_TYPE_LOCAL_HOST, &localAddress);
        if (rc == 0 && localAddress == nullptr) rc = -1;
    }
    auto *local = static_cast<unsigned char *>(localAddress);
    for (const auto ptr : global) {
        if (ptr == nullptr) rc = -1;
    }
    std::cout << "PROBE READY rank=" << rank << " A=" << static_cast<void *>(global[0])
              << " B=" << static_cast<void *>(global[1]) << " C=" << static_cast<void *>(global[2])
              << " local=" << localAddress << " rc=" << rc << std::endl;
    constexpr size_t singleSrc = 20UL << 20;
    constexpr size_t singleDst = 40UL << 20;
    constexpr size_t guard = 512;
    constexpr unsigned char fill = 0xa5;
    constexpr std::array<size_t, 2> singleBytes{65536, 131072};
    std::array<unsigned, 2> singleCalls{};
    const auto singleByte = [](unsigned peer, size_t index) {
        return (71 * peer + 29 * index + 5 * (index >> 6) + 17) % 251;
    };
    unsigned batchCalls = 0;
    for (std::string op; rc == 0 && std::cin >> op && op != "quit";) {
        if (op == "baseline" || op == "read_baseline" || op == "check_baseline") {
            unsigned proxy = 0, dest = 0;
            std::cin >> proxy >> dest;
            if (!std::cin || proxy < providerCount || proxy >= world || dest >= providerCount) return 7;
            const size_t offset = (proxy - providerCount) * baselineBytes;
            std::array<unsigned char, baselineBytes> pattern{}, readback{};
            for (size_t i = 0; i < baselineBytes; ++i) {
                pattern[i] = (17 * i + 3 * (i >> 8) + 59 + 31 * proxy) % 251;
            }
            int writeRc = 0, readRc = 0;
            auto *data = local == nullptr ? readback.data() : local + offset;
            if (op == "baseline") {
                smem_copy_params_t write{pattern.data(), global[dest] + offset, baselineBytes, nullptr};
                writeRc = smem_bm_copy(bm, &write, SMEMB_COPY_H2GH, 0);
            }
            if (op != "check_baseline") {
                smem_copy_params_t read{global[dest] + offset, readback.data(), baselineBytes, nullptr};
                readRc = writeRc == 0 ? smem_bm_copy(bm, &read, SMEMB_COPY_GH2H, 0) : writeRc;
            }
            size_t mismatches = 0;
            uint64_t hash = 14695981039346656037ULL;
            for (size_t i = 0; i < baselineBytes; ++i) {
                mismatches += data[i] != pattern[i];
                hash = (hash ^ data[i]) * 1099511628211ULL;
            }
            std::cout << "PROBE " << op << " rank=" << rank << " proxy=" << proxy << " dst=" << dest
                      << " write=" << writeRc << " read=" << readRc << " mismatches=" << mismatches
                      << " fnv64=" << std::hex << hash << std::dec << std::endl;
        } else if (op == "single_prepare" && rank == sourceRank) {
            for (unsigned peer = 0; peer < singleBytes.size(); ++peer) {
                auto *data = local + singleSrc + peer * singleBytes[1];
                for (size_t i = 0; i < singleBytes[peer]; ++i) data[i] = singleByte(peer, i);
            }
            std::cout << "PROBE single_prepare rank=" << rank << " a_bytes=" << singleBytes[0]
                      << " b_bytes=" << singleBytes[1] << std::endl;
        } else if (op == "single_copy" && rank == sourceRank) {
            unsigned peer = 0;
            std::cin >> peer;
            if (!std::cin || peer >= singleBytes.size() || singleCalls[peer] != 0) {
                std::cerr << "PROBE invalid single_copy rank=" << rank << " peer=" << peer << std::endl;
                rc = -1;
                continue;
            }
            smem_copy_params_t args{global[rank] + singleSrc + peer * singleBytes[1],
                                    global[peer] + singleDst, singleBytes[peer], nullptr};
            ++singleCalls[peer];
            const auto start = std::chrono::steady_clock::now();
            const int ret = smem_bm_copy(bm, &args, SMEMB_COPY_G2G, 0);
            const auto elapsed = std::chrono::duration_cast<std::chrono::microseconds>(
                std::chrono::steady_clock::now() - start).count();
            std::cout << "PROBE single_copy rank=" << rank << " dst=" << peer << " rc=" << ret
                      << " peer_calls=" << singleCalls[peer] << " bytes=" << singleBytes[peer]
                      << " elapsed_us=" << elapsed << std::endl;
        } else if ((op == "single_seed" || op == "single_check_fill" || op == "single_verify") && rank < sourceRank) {
            auto *data = local + singleDst - guard;
            const auto checked = singleBytes[rank] + guard * 2;
            if (op == "single_seed") std::memset(data, fill, checked);
            size_t payloadMismatches = 0;
            size_t guardMismatches = 0;
            uint64_t hash = 14695981039346656037ULL;
            for (size_t i = 0; i < checked; ++i) {
                if (i >= guard && i < checked - guard) {
                    const auto expectedByte = op == "single_verify" ? singleByte(rank, i - guard) : fill;
                    payloadMismatches += data[i] != expectedByte;
                } else {
                    guardMismatches += data[i] != fill;
                }
                hash = (hash ^ data[i]) * 1099511628211ULL;
            }
            std::cout << "PROBE " << op << " rank=" << rank << " checked_bytes=" << checked
                      << " payload_mismatches=" << payloadMismatches << " guard_mismatches=" << guardMismatches
                      << " fnv64=" << std::hex << hash << std::dec << std::endl;
        } else if (op == "prepare" && rank == sourceRank) {
            for (uint32_t i = 0; i < count; ++i) {
                for (size_t j = 0; j < ItemSize(i); ++j) {
                    local[srcOffset + i * stride + j] = ItemByte(i, j);
                }
            }
            std::cout << "PROBE prepare rank=" << rank << " entries=" << count << std::endl;
        } else if (op == "copy_once" && rank == sourceRank && batchCalls == 0) {
            std::vector<void *> src(count), dst(count);
            std::vector<uint64_t> sizes(count);
            std::array<size_t, 2> payload{};
            for (uint32_t i = 0; i < count; ++i) {
                const auto peer = i % 2;
                src[i] = global[sourceRank] + srcOffset + i * stride;
                dst[i] = global[peer] + dstOffset + (i / 2) * stride;
                sizes[i] = ItemSize(i);
                payload[peer] += sizes[i];
            }
            smem_batch_copy_params_t args{src.data(), dst.data(), sizes.data(), count, nullptr};
            ++batchCalls;
            const auto start = std::chrono::steady_clock::now();
            const int ret = smem_bm_copy_batch(bm, &args, SMEMB_COPY_G2G, 0);
            const auto elapsed = std::chrono::duration_cast<std::chrono::microseconds>(
                std::chrono::steady_clock::now() - start).count();
            std::cout << "PROBE copy_once rank=" << rank << " rc=" << ret << " calls=" << batchCalls
                      << " entries=" << count << " a_entries=" << (count + 1) / 2 << " b_entries=" << count / 2
                      << " a_bytes=" << payload[0] << " b_bytes=" << payload[1] << " elapsed_us=" << elapsed << std::endl;
        } else if ((op == "seed" || op == "verify") && rank < sourceRank) {
            const size_t entries = (count + 1 - rank) / 2;
            const size_t checked = (entries + 2) * stride;
            auto *data = local + dstOffset - stride;
            if (op == "seed") std::memset(data, 0xa5, checked);
            size_t mismatches = 0;
            uint64_t hash = 14695981039346656037ULL;
            for (size_t j = 0; j < checked; ++j) {
                const auto offset = j % stride;
                unsigned char expectedByte = 0xa5;
                if (op == "verify" && j >= stride && j < checked - stride) {
                    const auto entry = static_cast<uint32_t>((j / stride - 1) * 2 + rank);
                    if (offset < ItemSize(entry)) expectedByte = ItemByte(entry, offset);
                }
                mismatches += data[j] != expectedByte;
                hash = (hash ^ data[j]) * 1099511628211ULL;
            }
            std::cout << "PROBE " << op << " rank=" << rank << " entries=" << entries << " checked_bytes=" << checked
                      << " mismatches=" << mismatches << " fnv64=" << std::hex << hash << std::dec << std::endl;
        } else {
            std::cerr << "PROBE invalid operation rank=" << rank << " op=" << op << std::endl;
            rc = -1;
        }
    }

    const auto leave = smem_bm_leave(bm, 0);
    std::cout << "PROBE LEAVE rank=" << rank << " rc=" << leave << " batch_calls=" << batchCalls
              << " single_a_calls=" << singleCalls[0] << " single_b_calls=" << singleCalls[1] << std::endl;
    smem_bm_destroy(bm);
    smem_bm_uninit(0);
    smem_uninit();
    return rc != 0 || leave != 0 ? 8 : 0;
}
"""

CONTROLLER = r"""import datetime
import os
import pathlib
import re
import subprocess
import sys
import threading
import time

root = pathlib.Path(__file__).resolve().parent
logs = root / "logs" / sys.argv[1]
logs.mkdir()
host_cards = os.environ.get("MF_A5_HOST_DEVICE_IDS") == "1"
cards = (2, 3, 4, 5, 6, 7, 1) if host_cards else (2, 3, 4, 5, 6, 7, 7)
nodes = (0, 1, 2, 0, 1, 2, 2)
store = "tcp://127.0.0.1:48942"
processes = {}
files = {}


def mark(message):
    now = datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")
    print(f"{now} {message}", flush=True)


def launch(rank):
    env = os.environ.copy()
    if host_cards or rank < 6:
        snapshot = subprocess.check_output(["npu-smi", "info"], text=True)
        if not re.search(rf"No running processes found in NPU {cards[rank]}\s+\|", snapshot):
            raise RuntimeError(f"NPU {cards[rank]} is no longer idle")
    env["ASCEND_RT_VISIBLE_DEVICES"] = str(cards[rank] if host_cards else min(rank, 5))
    env["TEST_MF_STANDALONE_NODE_GROUP"] = str(nodes[rank])
    env["TEST_MF_TRANSPORT_FULL_MESH"] = "1"
    env["MF_HYBM_URMA_SWAP_SPACE_SIZE"] = "16"
    env["ASCEND_PROCESS_LOG_PATH"] = str(logs / f"cann-rank{rank}")
    pathlib.Path(env["ASCEND_PROCESS_LOG_PATH"]).mkdir()
    files[rank] = (logs / f"rank{rank}.log").open("w")
    control = f"tcp://127.0.0.1:{48948 + rank}"
    processes[rank] = subprocess.Popen(
        [str(root / "single-probe"), str(rank), str(cards[rank]), store, control],
        stdin=subprocess.PIPE, stdout=files[rank], stderr=subprocess.STDOUT, text=True, env=env,
    )
    mark(f"START rank={rank} pid={processes[rank].pid} card={cards[rank]} "
         f"node={'ABC'[nodes[rank]]} group={nodes[rank]} store={store} control={control}")


def wait_line(rank, pattern, timeout=48, start=0):
    path = logs / f"rank{rank}.log"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with path.open("rb") as stream:
            stream.seek(start)
            content = stream.read().decode("utf-8", errors="replace")
        match = re.search(pattern, content, flags=re.MULTILINE)
        if match:
            mark(match[0])
            return match[0]
        rc = processes[rank].poll()
        if rc is not None:
            raise RuntimeError(f"rank={rank} exit={rc}, missing {pattern}")
        time.sleep(0.1)
    raise RuntimeError(f"rank={rank} timeout waiting for {pattern}")


def require(line, **expected):
    fields = dict(re.findall(r"(\w+)=([^ ]+)", line))
    for field, value in expected.items():
        if fields.get(field) != str(value):
            raise RuntimeError(f"expected {field}={value} in {line}")
    return fields


def command(rank, command_line, **expected):
    mark(f"SEND rank={rank} op={command_line}")
    start = (logs / f"rank{rank}.log").stat().st_size
    process = processes[rank]
    process.stdin.write(command_line + "\n")
    process.stdin.flush()
    operation = command_line.split()[0]
    return require(wait_line(rank, rf"^PROBE {operation} rank={rank}[^\n]*", start=start), **expected)


status = 1
mark("TOPOLOGY providers=0,1,2 proxy_a=3 proxy_b=4 proxy_c=5,6 source=2 automatic_links=true")
try:
    mark("[08.0] 启动各 rank，核对设备与三节点身份")
    launch(0)
    ready_phy = wait_line(0, r"^PROBE DEVICE rank=0[^\n]*", timeout=12)
    require(ready_phy, count=1, card=cards[0], expected=cards[0], rc="0,0")
    for rank in range(1, len(cards)):
        launch(rank)
    for rank, card in enumerate(cards):
        if rank != 0:
            line = wait_line(rank, rf"^PROBE DEVICE rank={rank}[^\n]*", timeout=20)
            require(line, count=1, card=card, expected=card, rc="0,0")
        require(wait_line(rank, rf"^PROBE READY rank={rank}[^\n]*"), rc=0)
    identities = {}
    for rank in range(3):
        line = wait_line(rank, rf"node identity localIp=\S+ metaIp=\S+ role=provider rank={rank}")
        identity = require(line, role="provider", rank=rank)
        identities[rank] = (identity["localIp"], identity["metaIp"])
    if len(set(identities.values())) != 3:
        raise RuntimeError(f"not three distinct node identities: {identities}")
    mark("[08.1] 校验四个 Proxy 与所属 Provider 的 64 KiB 写入及读回")
    for rank in range(3, 7):
        for peer in range(3):
            verdict = "LOCAL" if peer == nodes[rank] else "REMOTE"
            wait_line(rank, rf"import provider rank={peer} identity=\S+ verdict={verdict}", timeout=15)
        peer = nodes[rank]
        result = command(rank, f"baseline {rank} {peer}", dst=peer, write=0, read=0, mismatches=0)
        command(peer, f"check_baseline {rank} {peer}", dst=peer, mismatches=0, fnv64=result["fnv64"])
    mark("[08.1a] 模拟跨机，四个 Proxy 分别验证另外两个节点")
    local_proxies = (3, 4, 5)
    remote_checks = 0
    for rank in range(3, 7):
        for peer in range(3):
            if peer == nodes[rank]:
                continue
            wait_line(rank, rf"URMA proxy link established, providerRank={peer} proxyRank={rank}\b", timeout=15)
            result = command(rank, f"baseline {rank} {peer}", dst=peer, write=0, read=0, mismatches=0)
            digest = {"dst": peer, "mismatches": 0, "fnv64": result["fnv64"]}
            command(peer, f"check_baseline {rank} {peer}", **digest)
            command(local_proxies[peer], f"read_baseline {rank} {peer}", read=0, **digest)
            remote_checks += 1
    mark(f"CROSS_PROXY_RESULT passed={remote_checks} bytes_per_transfer=65536")
    mark("[08.2] 核对 C→A 与 C→B 的自动 URMA 建链")
    linked = []
    for peer in (0, 1):
        try:
            wait_line(2, rf"URMA proxy link established, providerRank={peer} proxyRank=2 selectedPhy=\d+", timeout=12)
            linked.append(peer)
        except RuntimeError as error:
            mark(f"LINK_OBSERVATION {error}")
    mark(f"AUTO_LINKS_OBSERVED source=2 destinations={','.join(map(str, linked))} manual_link_calls=0")
    if linked != [0, 1]:
        raise RuntimeError(f"missing expected automatic Provider links: {linked}")
    mark("[08.3] 准备 A/B 缓冲区并由 C 发起一次双目标批量拷贝")
    command(2, "prepare", entries=32761)
    command(0, "seed", entries=16381, mismatches=0)
    command(1, "seed", entries=16380, mismatches=0)
    result = command(2, "copy_once", calls=1, entries=32761, a_entries=16381, b_entries=16380)
    mark("[08.4] 在 A 和 B 分别逐字节校验批量拷贝")
    check_a = command(0, "verify", entries=16381)
    check_b = command(1, "verify", entries=16380)
    batch_ok = result["rc"] == "0" and check_a["mismatches"] == "0" and check_b["mismatches"] == "0"
    mark(f"BATCH_RESULT source=2 destinations=0,1 api_calls=1 passed={int(batch_ok)}")
    mark("[08.5] 准备单条用例的独立缓冲区")
    command(2, "single_prepare", a_bytes=65536, b_bytes=131072)
    zeros = {"payload_mismatches": 0, "guard_mismatches": 0}
    command(0, "single_seed", checked_bytes=66560, **zeros)
    b_seed = command(1, "single_seed", checked_bytes=132096, **zeros)
    mark("[08.6] C→A 单条拷贝，校验 A 并复核 B 的预填值")
    result_a = command(2, "single_copy 0", dst=0, peer_calls=1, bytes=65536)
    a = command(0, "single_verify", checked_bytes=66560)
    b_fill = command(1, "single_check_fill", checked_bytes=132096)
    mark("[08.7] C→B 单条拷贝，校验 B 并重新校验 A")
    result_b = command(2, "single_copy 1", dst=1, peer_calls=1, bytes=131072)
    b = command(1, "single_verify", checked_bytes=132096)
    a_after = command(0, "single_verify", checked_bytes=66560)
    single_ok = (result_a["rc"] == result_b["rc"] == "0"
                 and all(int(x[key]) == 0 for x in (a, b_fill, b, a_after) for key in zeros)
                 and b_fill["fnv64"] == b_seed["fnv64"] and a_after["fnv64"] == a["fnv64"])
    mark(f"SINGLE_RESULT source=2 destinations=0,1 api_calls=2 passed={int(single_ok)}")
    status = int(not (single_ok and batch_ok))
except Exception as e:
    mark(f"ERROR {type(e).__name__} {e}")
finally:
    mark("[08.8] 关闭七个测试进程并逐一打印退出码")
    for rank, process in reversed(list(processes.items())):
        try:
            if process.poll() is None:
                process.stdin.write("quit\n")
                process.stdin.flush()
            rc = process.wait(timeout=22)
        except (OSError, subprocess.TimeoutExpired) as e:
            mark(f"CLEANUP_ERROR rank={rank} error={e}")
            process.kill()
            rc = process.wait(timeout=5)
        mark(f"EXIT rank={rank} code={rc}")
        if rc != 0:
            status = 1
        files[rank].close()
mark(f"EXPERIMENT_STATUS {status}")
sys.exit(status)
"""

BUILD = r"""
set -euo pipefail
export ASCEND_HOME_PATH=/usr/local/Ascend/cann
echo '[04.1] 编译并打包 MemFabric'
bash script/build_and_pack_run.sh
packages=(output/memfabric_hybrid-*.run)
test "${#packages[@]}" -eq 1
test -f "${packages[0]}"
sha256sum "${packages[0]}"
echo '[04.2] 创建独立 Python 环境'
python3 -m venv "$MF_WORK/venv"
export PATH="$MF_WORK/venv/bin:$PATH"
echo '[04.3] 安装本轮生成的包'
bash "${packages[0]}" --install --install-path="$MF_WORK/sdk"
grep -Fx "CommitId:$MF_COMMIT" "$MF_WORK/sdk/memfabric_hybrid/latest/version.info"
test -x "$MF_WORK/venv/bin/mfcli"
"""

KERNEL = r"""
set -euo pipefail
cann=$(readlink -f /usr/local/Ascend/cann)
echo '[06.1] 创建容器内的 CANN 写入层'
mkdir -p "$MF_WORK/cann-write/upper" "$MF_WORK/cann-write/work"
mount -t overlay overlay -o "lowerdir=$cann,upperdir=$MF_WORK/cann-write/upper,workdir=$MF_WORK/cann-write/work" "$MF_WORK/cann-merged"
mount --bind "$MF_WORK/cann-merged" "$cann"
export ASCEND_HOME_PATH="$cann" ASCEND_TOOLKIT_HOME="$cann" ASCEND_AICPU_PATH="$cann" ASCEND_OPP_PATH="$cann/opp"
sdk="$MF_WORK/sdk/memfabric_hybrid/latest"
grep -Fx "CommitId:$MF_COMMIT" "$sdk/version.info"
echo '[06.2] 执行 mfcli kernel install'
"$MF_WORK/venv/bin/mfcli" kernel install --soc-version A5
"$MF_WORK/venv/bin/mfcli" kernel info | tee "$MF_WORK/logs/kernel-info.log"
grep -Fq 'state: installed' "$MF_WORK/logs/kernel-info.log"
echo '[06.3] 编译测试探针并检查加载的 SDK'
export LD_LIBRARY_PATH="$sdk/aarch64-linux/lib64:$cann/lib64:$LD_LIBRARY_PATH"
g++ -std=c++17 -O2 -Wall -Wextra -I"$sdk/include/smem/host" -I"$cann/include" single-probe.cc \
    -L"$sdk/aarch64-linux/lib64" -L"$cann/lib64" -Wl,-rpath,"$sdk/aarch64-linux/lib64" \
    -Wl,-rpath,"$cann/lib64" -lmf_smem -lascendcl -o single-probe
ldd ./single-probe | tee "$MF_WORK/logs/probe-ldd.log"
if grep -q 'not found' "$MF_WORK/logs/probe-ldd.log"; then exit 1; fi
for lib in libmf_smem.so libmf_hybm_core.so; do
    grep -F "$lib => $sdk/aarch64-linux/lib64/$lib" "$MF_WORK/logs/probe-ldd.log"
done
"""


def progress(message):
    now = datetime.now(BEIJING).isoformat(timespec="seconds")
    print(f"[{now}] {message}", flush=True)


def output(*args):
    return subprocess.check_output(args, text=True, encoding="utf-8", errors="replace").strip()


def stream(args, logfile=None, stdin=subprocess.DEVNULL):
    with subprocess.Popen(
        args, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", errors="replace",
    ) as child:
        for line in child.stdout:
            print(line, end="", flush=True)
            if logfile is not None:
                logfile.write(line)
                logfile.flush()
        if child.wait():
            raise RuntimeError(f"{args[0]} 执行失败，退出码 {child.returncode}")


def verify_cards(logfile=None, require_idle=True, cards=CARDS):
    lines = [output("npu-smi", "info")]
    try:
        for card in cards:
            idle = re.search(rf"No running processes found in NPU {card}\s+\|", lines[0])
            if not idle and require_idle:
                raise RuntimeError(f"NPU {card} 有进程或状态无法确认，停止测试")
            if not require_idle:
                message = "无运行进程" if idle else "当前有进程或无法确认，请查看卡检查日志"
                progress(f"NPU {card} {message}")
                continue
            state = re.search(rf"^\|\s*{card}\s*\|\s*Ascend950(?:PR|DT)\s*\|\s*(\w+)\s*\|", lines[0], re.MULTILINE)
            if not state or state[1] not in ("OK", "Warning"):
                raise RuntimeError(f"NPU {card} 型号或健康状态不符合要求")
            health = output("npu-smi", "info", "-t", "health", "-i", str(card))
            sio = output("npu-smi", "info", "-t", "sio-info", "-i", str(card))
            lines.extend((f"NPU {card} health", health, f"NPU {card} SIO", sio))
            if state[1] == "Warning":
                code_line = re.search(r"Error Code[ \t]*:[ \t]*([^\n]+)", health)
                codes = code_line[1].split() if code_line else []
                if not codes or any(not SENSOR_WARNING.fullmatch(code) for code in codes):
                    raise RuntimeError(f"NPU {card} 出现未确认的健康告警：{codes}")
            for key in ("TX", "RX"):
                if not re.search(rf"{key} Error Count[ \t]*:[ \t]*0[ \t]*$", sio, re.MULTILINE):
                    raise RuntimeError(f"NPU {card} SIO {key} 错误计数异常")
            progress(f"NPU {card} 空闲，SIO TX/RX 0/0，健康状态 {state[1]}")
    finally:
        if logfile is not None:
            logfile.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return "\n".join(lines) + "\n"


def docker_base(work, sha, jobs):
    args = ["--read-only"]
    for source, target in (
        (work, work), (work / "tmp", "/tmp"), (work / "logs/container-var", "/var/log"),
        ("/usr/local/Ascend/driver", "/usr/local/Ascend/driver"),
        ("/usr/local/Ascend/firmware", "/usr/local/Ascend/firmware"),
    ):
        readonly = ",readonly" if str(source).startswith("/usr/local/") else ""
        args.extend(("--mount", f"type=bind,source={source},target={target}{readonly}"))
    for name, value in (
        ("HOME", work / "home"), ("MF_WORK", work), ("MF_COMMIT", sha), ("MF_BUILD_JOBS", jobs),
        ("TMPDIR", work / "tmp"), ("ASCEND_PROCESS_LOG_PATH", work / "logs/container-var"),
        ("TZ", "Asia/Shanghai"), ("PYTHONDONTWRITEBYTECODE", "1"), ("PIP_DISABLE_PIP_VERSION_CHECK", "1"),
    ):
        args.extend(("--env", f"{name}={value}"))
    return args


def run_logged(args, work, name, script=None):
    path = work / "logs" / name
    progress(f"日志 {path}")
    with path.open("w", encoding="utf-8") as logfile:
        if script is None:
            stream(args, logfile)
        else:
            with tempfile.TemporaryFile(dir=work / "tmp") as command:
                command.write(script.encode("utf-8"))
                command.seek(0)
                stream(args, logfile, stdin=command)


def probe_devices():
    devices = [f"/dev/davinci{card}" for card in CARDS]
    devices.extend(DRIVER_DEVICES)
    devices.extend(f"/dev/uburma/udmac{chip}d1e{endpoint}" for chip in (0, 1) for endpoint in URMA_ENDPOINTS)
    missing = [device for device in devices if not Path(device).exists()]
    if missing:
        raise RuntimeError(f"找不到 A5 设备节点：{', '.join(missing)}")
    return devices


def run_probes(work, image, base, token):
    progress("[05] 检查设备节点和端口，复查空闲卡")
    container = f"sxy-a5-provider-link-{token}"
    devices = probe_devices()
    device_args = [item for device in devices for item in ("--device", device)]
    sockets = output("ss", "-H", "-ltn").splitlines()
    required_ports = {str(port) for port in PORTS}
    busy = [line for line in sockets if line.split()[3].rsplit(":", 1)[-1] in required_ports]
    if busy:
        raise RuntimeError(f"实验进程需要的端口已被占用：{busy}")
    verify_cards(work / "logs/npu-before-container.log")
    progress(f"[05.1] 创建隔离容器 {container}，/dev/shm = 1 GiB")
    output(
        "docker", "create", "--name", container, *base, *device_args, "--ipc=shareable", "--shm-size", "1g",
        "--net=host", "--security-opt", "seccomp=unconfined", "--cap-add", "SYS_ADMIN", "--tmpfs",
        f"{work}/cann-write:rw,nosuid,nodev,mode=0700", "--entrypoint", "/bin/bash", image,
        "-c", "trap 'exit 0' TERM; sleep infinity & wait",
    )
    try:
        output("docker", "start", container)
        progress("[06] 安装 A5 算子并编译测试探针")
        run_logged(["docker", "exec", "-i", "-w", str(work), container, "bash", "-s"], work, "kernel.log", KERNEL)
        progress("[07] 启动 Provider / Proxy 前再次检查空闲卡")
        verify_cards(work / "logs/npu-before-probes.log")
        sdk = work / "sdk/memfabric_hybrid/latest/aarch64-linux/lib64"
        driver = "/usr/local/Ascend/driver/lib64"
        libs = f"{sdk}:/usr/local/Ascend/cann/lib64:{driver}:{driver}/common:{driver}/driver"
        progress("[08] 运行 3 个 Provider、4 个 Proxy，逐项打印基线、建链和拷贝校验")
        run_logged(
            ["docker", "exec", "-w", str(work), container, "env", f"LD_LIBRARY_PATH={libs}",
             "python3", "-u", "controller.py", "probes"],
            work, "experiment.log",
        )
    finally:
        active_error = sys.exc_info()[0] is not None
        try:
            progress("[09] 停止并移除本轮测试容器")
            output("docker", "stop", "-t", "3", container)
            output("docker", "rm", container)
            verify_cards(work / "logs/npu-after.log", require_idle=False)
        except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
            progress(f"资源清理检查失败，容器名 {container}，原因 {error}")
            if not active_error:
                raise


def write_report(work, sha, image, error):
    evidence = []
    experiment = work / "logs/experiment.log"
    if experiment.is_file():
        evidence = [
            line for line in experiment.read_text(encoding="utf-8").splitlines()
            if re.search(r"PROBE (check_baseline|copy_once|verify|single_copy|single_verify|single_check_fill)|"
                         r"PROBE read_baseline|TOPOLOGY|AUTO_LINKS_OBSERVED|\w+_RESULT |ERROR |EXIT rank=|EXPERIMENT_STATUS", line)
        ]
    if error:
        for name in ("experiment.log", "kernel.log", "build-install.log"):
            path = work / "logs" / name
            if path.is_file():
                evidence.extend((f"--- {name} 日志末尾 ---", *path.read_text(encoding="utf-8").splitlines()[-16:]))
                break
    result = f"失败。{error}" if error else "通过。模拟跨机 Proxy、Provider 批量及单条拷贝的逐字节校验全部通过。"
    timestamp = datetime.now(BEIJING).isoformat(timespec="seconds")
    report = work / REPORT_NAME
    log_text = "\n".join(evidence)
    report.write_text(
        f"# A5 standalone 三逻辑节点 Provider 拷贝复测\n\n{result}\n\n"
        f"- 记录时间 {timestamp}\n- 分支和提交 {BRANCH} \x60{sha}\x60\n"
        f"- 镜像 \x60{image}\x60\n- 工作目录 \x60{work}\x60\n"
        "- Provider A/B/C 分别使用 NPU 2、3、4。A 的 Proxy 使用 NPU 5，B 的使用 NPU 6，"
        "C 的两个独立 Proxy 共用 NPU 7。\n"
        "- 执行顺序为切换分支、构建、安装、安装 A5 算子、运行探针。\n\n"
        "## 数据校验\n\n四个 Proxy 各写入和读回两个异组 Provider，并由目标 Provider 和目标节点 Proxy 复核。"
        "C 一次批量拷贝发送 32,761 条描述符，再分别单条拷贝 64 KiB 到 A 和 128 KiB 到 B。"
        "接收端逐字节校验载荷和保护区。批量还检查各槽的未写入区域。单条用例复核另一目标的接收区。\n\n"
        f"\x60\x60\x60text\n{log_text}\n\x60\x60\x60\n\n"
        "构建、安装及实验输出见工作目录 \x60logs/\x60，各 rank 的输出见 \x60logs/probes/\x60。\n",
        encoding="utf-8",
    )
    print(f"REPORT_PATH {report}", flush=True)


def remote_run(args):
    if ROOT.resolve() != ROOT or not ROOT.is_dir():
        raise RuntimeError(f"工作目录不可用：{ROOT}")
    progress(f"[01] 检查 {BRANCH} 远端提交")
    ref = f"refs/heads/{BRANCH}"
    fields = output("timeout", "30", "git", "ls-remote", "--exit-code", SOURCE, ref).split()
    if len(fields) != 2 or fields[1] != ref or not SHA.fullmatch(fields[0]):
        raise RuntimeError(f"无法确认远端分支提交：{fields}")
    sha = fields[0]
    progress(f"[01] 远端 HEAD {sha}")
    if args.since == sha and not args.check_only:
        progress("远端与 --since 一致，本次无新提交")
        return
    progress("[02] 检查 2–7 号卡和 A5 镜像")
    card_info = verify_cards()
    image = output("docker", "image", "inspect", args.image, "--format", "{{.Id}}")
    progress(f"本机镜像 {image}")
    devices = probe_devices()
    progress(f"[02.1] 已核对 {len(devices)} 个容器设备节点")
    if args.check_only:
        progress("预检通过")
        return
    token_date = datetime.now(BEIJING).strftime("%Y%m%d-%H%M%S")
    work = Path(tempfile.mkdtemp(prefix=f"a5-provider-link-{sha[:8]}-{token_date}-", dir=ROOT))
    for name in ("logs/container-var", "tmp", "home", "cann-merged"):
        (work / name).mkdir(parents=True)
    token = work.name.removeprefix("a5-provider-link-")
    (work / "logs/npu-initial.log").write_text(card_info, encoding="utf-8")
    progress(f"本轮工作目录 {work}")
    src = work / "src"
    stage = "切换分支"
    failure = None
    try:
        progress(f"[03] 获取并切换到 {BRANCH}")
        stream(["git", "clone", "--no-checkout", "--depth", "1", "--single-branch", "--branch", BRANCH,
                SOURCE, str(src)])
        stream(["git", "-C", str(src), "switch", BRANCH])
        if output("git", "-C", str(src), "rev-parse", "HEAD") != sha:
            raise RuntimeError("预检与检出的 HEAD 不同，分支刚更新，请重新运行")
        stream(["git", "-C", str(src), "log", "-1", "--format=%h %s"])
        (work / "single-probe.cc").write_text(PROBE_CPP, encoding="utf-8")
        (work / "controller.py").write_text(CONTROLLER, encoding="utf-8")
        base = docker_base(work, sha, args.jobs)
        stage = "构建及安装"
        progress("[04] 构建并安装指定提交")
        run_logged(
            ["docker", "run", "--rm", "-i", "--name", f"sxy-a5-build-{token}", *base,
             "-w", str(src), "--entrypoint", "/bin/bash", image, "-s"],
            work, "build-install.log", BUILD,
        )
        stage = "容器、算子或数据验证"
        run_probes(work, image, base, token)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        failure = f"{stage}：{error}"
        raise
    except KeyboardInterrupt:
        failure = f"{stage}：运行中断"
        raise
    finally:
        progress("[10] 写入本轮 Markdown 报告")
        write_report(work, sha, image, failure)
    progress(f"PASS {sha}")


def publish_report(ssh, remote_path, report_date):
    relative = f"{report_date}/{REPORT_NAME}"
    progress(f"[11] 推送 {relative} 到 nbbb24/tests")
    report = subprocess.check_output([*ssh, f"cat -- {shlex.quote(remote_path)}"], stdin=subprocess.DEVNULL)
    with tempfile.TemporaryDirectory(prefix="a5-test-report-") as directory:
        stream(["git", "clone", "--depth", "1", "--branch", "main", REPORT_REPO, directory])
        path = Path(directory) / relative
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(report)
        git = ["git", "-C", directory]
        stream([*git, "add", "--", relative])
        stream([*git, "diff", "--cached", "--check"])
        changed = output(*git, "diff", "--cached", "--name-only")
        if changed and changed != relative:
            raise RuntimeError(f"待提交文件超出报告范围：{changed}")
        if changed:
            stream([*git, "commit", "-m", "docs(test): update A5 provider copy report"])
            stream([*git, "push", "origin", "HEAD:main"])
    progress(f"https://github.com/nbbb24/tests/blob/main/{relative}")


def connect(args):
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "StrictHostKeyChecking=yes"]
    if args.identity:
        ssh.extend(("-i", str(Path(args.identity).expanduser()), "-o", "IdentitiesOnly=yes"))
    ssh.append(args.host)
    remote = ["python3", "-u", "-", "--remote", "--image", args.image, "--jobs", str(args.jobs)]
    if args.check_only:
        remote.append("--check-only")
    if args.since:
        remote.extend(("--since", args.since))
    remote_command = "PYTHONIOENCODING=utf-8 " + shlex.join(remote)
    progress(f"用现有 SSH 密钥连接 {args.host}")
    report_path = None
    with Path(__file__).open("rb") as script, subprocess.Popen(
        [*ssh, remote_command], stdin=script, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
    ) as child:
        for line in child.stdout:
            print(line, end="", flush=True)
            if line.startswith("REPORT_PATH "):
                report_path = line.removeprefix("REPORT_PATH ").strip()
        if rc := child.wait():
            return rc
    if args.publish and report_path:
        if not REPORT_PATH.fullmatch(report_path):
            raise RuntimeError(f"远端返回的报告路径无效：{report_path}")
        publish_report(ssh, report_path, args.report_date)
    return 0


def run_installed(work):
    work = work.resolve(strict=True)
    if ROOT not in work.parents:
        raise RuntimeError(f"工作目录必须位于 {ROOT} 下")
    sdk = (work / "sdk/memfabric_hybrid/latest").resolve(strict=True)
    libs = sdk / "aarch64-linux/lib64"
    if not os.environ.get("ASCEND_HOME_PATH"):
        raise RuntimeError("先加载 A5 CANN 环境")
    cann = Path(os.environ["ASCEND_HOME_PATH"]).resolve(strict=True)
    logs = work / "logs"
    if "state: installed" not in (logs / "kernel-info.log").read_text(encoding="utf-8"):
        raise RuntimeError("先安装 AICPU，并在 logs/kernel-info.log 保存 mfcli kernel info 输出")
    version = (sdk / "version.info").read_text(encoding="utf-8")
    sha = output("git", "-C", str(work / "src"), "rev-parse", "HEAD")
    if f"CommitId:{sha}" not in version.splitlines():
        raise RuntimeError("已安装 SDK 的 CommitId 与工作目录源码不同")
    sockets = output("ss", "-H", "-ltn").splitlines()
    busy = [line for line in sockets if line.split()[3].rsplit(":", 1)[-1] in {str(port) for port in PORTS}]
    if busy:
        raise RuntimeError(f"实验端口被占用：{busy}")
    test_cards = (1, *CARDS)
    verify_cards(logs / "npu-before-probes.log", cards=test_cards)
    (work / "single-probe.cc").write_text(PROBE_CPP, encoding="utf-8")
    (work / "controller.py").write_text(CONTROLLER, encoding="utf-8")
    subprocess.run(
        ["g++", "-std=c++17", "-O2", "-Wall", "-Wextra", f"-I{sdk}/include/smem/host",
         f"-I{cann}/include", "single-probe.cc", f"-L{libs}", f"-L{cann}/lib64",
         f"-Wl,-rpath,{libs}", f"-Wl,-rpath,{cann}/lib64", "-lmf_smem", "-lascendcl", "-o", "single-probe"],
        cwd=work, check=True,
    )
    token = datetime.now(BEIJING).strftime("probes-%Y%m%d-%H%M%S-%f")
    try:
        run_logged(["env", "MF_A5_HOST_DEVICE_IDS=1", "bash", "-c", 'cd -- "$1"; exec "$2" -u controller.py "$3"', "--",
                    str(work), sys.executable, token], work, "experiment.log")
    finally:
        verify_cards(logs / "npu-after.log", require_idle=False, cards=test_cards)


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description="一键验证 A5 standalone 三节点 Provider 拷贝")
    parser.add_argument("--host", default="root@141.61.133.129", help="SSH 目标，默认 %(default)s")
    parser.add_argument("--identity", help="SSH 私钥文件，默认使用已有 SSH 配置或 ssh-agent")
    parser.add_argument("--image", default=IMAGE, help="测试机上已有的 Docker 镜像")
    parser.add_argument("--jobs", default=6, type=int, help="构建并发数，默认 %(default)s")
    parser.add_argument("--installed-work", type=Path, help="在已部署 SDK 和 AICPU 的本机工作目录运行探针")
    parser.add_argument("--check-only", action="store_true", help="只检查远端提交、空闲卡、镜像和设备节点")
    parser.add_argument("--since", help="上次已测的完整 SHA，远端 HEAD 相同时跳过测试")
    parser.add_argument("--publish", action="store_true", help="测试通过后覆盖并推送 GitHub 测试报告")
    parser.add_argument("--report-date", default=datetime.now(BEIJING).date().isoformat(),
                        help="发布报告的目录日期，默认使用北京时间当天")
    parser.add_argument("--remote", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.jobs < 1 or (args.since and not SHA.fullmatch(args.since)):
        parser.error("--jobs 必须大于 0，--since 必须是 40 位小写 Git SHA")
    if not re.fullmatch(r"(?:[A-Za-z0-9_.-]+@)?[A-Za-z0-9][A-Za-z0-9_.-]*", args.host) or args.host.startswith("-"):
        parser.error("--host 应为 SSH 用户名和主机，如 root@141.61.133.129")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:@-]*", args.image):
        parser.error("--image 应为 Docker 镜像名或镜像 ID")
    try:
        if date.fromisoformat(args.report_date).isoformat() != args.report_date:
            raise ValueError(args.report_date)
    except ValueError:
        parser.error("--report-date 必须使用 YYYY-MM-DD")
    try:
        if args.installed_work is not None:
            run_installed(args.installed_work)
            return 0
        if args.remote:
            remote_run(args)
            return 0
        return connect(args)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as error:
        progress(f"FAIL {error}")
        return 1
    except KeyboardInterrupt:
        progress("运行已中断")
        return 130


if __name__ == "__main__":
    sys.exit(main())
