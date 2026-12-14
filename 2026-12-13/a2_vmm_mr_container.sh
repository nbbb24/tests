#!/usr/bin/env bash
# Run inside an A2 container with CANN, driver, HCCP and npu-smi.
# 建议先看 run() 如何共享内存，再看 register_pair() 如何对照注册。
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
# 两种模式只改变 VMM 的注册路径。普通内存始终通过 halHostRegister 获取设备地址。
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
# 优先复用容器的 CANN 环境。指定 CANN_ENV 可以切换到另一套安装目录。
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
# 容器可能看不到其他容器的任务。运行前还需在宿主机确认物理卡空闲。
idle() {
    local state
    # 查询容器可见的 NPU 状态，物理卡号来自第一个命令行参数。
    state=$(npu-smi info) || return 1
    # 只有型号为 910B、健康状态为 OK 且明确显示空闲时才继续。
    grep -Eq "^\|[[:space:]]+$card[[:space:]]+910B[^ ]*[[:space:]]+\|[[:space:]]+OK" <<<"$state" &&
    grep -q "No running processes found in NPU $card " <<<"$state"
}
idle || { echo "STOP: NPU $card busy, unhealthy or not visible as an idle A2" >&2; exit 4; }
export MR_MODE="$mode"
echo "=== A2 VMM MR | physical NPU $card | mode=$mode ==="
# --plog 把当前进程的 CANN 日志发到终端，便于对照 HCCP 内部错误和接口返回值。
if (( plog )); then
    echo "[plog] CANN error messages enabled on console"
    export ASCEND_SLOG_PRINT_TO_STDOUT=1 ASCEND_GLOBAL_LOG_LEVEL=3
fi
export CARD="$card"
# 设备日志使用设备侧时间。DEVICE_TZ 应与设备一致，默认按北京时间筛选。
start=$(TZ="${DEVICE_TZ:-CST-8}" date +%Y-%m-%d-%H:%M:%S)
work=$(mktemp -d "${TMPDIR:-/tmp}/a2-vmm.XXXXXXXX")
trap 'rm -f -- "$work/probe.py"; rmdir -- "$work"' EXIT
# 同一份 Python 程序先作为 Provider 运行，再由 Provider 启动子进程作为 Proxy。
cat >"$work/probe.py" <<'PY'
import ctypes as C
import mmap
import os
import subprocess
import sys
from contextlib import ExitStack

PHY = int(os.environ["CARD"])
ROLE = "Proxy" if len(sys.argv) > 1 else "Provider"
# 每次 MR 注册固定为 2 MiB。共享池按主机大页大小扩展，避免导入后映射长度不足。
SIZE = 2 << 20
with open("/proc/meminfo") as mem:
    POOL_SIZE = max(SIZE, next(int(line.split()[1]) * 1024 for line in mem if line.startswith("Hugepagesize:")))
# MEM_RSV_TYPE_HOST_UVA 选择 Host UVA 地址空间。具体地址由驱动分配。
HOST_UVA = 1 << 10
PATTERN = bytes(range(256)) * 256
REPLY = PATTERN[::-1]
u32, u64, ptr, ref = C.c_uint32, C.c_uint64, C.c_void_p, C.byref


def struct(typename, **fields):
    return type(typename, (C.Structure,), {"_fields_": list(fields.items())})


# ctypes 字段顺序和宽度须与 HAL、HCCP 的 C 结构体一致。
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
    # 按 C 函数名从动态库取符号，并声明参数类型，避免指针被截断。
    f = getattr(lib, name)
    f.argtypes = types
    f.restype = C.c_int
    # 此处只绑定接口，真正的调用发生在 check() 或后面的直接调用处。
    return f


def check(f, *args):
    # 按原顺序传递 C 参数，输出参数通过 ref() 指向调用方变量。
    rc = f(*args)
    # 非零返回码会中止当前流程并打印接口名。需要观察失败后行为的接口单独处理。
    if rc:
        raise RuntimeError(f"{f.__name__} ret={rc}")


MODE = os.environ["MR_MODE"]


def stage(label):
    print(f"\n=== {ROLE} | {label} ===", flush=True)


