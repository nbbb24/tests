#!/usr/bin/env python3
"""Minimal model for PR2081/PR2082 rank-scoped stream abort behavior.

This is a logic precheck, not a device test.  It makes the old global-abort
behavior and the patched rank-scoped behavior executable before running the
repository mock/UT case.
"""


class StreamRegistry:
    def __init__(self, scoped):
        self.scoped = scoped
        self.active = {}
        self.aborted = []

    def register(self, stream, ranks):
        self.active[stream] = set(ranks)

    def remove_ranks(self, removed):
        removed = set(removed)
        for stream, ranks in self.active.items():
            if not self.scoped or ranks & removed:
                self.aborted.append(stream)


def main():
    old = StreamRegistry(scoped=False)
    old.register("stream-A", {1})
    old.register("stream-B", {2})
    old.remove_ranks({1})
    assert old.aborted == ["stream-A", "stream-B"]

    fixed = StreamRegistry(scoped=True)
    fixed.register("stream-A", {1})
    fixed.register("stream-B", {2})
    fixed.register("stream-C", {1, 3})
    fixed.remove_ranks({1})
    assert fixed.aborted == ["stream-A", "stream-C"]
    assert "stream-B" not in fixed.aborted

    # A stream hit by two removed ranks is still aborted only once.
    fixed2 = StreamRegistry(scoped=True)
    fixed2.register("shared", {1, 2})
    fixed2.remove_ranks({1, 2})
    assert fixed2.aborted == ["shared"]
    print("PASS stream-abort-model")


if __name__ == "__main__":
    main()
