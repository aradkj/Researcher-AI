# Phase 5.16 — Wave 5.0.1: Benchmark V6 Results

**Test Module:** `backend/tests/test_wave5_0_1_integration_benchmark_v6.py`  
**Full Suite Execution:** `pytest -m "not live" --cov=app --cov-report=term-missing -q` → **`460 passed in 20.54s`**, **90% total coverage**  
**External Boundaries Stubbed:** Ollama HTTP transport & search/fetch only — **never** `SemanticReasoningEngine`.

---

## 1. Honest Count & Execution-Level Breakdown

| Section | Numbered IDs | Pytest Items | Execution Level | Result |
|---|---|---|---|---|
| Full Compiled LangGraph Integration | `01`–`10` (10 IDs) | 10 functions | `langgraph_integration` | **PASS** |
| Verbatim Single-Span Validation | `11`–`21` (11 IDs) | 11 parametrized | `unit` | **PASS** |
| Dual-Span Engine Validation | `22`–`25` (4 IDs) | 4 parametrized | `component` | **PASS** |
| Exact Verbatim Intent Preservation | `26`–`33` (8 IDs) | 8 parametrized | `unit` | **PASS** |
| Intake Node Verbatim Preservation | `34` (1 ID) | 1 function | `component` | **PASS** |
| Research Sufficiency Decision Matrix | `35`–`46` (12 IDs) | 12 parametrized | `unit` | **PASS** |
| Security, Extra-ID, Oversize, Cancellation | `47`–`49` (3 IDs) | 3 functions | `component` | **PASS** |
| Cache Hit Flag & Nonce Isolation | `50`–`52` (3 IDs) | 2 functions | `component` | **PASS** |
| Fail-Closed Unverified Excerpt Skips | `53`–`58` (6 IDs) | 6 parametrized | `component` | **PASS** |
| Sufficiency Contributing Factors | `59`–`60` (2 IDs) | 1 function | `unit` | **PASS** |
| **Total** | **60 numbered IDs (`01`–`60`)** | **58 Pytest items** | `unit` / `component` / `langgraph_integration` | **PASS** |

---

## 2. Full Compiled LangGraph Scenarios Verified (`01`–`10`)

- `01`: Enabled engine invoked via `build_research_graph()`; `status="completed"`, `llm_attempted_count=1`, `llm_assessed_count=1`, `supporting_span_verified=True`.
- `02`: Disabled engine makes zero semantic LLM calls; `status="disabled"`, `fallback_count=0`.
- `03`: Unavailable Ollama (`ConnectionError`) records `status="unavailable"`, `connection_failures=1`, `llm_assessed_count=0`, and propagates `semantic_unavailable` to `research_sufficiency.contributing_factors`.
- `04`: Timeout (`TimeoutError`) records `status="failed"`, `timeout_failures=1`, `llm_assessed_count=0`.
- `05`: Invalid JSON records `status="failed"`, `invalid_response_failures=1`, `llm_assessed_count=0`.
- `06`: Unverified excerpt never invokes semantic LLM (`semantic_calls == 0`).
- `07`: Hard numeric contradiction cannot be overridden to `supported` (`hard_constraint_enforced_count == 1`, finding remains `contradicted`).
- `08`: Cache/accounting invariant verified (`llm_attempted_count + cache_hits == pairs_assessed`, `llm_assessed_count == ollama.semantic_calls`).
- `09`: Empty findings returns `status="not_needed"` with zero LLM calls.
- `10`: Raw Persian/English multiline question with ZWNJ and extra spaces is preserved verbatim in `raw_question` and `research_intent.original_question`, distinct from `normalized_question`.

---

## 3. Initial Failure Caught & Fixed During Execution

- `test_v6_cancellation_propagates_49` initially failed because the fake test transport checked `isinstance(self._semantic_response, Exception)` instead of `BaseException` (in Python 3.8+, `asyncio.CancelledError` inherits from `BaseException`). Production code in `SemanticReasoningEngine` already re-raised `asyncio.CancelledError` cleanly; fixing the test helper yielded **`460 passed in 20.54s`**.

---

## 4. Note on Coverage Scope

- Benchmark V6 is deterministic and offline for CI reliability.
- Live compiled-graph runs with real `OllamaClient` (`qwen3.5:9b`) are documented separately in `PHASE_5_16_WAVE_5_0_1_END_TO_END_RUNTIME_VALIDATION.md`.
