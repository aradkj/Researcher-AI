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

---

## 6. Deadline Safety Hardening and Final Release Verification

### 6.1 Centralized `DeadlinePolicy` & Remaining-Budget-Aware Per-Call Timeouts

Phase 9.0 replaced scattered per-node reserve constants (`75.0` / `80.0`) with a single frozen `DeadlinePolicy` dataclass and remaining-budget-aware timeout enforcement in [common.py](file:///C:/AI/resercher-agent/backend/app/agents/nodes/common.py):

| Reserve Field | Default (s) | Purpose |
|---|---:|---|
| `follow_up_iteration_reserve_s` | `90.0` | Minimum remaining budget required for `gap_analysis` to schedule another iteration |
| `extraction_source_reserve_s` | `60.0` | Minimum remaining budget required for `evidence_extraction` to begin another source |
| `optional_analysis_reserve_s` | `40.0` | Reserve preserved from extraction/quote-retry/semantic-LLM calls |
| `finalization_reserve_s` | `30.0` | Reserve preserved from optional LLM `evidence_evaluation` |
| `persistence_margin_s` | `10.0` | Reserve preserved from LLM `synthesis` for deterministic report generation & DB commit |
| `min_llm_call_timeout_s` | `5.0` | Floor below which calls skip/fall back instead of firing doomed requests |
| `default_llm_call_timeout_s` | `120.0` | Per-call ceiling when ample budget remains |

Key hardening changes:

1. [client.py](file:///C:/AI/resercher-agent/backend/app/integrations/ollama/client.py): Widened `OllamaClient.chat(..., timeout_seconds: int | float | None = None)` for sub-second precision.
2. [common.py](file:///C:/AI/resercher-agent/backend/app/agents/nodes/common.py): Added `DeadlinePolicy`, `DEFAULT_DEADLINE_POLICY`, `get_deadline_policy()`, `bounded_call_timeout()`, and optional `reserve_s` on `call_llm_json()` (capping both the initial request and the optional JSON-repair retry via `timeout_seconds` + `asyncio.wait_for(..., timeout=call_timeout + 1.0)`).
3. [gap_analysis.py](file:///C:/AI/resercher-agent/backend/app/agents/nodes/gap_analysis.py): Reads `policy.follow_up_iteration_reserve_s` instead of a local constant.
4. [evidence_extraction.py](file:///C:/AI/resercher-agent/backend/app/agents/nodes/evidence_extraction.py): Passes `reserve_s=policy.optional_analysis_reserve_s`, catches `(TimeoutError, OllamaTimeoutError)` to break cleanly leaving unprocessed/timed-out sources unhashed and retryable, and checks `bounded_call_timeout()` before running/counting quote-repair retries (never dropping the extracted finding).
5. [claim_verification.py](file:///C:/AI/resercher-agent/backend/app/agents/nodes/claim_verification.py): Skips remaining optional semantic LLM assessments when `remaining < policy.optional_analysis_reserve_s`, recording them in `budget_skipped_pairs` while preserving deterministic claim verification.
6. [evidence_evaluation.py](file:///C:/AI/resercher-agent/backend/app/agents/nodes/evidence_evaluation.py): Skips or falls back cleanly from optional LLM evaluation on low budget or timeout while preserving deterministic confidence calibration, freshness, independence, and sufficiency.
7. [synthesis.py](file:///C:/AI/resercher-agent/backend/app/agents/nodes/synthesis.py): Added `_build_deterministic_synthesis()` fallback on low budget or timeout, strictly separating verified, contradicted, and unverified findings so `report_generation` always persists a real, non-hallucinated report.

> **Cancellation limitation (honest note):** While `httpx` and `asyncio.wait_for` cancel the client-side wait deterministically when a bounded call hits its deadline, an in-flight HTTP request to Ollama may finish generating server-side briefly after client disconnection.

### 6.2 Adversarial Mocked-Clock Verification

Expanded [test_model_reliability_budget.py](file:///C:/AI/resercher-agent/backend/tests/test_model_reliability_budget.py) to **16 deterministic tests** (`16 passed in 1.24s`), including:
- `DeadlinePolicy` ordering invariants and `remaining_budget_seconds` boundaries.
- `bounded_call_timeout` floor/ceiling/skip semantics.
- `call_llm_json` bounded timeout forwarding, immediate skip on depleted budget, blocked JSON-repair retry after a slow first call, and `asyncio.wait_for` guard against unresponsive clients.
- `gap_analysis` boundary continuation (`90.0s`) and graceful stop (`89.9s`).
- `evidence_extraction` early stop before batch, mid-batch stop leaving unprocessed source unhashed, clean break on `OllamaTimeoutError`, and quote-retry skip preserving the extracted finding (this test caught and fixed an early `continue` defect during implementation).
- `claim_verification` semantic LLM skip under tight budget.
- `evidence_evaluation` skip and timeout fallback preserving deterministic calibration.
- `synthesis` deterministic fallback strictly separating verified, contradicted, and unverified claims.

### 6.3 Live Bounded `ornith:latest` Verification (`300s` Default Timeout)

- **Task ID:** `af5b3b96-bb54-4420-9b5c-fb0ea13603ba` (`standard`, `max_iterations=2`, `max_searches=12`, `max_sources=20`, `default_model` unchanged at `qwen2.5:7b-instruct`, `task_execution_timeout_seconds = 300`)
- **Terminal Outcome:** `status = completed`, `progress = 100`, **`elapsed = 290,889 ms` (`290.9s`)**, `stop_reason = insufficient_evidence`, `research_outcome = partial`, `error = ""`
- **Persisted Report:** `9ab15302-1e4c-4a43-8806-f1287b62a858` (`sources = 20`, `findings = 31`, `confidence_level = insufficient`)
- **Exact Event Evidence (Seq 7–15):**
  - **Seq 7 (`evidence_extraction`, `warning`):** `Bounded extraction call timed out for https://docs.langchain.com/oss/python/langgraph/persistence; stopping extraction to preserve remaining time (38s left) for finalization.`
  - **Seq 8 (`evidence_extraction`, `info`):** `Extracted 31 per-source finding(s) across 10 source(s) (31 unique, 0 duplicate(s) merged, 1 conflict(s) preserved).`
  - **Seq 9 (`claim_verification`, `+0.5s`):** `Verified 31 claim(s): supported=24, partial=4, unsupported=3, contradicted=0, unverifiable=0`
  - **Seq 10 (`evidence_evaluation`, `+8.6s`):** Deterministic calibration + evaluation completed across `5` registrable domains.
  - **Seq 11 (`gap_analysis`, `+0.1s`):** `Proceeding to synthesis (stop_reason=insufficient_evidence).`
  - **Seq 12 (`synthesis`, `+19.9s`):** `Synthesized cross-source research findings.`
  - **Seq 13 (`report_generation`, `+0.3s`):** `Generated structured Markdown, HTML, and JSON reports.`
  - **Seq 15 (`completed`, `+0.4s`):** `Task completed in 290889ms.`

### 6.4 Final Regression Suite Summary

- **Backend `ruff check`:** `All checks passed!`
- **Backend `mypy app`:** `Success: no issues found in 72 source files`
- **Backend `alembic heads`:** `b2d5f8a1c309 (head)`
- **Backend `pytest -m "not live"`:** **`896 passed, 12 skipped, 1 warning in 47.40s`** (`12` PG integration tests skip locally because `TEST_POSTGRES_URL` is unset; they run live in GitHub Actions)
- **Frontend `typecheck`:** PASS (`tsc --noEmit`)
- **Frontend `vitest`:** **`5 passed (5), 31 passed (31)`**
- **Frontend `build`:** PASS (`vite build` in `10.97s`)
- **Runtime Health:** FastAPI healthy, PostgreSQL 16 (`5433`) healthy, Ollama `v0.40.25` healthy (`5` models discovered, default `qwen2.5:7b-instruct`), timeout `300s`.
