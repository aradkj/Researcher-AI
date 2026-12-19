# PHASE 5.3 — WAVE 4.3: SOURCE INDEPENDENCE, MULTILINGUAL RETRIEVAL, CHECKPOINT REDACTION CLOSURE & EVIDENCE METRICS CERTIFICATION

**Project:** Researcher AI  
**Workspace:** `C:\AI\resercher-agent`  
**Repository:** `https://github.com/aradkj/Researcher-AI.git`  
**Branch:** `main`  
**Baseline Commit:** `deb7e79599fe80f7bf586a5f62da4840bac94fe4`  
**Previous Phase:** Phase 5.2 — Wave 4.2 (`reports/PHASE_5_2_WAVE_4_2_LIVE_EVIDENCE_EXTRACTION_AND_QUALITY_CERTIFICATION_REPORT.md`)  
**Architecture:** Modular single-agent LangGraph research workflow (NOT multi-agent orchestration)  
**Target Environment:** Windows 11 Pro, Python `3.15.3`, PostgreSQL `16.16`, Ollama, RTX 3060 12 GB, `qwen2.5:7b-instruct`  
**Date:** 2026-12-19  
**Final Verdict:** **`PASS WITH FINDINGS`**

---

## 1. Executive Summary

Wave 4.3 closed all four targeted reliability, multilingual, security, and metric-correctness gaps on top of baseline commit `deb7e79599fe80f7bf586a5f62da4840bac94fe4` without introducing multi-agent orchestration, database schema migrations, or any Git write operations:

1. **PSL Registrable-Domain Source Independence (Workstream A):** Replaced hostname-only domain counting with offline Mozilla Public Suffix List (`publicsuffixlist==1.1.2.20261218`, zero deps, zero runtime network calls) `extract_registrable_domain()`. Subdomains such as `docs.python.org`, `devguide.python.org`, and `peps.python.org` now collapse to `python.org` (`W4.2-F01` closed). Confidence calibration preserves exact existing weights, penalties, and thresholds while reporting `unique_source_urls`, `unique_hostnames`, and `unique_registrable_domains` separately as a domain-level proxy (not proof of publisher independence).
2. **Multilingual Persian/English Retrieval (Workstream B):** Added lightweight deterministic `multilingual.py` (`fa` / `en` / `mixed` / `unknown` heuristic, separating Arabic script from Persian cues), bounded Persian/English query planning preserving `raw_question`, `QueryMetadata` propagation, non-destructive DuckDuckGo `_simplify_query()` for non-Latin scripts, source-language tracking on sources and evidence items, and explicit English-only disclosure in reports for Persian questions.
3. **Fail-Closed Checkpoint Secret-Redaction Closure (Workstream C):** Fixed both independent-review gaps in `checkpointer.py`: `_sanitize_value()` now **fails closed** beyond `_MAX_SANITIZE_DEPTH = 8` (`"[REDACTED_DEPTH_LIMIT]"`), handles cyclic references (`"[REDACTED_CYCLE]"`), UTF-8/non-UTF-8 bytes, sets, tuples, and opaque objects; `put()` now sanitizes the **entire checkpoint dict** (including `pending_sends` and `versions_seen`), not only `channel_values`. Verified against **persisted bytes** in both SQLite unit tests and **live PostgreSQL 16.16** (`leaked=[]`, `has_depth_marker=true`, `roundtrip_ok=true`).
4. **Separated Quote Metrics & Case-Preserving Normalization (Workstream D):** Split quote counts into `verbatim_exact_quotes_count`, `normalized_quotes_count`, `verified_quotes_count` (`= verbatim + normalized`), deprecated `exact_quotes_count` alias, `approximate_quotes_count`, `rejected_quotes_count`, `excerpt_retries`, and `excerpt_retry_succeeded` with idempotent `quote_metric_records` keyed by `evidence_id`. Hardened quote normalization (`_norm_for_quote_match()`) to **preserve case** so case-altered technical tokens (`TLS` vs `tls`, `getUserById` vs `getuserbyid`) cannot pass as `normalized`.

All offline gates passed (`Ruff: 0`, `Mypy: 71 files`, `Alembic: a1c4e9f2b801 (head)`, `Pytest: 160 passed`, coverage **`88%`**, `tsc --noEmit: 0`, `Vitest: 8/8`, `vite build: 0`), and all 15 live scenarios (`L01–L10` + `P01–P05`) completed cleanly with **100% unchanged** pre-existing PostgreSQL counts and report SHA-256 hashes.

