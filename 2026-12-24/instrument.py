"""Instrument a disposable, pinned MemFabric checkout. Never install this build in production."""
import argparse
import hashlib
import subprocess
from pathlib import Path

SOURCE = "src/hybm/csrc/transport/protocol/device/urma/device_urma_transport_manager.cpp"
PINS = {
    "137c52fb9f4275c80acc51d73e09928aee86b2d5": "1655a9d7ddf7bd903b0dab180c7929c86bd72c82efc3b7f52c00dac3b6bb7aa9",
    "140a24fdfa3fd0fa09f5080d3fd96fe0cb56d53b": "0bee23931cab3293a798563c83a94ea2ed6ffe8f0cca71ef3b4b09dfb7872a06",
    "7ced4c6688c8d9ca693bf5e69bceca397b80cf81": "bb3185b1c1117330913b2c31104dbb15bbaf7f21f916ee386f3d3cf2c5f5758c",
    "c0b5b75ec0350de60f33591215fc1c1d7f9c41a3": "a0ca15301c14051adc81eb99db93cacc34f11a18eaa7512670bfe13fff622a3b",
    "7d50c6eeeba66bcf9ad9d101d66b9d1424c94750": "92eac78c43b8006fdbb497a0ac6850389ea23f6806c6de833908fd89ee3aa213",
    "7d2030d5e38f35f39dcac61cc8a9de952433cb65": "e295cc15925d3f71e9f3061603e258b31c8a5877a9449e7e76816f91e2259126",
}


def instrument(text, rev):
    def insert(anchor, fragment, after=False):
        nonlocal text
        if text.count(anchor) != 1:
            raise ValueError("Unexpected anchor: " + anchor)
        text = text.replace(anchor, anchor + fragment if after else fragment + anchor)

    # Read-only observations. The fd is a private temporary file owned by rank 0.
    insert("    if (!ctx.initialized) {", r'''
    const char *probeFd = std::getenv("MF_TEST_URMA_FD");
    if (probeFd && !ctx.pendingTransfers.empty()) {
        const auto &last = ctx.pendingTransfers.back();
        ::dprintf(std::atoi(probeFd), "enter REV %p %u %zu %u %u %u\n", static_cast<void *>(&ctx),
                  last.rankId, ctx.pendingTransfers.size(), ctx.pendingTransfers.front().notifyPoolIndex,
                  last.notifyPoolIndex, notifyPoolSize_.load(std::memory_order_acquire));
    }
'''.replace("REV", rev[:8]))
    insert('                BM_LOG_ERROR("device_urma SynchronizeRanks invalid pending, rankId: "', r'''
                if (probeFd) {
                    ::dprintf(std::atoi(probeFd), "invalid %u\n", pending.notifyPoolIndex);
                }
''')
    insert("        auto ret = VendorApi::Api()->WaitAndResetNotify(resource->notify, ctx.stream, HYBM_DEVICE_KERNEL_TIMEOUT_S);", r'''
        const char *waitProbeFd = std::getenv("MF_TEST_URMA_FD");
        static thread_local unsigned waitOrdinal = 0;
        ++waitOrdinal;
        const char *failureMode = std::getenv("MF_TEST_URMA_FAILURE");
        const bool injectWait = waitProbeFd && rankId_ == 0U && pending->rankId == 1U &&
            waitOrdinal == 2U && failureMode && std::strcmp(failureMode, "wait") == 0 &&
            std::getenv("MF_TEST_URMA_INJECT") != nullptr;
        if (injectWait) {
            ::dprintf(std::atoi(waitProbeFd), "waitfail %u\n", waitOrdinal);
            ret = BM_ERROR;
        }
''', after=True)
    insert("    auto ret = SynchronizePreSubmittedNotifiesLocked(ctx, rankIds);", r'''
    if (probeFd) {
        ::dprintf(std::atoi(probeFd), "exit %zu\n", ctx.pendingTransfers.size());
    }
''', after=True)
    # Change only the host-side outcome after a real, successful wait AND sync.
    insert("    if (waitRet != BM_OK || syncRet != BM_OK) {", r'''
    const char *outcomeFd = std::getenv("MF_TEST_URMA_FD");
    if (outcomeFd && rankId_ == 0U && targets.size() == 1U && targets.front()->rankId == 1U &&
        waitQueued && waitRet == BM_OK && syncRet == BM_OK) {
        static thread_local unsigned ordinal = 0;
        ++ordinal;
        const char *failureMode = std::getenv("MF_TEST_URMA_FAILURE");
        const bool inject = ordinal == 2U && std::getenv("MF_TEST_URMA_INJECT") != nullptr &&
            failureMode && std::strcmp(failureMode, "sync") == 0;
        ::dprintf(std::atoi(outcomeFd), "synced %u %d\n", ordinal, static_cast<int>(inject));
        if (inject) {
            syncRet = BM_ERROR;
        }
    }
''')
    return text


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    root = parser.parse_args().checkout.resolve()
    rev = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    path = root / SOURCE
    if rev not in PINS or path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != PINS[rev]:
        raise SystemExit("Refusing to edit: wrong revision, modified source or probe already installed")
    path.write_text(instrument(path.read_text(), rev))
    print("TEST ONLY", rev, path)
