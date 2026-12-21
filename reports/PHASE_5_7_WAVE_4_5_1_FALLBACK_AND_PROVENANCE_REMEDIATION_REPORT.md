# PHASE 5.7 — WAVE 4.5.1: SEARCH FALLBACK RUNTIME INTEGRATION, PROVIDER PROVENANCE INTEGRITY & MULTI-QUERY SOURCE ATTRIBUTION REPORT

**Project:** Researcher AI  
**Repository:** `https://github.com/aradkj/Researcher-AI.git`  
**Workspace:** `C:\AI\resercher-agent`  
**Branch:** `main`  
**Baseline HEAD:** `29ae80ce561a64b01b780ed749e0e76542cf937c`  
**Final Local HEAD:** `29ae80ce561a64b01b780ed749e0e76542cf937c` *(no commit or push performed)*  
**Previous CI Baseline:** GitHub Actions run `50513152043` (`completed/success`)  
**Architecture:** Modular single-agent LangGraph research workflow (NOT multi-agent orchestration)  
**Date:** 2026-12-21  
**Final Verdict:** **`PASS`**

---

## 1. Executive Summary

Wave 4.5.1 resolved the four targeted defects identified during independent review of Wave 4.5, using **8 minimal, backward-compatible production edits (`+155 / -38`)** and **1 focused regression test module**, with zero database migrations, zero `.env` edits, zero new dependencies, and zero Git write operations:

1. **Finding 1 — Empty-Result Fallback Runtime Wiring:** Added typed `search_fallback_on_empty: bool = False` (default `False` to preserve backward compatibility and avoid unrequested secondary provider calls/latency) to `Settings`, `SettingsOut`, `SettingsUpdateRequest`, `OVERRIDE_KEYS`, and `research_service.py`, which now explicitly passes `fallback_on_empty` into `build_search_provider()`.
2. **Finding 2 — Actual Per-Query Provider Provenance:** Added `last_provider_used: str = ""` to `FallbackSearchProvider` (reset per query, populated with the provider that actually returned hits) and propagated `configured_provider`, `actual_provider`, and sanitized `provider_attempts` (`provider`, `outcome` only — no API keys/secrets) through `raw_search_results`, `executed_query_metadata`, and SSE event payloads/messages.
3. **Finding 3 — Multi-Query & Multi-Provider Canonical URL Attribution:** Replaced `seen_raw_urls: set[str]` in `search.py` with `raw_by_canon: dict[str, dict[str, Any]]`. Duplicate canonical URLs keep one source record with original title/snippet/provider/query metadata intact while deterministically appending deduplicated `matched_queries`, `matched_providers`, and `query_attributions`, forwarded into `CollectedSource` by `source_collection.py`.
4. **Finding 4 — Persian Technical Token Preservation:** Added `_is_technical_or_numeric_token()` and `_select_prioritized_tokens()` to `_simplify_query()` so Latin technical identifiers, acronyms, version numbers, and ASCII/Persian digits (`PEP 684`, `Python 3.12`, `PostgreSQL 16`, `WAL`, `TLS 1.3`, `۹۹`) are prioritized over trailing generic filler words while preserving original order, Arabic `ي`/`ك` normalization, and zero English-stopword stripping or transliteration.

---

## 2. Baseline & Final Repository State

- **Baseline HEAD:** `29ae80ce561a64b01b780ed749e0e76542cf937c`
- **Final Local HEAD:** `29ae80ce561a64b01b780ed749e0e76542cf937c` (unchanged — no Git writes)
- **Branch:** `main...origin/main`
- **Working Tree (uncommitted):** 8 modified production files, 1 modified Wave 4.5 report (post-commit status note), 1 new test file, 1 new report file.

---

## 3. Exact Changed Files

### Modified Production Files (8 files, `+155 / -38`)

| File | Change Summary |
|---|---|
| `backend/app/core/config.py` | Added `search_fallback_on_empty: bool = False`. |
| `backend/app/schemas/api.py` | Added `search_fallback_on_empty` to `SettingsOut` (`default=False`) and `SettingsUpdateRequest` (`bool \| None = None`). |
| `backend/app/services/settings_service.py` | Added `"search_fallback_on_empty"` to `OVERRIDE_KEYS` and `build_settings_out()`. |
| `backend/app/services/research_service.py` | Resolved `search_fallback_on_empty` into `claimed` and passed `fallback_on_empty=...` into `build_search_provider()`. |
| `backend/app/integrations/search/providers.py` | Added `_is_technical_or_numeric_token()`, `_select_prioritized_tokens()`, and `FallbackSearchProvider.last_provider_used`. |
| `backend/app/agents/state.py` | Added `matched_queries`, `matched_providers`, and `query_attributions` to `CollectedSource`. |
| `backend/app/agents/nodes/search.py` | Preserved multi-query/multi-provider attribution on canonical URL dedupe; emitted accurate `configured_provider`, `actual_provider`, `provider_attempts`, and `actual_providers` in state and SSE payloads. |
| `backend/app/agents/nodes/source_collection.py` | Forwarded `matched_queries`, `matched_providers`, and `query_attributions` into `CollectedSource`. |

