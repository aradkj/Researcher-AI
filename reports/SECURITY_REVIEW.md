# Security Review

**Date:** 2026-12-18
**Scope:** Local loopback-only deployment on Windows 11 Pro x64

## Implemented Security Controls

1. **Loopback-Only Network Binding**
   - Verified with `Get-NetTCPConnection -State Listen`:
     - Frontend (Vite): `127.0.0.1:5173`
     - Backend (FastAPI / Uvicorn): `127.0.0.1:8000`
     - PostgreSQL 16: `127.0.0.1:5432` (`listen_addresses = '127.0.0.1'`)
     - Ollama: `127.0.0.1:11434`
2. **Strict CORS Policy**
   - Configured origins only (`http://127.0.0.1:5173,http://localhost:5173`), `allow_credentials=False`.
   - Wildcard `*` origin is explicitly rejected by Pydantic validation (`Settings._reject_wildcard_cors`).
   - Verified live: `https://evil.example.com` receives no `Access-Control-Allow-Origin` header.
3. **SSRF & Outbound Fetch Protections (`app/core/security.py`)**
   - Outbound source fetches allow only `http` and `https`.
   - Embedded URL credentials (`user:pass@host`) are rejected.
   - Direct IP literals and DNS-resolved addresses are checked against loopback, private, link-local, multicast, reserved, unspecified, and site-local ranges (including IPv4-mapped IPv6 addresses such as `::ffff:127.0.0.1`).
   - Internal hostnames (`localhost`, `*.local`, `*.internal`) are blocked.
   - Redirects are followed manually (`follow_redirects=False`, max 3 hops) with full URL & DNS revalidation on every hop to mitigate open-redirect SSRF and DNS rebinding.
   - Responses are capped by timeout (`OUTBOUND_FETCH_TIMEOUT_SECONDS=12`) and max byte size (`OUTBOUND_MAX_BYTES=1048576`).
   - No unrestricted arbitrary URL fetch endpoint is exposed to the browser.
4. **Loopback Enforcement for Ollama**
   - `validate_local_ollama_url` rejects non-loopback Ollama endpoints when loading settings or updating via `PATCH /api/v1/settings` (verified returning HTTP `403`).
5. **SQL Injection & Database Least Privilege**
   - All queries use SQLAlchemy 2.x ORM / parameterized statements.
   - Portable PostgreSQL uses dedicated least-privilege role `researcher_app` (`NOSUPERUSER NOCREATEDB NOCREATEROLE`) owning only the `researcher_agent` database with `scram-sha-256` authentication.
6. **Secret Management & Redaction**
   - `.env` is gitignored and generated locally with cryptographically random `SECRET_KEY` and `POSTGRES_PASSWORD`.
   - `.env.example` contains placeholders only.
   - API endpoints (`GET /api/v1/settings`) expose only boolean presence flags (`tavily_configured`, `brave_configured`), never raw keys.
   - `structlog` redacts sensitive keys (`password`, `secret`, `api_key`, `token`, `database_url`, etc.) automatically.
7. **Path Traversal & Safe File Exports**
   - `sanitize_filename` strips path separators, unsafe characters, and Windows reserved device names (`CON`, `PRN`, `NUL`, `COM*`, `LPT*`).
   - `resolve_safe_path` verifies resolved target paths stay strictly inside `REPORTS_DIR`.
   - Report writers append numeric suffixes instead of silently overwriting existing files.
8. **XSS & Response Hardening**
   - Raw HTML inside generated Markdown reports is escaped (`html.escape`) prior to HTML conversion.
   - API responses include `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store`.
   - Report export endpoints set `Content-Disposition: attachment` and `X-Content-Type-Options: nosniff`.
9. **No Arbitrary Execution**
   - No shell-execution or arbitrary code-execution endpoints exist anywhere in the backend or dashboard.

## Remaining Risks & Recommendations (Local Threat Model)

1. **No user authentication layer:** Acceptable for single-user loopback-only development, but authentication (session tokens/OAuth) must be added before ever exposing beyond `127.0.0.1`.
2. **DNS TOCTOU window:** While redirects and resolved IPs are revalidated prior to each request, connecting directly to the validated IP with a custom TLS SNI/Host pin would further harden against sub-millisecond DNS rebinding if untrusted networks are targeted.
3. **LLM Prompt Injection from external web text:** Fetched web content is bounded and passed with strict JSON schemas and citation URL allow-listing (preventing fabricated citation URLs), though adversarial web content could still attempt to influence extracted claim wording.
