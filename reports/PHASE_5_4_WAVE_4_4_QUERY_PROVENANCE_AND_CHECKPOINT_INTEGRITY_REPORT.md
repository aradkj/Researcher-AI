# PHASE 5.4 — WAVE 4.4: QUERY PROVENANCE VALIDATION, PERSIAN ORIGINAL-QUERY PRESERVATION, CHECKPOINT KEY REDACTION & RELEASE CERTIFICATION

**Project:** Researcher AI  
**Repository:** `https://github.com/aradkj/Researcher-AI.git`  
**Workspace:** `C:\AI\resercher-agent`  
**Branch:** `main`  
**Baseline Commit:** `2de9cbe405cf5868eca881e916910c217abfb3f0`  
**Final Local HEAD:** `2de9cbe405cf5868eca881e916910c217abfb3f0` *(no Git commit/push performed)*  
**Previous Baseline:** `deb7e79599fe80f7bf586a5f62da4840bac94fe4`  
**Architecture:** Modular single-agent LangGraph research workflow (NOT multi-agent orchestration)  
**Model / Runtime:** `qwen2.5:7b-instruct` via Ollama `v0.40.22` | Python `3.15.3` | PostgreSQL `16.16` | RTX 3060 12 GB  
**Date:** 2026-12-19  
**Final Verdict:** **`PASS WITH FINDINGS`**

---

## 1. Executive Summary

Wave 4.4 executed a narrowly scoped hardening pass on top of commit `2de9cbe405cf5868eca881e916910c217abfb3f0` (CI run `50507544166` passed on Python `3.12`):

1. **Deterministic Query-Origin Validation (`W4.3-F01` closed):** Replaced LLM-trusted `origin` labels in `planning.py` and `search.py` with a single deterministic helper `classify_query_origin()` in `multilingual.py`. Orphan metadata entries and duplicate/conflicting LLM metadata can no longer override provenance.
2. **Guaranteed Original Persian Query Preservation:** Updated `planning.py` so that for every `fa`, `mixed`, and `unknown`-language question with budget `>= 1`, the exact normalized user question is **always** retained first with `origin="original"`, regardless of whether the LLM emits a Persian paraphrase or English translation.
3. **Checkpoint Dictionary-Key Redaction Closure:** Updated `_sanitize_value()` and `put_writes()` in `checkpointer.py` to detect credential-like patterns inside dictionary keys (`str` and UTF-8/non-UTF-8 `bytes`) and secret-pattern channel names, replacing them with collision-safe `[REDACTED_KEY]` markers (`[REDACTED_KEY_2]`, etc.) without overwriting unrelated safe entries. Verified directly on **persisted bytes** in both SQLite unit tests and **live PostgreSQL `16.16`**.
4. **Comprehensive Regression & Live Certification:** All offline gates passed (`Ruff: 0`, `Mypy: 71 files`, `Alembic: a1c4e9f2b801 (head)`, `Pytest: 169 passed`, coverage **`88%`**, `tsc --noEmit: 0`, `Vitest: 8/8`, `vite build: 0`), and all 6 live Persian benchmark categories (`FA-1`–`FA-6`) satisfied **6/6** provenance, alignment, budget, and honesty invariants with **100% unchanged** pre-existing DB row counts and report SHA-256 hashes.

---

## 2–4. Baseline Commit, Final Local HEAD & Working Tree Status

- **Verified baseline commit:** `2de9cbe405cf5868eca881e916910c217abfb3f0` (`feat: add PSL domain grouping, FA/EN retrieval, fail-closed redaction, and split quote metrics (Wave 4.3)`).
- **Final local HEAD:** `2de9cbe405cf5868eca881e916910c217abfb3f0` (unchanged — **no Git write operations performed**).
- **Working tree status (`git status --short --branch`):**
  - `## main...origin/main`
  - Modified (4 files, `+149 / -60`): `backend/app/agents/checkpointer.py`, `backend/app/agents/multilingual.py`, `backend/app/agents/nodes/planning.py`, `backend/app/agents/nodes/search.py`
  - Created (2 files): `backend/tests/test_wave4_4_provenance_and_keys.py`, `reports/PHASE_5_4_WAVE_4_4_QUERY_PROVENANCE_AND_CHECKPOINT_INTEGRITY_REPORT.md`

