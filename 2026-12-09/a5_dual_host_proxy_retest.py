"""Verify A5 standalone Proxy copies on two physical A5 hosts."""

import argparse
import ipaddress
import json
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

WORK = "/home/sxy/a5-pr1867-dual-20261209-a29ad667"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no",
       "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=2"]
CARDS = {0: 2, 1: 2, 2: 3, 3: 4, 4: 3, 5: 4}
GROUP = {0: 0, 1: 1, 2: 0, 3: 0, 4: 1, 5: 1}
PROBE = r"""#include <acl/acl.h>
#include <array>
#include <cstdint>
#include <cstdio>
#include <iostream>
#include <string>
#include "smem.h"
#include "smem_bm.h"

constexpr unsigned providerCount = 2;
constexpr unsigned world = 6;
constexpr size_t payloadBytes = 64U << 10;
constexpr size_t poolBytes = 64UL << 20;

int main(int argc, char **argv)
{
    if (argc != 5) return 2;
    const auto rank = static_cast<unsigned>(std::stoul(argv[1]));
    const auto expected = std::stoi(argv[2]);
    uint32_t count = 0;
    int32_t physical = -1;
    const auto countRc = aclrtGetDeviceCount(&count);
    const auto phyRc = aclrtGetPhyDevIdByLogicDevId(0, &physical);
    std::cout << "DEVICE rank=" << rank << " count=" << count << " physical=" << physical
              << " expected=" << expected << " rc=" << countRc << "," << phyRc << std::endl;
    if (countRc || phyRc || count != 1 || physical != expected) return 3;

    const auto role = rank < providerCount ? SMEM_BM_FLAG_PROVIDER : SMEM_BM_FLAG_PROXY;
    int rc = smem_init(0);
    if (rc) return 4;
    smem_set_log_level(1);
    smem_bm_config_t cfg{};
    smem_bm_config_init(&cfg);
    cfg.autoRanking = false;
    cfg.rankId = rank;
    cfg.flags = role;
    cfg.startConfigStoreServer = rank == 0;
    cfg.dynamicWorldSize = true;
    cfg.initTimeout = cfg.createTimeout = cfg.controlOperationTimeout = 25;
    std::snprintf(cfg.hcomUrl, sizeof(cfg.hcomUrl), "%s", argv[4]);
    rc = smem_bm_init(argv[3], world, 0, &cfg);
    if (rc) {
        std::cerr << "bm_init rank=" << rank << " rc=" << rc << " " << smem_get_last_err_msg() << std::endl;
        smem_uninit();
        return 5;
    }
    smem_bm_create_option_t opt{};
    opt.maxDramSize = poolBytes;
    opt.localDRAMSize = rank < providerCount ? poolBytes : 0;
    opt.enable56BitsGva = true;
    opt.flags = role | 255;
    opt.dramShmFd = -1;
    opt.dataOpType = static_cast<smem_bm_data_op_type_t>(SMEMB_DATA_OP_HOST_SHM | SMEMB_DATA_OP_DEVICE_URMA);
    auto *bm = smem_bm_create2(0, &opt);
    rc = bm == nullptr ? -1 : smem_bm_join(bm, 0);
    std::array<unsigned char *, providerCount> global{};
    void *localAddress = nullptr;
    if (!rc) {
        for (unsigned peer = 0; peer < providerCount; ++peer) {
            global[peer] = static_cast<unsigned char *>(smem_bm_ptr_by_mem_type(bm, SMEM_MEM_TYPE_HOST, peer));
            if (global[peer] == nullptr) rc = -1;
        }
        if (!rc && rank < providerCount) {
            rc = smem_bm_gva_to_va(bm, global[rank], SMEM_MEM_TYPE_LOCAL_HOST, &localAddress);
            if (!rc && localAddress == nullptr) rc = -1;
        }
    }
    std::cout << "READY rank=" << rank << " rc=" << rc << " gva_a=" << static_cast<void *>(global[0])
              << " gva_b=" << static_cast<void *>(global[1]) << std::endl;
    for (std::string op; !rc && std::cin >> op && op != "quit";) {
        unsigned sender = 0, peer = 0;
        std::cin >> sender >> peer;
        if (!std::cin || sender < providerCount || sender >= world || peer >= providerCount) {
            rc = -1;
            break;
        }
        const auto offset = sender * payloadBytes;
        std::array<unsigned char, payloadBytes> pattern{}, readback{};
        for (size_t i = 0; i < payloadBytes; ++i) {
            pattern[i] = (17 * i + 3 * (i >> 8) + 59 + 31 * sender) % 251;
        }
        int put = 0, get = 0;
        auto *data = readback.data();
        if (op == "put") {
            smem_copy_params_t args{pattern.data(), global[peer] + offset, payloadBytes, nullptr};
            put = smem_bm_copy(bm, &args, SMEMB_COPY_H2GH, 0);
        }
        if (op == "read" || op == "put") {
            smem_copy_params_t args{global[peer] + offset, readback.data(), payloadBytes, nullptr};
            get = put == 0 ? smem_bm_copy(bm, &args, SMEMB_COPY_GH2H, 0) : put;
        } else if (op == "verify" && localAddress != nullptr && rank == peer) {
            data = static_cast<unsigned char *>(localAddress) + offset;
        } else {
            rc = -1;
            break;
        }
        size_t mismatches = 0;
        uint64_t hash = 14695981039346656037ULL;
        for (size_t i = 0; i < payloadBytes; ++i) {
            mismatches += data[i] != pattern[i];
            hash = (hash ^ data[i]) * 1099511628211ULL;
        }
        std::cout << "RESULT " << op << " rank=" << rank << " sender=" << sender << " peer=" << peer
                  << " write=" << put << " read=" << get << " mismatches=" << mismatches
                  << " fnv64=" << std::hex << hash << std::dec << std::endl;
    }
    if (bm != nullptr) smem_bm_destroy(bm);
    smem_bm_uninit(0);
    smem_uninit();
    return rc ? 6 : 0;
}
"""


