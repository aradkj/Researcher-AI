# Researcher AI — Phase 9.1 Model Reliability & Research Quality Evaluation

- **Generated At (UTC):** `2026-12-25T16:56:50.610968+00:00`
- **Execution Mode:** `live`
- **Repository Commit SHA:** `3b9b5867891fa6e2b6365fe0130d0df5545768f4`
- **Ollama Version:** `0.40.25`
- **Ollama Endpoint:** `http://127.0.0.1:11434`
- **Configured Default Model:** `qwen2.5:7b-instruct` *(unchanged)*
- **Parameters:** `{'max_iterations': 1, 'max_searches': 4, 'max_sources': 6, 'task_timeout_seconds': 300, 'ollama_timeout_seconds': 90, 'sequential': True}`

## 1. Per-Model Comparison Matrix

| Model | Availability | Structured Output | English | Persian | Research Completion | Evidence Distribution | Citation Validity | Mean SO Latency | Research Elapsed | Deadline Safety | Failure Rate | Composite Index |
|---|---|---|---|---|---|---|---|---:|---:|---|---:|---:|
| `qwen2.5:7b-instruct` *(default)* | PASS | 100.0% | 2/2 structured; 1/1 research completed | 2/2 structured | 100.0% | sup=9, part=0, con=0, unsup=0, unver=0 (total=9) | 100.0% | 5100 ms | 64.5s | `safe_completion` | 0.0% | **1.000** |
| `qwen3.5:9b` | PASS | 100.0% | 2/2 structured; 1/1 research completed | 2/2 structured | 100.0% | sup=12, part=2, con=2, unsup=0, unver=2 (total=18) | 100.0% | 6922 ms | 108.7s | `safe_completion` | 0.0% | **0.956** |
| `ornith:latest` | PASS | 100.0% | 2/2 structured; 1/1 research completed | 2/2 structured | 100.0% | sup=13, part=2, con=6, unsup=4, unver=3 (total=28) | 100.0% | 8564 ms | 160.8s | `safe_completion` | 0.0% | **0.907** |
| `mimo:latest` | PASS | 50.0% | 1/2 structured; 1/1 research completed | 1/2 structured | 100.0% | sup=3, part=0, con=2, unsup=3, unver=0 (total=8) | 100.0% | 18230 ms | 261.2s | `safe_completion` | 40.0% | **0.750** |
| `dirty:latest` | PASS | 75.0% | 1/2 structured; 1/1 research completed | 2/2 structured | 100.0% | sup=8, part=4, con=0, unsup=1, unver=0 (total=13) | 100.0% | 6284 ms | 100.5s | `safe_completion` | 20.0% | **0.922** |

> **Composite Index Formula (transparent, separate dimensions above remain primary):**
> `0.25 * structured_output + 0.25 * research_completion + 0.20 * evidence_support_rate + 0.15 * citation_validity + 0.15 * deadline_safety`
> Models with fewer findings but stronger verified support are NOT penalized relative to models generating many unverified findings.

## 2. Detailed Live Research Runs

| Model | Case ID | Lang | Task ID | Report ID | Status | Stop Reason | Outcome | Elapsed | Sources (usable) | Findings (sup/part/con/unsup/unver) | Deadline |
|---|---|---|---|---|---|---|---|---:|---:|---|---|
| `qwen2.5:7b-instruct` | `en-factual-established` | `en` | `3fd3dfa6-32a7-486c-9c4c-4d8719969f0e` | `a2637acf-0e0f-4c0c-b66c-417470fad80e` | `completed` | `max_iterations_reached` | `partial` | 64.5s | 6 (6) | 9 (9/0/0/0/0) | `safe_completion` |
| `qwen3.5:9b` | `en-factual-established` | `en` | `cdaa9e32-f355-41bc-b32c-2d52e630fbbb` | `8a2aba29-6332-477e-9dfb-f74fb2a68725` | `completed` | `max_iterations_reached` | `partial` | 108.7s | 6 (6) | 18 (12/2/2/0/2) | `safe_completion` |
| `ornith:latest` | `en-factual-established` | `en` | `7795e63a-dbc9-453f-9bcf-330cb59a096b` | `d8e2f97a-fae1-4b2b-b381-274c443c7b31` | `completed` | `max_iterations_reached` | `partial` | 160.8s | 6 (6) | 28 (13/2/6/4/3) | `safe_completion` |
| `mimo:latest` | `en-factual-established` | `en` | `16b99594-69d6-4f2e-8217-c7b1921516ea` | `49356813-5599-4550-a4f9-5ba33625348f` | `completed` | `max_iterations_reached` | `partial` | 261.2s | 6 (6) | 8 (3/0/2/3/0) | `safe_completion` |
| `dirty:latest` | `en-factual-established` | `en` | `5f7e10f9-1e97-457f-91e9-2f13e7591007` | `295f9ab5-198c-483c-b654-c1b1c3e2f398` | `completed` | `max_iterations_reached` | `partial` | 100.5s | 6 (6) | 13 (8/4/0/1/0) | `safe_completion` |

