# Phase 6.0.2 — Service-to-Database Integration Report

- Created `backend/tests/test_phase6_0_2_ollama_service_integration.py` (**24 independent Pytest items**).
- Exercises the real public entry point `sync_and_get_models_status_async()` → `OllamaClient` (`httpx.MockTransport`) → persistence decision → isolated SQLAlchemy SQLite database state.
- Covers: complete inventory reconciliation, partial inventory preserving absent models & trusted metadata while adding newly discovered models safely (`last_verified_at=None`), invalid/failed inventories leaving DB untouched, valid empty inventory marking all unavailable, health failure skipping `/api/tags` & persistence, running-model failure still syncing installed inventory while surfacing error, and DB flush failure rolling back cleanly.
- **Note:** Uses isolated in-memory SQLite (`isolated_db`), NOT live PostgreSQL 16.