def ensure_idle(cards, snapshot):
    for card in cards:
        if not re.search(rf"No running processes found in NPU {card}\s+\|", snapshot):
            raise RuntimeError(f"NPU {card} is occupied or occupancy is unknown")
        if not re.search(rf"^\|\s*{card}\s*\|\s*Ascend950(?:PR|DT)\s*\|\s*OK\s*\|", snapshot, re.MULTILINE):
            raise RuntimeError(f"NPU {card} health is not OK")


def worker(work, node_ip, store_ip, node, full_mesh):
    out = work / "logs" / datetime.now().strftime("run-%Y%m%d-%H%M%S-%f")
    out.mkdir()
    sdk = (work / "sdk/memfabric_hybrid/latest").resolve(strict=True)
    cann = Path(os.environ["ASCEND_HOME_PATH"]).resolve(strict=True)
    libs = sdk / "aarch64-linux/lib64"
    source = out / "probe.cc"
    exe = out / "probe"
    source.write_text(PROBE, encoding="utf-8")
    procs = {}
    ranks = tuple(rank for rank, group in GROUP.items() if group == node)
    cards = [CARDS[rank] for rank in ranks]
    snapshot = subprocess.check_output(["npu-smi", "info"], text=True)
    (out / "npu-before.log").write_text(snapshot, encoding="utf-8")
    ensure_idle(cards, snapshot)
    subprocess.run(["g++", "-std=c++17", "-O2", "-Wall", "-Wextra", f"-I{sdk}/include/smem/host",
                    f"-I{cann}/include", str(source), f"-L{libs}", f"-L{cann}/lib64",
                    f"-Wl,-rpath,{libs}", f"-Wl,-rpath,{cann}/lib64", "-lmf_smem", "-lascendcl",
                    "-o", str(exe)], check=True)

    def wait_line(rank, pattern, offset=0):
        deadline = time.monotonic() + 37
        path = out / f"rank{rank}.log"
        while time.monotonic() < deadline:
            with path.open("rb") as file:
                file.seek(offset)
                match = re.search(pattern, file.read().decode(errors="replace"), re.MULTILINE)
            if match:
                return match[0]
            if procs[rank].poll() is not None:
                break
            time.sleep(0.15)
        last = "\n".join(path.read_text(errors="replace").splitlines()[-14:])
        raise RuntimeError(f"rank {rank} did not emit {pattern}; {path}\n{last}")

    def reply(value):
        print(json.dumps({"value": value}), flush=True)

    print(json.dumps({"value": str(out)}), flush=True)
    try:
        for line in sys.stdin:
            op, *args = json.loads(line)
            try:
                if op == "start":
                    rank, = args
                    card = CARDS[rank]
                    ensure_idle((card,), subprocess.check_output(["npu-smi", "info"], text=True))
                    env = dict(os.environ, ASCEND_RT_VISIBLE_DEVICES=str(card),
                               MF_HYBM_URMA_SWAP_SPACE_SIZE="16", TEST_MF_TRANSPORT_FULL_MESH=str(full_mesh),
                               ASCEND_PROCESS_LOG_PATH=str(out / f"ascend-{rank}"))
                    env.pop("TEST_MF_STANDALONE_NODE_GROUP", None)
                    (out / f"ascend-{rank}").mkdir()
                    with (out / f"rank{rank}.log").open("w", encoding="utf-8") as log:
                        procs[rank] = subprocess.Popen(
                            [str(exe), str(rank), str(card), f"tcp://{store_ip}:48942",
                             f"tcp://{node_ip}:{48948 + rank}"],
                            stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT, text=True, env=env)
                    reply(f"host={node_ip} rank={rank} npu={card}")
                elif op == "wait":
                    reply(wait_line(*args))
                elif op == "command":
                    rank, command = args
                    offset = (out / f"rank{rank}.log").stat().st_size
                    procs[rank].stdin.write(command + "\n")
                    procs[rank].stdin.flush()
                    reply(wait_line(rank, rf"^RESULT {command.split()[0]} rank={rank}[^\n]*", offset))
                elif op == "quit":
                    break
            except (RuntimeError, OSError) as error:
                print(json.dumps({"error": str(error)}), flush=True)
    finally:
        for proc in procs.values():
            if proc.poll() is None:
                try:
                    proc.stdin.write("quit\n")
                    proc.stdin.flush()
                except BrokenPipeError:
                    pass
        status = {}
        for rank, proc in procs.items():
            try:
                status[rank] = proc.wait(timeout=65)
            except subprocess.TimeoutExpired:
                proc.kill()
                status[rank] = proc.wait()
        snapshot = subprocess.check_output(["npu-smi", "info"], text=True)
        (out / "npu-after.log").write_text(snapshot, encoding="utf-8")
        ensure_idle(cards, snapshot)
        reply(status)


