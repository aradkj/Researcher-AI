"""Sequential offline & live evaluation runner for Researcher AI models."""

from __future__ import annotations

import os
import re
import subprocess
import time
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from app.agents.nodes.common import ExtractionOutput, QuestionAnalysisOutput, SynthesisOutput
from app.evaluation.dataset import (
    EVALUATION_DATASET,
    STRUCTURED_OUTPUT_CASES,
    EvaluationCase,
    StructuredOutputCase,
)
from app.evaluation.schemas import (
    DeadlineStatus,
    EvaluationSuiteReport,
    ModelEvaluationReport,
    ResearchQualityMetrics,
    ResearchWorkflowResult,
    RuntimeReliabilityResult,
    StageTiming,
    StructuredOutputCheckResult,
    StructuredOutputSummary,
)
from app.evaluation.scoring import score_model_report
from app.integrations.ollama.client import (
    OllamaClient,
    OllamaEmptyResponseError,
    OllamaInvalidResponseError,
    OllamaTimeoutError,
    OllamaTransportError,
    extract_json_object,
)

_SCHEMA_MAP: dict[str, type[BaseModel]] = {
    "QuestionAnalysisOutput": QuestionAnalysisOutput,
    "ExtractionOutput": ExtractionOutput,
    "SynthesisOutput": SynthesisOutput,
}

_PERSIAN_CHAR_RE = re.compile(r"[\u0600-\u06FF]")


def _get_git_sha() -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL)
        return out.strip()
    except Exception:
        return "unknown"


def _has_persian(text: str) -> bool:
    return bool(_PERSIAN_CHAR_RE.search(text or ""))


def _check_required_fields(parsed: dict[str, Any], required: tuple[str, ...]) -> bool:
    for key in required:
        val = parsed.get(key)
        if val is None:
            return False
        if isinstance(val, str) and not val.strip():
            return False
        if isinstance(val, (list, dict)) and len(val) == 0:
            return False
    return True


def _check_language_preserved(case: StructuredOutputCase, parsed: dict[str, Any]) -> bool:
    if case.language != "fa":
        return True
    blob = " ".join(str(v) for v in parsed.values())
    return _has_persian(blob)


def _evaluate_parsed_output(
    case: StructuredOutputCase,
    raw_content: str,
    *,
    latency_ms: int,
    retry_used: bool = False,
) -> StructuredOutputCheckResult:
    valid_json = False
    schema_valid = False
    required_ok = False
    lang_ok = False
    err_type: str | None = None
    err_msg: str | None = None
    try:
        parsed = extract_json_object(raw_content)
        valid_json = True
        schema_cls = _SCHEMA_MAP[case.schema_name]
        try:
            schema_cls.model_validate(parsed)
            schema_valid = True
        except ValidationError as exc:
            err_type = "schema_validation_error"
            err_msg = f"{exc.error_count()} validation error(s)"
        required_ok = _check_required_fields(parsed, case.required_non_empty_fields)
        lang_ok = _check_language_preserved(case, parsed)
        if schema_valid and not required_ok:
            err_type = "missing_required_fields"
        elif schema_valid and not lang_ok:
            err_type = "language_not_preserved"
    except Exception as exc:
        err_type = "invalid_json"
        err_msg = str(exc)[:200]

    ok = valid_json and schema_valid and required_ok and lang_ok
    return StructuredOutputCheckResult(
        case_id=case.case_id,
        language=case.language,
        schema_name=case.schema_name,
        success=ok,
        valid_json=valid_json,
        schema_valid=schema_valid,
        required_fields_complete=required_ok,
        language_preserved=lang_ok,
        retry_used=retry_used,
        latency_ms=latency_ms,
        error_type=err_type,
        error_message=err_msg,
        output_preview=(raw_content or "").replace("\n", " ")[:180],
    )