### Added / Updated Documentation & Tests

- Added: `backend/tests/test_wave4_5_1_fallback_provenance.py`
- Updated: `reports/PHASE_5_6_WAVE_4_5_PERSIAN_RETRIEVAL_AND_EVIDENCE_QUALITY_REPORT.md` (concise post-commit HEAD/CI addendum on line 8; historical test results untouched)
- Added: `reports/PHASE_5_7_WAVE_4_5_1_FALLBACK_AND_PROVENANCE_REMEDIATION_REPORT.md`

---

## 4. Finding 1 — Runtime Empty-Result Fallback Policy & Trade-Offs

- **Root Cause:** `research_service.py` invoked `build_search_provider()` without `fallback_on_empty`, so empty Tavily/Brave responses never triggered DuckDuckGo fallback even after Wave 4.5 introduced the parameter.
- **Policy Decision:** Keep default `search_fallback_on_empty: bool = False`.
  - When `False` (default): zero extra secondary requests on legitimate empty results, preserving request budget, latency predictability, and Wave 2 compatibility.
  - When `True` (explicitly enabled via runtime setting override or env): empty Tavily/Brave responses fall back to the next configured provider (e.g., DuckDuckGo) within `max_provider_attempts`.
- **Auth & Transient Semantics Preserved:** Transient errors continue falling back; `SearchAuthError` (e.g., HTTP 401) raises immediately without silent swallowing.

---

## 5. Finding 2 — Actual Per-Query Provider Provenance

- `FallbackSearchProvider.last_provider_used` resets to `""` on every `search()` call and is set to `provider.name` only when that provider returns non-empty results.
- `search.py` records:
  - `configured_provider`: `deps.search_provider.name`
  - `actual_provider`: `last_provider_used` (or `hits[0].provider` when non-empty; `""` when empty/error)
  - `provider`: `actual_provider` on `ok`, else `configured_provider`
  - `provider_attempts`: sanitized list of `{"provider": ..., "outcome": ...}` (no credentials or raw exception bodies containing secrets)
- SSE event messages now name `actual_providers` instead of misattributing fallback hits to the primary provider.

---

## 6. Finding 3 — Multi-Query & Multi-Provider Canonical URL Attribution

- Canonical URL duplicates across queries or providers no longer discard discovery provenance.
- One canonical source record is retained per canonical URL with original `title`, `snippet`, `query_used`, and `provider` untouched.
- Deduplicated association fields are updated in place:
  - `matched_queries: list[str]` (case-insensitive dedupe)
  - `matched_providers: list[str]` (case-insensitive dedupe)
  - `query_attributions: list[dict[str, Any]]` (deduped by `(query.lower(), provider.lower())`)
- Re-executing the search node with persisted state (checkpoint resume) does not duplicate associations.
- Distinct URLs from the same registrable domain remain separate records.
- `source_collection.py` forwards all three association fields into `CollectedSource`.

---

## 7. Finding 4 — Persian Technical Token Preservation

- `_simplify_query()` uses two-pass selection via `_select_prioritized_tokens()`:
  1. Pass 1 selects tokens matching technical/identifier/numeric criteria (Latin identifiers, acronyms, version numbers, ASCII or Persian digits).
  2. Pass 2 fills remaining capacity (up to `max(max_words, 6)`) with substantive Persian tokens.
  3. Final output preserves original token order.
- Verified with `PEP 684`, `Python 3.12`, `PostgreSQL 16`, `WAL`, `TLS 1.3`, trailing Persian numeral `۹۹`, and Arabic `ي`/`ك` normalization collision tests.

---

## 8. Regression Tests Added

`backend/tests/test_wave4_5_1_fallback_provenance.py` verifies:
- `Settings().search_fallback_on_empty` default (`False`), `OVERRIDE_KEYS`, `SettingsOut`, `SettingsUpdateRequest`, `build_settings_out()`.
- `build_search_provider()` forwarding of `fallback_on_empty` for Tavily and Brave.
- Tavily empty → DDG (enabled), Brave empty → DDG (enabled), disabled → no secondary call, transient error fallback, auth error immediate raise, `max_provider_attempts` cap.
- `research_service.py` runtime wiring of `search_fallback_on_empty` into `build_search_provider()`.
- Actual provider provenance in `SearchResultItem.provider`, `raw_search_results`, `executed_query_metadata`, and SSE payloads for primary ok, primary empty → secondary ok, primary transient → secondary ok, all empty, and primary auth error.
- Canonical URL dedupe preserving original metadata, `matched_queries`, `matched_providers`, `query_attributions`, distinct URLs on same registrable domain, idempotency on simulated checkpoint resume, and forwarding through `source_collection_node`.
- Persian technical token preservation (`PEP 684`, `Python 3.12`, `PostgreSQL 16`, `WAL`, `TLS 1.3`, `۹۹`) and Arabic `ي`/`ك` normalization.

---

## 9. Validation Results (Actually Executed)

