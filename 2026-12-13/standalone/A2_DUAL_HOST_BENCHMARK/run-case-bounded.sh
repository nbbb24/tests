#!/usr/bin/env bash
set -euo pipefail
stage=$1 rev=$2 deploy=$3 topo=$4 port=$5 self=$6
tag="$stage-$rev-$deploy-$topo"
case "$topo" in
 local) store=127.0.0.1; local_ip=127.0.0.1 ;;
 cross) store=192.168.41.150; local_ip="$self" ;;
 *) exit 34 ;;
esac
art="/mf-test/artifacts/$tag"
mkdir "$art"
export MF_HYBM_RDMA_USE_AICPU=1
export ASCEND_PROCESS_LOG_PATH="$art/plog" MEMFABRIC_PROVIDER_PORT="$((port+7))"
mkdir "$ASCEND_PROCESS_LOG_PATH"
if [[ "$stage" == functional ]]; then
 cmd=(python3 /mf-test/scalar-copy.py benchmark bm)
 extra=(--device 0,1 --block-size 64K --warmup-count 0 --copy-count 1 --batch-size 1 --log 1)
 seconds=360
else
 cmd=(mfcli benchmark)
 extra=(--device 0-7 --block-size 256B:64M --warmup-count 5 --copy-count 100 --transfer-size 64K)
 seconds=3600
fi
cmd+=("${extra[@]}" --direction all --deployment-mode "$deploy" --protocol device_rdma
      --ip "tcp://$store:$port" --nic "tcp://$local_ip:$((port+2))" --result "$art/result.json")
printf '%q ' "${cmd[@]}" > "$art/command.txt"
printf '\n' >> "$art/command.txt"
{
 date -u +%FT%TZ
 echo "mode=$deploy topology=$topo ip=$self version=$rev"
 echo "MF_HYBM_RDMA_USE_HCOMM=$MF_HYBM_RDMA_USE_HCOMM MF_HYBM_RDMA_USE_AICPU=$MF_HYBM_RDMA_USE_AICPU MF_HYBM_RDMA_SWAP_SPACE_SIZE=$MF_HYBM_RDMA_SWAP_SPACE_SIZE MF_HYBM_ENABLE_4K_PAGE=$MF_HYBM_ENABLE_4K_PAGE"
} > "$art/environment.txt"
echo "BEGIN $tag $self"
rc=0
timeout --signal=TERM --kill-after=20s "${seconds}s" "${cmd[@]}" > "$art/stdout.txt" 2> "$art/stderr.txt" || rc=$?
printf '%s\n' "$rc" > "$art/exit-code.txt"
date -u +%FT%TZ >> "$art/environment.txt"
printf 'END %s %s exit=%s\n' "$tag" "$self" "$rc"
if ((rc!=0)); then tail -10 "$art/stderr.txt"; fi
exit "$rc"
