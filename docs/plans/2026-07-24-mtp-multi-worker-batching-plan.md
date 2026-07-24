# MTP multi-worker batching implementation plan

1. Add failing tests for explicit eligibility reasons, no silent fallback,
   profile invariants, configurable slot indexing, and per-slot speculative
   state.
2. Add structured Python/C++ batching diagnostics and align SmartCache
   eligibility at both layers.
3. Reproduce MTP-off overlap with four workers and prove mixed-slot decode
   batches.
4. Initialize built-in MTP speculative state for every main-context sequence.
5. Add per-request draft, verification, checkpoint, rollback, and metrics state.
6. Integrate draft generation, target verification, independent acceptance,
   trimming/rollback, abort cleanup, and slot reuse into the batch loop.
7. Add an executable-driven concurrency test harness and deterministic
   machine-readable telemetry checks.
8. Run focused unit/static tests, build the Windows Vulkan executable, then
   run 4x256, 4x1024, failure-mode tests, and higher-worker smoke tests.
9. Autotune MTP mode/amount, KV type, batch/ubatch, SmartCache, threads,
   context, and worker count using fixed randomized trials.
10. Run the full 4x16765 acceptance workload, identify largest stable context,
    package profiles/results/source bundle, checksum everything, and perform
    final independent review plus clean-checkout verification.
