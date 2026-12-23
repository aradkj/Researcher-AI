# Phase 7.0.2 — Security & Resource Report

## 1. Security & Resource Controls Verified
- **New fix:** `canonicalize_url()` in `backend/app/core/security.py` now explicitly rejects ASCII control characters (`ord(ch) < 0x20 or ord(ch) == 0x7F`).
- **SSRF & IPv4/IPv6:** Loopback IPv4/IPv6 and IPv4-mapped IPv6 (`::ffff:127.0.0.1`) blocked before outbound fetch and before budget checks.
- **Bounded task-scoped limiter state:** `_task_stats` capped at `max_tracked_tasks=256` with oldest-key eviction and finalized/removed in `_execute_research_task()` `finally`.
- **Bounded queues & delays:** `max_waiters=32`, `max_wait_seconds=30.0`, `Retry-After` capped at `60.0s`, `max_backoff_seconds` enforced.
- **No secret leakage:** Existing redaction and sanitization safeguards preserved.
