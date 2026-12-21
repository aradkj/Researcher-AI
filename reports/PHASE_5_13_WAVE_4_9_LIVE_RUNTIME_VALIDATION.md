# PHASE 5.13 — WAVE 4.9: LIVE RUNTIME VALIDATION REPORT

**Project:** Researcher AI  
**Baseline HEAD:** `13e13add7746de2611628903f41542b2bfb3aaf5`  
**Date:** 2026-12-21

## Environment Discovery

| Component | Detected State |
|---|---|
| OS | Windows 11 (`NT 10.0.22631.0`), PowerShell 5.1 |
| Python | `Python 3.15.3` (tests executed with `backend\.venv\Scripts\python.exe`) |
| Node / npm | `v26.15.0` / `11.21.3` |
| Ollama | **AVAILABLE** (`qwen2.5:7b-instruct`) |
| PostgreSQL 16 (`127.0.0.1:5432`) | **NOT RUNNING / UNREACHABLE** (`TCP 5432: False`) |
| `gh` CLI | Not found in `PATH` |

## Live Checks Status

- Live PostgreSQL 16 checkpoint/persistence tests: **NOT RUN** (`TCP 5432: False`)
- Live end-to-end Ollama + external web search runs: **NOT RUN**
- Live Tavily / Brave API calls: **NOT RUN** (no paid API usage authorized)
- Playwright E2E tests: **NOT RUN**
