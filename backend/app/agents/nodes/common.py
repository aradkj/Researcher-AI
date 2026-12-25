"""Shared types, strict LLM output schemas, and helper utilities for research graph nodes."""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.agents.prompts.templates import SYSTEM_RESEARCHER
from app.agents.state import ResearchGraphState
from app.integrations.ollama.client import OllamaClient, extract_json_object
from app.integrations.search.providers import SearchProvider


class _StrictLLMBase(BaseModel):
    """Reject unexpected injected fields returned by untrusted-influenced LLM output."""

    model_config = ConfigDict(extra="forbid")


class QuestionAnalysisOutput(_StrictLLMBase):
    title: str = ""
    normalized_question: str = ""
    objective: str = ""
    key_concepts: list[str] = Field(default_factory=list)
    subquestions: list[str] = Field(default_factory=list)


class QueryMetaOutput(_StrictLLMBase):
    query: str = ""
    language: str = "unknown"
    origin: str = "original"
    subquestion: str = ""


class ResearchPlanOutput(_StrictLLMBase):
    methodology: str = ""
    planned_queries: list[str] = Field(default_factory=list)
    query_metadata: list[QueryMetaOutput] = Field(default_factory=list)
    quality_criteria: list[str] = Field(default_factory=list)


class FindingItemOutput(_StrictLLMBase):
    subquestion: str = ""
    claim: str = ""
    evidence_excerpt: str = ""
    source_url: str = ""
    claim_type: str = "fact"
    confidence: float = 0.5


class ExtractionOutput(_StrictLLMBase):
    findings: list[FindingItemOutput] = Field(default_factory=list)
    source_summaries: dict[str, str] = Field(default_factory=dict)


class QuoteRetryOutput(_StrictLLMBase):
    exact_quote: str = ""
    found: bool = False


class EvaluationOutput(_StrictLLMBase):
    contradictions: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    follow_up_queries: list[str] = Field(default_factory=list)
    confidence_level: str = "low"
    confidence_score: float = 0.5
    needs_more_research: bool = False


class SynthesisOutput(_StrictLLMBase):
    executive_summary: str = ""
    synthesis_notes: str = ""
    key_takeaways: list[str] = Field(default_factory=list)


EventCallback = Callable[[str, str, str, int, dict[str, Any]], Awaitable[None]]
CancelCheck = Callable[[], bool]


@dataclass(slots=True)
class ResearchGraphDeps:
    """Injected runtime dependencies for deterministic testing and live execution."""

    ollama: OllamaClient
    search_provider: SearchProvider
    fetch_timeout_seconds: int = 12
    fetch_max_bytes: int = 1_048_576
    search_max_results: int = 6
    resolve_dns_for_fetch: bool = True
    system_prompt: str = SYSTEM_RESEARCHER
    temperature: float = 0.2
    chunk_size: int = 1200
    chunk_overlap: int = 120
    max_chunks_per_source: int = 4
    fetch_semaphore: asyncio.Semaphore | None = None
    emit_event: EventCallback | None = None
    is_cancelled: CancelCheck | None = None
    # Hybrid semantic reasoning (Wave 5.0.1)
    semantic_engine: Any = None
    semantic_reasoning_enabled: bool = False
    semantic_reasoning_timeout_seconds: int = 30
    semantic_reasoning_max_pairs: int = 12
    # Optional monotonic wall-clock deadline and centralized policy for graceful completion
    deadline_monotonic: float | None = None
    deadline_policy: DeadlinePolicy | None = None


@dataclass(frozen=True, slots=True)
class DeadlinePolicy:
    """Centralized, model-agnostic deadline reserves for graceful task finalization.

    All timings are wall-clock seconds relative to `deps.deadline_monotonic`.
    """

    # Minimum remaining budget required to start a whole new follow-up research iteration
    follow_up_iteration_reserve_s: float = 90.0
    # Minimum remaining budget required to start extracting the next source
    extraction_source_reserve_s: float = 60.0
    # Reserve kept for optional LLM analysis (semantic reasoning, LLM evidence evaluation)
    optional_analysis_reserve_s: float = 40.0
    # Reserve kept exclusively for synthesis + report generation + DB persistence
    finalization_reserve_s: float = 30.0
    # Minimum margin kept for deterministic report generation & DB commit
    persistence_margin_s: float = 10.0
    # Floor for any bounded LLM call timeout (seconds); below this we skip instead of firing a doomed call
    min_llm_call_timeout_s: float = 5.0
    # Default per-call ceiling when remaining budget is ample
    default_llm_call_timeout_s: float = 120.0


DEFAULT_DEADLINE_POLICY = DeadlinePolicy()


def get_deadline_policy(deps: ResearchGraphDeps) -> DeadlinePolicy:
    """Return the active `DeadlinePolicy`, falling back to defaults for mock/legacy deps."""
    policy = getattr(deps, "deadline_policy", None)
    if isinstance(policy, DeadlinePolicy):
        return policy
    return DEFAULT_DEADLINE_POLICY


