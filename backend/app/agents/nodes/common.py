"""Shared types, strict LLM output schemas, and helper utilities for research graph nodes."""

from __future__ import annotations

import asyncio
import hashlib
import re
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


def utc_iso() -> str:
    return datetime.now(UTC).isoformat()


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("|".join(parts).encode("utf-8", errors="replace")).hexdigest()[:12]
    return f"{prefix}-{digest}"


def should_abort(state: ResearchGraphState, deps: ResearchGraphDeps) -> bool:
    if state.get("cancelled"):
        return True
    return bool(deps.is_cancelled and deps.is_cancelled())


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
) -> dict[str, Any]:
    """Call Ollama in JSON mode and parse the response, with one strict retry on parse error."""
    effective_temp = deps.temperature if temperature is None else temperature
    effective_system = deps.system_prompt.strip() or SYSTEM_RESEARCHER
    messages = [
        {"role": "system", "content": effective_system},
        {"role": "user", "content": user_prompt},
    ]
    result = await deps.ollama.chat(
        model_name,
        messages,
        temperature=effective_temp,
        json_mode=True,
    )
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
        retry_result = await deps.ollama.chat(
            model_name,
            retry_messages,
            temperature=0.0,
            json_mode=True,
        )
        return extract_json_object(retry_result.content)
