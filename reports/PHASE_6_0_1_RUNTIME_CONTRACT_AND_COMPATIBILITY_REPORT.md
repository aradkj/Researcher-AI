# Phase 6.0.1 — Runtime Contract & Compatibility Report

- `observe_installed_models()` is the single authoritative structured discovery API for `sync_and_get_models_status_async()` and `assess_runtime_readiness()`.
- `list_running_models(strict=True)` (default) raises typed `OllamaTransportError` subclasses for all non-available statuses (`unavailable`, `invalid_response`, `degraded` HTTP 4xx/5xx, `partial_malformed_response`, `protocol_error`, unexpected).
- `list_running_models(strict=False)` remains available as an explicit opt-out for legacy list-returning callers.
- `assess_runtime_readiness()` returns `unknown` (never `model_not_installed`) when a target model is absent from an incomplete inventory; never triggers inference unless `probe_inference=True`.
- No API schema breaking changes; zero new dependencies.