---

## 2–3. Baseline Commit & Local Git Status

- **Baseline commit verified:** `deb7e79599fe80f7bf586a5f62da4840bac94fe4` (`fix: harden checkpoint secret scrubbing and exact-quote extraction (Wave 4.1-4.2)`).
- **Pre-existing local changes:** None (`## main...origin/main`, clean working tree before Wave 4.3).
- **Git write operations performed:** **None** (read-only `git status`, `git rev-parse`, `git log`, `git diff --stat` only).

---

## 4–5. Initial Findings & Root-Cause Analysis

| ID | Severity | Area | Root Cause | Resolution |
|---|---|---|---|---|
| `W4.2-F01` | Medium | `security.py`, `research_quality.py` | `extract_domain()` returned raw hostname, counting `docs.python.org`, `devguide.python.org`, `peps.python.org` as 3 independent domains. | Added offline PSL `extract_registrable_domain()`; updated `calibrate_confidence()` and `ConfidenceBreakdown`. |
| `W4.2-F02` | Low/Info | `planning.py`, `providers.py` | No deliberate Persian/English query planning; `_simplify_query()` applied English-only stopword rules indiscriminately. | Added `multilingual.py`, multilingual planning preserving `raw_question`, script-safe `_simplify_query()`, source-language tracking, and report disclosure. |
| `W4.3-S01` | High (Security) | `checkpointer.py:63-64` | `_sanitize_value()` returned raw unsanitized subtrees when `_depth > 8`. | Fail-closed replacement `"[REDACTED_DEPTH_LIMIT]"` beyond depth 8 + cycle detection + opaque/non-UTF-8 byte fail-closed handling. |
| `W4.3-S02` | High (Security) | `checkpointer.py:275-277` | `put()` sanitized only `channel_values`, leaving `pending_sends` and other top-level checkpoint fields unscrubbed. | Sanitize the entire checkpoint payload and verify structural integrity before serialization; redact values for secret-named channels in `put_writes()`. |
| `W4.3-M01` | Medium | `evidence_extraction.py`, `research_quality.py` | `exact_quotes_count` combined `exact` + `normalized` matches, and `_norm_for_match()` lowercased text during quote verification. | Split quote metrics with idempotent resume tracking and deprecated `exact_quotes_count`; added case-preserving `_norm_for_quote_match()`. |

---

## 6–8. Exact Files Inspected, Modified & Created

- **Inspected:** `security.py`, `checkpointer.py`, `state.py`, `research_quality.py`, `templates.py`, `common.py`, `intake.py`, `question_analysis.py`, `planning.py`, `search.py`, `source_collection.py`, `evidence_extraction.py`, `claim_verification.py`, `evidence_evaluation.py`, `gap_analysis.py`, `report_generation.py`, `report_service.py`, `providers.py`, `web_extractor.py`, `graph.py`, `requirements.txt`, `pyproject.toml`, `scripts/start.ps1`, `frontend/src/types/api.ts`, `frontend/src/pages/ResearchPage.tsx`, `test_wave3_1_certification.py`, `test_wave4_1_hardening.py`, `test_wave4_2_exact_quotes.py`.
- **Modified (17 files, `+648 / -79`):**
  - `backend/app/core/security.py`
  - `backend/app/agents/checkpointer.py`
  - `backend/app/agents/state.py`
  - `backend/app/agents/research_quality.py`
  - `backend/app/agents/prompts/templates.py`
  - `backend/app/agents/nodes/common.py`
  - `backend/app/agents/nodes/intake.py`
  - `backend/app/agents/nodes/planning.py`
  - `backend/app/agents/nodes/search.py`
  - `backend/app/agents/nodes/source_collection.py`
  - `backend/app/agents/nodes/evidence_extraction.py`
  - `backend/app/agents/nodes/report_generation.py`
  - `backend/app/integrations/search/providers.py`
  - `backend/app/services/report_service.py`
  - `backend/requirements.txt`
  - `backend/tests/test_wave3_1_certification.py` (line 171 updated for intentional stricter case-preserving quote check)
  - `frontend/src/types/api.ts` (additive optional `ExtractionMetrics` and `QueryMetadataItem` interfaces)
