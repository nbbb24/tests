#!/usr/bin/env python3
"""Run the A5 standalone three-node temporary-link test with a local SDK.

Source the CANN environment and install the HYBM AICPU kernel before running.
The test requires Linux, seven idle A5 devices, and mount/network namespace privileges.
"""
import argparse
import ctypes as ct
import hashlib
import json
import os
import platform
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback


PROVIDER = 1 << 12
PROXY = 1 << 11
HOST_SHM = 1 << 5
DEVICE_URMA = 1 << 6
HOST_GVA = 3
LOCAL_HOST = 1
GH2H, H2GH, G2G = 6, 7, 8
NOT_CONNECTED = -2014
POOL_BYTES = 64 << 20
COPY_BYTES = 64 << 10
SENTINEL = b"\xa5" * COPY_BYTES
STORE = b"tcp://192.0.2.1:18742"
RANK_NODES = ("A", "B", "C", "A", "A", "B", "C")
EVENT = "MF_TEST "
TIMEOUT = 150


class TlsConfig(ct.Structure):
    _fields_ = [("enable", ct.c_bool)] + [
        (field, ct.c_char * 256) for field in ("ca", "crl", "cert", "key", "password", "package", "decrypter")
    ]


class BmConfig(ct.Structure):
    _fields_ = [
        ("init_timeout", ct.c_uint32), ("create_timeout", ct.c_uint32), ("control_timeout", ct.c_uint32),
        ("start_store", ct.c_bool), ("store_only", ct.c_bool), ("dynamic", ct.c_bool),
        ("unified", ct.c_bool), ("auto_ranking", ct.c_bool),
        ("rank", ct.c_uint32), ("flags", ct.c_uint32), ("hcom_url", ct.c_char * 64),
        ("hcom_tls", TlsConfig), ("store_tls", TlsConfig),
    ]


class CreateOptions(ct.Structure):
    _fields_ = [
        ("max_dram", ct.c_uint64), ("max_hbm", ct.c_uint64),
        ("local_dram", ct.c_uint64), ("local_hbm", ct.c_uint64),
        ("data_op", ct.c_int), ("enable_56_bits", ct.c_bool), ("flags", ct.c_uint32),
        ("tag", ct.c_char * 32), ("tag_op", ct.c_char * 256), ("dram_shm_fd", ct.c_int),
    ]


class CopyParams(ct.Structure):
    _fields_ = [
        ("source", ct.c_void_p), ("target", ct.c_void_p),
        ("size", ct.c_size_t), ("stream", ct.c_void_p),
    ]


class BatchParams(ct.Structure):
    _fields_ = [
        ("sources", ct.POINTER(ct.c_void_p)), ("targets", ct.POINTER(ct.c_void_p)),
        ("sizes", ct.POINTER(ct.c_uint64)), ("count", ct.c_uint32), ("stream", ct.c_void_p),
    ]


def load_smem(lib_dir):
    lib = ct.CDLL(str(lib_dir / "libmf_smem.so"))
    pointer, u32, u64, text = ct.c_void_p, ct.c_uint32, ct.c_uint64, ct.c_char_p
    signatures = {
        "smem_init": (ct.c_int32, (u32,)),
        "smem_uninit": (None, ()),
        "smem_set_log_level": (ct.c_int32, (ct.c_int,)),
        "smem_bm_config_init": (ct.c_int32, (ct.POINTER(BmConfig),)),
        "smem_bm_init": (ct.c_int32, (text, u32, ct.c_uint16, ct.POINTER(BmConfig))),
        "smem_bm_uninit": (None, (u32,)),
        "smem_bm_create2": (pointer, (u32, ct.POINTER(CreateOptions))),
        "smem_bm_destroy": (None, (pointer,)),
        "smem_bm_join": (ct.c_int32, (pointer, u32)),
        "smem_bm_leave": (ct.c_int32, (pointer, u32)),
        "smem_bm_ptr_by_mem_type": (pointer, (pointer, ct.c_int, ct.c_uint16)),
        "smem_bm_gva_to_va": (ct.c_int32, (pointer, pointer, ct.c_int, ct.POINTER(pointer))),
        "smem_bm_copy": (ct.c_int32, (pointer, ct.POINTER(CopyParams), ct.c_int, u32)),
        "smem_bm_copy_batch": (ct.c_int32, (pointer, ct.POINTER(BatchParams), ct.c_int, u32)),
        "smem_config_store_create_server": (pointer, (text,)),
        "smem_config_store_destroy_server": (None, (pointer, text)),
        "smem_config_store_create_link": (ct.c_int32, (pointer, u32, u32, u32, ct.POINTER(u64))),
        "smem_config_store_close_link": (ct.c_int32, (pointer, u64, u32)),
    }
    for name, (return_type, params) in signatures.items():
        function = getattr(lib, name)
        function.restype = return_type
        function.argtypes = params
    return lib


