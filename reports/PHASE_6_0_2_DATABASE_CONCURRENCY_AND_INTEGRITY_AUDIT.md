# Phase 6.0.2 — Database Concurrency & Integrity Audit

- **Transaction safety:** `db_session()` commits on normal exit and rolls back on exception. Verified by `test_p602_svc_persistence_transaction_failure_rolls_back` (simulated `flush()` failure preserves `llama3.1:8b` and `qwen3.5:9b` availability).
- **Partial inventory safety:** Absent models are never marked unavailable; trusted metadata (`family`, `metadata_json`, `last_verified_at`) is never overwritten on partial/degraded inventories; new models are inserted with `last_verified_at=None`.
- **Failed / invalid / health-unavailable:** Zero DB mutations.
- **Valid empty inventory:** Distinct from failure; reconciles previously known models to `is_available=False`.
- **PostgreSQL 16 concurrency note:** Concurrent complete syncs inserting the same brand-new model name could hit a unique-constraint `IntegrityError` (safely rolled back). Live PostgreSQL 16 remains unverified (`127.0.0.1:5432` unreachable locally).
