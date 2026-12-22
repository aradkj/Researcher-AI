# Phase 7.0 — Research Execution Architecture Report

## 1. Mission & Baseline
- **Project:** Researcher AI (`https://github.com/aradkj/Researcher-AI.git`)
- **Workspace:** `C:\AI\resercher-agent`
- **Branch:** `main`
- **Starting Baseline HEAD:** `f4f75f14a9f84140e92efeb77dccc950bdfa5b8b`
- **Architecture Constraint:** Modular single-agent LangGraph research workflow (no multi-agent orchestration, no database migrations, no new dependencies).

## 2. Acquisition Lifecycle Covered
```
Research Plan
  -> search_node (Query Scheduling, Budget Enforcement, Provider Execution & Fallback)
  -> Result Normalization, Canonical URL Deduplication & Multi-Query Attribution
  -> source_collection_node (SSRF Check, Safe Fetch, Error Isolation, Extraction Diagnostics)
  -> Evidence Packaging & execution_diagnostics State Propagation
  -> Downstream Research Intelligence Core (Evidence Extraction -> Evaluation -> Claim Verification -> Synthesis -> Report)
```

## 3. Files Modified & Created
| File | Action | Lines Changed |
|---|---|---|
| `backend/app/integrations/search/providers.py` | Modified | +173 / -26 (approx.; total diff across 4 files: +262 / -26) |
| `backend/app/agents/state.py` | Modified | +1 |
| `backend/app/agents/nodes/search.py` | Modified | +39 |
| `backend/app/agents/nodes/source_collection.py` | Modified | +75 / -11 |
| `backend/tests/test_phase7_0_research_execution_core.py` | Created | 25 collected pytest items (16 test functions) |

Exact `git diff --stat`:
- `backend/app/agents/nodes/search.py`: `39 ++++++`
- `backend/app/agents/nodes/source_collection.py`: `75 +++++++++--`
- `backend/app/agents/state.py`: `1 +`
- `backend/app/integrations/search/providers.py`: `173 +++++++++++++++++++++++---`
- Total: `4 files changed, 262 insertions(+), 26 deletions(-)`

## 4. Key Architectural Design Decisions
1. **Non-breaking state extension:** Added optional `execution_diagnostics: dict[str, Any]` to `ResearchState` in `backend/app/agents/state.py` so existing checkpoints and downstream nodes remain backward-compatible.
2. **Preserve `FallbackSearchProvider.last_attempts` contract:** Kept `last_attempts` strictly as `list[dict[str, str]]` (`[{"provider": ..., "outcome": ...}]`) to preserve compatibility with Wave 4.5.1, Wave 4.5.2, and Wave 4.5 benchmark assertions. Per-attempt timings are stored separately in `last_attempt_durations_ms: list[dict[str, Any]]`.
3. **Structured provider metadata:** Added `ProviderCapabilities` dataclass and `SearchProvider.capabilities()` method (overridden on `FallbackSearchProvider`).
4. **Opt-in rate limiting:** Added `ProviderRateLimiter` (bounded async per-provider concurrency + minimum interval) accepted optionally by `FallbackSearchProvider(rate_limiter=...)`.
5. **No schema migration / no new dependencies:** Verified `alembic heads` remains `a1c4e9f2b801 (head)`.

## 5. Preserved Existing Protections
- Single-agent LangGraph graph structure (`app/agents/graph.py`: 100% coverage).
- Wave 4.5.2 fallback outcome precedence (empty + transient failure raises `SearchTransientError`; immediate `SearchAuthError`).
- Existing SSRF, DNS pinning, redirect validation, TLS, URL canonicalization, and secret redaction safeguards.
- Persian technical-token preservation during DuckDuckGo query simplification.
