# Phase 7.0.1 — Security & Resource Safety Report

## 1. Controls Strengthened & Verified
- **Bounded rate-limiter queues & timeouts:** `ProviderRateLimiter` enforces `max_waiters` (default 32) and `max_wait_seconds` (default 30.0), preventing unbounded memory growth and indefinite hangs.
- **Bounded retry delays:** `_parse_retry_after()` and `_compute_backoff()` cap delays (`60.0s` parser cap, `max_backoff_seconds` runtime cap) and reject negative/NaN/infinite values.
- **Bounded diagnostics & blocked records:** `skipped_queries` capped at 20, `completion_summary` capped at 400 chars in terminal diagnostics, and persisted blocked source records capped at `max_sources * 2`.
- **No retry on auth or rate-limit rejection:** `SearchAuthError` fails immediately with sanitized message and preserved `http_status`; `ProviderRateLimitError` is never retried in-place.
- **Cancellation safety:** `asyncio.CancelledError` is never swallowed in broad handlers; semaphore slots are released in `finally` / `except BaseException`.
- **Preserved SSRF & redaction safeguards:** `validate_external_url`, DNS pinning, redirect checks, `_sanitize_error_message()`, and `sanitize_error_text()` remain intact.
- **No secrets in repo:** Only synthetic placeholder keys (`tvly-test-key-123456`, `BSA-test-key-123456`) used in offline tests.