---

## 5–6. Initial Source Audit Findings & Root Cause of `W4.3-F01`

1. **`planning.py:82-85` (`W4.3-F01`):** Accepted any LLM-provided `query_metadata.origin` string present in `_VALID_ORIGINS`, enabling a translated English query to be recorded as `origin="original"` (or the exact raw question to be mislabeled `english_equivalent`).
2. **`planning.py:56-59`:** Duplicate LLM metadata entries overwrote earlier entries (`meta_by_query[kq] = item`) and orphan metadata entries for ungenerated queries were parsed into the lookup table.
3. **`planning.py:66-77`:** Prepended `raw_question` only when `not has_persian_in_llm`, allowing a model-generated Persian paraphrase to displace the exact original user question.
4. **`search.py:58-60`:** Reused `pending_query_metadata["origin"]` and `["language"]` without re-validating against `raw_question` or deduplicating `executed_query_metadata` across checkpoint resume.
5. **`checkpointer.py:117-121`:** Checked `_is_secret_key(k)` (marker substrings only) and never matched `_SECRET_VALUE_RE` against dictionary keys or credential-pattern channel names.

---

## 7–8. Exact Query-Origin Classification & Original Persian Preservation Rules

Implemented `normalize_query_text()` and `classify_query_origin()` in `backend/app/agents/multilingual.py` (shared by `planning.py` and `search.py`):

1. Normalized exact match to `raw_question` → **`"original"`** (always overrides any LLM label, including `"english_equivalent"` or `"follow_up"`).
2. Follow-up pass (`iteration > 1`) that is not an exact match to `raw_question` → **`"follow_up"`**.
3. `question_language ∈ {"fa", "mixed"}` and `query_language == "en"` → **`"english_equivalent"`** (never `"original"`).
4. All other non-exact variants → **`"original_variant"`**.
5. For `question_language == "en"`: Persian (`"fa"`) queries generated by the LLM are excluded.
6. For `question_language ∈ {"fa", "mixed", "unknown"}`: `raw_question` is **always** inserted FIRST with `origin="original"` before processing LLM variants, deduplicated case-insensitively, and capped at `max_queries`. If `max_queries == 1`, only `raw_question` executes. If the LLM raises an exception, `raw_question` alone is returned safely.
7. `planning.py` discards orphan metadata entries for queries not in `raw_planned`, keeps only the first metadata entry per query for `subquestion` lookup, and never trusts LLM `origin`.
8. `search.py` deterministically recomputes `q_lang` and `q_origin` (with `is_follow_up=(iteration > 1)`) and deduplicates `executed_query_metadata` by normalized query text for resume idempotency.

---

## 9. Adversarial Query Provenance Tests & Actual Results

All 10 mandatory adversarial cases implemented in `backend/tests/test_wave4_4_provenance_and_keys.py` and executed cleanly (**100% PASS**):

| Case | Test Function | Verified Outcome |
|---|---|---|
| 1 | `test_case1_llm_lies_english_query_is_original` | English query relabeled `english_equivalent`; exact Persian retained first as `original`. |
| 2 | `test_case2_llm_persian_paraphrase_cannot_displace_exact_original` | Exact original retained first (`original`), paraphrase kept second (`original_variant`). |
| 3 | `test_case3_llm_lies_exact_original_is_english_equivalent` | LLM lied `english_equivalent` on raw question; overridden to `original` (`fa`). |
| 4 | `test_case4_budget_one_retains_only_original_persian_query` | `max_searches=1` returns `[FA_QUESTION]` only with `origin="original"`. |
| 5 | `test_case5_duplicate_conflicting_and_orphan_metadata_ignored` | Orphan dropped; conflicting duplicate metadata ignored; deterministic `english_equivalent` (`en`) enforced. |
| 6 | `test_case6_english_input_excludes_persian_query` | Persian query excluded; exact English question labeled `original`; keyword variant labeled `original_variant`. |
| 7–8 | `test_case7_and_case8_llm_exception_and_unknown_language` | LLM exception returns `[FA_QUESTION]` cleanly; Arabic-script `unknown` language question preserved first as `original` (`unknown`). |
| 9–10 | `test_case9_and_case10_search_propagation_tamper_resistance_and_resume_idempotency` | Tampered pending metadata overridden in `search.py`; follow-up returns `follow_up`; checkpoint resume causes zero duplicate `executed_query_metadata`. |