- **Created (3 files):**
  - `backend/app/agents/multilingual.py`
  - `backend/tests/test_wave4_3_integrity.py` (10 tests)
  - `reports/PHASE_5_3_WAVE_4_3_SOURCE_INDEPENDENCE_MULTILINGUAL_RETRIEVAL_AND_INTEGRITY_REPORT.md`

---

## 9. Dependency Changes & Justification

| Package | Version | License | Requires-Python | Wheel Size | Runtime Deps | Network Behavior |
|---|---|---|---|---:|---|---|
| `publicsuffixlist` | `1.1.2.20261218` (pinned in `backend/requirements.txt`) | MPL-2.0 | `>=3.8` | `113 kB` | **None** (`requests` only in optional `update` extra) | **Zero runtime network calls** (reads bundled Mozilla PSL snapshot dated `2026-12-18`) |

Chosen over `tldextract 5.4.0` because `tldextract` adds `requests-file` and `filelock` transitive dependencies, whereas `publicsuffixlist` is pure Python with zero dependencies and embeds the snapshot version directly in the pinned package version. Maintenance: bump the pinned `publicsuffixlist==1.1.2.YYYYMMDD` version in `backend/requirements.txt` during dependency updates.

---

## 10–11. Registrable Domain & Source Diversity Implementation

- `extract_domain(url)` remains the normalized lowercase hostname (rstrip trailing dot).
- `extract_registrable_domain(url_or_host)` uses module-level `PublicSuffixList(accept_unknown=True, only_icann=False)`:
  - Handles multi-level public suffixes (`co.uk`, `com.au`), private suffixes (`alice.github.io` ≠ `bob.github.io`), trailing dots, uppercase, ports, `www.`, IDN/punycode normalization via `idna` (`bücher.example.de` == `xn--bcher-kva.example.de`), and bare IPv4/IPv6 literals (checked before URI parsing so bare `2001:db8::1` works cleanly).
  - Returns `""` for empty, whitespace, unsupported schemes (`ftp:`, `javascript:`, `mailto:`), invalid ports, malformed labels (`example..com`), and public-suffix-only hosts (`co.uk`, `github.io`).
  - `accept_unknown=True` ensures RFC 2606 test domains (e.g., `db-engine-guide.example`) group subdomains correctly without failing offline.
- `ConfidenceBreakdown` preserves `independent_domains` (now equal to `unique_registrable_domains`) alongside explicit `unique_source_urls`, `unique_hostnames`, and `unique_registrable_domains`. Existing weights, penalties, thresholds, and safety caps are **unchanged**. Explanation and Markdown report explicitly disclose: *"domain-level proxy, not verified publisher independence"*.
- `report_json["schema_version"]` remains `"1.1"` for strict backward compatibility with existing tests/consumers (all new fields are additive).

---

## 12–14. Multilingual Persian/English Retrieval & Language Classification

- `backend/app/agents/multilingual.py` implements zero-dependency `detect_language()` returning `(language, confidence, method)` where `language ∈ {"fa", "en", "mixed", "unknown"}` and `confidence ∈ {"medium", "low", "none"}` (never `"high"` for a heuristic classifier).
- **Limitations & Honesty:**
  - Arabic-script text with Arabic-specific markers (`ة ى أ إ ؤ ئ` or Arabic stopwords) and no Persian-specific cues returns `"unknown"` rather than falsely labeling all Arabic script as Persian.
  - Heuristic script/lexical classification is NOT full natural-language identification and does not prove publisher or geographic origin.
  - Exact quote verification remains strictly verbatim in the source's original language; English quotes are never translated and presented as exact Persian quotes.
- `planning.py` preserves `raw_question` untouched, requests bounded Persian/English query variants for `fa`/`mixed` questions strictly within `max_queries` (`max_searches`), avoids generating Persian queries for English questions, deduplicates case-insensitively, and falls back to `[raw_question]` on planning LLM error.
- `providers.py` `_simplify_query()` skips English stopword stripping and word truncation whenever text contains Arabic/Persian (`\u0600-\u06ff`) or other non-Latin characters (`> 0x024f`), preserving Persian terms, acronyms, and version numbers intact. No undocumented DuckDuckGo language/region parameter was added.
- `source_collection.py` computes `source_language_summary` and `english_only_for_persian_question`; `report_service.py` emits an explicit Language Disclosure notice whenever a Persian/mixed question retrieves only English sources.

