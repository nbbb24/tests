#!/usr/bin/env bash
set -euo pipefail

node_a=${NODE_A:-root@192.168.41.150}
node_b=${NODE_B:-root@192.168.41.143}
ip_a=${IP_A:-192.168.41.150}
ip_b=${IP_B:-192.168.41.143}
container_a=${CONTAINER_A:-vllm-sxy}
container_b=${CONTAINER_B:-vllm-sxy}
base=${BASE_PORT:-46000}

if [[ ${1:-} == --help ]]; then
  cat <<'HELP'
Usage: [NODE_A=user@host] [NODE_B=user@host] [IP_A=IPv4] [IP_B=IPv4]
       [CONTAINER_A=name] [CONTAINER_B=name] [MF_ENV_A=/abs/env.sh]
       [MF_ENV_B=/abs/env.sh] [BASE_PORT=46000] bash copy-smoke.sh

Use running host-network containers with identical MemFabric builds, initialized
CANN environments, and physical A2 cards 0 and 1 visible at the same indices.
Optional MF_ENV files are sourced inside the containers.
SSH uses your configured identities and verified host keys.
HELP
  exit 0
fi
[[ $# == 0 && "$ip_a" != "$ip_b" && "$base" =~ ^[1-9][0-9]{3,4}$ ]] &&
  (( base <= 65470 )) || { echo 'Use distinct IPs and BASE_PORT from 1000 to 65470.' >&2; exit 2; }

run_side() {
  local node=$1 ip=$2 container=$3 env_file=$4 store=$5 mode=$6 port=$7 remote
  printf -v remote 'bash -s -- %q %q %q %q %q %q' "$ip" "$container" "$env_file" "$store" "$mode" "$port"
  ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes "$node" "$remote" <<'HOST'
set -euo pipefail
ip=$1 container=$2 env_file=$3 store=$4 mode=$5 port=$6
[[ "$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$container")" == host ]] ||
  { echo "$container requires host networking." >&2; exit 3; }
snapshot=$(npu-smi info)
for card in 0 1; do
  grep -Eq "^\| $card +910B3 +\| OK" <<< "$snapshot" &&
    grep -Fq "No running processes found in NPU $card" <<< "$snapshot" ||
    { echo "$ip NPU $card is unavailable." >&2; exit 4; }
  if command -v fuser >/dev/null; then
    if fuser -s "/dev/davinci$card"; then echo "$ip NPU $card has open handles." >&2; exit 4; fi
  elif find /proc/[0-9]*/fd -lname "/dev/davinci$card" -print -quit 2>/dev/null | grep .; then
    echo "$ip NPU $card has open handles." >&2; exit 4
  fi
done
for check in "$port" "$((port+1))" "$((port+2))" "$((port+7))"; do
  [[ -z "$(ss -H -ltn "sport = :$check")" ]] ||
    { echo "$ip TCP port $check is in use." >&2; exit 5; }
done
docker exec -i "$container" bash -s -- "$env_file" "$ip" "$store" "$mode" "$port" <<'CONTAINER'
set -eo pipefail
env_file=$1 ip=$2 store=$3 mode=$4 port=$5
if [[ -n "$env_file" ]]; then source "$env_file"; fi
unset TEST_MF_STANDALONE_NODE_GROUP
export ASCEND_RT_VISIBLE_DEVICES=0,1
export MF_HYBM_RDMA_USE_HCOMM=0 MF_HYBM_RDMA_USE_AICPU=0
export MF_HYBM_ENABLE_4K_PAGE=1 MF_HYBM_RDMA_SWAP_SPACE_SIZE=128
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export MEMFABRIC_PROVIDER_PORT="$((port+7))" PYTHONDONTWRITEBYTECODE=1
scratch=$(mktemp -d /dev/shm/mf-copy-smoke.XXXXXX)
trap 'find "$scratch" -depth -delete' EXIT
mkdir "$scratch/plog"
export ASCEND_PROCESS_LOG_PATH="$scratch/plog"
cat > "$scratch/scalar.py" <<'PY'
from memfabric_hybrid.benchmark.bm import pairwise
from memfabric_hybrid.benchmark.common.native import require_ok
from memfabric_hybrid.cli import main


def scalar_copies(self, count):
    args = self.copy_args
    if args["count"] != 1:
        raise RuntimeError("the scalar copy check requires batch size 1")
    for _ in range(count):
        require_ok(
            self.rank.handle.copy_data(
                args["src_addrs"][0], args["dst_addrs"][0], args["sizes"][0], args["type"]
            ),
            "scalar copy_data",
        )
    print(f"SCALAR_COPY rank={self.rank.rank_id} op={self.phase.name} size={self.size} count={count}", flush=True)


pairwise._Case.copy_batches = scalar_copies

if __name__ == "__main__":
    raise SystemExit(main())
PY
if [[ "$store" == 127.0.0.1 ]]; then ip=127.0.0.1; fi
timeout --signal=TERM --kill-after=20s 360s python3 "$scratch/scalar.py" benchmark bm \
  --device 0,1 --direction all --block-size 64K --batch-size 1 \
  --warmup-count 0 --copy-count 1 --protocol device_rdma --deployment-mode "$mode" \
  --ip "tcp://$store:$port" --nic "tcp://$ip:$((port+2))"
CONTAINER
HOST
}

status=0
for mode in standalone in_process; do
  echo "=== $mode on $ip_a ==="
  run_side "$node_a" "$ip_a" "$container_a" "${MF_ENV_A:-}" 127.0.0.1 "$mode" "$base" || status=1
  echo "=== $mode on $ip_b ==="
  run_side "$node_b" "$ip_b" "$container_b" "${MF_ENV_B:-}" 127.0.0.1 "$mode" "$((base+10))" || status=1
  echo "=== $mode across $ip_a and $ip_b ==="
  run_side "$node_a" "$ip_a" "$container_a" "${MF_ENV_A:-}" "$ip_a" "$mode" "$((base+20))" &
  a_pid=$!
  run_side "$node_b" "$ip_b" "$container_b" "${MF_ENV_B:-}" "$ip_a" "$mode" "$((base+20))" &
  b_pid=$!
  wait "$a_pid" || status=1
  wait "$b_pid" || status=1
  base=$((base+30))
done
exit "$status"