def remaining_budget_seconds(deps: ResearchGraphDeps) -> float | None:
    """Return remaining seconds before the task wall-clock deadline, or None if unbounded."""
    deadline = getattr(deps, "deadline_monotonic", None)
    if not isinstance(deadline, (int, float)):
        return None
    return float(deadline) - time.monotonic()


def bounded_call_timeout(
    deps: ResearchGraphDeps,
    *,
    reserve_s: float,
    default_timeout_s: float | None = None,
    min_timeout_s: float | None = None,
) -> float | None:
    """Compute a per-call timeout that preserves `reserve_s` for downstream finalization.

    Returns:
        - `None` when no task deadline is configured (unbounded).
        - `0.0` when remaining budget cannot satisfy `reserve_s + min_timeout_s` (caller should skip/fallback).
        - A positive float capped to `default_timeout_s` otherwise.
    """
    remaining = remaining_budget_seconds(deps)
    if remaining is None:
        return None
    policy = get_deadline_policy(deps)
    floor = policy.min_llm_call_timeout_s if min_timeout_s is None else min_timeout_s
    ceiling = default_timeout_s
    if ceiling is None:
        client_timeout = getattr(getattr(deps, "ollama", None), "timeout_seconds", None)
        ceiling = (
            float(client_timeout)
            if isinstance(client_timeout, (int, float)) and client_timeout > 0
            else policy.default_llm_call_timeout_s
        )
    usable = remaining - max(0.0, reserve_s)
    if usable < floor:
        return 0.0
    return round(min(float(ceiling), usable), 2)


def utc_iso() -> str:
    return datetime.now(UTC).isoformat()


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


_ERROR_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{8,}"), "Bearer ***REDACTED***"),
    (
        re.compile(
            r"(?i)(authorization|x-subscription-token|x-api-key|cookie)\s*[:=]\s*[^\r\n;,]{4,}"
        ),
        r"\1: ***REDACTED***",
    ),
    (
        re.compile(
            r"(?i)(?:[?&]|\b)(api[_-]?key|apikey|token|access[_-]?token|key|secret|password|auth)\s*[:=]\s*[^&#\s;,\"']+"
        ),
        r"\1=***REDACTED***",
    ),
    (
        re.compile(r"\b(?:sk-[A-Za-z0-9_\-]{12,}|tvly-[A-Za-z0-9_\-]{12,}|BSA[A-Za-z0-9_\-]{12,}|gh[pousr]_[A-Za-z0-9]{16,}|AIza[A-Za-z0-9_\-]{20,})"),
        "***REDACTED***",
    ),
    (
        re.compile(r"(?:[A-Za-z]:\\(?:[^\s\\/:*?\"<>|]+\\)+[^\s\\/:*?\"<>|]+|/(?:home|Users|var|etc|opt|srv|root)/[^\s\"']+)"),
        "[path-redacted]",
    ),
)


def sanitize_error_text(text: str, extra_secrets: tuple[str, ...] = ()) -> str:
    """Scrub API keys, bearer tokens, sensitive query params, headers, and local paths from errors."""
    cleaned = str(text or "")
    for secret in extra_secrets:
        if secret:
            cleaned = cleaned.replace(secret, "***REDACTED***")
    for pattern, repl in _ERROR_SECRET_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    return cleaned[:500]


def stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("|".join(parts).encode("utf-8", errors="replace")).hexdigest()[:12]
    return f"{prefix}-{digest}"


def should_abort(state: ResearchGraphState, deps: ResearchGraphDeps) -> bool:
    if state.get("cancelled"):
        return True
    return bool(deps.is_cancelled and deps.is_cancelled())


STOP_REASON_MESSAGES: dict[str, str] = {
    "sufficient_evidence": "Research completed with sufficient supporting evidence.",
    "insufficient_evidence": "Research execution finished, but available evidence was insufficient to fully answer the question.",
    "max_iterations_reached": "Research stopped because the maximum iteration limit was reached.",
    "max_searches_reached": "Research stopped because the maximum search limit was reached.",
    "no_new_queries": "Research stopped because no eligible unseen follow-up query remained.",
    "provider_unconfigured": "Research could not run search because no usable search provider is configured.",
    "search_failed": "Research could not obtain evidence because search execution failed.",
    "cancelled": "Research task was cancelled before completion.",
}