def register_pair(hal, logic, va):
    # 记录本次实际加载的 libra.so，避免把不同 CANN 版本的结果混在一起。
    # 加载 Runtime，供 rtOpenNetService 和 rtCloseNetService 使用。
    rt = C.CDLL("libruntime.so", mode=C.RTLD_GLOBAL)
    # Runtime 加载后，再加载提供 RaRegisterMr 的 HCCP 客户端库。
    ra = C.CDLL("libra.so", mode=C.RTLD_GLOBAL)
    # 从当前进程映射表读取实际库路径，便于确认加载的 CANN 版本。
    with open("/proc/self/maps") as maps:
        log("RA library", next((line.split()[-1] for line in maps if "/libra.so" in line), "unknown"))

    def api(old, new, *types):
        # 兼容不同版本导出的旧符号和新符号。
        return bind(ra, old if hasattr(ra, old) else new, *types)
        # 返回绑定好的函数，实际运行时使用的动态库路径见 RA library。

    with ExitStack() as stack:
        # 通过 HDC 启动网络服务，初始化 HCCP。ExitStack 按相反顺序释放各项资源。
        ext = Ext(b"--hdcType=18", len(b"--hdcType=18"))
        # 用 HDC 类型 18 启动网络服务，后面的 RaInit 使用同一个类型。
        check(bind(rt, "rtOpenNetService", ptr), ref(Net(C.pointer(ext), 1)))
        # 服务启动成功后登记 rtCloseNetService，等 RaDeinit 完成才关闭。
        # 这里只登记退出回调，不会立即关闭服务。
        stack.callback(check, bind(rt, "rtCloseNetService"))
        # 执行回调时 check 会检查关闭结果，清理报错不能当作注册成功。
        cfg = Init(PHY, 1, 18, False)
        # RaInit 用物理卡号和 HDC 配置初始化当前进程的通信资源。
        check(api("ra_init", "RaInit", ptr), ref(cfg))
        # 初始化完成后才可以查询这张卡上的网口。
        # RaDeinit 需要与 RaInit 配对，沿用同一份 cfg。
        stack.callback(check, api("ra_deinit", "RaDeinit", ptr), ref(cfg))
        # 清理时先释放 RDMA 设备，再反初始化 HCCP，最后关闭网络服务。
        # 按物理卡号选择对应的 IPv4 网口。对照组和 VMM 共用下方创建的 RDMA 设备句柄。
        query, n = Query(PHY, 1, True), u32()
        # RaGetIfnum 先查询匹配 query 的网口数量。
        check(api("ra_get_ifnum", "RaGetIfnum", ptr, ptr), ref(query), ref(n))
        # n 是输出参数，用它分配足够的 Nic 结构体。
        cards = (Nic * n.value)()
        # RaGetIfaddrs 把网口信息写入 cards，传入的 n 表示数组容量。
        check(api("ra_get_ifaddrs", "RaGetIfaddrs", ptr, ptr, ptr), ref(query), cards, ref(n))
        # 从返回列表选 IPv4 网口 eth<物理卡号>。找不到时还没开始 MR 注册。
        nic = next((i for i in cards if i.family == 2 and i.name == f"eth{PHY}".encode()), None)
        if nic is None:
            raise RuntimeError(f"No IPv4 eth{PHY} in HCCP")
        dev = ptr()
        # RaRdevInitV2 用物理卡号和选中的 IPv4 地址打开 RDMA 设备。
        check(api("ra_rdev_init_v2", "RaRdevInitV2", Info, Dev, ptr),
              Info(1, 1, False, False, True), Dev(PHY, 2, nic.ip), ref(dev))
        # dev 是输出的设备句柄，后面两组内存注册都用它。
        # RaRdevDeinit 延迟到内存注销之后执行。
        stack.callback(check, api("ra_rdev_deinit", "RaRdevDeinit", ptr, u32), dev, 1)
        # 设备句柄释放后不能再用于注册或注销 MR。
        reg = api("ra_register_mr", "RaRegisterMr", ptr, ptr, ptr)
        dereg = api("ra_deregister_mr", "RaDeregisterMr", ptr, ptr)

        # 两组使用相同的长度和权限。成功后立即注销 MR，本实验不建 QP、不传输 RDMA 数据。
        def attempt(label, addr):
            mr, handle = MR(addr.value, SIZE, 7, 0, 0), ptr()
            # RaRegisterMr 接收设备句柄和内存描述。addr 由模式决定，SIZE 固定为 2 MiB。
            rc = reg(dev, ref(mr), ref(handle))
            # 同时检查返回码和 MR 句柄。ret 非零时保留原始值，让普通内存对照继续执行。
            log(f"{label} RaRegisterMr addr={addr.value:#x} bytes={SIZE} ret={rc} MR={bool(handle)}")
            if not rc:
                if not handle:
                    raise RuntimeError("Empty MR on success")
                # RaDeregisterMr 使用刚返回的 MR 句柄，不能传内存地址。
                check(dereg, dev, handle)
                # 注销成功后，可以再次注册同一段内存做后置对照。
            return rc

        # 对照组先触碰普通匿名页，再用 halHostRegister 将 CPU 地址 HVA 转成设备地址 DVA。
        stage("Ordinary host memory | before")
        # 申请一段进程私有的匿名内存，只用于检验 RDMA 环境。
        normal = stack.enter_context(mmap.mmap(-1, SIZE, flags=mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS))
        # 保留 normal 对象直至注销，防止其底层地址提前失效。
        hva, dva = ptr(C.addressof(C.c_char.from_buffer(normal))), ptr()
        C.memset(hva, 23, SIZE)
        # 普通内存传 CPU 地址 hva，flag=3 选择 HOST_MEM_MAP_DEV_V2。
        check(bind(hal, "halHostRegister", ptr, u64, u32, u32, ptr), hva, SIZE, 3, logic, ref(dva))
        # 成功后 dva 保存设备地址。后面的普通内存 MR 注册只传这个地址。
        # halHostUnregisterEx 需要最初传入的 hva、逻辑卡号及相同的 flag。
        stack.callback(check, bind(hal, "halHostUnregisterEx", ptr, u32, u32), hva, logic, 3)
        # 退出时先撤销设备映射，再由 mmap 上下文释放普通页。
        # 第一次用普通 DVA 验证设备和 MR 注册服务可用。
        if attempt("control-before", dva):
            raise RuntimeError("Ordinary MR failed before VMM")
        # 普通 MR 已注册并注销成功，下面只替换待测内存及其地址获取方式。
        if MODE == "hostregister":
            # HDK 声明不支持 VMM VA。此分支仅用于观察返回码，只有取得有效 DVA 才尝试注册。
            stage("VMM | halHostRegister -> DVA")
            mapped = ptr()
            # 将上面对照组的 hva 换成 VMM 的 va，保持长度、flag 和逻辑卡号相同。
            rc = bind(hal, "halHostRegister", ptr, u64, u32, u32, ptr)(va, SIZE, 3, logic, ref(mapped))
            # 同时打印返回码和 mapped。即使返回 0，也必须拿到非空 DVA 才能继续。
            log(f"halHostRegister VA={va.value:#x} bytes={SIZE} flag=3 ret={rc} DVA={mapped.value or 0:#x}")
            if rc == 0:
                # 只为成功的 halHostRegister 登记注销，传原始 va。
                stack.callback(check, bind(hal, "halHostUnregisterEx", ptr, u32, u32), va, logic, 3)
                # 注销时解除这次设备注册，外层的 VMM 映射仍由 halMemUnmap 单独释放。
            if rc or not mapped.value:
                log("VMM RaRegisterMr SKIPPED: halHostRegister returned no valid DVA")
                result = 5
            else:
                stage("VMM | RaRegisterMr on DVA")
                # 用 halHostRegister 返回的 mapped 作为 MR 起始地址。
                result = 2 if attempt("VMM-DVA", mapped) else 0
                # 此处失败记为 2。上一步没有 DVA 时会跳过本次调用并记为 5。
        else:
            # setaccess 授权后仍传原始 Host UVA，借此验证 RDMA 能否识别同一地址。
            stage("VMM | RaRegisterMr on Host UVA")
            # 将 halMemMap 建立的原始地址提交给 RaRegisterMr。
            result = 2 if attempt("VMM-HOST-UVA", va) else 0
            # 失败记为 2，原始 HCCP 返回码保留在 VMM-HOST-UVA 行。
        # 复测普通内存，排除 VMM 尝试期间 RDMA 设备或服务整体失效。
        stage("Ordinary host memory | after")
        if attempt("control-after", dva):
            raise RuntimeError("Ordinary MR failed after VMM")
        # 后置对照也通过，返回本进程的 VMM 测试结果。
        return result


