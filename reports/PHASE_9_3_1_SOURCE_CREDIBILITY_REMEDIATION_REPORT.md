# Researcher AI — Phase 9.3.1 Source Credibility Remediation Report

- **Workspace:** `C:\AI\resercher-agent`
- **Branch:** `main`
- **Baseline SHA:** `509095081f81889d5c306c62f4d864b062d10b03`
- **Architecture:** Modular single-agent LangGraph workflow (unchanged)
- **Database Migrations:** None required (all new fields have safe defaults inside existing JSON structures)
- **Defaults Preserved:** `default_model = "qwen2.5:7b-instruct"`, `task_execution_timeout_seconds = 300`, DuckDuckGo Lite no-key default

---

## 1. Classification Defects Found & Remediated

| Defect in Phase 9.3 | Root Cause | Fix in Phase 9.3.1 |
|---|---|---|
| `arxiv.org` labeled `peer_reviewed_academic` / `primary` | Preprint server grouped inside `_ACADEMIC_HOSTS` | Separated into `_PREPRINT_HOSTS`; emits `document_type="preprint"`, `peer_review_status="not_peer_reviewed"`, `source_tier="unknown"` |
| `scholar.google.com` labeled academic publisher | Search index grouped inside `_ACADEMIC_HOSTS` | Separated into `_SEARCH_INDEX_HOSTS`; emits `hosting_platform="google_scholar_index"`, `publisher_identity="unknown"`, `document_type="search_index"`, `peer_review_status="unknown"`, `accessible=False` |
| `doi.org` treated as proof of peer review | DOI resolver grouped inside `_ACADEMIC_HOSTS` | Separated into `_DOI_RESOLVER_HOSTS`; emits `hosting_platform="doi_resolver"`, `peer_review_status="unknown"`, `source_tier="unknown"` |
| Systematic reviews / journalism / opinion misclassified | No document-type separation | Added explicit `systematic_review`, `meta_analysis`, `journalism`, `opinion` rules classified as `secondary` |
| Government / unfamiliar methodology domains over-asserted as `primary` | Domain/keyword heuristics forced `primary` | Conservative `source_tier="unknown"` + claim-dependent `evidence_role_note` |
| Accessibility inferred from short failure blacklist | Unknown `status` strings assumed accessible | Explicit `retrieval_state` (`search_result_only`, `snippet_only`, `full_content_retrieved`, `partial_extraction`, `empty_content`, `blocked`, `failed`, `unreachable`, `paywalled`, `unknown`); unknown statuses fail closed (`accessible=False`, `credibility_level="unknown"`) |
| Numeric score ambiguity | No explicit uncalibrated label | Explicit `score_kind = "uncalibrated_heuristic"` (or `"none"` when inaccessible/unknown); NOT a probability or calibrated trust score |

---

## 2. Schema Changes (100% Backward Compatible)

Added safe-default fields to `SourceCredibilityAssessment` in [source_credibility.py](file:///C:/AI/resercher-agent/backend/app/agents/source_credibility.py):
- `hosting_platform: str = "unknown"`
- `publisher_identity: str = "unknown"`
- `document_type: DocumentType = "unknown"`
- `peer_review_status: PeerReviewStatus = "unknown"`
- `retrieval_state: RetrievalState = "unknown"`
- `evidence_role_note: str = ""`
- `score_kind: Literal["uncalibrated_heuristic", "none"] = "none"`

Added `retrieval_state_counts`, `peer_review_counts`, and `score_kind` to `summarize_source_credibility()`. Legacy Phase 9.3 dicts validate cleanly with zero migration (`test_legacy_credibility_dict_backward_compatibility`).

---

## 3. Adversarial Benchmark & Quality Gates

Expanded [credibility_benchmark.py](file:///C:/AI/resercher-agent/backend/app/evaluation/credibility_benchmark.py) to **15 deterministic adversarial source cases** plus syndication, stale freshness, and missing-date checks (`test_phase9_3_source_credibility.py`: `7 passed`).

### Files Changed
- [source_credibility.py](file:///C:/AI/resercher-agent/backend/app/agents/source_credibility.py)
- [credibility_benchmark.py](file:///C:/AI/resercher-agent/backend/app/evaluation/credibility_benchmark.py)
- [test_phase9_3_source_credibility.py](file:///C:/AI/resercher-agent/backend/tests/test_phase9_3_source_credibility.py)
- [PHASE_9_3_1_SOURCE_CREDIBILITY_REMEDIATION_REPORT.md](file:///C:/AI/resercher-agent/reports/PHASE_9_3_1_SOURCE_CREDIBILITY_REMEDIATION_REPORT.md)

### Known Limitations
- Relevance remains deterministic lexical overlap (synonyms/cross-lingual equivalents are not resolved by `assess_source_credibility` alone).
- Corporate publisher ownership independence remains `unknown` (matching `detect_syndicated_sources`).
- Numeric heuristic scores are uncalibrated directional aids, never probabilities.
- Unrelated working-tree files (`reports/PHASE_7_0_7_COMBINED_ENGINEERING_REPORT.md`, `reports/LOCAL_DEPLOYMENT_*.md`) remain untouched.
