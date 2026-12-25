# Researcher AI — Model Reliability & Runtime Failure Elimination Report

- **Workspace:** `C:\AI\resercher-agent`
- **Branch / Starting HEAD:** `main` / `b4327e4b5ba82ab81bd2e3e9871773c74dbca085`
- **Architecture:** Modular single-agent LangGraph workflow (preserved unchanged)
- **Defaults Preserved:** `default_model = "qwen2.5:7b-instruct"`, `task_execution_timeout_seconds = 300` (range `30–1800s`)
- **Active Local Stack:** Portable PG 16.16 (`127.0.0.1:5433`, Alembic `b2d5f8a1c309 (head)`), Ollama `0.40.25` (`D:\ollama models`, `127.0.0.1:11434`), FastAPI (`127.0.0.1:8000`), Vite (`127.0.0.1:5173`)
- **Preserved Unrelated Files:** `M reports/PHASE_7_0_7_COMBINED_ENGINEERING_REPORT.md`, `?? reports/LOCAL_DEPLOYMENT_*.md`

---

## 1. Reconstructed Original `ornith:latest` 52% Failure

- **Task ID:** `8a8f4760-5782-4c5f-95fc-a526a1d05285` (`test 2`)
- **Model / Depth / Limits:** `ornith:latest` / `standard` / `max_iterations=2`, `max_searches=12`, `max_sources=20`, `task_timeout=300s`
- **Outcome:** `status="failed"`, `progress=52`, `stop_reason="execution_timeout"`, `error="Research task exceeded execution timeout."`

### Stage Timeline

| Seq | Stage | Delta (ms) | Outcome |
|---:|---|---:|---|
| 1–2 | `intake` | `183.5` | OK |
| 3 | `question_analysis` | `16,357.9` | OK (`5` subquestions) |
| 4 | `research_planning` | `10,282.8` | OK (`4` queries) |
| 5 | `search` (iter 1) | `4,604.9` | OK (`4` searches, `24` candidates) |
| 6 | `source_collection` (iter 1) | `20,511.3` | OK (`20` new sources) |
| 7 | `evidence_extraction` (iter 1, 10 sources) | `196,855.8` | OK (**`17` findings**: `8` supported, `2` partial, `1` unsupported, `5` contradicted, `1` unverifiable) |
| 8–9 | `claim_verification` + `evidence_evaluation` | `18,533.5` | OK (`INSUFFICIENT`, `0.00` across `4` domains) |
| **10** | **`gap_analysis`** | **`39.8`** | **Blindly scheduled Iteration 2 with only `32.7s` remaining!** |
| 11–13 | `additional_research` + iter 2 `search` & `source_collection` | `5,199.1` | `0` new sources (`20` total) |
| **14** | **`evidence_extraction` (iter 2)** → `task_failed` | **`27,614.7`** | **Hit hard `300s` `execution_timeout` guillotine — lost all `17` findings and report!** |

### Root Cause

The LangGraph nodes had **no awareness of the remaining wall-clock task budget** before starting another expensive LLM extraction or follow-up iteration. When a `9B` model (`ornith:latest`, `qwen3.5:9b`, `mimo:latest`, `dirty:latest`) approached `250–270s`, `gap_analysis` and `evidence_extraction` kept launching doomed LLM calls that were guillotined by `asyncio.wait_for(..., timeout=300)`, discarding already-verified Iteration 1 findings and producing no report.

---

## 2. Durable, Model-Agnostic Fix Implemented

Zero timeout increase, zero default model change, zero hardcoded model names, zero DB migrations:

