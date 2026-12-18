# Phase 3 — Wave 2 Implementation Report
## Search Reliability, Source Evaluation & Prompt-Injection Hardening

**Project:** Researcher Agent  
**Workspace:** `C:\AI\resercher-agent`  
**Date:** 2026-12-18 (local)  
**Scope:** Wave 2 ONLY (`AUD-M-004`, `AUD-M-005`, `AUD-H-003`, `AUD-M-006`, `AUD-L-006`)  
**Verdict:** **PASS**

---

## A. Executive Summary

Wave 2 of the approved remediation roadmap has been implemented, verified, and regression-tested cleanly on top of Wave 1 with zero schema migrations, zero dependency changes, zero Git operations, and zero Wave 3/4 work.

- All **5 in-scope findings** are **RESOLVED** (including genuine transport-level DNS IP pinning via `httpcore.AsyncNetworkBackend` preserving full TLS SNI and hostname certificate verification).
- Added **`14` new deterministic test functions** in `backend/tests/test_wave2_hardening.py` covering `W2-01` through `W2-25` (plus updated existing workflow test to use the new metadata extractor).
- **Backend:** Ruff `All checks passed!`, Mypy `Success: no issues found in 51 source files`, Pytest **`67 passed, 0 failed, 0 skipped` in `5.04s`** (**83% coverage**, up from 83% on a 522-statement larger codebase with `web_extractor.py` `49% → 78%`, `security.py` `68% → 80%`).
- **Frontend:** `tsc --noEmit` exit `0`, Vitest `6/6` passed (`5.73s`), `vite build` exit `0` (`12.16s`).

### Remaining Risks
- Heuristic quality scoring aids ranking and auditability but does **not** prove factual correctness (Wave 3 claim verification remains pending).
- Prompt-injection defenses significantly reduce attack surface via per-request random nonce boundaries, JSON escaping, strict instruction hierarchy, tool isolation, and `extra="forbid"` Pydantic output schemas, but no LLM prompt defense provides 100% immunity against adversarial prose.
- `report_service.py` retains defense-in-depth scheme checks; Wave 3 will add per-source extraction, semantic dedup, grounding verification, and calibrated confidence scoring.

---

## B. Finding-by-Finding Resolution

| Finding | Root Cause Confirmed | Files Changed | Implementation Details | Regression Tests | Status |
|---|---|---|---|---|---|
| **AUD-M-004** | `providers.py` decoded DDG Lite via `resp.text` (causing `â€”` mojibake), paired `a.result-link` and `td.result-snippet` by global positional index, and had no fallback chain | `integrations/search/providers.py` | Added `decode_utf8_bytes` (explicit UTF-8 w/ `errors="replace"`). Rewrote `_parse_lite_html` to locate each snippet structurally within the owning `<tr>` / next sibling group (stopping before next result link). Added `SearchAuthError` vs `SearchTransientError` distinction and `FallbackSearchProvider` (Tavily/Brave → DDG on transient errors, never hiding 401/403 auth errors or empty 200 results). | `test_w2_01_02_03`, `test_w2_01_02_ddg`, `test_w2_04_05`, `test_w2_06_07_08_09` | **RESOLVED** |
| **AUD-M-005** | `web_extractor.py` discarded `final_url`, hardcoded `http_status=200`, omitted `published_date`/`author`, and gave blanket `+0.18` bonus to all `.org` domains + HTTPS | `agents/tools/web_extractor.py`, `agents/state.py`, `agents/graph.py` | Added `SourceMetadata` preserving `final_url`, `canonical_url`, `redirect_chain`, actual `http_status`, `published_date` (meta/JSON-LD/`<time itemprop="datePublished">`, UTC or date-only, ignoring modified dates), and `author` (Person/Org/multi/null). Replaced blanket `.org` & HTTPS bonuses with `evaluate_source_quality` returning `SourceScore` separating `authority`, `relevance`, `metadata_quality`, `retrieval`, and `reasons`. | `test_w2_13_14`, `test_w2_15_16_17`, `test_w2_18_19` | **RESOLVED** |
| **AUD-H-003** | Untrusted retrieved page text was concatenated straight into extraction prompts without boundaries, and LLM JSON outputs lacked strict schema validation | `agents/prompts/templates.py`, `agents/graph.py` | Added explicit instruction hierarchy in `SYSTEM_RESEARCHER`. Implemented `wrap_untrusted_sources` using per-request random cryptographic hex nonces (`<<<UNTRUSTED_SOURCE_DATA_{nonce}>>>`), JSON-escaped payloads, and boundary-token neutralization. Added strict Pydantic v2 output schemas (`ConfigDict(extra="forbid")`) rejecting injected unexpected fields (`execute_command`, etc.). Tool access remains isolated (no shell/code tools). | `test_w2_20_21`, `test_w2_22` | **RESOLVED** |
| **AUD-M-006** | `safe_fetch_url` validated DNS via `socket.getaddrinfo` and then let `httpx.stream` perform a second independent DNS resolution (DNS TOCTOU / rebinding) | `core/security.py` | Implemented `PinnedPublicIPBackend(httpcore.AsyncNetworkBackend)` pinning TCP sockets directly to the previously validated public IP while keeping the original hostname intact for HTTP `Host` header, TLS SNI, and `CERT_REQUIRED` + `check_hostname=True` certificate verification. Used dedicated single-connection non-keepalive pool per hop (`trust_env=False`), redirect loop detection, and full per-hop revalidation. | `test_w2_23`, `test_w2_24`, `test_w2_25` | **RESOLVED** |
| **AUD-L-006** | No centralized URL canonicalization; Markdown report link formatting did not re-check `http`/`https` scheme | `core/security.py`, `services/report_service.py`, `integrations/search/providers.py`, `agents/graph.py` | Implemented `canonicalize_url` (lowercases scheme/host, IDN-safe, IPv4/IPv6 brackets, strips default ports, fragments `#`, and tracking params `utm_*`/`fbclid`/`gclid`/etc., trims non-root trailing slash, preserves meaningful query param order, rejects unsafe schemes & credentials). Preserved original `url` alongside `canonical_url`/`final_url`. Added `_safe_markdown_url` in `report_service.py`. | `test_w2_10_11_12`, `test_report_markdown_neutralizes_javascript_url` | **RESOLVED** |