def payload(seed):
    return bytes((17 * i + 3 * (i >> 8) + seed) % 251 for i in range(COPY_BYTES))


def event(operation, **result):
    print(EVENT + json.dumps({"operation": operation, **result}), flush=True)


def expect(rc, operation, wanted=0):
    if rc != wanted:
        raise RuntimeError(f"{operation}: rc={rc}, expected={wanted}")


def worker(rank, lib_dir):
    lib = load_smem(lib_dir)
    provider = rank < 3
    flags = PROVIDER if provider else PROXY
    handle, store, local = None, None, ct.c_void_p()
    active, joined = False, False
    links = {}
    expect(lib.smem_init(0), "smem_init")
    try:
        lib.smem_set_log_level(1)
        config = BmConfig()
        expect(lib.smem_bm_config_init(ct.byref(config)), "smem_bm_config_init")
        config.auto_ranking = False
        config.start_store = rank == 0
        config.dynamic = True
        config.rank = rank
        config.flags = flags
        config.control_timeout = 90
        expect(lib.smem_bm_init(STORE, len(RANK_NODES), 0, ct.byref(config)), "smem_bm_init")
        active = True
        if rank == 0:
            store = lib.smem_config_store_create_server(STORE)
            if not store:
                raise RuntimeError("smem_config_store_create_server returned NULL")

        options = CreateOptions(max_dram=POOL_BYTES, local_dram=POOL_BYTES if provider else 0,
                                data_op=HOST_SHM | DEVICE_URMA, flags=flags, dram_shm_fd=-1)
        handle = lib.smem_bm_create2(0, ct.byref(options))
        if not handle:
            raise RuntimeError("smem_bm_create2 returned NULL")
        expect(lib.smem_bm_join(handle, 0), "smem_bm_join")
        joined = True
        pools = [lib.smem_bm_ptr_by_mem_type(handle, HOST_GVA, peer) for peer in range(3)]
        if not all(pools):
            raise RuntimeError("one or more provider pool addresses are unavailable")
        if provider:
            expect(lib.smem_bm_gva_to_va(handle, pools[rank], LOCAL_HOST, ct.byref(local)), "smem_bm_gva_to_va")
            if not local.value:
                raise RuntimeError("local DRAM VA is NULL")
            ct.memset(local.value, 0xA5, 16 * COPY_BYTES)
        event("ready", rc=0, rank=rank, role="provider" if provider else "proxy",
              gva=[hex(address) for address in pools])

        for line in sys.stdin:
            command = json.loads(line)
            op = command[0]
            if op == "quit":
                break
            if op in ("put", "read", "verify"):
                _, peer, slot, seed = command
                address = pools[peer] + slot * COPY_BYTES
                expected = payload(seed)
                rc = 0
                if op == "put":
                    buffer = ct.create_string_buffer(expected)
                    params = CopyParams(ct.addressof(buffer), address, COPY_BYTES)
                    rc = lib.smem_bm_copy(handle, ct.byref(params), H2GH, 0)
                    event(op, rc=rc)
                    continue
                if op == "read":
                    buffer = ct.create_string_buffer(COPY_BYTES)
                    params = CopyParams(address, ct.addressof(buffer), COPY_BYTES)
                    rc = lib.smem_bm_copy(handle, ct.byref(params), GH2H, 0)
                    actual = buffer.raw
                elif provider and peer == rank:
                    actual = ct.string_at(local.value + slot * COPY_BYTES, COPY_BYTES)
                else:
                    raise RuntimeError("local verification requires its provider process")
                event(op, rc=rc, matches=actual == expected, sentinel=actual == SENTINEL,
                      sha256=hashlib.sha256(actual).hexdigest())
                continue

            if rank != 0:
                raise RuntimeError(f"rank {rank} cannot issue {op}")
            peer = command[1]
            link_id = links.get(peer, 0)
            if op == "open":
                new_link = ct.c_uint64()
                rc = lib.smem_config_store_create_link(store, 0, peer, 30_000, ct.byref(new_link))
                if rc == 0:
                    link_id = links[peer] = new_link.value
            elif op == "close":
                rc = lib.smem_config_store_close_link(store, link_id, 30_000)
                if rc == 0:
                    del links[peer]
            elif op == "mixed_batch":
                _, first, second = command
                addresses = ct.c_void_p * 2
                sources = addresses(pools[0], pools[0])
                targets = addresses(pools[first] + 12 * COPY_BYTES, pools[second] + 12 * COPY_BYTES)
                sizes = (ct.c_uint64 * 2)(COPY_BYTES, COPY_BYTES)
                params = BatchParams(sources, targets, sizes, len(sizes))
                print(f"    smem_bm_copy_batch once: src={[hex(addr) for addr in sources]} "
                      f"dst={[hex(addr) for addr in targets]} bytes={[size for size in sizes]}", flush=True)
                rc = lib.smem_bm_copy_batch(handle, ct.byref(params), G2G, 0)
                event(op, rc=rc, targets=[first, second], link_ids=[links[first], links[second]],
                      source_gvas=[hex(addr) for addr in sources], target_gvas=[hex(addr) for addr in targets])
                continue
            elif op == "batch":
                addresses = ct.c_void_p * 2
                sources = addresses(pools[0], pools[0] + COPY_BYTES)
                targets = addresses(pools[peer] + 8 * COPY_BYTES, pools[peer] + 9 * COPY_BYTES)
                sizes = (ct.c_uint64 * 2)(COPY_BYTES, COPY_BYTES)
                params = BatchParams(sources, targets, sizes, len(sizes))
                rc = lib.smem_bm_copy_batch(handle, ct.byref(params), G2G, 0)
            elif op == "transfer":
                _, _, source_slot, target_slot = command
                params = CopyParams(pools[0] + source_slot * COPY_BYTES,
                                    pools[peer] + target_slot * COPY_BYTES, COPY_BYTES)
                rc = lib.smem_bm_copy(handle, ct.byref(params), G2G, 0)
            else:
                raise RuntimeError(f"unknown worker operation: {op}")
            event(op, rc=rc, link_id=link_id)
    finally:
        cleanup = []
        for link in links.values():
            cleanup.append(lib.smem_config_store_close_link(store, link, 30_000))
        if joined:
            cleanup.append(lib.smem_bm_leave(handle, 0))
        if handle:
            lib.smem_bm_destroy(handle)
        if store:
            lib.smem_config_store_destroy_server(store, None)
        if active:
            lib.smem_bm_uninit(0)
        lib.smem_uninit()
        if any(cleanup):
            raise RuntimeError(f"rank {rank} cleanup returned {cleanup}")


