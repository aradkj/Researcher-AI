# Phase 6.0.1 — Runtime Validation Report

- **Live Ollama:** Previously verified reachable (`qwen3.5:9b`, `model_available`, `meta_ok=True`, `malformed=0`, `running_models_status=available`, `running_models_count=0`, `inference_checked=False`). Not redundantly re-probed in Phase 6.0.1.
- **Simulated HTTP Transport (`httpx.MockTransport`):** Verified complete, empty, partial malformed, invalid JSON, missing/non-list `models`, HTTP 404/429/500/503, ConnectError, and ReadTimeout across `/api/tags`, `/api/ps`, `/api/version`, and `assess_runtime_readiness()`.
- **PostgreSQL (`127.0.0.1:5432`):** Unreachable on this host; isolated SQLite used for DB persistence unit tests (explicitly **not** claimed as PostgreSQL validation).
- **GitHub Actions CI:** `gh` CLI not installed locally; remote CI for the final pushed commit must be inspected on GitHub.
