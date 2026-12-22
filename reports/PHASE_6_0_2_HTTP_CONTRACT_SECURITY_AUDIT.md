# Phase 6.0.2 — HTTP Contract & Security Audit

- **Verified:** Exact HTTP status (`400`, `401`, `404`, `429`, `500`, `503`) and `retryable` flags (`True` for `429` and `>= 500`, `False` for other `4xx`) survive conversion across `observe_running_models()`, `observe_installed_models()`, `check_health_detailed()` (fixed in A602-01), and `list_running_models(strict=True)`.
- **Verified:** Transport/timeout/partial-malformed errors preserve `http_status=None` (never fabricated).
- **Verified:** Public error messages contain no credentials, headers, stack traces, or raw response bodies.
- **Verified:** Caller-injected `httpx.AsyncClient` instances are never closed by `OllamaClient` (`owns=False`).
