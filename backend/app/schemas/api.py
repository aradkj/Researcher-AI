"""Request and response schemas for all Researcher Agent REST endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class PaginatedResponse[T](BaseModel):
    """Consistent paginated list response."""

    items: list[T]
    total: int
    page: int
    page_size: int


class ErrorResponse(BaseModel):
    """Consistent error envelope."""

    error_code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Health & Dashboard
# ---------------------------------------------------------------------------


class ComponentHealth(BaseModel):
    status: Literal["healthy", "degraded", "unhealthy", "unconfigured"]
    message: str | None = None
    latency_ms: int | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class HealthResponse(BaseModel):
    status: Literal["healthy", "degraded", "unhealthy"]
    app_name: str
    version: str
    timestamp: datetime
    components: dict[str, ComponentHealth]


class DashboardOverviewResponse(BaseModel):
    system_status: Literal["healthy", "degraded", "unhealthy"]
    backend_health: ComponentHealth
    database_health: ComponentHealth
    ollama_health: ComponentHealth
    search_health: ComponentHealth
    active_model: str
    available_models_count: int
    total_tasks: int
    pending_tasks: int
    queued_tasks: int = 0
    running_tasks: int
    completed_tasks: int
    failed_tasks: int
    cancelled_tasks: int
    total_reports: int
    total_sources: int
    recent_activity: list[ExecutionEventOut]
    recent_reports: list[ReportSummaryOut]
    task_status_series: list[dict[str, Any]]


# ---------------------------------------------------------------------------
# Agents
# ---------------------------------------------------------------------------


class AgentConfigurationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    config_version: int
    is_active: bool
    system_prompt: str
    max_iterations: int
    max_subquestions: int
    max_searches: int
    max_sources: int
    temperature: str
    parameters_json: dict[str, Any]
    created_at: datetime


class AgentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    slug: str
    name: str
    description: str
    agent_type: str
    status: str
    enabled: bool
    default_model: str
    version: str
    created_at: datetime
    updated_at: datetime
    active_configuration: AgentConfigurationOut | None = None


class AgentUpdateRequest(BaseModel):
    enabled: bool | None = None
    default_model: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=1000)


# ---------------------------------------------------------------------------
# Tasks & Research Submission
# ---------------------------------------------------------------------------


class ResearchTaskCreateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    question: str = Field(..., min_length=5, max_length=2000)
    model_name: str | None = Field(default=None, max_length=120)
    search_provider: Literal["duckduckgo", "tavily", "brave", "none"] | None = None
    research_depth: Literal["quick", "standard", "deep"] = "standard"
    max_iterations: int | None = Field(default=None, ge=1, le=5)
    max_searches: int | None = Field(default=None, ge=1, le=30)
    max_sources: int | None = Field(default=None, ge=1, le=50)
    auto_start: bool = True


class TaskExecutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    attempt_number: int
    status: str
    stage_reached: str
    model_used: str
    search_provider_used: str
    searches_executed: int
    sources_collected: int
    findings_extracted: int
    duration_ms: int | None
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None


class ResearchSessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    thread_id: str
    current_node: str
    subquestions_json: list[str]
    research_plan_json: dict[str, Any]
    gaps_json: list[str]
    contradictions_json: list[str]
    iteration_count: int


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    task_id: str
    title: str
    url: str
    domain: str
    provider: str
    query_used: str
    snippet: str
    evidence_summary: str
    quality_score: float
    status: str
    http_status: int | None
    error_reason: str | None
    retrieved_at: datetime


class FindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    task_id: str
    source_id: str | None
    subquestion: str
    claim: str
    evidence_excerpt: str
    claim_type: str
    confidence: float
    contradicts_other: bool


class ResearchTaskSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    agent_id: str | None
    title: str
    question: str
    status: str
    current_stage: str
    progress: int
    model_name: str
    search_provider: str
    research_depth: str
    max_iterations: int
    max_searches: int
    max_sources: int
    iterations_completed: int
    error_message: str | None
    cancel_requested: bool
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ResearchTaskDetailOut(ResearchTaskSummaryOut):
    normalized_question: str
    objective: str
    metadata_json: dict[str, Any]
    execution_diagnostics: dict[str, Any] = Field(default_factory=dict)
    stop_reason: str | None = None
    research_outcome: str | None = None
    executions: list[TaskExecutionOut] = Field(default_factory=list)
    sessions: list[ResearchSessionOut] = Field(default_factory=list)
    sources: list[SourceOut] = Field(default_factory=list)
    findings: list[FindingOut] = Field(default_factory=list)
    reports: list[ReportSummaryOut] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


class ReportSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    task_id: str
    title: str
    question: str
    executive_summary: str
    confidence_level: str
    confidence_score: float
    sources_count: int
    findings_count: int
    generated_at: datetime


class ReportDetailOut(ReportSummaryOut):
    methodology: str
    markdown_content: str
    html_content: str
    report_json: dict[str, Any]
    markdown_path: str | None
    html_path: str | None
    json_path: str | None


# ---------------------------------------------------------------------------
# Activity Events
# ---------------------------------------------------------------------------


class ExecutionEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    task_id: str | None
    agent_id: str | None
    event_type: str
    stage: str
    severity: str
    message: str
    payload_json: dict[str, Any]
    created_at: datetime


# ---------------------------------------------------------------------------
# Models (Ollama)
# ---------------------------------------------------------------------------


class ModelOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    provider: str = "ollama"
    family: str = ""
    parameter_size: str = ""
    quantization: str = ""
    size_bytes: int | None = None
    is_available: bool = False
    is_default: bool = False
    num_ctx: int = 16384
    last_verified_at: datetime | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class ModelsStatusResponse(BaseModel):
    ollama_connected: bool
    ollama_base_url: str
    active_model: str
    error: str | None = None
    models: list[ModelOut]
    running_models: list[dict[str, Any]] = Field(default_factory=list)


class ModelSelectRequest(BaseModel):
    model_name: str = Field(..., min_length=1, max_length=160)


class ModelTestRequest(BaseModel):
    model_name: str | None = Field(default=None, max_length=160)
    prompt: str = Field(
        default="Reply with a single concise sentence confirming you are operational.",
        min_length=1,
        max_length=500,
    )


class ModelTestResponse(BaseModel):
    success: bool
    model_name: str
    response_text: str | None = None
    latency_ms: int
    error: str | None = None


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


class SettingsOut(BaseModel):
    ollama_base_url: str
    ollama_default_model: str
    ollama_request_timeout_seconds: int
    ollama_num_ctx: int
    search_provider: str
    search_timeout_seconds: int
    search_max_results_per_query: int
    search_fallback_on_empty: bool = False
    tavily_configured: bool
    brave_configured: bool
    default_research_depth: str
    max_research_iterations: int
    max_subquestions: int
    max_searches_per_task: int
    max_sources_per_task: int
    task_execution_timeout_seconds: int
    max_concurrent_research_tasks: int = 1
    max_concurrent_outbound_fetches: int = 3
    log_level: str
    log_format: str
    cors_origins: list[str]
    backend_bind: str


class SettingsUpdateRequest(BaseModel):
    ollama_base_url: str | None = None
    ollama_default_model: str | None = Field(default=None, max_length=160)
    ollama_request_timeout_seconds: int | None = Field(default=None, ge=5, le=600)
    ollama_num_ctx: int | None = Field(default=None, ge=2048, le=131072)
    search_provider: Literal["duckduckgo", "tavily", "brave", "none"] | None = None
    search_timeout_seconds: int | None = Field(default=None, ge=3, le=120)
    search_max_results_per_query: int | None = Field(default=None, ge=1, le=20)
    search_fallback_on_empty: bool | None = None
    default_research_depth: Literal["quick", "standard", "deep"] | None = None
    max_research_iterations: int | None = Field(default=None, ge=1, le=5)
    max_subquestions: int | None = Field(default=None, ge=1, le=10)
    max_searches_per_task: int | None = Field(default=None, ge=1, le=30)
    max_sources_per_task: int | None = Field(default=None, ge=1, le=50)
    task_execution_timeout_seconds: int | None = Field(default=None, ge=30, le=1800)
    max_concurrent_research_tasks: int | None = Field(default=None, ge=1, le=4)
    max_concurrent_outbound_fetches: int | None = Field(default=None, ge=1, le=10)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] | None = None


# ---------------------------------------------------------------------------
# Checkpoints & Recovery
# ---------------------------------------------------------------------------


class CheckpointStatusOut(BaseModel):
    resumable: bool
    reason: str
    thread_id: str | None = None
    checkpoint_id: str | None = None
    current_stage: str | None = None


# ---------------------------------------------------------------------------
# Persistent Memory Management
# ---------------------------------------------------------------------------

MemoryCategory = Literal[
    "research_fact",
    "user_context",
    "research_preference",
    "project_context",
    "temporary_context",
    "system_summary",
]
MemoryProvenance = Literal["user", "research_task", "system"]
MemoryStatus = Literal["active", "archived"]


class MemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    category: str
    title: str
    content: str
    provenance: str
    source_ref: str
    task_id: str | None
    importance: int
    status: str
    expires_at: datetime | None
    last_accessed_at: datetime | None
    metadata_json: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class MemoryCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: MemoryCategory
    title: str = Field(..., min_length=2, max_length=200)
    content: str = Field(..., min_length=2, max_length=20000)
    provenance: MemoryProvenance = "user"
    source_ref: str = Field(default="", max_length=500)
    task_id: str | None = Field(default=None, max_length=36)
    importance: int = Field(default=3, ge=1, le=5)
    expires_at: datetime | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class MemoryUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: MemoryCategory | None = None
    title: str | None = Field(default=None, min_length=2, max_length=200)
    content: str | None = Field(default=None, min_length=2, max_length=20000)
    source_ref: str | None = Field(default=None, max_length=500)
    importance: int | None = Field(default=None, ge=1, le=5)
    expires_at: datetime | None = None
    metadata_json: dict[str, Any] | None = None


DashboardOverviewResponse.model_rebuild()
ResearchTaskDetailOut.model_rebuild()
