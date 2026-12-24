# Researcher AI — Qwen 3.5 Deep-Mode Recovery Verification Report

- **Workspace:** `C:\AI\resercher-agent`
- **Branch / Starting HEAD:** `main` / `f3d18e79678d908f036b998ca51bdb081f30edca`
- **Default Model (Unchanged):** `qwen2.5:7b-instruct`
- **Active Ollama Store:** `D:\ollama models` (`127.0.0.1:11434`, `v0.40.25`, all 5 models available)
- **Database:** Portable PostgreSQL 16.16 (`127.0.0.1:5433`, Alembic `b2d5f8a1c309 (head)`)
- **Preserved Unrelated Files:** `M reports/PHASE_7_0_7_COMBINED_ENGINEERING_REPORT.md`, `?? reports/LOCAL_DEPLOYMENT_*.md`

---

## 1. JSON Output Safety Audit & Tests

Audited all 5 `OllamaClient.chat()` call sites in `backend/app`:
1. `app/agents/nodes/common.py:298` (`call_llm_json`, `json_mode=True`) — uses `think=False`, `num_predict=1536`, validates via `extract_json_object()` and Pydantic schemas.
2. `app/agents/nodes/common.py:315` (`call_llm_json` single retry, `json_mode=True`) — bounded to at most 1 retry.
3. `app/agents/semantic_reasoning.py:564` — structured reasoning call.
4. `app/integrations/ollama/client.py:693` — lightweight `ping` health check.
5. `app/services/ollama_service.py:160` — non-JSON `test-inference` endpoint (leaves `format`, `think`, and `num_predict` unset).

Expanded [test_ollama_json_options.py](file:///C:/AI/resercher-agent/backend/tests/test_ollama_json_options.py) to **7 passing tests** (`ruff` clean, `0.06s`):
- Valid JSON sets `think=False` and `options.num_predict=1536`.
- Explicit `think` and `num_predict` overrides honored.
- Non-JSON chat leaves `format`, `think`, and `num_predict` unset.
- Large valid JSON payload (40 findings) parses cleanly.
- Truncated JSON is rejected (`ValueError`) and never becomes valid research evidence.
- Empty/whitespace response raises `OllamaEmptyResponseError`.
- Malformed/truncated JSON triggers **exactly 1** bounded retry (`calls == 2`), then raises `ValueError`.

---

## 2. Exact `deep`-Mode Before vs. After Comparison (`qwen3.5:9b`, Persian)

Question: `"معایب و مزایای الگوریتم های تشخیص چهره رو پیدا کن"`
Settings: `model="qwen3.5:9b"`, `depth="deep"`, `max_iterations=2`, `max_searches=12`, `max_sources=20`, `task_timeout=300s`.

| Stage | **BEFORE (`4776933b`, no `num_predict`)** | **AFTER (`8ac60c70`, `num_predict=1536`)** |
|---|---:|---:|
| `intake` | `0.16 s` | `0.09 s` |
| `question_analysis` | `17.5 s` | `13.8 s` |
| `research_planning` | `15.9 s` | `13.1 s` |
| `search` (iter 1) | `6.6 s` | `6.1 s` |
| `source_collection` (iter 1, 20 sources) | `81.3 s` | `64.9 s` |
| **`evidence_extraction` (iter 1, 10 sources)** | **TIMED OUT (`>178.7 s`)** | **`137.2 s` — COMPLETED (`9` findings: `6` supported, `2` unsupported, `1` contradicted)** |
| `claim_verification` | *not reached* | `0.05 s` |
| `evidence_evaluation` | *not reached* | `9.2 s` (`INSUFFICIENT`, `0.07`) |
| `gap_analysis` + `additional_research` | *not reached* | `0.02 s` (`3` follow-up queries) |
| `search` (iter 2, 3 queries) | *not reached* | `3.4 s` |
| `source_collection` (iter 2) | *not reached* | `2.1 s` (`0` new sources) |
| **`evidence_extraction` (iter 2)** | *not reached* | **Hit `300s` global timeout (`50.1 s` elapsed in iter 2)** |
| **Final Status / Stop Reason** | `failed` / `execution_timeout` (`300.2 s`) | `failed` / `execution_timeout` (`300.1 s`) |
| **VRAM (start → end)** | — | `1,480 MiB → 8,328 MiB` (`3,786 MiB` free) |

---

## 3. Honest Assessment & Root Cause of Remaining `deep`-Mode Timeout

1. **Improvement Proven:** Bounding `num_predict=1536` eliminated the runaway `2,673`-token (`52s`) single-call stall and allowed `qwen3.5:9b` to finish **all of Iteration 1** (`9` verified findings, `6` supported) plus Iteration 2 search/collection within `250s`.
2. **Remaining Real Limit:** At `300s` total timeout, **two full iterations** on a local `9B` model exceed the `300s` wall-clock cap on RTX 3060 12GB — especially because Iteration 2 re-entered `evidence_extraction` even when `source_collection` collected **`0` new sources**.
3. **Not Overstated:** We do **not** claim `qwen3.5:9b` `deep` mode passes under the `300s` cap. Under `quick` mode (`6acf487a-81d7-4a9b-93a4-bb64af1768f0`), `qwen3.5:9b` completes cleanly in `63.5s` (`3` sources, `4` findings, report `c8a2ed5a-b2dd-4914-90d7-6f7b1702b53a`).

---

## 4. Five-Model Availability Check

- `GET /api/v1/health`: **`healthy`**
- `GET /api/v1/models`: **`5` models available** (`qwen2.5:7b-instruct` [default unchanged], `dirty:latest`, `mimo:latest`, `ornith:latest`, `qwen3.5:9b`).

---

## 5. Operational Readiness Verdict

- **`qwen2.5:7b-instruct` & quick/standard multi-model (`qwen3.5:9b`, `ornith:latest`, `mimo:latest`, `dirty:latest`):** **OPERATIONAL**.
- **`qwen3.5:9b` `deep` mode at default `300s` timeout:** **CONDITIONALLY LIMITED** (increase `task_execution_timeout_seconds` to `480–600s` in Settings, or skip redundant `evidence_extraction` when Iteration 2 collects `0` new sources).