def run_command(*argv):
    subprocess.run(argv, check=True)


def idle_devices():
    output = subprocess.check_output(("npu-smi", "info"), text=True)
    return {int(item) for item in re.findall(r"No running processes found in NPU (\d+)\b", output)}, output


def wait_for_netns(pid):
    current = os.readlink("/proc/self/ns/net")
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if os.readlink(f"/proc/{pid}/ns/net") != current:
            return
        time.sleep(0.05)
    raise RuntimeError(f"network namespace for PID {pid} did not become ready")


def start_network(namespaces):
    run_command("ip", "link", "set", "lo", "up")
    run_command("ip", "link", "add", "a5bridge", "type", "bridge")
    run_command("ip", "address", "add", "192.0.2.1/29", "dev", "a5bridge")
    run_command("ip", "link", "set", "a5bridge", "up")
    for index, node in enumerate(("B", "C"), start=2):
        process = subprocess.Popen(("unshare", "--net", "sleep", "infinity"))
        namespaces[node] = process
        wait_for_netns(process.pid)
        host, peer = f"a5host{index}", f"a5peer{index}"
        run_command("ip", "link", "add", host, "type", "veth", "peer", "name", peer)
        run_command("ip", "link", "set", peer, "netns", str(process.pid))
        run_command("ip", "link", "set", host, "master", "a5bridge")
        run_command("ip", "link", "set", host, "up")
        ns = ("nsenter", "-t", str(process.pid), "-n")
        run_command(*ns, "ip", "link", "set", "lo", "up")
        run_command(*ns, "ip", "address", "add", f"192.0.2.{index}/29", "dev", peer)
        run_command(*ns, "ip", "link", "set", peer, "up")


