# Phase 8.3 — Browser-to-Report End-to-End Acceptance

## 1. Real Execution Path Tested

`Playwright Chrome UI (/research) → FastAPI (127.0.0.1:8000) → Research Service → LangGraph → Ollama (qwen2.5:7b-instruct, v0.40.25) → DuckDuckGo Lite → Retrieval/Extraction → Evidence & Attribution → Report Generation → SQLite DB (disposable) → SSE/API → Chrome UI (/tasks/:id & /reports/:id)`

## 2. Observed Results

| Field | Observed Value |
|---|---|
| `task_id` | `b75da001-8394-4ff0-923e-a375e3d8459c` |
| `title` | `Python 3.13 Free-Threaded Mode Overview` |
| `status` | `completed` |
| `model_name` | `qwen2.5:7b-instruct` |
| `search_provider` | `duckduckgo` |
| `stop_reason` | `max_searches_reached` |
| `research_outcome` | `partial` |
| `duration_ms` | `53,947` (`53.9 s`) |
| `report_id` | `8f0f7e17-9f31-42f5-a4dd-a6d08406a3fe` |
| `sources_count` | `2` (both `fetched`, `HTTP 200`, `fetch_failed=0`, `blocked=0`) |
| `findings_count` | `6` |
| `events_count` | `14` (`event_seqs = [1..14]`, strictly monotonic: `true`) |
| Task UI shows `completed` | **PASS** |
| Task UI reload persists title | **PASS** |
| Report UI title visible (initial) | **PASS** |
| Report UI title visible (after reload) | **PASS** |
| Report UI sources & findings sections | **PASS** |
| Report UI export buttons (MD/HTML/JSON) | **PASS** |

## 3. Search & Source Collection Diagnostics

- **Search:** `planned=2, executed=2, ok=2, failed=0, unique_canonical_urls=12, unique_registrable_domains=10, total_duration_ms=2408.6`
- **Source Collection:** `retrieval_attempts=2, fetched=2, extraction_succeeded=2, fetch_failed=0, blocked=0, skipped_budget=10, total_duration_ms=2460.9`
- **Rate Limiter:** `scope="task", acquisition_attempts=2, acquired=2, released=2, wait=0, failed=0`
- **Event Sequence (14/14 monotonic):** `task_started:intake` → `stage_progress:intake` → `question_analysis` → `research_planning` → `search` → `source_collection` → `evidence_extraction` → `claim_verification` → `evidence_evaluation` → `gap_analysis` → `synthesis` → `report_generation` → `completion` → `task_completed:completed`.

## 4. Note on Script Inspection

The first Playwright run stalled only while calling `page.request.get('/api/v1/tasks/{id}/events')` because that endpoint is a keep-alive SSE `text/event-stream`. No application bug occurred; follow-up inspection read the persisted events directly from the disposable SQLite database and verified the report and reload persistence in Chrome.