## 3. Structured Output Check Details

| Model | Case ID | Lang | Schema | Valid JSON | Schema OK | Fields OK | Lang OK | Retry | Latency | Error |
|---|---|---|---|---|---|---|---|---|---:|---|
| `qwen2.5:7b-instruct` | `so-en-analysis` | `en` | `QuestionAnalysisOutput` | YES | YES | YES | YES | NO | 12054 ms | — |
| `qwen2.5:7b-instruct` | `so-fa-analysis` | `fa` | `QuestionAnalysisOutput` | YES | YES | YES | YES | NO | 2794 ms | — |
| `qwen2.5:7b-instruct` | `so-en-extraction` | `en` | `ExtractionOutput` | YES | YES | YES | YES | NO | 2875 ms | — |
| `qwen2.5:7b-instruct` | `so-fa-synthesis` | `fa` | `SynthesisOutput` | YES | YES | YES | YES | NO | 2679 ms | — |
| `qwen3.5:9b` | `so-en-analysis` | `en` | `QuestionAnalysisOutput` | YES | YES | YES | YES | NO | 16065 ms | — |
| `qwen3.5:9b` | `so-fa-analysis` | `fa` | `QuestionAnalysisOutput` | YES | YES | YES | YES | NO | 4294 ms | — |
| `qwen3.5:9b` | `so-en-extraction` | `en` | `ExtractionOutput` | YES | YES | YES | YES | NO | 3638 ms | — |
| `qwen3.5:9b` | `so-fa-synthesis` | `fa` | `SynthesisOutput` | YES | YES | YES | YES | NO | 3689 ms | — |
| `ornith:latest` | `so-en-analysis` | `en` | `QuestionAnalysisOutput` | YES | YES | YES | YES | NO | 16612 ms | — |
| `ornith:latest` | `so-fa-analysis` | `fa` | `QuestionAnalysisOutput` | YES | YES | YES | YES | NO | 7877 ms | — |
| `ornith:latest` | `so-en-extraction` | `en` | `ExtractionOutput` | YES | YES | YES | YES | NO | 6302 ms | — |
| `ornith:latest` | `so-fa-synthesis` | `fa` | `SynthesisOutput` | YES | YES | YES | YES | NO | 3463 ms | — |
| `mimo:latest` | `so-en-analysis` | `en` | `QuestionAnalysisOutput` | NO | NO | NO | NO | NO | 37787 ms | invalid_json |
| `mimo:latest` | `so-fa-analysis` | `fa` | `QuestionAnalysisOutput` | NO | NO | NO | NO | NO | 28678 ms | invalid_json |
| `mimo:latest` | `so-en-extraction` | `en` | `ExtractionOutput` | YES | YES | YES | YES | NO | 3125 ms | — |
| `mimo:latest` | `so-fa-synthesis` | `fa` | `SynthesisOutput` | YES | YES | YES | YES | NO | 3332 ms | — |
| `dirty:latest` | `so-en-analysis` | `en` | `QuestionAnalysisOutput` | YES | YES | YES | YES | NO | 13176 ms | — |
| `dirty:latest` | `so-fa-analysis` | `fa` | `QuestionAnalysisOutput` | YES | YES | YES | YES | NO | 3576 ms | — |
| `dirty:latest` | `so-en-extraction` | `en` | `ExtractionOutput` | YES | NO | YES | YES | NO | 4444 ms | schema_validation_error |
| `dirty:latest` | `so-fa-synthesis` | `fa` | `SynthesisOutput` | YES | YES | YES | YES | NO | 3938 ms | — |

## 4. Per-Model Qualitative Assessment & Use Cases

### `qwen2.5:7b-instruct` *(default — keep unchanged)*
- **Parameters / Quantization:** `7.6B` / `Q4_K_M`
- **Confidence Qualification:** low-to-moderate (single bounded research task + 4 structured checks)
- **Strengths:** Highest composite index (`1.000`), `100%` structured-output validity in both EN and FA, fastest mean structured-output latency (`5,100 ms`), fastest end-to-end live research (`64.5s`), `9/9` (`100%`) verified supported findings with `0` unsupported or contradicted claims.
- **Weaknesses:** More conservative / fewer total findings (`9`) compared with `qwen3.5:9b` (`18`) or `ornith:latest` (`28`).
- **Recommended Use Cases:** Default model for all daily interactive EN/FA research tasks, `quick` and `standard` modes, and tight `300s` timeouts.