def run(stack):
    stage("Create and export VMM" if ROLE == "Provider" else "Import VMM and verify CPU access")
    # 加载负责设备初始化和数据拷贝的 ACL 库。
    acl = C.CDLL("libascendcl.so", mode=C.RTLD_GLOBAL)
    # ACL 接口从 acl 取，VMM 和设备映射接口从下面加载的 HAL 库取。
    hal = C.CDLL("libascend_hal.so", mode=C.RTLD_GLOBAL)
    # 两个库都已加载。aclInit 使用默认配置，Provider 和 Proxy 各初始化一次。
    check(bind(acl, "aclInit", ptr), None)
    # 初始化成功后才能设置本进程使用的设备。
    # 先登记 aclFinalize，使它在外层资源全部释放后最后执行。
    stack.callback(check, bind(acl, "aclFinalize"))
    # 回调实际执行后，当前进程的 ACL 生命周期结束。
    # HCCP 使用物理卡号，HAL 使用逻辑卡号，ACL 还需考虑容器的可见设备顺序。
    host, logic = u32(), u32()
    # halGetHostID 查询驱动分配给 Host 的位置 ID。
    check(bind(hal, "halGetHostID", ptr), ref(host))
    # host.value 用于导入 Host 内存，不能用物理卡号代替。
    # drvDeviceGetIndexByPhyId 将宿主机物理卡号转成驱动逻辑卡号。
    check(bind(hal, "drvDeviceGetIndexByPhyId", u32, ptr), PHY, ref(logic))
    # logic.value 用于 HAL。若 ACL 限制了可见设备，还要换算列表下标。
    visible = os.getenv("ASCEND_RT_VISIBLE_DEVICES", "")
    index = [int(i) for i in visible.split(",")].index(logic.value) if visible else logic.value
    log(f"phy={PHY} logic={logic.value} acl={index} host={host.value} pool={POOL_SIZE} bytes")
    # aclrtSetDevice 绑定当前进程使用的 ACL 设备索引。
    check(bind(acl, "aclrtSetDevice", C.c_int), index)
    # 后续 HBM 分配和 ACL 拷贝都在此设备上下文中完成。
    # 登记 aclrtResetDevice，使用与设置设备时一致的 index。
    stack.callback(check, bind(acl, "aclrtResetDevice", C.c_int), index)
    # 退出时先释放内存资源，再释放当前进程的设备上下文。
    handle, share, va = ptr(), (C.c_ubyte * 128)(), ptr()
    if ROLE == "Provider":
        # Provider 申请 Host 侧物理内存。Prop 中页类型为 HUGE，内存类型为 DDR。
        prop = Prop(0, 0, 0, 1, 1, 0)
        # halMemCreate 按 prop 申请 POOL_SIZE 字节的物理内存，末尾 flag 为 0。
        check(bind(hal, "halMemCreate", ptr, u64, ptr, u64), ref(handle), POOL_SIZE, ref(prop), 0)
        # handle 表示这块物理内存，CPU 还不能把它当指针解引用。
    else:
        # Proxy 从管道读取共享句柄，用 Host ID 导入同一块物理内存。
        share[:] = sys.stdin.buffer.read(128)
        # halMemImportFromShareableHandleV2 以 Host 为目标导入收到的 share。
        check(bind(hal, "halMemImportFromShareableHandleV2", u32, ptr, u32, ptr),
              0, share, host.value, ref(handle))
        # 得到的是 Proxy 自己的 handle，下一步还要在本进程建立 VA 映射。
    # 无论句柄来自创建还是导入，每个进程都要用 halMemRelease 释放自己的引用。
    stack.callback(check, bind(hal, "halMemRelease", ptr), handle)
    # 该回调排在解除映射和释放地址之后，另一个进程的句柄独立管理。
    # 每个进程独立预留 1 GiB 虚拟地址空间，只映射其中 POOL_SIZE 字节。
    # halMemAddressReserve 用 HOST_UVA 选定地址空间，传 None 让驱动选择起点。
    check(bind(hal, "halMemAddressReserve", ptr, u64, u64, ptr, u64), ref(va), 1 << 30, 0, None, HOST_UVA)
    # va 只表示预留区的起点，尚未关联上面的物理内存。
    # halMemAddressFree 需要预留时返回的基地址 va。
    stack.callback(check, bind(hal, "halMemAddressFree", ptr), va)
    # 回调执行时映射已经解除，此时释放整段预留地址空间。
    # halMemMap 从偏移 0 将 handle 映射到 va，长度为实际池大小，flag 为 0。
    check(bind(hal, "halMemMap", ptr, u64, u64, ptr, u64), va, POOL_SIZE, 0, handle, 0)
    # 映射成功后地址仍是 va。是否允许设备访问，要继续查询权限。
    # 登记 halMemUnmap，用映射起点解除 VA 与物理内存的关联。
    stack.callback(check, bind(hal, "halMemUnmap", ptr), va)
    # 退出时先解除映射，再释放 VA，最后释放物理句柄。
    query = bind(hal, "halMemGetAccess", ptr, ptr, ptr)
    device = Location(logic.value, 1)

    def permissions(loc):
        flags = u64()
        # halMemGetAccess 按位置 loc 查询同一 VA 在 Host 或指定 NPU 上的权限。
        check(query, va, ref(loc), ref(flags))
        # 返回码表示查询是否成功，flags.value 才是读写权限位。
        return flags.value

    # 映射后先读回权限。0x3 表示可读写，0x0 表示没有该侧访问权限。
    log(f"mapped VA={va.value:#x} host={permissions(Location(0, 0)):#x} device={permissions(device):#x}")
    child = 0
    if ROLE == "Provider":
        # 写入已知数据后只传递句柄。Proxy 能读出原数据，说明共享映射生效。
        C.memmove(va, PATTERN, len(PATTERN))
        # halMemExportToShareableHandleV2 将 Provider 的本地句柄导出到 share。
        check(bind(hal, "halMemExportToShareableHandleV2", ptr, u32, u64, ptr), handle, 0, 0, share)
        # 管道中传递的是 share 的字节内容，两个进程无需使用相同的虚拟地址。
        server, sid = u32(), u64()
        # halMemTransShareableHandle 从 share 中解析服务器 ID 和共享 ID。
        check(bind(hal, "halMemTransShareableHandle", u32, ptr, ptr, ptr), 0, share, ref(server), ref(sid))
        # 接下来的属性设置使用 sid，Proxy 导入时仍使用原始 share。
        # 这里关闭共享句柄的白名单检查，仅用于受控测试环境。
        # halMemShareHandleSetAttribute 在启动子进程前对 sid 设置共享属性。
        check(bind(hal, "halMemShareHandleSetAttribute", u64, u32, ShareAttr), sid, 0, ShareAttr(1))
        # 成功仅表示属性生效，能否导入及读取仍由 Proxy 验证。
        log("export OK, sending handle to child by pipe")
        # 启动同一个脚本作为 Proxy，通过标准输入传入句柄，并等待它退出。
        child = subprocess.run([sys.executable, "-Bu", __file__, "proxy"], input=bytes(share), timeout=80).returncode
        # child 是子进程退出码。具体 HAL 或 HCCP 返回值见上方 Proxy 日志。
        # 退出码 2 和 5 表示预期的诊断失败，仍需继续验证 Provider 自己的注册路径。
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
        # 跳过设备授权，Proxy 通过 CPU 写回不同的数据，供 Provider 校验。
        if ROLE == "Proxy":
            C.memmove(va, REPLY, len(REPLY))
        log("Skipping halMemSetAccess and ACL copies in hostregister mode")
        return max(child, register_pair(hal, logic.value, va))

    # 申请设备读写权限后再查询确认。授权成功仅说明设备访问已开放，仍需单独验证 MR。
    stage("VMM | halMemSetAccess")
    grant = bind(hal, "halMemSetAccess", ptr, u64, ptr, u64)
    # halMemSetAccess 对整个池授予逻辑卡读写权限，3 是读写位，1 是权限描述符数量。
    check(grant, va, POOL_SIZE, ref(Access(3, device)), 1)
    # 成功后 va 不变，接口没有返回新的 DVA。下面通过 halMemGetAccess 回读权限。
    # 只查询刚授权的设备，避免把 Host 已有的读写权限当成设备授权结果。
    flags = permissions(device)
    # 预期为 0x3，其他值会在进入 RDMA 注册前终止本次测试。
    log(f"halMemSetAccess OK, device={flags:#x}")
    if flags != 3:
        raise RuntimeError("Expected device read/write access")
    if ROLE == "Proxy":
        stage("ACL | H2D and D2H")
        hbm, size = ptr(), len(PATTERN)
        # aclrtMalloc 为 Proxy 分配 64 KiB 设备缓冲区，大小与校验数据一致。
        check(bind(acl, "aclrtMalloc", ptr, u64, u32), ref(hbm), size, 0)
        # hbm 是设备地址，仅用于验证 ACL 读写，后续 MR 仍注册共享池。
        # 登记 aclrtFree，退出时用原始 hbm 地址释放设备内存。
        stack.callback(check, bind(acl, "aclrtFree", ptr), hbm)
        # 释放 HBM 不会改变 Host 共享池的内容。
        copy = bind(acl, "aclrtMemcpy", ptr, u64, ptr, u64, u32)
        buf = C.create_string_buffer(size)
        # 先将原始数据经 HBM 读回校验，再让 HBM 把不同的内容写回共享池。
        # aclrtMemcpy 的前两项是目标地址和容量。方向 1 将共享池数据复制到 HBM。
        check(copy, hbm, size, va, size, 1)
        # 返回 0 表示拷贝调用成功，还需把数据读回 CPU 检查内容。
        # 方向 2 将 HBM 内容读到独立的 Host 缓冲区 buf。
        check(copy, buf, size, hbm, size, 2)
        # 与 Provider 写入的 PATTERN 比较，确认刚才从共享池读取的数据正确。
        if buf.raw != PATTERN:
            raise RuntimeError("H2D mismatch")
        buf.raw = REPLY
        # 把不同的 REPLY 写入 HBM，避免旧数据导致回写校验误通过。
        check(copy, hbm, size, buf, size, 1)
        # 此时新内容已在 HBM，尚未写回共享池。
        # 将 HBM 中的 REPLY 写入共享池起始地址 va。
        check(copy, va, size, hbm, size, 2)
        # Proxy 先本地校验，随后 Provider 再从自己的映射中读回同一份 REPLY。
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
# 过滤冗长的 CANN 日志，同时保留 Python 测试进程的退出码。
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
# --logs 在注册失败时另行采集设备内核日志。若尚未调用 MR，可能没有设备侧错误。
if (( logs && (rc == 2 || rc == 5) )); then
    echo "=== Device logs | msnpureport | NPU $card ==="
    idle || { echo "Card no longer idle, skipping log export"; exit "$rc"; }
    python3 -B - "$card" "$start" <<'LOG' || echo "Device logs unavailable" >&2
import gzip, pathlib, re, subprocess, sys, tempfile
card, start = sys.argv[1:]
with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="mf-mr-") as tmp:
    # 只导出选定物理卡的日志。容器中调用 msnpureport 需要显式指定 --docker。
    result = subprocess.run(["/usr/local/Ascend/driver/tools/msnpureport", "report", "--docker", "--type", "1", "-d", card, "--print", "1"],
                   cwd=tmp, stdout=subprocess.PIPE, timeout=70)
    # result.returncode 反映日志导出是否成功，与前面的 MR 返回码分开判断。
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
