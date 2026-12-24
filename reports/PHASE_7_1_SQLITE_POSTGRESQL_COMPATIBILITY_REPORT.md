# Phase 7.1 — SQLite & PostgreSQL Compatibility Report

- **SQLite (offline profile):** WAL + `busy_timeout=30000` + bounded transient lock retry; used for fast deterministic tests and Windows/Linux `spawn` multiprocessing tests.
- **PostgreSQL 16 (CI profile):** `INSERT ... ON CONFLICT ... DO UPDATE ... RETURNING` native row-level lock; separate empty DB for migration certification; strict URL isolation.
- SQLite results are explicitly distinguished from PostgreSQL certification.
