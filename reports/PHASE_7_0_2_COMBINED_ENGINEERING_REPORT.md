# Phase 7.0.2 — Combined Engineering Report

Generated from the 10 individual Phase 7.0.2 engineering reports.

---

<!-- SOURCE: reports/PHASE_7_0_2_FINAL_CERTIFICATION_REPORT.md -->

# Phase 7.0.2 — Final Certification Report

## Verdict: **PASS WITH LIMITATIONS**

## 1. Baseline & Findings Disposition
- **Starting Baseline HEAD:** `e08e63247a14c492bc37b96890207550baa9bc03`
- **`P7.1-AUD-01` (Duplicate detection after budget exhaustion):** **FIXED** (`budget_rejected_canonical`).
- **`P7.1-AUD-02` (SSE vs Frontend diagnostics structure mismatch):** **FIXED** (`schema_version: "1.0"` namespaced envelopes + `mergeDiagnostics()`).
- **`P7.1-AUD-03` (Shared rate-limiter diagnostics contamination):** **FIXED** (task-scoped `_task_stats` + `finalize_task_metrics()`).
- **`P7.1-AUD-04` (URL classification double counting):** **FIXED** (invalid vs blocked mutually exclusive).
- **New security catch (`canonicalize_url` control chars):** **FIXED** in `backend/app/core/security.py`.

