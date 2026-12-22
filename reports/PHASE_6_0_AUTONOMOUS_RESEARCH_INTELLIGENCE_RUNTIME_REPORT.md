# Phase 6.0 — Autonomous Research Intelligence Runtime Report

**Date:** 2026-12-22  
**Workspace:** `C:\AI\resercher-agent`  
**Branch:** `main`  
**Baseline HEAD:** `9930f0c560acbebf2e3122dcb8fa72ddfa48c3c9`

---

## 1. Live vs Offline Validation Summary

| Check | Mode | Observed Result |
|---|---|---|
| `assess_runtime_readiness("qwen3.5:9b", probe_inference=False)` | **LIVE** (`http://127.0.0.1:11434`) | `state=model_available`, `svc=True`, `inst=True`, `meta_ok=True`, `malformed=0`, `run_status=available`, `run_cnt=0`, `inf_chk=False` |
| Prior Wave 5.0.1 / 5.0.2 live `qwen3.5:9b` runs (referenced, not re-run in Phase 6.0) | **HISTORICAL LIVE** | EN `39.1s`, FA→EN `27.4s`, Conflict `21.8s`, Mixed `contested` `66.7s`, Cache hit `33.3s` |
| Partial malformed `/api/ps` & `/api/tags`, strict `list_running_models()`, full-graph transport errors | **SIMULATED** (`httpx.MockTransport`) | **591 passed**, **90% coverage** |
| PostgreSQL (`127.0.0.1:5432`) | **NOT RUN** | Unreachable in previous host probe (`False`); not modified or reset |
| GitHub Actions CI polling | **NOT RUN locally** | `gh` CLI not installed locally |

---

## 2. Resource & Performance Safeguards

- `semantic_reasoning_enabled=False` opt-in default (avoids unexpected ~22–39s/pair latency on local 9B models).
- `max_retries=0` default (bounded up to `3` with explicit injectable backoff).
- `max_concurrency=1` semaphore on `SemanticReasoningEngine`.
- `semantic_reasoning_max_pairs=12` default global budget with round-robin fairness across findings.
- No automatic model pulling, loading, unloading, or deletion.
