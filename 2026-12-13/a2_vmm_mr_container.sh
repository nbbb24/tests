#!/usr/bin/env bash
# A2 容器内运行。先在宿主机确认物理卡空闲。

usage() {
    echo "Usage: bash a2_vmm_mr_container.sh PHYSICAL_CARD [--mode setaccess|hostregister] [--plog] [--logs]"
    echo "Default: setaccess. Experimental hostregister uses a VMM VA unsupported by the HDK."
}

if [[ ${1:-} == --help ]]; then usage; exit 0; fi
if [[ ! ${1:-} =~ ^[0-9]+$ ]]; then usage >&2; exit 3; fi
card=$1
shift
plog=0
logs=0

mode=setaccess
while (( $# )); do
    case $1 in
        --mode)
            case ${2:-} in
                setaccess|hostregister) mode=$2; shift ;;
                *) usage >&2; exit 3 ;;
            esac ;;
        --plog) plog=1 ;;
        --logs) logs=1 ;;
        *) usage >&2; exit 3 ;;
    esac
    shift
done

if [[ -n ${CANN_ENV:-} ]]; then
    source "$CANN_ENV" || exit 3
elif [[ -z ${ASCEND_HOME_PATH:-} && -f /usr/local/Ascend/ascend-toolkit/set_env.sh ]]; then
    source /usr/local/Ascend/ascend-toolkit/set_env.sh || exit 3
fi

set -euo pipefail
ulimit -c 0
for cmd in python3 npu-smi timeout; do
    command -v "$cmd" >/dev/null || { echo "Missing $cmd in the container" >&2; exit 3; }
done

# 容器内再次检查卡型、健康状态和占用。
idle() {
    local state
    state=$(npu-smi info) || return 1
    grep -Eq "^\|[[:space:]]+$card[[:space:]]+910B[^ ]*[[:space:]]+\|[[:space:]]+OK" <<<"$state" &&
    grep -q "No running processes found in NPU $card " <<<"$state"
}

idle || { echo "STOP: NPU $card busy, unhealthy or not visible as an idle A2" >&2; exit 4; }
export MR_MODE="$mode"
echo "=== A2 VMM MR | physical NPU $card | mode=$mode ==="

if (( plog )); then
    echo "[plog] CANN error messages enabled on console"
    export ASCEND_SLOG_PRINT_TO_STDOUT=1 ASCEND_GLOBAL_LOG_LEVEL=3
fi

export CARD="$card"
# 按设备时区记录起点，供 --logs 筛选本次错误。
start=$(TZ="${DEVICE_TZ:-CST-8}" date +%Y-%m-%d-%H:%M:%S)
work=$(mktemp -d "${TMPDIR:-/tmp}/a2-vmm.XXXXXXXX")
trap 'rm -f -- "$work/probe.py"; rmdir -- "$work"' EXIT

cat >"$work/probe.py" <<'PY'
import ctypes as C
import mmap
import os
import subprocess
import sys
from contextlib import ExitStack

PHY = int(os.environ["CARD"])
ROLE = "Proxy" if len(sys.argv) > 1 else "Provider"

# 注册长度固定为 2 MiB，共享池按 Host 大页扩展。
SIZE = 2 << 20
with open("/proc/meminfo") as mem:
    POOL_SIZE = max(SIZE, next(int(line.split()[1]) * 1024 for line in mem if line.startswith("Hugepagesize:")))

# MEM_RSV_TYPE_HOST_UVA = 0x400，选择 Host UVA 地址空间。
HOST_UVA = 1 << 10
PATTERN = bytes(range(256)) * 256
REPLY = PATTERN[::-1]

u32, u64, ptr, ref = C.c_uint32, C.c_uint64, C.c_void_p, C.byref


def struct(typename, **fields):
    return type(typename, (C.Structure,), {"_fields_": list(fields.items())})


# HAL 内存属性和访问权限。
Prop = struct("Prop", side=u32, device=u32, module=u32, page=u32, memory=u32, reserved=u64)
ShareAttr = struct("ShareAttr", enable=u32, reserved=u32 * 8)
Location = struct("Location", id=u32, side=u32)
Access = struct("Access", type=u32, location=Location, reserved=u32 * 2)

# HCCP 网络配置和 MR 描述，字段顺序需与 C 结构一致。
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


MODE = os.environ["MR_MODE"]


def stage(label):
    print(f"\n=== {ROLE} | {label} ===", flush=True)