class Rank:
    def __init__(self, rank, card, lib_dir, run_dir, namespaces, oci_launcher=None):
        free, snapshot = idle_devices()
        (run_dir / f"npu-pre-rank{rank}.log").write_text(snapshot)
        if card not in free:
            raise RuntimeError(f"NPU {card} became occupied before rank {rank} started; see {run_dir}")
        self.rank = rank
        self.path = run_dir / f"rank{rank}.log"
        self.messages = queue.Queue()
        node = RANK_NODES[rank]
        argv = [sys.executable, str(Path(__file__).resolve()), "--worker", str(rank), str(lib_dir)]
        if oci_launcher:
            net = f"/proc/{namespaces[node].pid}/ns/net" if node in namespaces else "/proc/self/ns/net"
            argv = [sys.executable, str(oci_launcher), "worker", str(rank), str(card), str(run_dir), net]
        elif node in namespaces:
            argv = ["nsenter", "-t", str(namespaces[node].pid), "-n", *argv]
        env = dict(os.environ, ASCEND_RT_VISIBLE_DEVICES=str(card), MEMFABRIC_PROVIDER_PORT="18743",
                   LD_LIBRARY_PATH=str(lib_dir) + ":" + os.environ.get("LD_LIBRARY_PATH", ""))
        self.process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, env=env, encoding="utf-8", errors="replace")
        self.reader = threading.Thread(target=self.read_output)
        self.reader.start()
        print(f"    node={node} rank={rank} NPU={card} starting", flush=True)

    def read_output(self):
        try:
            with self.path.open("w", buffering=1) as log:
                for line in self.process.stdout:
                    log.write(line)
                    if line.startswith(EVENT):
                        self.messages.put(json.loads(line[len(EVENT):]))
        finally:
            self.messages.put(None)

    def receive(self, op):
        try:
            result = self.messages.get(timeout=TIMEOUT)
        except queue.Empty as error:
            raise RuntimeError(f"rank {self.rank} timed out during {op}; see {self.path}") from error
        if result is None or result["operation"] != op:
            raise RuntimeError(f"rank {self.rank} did not complete {op}; see {self.path}")
        return result

    def request(self, *command, expected=0):
        self.process.stdin.write(json.dumps(command) + "\n")
        self.process.stdin.flush()
        result = self.receive(command[0])
        values = {key: value for key, value in result.items() if key != "operation"}
        print(f"    rank={self.rank} {' '.join(map(str, command))}: {values}", flush=True)
        expect(result["rc"], f"rank {self.rank} {command[0]}", expected)
        return result

    def stop(self):
        if self.process.poll() is None:
            try:
                self.process.stdin.write('["quit"]\n')
                self.process.stdin.flush()
            except BrokenPipeError:
                pass
        try:
            rc = self.process.wait(timeout=90)
        except subprocess.TimeoutExpired:
            self.process.kill()
            rc = self.process.wait()
        self.reader.join()
        print(f"    rank={self.rank} exit={rc}", flush=True)
        return rc


