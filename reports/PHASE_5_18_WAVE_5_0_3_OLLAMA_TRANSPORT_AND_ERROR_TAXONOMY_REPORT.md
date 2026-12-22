# Phase 5.18 — Wave 5.0.3: Ollama Transport Error Taxonomy & Runtime Failure Integrity Report

**Project:** Researcher AI  
**Repository:** `https://github.com/aradkj/Researcher-AI.git`  
**Workspace:** `C:\AI\resercher-agent`  
**Branch:** `main`  
**Baseline HEAD:** `789a44086132ca73a178c987398185a6d5482172` (Wave 5.0.2)  
**Architecture:** Modular single-agent LangGraph research workflow  
**Database Migrations:** None (Alembic single head: `a1c4e9f2b801 (head)`)  
**New Dependencies:** None  
**Final Verdict:** **PASS WITH LIMITATIONS**

---

## 1. Executive Summary

Wave 5.0.3 fixes the Ollama transport exception contract across the full integration boundary (`OllamaClient` → `SemanticReasoningEngine` → `claim_verification_node` → `report_json` → `ReportDetailPage.tsx`).

Previously, `OllamaClient.chat()` wrapped all `httpx` errors in a generic `ExternalServiceError`, and `SemanticReasoningEngine` relied on fragile substring matching — causing real provider/HTTP failures (such as the HTTP 503 observed against `127.0.0.1:19999` on this host) to be misclassified as `invalid_json_or_schema`.

Wave 5.0.3 replaces that with a backward-compatible typed exception hierarchy inheriting from `ExternalServiceError`, typed fallback classification, specific failure counters, bounded opt-in retry support, comprehensive `httpx.MockTransport` unit/graph tests, and safe frontend failure-taxonomy tags.

---

## 2. Typed Exception Hierarchy (`backend/app/core/exceptions.py`)

All new exceptions inherit from `ExternalServiceError` (extended with optional `service`, `http_status`, `retryable`, `timeout_type` fields) so existing callers catching `ExternalServiceError` remain 100% compatible:

- `OllamaTransportError(ExternalServiceError)` (`service="ollama"`)
- `OllamaConnectionError` (`error_code="connection_error"`, `retryable=True`)
- `OllamaTimeoutError` (`error_code="{connect|read|write|pool}_timeout"`, `retryable=True`)
- `OllamaHTTPError` (`error_code="http_client_error" | "http_server_error"`, `http_status`, `retryable=(429 or >=500)`)
- `OllamaInvalidResponseError` (`error_code="invalid_json"`, `retryable=False`)
- `OllamaEmptyResponseError` (`error_code="empty_response"`, `retryable=False`)

All exceptions chain the original cause via `from exc` and omit sensitive headers, tokens, or raw response bodies.

---

## 3. Classification & Counters

`classify_semantic_exception()` in `backend/app/agents/semantic_reasoning.py` maps typed exceptions directly to:
- `connection_error`, `connect_timeout`, `read_timeout`, `write_timeout`, `pool_timeout`
- `http_client_error`, `http_server_error`
- `invalid_json`, `invalid_schema`, `empty_response`
- `span_validation_failed`, `hard_constraint_enforced`
- `unexpected_provider_error`

Specific counters added to `semantic_reasoning_summary` in `backend/app/agents/nodes/claim_verification.py`:
- `connect_timeout_failures`, `read_timeout_failures`, `write_timeout_failures`, `pool_timeout_failures`
- `http_client_failures`, `http_server_failures`, `unexpected_provider_failures`
- Reconciled with existing `timeout_failures`, `connection_failures`, `invalid_response_failures`, `span_validation_failures`, `fallback_count`.

`status="unavailable"` is assigned when all fallbacks are `connection_failures + connect_timeout_failures`; `status="failed"` is assigned for other all-fallback failures (e.g., HTTP 4xx/5xx, read timeout, invalid JSON/schema).

---

## 4. Retry & Cancellation Policy

- `SemanticReasoningEngine` preserves single-attempt default (`max_retries=0`) to avoid latency amplification on local 9B models.
- Optional bounded retry (`max_retries` capped at `3`, injectable `sleep_fn`) retries **only** `retryable=True` failures (connection, timeouts, HTTP 429, HTTP 5xx). Non-retryable HTTP 404, invalid JSON/schema, and hard constraints are never retried.
- `asyncio.CancelledError` always propagates immediately, including during retry backoff sleep.

---

## 5. Changed & Created Files

### Modified
- `backend/app/core/exceptions.py` (typed Ollama transport exception hierarchy)
- `backend/app/integrations/ollama/client.py` (typed wrapping of timeouts, connect/network errors, HTTP status, invalid JSON, empty content)
- `backend/app/agents/semantic_reasoning.py` (`classify_semantic_exception()`, bounded optional retry, typed handling)
- `backend/app/agents/nodes/claim_verification.py` (specific failure counters & reconciled status rules)
- `frontend/src/pages/ReportDetailPage.tsx` (safe failure-taxonomy tags)
- `frontend/tests/dashboard.test.tsx` (Wave 5.0.3 failure taxonomy test)
- `backend/tests/test_wave5_0_semantic_benchmark_v5.py` & `backend/tests/test_wave5_0_1_integration_benchmark_v6.py` (updated expectations for stricter taxonomy)

### Created
- `backend/tests/test_wave5_0_3_ollama_transport_integrity.py`
- `backend/tests/test_wave5_0_3_semantic_failure_graph_integration.py`
- `backend/tests/test_wave5_0_3_transport_failure_benchmark_v8.py`
- `reports/PHASE_5_18_WAVE_5_0_3_OLLAMA_TRANSPORT_AND_ERROR_TAXONOMY_REPORT.md`
- `reports/PHASE_5_18_WAVE_5_0_3_BENCHMARK_V8_RESULTS.md`
- `reports/PHASE_5_18_WAVE_5_0_3_RUNTIME_RECOVERY_AND_GRAPH_VALIDATION.md`

---

## 6. Quality Gates

| Check | Result |
|---|---|
| Backend Ruff (`ruff check app tests`) | **PASS** — `All checks passed!` |
| Backend Mypy (`mypy app`) | **PASS** — `Success: no issues found in 72 source files` |
| Alembic Single Head (`alembic heads`) | **PASS** — `a1c4e9f2b801 (head)` |
| Backend Pytest (offline, `--cov=app`) | **PASS** — **`536 passed in 31.88s`**, **90% total coverage** (`7111` stmts, `706` miss) |
| Key Coverage | `exceptions.py` **98%**, `ollama/client.py` **90%**, `semantic_reasoning.py` **96%**, `claim_verification.py` **93%** |
| Frontend Typecheck / Tests / Build | **PASS** — `tsc` clean, **`15 passed (15)`**, `vite build` (`8.47s`) |
| Live Port `127.0.0.1:19999` Check | **PASS** — accurately reported `OllamaHTTPError(error_code="http_server_error", http_status=503, retryable=True)` (proxy returns 503) |
| PostgreSQL (`127.0.0.1:5432`) | **NOT RUN** (unreachable: `False`) |
| GitHub Actions CI polling (`gh` CLI) | **NOT RUN** locally (`gh` CLI not installed) |

---

## 7. Final Verdict

**PASS WITH LIMITATIONS** — The exact Ollama transport exception contract, typed fallback taxonomy, specific counters, bounded retryability, `httpx.MockTransport` HTTP tests, full compiled LangGraph failure tests, and frontend transparency all passed (`536` backend tests, `90%` coverage, `15` frontend tests). Limitations remain external (unreachable PostgreSQL `5432`, missing local `gh` CLI).
