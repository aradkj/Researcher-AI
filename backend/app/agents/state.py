"""Typed LangGraph state definitions for the Researcher Agent workflow."""

from __future__ import annotations

from typing import Any, Literal, TypedDict

StopReason = Literal[
    "sufficient_evidence",
    "insufficient_evidence",
    "max_iterations_reached",
    "max_searches_reached",
    "time_budget_reached",
    "no_new_queries",
    "provider_unconfigured",
    "search_failed",
    "model_failed",
    "provider_failed",
    "execution_timeout",
    "workflow_failed",
    "cancelled",
]
ResearchOutcome = Literal[
    "sufficient",
    "partial",
    "insufficient",
    "failed",
    "cancelled",
]


class CollectedSource(TypedDict, total=False):
    source_id: str
    url: str
    canonical_url: str
    final_url: str
    redirect_chain: list[str]
    title: str
    domain: str
    registrable_domain: str
    provider: str
    query_used: str
    query_language: str
    query_origin: str
    matched_queries: list[str]
    matched_providers: list[str]
    query_attributions: list[dict[str, Any]]
    snippet: str
    extracted_content: str
    evidence_summary: str
    source_language: str  # fa | en | mixed | unknown
    source_language_confidence: str  # medium | low | none
    source_language_method: str
    published_date: str | None
    author: str | None
    quality_score: float
    quality_breakdown: dict[str, Any]
    status: str  # collected | fetched | fetch_failed | blocked
    http_status: int | None
    error_reason: str | None
    retrieved_at: str
    extraction_status: str  # pending | completed | partial | empty | failed | truncated
    chunks_count: int
    truncated: bool


class ExtractedFinding(TypedDict, total=False):
    finding_id: str
    subquestion: str
    claim: str
    evidence_excerpt: str
    source_url: str
    source_id: str
    canonical_url: str
    source_title: str
    supporting_source_urls: list[str]
    supporting_source_ids: list[str]
    evidence_ids: list[str]
    chunk_id: str | None
    claim_type: str  # fact | assumption | estimate | opinion
    confidence: float
    contradicts_other: bool
    verification_status: str  # supported | partially_supported | unsupported | contradicted | unverifiable
    verification_rationale: str
    excerpt_verified: bool
    excerpt_match_type: str  # exact | normalized | approximate | unverified


class EvidenceItem(TypedDict, total=False):
    evidence_id: str
    source_id: str
    source_url: str
    canonical_url: str
    final_url: str
    source_title: str
    published_date: str | None
    author: str | None
    chunk_id: str
    statement: str
    exact_excerpt: str
    excerpt_verified: bool
    excerpt_match_type: str  # exact | normalized | approximate | unverified
    excerpt_location: str | None
    source_language: str  # fa | en | mixed | unknown
    directness: str  # direct | indirect | contextual
    entities: list[str]
    dates: list[str]
    numbers: list[str]
    uncertainty: str | None
    query_used: str
    extraction_method: str
    extraction_status: str
    extracted_at: str


class ResearchPlan(TypedDict, total=False):
    objective: str
    methodology: str
    subquestions: list[str]
    planned_queries: list[str]
    query_metadata: list[dict[str, Any]]
    quality_criteria: list[str]


class ResearchGraphState(TypedDict, total=False):
    """Explicitly typed state shared across all LangGraph research nodes."""

    # Task identifiers & limits
    task_id: str
    thread_id: str
    model_name: str
    search_provider_name: str
    research_depth: str
    max_iterations: int
    max_subquestions: int
    max_searches: int
    max_sources: int

    # Question & planning
    raw_question: str
    question_language: str  # fa | en | mixed | unknown
    question_language_confidence: str  # medium | low | none
    title: str
    normalized_question: str
    objective: str
    key_concepts: list[str]
    subquestions: list[str]
    research_plan: ResearchPlan

    # Search & loop control
    pending_queries: list[str]
    pending_query_metadata: list[dict[str, Any]]
    executed_queries: list[str]
    executed_query_metadata: list[dict[str, Any]]
    raw_search_results: list[dict[str, Any]]
    source_language_summary: dict[str, int]
    english_only_for_persian_question: bool
    iteration: int
    searches_executed: int
    search_errors: list[str]
    needs_more_research: bool
    cancelled: bool

    # Collected evidence & analysis
    sources: list[CollectedSource]
    evidence_items: list[EvidenceItem]
    findings: list[ExtractedFinding]
    verification_results: list[dict[str, Any]]
    contradictions: list[str]
    gaps: list[str]
    limitations: list[str]
    confidence_level: str  # high | medium | low | insufficient
    confidence_score: float
    confidence_breakdown: dict[str, Any]
    duplicate_findings_removed: int
    truncated_sources_count: int
    truncation_metrics: dict[str, Any]
    extracted_source_hashes: dict[str, str]
    skipped_extraction_sources_count: int
    extraction_failures: list[str]
    excerpt_retries: int
    excerpt_retry_succeeded: int
    verbatim_exact_quotes_count: int
    normalized_quotes_count: int
    verified_quotes_count: int
    exact_quotes_count: int  # Deprecated legacy alias for verified_quotes_count (exact + normalized)
    approximate_quotes_count: int
    rejected_quotes_count: int
    quote_metric_records: dict[str, str]

    # Synthesis & report outputs
    executive_summary: str
    synthesis_notes: str
    synthesis_validation: dict[str, Any]
    source_independence_summary: dict[str, Any]
    freshness_summary: dict[str, Any]
    research_intent: dict[str, Any]
    semantic_reasoning_summary: dict[str, Any]
    contradiction_groups: list[dict[str, Any]]
    research_sufficiency: dict[str, Any]
    execution_diagnostics: dict[str, Any]
    report_title: str
    report_markdown: str
    report_html: str
    report_json: dict[str, Any]

    # Workflow tracking
    current_stage: str
    progress: int
    status: str  # running | completed | failed | cancelled
    stop_reason: StopReason | str
    research_outcome: ResearchOutcome | str
    completion_summary: str
    error_message: str | None
    stage_history: list[str]
    events: list[dict[str, Any]]