def register_pair(hal, logic, va):
    rt = C.CDLL("libruntime.so", mode=C.RTLD_GLOBAL)
    ra = C.CDLL("libra.so", mode=C.RTLD_GLOBAL)
    with open("/proc/self/maps") as maps:
        log("RA library", next((line.split()[-1] for line in maps if "/libra.so" in line), "unknown"))

    def api(old, new, *types):
        # 兼容两种版本的 RA 符号名。
        return bind(ra, old if hasattr(ra, old) else new, *types)

    with ExitStack() as stack:
        # 网络服务和 RaInit 共用 HDC 类型 18，退出时按登记的逆序清理。
        ext = Ext(b"--hdcType=18", len(b"--hdcType=18"))
        check(bind(rt, "rtOpenNetService", ptr), ref(Net(C.pointer(ext), 1)))
        stack.callback(check, bind(rt, "rtCloseNetService"))

        cfg = Init(PHY, 1, 18, False)
        check(api("ra_init", "RaInit", ptr), ref(cfg))
        stack.callback(check, api("ra_deinit", "RaDeinit", ptr), ref(cfg))

        # 先查网口数量，再按物理卡号选取 IPv4 地址。
        query, n = Query(PHY, 1, True), u32()
        check(api("ra_get_ifnum", "RaGetIfnum", ptr, ptr), ref(query), ref(n))
        cards = (Nic * n.value)()
        check(api("ra_get_ifaddrs", "RaGetIfaddrs", ptr, ptr, ptr), ref(query), cards, ref(n))
        nic = next((i for i in cards if i.family == 2 and i.name == f"eth{PHY}".encode()), None)
        if nic is None:
            raise RuntimeError(f"No IPv4 eth{PHY} in HCCP")

        # 两组测试共用同一个 RDMA 设备句柄。
        dev = ptr()
        check(api("ra_rdev_init_v2", "RaRdevInitV2", Info, Dev, ptr),
              Info(1, 1, False, False, True), Dev(PHY, 2, nic.ip), ref(dev))
        stack.callback(check, api("ra_rdev_deinit", "RaRdevDeinit", ptr, u32), dev, 1)

        reg = api("ra_register_mr", "RaRegisterMr", ptr, ptr, ptr)
        dereg = api("ra_deregister_mr", "RaDeregisterMr", ptr, ptr)

        def attempt(label, addr):
            # 只验证 MR 注册，成功后立即注销。
            mr, handle = MR(addr.value, SIZE, 7, 0, 0), ptr()
            rc = reg(dev, ref(mr), ref(handle))
            log(f"{label} RaRegisterMr addr={addr.value:#x} bytes={SIZE} ret={rc} MR={bool(handle)}")
            if not rc:
                if not handle:
                    raise RuntimeError("Empty MR on success")
                check(dereg, dev, handle)
            return rc

        stage("Ordinary host memory | before")
        normal = stack.enter_context(mmap.mmap(-1, SIZE, flags=mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS))
        hva, dva = ptr(C.addressof(C.c_char.from_buffer(normal))), ptr()
        C.memset(hva, 23, SIZE)

        # 普通页用 flag=3 获取 DVA，注销时仍传原始 HVA。
        check(bind(hal, "halHostRegister", ptr, u64, u32, u32, ptr), hva, SIZE, 3, logic, ref(dva))
        stack.callback(check, bind(hal, "halHostUnregisterEx", ptr, u32, u32), hva, logic, 3)

        if attempt("control-before", dva):
            raise RuntimeError("Ordinary MR failed before VMM")

        if MODE == "hostregister":
            stage("VMM | halHostRegister -> DVA")
            # HDK 文档明确不支持 VMM 地址，仅在成功取得 DVA 后尝试注册。
            mapped = ptr()
            rc = bind(hal, "halHostRegister", ptr, u64, u32, u32, ptr)(va, SIZE, 3, logic, ref(mapped))
            log(f"halHostRegister VA={va.value:#x} bytes={SIZE} flag=3 ret={rc} DVA={mapped.value or 0:#x}")
            if rc == 0:
                stack.callback(check, bind(hal, "halHostUnregisterEx", ptr, u32, u32), va, logic, 3)

            if rc or not mapped.value:
                log("VMM RaRegisterMr SKIPPED: halHostRegister returned no valid DVA")
                result = 5
            else:
                stage("VMM | RaRegisterMr on DVA")
                result = 2 if attempt("VMM-DVA", mapped) else 0
        else:
            stage("VMM | RaRegisterMr on Host UVA")
            # 设备授权不返回新地址，直接用原始 Host UVA。
            result = 2 if attempt("VMM-HOST-UVA", va) else 0

        stage("Ordinary host memory | after")
        # 复测同一普通页，确认 RDMA 服务仍可用。
        if attempt("control-after", dva):
            raise RuntimeError("Ordinary MR failed after VMM")
        return result