def resolve_stop_reason_and_outcome(
    *,
    cancelled: bool = False,
    provider_configured: bool = True,
    needs_more_research: bool = False,
    iteration: int = 0,
    max_iterations: int = 2,
    searches_executed: int = 0,
    max_searches: int = 12,
    has_new_queries: bool = False,
    findings_count: int = 0,
    supported_or_partial_count: int = 0,
    confidence_level: str = "insufficient",
    has_gaps: bool = False,
    has_search_errors: bool = False,
) -> tuple[str, str, str]:
    """Deterministically map terminal workflow state to `(stop_reason, research_outcome, summary)`.

    Precedence (strict, deterministic):
    1. `cancelled`
    2. `provider_unconfigured` (no usable search provider and no findings)
    3. `search_failed` (search errors with zero findings)
    4. Technical stop when `needs_more_research` is True:
       - `max_iterations_reached`
       - `max_searches_reached`
       - `no_new_queries`
    5. Natural stop:
       - `sufficient_evidence` only when supported/partial claims exist, confidence is high/medium, and no gaps remain
       - `insufficient_evidence` otherwise
    """
    if cancelled:
        reason = "cancelled"
        return reason, "cancelled", STOP_REASON_MESSAGES[reason]
    if not provider_configured:
        reason = "provider_unconfigured"
        if findings_count == 0:
            return reason, "failed", STOP_REASON_MESSAGES[reason]
        if supported_or_partial_count > 0:
            return (
                reason,
                "partial",
                "Research could not continue because no usable search provider is configured; previously collected supported findings were preserved.",
            )
        return (
            reason,
            "insufficient",
            "Research stopped because no usable search provider is configured and existing findings could not be verified.",
        )
    if has_search_errors and findings_count == 0:
        reason = "search_failed"
        return reason, "failed", STOP_REASON_MESSAGES[reason]

    partial_or_insuff = "partial" if supported_or_partial_count > 0 else "insufficient"
    if needs_more_research:
        if iteration >= max(1, max_iterations):
            reason = "max_iterations_reached"
            return reason, partial_or_insuff, STOP_REASON_MESSAGES[reason]
        if searches_executed >= max(1, max_searches):
            reason = "max_searches_reached"
            return reason, partial_or_insuff, STOP_REASON_MESSAGES[reason]
        if not has_new_queries:
            reason = "no_new_queries"
            return reason, partial_or_insuff, STOP_REASON_MESSAGES[reason]

    if (
        supported_or_partial_count > 0
        and confidence_level in {"high", "medium"}
        and not has_gaps
    ):
        reason = "sufficient_evidence"
        return reason, "sufficient", STOP_REASON_MESSAGES[reason]
    reason = "insufficient_evidence"
    return reason, partial_or_insuff, STOP_REASON_MESSAGES[reason]


def count_supported_or_partial_findings(state: ResearchGraphState) -> int:
    return sum(
        1
        for f in state.get("findings", [])
        if f.get("verification_status") in {"supported", "partially_supported"}
    )


async def notify(
    deps: ResearchGraphDeps,
    stage: str,
    severity: str,
    message: str,
    progress: int,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    event = {
        "stage": stage,
        "severity": severity,
        "message": message,
        "progress": progress,
        "payload": payload or {},
        "timestamp": utc_iso(),
    }
    if deps.emit_event is not None:
        await deps.emit_event(stage, severity, message, progress, payload or {})
    return event


async def call_llm_json(
    deps: ResearchGraphDeps,
    model_name: str,
    user_prompt: str,
    *,
    temperature: float | None = None,
    reserve_s: float | None = None,
) -> dict[str, Any]:
    """Call Ollama in JSON mode and parse the response, with one strict retry on parse error.

    When `reserve_s` is provided and `deps.deadline_monotonic` is set, both the initial call
    and the optional JSON-repair retry are capped so downstream finalization keeps its reserve.
    Raises `TimeoutError` immediately if insufficient budget remains.
    """
    effective_temp = deps.temperature if temperature is None else temperature
    effective_system = deps.system_prompt.strip() or SYSTEM_RESEARCHER
    messages = [
        {"role": "system", "content": effective_system},
        {"role": "user", "content": user_prompt},
    ]

    async def _invoke(call_messages: list[dict[str, str]], call_temp: float):
        if reserve_s is None:
            return await deps.ollama.chat(
                model_name,
                call_messages,
                temperature=call_temp,
                json_mode=True,
            )
        call_timeout = bounded_call_timeout(deps, reserve_s=reserve_s)
        if call_timeout == 0.0:
            raise TimeoutError(
                f"Insufficient task time budget remaining to preserve {reserve_s:.0f}s reserve."
            )
        if call_timeout is None:
            return await deps.ollama.chat(
                model_name,
                call_messages,
                temperature=call_temp,
                json_mode=True,
            )
        return await asyncio.wait_for(
            deps.ollama.chat(
                model_name,
                call_messages,
                temperature=call_temp,
                json_mode=True,
                timeout_seconds=call_timeout,
            ),
            timeout=call_timeout + 1.0,
        )

    result = await _invoke(messages, effective_temp)
    try:
        return extract_json_object(result.content)
    except ValueError:
        retry_messages = [
            *messages,
            {"role": "assistant", "content": result.content[:1500]},
            {
                "role": "user",
                "content": "Return ONLY a valid raw JSON object matching the schema. No commentary.",
            },
        ]
        retry_result = await _invoke(retry_messages, 0.0)
        return extract_json_object(retry_result.content)
