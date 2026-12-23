# Phase 7.0.1 — Retry, Backoff & Fallback Report

## 1. Confirmed Defects Remediated
1. `_parse_retry_after()` previously ignored RFC 7231 HTTP-date headers.
2. `FallbackSearchProvider` did not consume `retry_after_seconds` or retry transient errors on the same provider.
3. HTTP `408` was not included in the transient retryable status set across Tavily, Brave, and DuckDuckGo.

## 2. `_parse_retry_after()` Upgrades
File: `backend/app/integrations/search/providers.py`
- Supports both **delta-seconds** and **RFC 7231/2822 HTTP-date** via `email.utils.parsedate_to_datetime`.
- Timezone-naive HTTP-dates are interpreted as UTC.
- Past HTTP-dates clamp safely to `0.0`.
- Negative, `NaN`, `inf`, and malformed values return `None`.
- Positive delays are capped at `max_seconds` (default `60.0s`).
- Supports injected `now_dt` for deterministic testing.
- Updated legacy Phase 7.0 expectation in `backend/tests/test_phase7_0_research_execution_core.py` for past HTTP-date `Wed, 21 Oct 2015 07:28:00 GMT` from `None` to `0.0`.

## 3. Bounded Backoff & Retry Policy (`FallbackSearchProvider`)
- Optional fields (backward-compatible defaults): `max_retries_per_provider=0`, `base_backoff_seconds=0.25`, `max_backoff_seconds=30.0`, `jitter_ratio=0.2`, `sleep_fn`, `jitter_fn`.
- Retries **only** retryable `SearchTransientError` (never `SearchAuthError`, never `ProviderRateLimitError`).
- Respects `exc.retry_after_seconds` capped by `max_backoff_seconds`.
- Exponential backoff with bounded jitter when no `Retry-After` header is present.
- Releases rate-limiter slot before sleeping, and propagates `asyncio.CancelledError` cleanly.
- Tracks `last_retry_count` and `last_retry_wait_ms` while preserving `last_attempts` strictly as `[{"provider": ..., "outcome": ...}]`.
- Preserves Wave 4.5.2 outcome precedence (`empty + transient -> SearchTransientError`, `auth_error -> immediate fail`).

## 4. Verification
- 13 `_parse_retry_after` tests (delta-seconds, invalid, future/past/capped/naive HTTP-date).
- HTTP `408` tests on Tavily, Brave, and DuckDuckGo.
- Same-provider retry respecting `Retry-After`, capped exponential backoff with deterministic jitter, no retry on auth or rate-limit errors, cancel during retry sleep, retry exhaustion fallback, empty+transient precedence, and all-providers-failed reporting.
