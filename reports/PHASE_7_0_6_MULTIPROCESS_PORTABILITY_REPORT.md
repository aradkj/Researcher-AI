# Phase 7.0.6 — Multiprocess Portability Report

- **Start method:** `multiprocessing.get_context("spawn")` (identical on Windows and Linux).
- **Queue cleanup:** every test uses `_supervise_and_collect()` which calls `out_q.close()` and `out_q.join_thread()` in `finally`.
- **Single-worker scenarios:** pass `barrier=None` (no unnecessary `SemLock`).
- **Local Windows verification:** `15 passed in 25.90s` (`test_phase7_0_5_multiprocess_and_integrity.py`).
- **Linux CI verification:** verify GitHub Actions run on the exact pushed Phase 7.0.6 commit SHA (`gh` CLI unavailable locally).