### `qwen3.5:9b`
- **Parameters / Quantization:** `9.0B` / `Q4_K_M`
- **Confidence Qualification:** low-to-moderate (single bounded research task + 4 structured checks)
- **Strengths:** `100%` structured-output validity in both EN and FA, strong research depth (`18` findings: `12` supported, `2` partial, `2` contradicted, `0` unsupported), solid speed (`108.7s`), `safe_completion`.
- **Weaknesses:** Slower than `qwen2.5:7b-instruct` (`~1.7x` elapsed time); requires `think=false` + `num_predict=1536` in JSON mode (already defaulted in `OllamaClient.chat()`).
- **Recommended Use Cases:** Best alternative for deeper synthesis and multi-angle research when users raise task timeout to `600s` for `deep` mode.

### `ornith:latest`
- **Parameters / Quantization:** `9.0B` / `Q4_K_M`
- **Confidence Qualification:** low-to-moderate (single bounded research task + 4 structured checks)
- **Strengths:** `100%` structured-output validity in both EN and FA, highest raw extraction volume (`28` findings), `safe_completion` under the bounded `max_sources=6` profile.
- **Weaknesses:** Slowest among reliable models (`160.8s` for `6` sources) and lower precision (`13/28` supported, `6` contradicted, `4` unsupported, `3` unverifiable). Higher timeout risk on larger `standard`/`deep` runs (protected by Phase 9.0 `DeadlinePolicy`).
- **Recommended Use Cases:** Exploratory brainstorming / high-recall extraction when `DeadlinePolicy` or a longer timeout is acceptable; always review contradicted/unsupported claims.

### `mimo:latest`
- **Parameters / Quantization:** `9.0B` / `Q4_K_M`
- **Confidence Qualification:** low-to-moderate (single bounded research task + 4 structured checks)
- **Strengths:** Completed the bounded live research task without hitting the `300s` guillotine (`261.2s`), passed `ExtractionOutput` and Persian `SynthesisOutput` checks.
- **Weaknesses:** Lowest structured-output reliability (`50%` — `invalid_json` on both `so-en-analysis` at `37.8s` and `so-fa-analysis` at `28.7s`), slowest overall (`261.2s`, `4x` slower than default), lowest support ratio (`3/8` supported, `2` contradicted, `3` unsupported), highest failure rate (`40%`).
- **Recommended Use Cases:** Not recommended as primary research model; reserve for ad-hoc manual comparison only.

### `dirty:latest`
- **Parameters / Quantization:** `9.2B` / `Q4_K_M`
- **Confidence Qualification:** low-to-moderate (single bounded research task + 4 structured checks)
- **Strengths:** Fast live research (`100.5s`, second fastest), strong Persian structured output (`2/2`), strong evidence precision (`8` supported + `4` partial / `13` total, `0` contradicted, `1` unsupported).
- **Weaknesses:** Failed strict schema validation on `so-en-extraction` (`schema_validation_error` — unexpected/malformed field rejected by strict Pydantic `extra="forbid"`).
- **Recommended Use Cases:** Viable secondary fast model for exploratory EN/FA research when minor schema retry overhead is acceptable.

## 5. Limitations & Evidence Qualifications

- Live web search results depend on DuckDuckGo Lite availability and may vary across runs.
- Small controlled sample size (4 structured-output checks + 1 bounded live research task per model); treat rankings as directional evidence, not universal benchmarks.
- All models were executed sequentially on a single RTX 3060 12 GB / 16 GB RAM workstation; cold-start model swap latency is included in `first_response_latency_ms` (visible on the first `so-en-analysis` check of each model).
- All 5 live research runs hit `max_iterations_reached` because `max_iterations=1` was intentionally fixed for bounded reproducibility; `safe_completion` indicates completion well inside the `300s` timeout without triggering deadline fallbacks.
- Measured facts are separated from qualitative assessments; `default_model` (`qwen2.5:7b-instruct`) remains unchanged.

## 6. Overall Conclusions & Reproduction Commands

- **Conclusion:** Keep `qwen2.5:7b-instruct` as the default model. Use `qwen3.5:9b` as the primary deep-mode alternative (with `600s` timeout when needed). Phase 9.0 `DeadlinePolicy` and Phase 9.1 evaluation tooling keep all 5 models observable and safe without model-specific production hacks.
- **Offline framework validation (zero network / zero Ollama):**
  ```powershell
  Set-Location backend
  .\.venv\Scripts\python.exe scripts/run_model_evaluation.py --mode offline
  .\.venv\Scripts\python.exe -m pytest tests/test_phase9_1_model_evaluation.py -q
  ```
- **Reproduce full sequential 5-model live evaluation:**
  ```powershell
  Set-Location backend
  .\.venv\Scripts\python.exe scripts/run_model_evaluation.py --mode live --models qwen2.5:7b-instruct qwen3.5:9b ornith:latest mimo:latest dirty:latest --cases en-factual-established --max-iterations 1 --max-searches 4 --max-sources 6 --ollama-timeout 90 --json-out ../reports/PHASE_9_1_MODEL_EVALUATION_RESULTS.json --md-out ../reports/PHASE_9_1_MODEL_RELIABILITY_AND_RESEARCH_QUALITY_REPORT.md
  ```
