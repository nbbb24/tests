#!/usr/bin/env python3
"""Copy four 1 MiB Host slices from NPU 0 to the BM DRAM pool on NPU 1."""

import argparse
import ctypes
import multiprocessing as mp
import os
import socket
import time

MIB = 1 << 20
GIB = 1 << 30
SOURCE_BYTES = 64 * MIB
BATCH_BYTES = 4 * MIB
HOST_DDR_NORMAL = 2 << 10


def check(operation, result):
    if result != 0:
        raise RuntimeError(f"{operation} returned {result}")


def run_rank(rank, source, pool_bytes, bm_url, offload_url, peer):
    import torch
    import torch_npu
    import memfabric_hybrid as mf
    from memfabric_hybrid import bm, offload

    device = 1 - rank
    torch_npu.npu.set_device(device)
    check("mf.initialize", mf.initialize())
    handle = arena = tensor = hal = None
    registered = joined = bm_initialized = False
    host = ctypes.c_void_p()
    source_address = 0

    try:
        config = bm.BmConfig()
        config.rank_id = rank
        config.start_store = rank == 0
        config.set_nic("tcp://127.0.0.1:0")
        check("bm.initialize", bm.initialize(bm_url, 2, device, config))
        bm_initialized = True
        handle = bm.create2(
            id=0,
            local_dram_size=pool_bytes if rank == 0 else 0,
            max_dram_size=pool_bytes,
            data_op_type=bm.BmDataOpType.DEVICE_URMA,
            enable_56bits_gva=True,
        )
        check("bm.join", handle.join())
        joined = True
        destination = handle.peer_rank_ptr(0, bm.BmMemType.HOST)
        if not destination:
            raise RuntimeError("BM rank 0 has no Host GVA")

        payload = b"".join(bytes([i + 11]) * MIB for i in range(4))
        if rank == 0:
            host_va = handle.gva_to_va(destination, bm.BmMemType.LOCAL_HOST)
            if not host_va:
                raise RuntimeError("BM could not resolve the receiver's local Host VA")
            ctypes.memset(host_va, 0, BATCH_BYTES)
            print(f"BM_DST gva={destination:#x} host_va={host_va:#x}", flush=True)
            peer.send(True)
            if not peer.poll(110):
                raise RuntimeError("sender did not return from BM PUT")
            result = peer.recv()
            actual = ctypes.string_at(host_va, BATCH_BYTES)
            matches = [actual[i:i + MIB] == payload[i:i + MIB] for i in range(0, BATCH_BYTES, MIB)]
            unchanged = actual == bytes(BATCH_BYTES)
            print(f"BM_DST_VERIFY matches={matches} unchanged={unchanged}", flush=True)
            peer.send(all(matches))
            if result == 0 and not all(matches):
                raise RuntimeError("BM PUT returned success but destination bytes differ")
            return

        if not peer.poll(40):
            raise RuntimeError("receiver did not initialize its BM buffer")
        peer.recv()
        if source == "offload":
            options = offload.OffloadConfig()
            options.scene = offload.Scene.SHARED
            options.device_id = device
            options.rank_id = 0
            options.world_size = 1
            options.reserve_size = options.alloc_size = GIB
            options.store_url = offload_url
            arena = offload.Offload()
            check("offload.initialize", arena.initialize(options))
            tensor = arena.empty([SOURCE_BYTES], dtype=torch.uint8, pin_memory=True)
            source_address = tensor.data_ptr()
            print(f"OFFLOAD_SRC hva={source_address:#x} dva={arena.get_dva(source_address):#x}", flush=True)
        else:
            hal = ctypes.CDLL("libascend_hal.so")
            hal.halMemAlloc.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_size_t, ctypes.c_uint64]
            hal.halMemAlloc.restype = ctypes.c_int
            hal.halMemFree.argtypes = [ctypes.c_void_p]
            hal.halMemFree.restype = ctypes.c_int
            check("halMemAlloc", hal.halMemAlloc(ctypes.byref(host), SOURCE_BYTES, HOST_DDR_NORMAL))
            source_address = host.value

        ctypes.memmove(source_address, payload, BATCH_BYTES)
        check("bm.register", handle.register(source_address, SOURCE_BYTES))
        registered = True
        src = [source_address + i * MIB for i in range(4)]
        dst = [destination + i * MIB for i in range(4)]
        print(f"BM_PUT_BEGIN source={source} src={[hex(a) for a in src]} dst_gva={[hex(a) for a in dst]}", flush=True)
        start = time.monotonic()
        result = handle.copy_data_batch(src, dst, [MIB] * 4, 4, bm.BmCopyType.H2G)
        print(f"BM_PUT_END rc={result} elapsed_s={time.monotonic() - start:.3f}", flush=True)
        peer.send(result)
        if not peer.poll(10):
            raise RuntimeError("receiver did not report destination bytes")
        matched = peer.recv()
        check("bm.copy_data_batch(H2G)", result)
        if not matched:
            raise RuntimeError("receiver reported a byte mismatch")
    finally:
        peer.close()
        if registered:
            handle.unregister(source_address)
        if joined:
            handle.leave()
        if handle is not None:
            handle.destroy()
        if bm_initialized:
            bm.uninitialize()
        del tensor
        if arena is not None:
            arena.uninitialize()
        if host.value:
            hal.halMemFree(host)
        mf.uninitialize()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("offload", "ddr"), default="offload")
    parser.add_argument("--pool-mib", type=int, default=64)
    args = parser.parse_args()
    if args.pool_mib < 4:
        parser.error("--pool-mib must be at least 4")
    os.environ.setdefault("ASCEND_GLOBAL_RESOURCE_CONFIG", '{"comm_resource_config.link_priority":"PEER2PEER"}')
    os.environ.setdefault("ASCEND_LOCAL_COMM_RES", '{"version":"1.3"}')

    with socket.socket() as bm_port, socket.socket() as offload_port:
        bm_port.bind(("127.0.0.1", 0))
        offload_port.bind(("127.0.0.1", 0))
        bm_url = f"tcp://127.0.0.1:{bm_port.getsockname()[1]}"
        offload_url = f"tcp://127.0.0.1:{offload_port.getsockname()[1]}"

    ctx = mp.get_context("spawn")
    links = ctx.Pipe()
    workers = [
        ctx.Process(target=run_rank, args=(rank, args.source, args.pool_mib * MIB, bm_url, offload_url, links[rank]))
        for rank in range(2)
    ]
    for worker in workers:
        worker.start()
    for link in links:
        link.close()
    for worker in workers:
        worker.join()
    raise SystemExit(0 if all(worker.exitcode == 0 for worker in workers) else 1)


if __name__ == "__main__":
    main()
