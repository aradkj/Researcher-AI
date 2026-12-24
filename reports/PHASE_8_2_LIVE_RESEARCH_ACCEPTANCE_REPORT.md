# Phase 8.2 — Live Research Acceptance Report

## 1. Execution Context

- **Model:** `qwen2.5:7b-instruct` (project default model; exposed by the local `ollama serve` daemon after the prior Ollama desktop process stopped). Note: `qwen3.5:9b` was used for the root-cause probe against the prior Ollama instance, which stored models under a different `OLLAMA_MODELS` directory.
- **Search Provider:** `duckduckgo` (DuckDuckGo Lite live HTTP)
- **Database:** Isolated disposable SQLite database (production/local PostgreSQL untouched)
- **Parameters:** `research_depth="quick"`, `max_iterations=1`, `max_searches=2`, `max_sources=2`, `timeout=300s`
- **Question:** `"What is Python 3.13 free-threaded mode (PEP 703) and what are its main benefits and trade-offs? Give concise cited facts."`

## 2. Result Summary

| Field | Observed Value |
|---|---|
| `task_id` | `aea4430f-bac0-40d1-9c88-c12f39f1ff99` |
| `status` / `exec_status` | `completed` / `completed` |
| `stop_reason` | `max_iterations_reached` |
| `research_outcome` | `partial` |
| `elapsed_ms` | `46,366.2 ms` (`46.4 s`) |
| `sources_count` | `2` (`docs.python.org`, `peps.python.org`) |
| `findings_count` | `5` (`supported=1, partial=2, unsupported=0, contradicted=2, unverifiable=0`) |
| `report_id` | `b211a877-d91b-4595-8c3e-d277a632d3fc` |
| `report_title` | `Python 3.13 Free-Threaded Mode: Analysis` |
| `report_confidence` | `insufficient` (`0.00` — calibrated conservatively due to 2 contradicted findings across 1 registrable domain `python.org`) |
| `events_count` | `14` (`event_seqs = [1..14]`, monotonic: `true`) |
| `diagnostics_schema_version` | `"1.0"` |

## 3. Per-Stage Elapsed Timing

| Seq | Stage | Delta (ms) | Summary |
|---:|---|---:|---|
| 1 | `intake` (`task_started`) | — | Task started |
| 2 | `intake` | `145.5` | Validated and normalized research question |
| 3 | `question_analysis` | `14,852.2` | Decomposed into 4 subquestions |
| 4 | `research_planning` | `1,889.7` | Prepared 2 initial queries |
| 5 | `search` | `2,304.9` | 2 searches via `duckduckgo`, 11 unique canonical URLs (10 registrable domains) |
| 6 | `source_collection` | `2,755.9` | 2/2 fetched & extracted (`fetch_failed=0`, `blocked=0`) |
| 7 | `evidence_extraction` | `14,268.4` | 5 findings extracted (0 duplicates merged, 1 conflict preserved) |
| 8 | `claim_verification` | `25.4` | `supported=1, partial=2, contradicted=2` |
| 9 | `evidence_evaluation` | `3,524.1` | Calibrated `INSUFFICIENT (0.00)` |
| 10 | `gap_analysis` | `49.4` | `stop_reason=max_iterations_reached` |
| 11 | `synthesis` | `6,353.2` | Synthesized cross-source findings |
| 12 | `report_generation` | `47.4` | Generated Markdown, HTML, JSON reports |
| 13 | `completion` | `31.5` | Stopped due to max iterations |
| 14 | `completed` (`task_completed`) | `101.9` | Persisted & completed (`46,310 ms`) |

## 4. Honest Limitation Noted

- Live full-task acceptance **PASSED** with `qwen2.5:7b-instruct` (`46.4s`, real DuckDuckGo Lite, real sources, findings, and report).
- A full multi-stage E2E re-run specifically on `qwen3.5:9b` was not repeated after the prior Ollama desktop process exited and the local `ollama serve` daemon only exposed `qwen2.5:7b-instruct`.
