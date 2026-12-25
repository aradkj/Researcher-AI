"""Structured Pydantic result schemas for Phase 9.1 model evaluation."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ExecutionMode = Literal["offline", "live"]
DeadlineStatus = Literal["safe_completion", "graceful_degradation", "timeout_failure", "not_run", "error"]


class RuntimeReliabilityResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    discovered: bool = False
    available: bool = False
    is_default: bool = False
    connection_ok: bool = False
    parameter_size: str | None = None
    quantization: str | None = None
    size_bytes: int | None = None
    health_latency_ms: int | None = None
    first_response_latency_ms: int | None = None
    total_inference_latency_ms: int | None = None
    timeout_count: int = 0
    transport_error_count: int = 0
    invalid_response_count: int = 0
    empty_response_count: int = 0
    errors: list[str] = Field(default_factory=list)


class StructuredOutputCheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    language: Literal["en", "fa"]
    schema_name: str
    success: bool
    valid_json: bool
    schema_valid: bool
    required_fields_complete: bool
    language_preserved: bool
    retry_used: bool = False
    latency_ms: int = 0
    error_type: str | None = None
    error_message: str | None = None
    output_preview: str = ""


class StructuredOutputSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_checks: int = 0
    passed_checks: int = 0
    valid_json_count: int = 0
    schema_valid_count: int = 0
    english_passed: int = 0
    english_total: int = 0
    persian_passed: int = 0
    persian_total: int = 0
    retries_used: int = 0
    success_rate: float = 0.0
    checks: list[StructuredOutputCheckResult] = Field(default_factory=list)


class ResearchQualityMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sources_collected: int = 0
    sources_usable: int = 0
    findings_total: int = 0
    supported_count: int = 0
    partial_count: int = 0
    contradicted_count: int = 0
    unsupported_count: int = 0
    unverifiable_count: int = 0
    citations_valid_count: int = 0
    citations_checked_count: int = 0
    citation_validity_rate: float | None = None
    evidence_support_rate: float | None = None
    confidence_level: str | None = None
    confidence_score: float | None = None
    report_complete: bool = False
    honest_insufficient_behavior: bool | None = None


class StageTiming(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: str
    delta_ms: float
    severity: str
    message: str


class ResearchWorkflowResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    language: Literal["en", "fa"]
    execution_mode: ExecutionMode
    task_id: str | None = None
    report_id: str | None = None
    status: str = "not_run"
    progress: int = 0
    stop_reason: str | None = None
    research_outcome: str | None = None
    deadline_status: DeadlineStatus = "not_run"
    elapsed_ms: int | None = None
    error_message: str | None = None
    stages_completed: list[str] = Field(default_factory=list)
    stages_degraded: list[str] = Field(default_factory=list)
    stage_timings: list[StageTiming] = Field(default_factory=list)
    metrics: ResearchQualityMetrics = Field(default_factory=ResearchQualityMetrics)


class ModelScores(BaseModel):
    model_config = ConfigDict(extra="forbid")

    availability: str
    structured_output_rate: float
    english_assessment: str
    persian_assessment: str
    research_completion_rate: float
    evidence_quality_summary: str
    citation_validity_rate: float | None
    mean_structured_latency_ms: int | None
    research_elapsed_ms: int | None
    deadline_safety: str
    reliability_failure_rate: float
    composite_index: float
    confidence_qualification: str
    formula_note: str


class ModelEvaluationReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_name: str
    runtime: RuntimeReliabilityResult = Field(default_factory=RuntimeReliabilityResult)
    structured_output: StructuredOutputSummary = Field(default_factory=StructuredOutputSummary)
    research_runs: list[ResearchWorkflowResult] = Field(default_factory=list)
    scores: ModelScores | None = None
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    recommended_use_cases: list[str] = Field(default_factory=list)


class EvaluationSuiteReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suite_version: str = "phase-9.1-v1"
    generated_at: str
    execution_mode: ExecutionMode
    repo_commit_sha: str
    ollama_version: str | None = None
    ollama_base_url: str
    default_model: str
    evaluation_parameters: dict[str, Any] = Field(default_factory=dict)
    dataset_case_ids: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    models: list[ModelEvaluationReport] = Field(default_factory=list)
