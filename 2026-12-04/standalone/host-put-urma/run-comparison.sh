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

case_dir=$(mktemp -d "$(dirname -- "$original")/.host-put-urma-$2.XXXXXX")
cleanup() {
    rm -f -- "$case_dir/run.sh" "$case_dir/reproduce-host-put.sh" "$case_dir/probe.py"
    rmdir -- "$case_dir"
}
trap cleanup EXIT
cp -- "$original/run.sh" "$original/reproduce-host-put.sh" "$case_dir/"
cp -- "$script_dir/$probe" "$case_dir/probe.py"

export ASCEND_GLOBAL_LOG_LEVEL=${ASCEND_GLOBAL_LOG_LEVEL:-0}
export ASCEND_SLOG_PRINT_TO_STDOUT=${ASCEND_SLOG_PRINT_TO_STDOUT:-0}
bash "$case_dir/reproduce-host-put.sh"
