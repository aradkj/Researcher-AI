# PHASE 5.14 — WAVE 4.9.1: RUNTIME AND INTEGRATION VALIDATION REPORT

**Project:** Researcher AI  
**Baseline HEAD:** `8b16c4c30e5599a5cdf7483988dcc2faa87260b2`  
**Date:** 2026-12-21

## Environment & Service Status

| Check | Status | Details |
|---|---|---|
| PostgreSQL 16 (`127.0.0.1:5432`) | **NOT RUN** | `TCP 5432: False`; `psql` not in `PATH` |
| Ollama (`qwen2.5:7b-instruct`) | **TIMED OUT** | Bounded JSON smoke test (`timeout_seconds=30`) raised `ExternalServiceError: Ollama request timed out after 30s for model 'qwen2.5:7b-instruct'` |
| Live Tavily / Brave Search | **NOT RUN** | No paid API usage authorized |
| Playwright E2E | **NOT RUN** | Not executed in this wave |
| GitHub Actions CLI (`gh`) | **NOT AVAILABLE** | `gh` CLI not installed in `PATH` |