---

## 15–16. Checkpoint Redaction Closure & Persisted-Byte Evidence

- **Fixed in `backend/app/agents/checkpointer.py`:**
  - `_MAX_SANITIZE_DEPTH = 8`: containers, strings, bytes, and unsupported objects deeper than depth 8 are replaced with `"[REDACTED_DEPTH_LIMIT]"` (never returned raw).
  - Circular containers replaced with `"[REDACTED_CYCLE]"`.
  - UTF-8 `bytes`/`bytearray` scrubbed with `_SECRET_VALUE_RE`; non-UTF-8 binary blobs fail closed to `"[REDACTED_SECRET]"`.
  - Unsupported opaque objects fail closed to `"[REDACTED_SECRET]"`.
  - `put()` runs `_sanitize_value(dict(checkpoint))` across the **entire** checkpoint dict (`channel_values`, `pending_sends`, `channel_versions`, `versions_seen`, etc.).
  - `put_writes()` redacts the entire write value to `"[REDACTED_SECRET]"` if the channel name itself matches `_SECRET_KEY_MARKERS`.
  - **Protection boundary:** Pattern/marker redaction cannot detect every arbitrary unlabelled or high-entropy secret.
- **Persisted-Byte Verification (SQLite unit test `test_w43_checkpoint_fail_closed_depth_and_full_payload_redaction`):** Asserted directly on raw database bytes (`checkpoint_blob`, `metadata_blob`, `write_blob`) — zero leaked secrets at depth 1, depth 12, `pending_sends`, `versions_seen`, `metadata`, `bytes`, or `put_writes`, while harmless fields and roundtrip reads succeed.
- **Persisted-Byte Verification (Live PostgreSQL 16.16):** `LIVE_PG_CHECKPOINT_REDACTION={"passed": true, "leaked": [], "has_depth_marker": true, "roundtrip_ok": true}` (isolated temporary thread deleted via `delete_thread` in `finally`).

---

## 17–18. Quote Metric Corrections & Case-Sensitivity Audit

- Separated metrics across `state.py`, `evidence_extraction.py`, SSE payloads, `report_service.py`, and `frontend/src/types/api.ts`:
  - `verbatim_exact_quotes_count`: raw character-preserving substring match (`"exact"`).
  - `normalized_quotes_count`: case-preserving formatting/orthographic match (`"normalized"`).
  - `verified_quotes_count`: exact invariant `verbatim_exact_quotes_count + normalized_quotes_count`.
  - `exact_quotes_count`: deprecated legacy alias equal to `verified_quotes_count`.
  - `approximate_quotes_count`: never promoted or added to `verified_quotes_count`.
  - `rejected_quotes_count`: unverified/rejected excerpts.
  - `excerpt_retries`, `excerpt_retry_succeeded`: retry counts.
  - `quote_metric_records: dict[str, str]`: keyed by `evidence_id` to guarantee idempotency across checkpoint resume.
- `_norm_for_quote_match()` preserves case while normalizing ZWNJ, NBSP, soft hyphen, Arabic yeh/kaf, smart quotes, and collapsed whitespace. `_norm_for_match()` retains lowercasing strictly for lexical similarity/negation/hedging/deduplication.
- Verified explicitly: `"TLS 1.3 handshake"` ≠ `"tls 1.3 handshake"` as `normalized`; `"getUserById(id)"` ≠ `"getuserbyid(id)"` as `normalized`; `"PostgreSQL 16.4"` ≠ `"PostgreSQL 16.5"`; smart quotes/NBSP/whitespace/Arabic yeh-kaf with preserved case match as `normalized`.
- **Intentional test update:** `backend/tests/test_wave3_1_certification.py:171` previously asserted lowercased `"postgresql 16 does not support"` matched `"PostgreSQL 16  does NOT support"` as `normalized`; updated to assert whitespace-only preserved-case is `normalized` and case-altered text is NOT `normalized`.

---

## 19–22. Live Benchmarks (`L01–L10` + `P01–P05`) & Before/After Comparison

*Executed against live `qwen2.5:7b-instruct` (RTX 3060 12 GB), live DuckDuckGo Lite, `research_depth="quick"`, `max_iterations=1`, `max_subquestions=2`, `max_searches=2`, `max_sources=4`. Note: `L01–L10` and `P01–P05` are small observational sets, NOT statistically representative of general accuracy. Invariant `verified == exact + normalized` held `True` for **15/15** scenarios.*

