"""Transparent scoring methodology and Markdown report renderer for Phase 9.1."""

from __future__ import annotations

from statistics import mean
from typing import Any

from app.evaluation.schemas import (
    EvaluationSuiteReport,
    ModelEvaluationReport,
    ModelScores,
)

# Explicit, documented composite weights (kept honest — separate dimensions remain primary!)
COMPOSITE_WEIGHTS: dict[str, float] = {
    "structured_output": 0.25,
    "research_completion": 0.25,
    "evidence_support": 0.20,
    "citation_integrity": 0.15,
    "deadline_safety": 0.15,
}


def _deadline_score(report: ModelEvaluationReport) -> tuple[float, str]:
    if not report.research_runs:
        return 0.0, "not_run"
    statuses = [r.deadline_status for r in report.research_runs]
    if all(s == "safe_completion" for s in statuses):
        return 1.0, "safe_completion"
    if all(s in {"safe_completion", "graceful_degradation"} for s in statuses):
        return 0.75, "graceful_degradation"
    if "timeout_failure" in statuses:
        return 0.0, "timeout_failure"
    return 0.25, statuses[0]


def _language_assessment(passed: int, total: int, research_runs: list[Any], lang: str) -> str:
    if total == 0:
        return "not_tested"
    base = f"{passed}/{total} structured"
    lang_runs = [r for r in research_runs if r.language == lang]
    if lang_runs:
        done = sum(1 for r in lang_runs if r.status == "completed")
        return f"{base}; {done}/{len(lang_runs)} research completed"
    return base


def score_model_report(report: ModelEvaluationReport) -> ModelScores:
    """Compute transparent per-dimension scores without rewarding weak/unverified findings."""
    so = report.structured_output
    so_rate = round(so.success_rate, 3)

    latencies = [c.latency_ms for c in so.checks if c.latency_ms > 0]
    mean_so_latency = int(round(mean(latencies))) if latencies else None

    total_runs = len(report.research_runs)
    completed_runs = sum(1 for r in report.research_runs if r.status == "completed")
    completion_rate = round(completed_runs / total_runs, 3) if total_runs else 0.0

    elapsed_list = [r.elapsed_ms for r in report.research_runs if r.elapsed_ms is not None]
    research_elapsed = int(round(mean(elapsed_list))) if elapsed_list else None

    sup = sum(r.metrics.supported_count for r in report.research_runs)
    par = sum(r.metrics.partial_count for r in report.research_runs)
    con = sum(r.metrics.contradicted_count for r in report.research_runs)
    uns = sum(r.metrics.unsupported_count for r in report.research_runs)
    unv = sum(r.metrics.unverifiable_count for r in report.research_runs)
    findings_total = sup + par + con + uns + unv

    # Support rate explicitly counts ONLY supported/partial over total extracted findings.
    # Never rewards generating more unsupported findings.
    evidence_support_rate = round((sup + par) / findings_total, 3) if findings_total > 0 else 0.0
    ev_summary = (
        f"sup={sup}, part={par}, con={con}, unsup={uns}, unver={unv} (total={findings_total})"
        if findings_total > 0
        else "no findings extracted"
    )

    cit_valid = sum(r.metrics.citations_valid_count for r in report.research_runs)
    cit_checked = sum(r.metrics.citations_checked_count for r in report.research_runs)
    citation_rate = round(cit_valid / cit_checked, 3) if cit_checked > 0 else None

    dl_score, dl_label = _deadline_score(report)

    total_ops = so.total_checks + total_runs
    failures = (
        (so.total_checks - so.passed_checks)
        + sum(1 for r in report.research_runs if r.status != "completed")
    )
    failure_rate = round(failures / total_ops, 3) if total_ops > 0 else 1.0

    cit_component = citation_rate if citation_rate is not None else 0.0
    composite = round(
        COMPOSITE_WEIGHTS["structured_output"] * so_rate
        + COMPOSITE_WEIGHTS["research_completion"] * completion_rate
        + COMPOSITE_WEIGHTS["evidence_support"] * evidence_support_rate
        + COMPOSITE_WEIGHTS["citation_integrity"] * cit_component
        + COMPOSITE_WEIGHTS["deadline_safety"] * dl_score,
        3,
    )

    if not report.runtime.available:
        confidence_qual = "unavailable — no inference executed"
    elif total_runs >= 2:
        confidence_qual = "moderate (small controlled sample: n=4 structured, n>=2 live research)"
    elif total_runs == 1:
        confidence_qual = "low-to-moderate (single bounded research task + 4 structured checks)"
    else:
        confidence_qual = "low (structured checks only; no live research run)"

    formula_note = (
        "weighted_index = 0.25*structured_output + 0.25*research_completion "
        "+ 0.20*evidence_support_rate + 0.15*citation_validity + 0.15*deadline_safety"
    )

    return ModelScores(
        availability="PASS" if report.runtime.available else "FAIL",
        structured_output_rate=so_rate,
        english_assessment=_language_assessment(
            so.english_passed, so.english_total, report.research_runs, "en"
        ),
        persian_assessment=_language_assessment(
            so.persian_passed, so.persian_total, report.research_runs, "fa"
        ),
        research_completion_rate=completion_rate,
        evidence_quality_summary=ev_summary,
        citation_validity_rate=citation_rate,
        mean_structured_latency_ms=mean_so_latency,
        research_elapsed_ms=research_elapsed,
        deadline_safety=dl_label,
        reliability_failure_rate=failure_rate,
        composite_index=composite,
        confidence_qualification=confidence_qual,
        formula_note=formula_note,
    )