---

## C. Search Reliability

- **UTF-8 Decoding:** Reads raw `resp.content` bytes and decodes explicitly as UTF-8 (`errors="replace"`), completely preventing Latin-1 mojibake (`â€”`) while preserving Persian, accented Latin, and malformed-byte safety.
- **Structural Parser:** Associates each `a.result-link` strictly with `td.result-snippet` inside its owning `<tr>` or immediately following sibling `<tr>` rows before the next `a.result-link`. Drops empty titles, nav links, disallowed URLs, and duplicate canonical URLs.
- **Fallback Policy:** `Tavily`/`Brave` → `DuckDuckGo Lite` on `SearchTransientError` (`429`, `5xx`, timeout, connection failure). Permanent `SearchAuthError` (`401`/`403`, missing key) fails loudly without silent fallback. Valid empty `[]` results (HTTP `200`) return immediately without extra fallback queries. Error logs redact API keys.

---

## D. Source Evaluation

- **Provenance:** Original URL, `canonical_url`, `final_url`, `redirect_chain`, actual `http_status`, `content_type`, `retrieved_at`, `published_date`, and `author` are all retained in `SourceMetadata` / `CollectedSource`.
- **Scoring Components (`SourceScore`):**
  - `authority` (`0.10–0.85`): Specific recognized official docs/standards/academic hosts (`postgresql.org`, `python.org`, `w3.org`, `ietf.org`, `arxiv.org`, etc.), `docs.*`, `.gov`/`.mil`, `.edu`/`.ac.uk`; low-signal social sites `0.10`; generic `.org`/`.com` blogs `0.25` (**zero blanket TLD bonus; zero HTTPS bonus**).
  - `relevance` (`0.00–1.00`): Weighted query-term overlap in title/URL and extracted body.
  - `metadata_quality` (`0.00–1.00`): Explicit `published_date` (`+0.5`) and `author` (`+0.5`); never fabricated.
  - `retrieval` (`0.05–1.00`): Actual HTTP 2xx + substantive text vs snippet-only vs HTTP `4xx/5xx`.
  - Blend: `0.30*authority + 0.40*relevance + 0.10*metadata + 0.20*retrieval` (capped `<=0.30` on HTTP error, `<=0.45` if body not fetched).

---

## E. Prompt-Injection Security

- **Trusted vs Untrusted Separation:** `wrap_untrusted_sources` wraps JSON-escaped external content inside per-request random nonce tags (`<<<UNTRUSTED_SOURCE_DATA_{nonce}>>>`). Forged occurrences of the nonce inside untrusted text are stripped (`[boundary-token-removed]`).
- **Instruction Hierarchy:** `SYSTEM_RESEARCHER` explicitly forbids following directives, changing research objectives, revealing prompts/secrets, invoking tools, or altering citations from external text.
- **Tool/Action Isolation:** Zero shell/code-execution tools exist; URL validation/fetching happens exclusively inside trusted Python code.
- **Output Validation:** `ExtractionOutput` and sibling Pydantic models enforce `extra="forbid"`, rejecting unexpected injected fields (`execute_command`, etc.) safely and emitting a warning event without executing anything.
- **Residual Risk:** Prompt-injection defenses are defense-in-depth, not mathematically airtight against subtle semantic manipulation of extracted wording.

---

