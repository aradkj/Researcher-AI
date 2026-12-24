# Researcher AI — Qwen 3.5 Recovery & Five-Model Operational Readiness Report

- **Workspace:** `C:\AI\resercher-agent`
- **Branch / Starting HEAD:** `main` / `19b6b5a4f504fbdf930aa2b8fb863f381ee06022`
- **Unified Ollama Store:** `D:\ollama models` (`http://127.0.0.1:11434`, `v0.40.25`, single daemon PID `21700`)
- **Database:** Portable PostgreSQL 16.16 (`127.0.0.1:5433`, Alembic `b2d5f8a1c309 (head)`)
- **Default Model (Unchanged):** `qwen2.5:7b-instruct`
- **Preserved Unrelated Files:** `M reports/PHASE_7_0_7_COMBINED_ENGINEERING_REPORT.md`, `?? reports/LOCAL_DEPLOYMENT_*.md`

---

## 1. Exact Original `qwen3.5:9b` Failure Diagnosis

- **Task ID:** `4776933b-4a04-4fe9-954c-8856acd913df`
- **Title / Question:** `computer vision` — `"معایب و مزایای الگوریتم های تشخیص چهره رو پیدا کن"`
- **Settings:** `depth="deep"`, `max_iterations=2`, `max_searches=12`, `max_sources=20`, `task_timeout=300s`
- **Terminal Outcome:** `status="failed"`, `stop_reason="execution_timeout"`, `duration_ms=300,179` (`300.2s`), `error="Research task exceeded execution timeout."`

### Stage Timeline (Reconstructed from Persisted `execution_events`)

| Seq | Stage | Delta (ms) | Outcome |
|---:|---|---:|---|
| 1–2 | `intake` | `156.4` | Validated & normalized |
| 3 | `question_analysis` | `17,500.7` | OK (`5` subquestions, `think=False` worked) |
| 4 | `research_planning` | `15,899.6` | OK (`6` queries) |
| 5 | `search` | `6,606.1` | OK (`6` DuckDuckGo searches, `31` candidates) |
| 6 | `source_collection` | `81,335.0` | OK (`20` new sources collected) |
| 7 | **`evidence_extraction`** → `task_failed` | **`178,665.3`** | **Hit global `300s` timeout** |

### Root Cause (Evidence-Backed)

1. `OllamaClient.chat()` had **no `num_predict` cap** when `json_mode=True`. Ollama server log for task `4776933b` recorded a **single `POST /api/chat` call generating `2,673 tokens` (`51.95s`)** at `52.77 t/s`.
2. `evidence_extraction` processes up to `10` sources sequentially (`_MAX_EXTRACTED_SOURCES = 10`) with up to `3` quote retries per source.
3. In `deep` mode on a 9B local model (RTX 3060 12GB), spending `121.5s` on stages 1–6 left only `178.7s` for `evidence_extraction` — causing a guaranteed `execution_timeout` with unbounded JSON token generation.
4. No Ollama crash, no model compatibility failure, and no silent model fallback occurred.

---

## 2. Minimal Fixes Implemented

1. [client.py](file:///C:/AI/resercher-agent/backend/app/integrations/ollama/client.py):
   - Added optional `num_predict: int | None = None` to `OllamaClient.chat()`.
   - Defaults to `options["num_predict"] = 1536` when `json_mode=True` to prevent runaway `2,500+` token JSON responses from stalling per-source extraction loops (callers may override explicitly).
2. [status.ps1](file:///C:/AI/resercher-agent/scripts/status.ps1):
   - Reads `POSTGRES_PORT` from `.env` (fallback `5432`) instead of hardcoding `5432`, accurately reporting `PostgreSQL 127.0.0.1:5433 RUNNING`.
3. [test_ollama_json_options.py](file:///C:/AI/resercher-agent/backend/tests/test_ollama_json_options.py):
   - Added 2 unit tests verifying default `think=False` + `num_predict=1536` in JSON mode and explicit caller overrides.

---

## 3. Five-Model Live Operational Benchmark (All 5 Completed End-to-End)

Every model was tested sequentially on the live stack (`PostgreSQL 16` at `5433`, `DuckDuckGo Lite`, `research_depth="quick"`, `default_model="qwen2.5:7b-instruct"` unchanged):

| Model | Role / Query | Task ID | Elapsed | Status | Actual Model | Stop Reason / Outcome | Sources | Findings | Report ID |
|---|---|---|---:|---|---|---|---:|---:|---|
| `qwen2.5:7b-instruct` | Default (EN Python 3.13) | `5598a3a3-4a20-4f6f-8de6-bfc4670204cd` | `48.0 s` | **completed** | `qwen2.5:7b-instruct` | `max_searches_reached` / `partial` | `2` | `4` | `4f985abe-2853-4285-ab2b-9d44ffa9e61c` |
| `qwen3.5:9b` | **Recovery (FA Face Recog.)** | `6acf487a-81d7-4a9b-93a4-bb64af1768f0` | **`63.5 s`** | **completed** | `qwen3.5:9b` | `max_iterations_reached` / `partial` | `3` | **`4`** | `c8a2ed5a-b2dd-4914-90d7-6f7b1702b53a` |
| `ornith:latest` | Alt (EN PEP 703) | `e9a4bd9e-ba60-4b44-8127-db6f4b378fa8` | `106.5 s` | **completed** | `ornith:latest` | `max_iterations_reached` / `partial` | `2` | **`15`** | `4d4053dc-f9a0-45a2-9080-5bd4ad49fc58` |
| `mimo:latest` | Alt (EN PEP 703) | `56a68bc3-1e9c-4c58-bb37-aa994f9ac6d4` | `154.5 s` | **completed** | `mimo:latest` | `max_iterations_reached` / `partial` | `2` | **`8`** | `d902a05c-f3c9-4b0b-8476-479684d02da3` |
| `dirty:latest` | Alt (EN PEP 703) | `8af80269-d6f9-4621-8542-f058df7d8a19` | `69.4 s` | **completed** | `dirty:latest` | `max_iterations_reached` / `partial` | `2` | **`6`** | `84ecd84b-ad32-40a9-aa3c-5c43a8d6785c` |

*Note: All 5 models also passed basic inference tests (5.1s–30.6s, peak VRAM 9,517 / 12,288 MiB).*

---

## 4. Startup Script & Operational Readiness Verdict

- `scripts/status.ps1`: **PASS** — accurately reports `Backend API 8000 RUNNING`, `Frontend UI 5173 RUNNING`, `PostgreSQL 5433 RUNNING`, `Ollama API 11434 RUNNING`, all 5 models, and `API Health: healthy`.
- **Verdict:** **`OPERATIONAL — FIVE MODELS READY`** (with practical guidance: for `9B` models like `qwen3.5:9b` and `mimo:latest` on RTX 3060 12GB, prefer `quick` / `standard` depth or increase `task_execution_timeout_seconds` above `300s` when running `deep` with `20` sources).
