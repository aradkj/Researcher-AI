# Environment Inventory — Baseline Audit

**Date:** 2026-12-18 (local)
**Host:** Windows 11 Pro 64-bit (`10.0.22631`)
**User / Privileges:** `desktop-mjjfp81\bushehrcomputer` (`IsAdmin: False` — standard non-elevated session)
**Active Workspace:** `C:\AI\resercher-agent` (note: prompt mentions `C:\AI\researcher-agent`, which does not exist; the active workspace directory is spelled `C:\AI\resercher-agent` and was initially empty)

## Hardware Summary

| Resource | Measured Value |
|---|---|
| CPU | Intel Core i5-14400F (10 cores / 16 logical processors) |
| System RAM | ~15.8 GiB usable (16,561,584 KB total; ~6.4 GiB free at audit) |
| GPU | NVIDIA GeForce RTX 3060, 12,288 MiB VRAM (11,038 MiB free), Driver `616.92` |
| Disk C: | 96.25 GB used / 379.90 GB free |
| Disk D: | 0.11 GB used / 476.75 GB free |

## Tool & Service Inventory

| Tool / Service | Installed Version | Executable / Location | Availability | Required Action | Verification |
|---|---|---|---|---|---|
| Windows OS | Windows 11 Pro 10.0.22631 x64 | System | Available | None | Verified via `Get-CimInstance` |
| Python (system) | 3.15.3 | `C:\Python315\python.exe` | Available | Install Python 3.12 (user-scope) for stable wheel compatibility | `py --list` showed only `3.15` |
| Python 3.12 | Not installed | — | Missing | Install official Python 3.12.10 (64-bit, per-user) | Pending Phase 1 |
| Node.js | v26.15.0 | `C:\Program Files\nodejs\node.exe` | Available | Reuse (note: use `npm.cmd` because PowerShell ExecutionPolicy blocks `npm.ps1`) | `node --version` |
| npm | 11.21.3 | `C:\Program Files\nodejs\npm.cmd` | Available | Reuse via `npm.cmd` | `npm.cmd --version` |
| Git | 2.56.1.windows.2 | `C:\Program Files\Git\cmd\git.exe` | Available | Reuse | `git --version` |
| PostgreSQL | Not installed | — | Missing | Install portable official EDB PostgreSQL 16 binaries (non-admin) into project-local `.postgres/` or install if feasible | No `psql`, no service, port 5432 free |
| Docker | Not installed | — | Missing | Not needed (using local native/portable PostgreSQL) | Not found |
| Ollama | 0.40.22 | `C:\Users\BushehrComputer\AppData\Local\Programs\Ollama\ollama.exe` | Running (`127.0.0.1:11434`, PID 2080) | Pull one suitable 12GB-VRAM model (e.g. `qwen2.5:7b-instruct` or `llama3.1:8b`) and verify inference | `GET /api/tags` reachable, 0 models pulled |
| `uv` | Not installed | — | Optional | Not required if Python 3.12 `venv` + `pip` works | Not found |
| Chrome / Edge | Installed | `C:\Program Files\Google\Chrome\Application\chrome.exe` / Edge | Available | Useful for Playwright verification | `Test-Path` = `True` |
| Search API keys | None set | Environment | Unconfigured | Implement Tavily + Brave providers plus usable no-key fallback (DuckDuckGo / Wikipedia) | Checked `TAVILY_API_KEY`, `BRAVE_API_KEY`, `SERPER_API_KEY` |

## Port Baseline

| Port | Status | Process / Binding |
|---|---|---|
| 5173 | FREE | Ready for Vite frontend (`127.0.0.1:5173`) |
| 8000 | FREE | Ready for FastAPI backend (`127.0.0.1:8000`) |
| 5432 | FREE | Ready for PostgreSQL (`127.0.0.1:5432`) |
| 11434 | LISTEN | `ollama` PID 2080 on `127.0.0.1:11434` |

## Execution Policy Note

All PowerShell ExecutionPolicy scopes are `Undefined` (effectively `Restricted`). We will **not** weaken system execution policies. Scripts and commands invoke `npm.cmd` rather than `npm.ps1`, and documentation explains how to invoke `.ps1` scripts via `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\...` per-process without changing machine policy.
