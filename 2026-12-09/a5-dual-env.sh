#!/usr/bin/env bash
set -eo pipefail
umask 077
work=$(realpath "$(dirname "$0")")
case "$work" in /home/sxy/a5-pr1867-dual-*) ;; *) exit 2;; esac
if [ "$1" != isolated ]; then
    exec unshare --mount --propagation private bash "$0" isolated "$@"
fi
shift
mode=$1
shift
mkdir -p "$work"/{logs,var-log,home,tmp,cann,cann-upper,cann-work}
mount --bind "$work/var-log" /var/log
mount --bind "$work/tmp" /tmp
mount -t tmpfs -o mode=0700,size=1g tmpfs /dev/shm
if [ -d /dev/hugepages ]; then mount --bind /dev/shm /dev/hugepages; fi
cann=$(realpath /usr/local/Ascend/cann)
mount -t overlay overlay -o "lowerdir=$cann,upperdir=$work/cann-upper,workdir=$work/cann-work" "$work/cann"
mount --bind "$work/cann" "$cann"
export HOME="$work/home" TMPDIR="$work/tmp" PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
export PATH="$work/venv/bin:$PATH"
export LD_LIBRARY_PATH="/usr/local/Ascend/driver/lib64:/usr/local/Ascend/driver/lib64/common:/usr/local/Ascend/driver/lib64/driver"
source "$cann/set_env.sh"
export ASCEND_HOME_PATH="$cann" ASCEND_TOOLKIT_HOME="$cann" ASCEND_AICPU_PATH="$cann" ASCEND_OPP_PATH="$cann/opp"
export ASCEND_PROCESS_LOG_PATH="$work/logs/ascend"
mkdir -p "$ASCEND_PROCESS_LOG_PATH"
sha=a29ad6671bf8feaf1da17b587b1f707f4dd7246c
package="$work/memfabric_hybrid-1.5.0_linux_aarch64.run"
if [ "$mode" = setup ]; then
    printf '%s  %s\n' df98a6dcd3951ab20e640cb2b55ff18baba439c4894590fe737ba135d27e6fd2 "$package" | sha256sum -c
    if [ ! -d "$work/src/.git" ]; then git init -q "$work/src"; fi
    git -C "$work/src" fetch --depth=1 https://gitcode.com/Ascend/memfabric_hybrid.git refs/merge-requests/1867/head
    test "$(git -C "$work/src" rev-parse FETCH_HEAD)" = "$sha"
    git -C "$work/src" switch -C pr-1867 FETCH_HEAD
    python3 -m venv "$work/venv"
    bash "$package" --install --install-path="$work/sdk"
    source "$work/sdk/memfabric_hybrid/set_env.sh"
    mfcli kernel install --soc-version A5
    mfcli kernel info | tee "$work/logs/kernel-info.log"
fi
grep -Fxq "CommitId:$sha" "$work/sdk/memfabric_hybrid/latest/version.info"
grep -Fq 'state: installed' "$work/logs/kernel-info.log"
if [ "$mode" = setup ]; then
    printf 'SDK %s and AICPU installed on %s\n' "$sha" "$(hostname)"
    exit 0
fi
test "$mode" = worker
source "$work/sdk/memfabric_hybrid/set_env.sh" >/dev/null
exec python3 -u "$work/a5_dual_host_proxy_retest.py" --worker "$work" "$@"
