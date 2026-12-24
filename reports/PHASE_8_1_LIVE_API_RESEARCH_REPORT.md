# Phase 8.1 — Live API / Workflow Research Report

## 1. Test Configuration

Executed the real production entry point `_execute_research_task` on an isolated disposable temporary SQLite database against live local services:

- **Model:** `qwen3.5:9b` via live Ollama (`http://127.0.0.1:11434`, `v0.40.25`)
- **Search Provider:** `duckduckgo` (DuckDuckGo Lite live HTTP)
- **Settings:** `research_depth="quick"`, `max_iterations=1`, `max_searches=2`, `max_sources=2`, `task_timeout=240s`
- **Task ID:** `2ea9f8fd-8389-4cd6-ab8a-fde06a7911c5`

## 2. Observed Execution Result

| Field | Value |
|---|---|
| `status` | `failed` |
| `elapsed_ms` | `240207.9` (240.2s) |
| `stop_reason` | `search_failed` |
| `research_outcome` | `failed` |
| `error_message` | `Research task exceeded execution timeout.` |
| `sources_count` | `0` |
| `findings_count` | `0` |
| `reports_count` | `0` |
| `events_count` | `7` |
| `event_seqs` | `[1, 2, 3, 4, 5, 6, 7]` (`monotonic: true`) |
| `diagnostics_schema_version` | `"1.0"` |
| `diagnostics_terminal.duration_ms` | `240189` |
| `diagnostics_terminal.completion_summary` | `Research task exceeded execution timeout.` |

## 3. Genuine Findings Surfaced by Live Execution

1. **P8.1-F01 (LOW/MEDIUM — Stop-Reason Mapping on Timeout):**
   When `asyncio.wait_for()` raises `TimeoutError` (`backend/app/services/research_service.py:1255`) while `final_state` is `None`, the fallback logic at lines `646` and `760` maps `final_status == "failed"` directly to `stop_reason = "search_failed"` — even though the failure was an execution timeout, not a search provider failure. No unverified speculative enum change was made during closure.
2. **P8.1-F02 (Performance — Local Hardware Latency):**
   Standalone single-turn probes in Phase 8.0 succeeded (`qwen3.5:9b` EN JSON `19,477.3 ms`, FA JSON `13,128.6 ms`; DuckDuckGo EN `995.7 ms`, FA `964.3 ms`), but a full multi-stage LangGraph research task exceeded the `240s` timeout ceiling on `NVIDIA RTX 3060 12GB` (`qwen3.5:9b`).

## 4. Verdict

- **End-to-End Live Research Completion:** `FAILED (TIMEOUT)` at `240s` — honest failure, timeout enforced cleanly, terminal state persisted cleanly, zero stuck `running` tasks, strictly monotonic event sequence.
- Not misreported as a pass.
