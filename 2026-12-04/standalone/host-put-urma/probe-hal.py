import argparse
import ctypes
import json
import statistics
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import importlib.metadata
import importlib.util
import os

print("PROBE_ENV " + json.dumps({
    "TEST_MF_TRANSPORT_FULL_MESH": os.getenv("TEST_MF_TRANSPORT_FULL_MESH"),
    "ASCEND_GLOBAL_RESOURCE_CONFIG": os.getenv("ASCEND_GLOBAL_RESOURCE_CONFIG"),
    "memcache": importlib.metadata.version("memcache-hybrid"),
    "memfabric": importlib.metadata.version("memfabric-hybrid"),
    "vllm_ascend": importlib.util.find_spec("vllm_ascend").origin,
}), flush=True)

import torch
import torch_npu
from vllm_ascend.distributed.kv_transfer.kv_pool.ascend_store.backend.memcache_backend import MemcacheBackend
from vllm_ascend.distributed.kv_transfer.kv_pool.ascend_store.buffer import BufferDescriptor, MemoryLocation
from vllm_ascend.hisparse.host_pool import allocate_mapped_host

MIB = 1024**2


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=["pool", "client"])
    parser.add_argument("--ready", required=True, type=Path)
    parser.add_argument("--mib", type=int, default=64)
    args = parser.parse_args()
    device_index = 1 if args.role == "pool" else 0
    torch.npu.set_device(device_index)
    with torch.inference_mode():
        backend = MemcacheBackend(SimpleNamespace(), device_id=device_index)
        print(f"STORE_READY {args.role}", flush=True)
        if args.role == "pool":
            args.ready.touch()
            while args.ready.exists():
                time.sleep(0.2)
            backend.close()
            return
        hal = ctypes.CDLL("/usr/local/Ascend/driver/lib64/driver/libascend_hal.so")
        hal.halMemAlloc.argtypes = (ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint64, ctypes.c_uint64)
        hal.halMemAlloc.restype = ctypes.c_int
        hal.halMemFree.argtypes = (ctypes.c_void_p,)
        hal.halMemFree.restype = ctypes.c_int
        host_ptr = ctypes.c_void_p()
        size = args.mib * MIB
        mem_host_normal_ddr = 2 << 10
        allocation_rc = hal.halMemAlloc(ctypes.byref(host_ptr), size, mem_host_normal_ddr)
        if allocation_rc or not host_ptr:
            raise RuntimeError(f"halMemAlloc HOST failed: {allocation_rc}")
        host_owner = (ctypes.c_uint8 * size).from_address(host_ptr.value)
        host = torch.frombuffer(host_owner, dtype=torch.uint8)
        print(f"HAL_HOST hva={host.data_ptr():#x} size={size}", flush=True)
        device_raw = torch.empty(args.mib * MIB + 2 * MIB - 1, dtype=torch.uint8, device="npu")
        offset = (-device_raw.data_ptr()) % (2 * MIB)
        device = device_raw[offset:offset + args.mib * MIB]
        buffers = [
            (MemoryLocation.HOST, host),
            (MemoryLocation.DEVICE, device),
        ]
        try:
            backend.register_buffer(
                [BufferDescriptor(address=t.data_ptr(), size_bytes=t.numel(), memory_location=loc) for loc, t in buffers]
            )
            for loc, tensor in buffers:
                for amount in sorted({min(args.mib, 4), args.mib}):
                    samples = []
                    count = min(8, amount)
                    extent = amount * MIB
                    row = extent // count
                    ptrs = [[tensor.data_ptr() + i * row] for i in range(count)]
                    sizes = [[row] for _ in range(count)]
                    for trial in range(6):
                        for i in range(count):
                            tensor[i * row:(i + 1) * row].fill_(i + 10 + trial)
                        torch.npu.synchronize()
                        keys = [f"transport-{uuid4().hex}-{i}" for i in range(count)]
                        start = time.perf_counter()
                        put = backend.put(keys, ptrs, sizes, memory_location=loc)
                        put_s = time.perf_counter() - start
                        if put != [True] * count:
                            raise RuntimeError(f"{loc.name} PUT result={put!r}")
                        tensor[:extent].zero_()
                        torch.npu.synchronize()
                        start = time.perf_counter()
                        get = backend.get(keys, ptrs, sizes, memory_location=loc)
                        get_s = time.perf_counter() - start
                        if get != [0] * count:
                            raise RuntimeError(f"{loc.name} GET result={get!r}")
                        observed = tensor[:extent].cpu().numpy().tobytes()
                        expected = b"".join(bytes([i + 10 + trial]) * row for i in range(count))
                        if observed != expected:
                            raise RuntimeError(f"{loc.name} byte mismatch trial={trial}")
                        samples.append([put_s * 1000, get_s * 1000])
                    put_ms, get_ms = [statistics.median(values) for values in zip(*samples[1:])]
                    print(json.dumps(dict(memory=loc.name, amount_mib=amount, checked_samples=len(samples),
                                          put_ms=put_ms, get_ms=get_ms, put_mib_s=amount * 1000 / put_ms,
                                          get_mib_s=amount * 1000 / get_ms, samples_ms=samples)), flush=True)
        finally:
            backend.close()
            print(f"HAL_HOST_FREE ret={hal.halMemFree(host_ptr)}", flush=True)


if __name__ == "__main__":
    try:
        run()
    finally:
        with open("/proc/self/maps") as proc_maps:
            objects = sorted({line.split()[-1] for line in proc_maps
                              if ".so" in line and
                              any(name in line for name in ("libhcomm", "memfabric_hybrid/lib/",
                                                           "memcache_hybrid/lib/"))})
        print("LOADED_LIBRARIES " + json.dumps(objects), flush=True)