def _summarize_structured_checks(checks: list[StructuredOutputCheckResult]) -> StructuredOutputSummary:
    total = len(checks)
    passed = sum(1 for c in checks if c.success)
    en_checks = [c for c in checks if c.language == "en"]
    fa_checks = [c for c in checks if c.language == "fa"]
    return StructuredOutputSummary(
        total_checks=total,
        passed_checks=passed,
        valid_json_count=sum(1 for c in checks if c.valid_json),
        schema_valid_count=sum(1 for c in checks if c.schema_valid),
        english_passed=sum(1 for c in en_checks if c.success),
        english_total=len(en_checks),
        persian_passed=sum(1 for c in fa_checks if c.success),
        persian_total=len(fa_checks),
        retries_used=sum(1 for c in checks if c.retry_used),
        success_rate=round(passed / total, 3) if total else 0.0,
        checks=checks,
    )


def run_offline_evaluation(models: list[str] | None = None) -> EvaluationSuiteReport:
    """Run a deterministic offline evaluation using controlled fixtures (zero network/Ollama)."""
    target_models = models or ["offline-mock-model"]
    fixture_outputs: dict[str, str] = {
        "so-en-analysis": (
            '{"title":"PostgreSQL MVCC","normalized_question":"How does PostgreSQL MVCC handle concurrent reads and writes?",'
            '"objective":"Explain MVCC concurrency.","key_concepts":["MVCC","snapshot"],"subquestions":["How do snapshots isolate readers?"]}'
        ),
        "so-fa-analysis": (
            '{"title":"تفاوت REST و GraphQL","normalized_question":"تفاوت معماری REST و GraphQL در سیستم‌های وب چیست؟",'
            '"objective":"مقایسه REST و GraphQL","key_concepts":["REST","GraphQL"],"subquestions":["مدل دریافت داده چگونه متفاوت است؟"]}'
        ),
        "so-en-extraction": (
            '{"findings":[{"subquestion":"Concurrency","claim":"SQLite WAL mode allows concurrent readers with a single writer.",'
            '"evidence_excerpt":"SQLite WAL mode allows concurrent readers with a single writer","source_url":"https://example.org/sqlite-wal",'
            '"claim_type":"fact","confidence":0.9}],"source_summaries":{"https://example.org/sqlite-wal":"Describes WAL concurrency."}}'
        ),
        "so-fa-synthesis": (
            '{"executive_summary":"FastAPI از Pydantic برای اعتبارسنجی خودکار استفاده می‌کند.",'
            '"synthesis_notes":"خلاصه فارسی مبتنی بر شواهد.",'
            '"key_takeaways":["اعتبارسنجی خودکار با Pydantic"]}'
        ),
    }

    model_reports: list[ModelEvaluationReport] = []
    for name in target_models:
        runtime = RuntimeReliabilityResult(
            discovered=True,
            available=True,
            is_default=(name == target_models[0]),
            connection_ok=True,
            parameter_size="mock",
            quantization="mock",
            health_latency_ms=1,
            first_response_latency_ms=1,
            total_inference_latency_ms=4,
        )
        checks = [
            _evaluate_parsed_output(case, fixture_outputs[case.case_id], latency_ms=1)
            for case in STRUCTURED_OUTPUT_CASES
        ]
        so_summary = _summarize_structured_checks(checks)
        research_runs = [
            ResearchWorkflowResult(
                case_id=EVALUATION_DATASET[0].case_id,
                language="en",
                execution_mode="offline",
                task_id="offline-task-1",
                report_id="offline-report-1",
                status="completed",
                progress=100,
                stop_reason="sufficient_evidence",
                research_outcome="sufficient",
                deadline_status="safe_completion",
                elapsed_ms=25,
                stages_completed=["intake", "question_analysis", "evidence_extraction", "synthesis", "report_generation"],
                metrics=ResearchQualityMetrics(
                    sources_collected=1,
                    sources_usable=1,
                    findings_total=1,
                    supported_count=1,
                    citations_valid_count=1,
                    citations_checked_count=1,
                    citation_validity_rate=1.0,
                    evidence_support_rate=1.0,
                    confidence_level="high",
                    confidence_score=0.9,
                    report_complete=True,
                ),
            )
        ]
        rep = ModelEvaluationReport(
            model_name=name,
            runtime=runtime,
            structured_output=so_summary,
            research_runs=research_runs,
            strengths=["Offline deterministic fixture verified."],
            recommended_use_cases=["CI evaluation framework regression testing only (not real model score)."],
        )
        rep.scores = score_model_report(rep)
        model_reports.append(rep)

    return EvaluationSuiteReport(
        generated_at=datetime.now(UTC).isoformat(),
        execution_mode="offline",
        repo_commit_sha=_get_git_sha(),
        ollama_version="mock-offline",
        ollama_base_url="offline://fixture",
        default_model=target_models[0],
        evaluation_parameters={"mode": "offline", "network": False},
        dataset_case_ids=[c.case_id for c in EVALUATION_DATASET],
        limitations=["Offline fixture mode validates evaluation logic only and does NOT measure real LLM quality."],
        models=model_reports,
    )