def render_markdown_report(suite: EvaluationSuiteReport) -> str:
    """Render a comprehensive, evidence-based Markdown comparison report."""
    lines: list[str] = [
        "# Researcher AI — Phase 9.1 Model Reliability & Research Quality Evaluation",
        "",
        f"- **Generated At (UTC):** `{suite.generated_at}`",
        f"- **Execution Mode:** `{suite.execution_mode}`",
        f"- **Repository Commit SHA:** `{suite.repo_commit_sha}`",
        f"- **Ollama Version:** `{suite.ollama_version or 'unknown'}`",
        f"- **Ollama Endpoint:** `{suite.ollama_base_url}`",
        f"- **Configured Default Model:** `{suite.default_model}` *(unchanged)*",
        f"- **Parameters:** `{suite.evaluation_parameters}`",
        "",
        "## 1. Per-Model Comparison Matrix",
        "",
        "| Model | Availability | Structured Output | English | Persian | Research Completion | Evidence Distribution | Citation Validity | Mean SO Latency | Research Elapsed | Deadline Safety | Failure Rate | Composite Index |",
        "|---|---|---|---|---|---|---|---|---:|---:|---|---:|---:|",
    ]

    for m in suite.models:
        sc = m.scores or score_model_report(m)
        cit_str = f"{sc.citation_validity_rate:.1%}" if sc.citation_validity_rate is not None else "n/a"
        so_lat = f"{sc.mean_structured_latency_ms} ms" if sc.mean_structured_latency_ms is not None else "n/a"
        res_lat = f"{sc.research_elapsed_ms / 1000:.1f}s" if sc.research_elapsed_ms is not None else "n/a"
        default_mark = " *(default)*" if m.runtime.is_default else ""
        lines.append(
            f"| `{m.model_name}`{default_mark} | {sc.availability} | "
            f"{sc.structured_output_rate:.1%} | {sc.english_assessment} | {sc.persian_assessment} | "
            f"{sc.research_completion_rate:.1%} | {sc.evidence_quality_summary} | {cit_str} | "
            f"{so_lat} | {res_lat} | `{sc.deadline_safety}` | {sc.reliability_failure_rate:.1%} | "
            f"**{sc.composite_index:.3f}** |"
        )

    lines.extend(
        [
            "",
            "> **Composite Index Formula (transparent, separate dimensions above remain primary):**",
            "> `0.25 * structured_output + 0.25 * research_completion + 0.20 * evidence_support_rate + 0.15 * citation_validity + 0.15 * deadline_safety`",
            "> Models with fewer findings but stronger verified support are NOT penalized relative to models generating many unverified findings.",
            "",
            "## 2. Detailed Live Research Runs",
            "",
            "| Model | Case ID | Lang | Task ID | Report ID | Status | Stop Reason | Outcome | Elapsed | Sources (usable) | Findings (sup/part/con/unsup/unver) | Deadline |",
            "|---|---|---|---|---|---|---|---|---:|---:|---|---|",
        ]
    )

    for m in suite.models:
        for r in m.research_runs:
            mt = r.metrics
            el = f"{r.elapsed_ms / 1000:.1f}s" if r.elapsed_ms is not None else "n/a"
            dist = (
                f"{mt.findings_total} ({mt.supported_count}/{mt.partial_count}/"
                f"{mt.contradicted_count}/{mt.unsupported_count}/{mt.unverifiable_count})"
            )
            lines.append(
                f"| `{m.model_name}` | `{r.case_id}` | `{r.language}` | "
                f"`{r.task_id or 'n/a'}` | `{r.report_id or 'n/a'}` | `{r.status}` | "
                f"`{r.stop_reason or 'n/a'}` | `{r.research_outcome or 'n/a'}` | {el} | "
                f"{mt.sources_collected} ({mt.sources_usable}) | {dist} | `{r.deadline_status}` |"
            )

    lines.extend(
        [
            "",
            "## 3. Structured Output Check Details",
            "",
            "| Model | Case ID | Lang | Schema | Valid JSON | Schema OK | Fields OK | Lang OK | Retry | Latency | Error |",
            "|---|---|---|---|---|---|---|---|---|---:|---|",
        ]
    )
    for m in suite.models:
        for c in m.structured_output.checks:
            lines.append(
                f"| `{m.model_name}` | `{c.case_id}` | `{c.language}` | `{c.schema_name}` | "
                f"{'YES' if c.valid_json else 'NO'} | {'YES' if c.schema_valid else 'NO'} | "
                f"{'YES' if c.required_fields_complete else 'NO'} | {'YES' if c.language_preserved else 'NO'} | "
                f"{'YES' if c.retry_used else 'NO'} | {c.latency_ms} ms | {c.error_type or '—'} |"
            )

    lines.extend(["", "## 4. Per-Model Qualitative Assessment & Use Cases", ""])
    for m in suite.models:
        sc = m.scores or score_model_report(m)
        lines.append(f"### `{m.model_name}`")
        lines.append(f"- **Parameters / Quantization:** `{m.runtime.parameter_size or 'unknown'}` / `{m.runtime.quantization or 'unknown'}`")
        lines.append(f"- **Confidence Qualification:** {sc.confidence_qualification}")
        if m.strengths:
            lines.append("- **Strengths:** " + "; ".join(m.strengths))
        if m.weaknesses:
            lines.append("- **Weaknesses:** " + "; ".join(m.weaknesses))
        if m.recommended_use_cases:
            lines.append("- **Recommended Use Cases:** " + "; ".join(m.recommended_use_cases))
        lines.append("")

    if suite.limitations:
        lines.extend(["## 5. Limitations & Evidence Qualifications", ""])
        for lim in suite.limitations:
            lines.append(f"- {lim}")
        lines.append("")

    return "\n".join(lines).strip() + "\n"
