# Researcher AI — Safe Ollama Model Store Unification Report

- **Workspace:** `C:\AI\resercher-agent`
- **Branch / Starting HEAD:** `main` / `edb0039d0cefeb3e7e4aa97c7e357dc5afdd315d`
- **Unified Store:** `D:\ollama models` (`OLLAMA_MODELS=D:\ollama models`)
- **Active Ollama Endpoint:** `http://127.0.0.1:11434` (`v0.40.25`, single daemon PID `21700`)
- **Preserved Unrelated Files:** `M reports/PHASE_7_0_7_COMBINED_ENGINEERING_REPORT.md`, `?? reports/LOCAL_DEPLOYMENT_*.md`
- **Original Stores Preserved:** Both `C:\Users\BushehrComputer\.ollama\models` (Store A) and `D:\ollama models` (Store B) retained intact — zero deletions, moves, or overwrites.

---

## 1. Initial Store Inventories & Disk Assessment

- **Disk Free Before Copy:** `C: = 324.98 GB`, `D: = 430.49 GB`
- **Required Copy Size:** `4.36 GB` (`4,683,088,190` bytes across 6 blobs + 2 manifests)
- **Conflicts Found:** **Zero** (none of the 6 blobs or 2 manifests for `qwen2.5:7b-instruct` existed in Store B)

| Store | Path | Models |
|---|---|---|
| Store A (standalone) | `C:\Users\BushehrComputer\.ollama\models` | `qwen2.5:7b-instruct` |
| Store B (unified target) | `D:\ollama models` | `dirty:latest`, `mimo:latest`, `ornith:latest`, `qwen3.5:9b` |

## 2. Verified Copy Procedure & Integrity Check

Copied blobs first, then manifests, using `shutil.copy2` (no overwrite guard), verifying exact file size AND full SHA-256 digest on every file (`elapsed_s = 17.15`):

- `sha256-2bada8a7450677000f678be90653b85d364de7db25eb5ea54136ada5f3933730` (`4,683,073,952 B`) — `sha256_ok=True`, `matches_digest=True`
- `sha256-2f15b3218f0552c60647ce60ada83632d2c09755b16259b13e3e4458e9ae419d` (`487 B`) — `sha256_ok=True`, `matches_digest=True`
- `sha256-66b9ea09bd5b7099cbb4fc820f31b575c0366fa439b08245566692c6784e281e` (`68 B`) — `sha256_ok=True`, `matches_digest=True`
- `sha256-832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e` (`11,343 B`) — `sha256_ok=True`, `matches_digest=True`
- `sha256-845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e` (`858 B`) — `sha256_ok=True`, `matches_digest=True`
- `sha256-eb4402837c7829a690fa845de4d7f3fd842c2adee476d5341da8a46ea9255175` (`1,482 B`) — `sha256_ok=True`, `matches_digest=True`
- `manifests\registry.ollama.ai\library\qwen2.5\7b-instruct` (`1,021 B`) — `sha256_ok=True`
- `manifests-v2\ollama.com\library\qwen2.5\7b-instruct` (`858 B`) — `sha256_ok=True`

## 3. Unified Ollama Server Startup & 5-Model Verification

- Restarted single standalone `ollama.exe serve` daemon with `$env:OLLAMA_MODELS = "D:\ollama models"` (`total blobs: 24`, PID `21700` on `127.0.0.1:11434`).
- `ollama list`, `GET /api/tags`, and Researcher AI `GET /api/v1/models` all matched **100%** with zero backend restart:

| Model | Params | Quant | Size | Available | Default |
|---|---|---|---:|---|---|
| `qwen2.5:7b-instruct` | `7.6B` | `Q4_K_M` | `4.68 GB` | `True` | **`True`** |
| `dirty:latest` | `9.2B` | `Q4_K_M` | `5.76 GB` | `True` | `False` |
| `mimo:latest` | `9.0B` | `Q4_K_M` | `5.84 GB` | `True` | `False` |
| `ornith:latest` | `9.0B` | `Q4_K_M` | `5.91 GB` | `True` | `False` |
| `qwen3.5:9b` | `9.0B` | `Q4_K_M` | `6.55 GB` | `True` | `False` |

## 4. Sequential Live Inference Tests (All 5 Passed)

Executed sequentially via `POST /api/v1/models/test-inference` (RTX 3060 12GB VRAM, 16GB RAM):

| Model | HTTP | Result | Latency | GPU VRAM Before → After | Response |
|---|---:|---|---:|---|---|
| `qwen2.5:7b-instruct` | `200` | **PASS** | `5,122 ms` | `1,510 → 6,985 MiB` | `"I am operational and ready to assist you."` |
| `qwen3.5:9b` | `200` | **PASS** | `30,645 ms` | `6,985 → 8,340 MiB` | `"I am operational and ready to assist you."` |
| `ornith:latest` | `200` | **PASS** | `11,945 ms` | `8,340 → 7,478 MiB` | `"I am operational and ready to assist."` |
| `mimo:latest` | `200` | **PASS** | `10,668 ms` | `7,478 → 7,408 MiB` | `"I'm operational and ready to help."` |
| `dirty:latest` | `200` | **PASS** | `15,773 ms` | `7,408 → 9,517 MiB` | `"I am operational and ready to assist."` |

## 5. Real Non-Default End-to-End Research Tasks (PostgreSQL 16)

Both executed through `POST /api/v1/research/submit` on the live stack (`qwen2.5:7b-instruct` remained default throughout):

| Model | Task ID | Elapsed | Status | Stop Reason / Outcome | Sources | Findings | Report ID |
|---|---|---:|---|---|---:|---:|---|
| `qwen3.5:9b` | `569b1b30-a235-4bfe-845b-23cbae49daf0` | `30,212.8 ms` | `completed` | `insufficient_evidence` / `insufficient` | `2` | `0` | `cb773ba6-f0af-470d-a138-d941d07db057` |
| `ornith:latest` | `e9a4bd9e-ba60-4b44-8127-db6f4b378fa8` | `106,459.7 ms` | `completed` | `max_iterations_reached` / `partial` | `2` | `15` | `4d4053dc-f9a0-45a2-9080-5bd4ad49fc58` |

## 6. Startup & Recovery Instructions

```powershell
# Start standalone Ollama using the unified 5-model store:
$env:OLLAMA_MODELS = "D:\ollama models"
ollama serve

# Verify all 5 models:
ollama list
Invoke-RestMethod http://127.0.0.1:8000/api/v1/models
```

- **Recovery:** Original Store A (`C:\Users\BushehrComputer\.ollama\models`) remains untouched. To revert, stop `ollama.exe` and start `ollama serve` without `OLLAMA_MODELS`.
- **Conflict Tip:** Only run **either** the standalone `ollama serve` or Ollama Desktop on port `11434` at a time (both now point to `D:\ollama models`).
