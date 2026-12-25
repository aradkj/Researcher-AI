# Researcher AI — Phase 8.4 Final Verification & Deep-Mode Validation Report

- **Workspace:** `C:\AI\resercher-agent`
- **Branch / Starting HEAD:** `main` / `c3893de203b071e94f3e37afea7efba50c75d423`
- **Architecture:** Modular single-agent LangGraph research workflow (preserved unchanged)
- **Defaults Preserved:** `default_model = "qwen2.5:7b-instruct"`, `task_execution_timeout_seconds = 300` (range `30–1800s`)
- **Active Local Stack:** Portable PG 16.16 (`127.0.0.1:5433`, Alembic `b2d5f8a1c309 (head)`), Ollama `0.40.25` (`D:\ollama models`, `127.0.0.1:11434`), FastAPI (`127.0.0.1:8000`), Vite (`127.0.0.1:5173`)
- **Preserved Unrelated Files:** `M reports/PHASE_7_0_7_COMBINED_ENGINEERING_REPORT.md`, `?? reports/LOCAL_DEPLOYMENT_*.md`

---

## 1. Independent Audit Findings & Minimal Fixes

Audited [evidence_extraction.py](file:///C:/AI/resercher-agent/backend/app/agents/nodes/evidence_extraction.py) and [state.py](file:///C:/AI/resercher-agent/backend/app/agents/state.py):

1. **Whitespace-only usable filtering (fixed):** Previously `s.get("extracted_content") or s.get("snippet")` treated whitespace-only strings (`"   "`) as usable, wasting slots in `selected_usable[:10]`. Now strips both fields before marking usable.
2. **Within-batch duplicate `(source_id, content_hash)` deduplication (fixed):** Previously two identical source entries in the same pass could both enter `pending_usable` and invoke the LLM twice. Now deduplicated in one combined `if` condition (`extracted_hashes.get(s_id) == s_hash or (s_id, s_hash) in seen_pending_keys`).
3. **Hash recording safety (verified):** Exceptions and Pydantic `ValidationError`s skip recording into `extracted_source_hashes`, keeping failed sources retryable. Cancellation returns early without mutating `extracted_source_hashes`.
4. **16-hex SHA-256 prefix (verified):** Retained for backward compatibility with existing checkpoints; low collision risk for per-task source sets (`N <= 100`).
5. **Snippet fallback isolation (verified):** Hash entries are keyed by `source_id` (`stable_id("src", canonical_url)`), so two distinct URLs sharing a generic snippet never collide.

---

## 2. Real `qwen3.5:9b` Deep-Mode Validation (`task_execution_timeout_seconds = 600`)

- **Question:** `"معایب و مزایای الگوریتم های تشخیص چهره رو پیدا کن"`
- **Settings:** `model="qwen3.5:9b"`, `depth="deep"`, `max_iterations=2`, `max_searches=12`, `max_sources=20`, `effective_timeout=600s` (verified persisted via Settings API; restored to `300s` immediately afterward).
- **Task ID:** `11f73243-ee00-4650-a36c-f0d9b31439ef`
- **Report ID:** `d20cd745-25a6-4b59-8772-c0a2746ae8a3`
- **Status / Stop Reason / Outcome:** **`completed`** / `max_iterations_reached` / `partial`
- **Elapsed Time:** **`314,788 ms`** (`314.8 s` execution; `319.3 s` polling wall clock)
- **Peak GPU VRAM:** **`8,207 MiB`** / `12,288 MiB` (`1,346 → 8,185 MiB`)
- **Searches:** `9 / 9 ok` (`6` initial + `3` follow-up, `0` failed, `53` unique canonical URLs, `31` registrable domains)
- **Sources:** `20` (`15` fetched, `5` fetch_failed, `0` blocked)
- **Findings:** **`29` unique** (`supported=22, partial=5, unsupported=0, contradicted=1, unverifiable=1` across `9` registrable domains)
- **Confidence Calibration:** `INSUFFICIENT (0.05)` (honestly calibrated despite `22/29` supported findings due to contradiction & domain-level criteria)

### Proof That Iteration 2 Skipped Already-Extracted Sources

| Seq | Stage | Delta (ms) | Evidence |
|---:|---|---:|---|
| 1–2 | `intake` | `138.7` | Normalized |
| 3 | `question_analysis` | `15,690.8` | `5` subquestions |
| 4 | `research_planning` | `13,401.9` | `6` initial queries |
| 5 | `search` (iter 1) | `7,705.7` | `6` searches, `36` candidates |
| 6 | `source_collection` (iter 1) | `22,152.1` | `20` new sources (`20` total) |
| **7** | **`evidence_extraction` (iter 1)** | **`97,229.7`** | `19` findings across `10` sources (**`omitted_sources_count: 10`**) |
| 8–9 | `claim_verification` / `evidence_evaluation` | `13,931.7` | `15` supported, `2` partial, `1` contradicted, `1` unverifiable (`4` domains) |
| 10–13 | `gap_analysis` → iter 2 `search` & `source_collection` | `5,343.5` | `3` follow-up queries, `0` new sources (`20` total) |
| **14** | **`evidence_extraction` (iter 2)** | **`112,621.4`** | Skipped sources `#1..#10` via content hash; extracted remaining `10` sources (`10` new findings → **`29` total**, **`omitted_sources_count: 0`**!) |
| 15–16 | `claim_verification` / `evidence_evaluation` | `12,799.7` | `22` supported, `5` partial, `1` contradicted, `1` unverifiable (`9` domains) |
| 17–21 | `gap_analysis` → `synthesis` → `report_generation` → `completed` | `13,847.8` | Report `d20cd745` persisted (`314,788 ms`, monotonic `seqs [1..21]`) |

---

## 3. Verification Matrix

| Check | Status | Details |
|---|---|---|
| Phase 8.4 redundant-extraction tests | **PASS** | `8 / 8 passed in 0.16s` |
| Backend Ruff (`app`, `tests`) | **PASS** | `All checks passed!` |
| Backend Mypy (`app`) | **PASS** | `Success: no issues found in 72 source files` |
| Alembic Single Head | **PASS** | `b2d5f8a1c309 (head)` |
| Backend Offline Pytest | **PASS** | `880 passed, 12 skipped, 1 warning in 48.39s` |
| PostgreSQL 16 Integration (local env) | **SKIPPED** | `12 skipped` locally (`TEST_POSTGRES_URL not set`); executed live on PG 16 in GitHub Actions |
| Frontend Typecheck | **PASS** | `tsc --noEmit` exit 0 |
| Frontend Vitest | **PASS** | `5 files passed, 31 passed (31)` |
| Frontend Production Build | **PASS** | `✓ built in 8.63s` |
| Real Qwen 3.5 Deep Mode (`600s` timeout) | **PASS (partial research outcome)** | Task `11f73243`, Report `d20cd745`, `314.8s`, `20` sources, `29` findings (`22` supported), `peak VRAM 8,207 MiB` |
| Five-Model Discovery & Default | **PASS** | `5` models on `D:\ollama models`; `default_model = "qwen2.5:7b-instruct"` unchanged; `SETTINGS_TIMEOUT=300` restored |
| Playwright E2E Suite | **PASS** | `6 passed (11.9s)` on real Chrome against live PG 16 stack |

---

## 4. Verdict: **`OPERATIONAL — PASS`**

- Redundant-extraction logic is **correct, checkpoint-safe, and verified live** across a full `20`-source, `2`-iteration `qwen3.5:9b` Persian `deep`-mode task (`omitted_sources_count: 10 → 0`, `29` findings, `314.8s`).
- Global defaults remain unchanged (`qwen2.5:7b-instruct`, `300s`). Raising `task_execution_timeout_seconds` to `600` in Settings enables full `deep`-mode runs on local `9B` models.
