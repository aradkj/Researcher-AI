# Researcher AI — Phase 9.3.2.1 Evidence Pipeline Integration & Strict Retrieval Completeness Report

- **Workspace:** `C:\AI\resercher-agent`
- **Branch:** `main`
- **Baseline SHA:** `a8e1cc7d0c3a38118b8f473faf0bcd84d09c462e`
- **Architecture:** Modular single-agent LangGraph workflow (unchanged)
- **Database Migrations:** None required (stored backward-compatibly in `report_json["claim_evidence_roles"]`)
- **Defaults Preserved:** `default_model = "qwen2.5:7b-instruct"`, `task_execution_timeout_seconds = 300`, DuckDuckGo Lite no-key default

---

## 1. Root Causes Fixed

1. **Removed length-based completeness fallback:** Deleted `if len(extracted) >= 120: return "full_content_retrieved"` from `_classify_retrieval_state()` in [source_credibility.py](file:///C:/AI/resercher-agent/backend/app/agents/source_credibility.py). Now `full_content_retrieved` is emitted **strictly** when explicit completeness provenance exists (`content_complete=True` or `extraction_status in {"complete", "completed"}` with `truncated=False`). Long text without completeness metadata fails closed to `partial_extraction` with `extraction_outcome="unknown"`.
2. **Honest `parse_outcome` & `parse_status` handling:** Explicit `parse_status="failed"` maps to `failed` (or `snippet_only` if a snippet remains), and unknown parsing states stay `"unknown"` rather than assuming `"parsed"`.
3. **Peer-review metadata trust boundary:** Added `_TRUSTED_METADATA_SOURCES` allowlist (`crossref`, `pubmed`, `doaj`, `publisher_api`, `orcid`, `openalex`, `curated_benchmark`, `manual_verification`). Bare caller-supplied `source["peer_review_status"]` without trusted `verified_publication_metadata.verification_source` is ignored and remains `unknown` (preprint hosts retain conservative `not_peer_reviewed`).
4. **Real pipeline integration of claim-scoped roles:** Wired `assess_claim_evidence_role()` into `build_structured_report()` in [report_service.py](file:///C:/AI/resercher-agent/backend/app/services/report_service.py) via `_build_claim_evidence_roles()`, persisting `report_json["claim_evidence_roles"]` for every finding paired with its cited source without modifying `verification_status`, `confidence`, or `credibility`.

---

## 2. Files Changed
- [source_credibility.py](file:///C:/AI/resercher-agent/backend/app/agents/source_credibility.py)
- [report_service.py](file:///C:/AI/resercher-agent/backend/app/services/report_service.py)
- [test_phase9_3_2_claim_roles_and_provenance.py](file:///C:/AI/resercher-agent/backend/tests/test_phase9_3_2_claim_roles_and_provenance.py)
- [test_phase9_3_source_credibility.py](file:///C:/AI/resercher-agent/backend/tests/test_phase9_3_source_credibility.py)
- [PHASE_9_3_2_1_EVIDENCE_PIPELINE_INTEGRATION_REPORT.md](file:///C:/AI/resercher-agent/reports/PHASE_9_3_2_1_EVIDENCE_PIPELINE_INTEGRATION_REPORT.md)

## 3. Validation & Known Limitations
- All deterministic tests cover strict completeness (including long unflagged text), parse failures, untrusted peer-review spoofing, trusted metadata, and real `build_structured_report()` pipeline integration emitting distinct roles for the same source across different claims.
- Live internet/LLM tests are kept separate from deterministic CI tests.
- Deterministic lexical role classification remains labeled `role_verification_status="inferred_heuristic"` (not semantic entailment).
- Unrelated working-tree files (`reports/PHASE_7_0_7_COMBINED_ENGINEERING_REPORT.md`, `reports/LOCAL_DEPLOYMENT_*.md`) remain untouched.
