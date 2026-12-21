# PHASE 5.12 — WAVE 4.8: LIVE RUNTIME RESEARCH VALIDATION REPORT

**Project:** Researcher AI  
**Baseline HEAD:** `71d3aa4c873453c0c59b6ebdabbf414f222b65de`  
**Date:** 2026-12-21

---

## 1. Discovered Local Runtime Environment

| Component | Detected State | Notes |
|---|---|---|
| OS | Windows 11 (`NT 10.0.22631.0`) | PowerShell 5.1 |
| Python | `Python 3.15.3` | System Python (`backend\.venv` absent) |
| Node.js / npm | `v26.15.0` / `11.21.3` | `npm.cmd` used |
| Ollama Service | **AVAILABLE** | Model detected via `http://127.0.0.1:11434/api/tags`: `qwen2.5:7b-instruct` |
| PostgreSQL 16 | **NOT RUNNING / UNREACHABLE** | `TCP 127.0.0.1:5432` returned `False`; `psql` CLI not in `PATH` |
| Paid Search Keys | Not inspected / not used | Zero paid API calls executed |

---

## 2. Live Runtime Scenario Status

| Check / Scenario | Status | Reason |
|---|---|---|
| Live PostgreSQL 16 persistence & checkpointing | **NOT RUN** | `TCP 5432` unreachable on localhost |
| Live Persian technical research task (Ollama + web search) | **NOT RUN** | No live DB / external search run executed in this wave |
| Live English technical research task (Ollama + web search) | **NOT RUN** | No live DB / external search run executed in this wave |
| Live multi-source version/temporal comparison (Ollama + web search) | **NOT RUN** | No live DB / external search run executed in this wave |
| Live Tavily / Brave API calls | **NOT RUN** | Policy prohibits paid API usage without explicit keys |
| Playwright E2E browser tests | **NOT RUN** | Not executed in this wave |

---

## 3. Summary

Ollama (`qwen2.5:7b-instruct`) is installed and reachable locally, while PostgreSQL (`5432`) is not running in this session. No live external research results are claimed or fabricated. All verification results in this wave are strictly **offline and deterministic** (see `PHASE_5_12_WAVE_4_8_END_TO_END_RESEARCH_RELIABILITY_AND_CLAIM_TRACEABILITY_REPORT.md`).
