# Phase 6.0.2 — HTTP Error Semantics Report

- Added optional backward-compatible `http_status: int | None = None` and `retryable: bool = False` to `OllamaHealthResult`, `OllamaRunningModelsResult`, and `OllamaInstalledModelsResult` in `backend/app/integrations/ollama/client.py`.
- Preserved exact HTTP statuses (`400`, `401`, `404`, `429`, `500`, `503`) across `observe_running_models()`, `observe_installed_models()`, `check_health_detailed()`, and `list_running_models(strict=True)`.
- `retryable=True` is preserved for HTTP `429` and `>= 500`, and `False` for other `4xx`.
- Connection errors, timeouts, and partial malformed responses retain `http_status=None` (never fabricated).