def check_data(ranks, provider, slot, seed, proxy=None, *, sentinel=False):
    results = [ranks[provider].request("verify", provider, slot, seed)]
    if proxy is not None:
        results.append(ranks[proxy].request("read", provider, slot, seed))
    key = "sentinel" if sentinel else "matches"
    if not all(result[key] for result in results):
        raise RuntimeError(f"provider {provider} slot {slot} did not pass {key} verification")


def experiment(ranks):
    print("[2/6] Normal proxy traffic on node A", flush=True)
    for sender, receiver, slot, seed in ((3, 4, 0, 59), (4, 3, 1, 63)):
        ranks[sender].request("put", 0, slot, seed)
        check_data(ranks, 0, slot, seed, receiver)

    print("[3/6] Open A -> B and A -> C", flush=True)
    for peer in (1, 2):
        for slot in (8, 9, 10, 11, 12):
            check_data(ranks, peer, slot, 59, sentinel=True)
    source = ranks[0]
    ab, ac = (source.request("open", peer)["link_id"] for peer in (1, 2))
    if not ab or not ac or ab == ac:
        raise RuntimeError(f"expected different valid link handles, got {ab} and {ac}")

    print("[4/6] One smem_bm_copy_batch call with the same source buffer and two target providers", flush=True)
    result = source.request("mixed_batch", 1, 2)
    if result["targets"] != [1, 2] or result["link_ids"] != [ab, ac]:
        raise RuntimeError(f"mixed-target batch used unexpected links: {result}")
    check_data(ranks, 1, 12, 59, 5)
    check_data(ranks, 2, 12, 59, 6)
    print("    Separate per-target batches for comparison", flush=True)
    for peer, proxy in ((1, 5), (2, 6)):
        source.request("batch", peer)
        check_data(ranks, peer, 8, 59, proxy)
        check_data(ranks, peer, 9, 63, proxy)

    print("[5/6] Close A -> B and confirm A -> C still copies", flush=True)
    source.request("close", 1)
    source.request("transfer", 1, 0, 10, expected=NOT_CONNECTED)
    check_data(ranks, 1, 10, 59, sentinel=True)
    result = source.request("transfer", 2, 1, 10)
    if result["link_id"] != ac:
        raise RuntimeError("the remaining path did not use its original link handle")
    check_data(ranks, 2, 10, 63, 6)

    print("[6/6] Close A -> C and verify both paths reject new writes", flush=True)
    source.request("close", 2)
    for peer in (1, 2):
        source.request("transfer", peer, 1, 11, expected=NOT_CONNECTED)
        check_data(ranks, peer, 11, 63, sentinel=True)


