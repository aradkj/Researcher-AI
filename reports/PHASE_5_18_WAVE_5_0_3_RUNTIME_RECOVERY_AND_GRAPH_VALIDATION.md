# Phase 5.18 — Wave 5.0.3: Runtime Recovery & Graph Validation Report

**Date:** 2026-12-22  
**Workspace:** `C:\AI\resercher-agent`  
**Branch:** `main`  
**Baseline HEAD:** `789a44086132ca73a178c987398185a6d5482172`

---

## 1. Root-Cause Confirmation on Live Host

In Wave 5.0.2, pointing `OllamaClient` at `http://127.0.0.1:19999` produced `fallback_reason="invalid_json_or_schema"`.

In Wave 5.0.3, running the exact same probe revealed the **actual** transport event on this host:

```text
OllamaHTTPError code= http_server_error status= 503 msg= Ollama chat request failed with HTTP 503 for model 'qwen3.5:9b'.
```

And through `claim_verification_node` + `SemanticReasoningEngine`:

```text
LIVE_UNAVAILABLE_FIXED: failed conn_fail= 0 inv= 0 reason= http_server_error
```

A local HTTP proxy intercepts `127.0.0.1:19999` and returns HTTP **503**.
- **Before (Wave 5.0.2):** misclassified as `invalid_json_or_schema`.
- **After (Wave 5.0.3):** accurately classified as `OllamaHTTPError(error_code="http_server_error", http_status=503, retryable=True)` with `invalid_response_failures=0` and `fallback_reason="http_server_error"`.

Meanwhile, true socket `httpx.ConnectError("Connection refused")` is verified end-to-end through `OllamaClient` + `httpx.MockTransport` + compiled `build_research_graph()` to report `status="unavailable"`, `connection_failures=1`, and `fallback_reason="connection_error"`.

---

## 2. Unexecuted Runtime Checks

- **PostgreSQL live persistence / checkpointer:** NOT RUN (`127.0.0.1:5432` unreachable).
- **Automated GitHub Actions CI polling:** NOT RUN locally (`gh` CLI not installed).
- **Live `qwen3.5:9b` repeated calls:** Not re-run in Wave 5.0.3 (already validated live in Wave 5.0.1 and Wave 5.0.2; avoided redundant 9B inference since only exception/taxonomy transport logic changed).