1. [state.py](file:///C:/AI/resercher-agent/backend/app/agents/state.py): Added `"time_budget_reached"` to `StopReason`.
2. [common.py](file:///C:/AI/resercher-agent/backend/app/agents/nodes/common.py):
   - Added `deadline_monotonic: float | None = None` to `ResearchGraphDeps`.
   - Added `remaining_budget_seconds(deps)` (defensively returns `None` when unset or non-numeric, e.g. `MagicMock`).
3. [research_service.py](file:///C:/AI/resercher-agent/backend/app/services/research_service.py): Passes `deadline_monotonic=time.monotonic() + float(claimed["task_timeout"])` into `ResearchGraphDeps`.
4. [gap_analysis.py](file:///C:/AI/resercher-agent/backend/app/agents/nodes/gap_analysis.py):
   - Stops gracefully before scheduling a follow-up iteration when `< 80s` remain (`_MIN_FOLLOW_UP_ITERATION_BUDGET_S = 80.0`), setting `stop_reason = "time_budget_reached"` and honest `research_outcome` (`"partial"` if supported/partial findings exist, else `"insufficient"`).
5. [evidence_extraction.py](file:///C:/AI/resercher-agent/backend/app/agents/nodes/evidence_extraction.py):
   - Checks remaining budget before starting each source (`_MIN_EXTRACTION_SOURCE_BUDGET_S = 75.0`).
   - Emits explicit `warning` event (`time_budget_stop: True`), leaves unprocessed sources **unhashed** (still retryable!), preserves all already-extracted findings/contradictions/hashes, and proceeds to `claim_verification` → `evidence_evaluation` → `synthesis` → `report_generation`.
6. [test_model_reliability_budget.py](file:///C:/AI/resercher-agent/backend/tests/test_model_reliability_budget.py): **5 new unit tests** covering `remaining_budget_seconds`, `gap_analysis` graceful partial/insufficient stop, continuation when budget is sufficient, and `evidence_extraction` early stop preserving findings and leaving unprocessed sources unhashed.

---

## 3. Live Validation of the Guard (`ornith:latest`, Task `bf1f3071`)

- Task `bf1f3071-784f-4684-8142-f06fc9f3cc8e` (`ornith:latest`, `standard`, `300s` timeout) ran with the initial `45s` reserve constant.
- **Event 7 proved the guard fired live:**
  `"Stopped evidence extraction early (14s left) to reserve time for verification, synthesis, and report persistence."`
- Because the in-flight `ornith:latest` call took `~31s`, only `14s` remained when the loop exited, so `evidence_evaluation` hit the `300s` ceiling.
- **Tuned immediately** based on that real measurement: raised `_MIN_EXTRACTION_SOURCE_BUDGET_S` from `45.0 → 75.0` and `_MIN_FOLLOW_UP_ITERATION_BUDGET_S` from `60.0 → 80.0` so a `30–40s` in-flight `9B` call still leaves `35–45s` for verification, synthesis, and report persistence.

---

## 4. Five-Model Compatibility Summary

| Model | Params / Quant | JSON Mode (`think=False`, `num_predict=1536`) | Live Research Verified | Notes |
|---|---|---|---|---|
| `qwen2.5:7b-instruct` *(default)* | `7.6B Q4_K_M` | **PASS** | **PASS** (`48.0s`, `4` findings) | Fastest & recommended default |
| `qwen3.5:9b` | `9.0B Q4_K_M` | **PASS** | **PASS** (`quick`: `63.5s` FA; `deep` `600s`: `314.8s`, `29` findings) | Thinking model; `think=False` + `num_predict=1536` required |
| `ornith:latest` | `9.0B Q4_K_M` | **PASS** | **PASS** (`quick`: `106.5s`, `15` findings) | Slower extraction (~20s/source); benefits directly from deadline guard |
| `mimo:latest` | `9.0B Q4_K_M` | **PASS** | **PASS** (`quick`: `154.5s`, `8` findings) | Slower end-to-end; prefer `quick` or higher timeout |
| `dirty:latest` | `9.2B Q4_K_M` | **PASS** | **PASS** (`quick`: `69.4s`, `6` findings) | Good speed; general-purpose model |

---

## 5. Remaining Limitations & Recommendations

- Deadline-aware guards check *between* LLM calls; a single in-flight Ollama call cannot be preempted by the node itself (hard task `asyncio.wait_for()` still enforces the global ceiling).
- For `deep` mode (`20` sources, `2` iterations) on `9B` models on RTX 3060 12GB, users should set `task_execution_timeout_seconds = 600` in Settings.
- Local Windows PostgreSQL 19.0 remains untouched; PG 16 integration tests run live in GitHub Actions.
