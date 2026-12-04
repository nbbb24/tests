#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 2 ]]; then
    printf 'Usage: %s ORIGINAL_CASE_DIR vmm|hal\n' "$0" >&2
    exit 2
fi

script_dir=$(cd -- "$(dirname -- "$0")" && pwd)
original=$(cd -- "$1" && pwd)
case "$2" in
    vmm) probe=probe-vmm.py ;;
    hal) probe=probe-hal.py ;;
    *) printf 'Unknown allocation mode: %s\n' "$2" >&2; exit 2 ;;
esac

HOST_PUT_SDK_DIR=$(python3 -I - <<'PY'
from importlib.metadata import distribution
from pathlib import Path

paths = []
for name in ("memfabric-hybrid", "memcache-hybrid"):
    dist = distribution(name)
    if dist.version != "1.3.0":
        raise SystemExit(f"Expected installed {name} 1.3.0, found {dist.version}")
    paths.append(Path(dist.locate_file("")).resolve())

if paths[0] != paths[1]:
    raise SystemExit("Expected both 1.3.0 packages in the same site-packages directory")
print(paths[0])
PY
)
export HOST_PUT_SDK_DIR

if ! grep -q '^export REPLAY_SDK_DIR=' "$original/reproduce-host-put.sh"; then
    printf 'Expected an SDK directory assignment in the original launcher\n' >&2
    exit 2
fi

case_dir=$(mktemp -d "$(dirname -- "$original")/.host-put-urma-$2.XXXXXX")
cleanup() {
    rm -f -- "$case_dir/run.sh" "$case_dir/reproduce-host-put.sh" "$case_dir/probe.py"
    rmdir -- "$case_dir"
}
trap cleanup EXIT
cp -- "$original/run.sh" "$case_dir/run.sh"
sed -e 's|^export REPLAY_SDK_DIR=.*$|export REPLAY_SDK_DIR="$HOST_PUT_SDK_DIR"|' \
    -e 's/sdk15-mf-host/sdk13-mf-host/g' \
    "$original/reproduce-host-put.sh" > "$case_dir/reproduce-host-put.sh"
cp -- "$script_dir/$probe" "$case_dir/probe.py"

export ASCEND_GLOBAL_LOG_LEVEL=${ASCEND_GLOBAL_LOG_LEVEL:-0}
export ASCEND_SLOG_PRINT_TO_STDOUT=${ASCEND_SLOG_PRINT_TO_STDOUT:-0}
bash "$case_dir/reproduce-host-put.sh"
