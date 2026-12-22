# Phase 5.16 — Wave 5.0.1: End-to-End Runtime Validation Report

**Date:** 2026-12-22  
**Workspace:** `C:\AI\resercher-agent`  
**Branch:** `main`  
**Baseline HEAD:** `e75d19c4b47a4d3c62213dd29372f7c14ca503d2`

---

## 1. Local Environment Probe

| Component | Observed Value |
|---|---|
| Operating System | Windows 11 (`NT 10.0.22631.0`), PowerShell 5.1 |
| Python (backend venv) | `3.15.3` (`backend\.venv\Scripts\python.exe`) |
| Ollama Model Installed | **`qwen3.5:9b`** (`http://127.0.0.1:11434/api/tags`) |
| PostgreSQL (`127.0.0.1:5432`) | **UNREACHABLE** (`PG_5432=False`) |
| GitHub CLI (`gh`) | **NOT INSTALLED** (`GH_CLI=False`) |

---

## 2. Live Compiled LangGraph Validation (`qwen3.5:9b`, 90s timeout)

Each case ran through the **real compiled `build_research_graph(deps)`** executing `intake` → `question_analysis` → `research_planning` → `search` → `source_collection` → `evidence_extraction` → **`claim_verification` (`SemanticReasoningEngine` + live `OllamaClient`)** → `evidence_evaluation` → `gap_analysis` → `synthesis` → `report_generation` → `completion`.

Only non-semantic pipeline prompts and search/fetch were stubbed so the live Ollama call exercised the real production `SemanticReasoningEngine` integration inside the compiled graph.

| Case | Status | `llm` | `fallback` | `hard_constraint` | `relationship` | `assessment_source` | `supporting_span_verified` | `contradicting_span_verified` | `fallback_reason` | Total Latency |
|---|---|---|---|---|---|---|---|---|---|---|
| `LIVE_GRAPH_EN` | `completed` | `1` | `0` | `0` | `supported` | `hybrid_llm_validated` | **`True`** | `False` | `None` | **39,086.0 ms** |
| `LIVE_GRAPH_FA_EN` | `completed` | `1` | `0` | `0` | `supported` | `hybrid_llm_validated` | **`True`** | `False` | `None` | **27,412.6 ms** |
| `LIVE_GRAPH_CONFLICT` | `completed` | `1` | `0` | `0` | `contradicted` | `hybrid_llm_validated` | `False` | **`True`** | `None` | **21,780.8 ms** |

### Key Observations
- All 3 live compiled-graph runs invoked the real `SemanticReasoningEngine`, received schema-valid JSON from `qwen3.5:9b`, passed strict verbatim span validation (no Unicode/ZWNJ/whitespace cheating), and recorded accurate execution-derived metrics in `report_json.semantic_reasoning_summary`.
- Notably, `LIVE_GRAPH_CONFLICT` (`"Overhead is 90%."` vs `"Overhead is 10%."`) was independently classified as `contradicted` by `qwen3.5:9b` with a verbatim verified contradicting span (`con_v=True`) in **21.8s**.
- Latency ranged from **21.8s to 39.1s** per graph execution, validating keeping `semantic_reasoning_enabled=False` by default and keeping `max_concurrency=1` and bounded `max_pairs=12`.

---

## 3. Unexecuted Runtime Checks

- **PostgreSQL live persistence / checkpointer / Alembic upgrade:** NOT RUN (`127.0.0.1:5432` unreachable).
- **Live web search providers (Tavily / Brave / DuckDuckGo) & Playwright browser E2E:** NOT RUN.
- **Automated GitHub Actions CI status polling:** NOT RUN locally (`gh` CLI missing).
