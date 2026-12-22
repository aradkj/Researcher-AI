# Phase 5.15 — Wave 5.0: Benchmark V5 Results

**Test Module:** `backend/tests/test_wave5_0_semantic_benchmark_v5.py`  
**Execution Command:** `pytest -m "not live" --cov=app --cov-report=term-missing -q` (full suite: `402 passed in 20.84s`, 90% coverage)  
**Network / Live LLM Used in CI Suite:** None (100% deterministic & offline)

---

## 1. Honest Count & Classification Summary

To avoid inflating test counts, this table distinguishes **numbered scenario IDs** from **Pytest test items**:

| Section | Scenario IDs | Pytest Items | Execution Level | Result |
|---|---|---|---|---|
| Research Intent Understanding | `01`–`12` (12 IDs) | 12 parametrized | `unit` | PASS |
| Deterministic Pair Assessments | `13`–`32` (20 IDs) | 20 parametrized | `unit` | PASS |
| Hybrid LLM Validation & Cache | `33`–`34` (2 IDs) | 1 function | `component` | PASS |
| Hallucinated Span Rejection | `35` (1 ID) | 1 function | `component` | PASS |
| Hard-Constraint Override Defense | `36` (1 ID) | 1 function | `component` | PASS |
| LLM Fallbacks (JSON, Timeout, ConnErr) | `37`–`39` (3 IDs) | 3 parametrized | `component` | PASS |
| Unverified Excerpt Never Calls LLM | `40` (1 ID) | 1 function | `component` | PASS |
| Prompt-Injection Boundary Wrapping | `41`–`42` (note: combined in one test asserting both `UNTRUSTED_EVIDENCE_EXCERPT_` & `UNTRUSTED_CLAIM_`) | 1 function | `component` | PASS |
| Cross-Language & Normalization | `43`–`48` (6 IDs) | 1 function | `unit` | PASS |
| Contradiction Groups | `49`–`51` (3 IDs) | 1 function | `unit` | PASS |
| Research Sufficiency Evaluation | `52`–`56` (5 IDs) | 5 parametrized | `unit` | PASS |
| Full Compiled LangGraph Integration | `57`–`59` (3 IDs) | 1 function | `langgraph_integration` | PASS |
| **Total** | **59 numbered IDs (`01`–`59`)** | **48 Pytest items** | `unit` / `component` / `langgraph_integration` | **PASS** |

> Note: The file docstring originally read "62 deterministic bilingual semantic reasoning scenarios"; the actual implemented file contains **59 numbered scenario IDs across 48 Pytest items** (all passing). No unimplemented scenarios are counted here.

---

## 2. Scenario Highlights by Group

### Research Intent (`01`–`12`, `unit`)
- `01_fa_intent` / `02_en_intent`: Persian (`نمی‌کند؟`) & English negation preservation.
- `03_mixed_version`: Mixed Persian-English comparison (`Python 3.11 vs Python 3.12`).
- `04_temporal_current_fa` / `05_temporal_current_en` / `06_temporal_historical`: Temporal scope classification.
- `07_exclusion_en` / `08_exclusion_fa`: Explicit exclusion capture (`without Redis`, `بدون استفاده از Redis`).
- `09_ambiguity_pronoun` / `10_ambiguity_short` / `11_ambiguity_fa_pronoun`: `needs_clarification=True`.
- `12_version_specific`: Product version extraction (`16`).

### Pair Assessments (`13`–`32`, `unit`)
- Direct support (`13`), missing/false/string-`"true"` `excerpt_verified` fail-closed checks (`14`–`16`), empty & irrelevant excerpts (`17`–`18`).
- Polarity, numeric, and bound contradictions (`19`, `20`, `29`, `32`).
- Scope/version/entity/temporal mismatches (`21`–`23`).
- Causal and hedging overclaims in EN & FA (`24`, `25`, `30`).
- Unit mismatches in EN & FA (`26`, `31`).
- Partial overlap (`27`) and direct Persian support (`28`).

### Hybrid LLM, Security & Fallback (`33`–`42`, `component`)
- Valid LLM span acceptance and cache deduplication (`33`–`34`).
- Hallucinated span rejection (`35`, `fallback_reason="span_validation_failed"`).
- Hard deterministic contradiction preserved against LLM override (`36`, `fallback_reason="hard_constraint_enforced"`).
- Invalid JSON, timeout (`"Ollama request timed out"`), and connection refused fallbacks (`37`–`39`).
- Unverified excerpt skips LLM invocation (`40`, `llm.calls == 0`).
- Random-nonce untrusted wrappers applied to both claim and excerpt with bilingual injection payloads (`41`).

### Cross-Language, Contradiction Groups & Sufficiency (`43`–`56`, `unit`)
- Digit normalization (`43`), Persian negation & hedging (`44`–`45`), version diff vs. same-version numeric/negation conflict (`46`–`48`).
- Contradiction groups separating `version_difference` (`apparent_context_difference`) from `numeric` (`unresolved`) (`49`–`51`).
- Sufficiency classification across `insufficient`, `sufficient`, `sufficient_with_limitations`, `partial`, `contradictory` (`52`–`56`).

### Full Compiled LangGraph Integration (`57`–`59`, `langgraph_integration`)
- `57`: Normal run through `build_research_graph()` populates `report_json.research_intent`, `report_json.semantic_reasoning_summary` (`pairs_assessed >= 1`), and `report_json.research_sufficiency`.
- `58`: Contradictory sources produce structured `report_json.contradiction_groups` with `conflict_type == "numeric"`.
- `59`: Unconfigured search provider terminates honestly with `stop_reason == "provider_unconfigured"` and `research_outcome == "failed"`.

---

## 3. Known Coverage Limitations

- All Benchmark V5 runs use deterministic fakes/mocks and do **not** hit live search providers, PostgreSQL, or Ollama.
- Test `44` contains a relaxed disjunction for `افزایش پیدا نکرد` while strictly asserting `پشتیبانی نمی‌شود`.
- Live Ollama (`qwen3.5:9b`) was validated separately in two bounded pair checks (see `PHASE_5_15_WAVE_5_0_LOCAL_LLM_RUNTIME_AND_PERFORMANCE_REPORT.md`).