def run(stack):
    stage("Create and export VMM" if ROLE == "Provider" else "Import VMM and verify CPU access")
    acl = C.CDLL("libascendcl.so", mode=C.RTLD_GLOBAL)
    hal = C.CDLL("libascend_hal.so", mode=C.RTLD_GLOBAL)
    check(bind(acl, "aclInit", ptr), None)
    stack.callback(check, bind(acl, "aclFinalize"))

    # HCCP 用物理卡号，HAL 用逻辑卡号，ACL 按可见设备顺序编号。
    host, logic = u32(), u32()
    check(bind(hal, "halGetHostID", ptr), ref(host))
    check(bind(hal, "drvDeviceGetIndexByPhyId", u32, ptr), PHY, ref(logic))

    visible = os.getenv("ASCEND_RT_VISIBLE_DEVICES", "")
    index = [int(i) for i in visible.split(",")].index(logic.value) if visible else logic.value
    log(f"phy={PHY} logic={logic.value} acl={index} host={host.value} pool={POOL_SIZE} bytes")
    check(bind(acl, "aclrtSetDevice", C.c_int), index)
    stack.callback(check, bind(acl, "aclrtResetDevice", C.c_int), index)

    handle, share, va = ptr(), (C.c_ubyte * 128)(), ptr()
    if ROLE == "Provider":
        # Provider 创建 Host DDR 大页，取得物理内存句柄。
        prop = Prop(0, 0, 0, 1, 1, 0)
        check(bind(hal, "halMemCreate", ptr, u64, ptr, u64), ref(handle), POOL_SIZE, ref(prop), 0)
    else:
        # Proxy 从管道读取共享句柄，按 Host ID 导入。
        share[:] = sys.stdin.buffer.read(128)
        check(bind(hal, "halMemImportFromShareableHandleV2", u32, ptr, u32, ptr),
              0, share, host.value, ref(handle))
    stack.callback(check, bind(hal, "halMemRelease", ptr), handle)

    # 在本进程预留 1 GiB Host UVA，地址由驱动选择。
    check(bind(hal, "halMemAddressReserve", ptr, u64, u64, ptr, u64), ref(va), 1 << 30, 0, None, HOST_UVA)
    stack.callback(check, bind(hal, "halMemAddressFree", ptr), va)

    # 从偏移 0 映射实际池大小，退出时先解除映射再释放地址和句柄。
    check(bind(hal, "halMemMap", ptr, u64, u64, ptr, u64), va, POOL_SIZE, 0, handle, 0)
    stack.callback(check, bind(hal, "halMemUnmap", ptr), va)

    query = bind(hal, "halMemGetAccess", ptr, ptr, ptr)
    device = Location(logic.value, 1)

    def permissions(loc):
        flags = u64()
        # 查询指定位置的权限，0x3 表示可读写。
        check(query, va, ref(loc), ref(flags))
        return flags.value

    log(f"mapped VA={va.value:#x} host={permissions(Location(0, 0)):#x} device={permissions(device):#x}")

    child = 0
    if ROLE == "Provider":
        # 先写校验数据，再导出共享句柄。
        C.memmove(va, PATTERN, len(PATTERN))
        check(bind(hal, "halMemExportToShareableHandleV2", ptr, u32, u64, ptr), handle, 0, 0, share)

        # 从句柄解析共享 ID，仅在受控测试中关闭白名单检查。
        server, sid = u32(), u64()
        check(bind(hal, "halMemTransShareableHandle", u32, ptr, ptr, ptr), 0, share, ref(server), ref(sid))
        check(bind(hal, "halMemShareHandleSetAttribute", u64, u32, ShareAttr), sid, 0, ShareAttr(1))

        log("export OK, sending handle to child by pipe")
        # 管道只传句柄。即使 Proxy 注册失败，Provider 仍独立测试。
        child = subprocess.run([sys.executable, "-Bu", __file__, "proxy"], input=bytes(share), timeout=80).returncode
        if child not in (0, 2, 5):
            raise RuntimeError(f"Proxy exit {child}")

        stage("Verify Proxy write")
        if C.string_at(va, len(REPLY)) != REPLY:
            raise RuntimeError("Provider readback mismatch")
        log("verified Proxy write, 65536 bytes")
    elif C.string_at(va, len(PATTERN)) != PATTERN:
        raise RuntimeError("Proxy CPU read mismatch")
    else:
        log("CPU import verified before explicit device grant")

    if MODE == "hostregister":
        # 跳过设备授权，Proxy 用 CPU 回写数据供 Provider 校验。
        if ROLE == "Proxy":
            C.memmove(va, REPLY, len(REPLY))
        log("Skipping halMemSetAccess and ACL copies in hostregister mode")
        return max(child, register_pair(hal, logic.value, va))

    stage("VMM | halMemSetAccess")
    # 对整池授予设备读写权限，再回读确认。
    grant = bind(hal, "halMemSetAccess", ptr, u64, ptr, u64)
    check(grant, va, POOL_SIZE, ref(Access(3, device)), 1)
    flags = permissions(device)
    log(f"halMemSetAccess OK, device={flags:#x}")
    if flags != 3:
        raise RuntimeError("Expected device read/write access")

    if ROLE == "Proxy":
        stage("ACL | H2D and D2H")
        hbm, size = ptr(), len(PATTERN)
        check(bind(acl, "aclrtMalloc", ptr, u64, u32), ref(hbm), size, 0)
        stack.callback(check, bind(acl, "aclrtFree", ptr), hbm)

        copy = bind(acl, "aclrtMemcpy", ptr, u64, ptr, u64, u32)
        buf = C.create_string_buffer(size)

        # 从共享池拷到 HBM，再读回独立缓冲区校验。
        check(copy, hbm, size, va, size, 1)
        check(copy, buf, size, hbm, size, 2)
        if buf.raw != PATTERN:
            raise RuntimeError("H2D mismatch")

        # 换一组数据经 HBM 写回共享池，避免误读旧值。
        buf.raw = REPLY
        check(copy, hbm, size, buf, size, 1)
        check(copy, va, size, hbm, size, 2)
        if C.string_at(va, size) != REPLY:
            raise RuntimeError("D2H mismatch")
        log("ACL H2D and D2H verified, 65536 bytes each")

    return max(child, register_pair(hal, logic.value, va))


