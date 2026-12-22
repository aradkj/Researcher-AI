# Phase 7.0 — Evidence Provenance & Graph Integration Report

## 1. State Schema Extension
Added optional `execution_diagnostics: dict[str, Any]` to `ResearchState` in `backend/app/agents/state.py` (166 statements, **100%** coverage).

## 2. Node Instrumentation & SSE Emission
- **`search_node` (`backend/app/agents/nodes/search.py`, 141 stmts, 97% cover):**
  - Tracks per-query `duration_ms` and `skipped_queries`.
  - Populates `execution_diagnostics["search"]`:
    `planned_count`, `executed_count`, `ok_count`, `empty_count`, `failed_count`, `skipped_count`, `skipped_queries`, `duplicate_hits_skipped`, `unique_canonical_urls`, `unique_registrable_domains`, `fallback_used_count`, `configured_provider`, `actual_providers`, `total_duration_ms`, `coverage_complete`, `partial_execution`.
  - Includes diagnostics in the emitted SSE payload.
- **`source_collection_node` (`backend/app/agents/nodes/source_collection.py`, 92 stmts, 86% cover):**
  - Populates `execution_diagnostics["source_collection"]`:
    `blocked_count`, `blocked_this_batch`, `fetched_count`, `fetch_failed_count`, `empty_count`, `duplicate_sources_skipped`, `skipped_budget_count`, `total_duration_ms`, `partial_acquisition`.
  - Includes diagnostics in the emitted SSE payload.

## 3. Full Compiled Graph Verification
- `test_p7_full_graph_propagates_execution_diagnostics` executes the compiled `build_research_graph()` workflow and verifies `execution_diagnostics` propagates across nodes into the final state.
- `app/agents/graph.py` retains **100%** coverage (48 stmts, 0 miss).
- All existing downstream intelligence modules (`evidence_extraction`, `evidence_evaluation`, `claim_verification`, `synthesis`, `report_generation`) remain backward-compatible and pass all 662 offline tests.
