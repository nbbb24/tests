#!/usr/bin/env bash
# A2 910B3, HDK 26.3.0.b071, CANN 9.2.1. Run on the Linux host as root.
# Usage: bash a2_vmm_mr.sh 4 [--logs]
# IMAGE accepts a local image tag or ID. CANN_ENV is the set_env.sh inside it.
# Exit 0: both MRs registered; 2: VMM MR failed with passing controls;
# 3: setup, data check, control MR or cleanup failed; 4: card unavailable.
# No QP or RDMA traffic. The ordinary allocation is a control, never a staging buffer.
set -euo pipefail
usage() { echo "Usage: bash a2_vmm_mr.sh PHYSICAL_CARD [--logs]"; }
if [[ ${1:-} == --help ]]; then usage; exit 0; fi
if (( $# < 1 || $# > 2 )) || [[ ! $1 =~ ^[0-7]$ || (${2:-} != '' && $2 != --logs) ]]; then
    usage >&2
    exit 3
fi
card=$1
image=${IMAGE:-quay.io/ascend/vllm-ascend:v0.30.0}
envfile=${CANN_ENV:-/usr/local/Ascend/cann-9.2.1/set_env.sh}
[[ $EUID == 0 ]] || { echo "Run on the host as root" >&2; exit 3; }
for cmd in docker npu-smi fuser flock; do command -v "$cmd" >/dev/null || exit 3; done
docker image inspect "$image" --format 'Image {{.Id}}' || exit 3
dev=/dev/davinci$card
exec 9<"/sys/class/devdrv-class/davinci$card"
flock -n 9 || { echo "Card $card locked" >&2; exit 4; }
idle() {
    local state
    state=$(npu-smi info) || return 1
    grep -Eq "^\|[[:space:]]+$card[[:space:]]+910B[^ ]*[[:space:]]+\|[[:space:]]+OK" <<<"$state" &&
    grep -q "No running processes found in NPU $card " <<<"$state" &&
    ! fuser "$dev" >/dev/null 2>&1
}
idle || { echo "STOP: card $card busy, unhealthy or not A2" >&2; exit 4; }
date -Is
npu-smi info -t board -i "$card" | grep -E 'Software Version|Firmware Version|Compatibility'
start=$(date +%s)
rc=0
docker run --rm -i --network none --read-only --tmpfs /tmp --tmpfs /root \
    --device "$dev" --device /dev/davinci_manager --device /dev/devmm_svm --device /dev/hisi_hdc \
    -v /usr/local/Ascend/driver:/usr/local/Ascend/driver:ro \
    -e ASCEND_RT_VISIBLE_DEVICES=0 -e CARD="$card" -e CANN_ENV="$envfile" \
    --entrypoint bash "$image" -c '
        ulimit -c 0
        echo "CANN_ENV=$CANN_ENV"
        source "$CANN_ENV" && cat >/tmp/probe.py && exec timeout 150 python3 -Bu /tmp/probe.py
    ' <<'PY' || rc=$?
import ctypes as C
import mmap
import os
import subprocess
import sys
from contextlib import ExitStack

PHY = int(os.environ["CARD"])
ROLE = "Proxy" if len(sys.argv) > 1 else "Provider"
SIZE = 2 << 20
HOST_UVA = 1 << 10
PATTERN = bytes(range(256)) * 256
REPLY = PATTERN[::-1]
u32, u64, ptr, ref = C.c_uint32, C.c_uint64, C.c_void_p, C.byref


def struct(typename, **fields):
    return type(typename, (C.Structure,), {"_fields_": list(fields.items())})


Prop = struct("Prop", side=u32, device=u32, module=u32, page=u32, memory=u32, reserved=u64)
ShareAttr = struct("ShareAttr", enable=u32, reserved=u32 * 8)
Location = struct("Location", id=u32, side=u32)
Access = struct("Access", type=u32, location=Location, reserved=u32 * 2)
Ext = struct("Ext", text=C.c_char_p, size=u64)
Net = struct("Net", params=C.POINTER(Ext), count=u64)
Init = struct("Init", phy=u32, nic=u32, hdc=u32, async_=C.c_bool)
Query = struct("Query", phy=u32, nic=u32, all=C.c_bool)
IP = struct("IP", addr=u32 * 4)
Nic = struct("Nic", family=u32, scope=u32, ip=IP, mask=u32, name=C.c_char * 256)
Info = struct("Info", mode=u32, notify=u32, lite910=C.c_bool, disable=C.c_bool, lite=C.c_bool)
Dev = struct("Dev", phy=u32, family=u32, ip=IP)
MR = struct("MR", addr=ptr, size=u64, access=u32, lkey=u32, rkey=u32)


def log(*args):
    print(f"[{ROLE}]", *args, flush=True)


def bind(lib, name, *types):
    f = getattr(lib, name)
    f.argtypes = types
    f.restype = C.c_int
    return f


def check(f, *args):
    rc = f(*args)
    if rc:
        raise RuntimeError(f"{f.__name__} ret={rc}")


def register_pair(hal, logic, va):
    rt = C.CDLL("libruntime.so", mode=C.RTLD_GLOBAL)
    ra = C.CDLL("libra.so", mode=C.RTLD_GLOBAL)
    with open("/proc/self/maps") as maps:
        log("RA library", next((line.split()[-1] for line in maps if "/libra.so" in line), "unknown"))

    def api(old, new, *types):
        return bind(ra, old if hasattr(ra, old) else new, *types)

    with ExitStack() as stack:
        ext = Ext(b"--hdcType=18", len(b"--hdcType=18"))
        check(bind(rt, "rtOpenNetService", ptr), ref(Net(C.pointer(ext), 1)))
        stack.callback(check, bind(rt, "rtCloseNetService"))
        cfg = Init(PHY, 1, 18, False)
        check(api("ra_init", "RaInit", ptr), ref(cfg))
        stack.callback(check, api("ra_deinit", "RaDeinit", ptr), ref(cfg))
        query, n = Query(PHY, 1, True), u32()
        check(api("ra_get_ifnum", "RaGetIfnum", ptr, ptr), ref(query), ref(n))
        cards = (Nic * n.value)()
        check(api("ra_get_ifaddrs", "RaGetIfaddrs", ptr, ptr, ptr), ref(query), cards, ref(n))
        nic = next((i for i in cards if i.family == 2 and i.name == f"eth{PHY}".encode()), None)
        if nic is None:
            raise RuntimeError(f"No IPv4 eth{PHY} in HCCP")
        dev = ptr()
        check(api("ra_rdev_init_v2", "RaRdevInitV2", Info, Dev, ptr),
              Info(1, 1, False, False, True), Dev(PHY, 2, nic.ip), ref(dev))
        stack.callback(check, api("ra_rdev_deinit", "RaRdevDeinit", ptr, u32), dev, 1)
        reg = api("ra_register_mr", "RaRegisterMr", ptr, ptr, ptr)
        dereg = api("ra_deregister_mr", "RaDeregisterMr", ptr, ptr)

        def attempt(label, addr):
            mr, handle = MR(addr.value, SIZE, 7, 0, 0), ptr()
            rc = reg(dev, ref(mr), ref(handle))
            log(f"{label} RaRegisterMr addr={addr.value:#x} bytes={SIZE} ret={rc} MR={bool(handle)}")
            if not rc:
                if not handle:
                    raise RuntimeError("Empty MR on success")
                check(dereg, dev, handle)
            return rc

        normal = stack.enter_context(mmap.mmap(-1, SIZE, flags=mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS))
        hva, dva = ptr(C.addressof(C.c_char.from_buffer(normal))), ptr()
        C.memset(hva, 23, SIZE)
        check(bind(hal, "halHostRegister", ptr, u64, u32, u32, ptr), hva, SIZE, 3, logic, ref(dva))
        stack.callback(check, bind(hal, "halHostUnregisterEx", ptr, u32, u32), hva, logic, 3)
        if attempt("control-before", dva):
            raise RuntimeError("Ordinary MR failed before VMM")
        result = attempt("VMM-HOST-UVA", va)
        if attempt("control-after", dva):
            raise RuntimeError("Ordinary MR failed after VMM")
        return result


def run(stack):
    acl = C.CDLL("libascendcl.so", mode=C.RTLD_GLOBAL)
    hal = C.CDLL("libascend_hal.so", mode=C.RTLD_GLOBAL)
    check(bind(acl, "aclInit", ptr), None)
    stack.callback(check, bind(acl, "aclFinalize"))
    check(bind(acl, "aclrtSetDevice", C.c_int), 0)
    stack.callback(check, bind(acl, "aclrtResetDevice", C.c_int), 0)
    host, logic = u32(), u32()
    check(bind(hal, "halGetHostID", ptr), ref(host))
    check(bind(hal, "drvDeviceGetIndexByPhyId", u32, ptr), PHY, ref(logic))
    log(f"phy={PHY} logic={logic.value} host={host.value}")
    handle, share, va = ptr(), (C.c_ubyte * 128)(), ptr()
    if ROLE == "Provider":
        prop = Prop(0, 0, 0, 1, 1, 0)
        check(bind(hal, "halMemCreate", ptr, u64, ptr, u64), ref(handle), SIZE, ref(prop), 0)
    else:
        share[:] = sys.stdin.buffer.read(128)
        check(bind(hal, "halMemImportFromShareableHandleV2", u32, ptr, u32, ptr),
              0, share, host.value, ref(handle))
    stack.callback(check, bind(hal, "halMemRelease", ptr), handle)
    check(bind(hal, "halMemAddressReserve", ptr, u64, u64, ptr, u64), ref(va), 1 << 30, 0, None, HOST_UVA)
    stack.callback(check, bind(hal, "halMemAddressFree", ptr), va)
    check(bind(hal, "halMemMap", ptr, u64, u64, ptr, u64), va, SIZE, 0, handle, 0)
    stack.callback(check, bind(hal, "halMemUnmap", ptr), va)
    query = bind(hal, "halMemGetAccess", ptr, ptr, ptr)
    grant = bind(hal, "halMemSetAccess", ptr, u64, ptr, u64)
    device = Location(logic.value, 1)

    def permissions(loc):
        flags = u64()
        check(query, va, ref(loc), ref(flags))
        return flags.value

    log(f"mapped VA={va.value:#x} host={permissions(Location(0, 0)):#x} device={permissions(device):#x}")
    child = 0
    if ROLE == "Provider":
        C.memmove(va, PATTERN, len(PATTERN))
        check(bind(hal, "halMemExportToShareableHandleV2", ptr, u32, u64, ptr), handle, 0, 0, share)
        server, sid = u32(), u64()
        check(bind(hal, "halMemTransShareableHandle", u32, ptr, ptr, ptr), 0, share, ref(server), ref(sid))
        check(bind(hal, "halMemShareHandleSetAttribute", u64, u32, ShareAttr), sid, 0, ShareAttr(1))
        log("export OK, sending handle to child by pipe")
        child = subprocess.run([sys.executable, "-Bu", __file__, "proxy"], input=bytes(share), timeout=80).returncode
        if child not in (0, 2):
            raise RuntimeError(f"Proxy exit {child}")
        if C.string_at(va, len(REPLY)) != REPLY:
            raise RuntimeError("Provider readback mismatch")
        log("verified Proxy write, 65536 bytes")
    elif C.string_at(va, len(PATTERN)) != PATTERN:
        raise RuntimeError("Proxy CPU read mismatch")
    else:
        log("CPU import verified before explicit device grant")

    check(grant, va, SIZE, ref(Access(3, device)), 1)
    flags = permissions(device)
    log(f"halMemSetAccess OK, device={flags:#x}")
    if flags != 3:
        raise RuntimeError("Expected device read/write access")
    if ROLE == "Proxy":
        hbm, size = ptr(), len(PATTERN)
        check(bind(acl, "aclrtMalloc", ptr, u64, u32), ref(hbm), size, 0)
        stack.callback(check, bind(acl, "aclrtFree", ptr), hbm)
        copy = bind(acl, "aclrtMemcpy", ptr, u64, ptr, u64, u32)
        buf = C.create_string_buffer(size)
        check(copy, hbm, size, va, size, 1)
        check(copy, buf, size, hbm, size, 2)
        if buf.raw != PATTERN:
            raise RuntimeError("H2D mismatch")
        buf.raw = REPLY
        check(copy, hbm, size, buf, size, 1)
        check(copy, va, size, hbm, size, 2)
        if C.string_at(va, size) != REPLY:
            raise RuntimeError("D2H mismatch")
        log("ACL H2D and D2H verified, 65536 bytes each")
    mr = register_pair(hal, logic.value, va)
    return 2 if mr or child else 0


try:
    with ExitStack() as resources:
        result = run(resources)
    log("cleanup OK, exit", result)
    sys.exit(result)
except Exception as exc:
    log("ERROR", repr(exc))
    sys.exit(3)
PY

echo "Probe exit $rc (0=registered, 2=VMM MR failure with controls OK, other=setup/check failed)"
if [[ ${2:-} == --logs ]] && (( rc == 2 )); then
    idle || { echo "Card no longer idle, skipping log export"; exit "$rc"; }
    python3 -B - "$card" "$start" <<'LOG' || echo "Device logs unavailable" >&2
import datetime, gzip, pathlib, re, subprocess, sys, tempfile
card, start = sys.argv[1:]
stamp = datetime.datetime.fromtimestamp(int(start) - 2).strftime("%Y-%m-%d-%H:%M:%S")
with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="mf-mr-") as tmp:
    subprocess.run(["/usr/local/Ascend/driver/tools/msnpureport", "report", "--type", "1", "-d", card, "--print", "1"],
                   cwd=tmp, stdout=subprocess.DEVNULL, check=True, timeout=70)
    hits = set()
    for p in pathlib.Path(tmp).rglob("*"):
        if not p.is_file() or p.stat().st_size > 100000000:
            continue
        with (gzip.open if p.suffix == ".gz" else open)(p, "rt", errors="ignore") as f:
            for line in f:
                t = re.search(r"\d{4}-\d\d-\d\d-\d\d:\d\d:\d\d", line)
                if t and t[0] >= stamp and re.search(
                    r"Can not find vma|svm_peer_mem_acquire|failed to get umem|rs_drv_exp_mr_reg|devmm_check_addr_valid", line
                ):
                    hits.add(line[t.start():].strip()[:350])
    print("\n".join(sorted(hits)[:20]) or "No matching device logs in this time window")
LOG
fi
exit "$rc"