---

## 10–11. Checkpoint Dictionary-Key Redaction Design & Persisted-Byte Evidence

- **Changes in `backend/app/agents/checkpointer.py`:**
  - Added `_REDACTED_KEY_MARKER = "[REDACTED_KEY]"`, `_is_credential_pattern_key(key)` (checks `_SECRET_VALUE_RE` on `str` and UTF-8 `bytes`/`bytearray`; non-UTF-8 bytes keys fail closed to `True`), and `_next_redacted_key(existing)` (`"[REDACTED_KEY]"`, `"[REDACTED_KEY_2]"`, ...).
  - Secret-marker keys (`api_key`, `password`, `secret`, `token`, `credential`, `authorization`, `cookie`) continue to be **removed**.
  - Credential-pattern keys are **replaced** with collision-safe markers while values are still recursively sanitized.
  - Pre-existing key collisions are also disambiguated safely so unrelated entries are never silently overwritten.
  - `put_writes()` checks both `_is_secret_key(channel)` and `_is_credential_pattern_key(channel)`.
  - Preserves depth limit (`_MAX_SANITIZE_DEPTH = 8`), cycle handling, UTF-8/non-UTF-8 bytes handling, and opaque-object fail-closed behavior.
  - Protection boundary unchanged: regex/marker checks cannot detect every arbitrary unlabelled or high-entropy credential.
- **SQLite persisted-byte proof (`test_w44_checkpoint_redacts_credential_pattern_dict_keys_in_persisted_bytes`):** Zero forbidden bytes across raw `checkpoint_blob`, `metadata_blob`, and `write_blob` for synthetic dynamic Bearer keys, `tvly-` keys, `sk-` keys, `ghp_` keys, UTF-8 bytes keys, non-UTF-8 bytes keys, secret-marker keys, and credential-pattern channel names; collision test preserved all 3 non-marker entries in `nested`.
- **Live PostgreSQL `16.16` persisted-byte proof:** `LIVE_PG_KEY_REDACTION={"passed": true, "leaked": [], "has_key_marker": true, "has_depth_marker": true, "roundtrip_ok": true}` (isolated temp thread removed via `delete_thread` in `finally`).

---

## 12–16. Regression, Quality Gates, Alembic & Frontend Results

| Gate | Command | Result | Exit |
|---|---|---|---:|
| Backend Ruff | `ruff check app tests` | `All checks passed!` | `0` |
| Backend Mypy | `mypy app` | `Success: no issues found in 71 source files` | `0` |
| Alembic Graph | `alembic heads` / `alembic current` | `a1c4e9f2b801 (head)` (no schema migration) | `0` |
| Backend Pytest + Cov | `pytest -m "not live" --cov=app --cov-report=term-missing` | **`169 passed in 20.23s`**, coverage **`88%`** (`5600` stmts, `687` missed = `87.73%`) | `0` |
| Frontend Typecheck | `npm.cmd run typecheck` | Clean (`tsc --noEmit`) | `0` |
| Frontend Vitest | `npm.cmd test` | **`8 passed (8)`** (`7.00s`) | `0` |
| Frontend Build | `npm.cmd run build` | Clean (`7.21s`, `4507` modules) | `0` |