## F. SSRF & DNS Transport Security (`AUD-M-006`)

- **Transport Mechanism:** Custom `PinnedPublicIPBackend(httpcore.AsyncNetworkBackend)` attached to a dedicated single-use `httpcore.AsyncConnectionPool(max_connections=1, max_keepalive_connections=0, ssl_context=verify_true)` with `trust_env=False` (preventing proxy env bypass).
- **DNS Pinning:** Resolves host once during `validate_external_url`, verifies ALL returned IPs against `is_ip_disallowed` (loopback, RFC1918, link-local, multicast, reserved, unspecified, IPv4-mapped IPv6), and passes the validated IP directly to `inner.connect_tcp(pinned_ip, port)`. **No second DNS resolution occurs.**
- **TLS Verification Preserved:** Verified in `test_w2_25_tls_hostname_verification_enabled`: `ssl_context.check_hostname is True`, `ssl_context.verify_mode == CERT_REQUIRED`. `httpcore` automatically passes the original hostname for TLS SNI and certificate validation while connecting to the pinned TCP peer IP.
- **Redirect Safety:** `follow_redirects=False`, max 3 redirects, redirect-loop detection via visited set, fresh pinned pool per hop, full SSRF revalidation on every hop, preserving `final_url` and actual `status_code`.

---

## G. Test Evidence

### Backend Quality Gates
```powershell
cd C:\AI\resercher-agent\backend
.\.venv\Scripts\python.exe -m ruff check app tests
.\.venv\Scripts\python.exe -m mypy app
.\.venv\Scripts\python.exe -m pytest -m "not live" --cov=app --cov-report=term-missing
```
- **Ruff:** `All checks passed!` (exit `0`)
- **Mypy:** `Success: no issues found in 51 source files` (exit `0`)
- **Pytest:** **`67 passed, 0 failed, 0 skipped` in `5.04s`** (exit `0`)
  - Includes all **12 Wave 1 regression tests** (`test_wave1_reliability.py`) passing cleanly.
  - Includes **14 new Wave 2 test functions** (`test_wave2_hardening.py`) covering `W2-01` through `W2-25`.
- **Coverage:** Before Wave 2: **83%** (`3,142` stmts, `541` missed) → After Wave 2: **83%** (`3,664` stmts, `608` missed; `web_extractor.py`: `49% → 78%`, `security.py`: `68% → 80%`, `graph.py`: `87% → 88%`, `templates.py`: `100%`, `state.py`: `100%`).

### Frontend Quality Gates
```powershell
cd C:\AI\resercher-agent\frontend
npm.cmd run typecheck
npm.cmd test
npm.cmd run build
```
- **Typecheck (`tsc --noEmit`):** exit `0`
- **Vitest (`vitest run`):** **`6 passed, 0 failed` in `5.73s`** (exit `0`)
- **Build (`tsc -b && vite build`):** exit `0` (`12.16s`; expected chunk-size advisory unchanged)

### Not Executed
- Live external internet/PostgreSQL/Playwright E2E runs were not re-executed (all Wave 2 checks used controlled deterministic mocked DNS/HTTP/HTML/LLM fixtures; portable PostgreSQL `5432` remained stopped from Phase 1).

---

## H. Compatibility & Data Safety

- **API compatibility:** Fully preserved. No breaking endpoint or schema changes.
- **Database migrations:** **None added / unchanged.** Only `6002eabf88ba_initial_schema.py` exists.
- **Existing data & reports:** All 6 files in `data/reports/` remain completely intact.
- **Dependencies changed:** **None** (reused already-installed `httpcore`, `httpx`, `pydantic`, `beautifulsoup4`).
- **Git operations:** **None** (`.git` does not exist: `Has .git: False`).

---

## I. Remaining Findings (Scheduled for Future Waves)

- Wave 3: `AUD-H-001` (per-source extraction & semantic dedup), `AUD-H-002` (confidence calibration), `AUD-H-007` (claim-to-source verification), `AUD-M-003` (modular `agents/nodes/`), Phase J `B01`–`B10` benchmark.
- Wave 4: `AUD-M-001`, `AUD-M-002`, `AUD-M-007`, `AUD-M-008`, `AUD-M-011`, `AUD-M-012`, `AUD-L-003`, `AUD-L-004`, `AUD-L-005`.

---

## J. Final Verdict

**PASS** — All 5 in-scope Wave 2 findings (including genuine transport-level DNS IP pinning with verified TLS hostname checking and adversarial prompt-injection tests) are resolved with deterministic regression coverage and zero regressions to Wave 1.

## K. Next Phase Recommendation

**Wave 3 is ready to begin** (modular `agents/nodes/`, per-source extraction & semantic dedup, claim verification/grounding, deterministic confidence calibration, and the `B01`–`B10` research benchmark). **Wave 3 has NOT been started.**