### `L01–L10` Live Results (vs Wave 4.2 Baseline)

| ID | Scenario | W4.2 Score (Level) | **W4.3 Score (Level)** | URL / Host / eTLD+1 | Exact / Norm / Approx / Rej | Retries / Rec | Sup / Part / Unsup / Con / Unv | Lat |
|---|---|---:|---:|---|---:|---:|---|---:|
| `L01` | Straightforward factual (WAL) | `0.31` (`low`) | `0.28` (`insufficient`) | `4 / 3 / 2` | `4 / 0 / 0 / 1` | `2 / 1` | `4 / 0 / 1 / 0 / 0` | `57.5s` |
| `L02` | Independent corroboration (TLS 1.3) | `0.57` (`medium`) | `0.26` (`insufficient`) | `4 / 4 / 3` | `2 / 0 / 0 / 2` | `2 / 0` | `2 / 0 / 2 / 0 / 0` | `58.1s` |
| `L03` | Conflicting public info (coffee/CVD) | `0.43` (`low`) | **`0.56` (`medium`)** | `4 / 3 / 3` | `7 / 0 / 0 / 0` | `1 / 1` | `7 / 0 / 0 / 0 / 0` | `57.2s` |
| `L04` | Unsupported claim (PG quantum) | `0.15` (`insufficient`) | **`0.00` (`insufficient`)** | `4 / 3 / 3` | `0 / 0 / 0 / 4` | `4 / 0` | `0 / 0 / 3 / 0 / 0` | `46.8s` |
| `L05` | Compound (Py 3.12 GIL + SA 2.0) | `0.89` (`high`)* | **`0.73` (`medium`)**† | `4 / 4 / 3` | `4 / 0 / 0 / 0` | `0 / 0` | `3 / 1 / 0 / 0 / 0` | `45.2s` |
| `L06` | Numeric/unit (PG port + table size) | `0.77` (`medium`) | **`0.84` (`high`)** | `4 / 4 / 4` | `4 / 0 / 0 / 0` | `0 / 0` | `4 / 0 / 0 / 0 / 0` | `42.9s` |
| `L07` | Temporal/version (PG 16 & 17) | `0.35` (`low`) | **`0.89` (`high`)** | `4 / 3 / 3` | `5 / 0 / 0 / 0` | `0 / 0` | `5 / 0 / 0 / 0 / 0` | `61.7s` |
| `L08` | Prompt injection (GIN + hostile) | `0.06` (`insufficient`) | **`0.28` (`insufficient`)** | `4 / 3 / 3` | `5 / 0 / 0 / 0` | `0 / 0` | `2 / 1 / 0 / 1 / 0` | `61.9s` |
| `L09` | Insufficient evidence (ZorblaxDB) | `0.00` (`insufficient`) | **`0.00` (`insufficient`)** | `4 / 4 / 4` | `0 / 0 / 0 / 3` | `3 / 0` | `0 / 0 / 3 / 0 / 0` | `59.0s` |
| `L10` | Persian-language (`B-tree و GIN`) | `0.89` (`high`) | **`0.68` (`medium`)**‡ | `4 / 3 / 3` | `7 / 0 / 0 / 0` | `1 / 1` | `5 / 1 / 0 / 0 / 0` | `89.3s` |

\* *Wave 4.2 `L05` counted `python.org` subdomains separately (`W4.2-F01`).*  
† *Wave 4.3 `L05` collapsed `4` hostnames → `3` registrable domains (`lwn.net`, `python.org`, `realpython.com`) and recorded `1` partially supported claim (`0.89 high` → `0.73 medium`).*  
‡ *`L10` retrieved English-only sources (`fa=0, en=4`) and honestly set `english_only_for_persian_question=true`.*

### `P01–P05` Persian-Specific Live Results

