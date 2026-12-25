# Researcher AI — Phase 9.3 Research Accuracy, Source Credibility & Evidence Verification Report

- **Workspace:** `C:\AI\resercher-agent`
- **Branch:** `main`
- **Baseline SHA:** `73703fa6bf3b1f9b0a7a58efe962858968f2289f`
- **Architecture:** Modular single-agent LangGraph research workflow (preserved unchanged)
- **Database Migrations:** None required (new credibility metadata stored backward-compatibly inside existing JSON structures `CollectedSource.credibility` and `report_json.source_credibility_summary`)
- **Defaults Preserved:** `default_model = "qwen2.5:7b-instruct"`, `task_execution_timeout_seconds = 300`, DuckDuckGo Lite no-key default search provider

---

## 1. Architecture Audit & Existing Safeguards Reused

Before implementing Phase 9.3, we audited `research_quality.py`, `source_collection.py`, and `report_service.py`. Researcher AI already contained deterministic helpers for:
- Claim-to-evidence grounding (`verify_claim_against_evidence`), numeric/temporal consistency checks, and clause decomposition.
- Conflict classification (`classify_claim_pair_conflict`, `are_claims_contradictory`) and contradiction grouping.
- Syndication/mirror detection (`detect_syndicated_sources`) and temporal freshness (`detect_temporal_intent`, `evaluate_source_freshness`).
- Confidence calibration (`calibrate_confidence`) and synthesis prose validation (`validate_synthesis_prose`).

**Identified Gap:** Sources lacked a structured, **explainable source credibility & tier assessment** that explicitly distinguishes search-snippet-only entries from retrieved full page content, never blindly trusts `.gov`/`.edu`/`.org`, never auto-rejects unfamiliar primary sources, and keeps missing metadata explicitly `unknown`.

---

## 2. Implementation Summary

### Files Added / Changed
- [source_credibility.py](file:///C:/AI/resercher-agent/backend/app/agents/source_credibility.py):
  - `SourceCredibilityAssessment` (strict Pydantic model, `extra="forbid"`).
  - Supports all **12 source categories** (`peer_reviewed_academic`, `official_government`, `official_standard`, `official_documentation`, `original_dataset_or_repo`, `scientific_institution`, `reputable_journalism`, `expert_analysis`, `industry_publication`, `general_web`, `forum_or_social`, `unknown`), `source_tier` (`primary`, `secondary`, `unknown`), and `credibility_level` (`high`, `moderate`, `low`, `unknown`).
  - Domain suffix alone (`.gov`/`.edu`/`.org`) **never** grants `high` credibility when content is missing or irrelevant.
  - Unfamiliar domains with transparent methodology and citations are recognized as `expert_analysis` (`primary`) and **not** auto-rejected.
  - Snippet-only sources set `snippet_only=True`, emit explicit warnings, and are capped strictly below `high`.
  - Inaccessible/blocked sources remain `credibility_level="unknown"`, `credibility_score=None`, with zero fabricated metadata.
  - `summarize_source_credibility()` aggregates `total_urls`, `unique_domains`, `credibility_counts`, `tier_counts`, `full_content_sources`, `snippet_only_sources`, and `inaccessible_sources`.
- [source_collection.py](file:///C:/AI/resercher-agent/backend/app/agents/nodes/source_collection.py): Attaches `credibility` dict to every newly collected source using `assess_source_credibility()`.
- [report_service.py](file:///C:/AI/resercher-agent/backend/app/services/report_service.py): Persists `report_json["source_credibility_summary"]` via `summarize_source_credibility()`.
- [credibility_benchmark.py](file:///C:/AI/resercher-agent/backend/app/evaluation/credibility_benchmark.py) & [__init__.py](file:///C:/AI/resercher-agent/backend/app/evaluation/__init__.py): Extends the Phase 9.1 evaluation framework with deterministic adversarial cases (irrelevant `.gov`, unfamiliar primary lab, snippet-only doc, inaccessible IEEE paper, missing-date RFC, Persian/English mixed primary doc, mirrored syndication pair, outdated doc freshness check).
- [test_phase9_3_source_credibility.py](file:///C:/AI/resercher-agent/backend/tests/test_phase9_3_source_credibility.py): 6 deterministic unit + integration + adversarial benchmark tests.

---

## 3. Security & Known Limitations

- **Untrusted content isolation:** Preserved existing prompt-injection wrappers (`wrap_untrusted_sources`, `wrap_untrusted_text`), SSRF/DNS protections, URL canonicalization, and secret redaction.
- **No fabricated metadata:** Missing author, publication date, or update date stay explicitly `False`/`unknown`.
- **Known Limitations:**
  - Category and methodology signals are deterministic lexical/domain heuristics, not third-party fact-checking APIs.
  - True corporate ownership independence between distinct publishers remains `unknown` (matching `detect_syndicated_sources`).
  - Relevance scoring uses normalized lexical overlap; semantic similarity requires optional LLM reasoning.
  - No database migration was needed; existing legacy reports remain readable and compute summaries gracefully.
  - Unrelated working-tree files (`reports/PHASE_7_0_7_COMBINED_ENGINEERING_REPORT.md`, `reports/LOCAL_DEPLOYMENT_*.md`) remain untouched.
