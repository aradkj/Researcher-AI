# Researcher AI — Phase 9.3.2 Claim-Scoped Evidence Roles & Retrieval Provenance Report

- **Workspace:** `C:\AI\resercher-agent`
- **Branch:** `main`
- **Baseline SHA:** `5c925becac86f3a7c931a9ac0dd2da5153f0c298`
- **Architecture:** Modular single-agent LangGraph workflow (preserved unchanged)
- **Database Migrations:** None required (all new fields carry safe defaults inside existing JSON structures)
- **Defaults Preserved:** `default_model = "qwen2.5:7b-instruct"`, `task_execution_timeout_seconds = 300`, DuckDuckGo Lite no-key default

---

## 1. Three Core Defects Remediated

1. **Peer-review inference from arbitrary page text:** Removed `_EXPLICIT_PEER_REVIEW_RE` / `_EXPLICIT_NOT_PEER_REVIEW_RE` scanning of `title` and body text. Peer-review status now comes **strictly** from `verified_publication_metadata.peer_review_status` or explicit `peer_review_status` metadata (plus conservative `not_peer_reviewed` default for preprint servers such as `arxiv.org`). Arbitrary mentions like *"This article discusses peer-reviewed studies"* now remain `unknown`.
2. **Claim-scoped primary/secondary evidence roles:** Added `ClaimEvidenceRole` and `assess_claim_evidence_role()` in [source_credibility.py](file:///C:/AI/resercher-agent/backend/app/agents/source_credibility.py) so the same document can be `primary` for one claim (e.g., API doc for documented behavior; news report for what was reported; dataset for published measurements; repo for implementation) and `secondary` / `not_primary_for_claim` / `unknown` for another (e.g., independent benchmarks, causal claims, underlying trials).
3. **Retrieval completeness provenance:** Added `RetrievalProvenance` (`http_outcome`, `parse_outcome`, `extraction_outcome`, `extracted_char_count`, `truncated`, `retrieved_at`, `final_retrieval_state`). Explicit `truncated=True`, `extraction_status="partial"`, `extraction_status="failed"`, and `content_complete=True` take strict precedence over raw text length.

---

## 2. Files Changed
- [source_credibility.py](file:///C:/AI/resercher-agent/backend/app/agents/source_credibility.py)
- [test_phase9_3_2_claim_roles_and_provenance.py](file:///C:/AI/resercher-agent/backend/tests/test_phase9_3_2_claim_roles_and_provenance.py) (25 deterministic adversarial cases + legacy compatibility check)
- [PHASE_9_3_2_CLAIM_SCOPED_EVIDENCE_AND_RETRIEVAL_REPORT.md](file:///C:/AI/resercher-agent/reports/PHASE_9_3_2_CLAIM_SCOPED_EVIDENCE_AND_RETRIEVAL_REPORT.md)

## 3. Known Limitations & Preservation
- `assess_claim_evidence_role()` uses deterministic lexical heuristics (`role_verification_status="inferred_heuristic"` or `"unknown"`), never pretending to be semantic entailment.
- Existing source-level `credibility` dicts remain backward compatible with zero migrations.
- Unrelated working-tree files (`reports/PHASE_7_0_7_COMBINED_ENGINEERING_REPORT.md`, `reports/LOCAL_DEPLOYMENT_*.md`) remain untouched.
