# Phase 7.0.6 — Multiprocess CI Failure Analysis

## 1. Root Cause
CI run `51392113812` (Linux) failed three tests:
- `test_p705_mp_process_restart_continuity`
- `test_p705_mp_rollback_leaves_no_orphan_sequence`
- `test_p705_mp_abrupt_worker_exit_does_not_corrupt_sequence`

**Error:** `FileNotFoundError` inside `_multiprocessing.SemLock._rebuild`.

All three tests were single-worker scenarios that passed an inline temporary `ctx.Barrier(1)` directly inside `Process(..., args=(..., ctx.Barrier(1), ...))` without keeping a parent reference. On Linux `spawn`, POSIX named semaphores unlinked/rebuilt across inline temporary `Barrier(1)` instances cause `SemLock._rebuild` to fail.

## 2. Fix
- Removed unnecessary `Barrier(1)` from all single-worker scenarios by making `barrier: Any | None = None` optional in `_mp_emit_worker`.
- Added `_supervise_and_collect(procs, out_q, timeout=30.0)` retaining explicit references, bounded `get()`/`join()`, exit-code checks, forced termination on hang, and explicit `out_q.close()` + `out_q.join_thread()`.