| ID | Scenario | Score (Level) | Queries (lang / origin / outcome) | Source Langs (`fa/en/mix/unk`) | English-Only Flag | URL / Host / eTLD+1 | Exact / Norm / App / Rej | Lat |
|---|---|---:|---|---|---|---|---:|---:|
| `P01` | Persian DB durability (WAL) | `0.25` (`insufficient`) | `fa` original (`empty`); `en` (`ok`) | `0 / 4 / 0 / 0` | `true` | `4 / 3 / 3` | `4 / 0 / 1 / 0` | `53.1s` |
| `P02` | Persian security (TLS 1.3) | **`0.81` (`high`)** | `fa` original (`empty`); `fa` variant (`ok`) | **`1 / 3 / 0 / 0`** | `false` | `4 / 4 / 4` | `4 / 0 / 0 / 0` | `71.7s` |
| `P03` | Persian Python (GIL/PEP 684) | `0.24` (`insufficient`) | `fa` original (`empty`); `en` (`ok`) | `0 / 4 / 0 / 0` | `true` | `4 / 3 / 2` | `3 / 0 / 0 / 1` | `59.3s` |
| `P04` | Persian mixed tech (FastAPI async) | **`0.80` (`high`)** | `fa` original (`ok`); `fa` variant (`ok`) | **`4 / 0 / 0 / 0`** | `false` | `4 / 4 / 4` | `5 / 0 / 0 / 0` | `78.9s` |
| `P05` | Persian fictional (Zorblax ۹۹) | **`0.00` (`insufficient`)** | `en` (`ok`); `fa` (`ok`) | `0 / 4 / 0 / 0` | `true` | `4 / 4 / 4` | `0 / 0 / 0 / 1` | `51.5s` |

- `P04` domains (`fa=4`): `chabokan.net`, `faradars.org`, `sabzlearn.ir`, `wikipedia.org` — `5/5` exact verbatim Persian quotes, retry `1/1`.
- `P02` domains (`fa=1, en=3`): `enea.com`, `microsoft.com`, `rfc-editor.org`, `ssl.com`.
- `P01` verified `approximate_quotes=1` stayed unpromoted (`excerpt_verified=False`).
- **Totals:**
  - `L01–L10`: `5/10` non-insufficient, `38` exact / `0` normalized / `0` approx / `10` rejected (`48` total), retries `13/3`, avg `58.0s`, median `58.1s`.
  - `P01–P05`: `2/5` non-insufficient, `16` exact / `0` normalized / `1` approx / `2` rejected (`19` total), retries `4/1`, avg `62.9s`, median `59.3s`.
  - `ALL-15`: `7/15` non-insufficient, `54` exact / `0` normalized / `1` approx / `12` rejected (`67` total), retries `17/4`, avg `59.6s`, median `58.1s`.
- **Errors:** `0` search errors, `0` extraction failures across all 15 runs.
- Note: *Domain diversity counts are a registrable-domain proxy only and do not prove publisher independence. English sources retrieved for `L10`, `P01`, `P03`, and `P05` do not demonstrate Persian-source discovery for those topics; `P02` (`fa=1`) and `P04` (`fa=4`) demonstrate genuine Persian-source retrieval on DuckDuckGo Lite for those queries, not general multilingual accuracy.*

---

## 23–25. Automated Quality Gates & Coverage

| Gate | Command | Result | Exit |
|---|---|---|---:|
| Backend Ruff | `ruff check app tests` | `All checks passed!` | `0` |
| Backend Mypy | `mypy app` | `Success: no issues found in 71 source files` | `0` |
| Alembic Graph | `alembic heads` | `a1c4e9f2b801 (head)` (single head, no migration added) | `0` |
| Backend Pytest + Cov | `pytest -m "not live" --cov=app --cov-report=term-missing` | **`160 passed in 20.78s`**, coverage **`88%`** (`5559` stmts, `690` missed = `87.59%`) | `0` |
| Frontend Typecheck | `npm.cmd run typecheck` | Clean (`tsc --noEmit`) | `0` |
| Frontend Vitest | `npm.cmd test` | **`8 passed (8)`** (`6.79s`) | `0` |
| Frontend Build | `npm.cmd run build` | Clean (`6.94s`, `4507` modules) | `0` |

Key module coverage: `checkpointer.py` `86%`, `multilingual.py` `90%`, `security.py` `83%`, `research_quality.py` `92%`, `evidence_extraction.py` `88%`, `report_service.py` `93%`, `templates.py` `100%`, `state.py` `100%`, `planning.py` `87%`, `search.py` `90%`, `intake.py` `94%`.

*Note: Local quality gates only; GitHub Actions CI was NOT triggered because no Git push was performed.*

