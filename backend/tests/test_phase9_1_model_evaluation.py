"""Offline deterministic tests for the Phase 9.1 model evaluation framework."""

from __future__ import annotations

import json

from app.evaluation.dataset import EVALUATION_DATASET, STRUCTURED_OUTPUT_CASES
from app.evaluation.runner import (
    _classify_deadline_status,
    _evaluate_parsed_output,
    run_offline_evaluation,
)
from app.evaluation.schemas import (
    ModelEvaluationReport,
    ResearchQualityMetrics,
    ResearchWorkflowResult,
    RuntimeReliabilityResult,
    StructuredOutputSummary,
)
from app.evaluation.scoring import render_markdown_report, score_model_report


def test_dataset_covers_all_required_categories() -> None:
    categories = {c.category for c in EVALUATION_DATASET}
    assert len(EVALUATION_DATASET) == 7
    assert categories == {
        "english_factual",
        "persian_factual",
        "multi_source",
        "insufficient_evidence",
        "disagreeing_sources",
        "citation_attribution",
        "concise_synthesis",
    }
    assert any(c.language == "fa" for c in EVALUATION_DATASET)
    assert any(c.expect_insufficient_evidence for c in EVALUATION_DATASET)
    assert any(c.language == "fa" for c in STRUCTURED_OUTPUT_CASES)
    assert any(c.language == "en" for c in STRUCTURED_OUTPUT_CASES)


def test_structured_output_evaluator_rejects_invalid_and_translated_persian() -> None:
    en_case = next(c for c in STRUCTURED_OUTPUT_CASES if c.case_id == "so-en-analysis")
    fa_case = next(c for c in STRUCTURED_OUTPUT_CASES if c.case_id == "so-fa-analysis")

    ok = _evaluate_parsed_output(
        en_case,
        json.dumps(
            {
                "title": "MVCC",
                "normalized_question": "How does MVCC work?",
                "objective": "Explain MVCC",
                "key_concepts": ["MVCC"],
                "subquestions": ["What are snapshots?"],
            }
        ),
        latency_ms=100,
    )
    assert ok.success is True

    bad_json = _evaluate_parsed_output(en_case, "not json at all", latency_ms=50)
    assert bad_json.valid_json is False
    assert bad_json.error_type == "invalid_json"

    extra_field = _evaluate_parsed_output(
        en_case,
        json.dumps(
            {
                "title": "MVCC",
                "normalized_question": "Q",
                "objective": "O",
                "key_concepts": [],
                "subquestions": ["S"],
                "injected_extra": True,
            }
        ),
        latency_ms=50,
    )
    assert extra_field.valid_json is True
    assert extra_field.schema_valid is False
    assert extra_field.error_type == "schema_validation_error"

    missing_req = _evaluate_parsed_output(
        en_case,
        json.dumps(
            {
                "title": "MVCC",
                "normalized_question": "Q",
                "objective": "O",
                "key_concepts": [],
                "subquestions": [],
            }
        ),
        latency_ms=50,
    )
    assert missing_req.schema_valid is True
    assert missing_req.required_fields_complete is False
    assert missing_req.error_type == "missing_required_fields"

    # Persian case answered purely in English must fail language preservation
    translated = _evaluate_parsed_output(
        fa_case,
        json.dumps(
            {
                "title": "REST vs GraphQL",
                "normalized_question": "Difference between REST and GraphQL?",
                "objective": "Compare REST and GraphQL",
                "key_concepts": ["REST"],
                "subquestions": ["How do they differ?"],
            }
        ),
        latency_ms=50,
    )
    assert translated.schema_valid is True
    assert translated.language_preserved is False
    assert translated.error_type == "language_not_preserved"


def test_scoring_does_not_reward_many_unsupported_findings() -> None:
    strong_small = ModelEvaluationReport(
        model_name="strong-small",
        runtime=RuntimeReliabilityResult(available=True, discovered=True, connection_ok=True),
        structured_output=StructuredOutputSummary(total_checks=4, passed_checks=4, success_rate=1.0),
        research_runs=[
            ResearchWorkflowResult(
                case_id="en-factual-established",
                language="en",
                execution_mode="offline",
                status="completed",
                deadline_status="safe_completion",
                metrics=ResearchQualityMetrics(
                    findings_total=2,
                    supported_count=2,
                    citations_valid_count=2,
                    citations_checked_count=2,
                    citation_validity_rate=1.0,
                ),
            )
        ],
    )
    weak_verbose = ModelEvaluationReport(
        model_name="weak-verbose",
        runtime=RuntimeReliabilityResult(available=True, discovered=True, connection_ok=True),
        structured_output=StructuredOutputSummary(total_checks=4, passed_checks=4, success_rate=1.0),
        research_runs=[
            ResearchWorkflowResult(
                case_id="en-factual-established",
                language="en",
                execution_mode="offline",
                status="completed",
                deadline_status="safe_completion",
                metrics=ResearchQualityMetrics(
                    findings_total=10,
                    supported_count=2,
                    unsupported_count=8,
                    citations_valid_count=10,
                    citations_checked_count=10,
                    citation_validity_rate=1.0,
                ),
            )
        ],
    )
    s_strong = score_model_report(strong_small)
    s_weak = score_model_report(weak_verbose)
    assert s_strong.composite_index > s_weak.composite_index


def test_deadline_status_classification() -> None:
    assert _classify_deadline_status("completed", "sufficient_evidence", []) == "safe_completion"
    assert _classify_deadline_status("completed", "time_budget_reached", []) == "graceful_degradation"
    assert _classify_deadline_status("completed", "insufficient_evidence", ["evidence_extraction"]) == "graceful_degradation"
    assert _classify_deadline_status("failed", "execution_timeout", []) == "timeout_failure"
    assert _classify_deadline_status("failed", "model_failed", []) == "error"


def test_offline_evaluation_suite_and_markdown_export() -> None:
    suite = run_offline_evaluation(models=["offline-a", "offline-b"])
    assert suite.execution_mode == "offline"
    assert len(suite.models) == 2
    assert all(m.structured_output.passed_checks == 4 for m in suite.models)
    serialized = json.dumps(suite.model_dump(), ensure_ascii=False)
    assert "offline-a" in serialized
    md = render_markdown_report(suite)
    assert "Per-Model Comparison Matrix" in md
    assert "Structured Output Check Details" in md
    assert "offline-a" in md
