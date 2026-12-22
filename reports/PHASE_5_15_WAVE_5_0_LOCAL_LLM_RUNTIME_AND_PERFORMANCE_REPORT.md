# Phase 5.15 — Wave 5.0: Local LLM Runtime & Performance Report

**Date:** 2026-12-22  
**Workspace:** `C:\AI\resercher-agent`  
**Branch:** `main`  
**Baseline HEAD:** `79eef5c27cca3213cb22b443e9eb066bd261d095`

---

## 1. Actually Observed Local Environment

| Component | Observed Value |
|---|---|
| Operating System | Windows 11 (`NT 10.0.22631.0`), PowerShell 5.1 |
| Python (backend venv) | `3.15.3` (`backend\.venv\Scripts\python.exe`) |
| Node.js / npm | `v26.15.0` / `11.21.3` |
| GPU | `NVIDIA GeForce RTX 3060` (`12288 MiB` total, `10661 MiB` free at probe time) |
| Installed Ollama Model | **`qwen3.5:9b`** *(Note: differs from historical docs citing `qwen2.5:7b-instruct`)* |
| PostgreSQL (`127.0.0.1:5432`) | **UNREACHABLE** (`False`) |
| GitHub CLI (`gh`) | **NOT FOUND** in `PATH` |

No models were downloaded, replaced, or reconfigured during Wave 5.0.

---

## 2. Bounded Live Ollama Verification (`qwen3.5:9b`)

Two bounded `SemanticReasoningEngine.assess_pair()` checks were executed against the local Ollama server with a 90-second timeout:

| Test Case | Thermal State | Assessment Source | Relationship | `span_verified` | Fallback Reason | Latency |
|---|---|---|---|---|---|---|
| English claim → English excerpt | Cold start | `hybrid_llm_validated` | `supported` | `True` | `None` | **54,871.5 ms** |
| Persian claim → English excerpt (cross-language) | Warm | `hybrid_llm_validated` | `supported` | `True` | `None` | **32,959.7 ms** |

### Observations
- Both calls returned schema-valid JSON, passed deterministic span verification against the source excerpt, and were classified as `hybrid_llm_validated`.
- Per-pair latency (~33s warm, ~55s cold) is substantial on `qwen3.5:9b`, confirming the architectural decision to keep LLM reasoning **bounded** (`max_concurrency=1`, explicit timeouts, SHA-256 caching, and skipping unverified excerpts).
- For historical comparison: in Wave 4.9.1, a 30s timeout test against `qwen2.5:7b-instruct` timed out. In Wave 5.0, the installed model on this host was `qwen3.5:9b` and both bounded calls succeeded with a 90s timeout.

---

## 3. Scope of Unexecuted Runtime Checks

- **Full Benchmark V5 via live Ollama:** NOT RUN (would be prohibitively slow at ~33s per pair; only 2 bounded checks were executed).
- **Live PostgreSQL / Alembic upgrade / runtime API persistence:** NOT RUN (`127.0.0.1:5432` unreachable).
- **Live search providers (Tavily / Brave / DuckDuckGo) & Playwright E2E:** NOT RUN in Wave 5.0.
- **Automated GitHub Actions CI status polling:** NOT RUN locally (`gh` CLI missing).