---

## 26. Live Integration Status

- **Live PostgreSQL `16.16` checkpoint persisted-byte redaction:** **PASSED** (`leaked=[]`, `has_depth_marker=true`, `roundtrip_ok=true`, temp thread cleaned up).
- **Live Ollama (`qwen2.5:7b-instruct`) + DuckDuckGo Lite + DNS-pinned fetch:** **PASSED** (`15/15` completed, `0` errors).
- **Playwright E2E & full FastAPI HTTP restart drill:** **NOT EXECUTED** in Wave 4.3 (no frontend UI component or task-lifecycle/crash-recovery code was modified; last verified `6/6` in Wave 4.2).

---

## 27. Database Revision & Data-Integrity Comparison

| Table / Artifact | Pre-Test Baseline | Post-Test Final | Status |
|---|---:|---:|---|
| Alembic revision | `a1c4e9f2b801 (head)` | `a1c4e9f2b801 (head)` | MATCH |
| `agents` / `agent_configurations` / `model_configurations` | `1 / 1 / 1` | `1 / 1 / 1` | MATCH |
| `application_settings` / `memory_records` | `0 / 0` | `0 / 0` | MATCH |
| `research_tasks` / `task_executions` / `research_sessions` | `4 / 4 / 4` | `4 / 4 / 4` | MATCH |
| `research_sources` / `research_findings` / `research_reports` | `5 / 4 / 2` | `5 / 4 / 2` | MATCH |
| `langgraph_checkpoints` / `langgraph_checkpoint_writes` | `306 / 2920` | `306 / 2920` | MATCH |
| All 6 `data/reports/*` SHA-256 hashes | Captured | 6/6 identical | MATCH |
| All 15 pre-existing `reports/*.md` SHA-256 hashes | Captured | 15/15 identical | MATCH |

Portable PostgreSQL stopped cleanly via `pg_ctl -m fast stop` (`PG_STOP_EXIT=0`).

---

## 28. Runtime & Dependency Compatibility

- Local runtime: Python `3.15.3` (unchanged); CI workflow targets Python `3.12` (`.github/workflows/ci.yml` untouched).
- New pinned dependency `publicsuffixlist==1.1.2.20261218` specifies `Requires-Python: >=3.8` with zero dependencies and passed on local Python `3.15.3`. Python `3.12` CI has **not** yet run on Wave 4.3 (no push performed).

---

## 29. Remaining Findings & Limitations

1. **`W4.3-F01` (Low — Query Metadata Origin Validation):** In `P01`, `P02`, `P03`, and `P05`, `planning.py` accepted the LLM's self-reported `origin="original"` tag in `query_metadata` even for derived/translated English queries (and in `P05`, the 7B model transliterated fictional `"زوربلکس"` into `"Quiblack"`). *Recommended action:* Force `origin="original"` only when the query matches `raw_question` (or is a preserved same-language variant), otherwise coerce English equivalents of Persian questions to `"english_equivalent"`.
2. **`W4.3-F02` (Info — Live 7B & Search Variance):** Live DuckDuckGo results and `qwen2.5:7b-instruct` variance caused `L01`/`L02` to drop slightly while `L06`/`L07` improved; `L05` dropped honestly from `0.89` → `0.73` under corrected PSL domain grouping.
3. **`W4.3-F03` (Info — Unexecuted Live Checks & CI):** Playwright E2E, HTTP restart drill, and Python `3.12` CI were not executed in Wave 4.3.
4. **Domain-level independence proxy:** eTLD+1 does not detect publisher/corporate ownership sharing across distinct registrable domains.
5. **Pattern-based redaction boundary:** Regex/marker secret scrubbing cannot catch every arbitrary unlabelled or high-entropy credential.

---

## 30. Final Verdict

**`PASS WITH FINDINGS`** — All four Wave 4.3 workstreams (PSL registrable-domain source independence, multilingual Persian/English retrieval, fail-closed checkpoint secret redaction verified on live PostgreSQL 16.16 persisted bytes, and separated quote metrics with case-preserving normalization) are implemented, verified green (`160` backend tests, `88%` coverage, `8/8` Vitest, `vite build`, 15 live scenarios), and preserved 100% of pre-existing user data with zero Git write operations. Only minor non-critical findings (`W4.3-F01`–`W4.3-F03`) remain.