try:
    with ExitStack() as resources:
        result = run(resources)
    log("cleanup OK, exit", result)
    sys.exit(result)
except Exception as exc:
    log("ERROR", repr(exc))
    sys.exit(3)
PY

rc=0
# 过滤进程日志时保留测试进程的退出码。
if (( plog )); then
    timeout 150 python3 -Bu "$work/probe.py" 2>&1 | grep -Ev '^\[(INFO|DEBUG|EVENT)\]' || rc=${PIPESTATUS[0]}
else
    timeout 150 python3 -Bu "$work/probe.py" || rc=$?
fi

case $rc in
    0) echo "All registrations passed" ;;
    2) echo "VMM RaRegisterMr failed. Ordinary controls passed." ;;
    5) echo "VMM halHostRegister failed to return a valid DVA. See each process above." ;;
    *) echo "Setup, verification or cleanup failed" ;;
esac

# 注册失败后按需取设备日志，未进入 MR 阶段时可能没有记录。
if (( logs && (rc == 2 || rc == 5) )); then
    echo "=== Device logs | msnpureport | NPU $card ==="
    idle || { echo "Card no longer idle, skipping log export"; exit "$rc"; }
    python3 -B - "$card" "$start" <<'LOG' || echo "Device logs unavailable" >&2
import gzip, pathlib, re, subprocess, sys, tempfile

card, start = sys.argv[1:]
with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="mf-mr-") as tmp:
    result = subprocess.run(["/usr/local/Ascend/driver/tools/msnpureport", "report", "--docker", "--type", "1", "-d", card, "--print", "1"],
                   cwd=tmp, stdout=subprocess.PIPE, timeout=70)
    if result.returncode:
        print(result.stdout.decode(errors="replace")[-500:])
        sys.exit(1)

    hits = set()
    for p in pathlib.Path(tmp).rglob("*"):
        if not p.is_file() or p.stat().st_size > 100000000:
            continue
        with (gzip.open if p.suffix == ".gz" else open)(p, "rt", errors="ignore") as f:
            for line in f:
                t = re.search(r"\d{4}-\d\d-\d\d-\d\d:\d\d:\d\d", line)
                if t and t[0] >= start and re.search(
                    r"Can not find vma|svm_peer_mem_acquire|failed to get umem|rs_drv_exp_mr_reg|devmm_check_addr_valid|host_register", line
                ):
                    hits.add(line[t.start():].strip()[:350])
    print("\n".join(sorted(hits)[:20]) or "No matching device logs in this time window")
LOG
fi
exit "$rc"