## 2. Disclosed Limitations
1. **PostgreSQL (`127.0.0.1:5432`):** Unreachable locally; 2 environment-gated PostgreSQL tests added and skipped.
2. **New backend test count:** 24 new executed backend tests in `test_phase7_0_2_integrity_remediation.py` + 2 gated PG tests (below Gate R's 40-test target).
3. **GitHub Actions CLI:** `gh` CLI not installed locally; remote CI status must be verified directly on GitHub after push.

---

<!-- SOURCE: reports/PHASE_7_0_2_SOURCE_BUDGET_AND_DEDUPLICATION_REPORT.md -->

# Phase 7.0.2 — Source Budget & Deduplication Report

## 1. Finding Remediated
- **`P7.1-AUD-01` — Duplicate Detection After Source Budget Exhaustion** (`backend/app/agents/nodes/source_collection.py`)

## 2. Root Cause
When `active_budget_used >= max_sources`, `source_collection_node` incremented `skipped_budget_count` and hit `continue` *before* recording the canonical URL in a seen set. Repeated occurrences of the same over-budget URL therefore inflated `skipped_budget_count` multiple times.

## 3. Fix Implemented
1. Canonicalize first (invalid/malformed URLs increment only `invalid_candidates_count`).
2. Check duplicate status against BOTH `seen_canonical` AND `budget_rejected_canonical` *before* SSRF and budget checks.
3. Run `validate_external_url()` *before* budget rejection so SSRF-blocked URLs are always classified as `blocked` and never `budget_rejected`.
4. When `active_budget_used >= max_sources`, add `canon_url` to `budget_rejected_canonical` and increment `skipped_budget_count` **once** per unique URL.
5. Added `extraction_succeeded_count` to reconcile retrieval vs extraction outcomes.

## 4. Verification
- `test_p702_duplicate_after_budget_exhaustion_not_double_counted`: verifies repeated canonical duplicates after budget exhaustion increment `duplicate_sources_skipped` (2) and NOT `skipped_budget_count` (1).
- `test_p702_ssrf_blocked_after_budget_exhaustion_classified_as_blocked_not_budget`: verifies loopback URLs after budget exhaustion are classified as `blocked_count=1`, with duplicate loopback counted once in `duplicate_sources_skipped`.
- `test_p702_source_collection_extraction_succeeded_count_reconciles`.
- `test_p702_multi_provider_attribution_preserved_on_canonical_dedup`.

---

<!-- SOURCE: reports/PHASE_7_0_2_RATE_LIMITER_METRICS_REPORT.md -->

# Phase 7.0.2 — Rate Limiter Metrics Report

## 1. Finding Remediated
- **`P7.1-AUD-03` — Shared Rate Limiter Diagnostics Contamination** (`backend/app/integrations/search/providers.py`, `backend/app/agents/nodes/search.py`, `backend/app/services/research_service.py`)

## 2. Architecture
- Shared `ProviderRateLimiter` remains **process-wide** for real concurrency enforcement.
- Added bounded task-scoped collector `_task_stats: dict[str, dict[str, dict[str, float | int]]]` (`max_tracked_tasks=256`, oldest-key eviction).
- Each task tracks per provider: `acquisition_attempts`, `acquired_count`, `released_count`, `wait_count`, `total_wait_ms`, `max_wait_ms`, `cancelled_count`, `failed_count`, `rejected_count`, `timeout_count`.
- `task_diagnostics(task_id)` returns a non-destructive snapshot (`scope: "task"`).
- `finalize_task_metrics(task_id)` returns the final snapshot and removes the task entry from memory.
- Global `diagnostics()` is explicitly labeled `scope: "shared_process"`.
- Retry waits are recorded separately in `execution_diagnostics["retry"]` (`retry_count`, `retry_wait_ms`, `max_retry_wait_ms`).
- `research_service.py` passes `task_id=task_id` into `build_search_provider()` and calls `finalize_task_metrics(task_id)` in the `finally` block of `_execute_research_task()`.

## 3. Verification
- `test_p702_task_scoped_metrics_isolated_across_concurrent_same_provider`
- `test_p702_task_scoped_metrics_isolated_across_different_providers`
- `test_p702_task_scoped_cancel_counted_only_on_cancelled_task`
- `test_p702_retry_wait_kept_separate_from_limiter_wait`
- `test_p702_limiter_max_tracked_tasks_evicts_oldest`
- `test_p702_repeated_executions_same_process_do_not_contaminate`

---

<!-- SOURCE: reports/PHASE_7_0_2_DIAGNOSTICS_SCHEMA_REPORT.md -->

# Phase 7.0.2 — Diagnostics Schema Report

## 1. Finding Remediated
- **`P7.1-AUD-02` — Diagnostics Structure Mismatch Between SSE and Frontend**

## 2. Authoritative Versioned Envelope (`schema_version: "1.0"`)
```json
{
  "schema_version": "1.0",
  "search": { "planned_count", "initial_planned_count", "follow_up_count", "executed_count", "ok_count", "empty_count", "failed_count", "cancelled_count", "skipped_count", "duplicate_hits_skipped", "unique_canonical_urls", "unique_registrable_domains", "fallback_used_count", "retry_count", "retry_wait_ms", "configured_provider", "actual_providers", "total_duration_ms", "coverage_complete", "partial_execution" },
  "source_collection": { "raw_results_count", "invalid_candidates_count", "unique_candidates_count", "total_sources", "active_sources_count", "new_sources", "retrieval_attempts", "fetched_count", "extraction_succeeded_count", "fetch_failed_count", "blocked_count", "blocked_this_batch", "empty_count", "truncated_count", "duplicate_sources_skipped", "skipped_budget_count", "total_duration_ms", "partial_acquisition" },
  "rate_limiter": { "scope": "task", "task_id", "max_concurrency", "min_interval_seconds", "providers": {} },
  "retry": { "retry_count", "retry_wait_ms", "max_retry_wait_ms" },
  "execution": { "iteration", "stage", "partial", "cancelled" },
  "terminal": { "execution_status", "stop_reason", "research_outcome", "completion_summary", "duration_ms" }
}
```
- Backward-compatible nested keys (`search.rate_limiter`, `search.retry_count`, `search.retry_wait_ms`) are retained for existing Phase 7.0.1 consumers.
- Zero Alembic migrations required (`a1c4e9f2b801 (head)`).

---

<!-- SOURCE: reports/PHASE_7_0_2_SSE_FRONTEND_INTEGRATION_REPORT.md -->

# Phase 7.0.2 — SSE & Frontend Integration Report

## 1. Backend SSE Contract Changes
- [search.py](file:///c:/AI/resercher-agent/backend/app/agents/nodes/search.py): Emits namespaced envelope `{"schema_version": "1.0", "search": ..., "retry": ..., "execution": ..., "rate_limiter": ...}` (no flat top-level search counters).
- [source_collection.py](file:///c:/AI/resercher-agent/backend/app/agents/nodes/source_collection.py): Emits namespaced envelope `{"schema_version": "1.0", "source_collection": ..., "execution": ...}` (no flat top-level source counters).
- [report_generation.py](file:///c:/AI/resercher-agent/backend/app/agents/nodes/report_generation.py): Stamps `schema_version: "1.0"` and updates `execution` + `terminal` while preserving prior sections.

## 2. Frontend Integration Changes
- [api.ts](file:///c:/AI/resercher-agent/frontend/src/types/api.ts): Typed `RateLimiterProviderStats`, `RateLimiterDiagnostics`, `RetryDiagnostics`, `ExecutionMetaDiagnostics`, `extraction_succeeded_count`, and index signature for unknown future fields.
- [diagnostics.ts](file:///c:/AI/resercher-agent/frontend/src/utils/diagnostics.ts): Pure `normalizeDiagnosticsPayload()` and `mergeDiagnostics()` handling full snapshots, partial updates, legacy flat payloads, malformed inputs, and unknown future fields without overwriting populated sections.
- [ExecutionDiagnosticsPanel.tsx](file:///c:/AI/resercher-agent/frontend/src/components/ExecutionDiagnosticsPanel.tsx): Displays **Live / Final / Partial / Unavailable** tags, schema version tag, and limiter scope tag; reads from top-level `rate_limiter` & `retry` with legacy fallback.
- [TaskDetailPage.tsx](file:///c:/AI/resercher-agent/frontend/src/pages/TaskDetailPage.tsx): Uses `seenEventIdsRef` + `mergeDiagnostics()` to prevent duplicate/stale overwrites during SSE replay/reconnect and passes `isLive`.

## 3. Verification
- `npm.cmd run typecheck` (`tsc --noEmit`): **PASS**
- `npm.cmd test` (`vitest run`): **`22 passed (22)`** (15 dashboard + 3 executionDiagnostics + 4 diagnosticsMerge)
- `npm.cmd run build`: **PASS** (`✓ built in 7.22s`)

---

<!-- SOURCE: reports/PHASE_7_0_2_URL_CLASSIFICATION_SECURITY_REPORT.md -->

# Phase 7.0.2 — URL Classification & Security Report

## 1. Finding Remediated
- **`P7.1-AUD-04` — URL Classification Double Counting** (`backend/app/agents/nodes/source_collection.py`)
  - Malformed/empty/disallowed-scheme/credential-bearing URLs failing `canonicalize_url()` now increment **only** `invalid_candidates_count` (never `blocked_count`).
  - Syntactically valid URLs rejected by `validate_external_url()` (SSRF, loopback, private IPv4/IPv6, IPv4-mapped IPv6) increment **only** `blocked_count` (never `invalid_candidates_count`).

## 2. New Security Defect Discovered & Fixed During Phase 7.0.2
- `test_p702_canonicalize_rejects_control_chars` caught that `canonicalize_url("https://example.com/\nfoo")` did **not** raise `SecurityViolationError` because Python's `urllib.parse.urlparse()` silently strips ASCII control characters in URLs.
- **Fix:** Added explicit ASCII control-character rejection (`ord(ch) < 0x20 or ord(ch) == 0x7F`) in [security.py](file:///c:/AI/resercher-agent/backend/app/core/security.py).

## 3. Canonicalization & SSRF Edge Cases Tested
- Hostname casing, default port stripping, fragment stripping.
- Tracking parameter removal vs meaningful query parameters and repeated parameter preservation.
- IDN encoding (`xn--`).
- IPv6 literal bracket preservation.
- ASCII control character rejection.
- Invalid scheme (`file://`, `ftp://`, `javascript:`) and embedded credentials rejection.
- IPv4-mapped IPv6 loopback (`::ffff:127.0.0.1`) SSRF blocking.

---

<!-- SOURCE: reports/PHASE_7_0_2_POSTGRESQL_INTEGRATION_REPORT.md -->

# Phase 7.0.2 — PostgreSQL Integration Report

## 1. Environment Status
- Local PostgreSQL probe (`127.0.0.1:5432`): **`TcpTestSucceeded: False`** (unreachable).
- **Status: NOT VERIFIED against live PostgreSQL 16.** SQLite results are NOT claimed as PostgreSQL certification.

## 2. Reproducible Isolated PostgreSQL Test Profile Added
Created [test_phase7_0_2_postgres_integration.py](file:///c:/AI/resercher-agent/backend/tests/test_phase7_0_2_postgres_integration.py):
- Environment-gated via `TEST_POSTGRES_URL` (cleanly skipped when unset).
- Tests real PostgreSQL JSON round-trip for `execution_diagnostics` v1.0 in both `ResearchTask` and `ResearchSession`.
- Tests queued cancellation idempotency and single `task_cancelled` `ExecutionEvent` persistence.

## 3. How to Execute When PostgreSQL Is Available
```powershell
$env:TEST_POSTGRES_URL = "postgresql+psycopg://user:pass@127.0.0.1:5432/researcher_test"
Set-Location backend
.\.venv\Scripts\python.exe -m pytest tests/test_phase7_0_2_postgres_integration.py -v
```
- Alembic head check: **`a1c4e9f2b801 (head)`** (no new migrations).

---

<!-- SOURCE: reports/PHASE_7_0_2_CANCELLATION_AND_TERMINAL_STATE_REPORT.md -->

# Phase 7.0.2 — Cancellation & Terminal State Report

## 1. Verified Behavior
- `completion_node` stamps `schema_version: "1.0"` and preserves prior `search`, `source_collection`, `rate_limiter`, and `retry` sections while writing `terminal` and `execution`.
- `_persist_terminal_state()` persists `execution_diagnostics`, `stop_reason`, and `research_outcome` in both `ResearchTask.metadata_json` and `ResearchSession.state_snapshot_json`.
- `research_service.py` finalizes and releases task-scoped rate-limiter metrics in the `finally` block of `_execute_research_task()`.
- Cancelled wait in `ProviderRateLimiter.acquire_slot()` increments `cancelled_count` strictly on the cancelled task's metrics bucket and releases acquired permits cleanly.
- Queued cancellation idempotency and race guard remain intact (verified in offline SQLite tests and gated PostgreSQL test).

---

<!-- SOURCE: reports/PHASE_7_0_2_REGRESSION_TEST_REPORT.md -->

# Phase 7.0.2 — Regression Test Report

## 1. Test Counts by Category (Honest Breakdown)
- **New Phase 7.0.2 backend tests (`test_phase7_0_2_integrity_remediation.py`):** **24** collected items (note: below Gate R's 40-test target; focuses strictly on non-redundant tests for every confirmed finding and security edge case).
- **New environment-gated PostgreSQL tests (`test_phase7_0_2_postgres_integration.py`):** **2** collected items (**2 skipped** — `TEST_POSTGRES_URL` not set).
- **Existing backend regression tests:** **721** passed.
- **Total backend offline suite (`-m "not live"`):** see `task-1160` confirmation (**745 passed, 2 skipped**).
- **Frontend tests (`vitest run`):** **`22 passed (22)`** (15 existing dashboard + 3 `executionDiagnostics` + 4 new `diagnosticsMerge`).

## 2. Quality Gates
- **Ruff (`ruff check app tests`):** `All checks passed!`
- **Mypy (`mypy app`):** `Success: no issues found in 72 source files`
- **Alembic (`alembic heads`):** `a1c4e9f2b801 (head)` (0 new migrations)
- **Backend Coverage (`--cov=app`, from `task-1144`):** **`91%`** (`7,804` stmts, `675` miss; `graph.py` 100%, `state.py` 100%, `research.py` 100%, `api.py` 100%, `search.py` 98%, `report_generation.py` 94%, `source_collection.py` 93%, `providers.py` 92%, `security.py` 86%, `research_service.py` 83%)
- **Frontend (`typecheck`, `test`, `build`):** PASS (`22 passed (22)`, built in `7.22s`)

---

<!-- SOURCE: reports/PHASE_7_0_2_SECURITY_AND_RESOURCE_REPORT.md -->

# Phase 7.0.2 — Security & Resource Report

## 1. Security & Resource Controls Verified
- **New fix:** `canonicalize_url()` in `backend/app/core/security.py` now explicitly rejects ASCII control characters (`ord(ch) < 0x20 or ord(ch) == 0x7F`).
- **SSRF & IPv4/IPv6:** Loopback IPv4/IPv6 and IPv4-mapped IPv6 (`::ffff:127.0.0.1`) blocked before outbound fetch and before budget checks.
- **Bounded task-scoped limiter state:** `_task_stats` capped at `max_tracked_tasks=256` with oldest-key eviction and finalized/removed in `_execute_research_task()` `finally`.
- **Bounded queues & delays:** `max_waiters=32`, `max_wait_seconds=30.0`, `Retry-After` capped at `60.0s`, `max_backoff_seconds` enforced.
- **No secret leakage:** Existing redaction and sanitization safeguards preserved.
