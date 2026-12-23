# Phase 7.0.4 — Terminal Snapshot Consistency Report

## 1. Finding Remediated
- **`P7.3-AUD-02` — Terminal SSE Diagnostics Could Differ From Persisted Diagnostics** (`backend/app/services/research_service.py`)

## 2. Remediation
- Added `_persist_terminal_state_with_diagnostics(...) -> tuple[str | None, dict[str, Any] | None, dict[str, Any]]` returning `(report_id, file_payload, authoritative_diagnostics)` **after** the DB commit succeeds.
- Kept `_persist_terminal_state(...)` as a backward-compatible wrapper returning `(report_id, file_payload)`.
- Inside `_execute_research_task()`:
  - Calls `report_id, file_payload, authoritative_diagnostics = await asyncio.shield(persist_task)`.
  - Emits `task_{final_status}` SSE event using `authoritative_diagnostics` (NOT the pre-merge `finalized_diagnostics`).
- Cancelled race guard returns the existing persisted `task.execution_diagnostics` instead of overwriting with a late failure.
- Therefore `ResearchTask.metadata_json["execution_diagnostics"]`, `ResearchSession.state_snapshot_json["execution_diagnostics"]`, terminal `ExecutionEvent.payload_json["execution_diagnostics"]`, terminal SSE payload, and `GET /tasks/{id}` are guaranteed identical.

## 3. Verification
- `test_p704_authoritative_terminal_snapshot_matches_merged_db_and_api`: PASS
- `test_p704_cancelled_race_returns_existing_authoritative_diagnostics`: PASS