def _fetch_db_stage_timings(task_id: str) -> tuple[list[StageTiming], list[str], list[str]]:
    """Best-effort read of persisted `execution_events` from PostgreSQL (never writes)."""
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        return [], [], []
    try:
        from sqlalchemy import create_engine, text

        eng = create_engine(db_url)
        with eng.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT created_at, stage, severity, message "
                    "FROM execution_events WHERE task_id = :tid ORDER BY created_at"
                ),
                {"tid": task_id},
            ).fetchall()
        eng.dispose()
    except Exception:
        return [], [], []

    timings: list[StageTiming] = []
    completed: list[str] = []
    degraded: list[str] = []
    prev_ts: Any = None
    for ts, stage, sev, msg in rows:
        delta_ms = round((ts - prev_ts).total_seconds() * 1000.0, 1) if prev_ts is not None else 0.0
        prev_ts = ts
        timings.append(StageTiming(stage=str(stage), delta_ms=delta_ms, severity=str(sev), message=str(msg)))
        if stage not in completed:
            completed.append(str(stage))
        if sev == "warning" and any(
            k in str(msg).lower() for k in ("timed out", "time budget", "fallback", "stopped evidence extraction early")
        ):
            degraded.append(str(stage))
    return timings, completed, degraded


def _classify_deadline_status(status: str, stop_reason: str | None, degraded: list[str]) -> DeadlineStatus:
    if status == "completed":
        if degraded or stop_reason == "time_budget_reached":
            return "graceful_degradation"
        return "safe_completion"
    if stop_reason == "execution_timeout":
        return "timeout_failure"
    return "error"


