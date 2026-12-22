# Phase 6.0 — Autonomous Research Intelligence Benchmark Report

**Full Backend Suite Command:** `pytest -m "not live" --cov=app --cov-report=term-missing -q`  
**Backend Result:** **`591 passed in 34.21s`**, **90% total coverage** (`7304` stmts, `710` miss)  
**Frontend Result:** `tsc --noEmit` PASS, **`15 passed (15)`** (`10.12s`), `vite build` PASS (`7.37s`)

---

## 1. Honest Test & Module Accounting (No Inflated Counts)

| Module | Actual Pytest Items | Execution Level | Key Coverage | Result |
|---|---|---|---|---|
| `test_phase6_0_research_intelligence_e2e.py` | **12** | `http_integration` (6) + `langgraph_integration` (6) | Partial malformed `/api/ps` & `/api/tags`, strict `list_running_models()`, readiness metadata validity, FA→FA, FA→EN, prompt injection, fabricated URL in synthesis, `provider_unconfigured`, Ollama `ConnectError` | **PASS** |
| `test_wave5_0_4_runtime_boundary_benchmark_v9.py` | **43** *(82 numbered IDs)* | `unit` / `http_integration` / `component` / `langgraph_integration` | Typed HTTPX taxonomy, health/tags/ps, readiness, full retry/cancellation matrix | **PASS** |
| `test_wave5_0_3_*` (3 modules) | **42** | `unit` / `http_integration` / `component` / `langgraph_integration` | Typed transport integrity, HTTP status taxonomy, retry on 429/500 | **PASS** |
| `test_wave5_0_2_multi_evidence_benchmark_v7.py` | **34** *(76 numbered IDs)* | `unit` / `component` / `langgraph_integration` | Multi-evidence resolution, `contested` aggregation, exact accounting (55 > 50 cap), fairness, readiness | **PASS** |
| `test_wave5_0_1_integration_benchmark_v6.py` | **58** *(60 numbered IDs)* | `unit` / `component` / `langgraph_integration` | Real engine wiring, dual verbatim span validation, verbatim intent, sufficiency matrix | **PASS** |
| `test_wave5_0_semantic_benchmark_v5.py` | **48** *(59 numbered IDs)* | `unit` / `component` / `langgraph_integration` | Bilingual semantic reasoning, negation/unit/hedging, contradiction groups | **PASS** |
| `frontend/tests/dashboard.test.tsx` | **15** | `frontend_integration` | Legacy reports, RTL Persian, contested aggregation, incomplete coverage, failure taxonomy tags | **PASS** |

---

## 2. Key Coverage Metrics

- `app/agents/graph.py`: **100%**
- `app/agents/nodes/intake.py`: **100%**
- `app/agents/state.py`: **100%**
- `app/core/exceptions.py`: **99%**
- `app/agents/semantic_reasoning.py`: **96%**
- `app/integrations/ollama/client.py`: **95%**
- `app/agents/nodes/claim_verification.py`: **94%**
- `app/agents/research_quality.py`: **94%**
- `app/services/report_service.py`: **94%**
- `app/agents/nodes/evidence_evaluation.py`: **88%**
- **Total backend:** **90%** (`7304` stmts, `710` miss)
