# Phase 8.0 — CI Certification Report

- Three CI jobs preserved in `.github/workflows/ci.yml`: `backend-quality`, `frontend-quality`, `postgres-integration`.
- `postgres-integration` uses official `postgres:16-alpine` service, separate empty `researcher_ai_ci_migration_test` DB, and zero-skip JUnit gate.
- `gh` CLI is not installed locally; inspect exact-commit CI run on GitHub after push.
