# Phase 7.1 — Research Sufficiency & Completion Report

- `sufficient_evidence` requires supported/partial findings, high/medium confidence, and no remaining gaps.
- Budget exhaustion (`max_iterations_reached`, `max_searches_reached`, `no_new_queries`) and `provider_unconfigured` remain explicitly distinguished from `sufficient_evidence`.
- Compiled LangGraph execution (`test_p71_compiled_graph_preserves_diagnostics_and_stop_reason`) preserves `execution_diagnostics`, `stop_reason`, and honest `research_outcome`.
