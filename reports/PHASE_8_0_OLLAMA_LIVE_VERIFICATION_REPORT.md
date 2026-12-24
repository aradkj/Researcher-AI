# Phase 8.0 — Ollama Live Verification Report

- **Status: PASS** (executed live against local Ollama server, no downloads, no config changes).
- **Endpoint:** `http://127.0.0.1:11434`
- **Health:** `reachable=True`, `version=0.40.25`, `latency_ms=72`
- **Installed Models:** `ornith:latest`, `mimo:latest`, `dirty:latest`, `qwen3.5:9b`
- **English Structured JSON (`qwen3.5:9b`):** **PASS** — `{'ok': True, 'lang': 'en'}` (`19477.3 ms`)
- **Persian Structured JSON (`qwen3.5:9b`):** **PASS** — `{'ok': True, 'lang': 'fa', 'topic': 'هوش مصنوعی'}` (`13128.6 ms`)
- **Missing Model Error (`nonexistent-model-xyz:0b`):** **PASS** — raised `OllamaHTTPError` (`http_status: 404`).
