"""Reusable Phase 9.1 model reliability and research quality evaluation framework."""

from app.evaluation.credibility_benchmark import (
    ADVERSARIAL_CREDIBILITY_CASES,
    run_credibility_benchmark,
)
from app.evaluation.dataset import (
    EVALUATION_DATASET,
    STRUCTURED_OUTPUT_CASES,
    EvaluationCase,
    StructuredOutputCase,
)
from app.evaluation.schemas import (
    EvaluationSuiteReport,
    ModelEvaluationReport,
    ResearchQualityMetrics,
    ResearchWorkflowResult,
    RuntimeReliabilityResult,
    StructuredOutputCheckResult,
    StructuredOutputSummary,
)
from app.evaluation.scoring import render_markdown_report, score_model_report

__all__ = [
    "ADVERSARIAL_CREDIBILITY_CASES",
    "EVALUATION_DATASET",
    "STRUCTURED_OUTPUT_CASES",
    "EvaluationCase",
    "EvaluationSuiteReport",
    "ModelEvaluationReport",
    "ResearchQualityMetrics",
    "ResearchWorkflowResult",
    "RuntimeReliabilityResult",
    "StructuredOutputCase",
    "StructuredOutputCheckResult",
    "StructuredOutputSummary",
    "render_markdown_report",
    "run_credibility_benchmark",
    "score_model_report",
]