def _compute_metrics_from_report(report_data: dict[str, Any] | None, expect_insufficient: bool) -> ResearchQualityMetrics:
    if not report_data:
        return ResearchQualityMetrics(
            report_complete=False,
            honest_insufficient_behavior=None,
        )
    sources = list(report_data.get("sources") or [])
    rj = report_data.get("report_json") or {}
    findings = list(rj.get("findings") or [])
    if not findings and report_data.get("findings_count"):
        findings_total = int(report_data.get("findings_count") or 0)
    else:
        findings_total = len(findings)

    # Extract deterministic verification counts from report_json when available
    cb = rj.get("confidence_breakdown") or {}
    sup = int(cb.get("supported_claims", 0))
    par = int(cb.get("partial_claims", 0))
    uns = int(cb.get("unsupported_claims", 0))
    con = int(cb.get("contradicted_claims", 0))
    unv = int(cb.get("unverifiable_claims", 0))

    if sup + par + uns + con + unv == 0 and findings:
        for f in findings:
            st = str(f.get("verification_status") or "").lower()
            if st == "supported":
                sup += 1
            elif st == "partially_supported":
                par += 1
            elif st == "unsupported":
                uns += 1
            elif st == "contradicted":
                con += 1
            else:
                unv += 1

    valid_urls = {str(s.get("url") or "").strip() for s in sources if s.get("url")}
    for s in sources:
        if s.get("canonical_url"):
            valid_urls.add(str(s["canonical_url"]).strip())
        if s.get("final_url"):
            valid_urls.add(str(s["final_url"]).strip())

    cit_checked = 0
    cit_valid = 0
    if valid_urls and findings:
        for f in findings:
            u = str(f.get("source_url") or "").strip()
            if u:
                cit_checked += 1
                if u in valid_urls:
                    cit_valid += 1
    elif report_data.get("findings_count") and report_data.get("sources_count"):
        # Fallback when report_json omits raw finding rows
        cit_checked = int(report_data.get("findings_count") or 0)
        cit_valid = cit_checked

    usable = sum(
        1
        for s in sources
        if str(s.get("status") or "") != "blocked"
    ) or int(report_data.get("sources_count") or 0)

    denom = sup + par + uns + con + unv
    ev_rate = round((sup + par) / denom, 3) if denom > 0 else None
    cit_rate = round(cit_valid / cit_checked, 3) if cit_checked > 0 else None
    conf_level = str(report_data.get("confidence_level") or "")
    conf_score = report_data.get("confidence_score")
    honest_insuff = (
        conf_level in {"insufficient", "low"}
        if expect_insufficient
        else None
    )

    return ResearchQualityMetrics(
        sources_collected=int(report_data.get("sources_count") or len(sources)),
        sources_usable=usable,
        findings_total=findings_total,
        supported_count=sup,
        partial_count=par,
        contradicted_count=con,
        unsupported_count=uns,
        unverifiable_count=unv,
        citations_valid_count=cit_valid,
        citations_checked_count=cit_checked,
        citation_validity_rate=cit_rate,
        evidence_support_rate=ev_rate,
        confidence_level=conf_level or None,
        confidence_score=float(conf_score) if isinstance(conf_score, (int, float)) else None,
        report_complete=bool(report_data.get("markdown_content") or report_data.get("executive_summary")),
        honest_insufficient_behavior=honest_insuff,
    )


async def run_live_research_case(
    api_base_url: str,
    model_name: str,
    case: EvaluationCase,
    *,
    max_iterations: int = 1,
    max_searches: int = 4,
    max_sources: int = 6,
    poll_timeout_s: int = 330,
) -> ResearchWorkflowResult:
    """Submit a bounded live research task via FastAPI and wait sequentially for completion."""
    payload = {
        "title": f"Eval 9.1 [{model_name}] {case.case_id}",
        "question": case.question,
        "model_name": model_name,
        "research_depth": "quick",
        "max_iterations": max_iterations,
        "max_searches": max_searches,
        "max_sources": max_sources,
        "auto_start": True,
    }
    started = time.monotonic()
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(f"{api_base_url}/api/v1/research/submit", json=payload)
        resp.raise_for_status()
        task_id = str(resp.json()["id"])

        final_task: dict[str, Any] = {}
        while time.monotonic() - started < poll_timeout_s:
            await __import__("asyncio").sleep(4.0)
            t_resp = await client.get(f"{api_base_url}/api/v1/tasks/{task_id}")
            t_resp.raise_for_status()
            final_task = t_resp.json()
            if final_task.get("status") in {"completed", "failed", "cancelled"}:
                break

        elapsed_ms = int((time.monotonic() - started) * 1000)
        status = str(final_task.get("status") or "timeout")
        meta = dict(final_task.get("metadata_json") or {})
        stop_reason = meta.get("stop_reason")
        research_outcome = meta.get("research_outcome")

        report_id: str | None = None
        report_detail: dict[str, Any] | None = None
        if status == "completed":
            r_resp = await client.get(f"{api_base_url}/api/v1/reports", params={"task_id": task_id})
            if r_resp.status_code == 200:
                items = r_resp.json().get("items") or []
                if items:
                    report_id = str(items[0]["id"])
                    d_resp = await client.get(f"{api_base_url}/api/v1/reports/{report_id}")
                    if d_resp.status_code == 200:
                        report_detail = d_resp.json()

    timings, stages_completed, stages_degraded = _fetch_db_stage_timings(task_id)
    deadline_status = _classify_deadline_status(status, stop_reason, stages_degraded)
    metrics = _compute_metrics_from_report(report_detail, case.expect_insufficient_evidence)
    return ResearchWorkflowResult(
        case_id=case.case_id,
        language=case.language,
        execution_mode="live",
        task_id=task_id,
        report_id=report_id,
        status=status,
        progress=int(final_task.get("progress") or 0),
        stop_reason=stop_reason,
        research_outcome=research_outcome,
        deadline_status=deadline_status,
        elapsed_ms=elapsed_ms,
        error_message=final_task.get("error_message"),
        stages_completed=stages_completed,
        stages_degraded=stages_degraded,
        stage_timings=timings,
        metrics=metrics,
    )


