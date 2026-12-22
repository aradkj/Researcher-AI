# Phase 5.17 — Wave 5.0.2: Runtime & Accounting Validation Report

**Date:** 2026-12-22  
**Workspace:** `C:\AI\resercher-agent`  
**Branch:** `main`  
**Baseline HEAD:** `6f9c2bed38d8866d31035a1e77eeafc415b17f51`

---

## 1. Local Environment

| Component | Observed Value |
|---|---|
| Operating System | Windows 11 (`NT 10.0.22631.0`), PowerShell 5.1 |
| Python (backend venv) | `3.15.3` |
| Ollama Model Installed | **`qwen3.5:9b`** (`http://127.0.0.1:11434`) |
| PostgreSQL (`127.0.0.1:5432`) | **UNREACHABLE** (`False`) |
| GitHub CLI (`gh`) | **NOT INSTALLED** (`False`) |

---

## 2. Live Ollama (`qwen3.5:9b`) Multi-Evidence & Accounting Checks

| Case | Execution Path | Status | Assessed | LLM | Cache Hits | Fallback | Aggregate / Result | Latency |
|---|---|---|---|---|---|---|---|---|
| `LIVE_MIXED` | `claim_verification_node` + live `OllamaClient` (`qwen3.5:9b`, 2 sources: supporting + contradicting) | `completed` | `2` | `2` | `0` | `0` | **`agg=contested`**, `sup=1`, `con=1` | **66,658.0 ms** |
| `LIVE_UNAVAILABLE` | Full `build_research_graph()` + closed port `127.0.0.1:19999` | `failed` | `1` | `0` | `0` | `1` | `readiness=ready`, `conn_fail=0` (`invalid_json_or_schema` fallback) | **1,208.4 ms** |
| `LIVE_CACHE` | `claim_verification_node` + live `OllamaClient` (`qwen3.5:9b`, 2 findings sharing 1 verified pair) | `completed` | `2` | **`1`** | **`1`** | `0` | Exact cache reuse proven live | **33,342.1 ms** |

### Observation on `LIVE_UNAVAILABLE`
When pointing `OllamaClient` at an unreachable port (`127.0.0.1:19999`), the workflow failed safe with `llm=0`, `fb=1`, `status="failed"`. However, the wrapped exception emitted by `OllamaClient` did not match the `"connection refused"` / `ConnectionError` heuristic inside `SemanticReasoningEngine`, so `fallback_reason` was logged as `invalid_json_or_schema` (`conn_fail=0`). This is documented honestly as a minor taxonomy follow-up (does not allow false semantic success).

---

## 3. Exact Accounting Verification (Offline Benchmark V7)

- **55 eligible pairs (`max_pairs=60`, `_MAX_STORED_ASSESSMENTS=50`):**
  - `eligible_pairs = 55`
  - `pairs_assessed = 55`
  - `llm_attempted_count = 55`
  - `llm_assessed_count = 55`
  - `assessments_total_count = 55`
  - `assessments_stored_count = 50`
  - `assessments_omitted_count = 5`
  - `status = "completed"`
- **Budgets `1`, `12`, `40`, `50`:** all reconciled `pairs_assessed + budget_skipped_pairs == total_pairs` exactly.
- **Missing model name with empty findings:** `status="unavailable"`, `readiness="missing_model_name"` (never `not_needed`).

---

## 4. Unexecuted Checks

- **PostgreSQL live persistence / checkpointer:** NOT RUN (`127.0.0.1:5432` unreachable).
- **Automated GitHub Actions CI status polling:** NOT RUN locally (`gh` CLI not installed).
