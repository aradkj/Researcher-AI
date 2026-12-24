# Phase 8.2 — Timeout Classification and Terminal Diagnostics Report

## 1. Root Cause Fixed

Previously, `finalize_execution_diagnostics()` and `_persist_terminal_state_with_diagnostics()` in [research_service.py](file:///C:/AI/resercher-agent/backend/app/services/research_service.py) defaulted any `final_status == "failed"` with `final_state=None` to `stop_reason = "search_failed"`. As a result, execution timeouts (`asyncio.wait_for` raising `TimeoutError`), Ollama transport failures, and unexpected workflow exceptions were misclassified as search failures.

## 2. Implementation

1. Extended `StopReason` in [state.py](file:///C:/AI/resercher-agent/backend/app/agents/state.py) with explicit backward-compatible literals:
   - `"execution_timeout"`
   - `"model_failed"`
   - `"provider_failed"`
   - `"workflow_failed"`
2. Added `_classify_failure_stop_reason(exc)` in [research_service.py](file:///C:/AI/resercher-agent/backend/app/services/research_service.py):
   - `asyncio.CancelledError` → `"cancelled"`
   - `TimeoutError` → `"execution_timeout"`
   - `OllamaTransportError` / `ExternalServiceError(service="ollama")` → `"model_failed"`
   - `SearchAuthError` / `SearchTransientError` / `ProviderRateLimitError` / search service errors → `"search_failed"`
   - Other `ExternalServiceError` → `"provider_failed"`
   - Any other exception → `"workflow_failed"`
3. Passed explicit `stop_reason` through `finalize_execution_diagnostics()`, `_persist_terminal_state()`, and `_persist_terminal_state_with_diagnostics()`, ensuring REST, SSE, and persisted DB diagnostics are identical.
4. Preserved shielded persistence, rate-limiter metrics, `schema_version = "1.0"`, and idempotent finalization.

## 3. Verification

- New regression suite: [test_phase8_2_timeout_classification.py](file:///C:/AI/resercher-agent/backend/tests/test_phase8_2_timeout_classification.py) (**7 / 7 passed**).
- Updated 2 legacy tests that previously asserted the buggy `"search_failed"` fallback on timeout/generic failure:
  - `test_phase7_0_1_integration_remediation.py::test_p701_persist_terminal_state_preserves_diagnostics_on_failed_exit` → `"workflow_failed"`
  - `test_phase7_0_3_cancellation_and_ordering.py::test_p703_finalize_timeout_and_unexpected_exception_outcomes` → `"execution_timeout"`
- Live proof observed during Phase 8.2 runs:
  - HTTP 503 listing Ollama models → persisted `stop_reason = "model_failed"` (not `"search_failed"`).
  - Missing model `ValueError` → persisted `stop_reason = "workflow_failed"` (not `"search_failed"`).