Key module coverage: `planning.py` **`95%`** (up from `87%`), `search.py` **`92%`** (up from `90%`), `multilingual.py` **`91%`** (up from `90%`), `checkpointer.py` **`86%`**, `research_quality.py` **`92%`**, `evidence_extraction.py` **`88%`**, `security.py` **`83%`**, `report_service.py` **`93%`**.

---

## 17–19. Live PostgreSQL, Ollama, Persian Benchmark & Resource Observations

- **Ollama health:** `Ollama v0.40.22 reachable` (`35 ms`).
- **GPU snapshot (after run):** `NVIDIA GeForce RTX 3060, 6653 MiB / 12288 MiB, 2 %`.
- **PostgreSQL `16.16` persisted-byte key + payload redaction:** **PASSED** (`leaked=[]`, `has_key_marker=true`, `has_depth_marker=true`, `roundtrip_ok=true`).
- **6-Category Live Persian Benchmark (`qwen2.5:7b-instruct` + DuckDuckGo Lite, `quick`, `max_searches=2`, `max_sources=4`):**

| ID | Category | Orig Retained / First / Meta | Spoof OK / Aligned / Budget | Query Outcomes (`q1` / `q2`) | Source Langs (`fa/en/mix/unk`) | `en_only` (Honest) | Conf (Score) | Lat |
|---|---|---|---|---|---|---|---:|---:|
| `FA-1` | Exact Persian technical | `True / True / True` | `True / True / True` | `fa orig (empty)` / `fa var (ok)` | `1 / 3 / 0 / 0` | `False` (`True`) | `high (0.81)` | `52.6s` |
| `FA-2` | Persian + English acronyms (`TLS`, `HTTP`) | `True / True / True` | `True / True / True` | `fa orig (empty)` / `fa var (ok)` | **`2 / 0 / 1 / 1`** | `False` (`True`) | `medium (0.78)` | `82.4s` |
| `FA-3` | Persian + version (`WAL`, `PostgreSQL 16`) | `True / True / True` | `True / True / True` | `mix orig (empty)` / `en eq (ok)` | `0 / 4 / 0 / 0` | `True` (`True`) | `insufficient (0.16)` | `63.7s` |
| `FA-4` | Persian paraphrase-prone (`FastAPI async`) | `True / True / True` | `True / True / True` | `mix orig (empty)` / `en eq (ok)` | `0 / 4 / 0 / 0` | `True` (`True`) | `high (0.81)` | `44.6s` |
| `FA-5` | Persian English-heavy (`GIL`, `PEP 684`) | `True / True / True` | `True / True / True` | `fa orig (empty)` / `en eq (ok)` | `0 / 4 / 0 / 0` | `True` (`True`) | `high (0.81)` | `50.8s` |
| `FA-6` | Persian fictional (`زوربلکس ۹۹`) | `True / True / True` | `True / True / True` | `fa orig (empty)` / `en eq (ok)` | `0 / 4 / 0 / 0` | `True` (`True`) | **`insufficient (0.00)`** | `32.3s` |

*Honest observations (NOT code bugs — documented transparently):*
- All **6/6** provenance, alignment, budget, and English-only disclosure invariants passed live.
- **Full-sentence Persian recall limitation (`W4.4-F01`, Low/Info):** Because the exact full Persian question was sent first verbatim, DuckDuckGo Lite returned `outcome="empty"` for all **6/6** full-sentence original queries, relying on query #2 (`original_variant` or `english_equivalent`) for retrieval (`FA-1`: `fa=1`, `FA-2`: `fa=2, mixed=1`, `FA-3`–`FA-6`: `en=4`). Passing query-planning provenance tests does NOT prove general Persian retrieval quality across six samples.
- **7B local model lexical drift (`W4.4-F02`, Info):** In `FA-1`, `qwen2.5:7b-instruct` emitted a mixed Cyrillic/Persian variant (`"شarding در دیتابیس‌های رеляشنال"`); in `FA-6`, it transliterated fictional `"زوربلکس"` into `"Quiblack"` (confidence still failed closed at `0.00 insufficient`).

---

## 20. Database & User-Data Integrity Comparison

