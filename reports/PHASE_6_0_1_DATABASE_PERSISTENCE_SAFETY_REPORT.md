# Phase 6.0.1 — Database Persistence Safety Report

| Inventory Outcome | `inventory_complete` | `trustworthy_for_persistence` | DB Behavior |
|---|---|---|---|
| **Complete valid (`models: [...]`)** | `True` | `True` | Upserts discovered models, updates metadata & `last_verified_at`, marks genuinely absent models `is_available=False` |
| **Valid empty (`models: []`)** | `True` | `True` | Marks all previously known models `is_available=False` (distinct from failure) |
| **Partial/degraded (`malformed > 0`, `models` non-empty)** | `False` | `False` | Does **NOT** mark absent models unavailable; does **NOT** overwrite trusted metadata or `last_verified_at` |
| **Failed / invalid (`unavailable` / `invalid_response`)** | `False` | `False` | Skips `_persist_discovered_models()` entirely; DB untouched; truthful error returned |

- Verified using isolated in-memory SQLite (`isolated_db` fixture) in `test_phase6_0_1_ollama_runtime_integrity.py`.
- **PostgreSQL 16 live integration:** NOT RUN (`127.0.0.1:5432` unreachable on this host). Never claimed as PostgreSQL validation.
- **Database migrations:** None (Alembic single head: `a1c4e9f2b801 (head)`).
