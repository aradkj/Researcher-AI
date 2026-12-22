# Phase 6.0.2 — Persistence & Transaction Safety Report

| Discovery State | Persistence Policy | Verified |
|---|---|---|
| Complete valid (`models: [...]`) | Full reconciliation (upsert + mark absent unavailable + update `last_verified_at`) | PASS |
| Valid empty (`models: []`) | Full reconciliation to empty (mark previously known unavailable) | PASS |
| Partial/degraded (`malformed > 0`) | Preserve absent models, trusted metadata, and `last_verified_at`; insert new models with `last_verified_at=None` | PASS |
| Invalid / failed | No persistence called; DB untouched | PASS |
| Health unavailable | No `/api/tags` discovery or persistence | PASS |
| DB flush failure | Full transaction rollback; no partial state | PASS |
