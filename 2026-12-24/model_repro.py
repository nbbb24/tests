#!/usr/bin/env python3
"""Minimal model of the URMA notify/pending failure.

The model deliberately quarantines a notify after a failed synchronize.  It
compares the current behavior, which keeps the failed PendingTransfer, with
the proposed behavior, which removes only the failed records.
"""

from dataclasses import dataclass


INVALID = (1 << 32) - 1


@dataclass
class PendingTransfer:
    rank_id: int
    notify_index: int


class NotifyPool:
    def __init__(self):
        self.slots = []
        self.free = []

    def acquire(self):
        if self.free:
            return self.free.pop()
        index = len(self.slots)
        self.slots.append(index)
        return index

    def release(self, index):
        if index != INVALID and index not in self.free:
            self.free.append(index)


class UrmaModel:
    def __init__(self):
        self.pool = NotifyPool()
        self.pending = []

    def submit(self, rank_id=1):
        self.pending.append(PendingTransfer(rank_id, self.pool.acquire()))

    def synchronize(self, rank_id=1, fail=False, clear_failed=False):
        targets = [item for item in self.pending if item.rank_id == rank_id]
        if any(item.notify_index == INVALID for item in targets):
            return False
        if fail:
            for item in targets:
                # The notify remains quarantined and is reclaimed at close.
                item.notify_index = INVALID
            if clear_failed:
                self.pending = [item for item in self.pending if item not in targets]
            return False
        for item in targets:
            self.pool.release(item.notify_index)
        self.pending = [item for item in self.pending if item not in targets]
        return True


def run_case(clear_failed, rounds=32):
    model = UrmaModel()
    model.submit()
    assert model.synchronize() is True

    model.submit()
    assert model.synchronize(fail=True, clear_failed=clear_failed) is False
    failed_pool_size = len(model.pool.slots)
    failed_pending = len(model.pending)

    results = []
    for _ in range(rounds - 2):
        model.submit()
        results.append(model.synchronize())
    return {
        "clear_failed": clear_failed,
        "rounds": rounds,
        "failed_pool_size": failed_pool_size,
        "pending_after_failure": failed_pending,
        "recovered_new_io": all(results),
        "final_pool_size": len(model.pool.slots),
        "final_pending": len(model.pending),
    }


def main():
    rounds = 32
    buggy = run_case(clear_failed=False, rounds=rounds)
    fixed = run_case(clear_failed=True, rounds=rounds)
    assert buggy["pending_after_failure"] == 1
    assert buggy["recovered_new_io"] is False
    assert buggy["final_pool_size"] == rounds - 1
    assert buggy["final_pending"] == rounds - 1
    assert fixed["pending_after_failure"] == 0
    assert fixed["recovered_new_io"] is True
    assert fixed["final_pool_size"] == 2
    assert fixed["final_pending"] == 0
    print("buggy:", buggy)
    print("fixed:", fixed)


if __name__ == "__main__":
    main()
