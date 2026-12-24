# Phase 8.2 — Live Research Timeout Root-Cause Report

## 1. Stage-by-Stage Investigation

Phase 8.1 timed out at `240s` with `qwen3.5:9b` and DuckDuckGo Lite. Re-running with `P82_TASK_TIMEOUT=480` immediately surfaced the exact failing node and exception:

```
app.core.exceptions.OllamaTimeoutError: Ollama chat read timed out after 120.0s for model 'qwen3.5:9b'.
During task with name 'question_analysis'
  File "app/agents/nodes/question_analysis.py", line 26, in question_analysis_node
    data = await call_llm_json(deps, state["model_name"], prompt)
  File "app/agents/nodes/common.py", line 298, in call_llm_json
    result = await deps.ollama.chat(...)
```

It was **not** a DuckDuckGo stall, deadlock, rate-limiter bug, or retry storm.

## 2. Controlled Live Probe (`qwen3.5:9b`, Ollama `0.40.25`)

Using the exact `question_analysis` prompt shape (`format: "json"`, `num_ctx: 4096`, `temperature: 0.2`):

| `think` parameter | HTTP status | Latency | `eval_count` | `content_len` | `thinking_len` | Outcome |
|---|---:|---:|---:|---:|---:|---|
| `think: false` | `200` | `16,985.9 ms` | `156` | `486` | `0` | Valid clean JSON object |
| omitted (default) | `200` | `19,648.9 ms` | — | — | — | `JSONDecodeError` (empty/corrupt JSON) |

## 3. Root-Cause Fix

Updated `OllamaClient.chat()` in [client.py](file:///C:/AI/resercher-agent/backend/app/integrations/ollama/client.py#L726-L760):
- Added optional `think: bool | None = None` parameter.
- Defaulted `payload["think"] = False` when `json_mode=True` (unless caller explicitly overrides `think`), preventing thinking models such as `qwen3.5:9b` from spending the entire read timeout on hidden reasoning tokens or returning empty/corrupt JSON.
- Preserved backward compatibility with existing callers and tests.
