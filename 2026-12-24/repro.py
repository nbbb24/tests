"""A5, two ranks. Verify exactly three G2G calls and their native pending records."""
import argparse
import ctypes as ct
import multiprocessing as mp
import os
import tempfile
import time

SIZE = 4096
INVALID = 2**32 - 1
REVS = {
    "v1.3.1": "137c52fb",
    "release/1.3": "140a24fd",
    "master": "7ced4c66",
    "release/1.5": "c0b5b75e",
}


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def check_trace(ref, inject, results, trace):
    """Require proof of the exact path. A nonzero copy result alone proves nothing."""
    old = inject and ref in {"v1.3.1", "master", "release/1.5"}
    require([x != 0 for x in results] == [False, inject, old], f"unexpected rc={results}")
    events = [row.split() for row in trace.splitlines()]
    entries = [e for e in events if e[0] == "enter"]
    require(len(entries) == 3 and all(len(e) == 7 for e in entries), "missing/extra URMA calls")
    ctx = entries[0][2]
    expected = []
    for i, event in enumerate(entries, 1):
        blocked = old and i == 3
        slot = int(event[6])
        require(0 <= slot < 65536, "invalid new slot")
        expected.append(["enter", REVS[ref], ctx, "1", "2" if blocked else "1",
                         str(INVALID if blocked else slot), str(slot)])
        if blocked:
            expected.append(["invalid", str(INVALID)])
        else:
            expected.append(["synced", str(i), str(int(inject and i == 2))])
            expected.append(["exit", "1" if old and i == 2 else "0"])
    require(events == expected, f"unexpected trace, expected {expected}")
    if inject:
        require(entries[1][6] != entries[2][6], "quarantined notify reused")


def rank_main(rank, args, barrier):
    import memfabric_hybrid as mf
    from memfabric_hybrid import bm

    with tempfile.TemporaryFile() as probe:
        os.environ.pop("MF_TEST_URMA_INJECT", None)
        os.environ.pop("MF_TEST_URMA_FD", None)
        if rank == 0:
            os.environ["MF_TEST_URMA_FD"] = str(probe.fileno())
            if args.inject:
                os.environ["MF_TEST_URMA_INJECT"] = "1"
            print("package", mf.__file__, "pid", os.getpid(), flush=True)
        require(mf.initialize() == 0, "mf.initialize")
        ready = joined = False
        handle = None
        try:
            cfg = bm.BmConfig()
            cfg.auto_ranking = False
            cfg.rank_id = rank
            cfg.start_store = rank == 0
            cfg.set_nic(args.nic)
            require(bm.initialize(args.store, 2, args.devices[rank], cfg) == 0, "bm.initialize")
            ready = True
            handle = bm.create2(id=0, local_dram_size=1 << 30, max_dram_size=1 << 30,
                                data_op_type=bm.BmDataOpType.DEVICE_URMA)
            require(handle is not None and handle.join() == 0, "create/join")
            joined = True
            barrier.wait()
            local = handle.peer_rank_ptr(rank, bm.BmMemType.HOST)
            remote = handle.peer_rank_ptr(1 - rank, bm.BmMemType.HOST)
            require(local and remote, "missing host GVA")
            copy = handle.copy_data
            types = bm.BmCopyType
            buf = ct.create_string_buffer(SIZE)
            for i in range(3):
                ct.memset(buf, 41 + i if rank == 0 else 0, SIZE)
                require(copy(ct.addressof(buf), local + i * SIZE, SIZE, types.H2G, 0) == 0, "local fill")
            barrier.wait()
            if rank == 0:
                results = []
                for i in range(3):
                    off = i * SIZE
                    rc = copy(local + off, remote + off, SIZE, types.G2G, 0)
                    results.append(rc)
                    print(f"rank=0 io={i+1} rc={rc}", flush=True)
                    if i < 2:
                        require((rc != 0) == (args.inject and i == 1), "unexpected warmup/fault result")
                probe.seek(0)
                trace = probe.read().decode()
                print(trace, flush=True)
                check_trace(args.ref, args.inject, results, trace)
            barrier.wait()
            if rank == 1:
                verify = [0] if args.inject and args.ref == "v1.3.1" else [0, 2]
                if not args.inject:
                    verify.append(1)
                for i in verify:
                    require(copy(local + i * SIZE, ct.addressof(buf), SIZE, types.G2H, 0) == 0, "local read")
                    require(buf.raw == bytes([41 + i]) * SIZE, f"payload mismatch io={i+1}")
                    print(f"rank=1 io={i+1} payload=OK", flush=True)
            barrier.wait()
        except BaseException:
            barrier.abort()
            raise
        finally:
            try:
                if joined:
                    require(handle.leave() == 0, "leave")
            finally:
                if handle is not None:
                    handle.destroy()
                if ready:
                    bm.uninitialize(0)
                mf.uninitialize()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--ref", choices=REVS, required=True)
    p.add_argument("--devices", type=int, nargs=2, required=True)
    p.add_argument("--store", default="tcp://127.0.0.1:18572")
    p.add_argument("--nic", default="tcp://127.0.0.1:19005")
    p.add_argument("--inject", action="store_true")
    p.add_argument("--timeout", type=int, default=180)
    args = p.parse_args()
    if min(args.devices) < 0 or len(set(args.devices)) != 2 or args.timeout <= 0:
        p.error("two distinct nonnegative devices and a positive timeout required")
    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(2, timeout=args.timeout)
    ranks = [ctx.Process(target=rank_main, args=(i, args, barrier)) for i in range(2)]
    deadline = time.monotonic() + args.timeout
    try:
        for proc in ranks:
            proc.start()
        while any(proc.is_alive() for proc in ranks):
            require(time.monotonic() < deadline, "rank timeout")
            require(all(proc.exitcode in (None, 0) for proc in ranks), "rank failed")
            time.sleep(0.2)
        require(all(proc.exitcode == 0 for proc in ranks), "rank failed")
    finally:
        for proc in ranks:
            if proc.is_alive():
                proc.terminate()
                proc.join(5)
                if proc.is_alive():
                    proc.kill()
                    proc.join(5)
    result = "CONTROL_OK" if not args.inject else (
        "REPRODUCED" if args.ref in {"v1.3.1", "master", "release/1.5"} else "RECOVERED"
    )
    print("PASS", args.ref, result)


if __name__ == "__main__":
    main()
