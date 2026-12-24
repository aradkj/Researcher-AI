# Phase 7.1 — Search-to-Intelligence Integration Report

- Verified SSRF-blocked sources (`127.0.0.1`, `169.254.169.254`) are counted in `blocked_count`, never consume `active_sources_count`, and never trigger retrieval attempts (`test_p71_blocked_ssrf_sources_never_counted_as_active_evidence`).
- Verified compiled `build_research_graph()` preserves `schema_version: "1.0"` envelope (`search`, `source_collection`, `terminal`), `stop_reason`, and `research_outcome`.