def isolated_run(args, lib_dir):
    run_dir = Path(tempfile.mkdtemp(prefix="a5-kv-three-", dir=args.work_dir))
    print(f"Logs: {run_dir}", flush=True)
    for name in ("shm", "tmp", "var-log", "ascend"):
        (run_dir / name).mkdir()
    run_command("mount", "-t", "tmpfs", "-o", "mode=0700,size=512m", "tmpfs", str(run_dir / "shm"))
    needed_paths = (run_dir.resolve(), lib_dir.resolve(), Path(__file__).resolve(), Path(sys.executable).resolve())
    for target, name in (("/dev/shm", "shm"), ("/dev/hugepages", "shm"), ("/tmp", "tmp"), ("/var/log", "var-log")):
        path = Path(target).resolve()
        if path.is_dir() and not any(path == needed or path in needed.parents for needed in needed_paths):
            run_command("mount", "--bind", str(run_dir / name), target)
    os.environ.update(TEST_MF_TRANSPORT_FULL_MESH="1", ASCEND_PROCESS_LOG_PATH=str(run_dir / "ascend"),
                      TMPDIR=str(run_dir / "tmp"))

    free, snapshot = idle_devices()
    (run_dir / "npu-pre.log").write_text(snapshot)
    preferred = (2, 5, 7, 3, 4, 6, 1, 0)
    cards = args.cards or [card for card in preferred if card in free][:len(RANK_NODES)]
    if len(cards) != len(RANK_NODES) or len(set(cards)) != len(RANK_NODES) or not set(cards) <= free:
        raise RuntimeError(f"seven different idle NPUs required; requested {cards}; free {sorted(free)}")

    print(f"[1/6] Start three nodes, three providers and four proxies; cards by rank={cards}", flush=True)
    namespaces, ranks, codes = {}, {}, []
    try:
        start_network(namespaces)
        for rank, card in enumerate(cards):
            ranks[rank] = Rank(rank, card, lib_dir, run_dir, namespaces, args.oci_launcher)
            if rank < 3:
                ready = ranks[rank].receive("ready")
                print(f"    rank={rank} ready gva={ready['gva']}", flush=True)
        for rank in range(3, len(cards)):
            ready = ranks[rank].receive("ready")
            print(f"    rank={rank} ready gva={ready['gva']}", flush=True)
        experiment(ranks)
    finally:
        print("[cleanup] Stop all ranks and capture final device occupancy", flush=True)
        try:
            for process in reversed(list(ranks.values())):
                codes.append(process.stop())
        finally:
            for process in namespaces.values():
                process.terminate()
                process.wait(timeout=5)
            _, after = idle_devices()
            (run_dir / "npu-post.log").write_text(after)
    if any(codes):
        raise RuntimeError(f"one or more rank processes exited with an error: {codes}")
    print(f"PASS: proxy traffic, both temporary links, data checks and close isolation. Logs: {run_dir}", flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--sdk", type=Path, help="installed SDK version directory, or set MEMFABRIC_HYBRID_HOME_PATH")
    cli.add_argument("--work-dir", type=Path, default=Path.cwd(), help="existing directory for per-run logs")
    cli.add_argument("--cards", nargs=7, type=int, metavar="NPU", help="physical device IDs in rank order")
    cli.add_argument("--oci-launcher", type=Path, help="optional OCI worker launcher generated by the container setup")
    cli.add_argument("--isolated", action="store_true", help=argparse.SUPPRESS)
    cli.add_argument("--worker", nargs=2, help=argparse.SUPPRESS)
    args = cli.parse_args()
    if args.worker:
        worker(int(args.worker[0]), Path(args.worker[1]))
        return
    if sys.platform != "linux":
        raise RuntimeError("run this script on the Linux A5 host")
    sdk = args.sdk or os.environ.get("MEMFABRIC_HYBRID_HOME_PATH")
    if not sdk:
        raise RuntimeError("provide --sdk or source the MemFabric SDK set_env.sh")
    lib_dir = Path(sdk).resolve() / f"{platform.machine()}-linux" / "lib64"
    if not (lib_dir / "libmf_smem.so").is_file():
        raise RuntimeError(f"libmf_smem.so is missing from {lib_dir}")
    if not args.isolated:
        for program in ("npu-smi", "unshare", "nsenter", "ip", "mount"):
            if shutil.which(program) is None:
                raise RuntimeError(f"{program} is required")
        os.execvpe("unshare", ["unshare", "--mount", "--net", "--propagation", "private",
                              sys.executable, str(Path(__file__).resolve()), *sys.argv[1:], "--isolated"], os.environ)
    isolated_run(args, lib_dir)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError):
        traceback.print_exc()
        sys.exit(1)