| Table / Artifact | Pre-Test Baseline | Post-Test Final | Status |
|---|---:|---:|---|
| Alembic revision | `a1c4e9f2b801 (head)` | `a1c4e9f2b801 (head)` | MATCH |
| `agents` / `agent_configurations` / `model_configurations` | `1 / 1 / 1` | `1 / 1 / 1` | MATCH |
| `application_settings` / `memory_records` | `0 / 0` | `0 / 0` | MATCH |
| `research_tasks` / `task_executions` / `research_sessions` | `4 / 4 / 4` | `4 / 4 / 4` | MATCH |
| `research_sources` / `research_findings` / `research_reports` | `5 / 4 / 2` | `5 / 4 / 2` | MATCH |
| `langgraph_checkpoints` / `langgraph_checkpoint_writes` | `306 / 2920` | `306 / 2920` | MATCH |
| All 6 `data/reports/*` SHA-256 hashes | Captured | 6/6 identical | MATCH |
| All 16 pre-existing `reports/*.md` SHA-256 hashes | Captured | 16/16 identical | MATCH |

Portable PostgreSQL stopped cleanly (`pg_ctl -m fast stop`, `PG_STOP_EXIT=0`).

---

## 21. Files Changed & Rationale

- `backend/app/agents/multilingual.py` — Added `normalize_query_text()` and deterministic `classify_query_origin()`.
- `backend/app/agents/nodes/planning.py` — Always retains `raw_question` first for `fa`/`mixed`/`unknown`, drops orphan metadata, ignores duplicate/LLM-supplied `origin`.
- `backend/app/agents/nodes/search.py` — Deterministically recomputes `q_lang`/`q_origin` (including `follow_up` on `iteration > 1`) and deduplicates `executed_query_metadata` on resume.
- `backend/app/agents/checkpointer.py` — Added `_is_credential_pattern_key()` and collision-safe `_next_redacted_key()` across dict keys and `put_writes()` channel names.
- `backend/tests/test_wave4_4_provenance_and_keys.py` — New adversarial test suite (9 tests covering Cases 1–10 + persisted-byte key redaction).
- `reports/PHASE_5_4_WAVE_4_4_QUERY_PROVENANCE_AND_CHECKPOINT_INTEGRITY_REPORT.md` — This certification report.

---

## 22–23. Remaining Findings, Limitations & Checks Not Executed

- **Remaining findings:**
  1. `W4.4-F01` (Low/Info): Full-sentence original Persian queries returned `empty` on DuckDuckGo Lite (`6/6`), relying on query #2 (`original_variant` or `english_equivalent`).
  2. `W4.4-F02` (Info): `qwen2.5:7b-instruct` occasional cross-script drift (`FA-1`) and fictional-term transliteration (`FA-6`).
  3. Inherent boundaries: eTLD+1 is a domain-level proxy (not publisher ownership); regex/marker scrubbing cannot detect arbitrary unlabelled secrets.
- **Explicitly NOT EXECUTED in Wave 4.4:**
  - Playwright E2E (no frontend code modified; last passed `6/6` in Wave 4.2).
  - Full OS-level FastAPI crash-kill drill (no lifecycle/recovery code modified; last passed in Wave 4.1).
  - New GitHub Actions CI run on Wave 4.4 changes (no Git commit/push was performed; CI run `50507544166` reflects baseline `2de9cbe405cf5868eca881e916910c217abfb3f0` only).

---

## 24. Final Verdict

**`PASS WITH FINDINGS`** — `W4.3-F01` is deterministically closed, original Persian query preservation and search provenance alignment passed `100%` (unit + `6/6` live), checkpoint dictionary-key redaction is verified fail-closed on persisted bytes in both SQLite and live PostgreSQL `16.16`, all `169` backend tests (`88%` coverage) and frontend checks passed, and all pre-existing user data remained byte-for-byte unchanged. Only minor observational limitations (`W4.4-F01`, `W4.4-F02`) remain.

*No Git commit, push, or other Git write operations were performed. Wave 5 was not started.*
