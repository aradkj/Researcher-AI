# Phase 6.0.2 — Runtime Validation Report

- **Simulated HTTP Transport (`httpx.MockTransport`):** Verified exact HTTP statuses (`400`, `401`, `404`, `429`, `500`, `503`), `retryable`, and `http_status=None` for `ConnectError`/`ReadTimeout`/partial malformed responses.
- **PostgreSQL 16 (`127.0.0.1:5432`):** Unreachable on this host; isolated SQLite used for service-to-DB tests (explicitly NOT claimed as PostgreSQL validation).
- **Ollama Live:** No inference triggered in Phase 6.0.2 (deterministic transport/DB engineering wave).
- **GitHub Actions CI:** `gh` CLI not installed locally; remote CI for the final pushed SHA must be inspected on GitHub.
