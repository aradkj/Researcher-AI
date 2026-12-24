# Researcher AI — Deep Research Iteration Optimization & Qwen 3.5 Report

- **Workspace:** `C:\AI\resercher-agent`
- **Branch / Starting HEAD:** `main` / `f120b4a3e9fc47d95fe3a58f8c75eae250d8ab5c`
- **Default Model (Unchanged):** `qwen2.5:7b-instruct`
- **Default `task_execution_timeout_seconds` (Unchanged):** `300` (user-configurable in Settings: `30–1800s`)
- **Preserved Unrelated Files:** `M reports/PHASE_7_0_7_COMBINED_ENGINEERING_REPORT.md`, `?? reports/LOCAL_DEPLOYMENT_*.md`

---

## 1. Root Cause of Redundant Extraction

In [evidence_extraction.py](file:///C:/AI/resercher-agent/backend/app/agents/nodes/evidence_extraction.py), every iteration previously ran:

```python
selected_usable = usable[:_MAX_EXTRACTED_SOURCES]
```

It never checked whether a source's usable text had already been extracted in an earlier iteration. When Iteration 2 collected `0` new sources (as observed in task `8ac60c70`), the graph unconditionally re-entered `evidence_extraction` and re-ran LLM extraction over the same unchanged `10` sources.

---

## 2. Minimal, Checkpoint-Safe Fix Implemented

1. [state.py](file:///C:/AI/resercher-agent/backend/app/agents/state.py):
   - Added `extracted_source_hashes: dict[str, str]` and `skipped_extraction_sources_count: int` to `ResearchGraphState`.
2. [evidence_extraction.py](file:///C:/AI/resercher-agent/backend/app/agents/nodes/evidence_extraction.py):
   - Added `_source_content_hash(source)` (SHA-256 first 16 hex chars of usable `extracted_content` / `snippet`).
   - Filters `pending_usable` to sources whose `(source_id, content_hash)` is not yet recorded in `extracted_source_hashes`.
   - When all usable sources are already extracted with unchanged content, emits an explicit diagnostic event (`extraction_skipped: True`, `skipped_already_extracted_count: N`) and skips all redundant LLM calls while preserving existing findings, contradictions, verification, and sufficiency evaluation.
   - Genuinely new sources or sources whose text changed are still extracted.
   - Previously `failed` sources are **not** recorded in `extracted_source_hashes`, allowing retries.
   - Zero graph-edge changes; full LangGraph checkpoint compatibility preserved.
3. [test_phase8_4_skip_redundant_extraction.py](file:///C:/AI/resercher-agent/backend/tests/test_phase8_4_skip_redundant_extraction.py):
   - **4 / 4 passed** (`0.06s`): first-iter extract / second-iter skip, new-source-only extraction alongside unchanged source, changed-content re-extraction, and pre-extraction cancellation.

---

## 3. Live `qwen3.5:9b` `deep`-Mode Comparison (`timeout=300s`)

Question: `"معایب و مزایای الگوریتم های تشخیص چهره رو پیدا کن"` (`max_iterations=2`, `max_searches=12`, `max_sources=20`).

| Run | Task ID | Iter 1 Extraction | Iter 1 Findings | Outcome at `300s` |
|---|---|---:|---:|---|
| Before `num_predict` | `4776933b` | TIMED OUT (`>178.7s`) | `0` | `failed` / `execution_timeout` |
| With `num_predict=1536` | `8ac60c70` | `137.2s` | `9` (`6` supported, `1` contradicted) | `failed` / `execution_timeout` in iter 2 |
| With `num_predict=1536` + hash skip | `5c4ca6f9` | `212.2s` | `13` (`12` supported, `1` unsupported) | `failed` / `execution_timeout` during iter 1 `evidence_evaluation` (`7.6s` after `claim_verification`) |

### Honest Architectural Conclusion

- **Redundant-extraction bug is fixed and unit-tested (`4/4 passed`).**
- **Hardware latency reality on RTX 3060 12GB (`qwen3.5:9b`):** Just **Iteration 1 alone** (`question_analysis` `16s` + `research_planning` `15s` + `search` `6.8s` + `20` HTTP fetches `42.3s` + `10` sequential LLM extractions `212.2s`) consumes **`292s`**, leaving almost zero headroom under the default `300s` timeout.
- **Recommended user configuration (without slowing global defaults):**
  - Keep `task_execution_timeout_seconds = 300` as default for `quick`/`standard` and `7B` models.
  - Raise `task_execution_timeout_seconds` to **`600`** in **Settings** when running `deep` mode (`20` sources, `2` iterations) on `9B` local models (`qwen3.5:9b`, `mimo:latest`, `ornith:latest`, `dirty:latest`).

---

## 4. Timeout Configuration & Five-Model Status

- `task_execution_timeout_seconds` is persisted and configurable in Settings (`30–1800s`, default `300s`), enforced via `asyncio.wait_for()`, and surfaced accurately as `stop_reason = "execution_timeout"`.
- All 5 models (`qwen2.5:7b-instruct` [default unchanged], `qwen3.5:9b`, `ornith:latest`, `mimo:latest`, `dirty:latest`) remain live and discoverable on `D:\ollama models`.

## 5. Verdict: **`OPERATIONAL (WITH 9B DEEP-MODE TIMEOUT GUIDANCE)`**