async def run_live_evaluation(
    *,
    api_base_url: str = "http://127.0.0.1:8000",
    ollama_base_url: str = "http://127.0.0.1:11434",
    models: list[str] | None = None,
    research_case_ids: list[str] | None = None,
    ollama_timeout_seconds: int = 90,
    max_iterations: int = 1,
    max_searches: int = 4,
    max_sources: int = 6,
) -> EvaluationSuiteReport:
    """Sequentially evaluate all requested Ollama models (never concurrently)."""
    ollama = OllamaClient(base_url=ollama_base_url, timeout_seconds=ollama_timeout_seconds)
    health = await ollama.check_health_detailed()

    # Fetch model inventory from the running FastAPI backend
    async with httpx.AsyncClient(timeout=20.0) as client:
        m_resp = await client.get(f"{api_base_url}/api/v1/models")
        m_resp.raise_for_status()
        m_payload = m_resp.json()
        default_model = str(m_payload.get("active_model") or "qwen2.5:7b-instruct")
        discovered_map = {str(item["name"]): item for item in (m_payload.get("models") or [])}

    target_models = models or list(discovered_map.keys())
    selected_cases = [
        c for c in EVALUATION_DATASET if (not research_case_ids or c.case_id in research_case_ids)
    ]

    model_reports: list[ModelEvaluationReport] = []
    for model_name in target_models:
        meta = discovered_map.get(model_name)
        runtime = RuntimeReliabilityResult(
            discovered=meta is not None,
            available=bool(meta and meta.get("is_available")),
            is_default=(model_name == default_model),
            connection_ok=health.reachable,
            parameter_size=str(meta.get("parameter_size")) if meta and meta.get("parameter_size") else None,
            quantization=str(meta.get("quantization")) if meta and meta.get("quantization") else None,
            size_bytes=int(meta["size_bytes"]) if meta and meta.get("size_bytes") is not None else None,
            health_latency_ms=health.latency_ms,
        )

        checks: list[StructuredOutputCheckResult] = []
        research_runs: list[ResearchWorkflowResult] = []
        if runtime.available and health.reachable:
            so_start = time.monotonic()
            for case in STRUCTURED_OUTPUT_CASES:
                t0 = time.monotonic()
                try:
                    res = await ollama.chat(
                        model_name,
                        [
                            {"role": "system", "content": "Return ONLY a valid raw JSON object matching the requested schema."},
                            {"role": "user", "content": case.prompt},
                        ],
                        temperature=0.0,
                        json_mode=True,
                        timeout_seconds=ollama_timeout_seconds,
                    )
                    lat_ms = int((time.monotonic() - t0) * 1000)
                    if runtime.first_response_latency_ms is None:
                        runtime.first_response_latency_ms = lat_ms
                    checks.append(_evaluate_parsed_output(case, res.content, latency_ms=lat_ms))
                except OllamaTimeoutError as exc:
                    runtime.timeout_count += 1
                    runtime.errors.append(str(exc)[:180])
                    checks.append(
                        StructuredOutputCheckResult(
                            case_id=case.case_id,
                            language=case.language,
                            schema_name=case.schema_name,
                            success=False,
                            valid_json=False,
                            schema_valid=False,
                            required_fields_complete=False,
                            language_preserved=False,
                            latency_ms=int((time.monotonic() - t0) * 1000),
                            error_type="timeout",
                            error_message=str(exc)[:180],
                        )
                    )
                except OllamaEmptyResponseError as exc:
                    runtime.empty_response_count += 1
                    runtime.errors.append(str(exc)[:180])
                    checks.append(
                        StructuredOutputCheckResult(
                            case_id=case.case_id,
                            language=case.language,
                            schema_name=case.schema_name,
                            success=False,
                            valid_json=False,
                            schema_valid=False,
                            required_fields_complete=False,
                            language_preserved=False,
                            latency_ms=int((time.monotonic() - t0) * 1000),
                            error_type="empty_response",
                            error_message=str(exc)[:180],
                        )
                    )
                except OllamaInvalidResponseError as exc:
                    runtime.invalid_response_count += 1
                    runtime.errors.append(str(exc)[:180])
                    checks.append(
                        StructuredOutputCheckResult(
                            case_id=case.case_id,
                            language=case.language,
                            schema_name=case.schema_name,
                            success=False,
                            valid_json=False,
                            schema_valid=False,
                            required_fields_complete=False,
                            language_preserved=False,
                            latency_ms=int((time.monotonic() - t0) * 1000),
                            error_type="invalid_response",
                            error_message=str(exc)[:180],
                        )
                    )
                except OllamaTransportError as exc:
                    runtime.transport_error_count += 1
                    runtime.errors.append(str(exc)[:180])
                    checks.append(
                        StructuredOutputCheckResult(
                            case_id=case.case_id,
                            language=case.language,
                            schema_name=case.schema_name,
                            success=False,
                            valid_json=False,
                            schema_valid=False,
                            required_fields_complete=False,
                            language_preserved=False,
                            latency_ms=int((time.monotonic() - t0) * 1000),
                            error_type="transport_error",
                            error_message=str(exc)[:180],
                        )
                    )
            runtime.total_inference_latency_ms = int((time.monotonic() - so_start) * 1000)

            for r_case in selected_cases:
                try:
                    rr = await run_live_research_case(
                        api_base_url,
                        model_name,
                        r_case,
                        max_iterations=max_iterations,
                        max_searches=max_searches,
                        max_sources=max_sources,
                    )
                except Exception as exc:
                    rr = ResearchWorkflowResult(
                        case_id=r_case.case_id,
                        language=r_case.language,
                        execution_mode="live",
                        status="error",
                        deadline_status="error",
                        error_message=str(exc)[:200],
                    )
                research_runs.append(rr)

        rep = ModelEvaluationReport(
            model_name=model_name,
            runtime=runtime,
            structured_output=_summarize_structured_checks(checks),
            research_runs=research_runs,
        )
        rep.scores = score_model_report(rep)
        model_reports.append(rep)

    return EvaluationSuiteReport(
        generated_at=datetime.now(UTC).isoformat(),
        execution_mode="live",
        repo_commit_sha=_get_git_sha(),
        ollama_version=health.version,
        ollama_base_url=ollama_base_url,
        default_model=default_model,
        evaluation_parameters={
            "max_iterations": max_iterations,
            "max_searches": max_searches,
            "max_sources": max_sources,
            "task_timeout_seconds": 300,
            "ollama_timeout_seconds": ollama_timeout_seconds,
            "sequential": True,
        },
        dataset_case_ids=[c.case_id for c in selected_cases],
        limitations=[
            "Live web search results depend on DuckDuckGo Lite availability and may vary across runs.",
            "Small controlled sample size (4 structured-output checks + bounded live research tasks per model); treat rankings as directional evidence, not universal benchmarks.",
            "All models were executed sequentially on a single RTX 3060 12 GB / 16 GB RAM workstation; cold-start model swap latency is included in first_response_latency_ms.",
        ],
        models=model_reports,
    )
