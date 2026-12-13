from memfabric_hybrid.benchmark.bm import pairwise
from memfabric_hybrid.benchmark.common.native import require_ok
from memfabric_hybrid.cli import main

def scalar_copies(self, count):
    args = self.copy_args
    if args["count"] != 1:
        raise RuntimeError("the scalar copy check requires batch size 1")
    for _ in range(count):
        require_ok(
            self.rank.handle.copy_data(args["src_addrs"][0], args["dst_addrs"][0],
                                       args["sizes"][0], args["type"]),
            "scalar copy_data",
        )
    print(f"SCALAR_COPY rank={self.rank.rank_id} op={self.phase.name} size={self.size} count={count}", flush=True)

pairwise._Case.copy_batches = scalar_copies

if __name__ == "__main__":
    raise SystemExit(main())