| Check | Command | Result |
|---|---|---|
| Backend Ruff | `ruff check app tests` | **PASS** — `All checks passed!` |
| Backend Mypy | `mypy app` | **PASS** — `Success: no issues found in 71 source files` |
| Alembic Heads | `alembic heads` | **PASS** — `a1c4e9f2b801 (head)` (no schema migration added) |
| Backend Pytest (offline) | `pytest -m "not live" --cov=app --cov-report=term-missing -q` | **PASS** — `196 passed in 17.75s`, **88% total coverage** (`5752` stmts, `670` miss) |
| Frontend Typecheck | `npm.cmd run typecheck` | **PASS** (`tsc --noEmit`, exit 0) |
| Frontend Vitest | `npm.cmd test` | **PASS** — `1 passed (1)`, **`8 passed (8)`** in `19.38s` |
| Frontend Build | `npm.cmd run build` | **PASS** — `tsc -b && vite build`, `✓ built in 8.42s` (exit 0) |

### Environment Notes
- Local Python: `3.15.3` (Windows 11 PowerShell 5.1); CI runs Python `3.12` + Node `22`.
- Not executed in this wave (no live infrastructure required or modified): live PostgreSQL runtime checks, live Ollama generation, live Tavily/Brave API calls (no keys configured), Playwright E2E.

---

## 10. User Data & Report Integrity (`data/reports/*`)

All 6 baseline report artifacts remained byte-for-byte identical after all tests:

| File | Size (Bytes) | SHA-256 | Match Baseline |
|---|---:|---|---|
| `b-tree-vs-gin-indexes-in-postgresql-16-2e5a0202.html` | 10195 | `E3503DDE0E6F6694AE391F3BB49FA6E9C92234E8BA4D7A75FA46F1A5359E919E` | YES |
| `b-tree-vs-gin-indexes-in-postgresql-16-2e5a0202.json` | 26549 | `D90E71BA26189D9BC1C96B95DEAA6E10044E06897215A8985C8B5FAA3F0BC21E` | YES |
| `b-tree-vs-gin-indexes-in-postgresql-16-2e5a0202.md` | 7459 | `53BF38E8FA37B2EB016914AA34B758DF7F82D7141BC8A287A3860DD7DD72CDFA` | YES |
| `b-tree-vs-gin-indexes-in-postgresql-16-77b15309.html` | 4528 | `CCA488647683FD12CFBE1B9DCAA15D5DE3EDFF204EE3008F6D5D914B0D501145` | YES |
| `b-tree-vs-gin-indexes-in-postgresql-16-77b15309.json` | 2208 | `A543DFE5C6F3C12FF1FEFE687DD483E40FB6D11736D8C811BFF4241426C3CD71` | YES |
| `b-tree-vs-gin-indexes-in-postgresql-16-77b15309.md` | 2474 | `09B19604945D6E380ECFDB9DC5AB5F7D3E3BE58E25E34AABCD09F68B1D2929B3` | YES |

---

## 11. Security & Safeguards Preserved

- No secrets or API keys exposed in `provider_attempts`, `executed_query_metadata`, SSE payloads, or logs.
- No SSRF, DNS pinning, TLS validation, redirect-limit, or URL canonicalization protections weakened.
- Wave 4.4.1 authoritative query-origin provenance and Wave 3.1 exact-quote/confidence calibration left intact.
- No database migrations, no `.env` edits, no new dependencies, no Git commit or push.

---

## 12. Remaining Limitations & Recommendations

- `research_service.py` runtime wiring of `search_fallback_on_empty` is verified by unit/source inspection and `build_search_provider()` tests; a live Tavily/Brave-to-DuckDuckGo failover drill remains unexecuted because no paid API keys are configured in this local environment.
- No Wave 4.6 work was started. When ready to publish Wave 4.5.1, run an explicit commit/push workflow after reviewing `git diff`.

---

## 13. Post-Push / Wave 4.5.2 Follow-up Addendum

> [!NOTE]
> Sections 1–12 above record the **original local pre-publication Wave 4.5.1 validation** performed against baseline HEAD `29ae80ce561a64b01b780ed749e0e76542cf937c` (before commit/push). Those historical test results have not been rewritten.

- **Subsequent Wave 4.5.1 Publication:** After the original report was written, Wave 4.5.1 was committed and pushed to `main`.
- **Published Wave 4.5.1 Exact Commit SHA:** `86657b56717bffef25bb314be2faf5c051f58420`
- **Wave 4.5.1 GitHub Actions CI Run:** `50805617849` — `completed/success`
- **Wave 4.5.2 Follow-up Remediation:** Performed locally against published baseline `86657b56717bffef25bb314be2faf5c051f58420` to fix Finding W4.5.2-F01 (`FallbackSearchProvider.search()` returning `[]` when `fallback_on_empty=True` and a later provider fails transiently or the attempt limit truncates the configured chain). See [PHASE_5_8_WAVE_4_5_2_FALLBACK_FAILURE_SEMANTICS_REPORT.md](file:///C:/AI/resercher-agent/reports/PHASE_5_8_WAVE_4_5_2_FALLBACK_FAILURE_SEMANTICS_REPORT.md).