class Host:
    def __init__(self, ip, store, node, work, full_mesh):
        command = shlex.join(["bash", f"{work}/a5-dual-env.sh", "worker", ip, store, str(node), str(full_mesh)])
        self.proc = subprocess.Popen([*SSH, f"root@{ip}", command], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, encoding="utf-8")
        self.ip = ip

    def receive(self):
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError(f"SSH worker {self.ip} stopped, rc={self.proc.poll()}")
        item = json.loads(line)
        if "error" in item:
            raise RuntimeError(f"{self.ip}: {item['error']}")
        print(f"{self.ip} {item['value']}", flush=True)
        return item["value"]

    def send(self, *cmd):
        self.proc.stdin.write(json.dumps(cmd) + "\n")
        self.proc.stdin.flush()

    def request(self, *cmd):
        self.send(*cmd)
        return self.receive()


def check(line, **values):
    parsed = dict(re.findall(r"(\w+)=([^\s]+)", line))
    for key, value in values.items():
        if parsed.get(key) != str(value):
            raise RuntimeError(f"expected {key}={value}: {line}")
    return parsed


def controller(ips, work, full_mesh):
    hosts = []
    try:
        print("[1/4] Compile the probe and check cards on both hosts", flush=True)
        for node, ip in enumerate(ips):
            hosts.append(Host(ip, ips[0], node, work, full_mesh))
        for host in hosts:
            host.receive()

        print("[2/4] Start two providers and four proxies", flush=True)
        for rank, group in GROUP.items():
            hosts[group].request("start", rank)
            if rank == 0:
                hosts[0].request("wait", 0, r"start store server success[^\n]*")
        for rank, group in GROUP.items():
            host = hosts[group]
            check(host.request("wait", rank, rf"^DEVICE rank={rank}[^\n]*"),
                  count=1, physical=CARDS[rank], rc="0,0")
            check(host.request("wait", rank, rf"^READY rank={rank}[^\n]*"), rc=0)
            if rank < 2:
                check(host.request("wait", rank, rf"node identity localIp=\S+ metaIp=\S+ role=provider rank={rank}"),
                      localIp=ips[group], metaIp=ips[0])

        for phase, remote in (("3/4", False), ("4/4", True)):
            print(f"[{phase}] Proxy copies through {'remote URMA' if remote else 'local Provider'}", flush=True)
            for rank in (2, 3, 4, 5):
                group = GROUP[rank]
                peer = 1 - group if remote else group
                source = hosts[group]
                destination = hosts[peer]
                verdict = "REMOTE" if remote else "LOCAL"
                source.request("wait", rank, rf"import provider rank={peer} identity=\S+ verdict={verdict}")
                if remote:
                    source.request("wait", rank, rf"URMA proxy link established, providerRank={peer} proxyRank={rank}\b")
                result = check(source.request("command", rank, f"put {rank} {peer}"),
                               peer=peer, write=0, read=0, mismatches=0)
                check(destination.request("command", peer, f"verify {rank} {peer}"),
                      mismatches=0, fnv64=result["fnv64"])
                receiver = 2 + 2 * peer
                if remote:
                    check(destination.request("command", receiver, f"read {rank} {peer}"),
                          read=0, mismatches=0, fnv64=result["fnv64"])
            print(f"{'CROSS_PROXY_RESULT' if remote else 'LOCAL_PROXY_RESULT'} passed=4 bytes_per_transfer=65536",
                  flush=True)
    finally:
        failed = sys.exc_info()[0] is not None
        cleanup = []
        errors = []
        for host in hosts:
            if host.proc.poll() is None:
                try:
                    host.send("quit")
                    cleanup.append(host)
                except BrokenPipeError as error:
                    errors.append(f"{host.ip}: {error}")
        status = []
        for host in cleanup:
            try:
                status.extend(host.receive().values())
                host.proc.stdin.close()
                host.proc.wait(timeout=85)
            except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
                errors.append(f"{host.ip}: {error}")
        if errors or len(status) != len(CARDS) or any(status):
            message = f"cleanup exit codes={status}, errors={errors}"
            if not failed:
                raise RuntimeError(message)
            print(message, file=sys.stderr, flush=True)
    print("EXPERIMENT_STATUS 0", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hosts", nargs=2, default=("192.168.45.86", "192.168.45.87"), type=ipaddress.IPv4Address)
    parser.add_argument("--work", default=WORK)
    parser.add_argument("--full-mesh", type=int, choices=(0, 1), default=1)
    parser.add_argument("--worker", nargs=5, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        work, node, store, group, full_mesh = args.worker
        worker(Path(work), node, store, int(group), int(full_mesh))
    else:
        if not re.fullmatch(r"/home/sxy/a5-pr1867-dual-[A-Za-z0-9-]+", args.work):
            parser.error("--work must be an A5 experiment directory under /home/sxy")
        controller(tuple(map(str, args.hosts)), args.work, args.full_mesh)


if __name__ == "__main__":
    main()
