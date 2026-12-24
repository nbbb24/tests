#!/usr/bin/env bash
# Run one pinned source revision in an isolated A5 checkout.
# Usage: run_a5_case.sh CHECKOUT LABEL COMMIT BUILD_SCRIPT DEVICE0 DEVICE1
set -euo pipefail

if [[ $# -ne 6 ]]; then
    echo "usage: $0 CHECKOUT LABEL COMMIT BUILD_SCRIPT DEVICE0 DEVICE1" >&2
    exit 2
fi

checkout=$1
label=$2
commit=$3
build_script=$4
device0=$5
device1=$6
case_dir=$(cd "$(dirname "$0")" && pwd)

cd "$checkout"
# The branch/revision switch is deliberately the first source operation.
git switch --detach "$commit"
git submodule update --init --recursive

python3 "$case_dir/instrument.py" "$checkout"
git diff --check

# Use the build command supplied by the environment, then install the single
# generated .run package exactly as required for the A5 experiment.
bash "$build_script"
packages=(output/memfabric_hybrid-*.run)
if [[ ${#packages[@]} -ne 1 || ! -f ${packages[0]} ]]; then
    echo "expected exactly one output/memfabric_hybrid-*.run package" >&2
    exit 1
fi
bash "${packages[0]}"
mfcli kernel install
mfcli kernel info

common=(--ref "$label" --devices "$device0" "$device1" --rounds 32 --timeout 180)
python3 -u "$case_dir/repro.py" "${common[@]}"
python3 -u "$case_dir/repro.py" "${common[@]}" --inject --failure sync
python3 -u "$case_dir/repro.py" "${common[@]}" --inject --failure wait
