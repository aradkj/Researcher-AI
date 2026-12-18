# Known Limitations & Deferred Work

1. **Workspace Directory Spelling:**
   - The prompt references `C:\AI\researcher-agent`, while the active workspace directory on disk is `C:\AI\resercher-agent` (initially empty). All project files were placed inside the active workspace `C:\AI\resercher-agent`.
2. **Python Runtime Version:**
   - Direct downloads of Python `3.12.10` from `python.org` and `uv` from GitHub/PyPI experienced transient CDN timeouts/resets during setup. The already-installed `Python 3.15.3` had 100% prebuilt binary wheels for every backend dependency (including `sqlalchemy`, `psycopg-binary`, `pydantic-core`, `langgraph`, `ruff`, `mypy`, `pytest`), so `backend\.venv` cleanly reuses `Python 3.15.3`.
3. **Portable PostgreSQL Cluster vs. Windows Service:**
   - Because the session ran without Administrator privileges (`IsAdmin: False`), PostgreSQL `16.16` was deployed from official SHA-256-verified EnterpriseDB Windows x64 zip binaries into `.runtime\postgresql\` rather than installing a system-wide Windows service. It binds strictly to `127.0.0.1:5432` and is managed safely by project scripts.
4. **Search Provider Credentials:**
   - Neither `TAVILY_API_KEY` nor `BRAVE_API_KEY` is configured in this environment. Both providers are fully implemented and tested with deterministic mocks; live research currently uses the verified no-key **DuckDuckGo Lite** fallback, which works well for concise queries but may occasionally rate-limit high-volume usage.
5. **Web Source Extraction:**
   - Some JS-rendered or bot-protected sites (such as `medium.com` in live run #2) return `fetch_failed` and are recorded honestly with their status and snippet rather than bypassed.
6. **Frontend Bundle Size Warning:**
   - Vite builds cleanly with a chunk-size advisory (`~2.2 MB` minified / `687 KB` gzip) because Ant Design, Recharts, and `react-markdown` are bundled together. Code-splitting via `React.lazy` can reduce initial load size in a future optimization pass.
7. **Single-User Loopback Auth:**
   - No login/RBAC layer is included in this local-only version; all endpoints are restricted to loopback interfaces and exact CORS origins.
