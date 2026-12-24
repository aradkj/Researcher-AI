# Phase 8.0 — Performance Report

Observed real local latencies (RTX 3060 `12288 MiB` VRAM, single sequential inference):
- Ollama health check (`v0.40.25`): **`72 ms`**
- Ollama `qwen3.5:9b` English JSON (cold/first call): **`19,477.3 ms`**
- Ollama `qwen3.5:9b` Persian JSON (warm): **`13,128.6 ms`**
- DuckDuckGo Lite EN search (3 hits): **`995.7 ms`**
- DuckDuckGo Lite FA search (3 hits): **`964.3 ms`**
- Full offline backend pytest suite (`834 passed`): **`50.41 s`**
- Frontend production build: **`12.96 s`**
