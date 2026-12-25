"""Regression tests for deadline-aware graceful completion across LangGraph nodes."""

from __future__ import annotations

import json
import time
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from app.agents.nodes.common import remaining_budget_seconds
from app.agents.nodes.evidence_extraction import make_evidence_extraction_node
from app.agents.nodes.gap_analysis import make_gap_analysis_node
from app.integrations.ollama.client import OllamaGenerationResult


def _make_deps(
    *,
    llm_responses: list[dict[str, Any]] | None = None,
    deadline_monotonic: float | None = None,
) -> MagicMock:
    deps = MagicMock()
    deps.chunk_size = 1500
    deps.chunk_overlap = 150
    deps.max_chunks_per_source = 3
    deps.temperature = 0.2
    deps.system_prompt = "Return valid JSON."
    deps.is_cancelled = lambda: False
    deps.emit_event = AsyncMock()
    deps.deadline_monotonic = deadline_monotonic
    deps.search_provider = MagicMock()
    deps.search_provider.is_configured = lambda: True
    deps.ollama = MagicMock()
    deps.ollama.chat = AsyncMock(
        side_effect=[
            OllamaGenerationResult(
                model="ornith:latest",
                content=json.dumps(r),
                latency_ms=10,
                eval_count=20,
            )
            for r in (llm_responses or [])
        ]
    )
    return deps


def test_remaining_budget_seconds() -> None:
    d_none = _make_deps(deadline_monotonic=None)
    assert remaining_budget_seconds(d_none) is None

    d_future = _make_deps(deadline_monotonic=time.monotonic() + 120.0)
    rem = remaining_budget_seconds(d_future)
    assert rem is not None and 110.0 < rem <= 120.0

    d_past = _make_deps(deadline_monotonic=time.monotonic() - 5.0)
    rem_past = remaining_budget_seconds(d_past)
    assert rem_past is not None and rem_past < 0.0


@pytest.mark.asyncio
async def test_gap_analysis_stops_gracefully_on_low_time_budget_with_partial_outcome() -> None:
    deps = _make_deps(deadline_monotonic=time.monotonic() + 30.0)
    node = make_gap_analysis_node(deps)
    state: dict[str, Any] = {
        "iteration": 1,
        "max_iterations": 2,
        "searches_executed": 4,
        "max_searches": 12,
        "needs_more_research": True,
        "pending_queries": ["follow-up query 1"],
        "executed_queries": ["initial query 1"],
        "findings": [
            {"claim": "Supported claim", "verification_status": "supported"},
        ],
        "events": [],
        "stage_history": [],
    }
    res = await node(state)  # type: ignore[arg-type]
    assert res["needs_more_research"] is False
    assert res["stop_reason"] == "time_budget_reached"
    assert res["research_outcome"] == "partial"
    assert "time budget" in res["completion_summary"].lower()
    assert res["pending_queries"] == []


@pytest.mark.asyncio
async def test_gap_analysis_stops_gracefully_with_insufficient_when_no_supported_findings() -> None:
    deps = _make_deps(deadline_monotonic=time.monotonic() + 15.0)
    node = make_gap_analysis_node(deps)
    state: dict[str, Any] = {
        "iteration": 1,
        "max_iterations": 2,
        "searches_executed": 2,
        "max_searches": 12,
        "needs_more_research": True,
        "pending_queries": ["follow-up query 1"],
        "executed_queries": ["initial query 1"],
        "findings": [],
        "events": [],
        "stage_history": [],
    }
    res = await node(state)  # type: ignore[arg-type]
    assert res["needs_more_research"] is False
    assert res["stop_reason"] == "time_budget_reached"
    assert res["research_outcome"] == "insufficient"


@pytest.mark.asyncio
async def test_gap_analysis_continues_iteration_when_budget_is_sufficient() -> None:
    deps = _make_deps(deadline_monotonic=time.monotonic() + 180.0)
    node = make_gap_analysis_node(deps)
    state: dict[str, Any] = {
        "iteration": 1,
        "max_iterations": 2,
        "searches_executed": 4,
        "max_searches": 12,
        "needs_more_research": True,
        "pending_queries": ["follow-up query 1"],
        "executed_queries": ["initial query 1"],
        "findings": [],
        "events": [],
        "stage_history": [],
    }
    res = await node(state)  # type: ignore[arg-type]
    assert res["needs_more_research"] is True
    assert res["pending_queries"] == ["follow-up query 1"]


@pytest.mark.asyncio
async def test_evidence_extraction_stops_early_on_low_budget_leaving_source_unhashed() -> None:
    deps = _make_deps(
        llm_responses=[],
        deadline_monotonic=time.monotonic() + 20.0,
    )
    node = make_evidence_extraction_node(deps)
    state: dict[str, Any] = {
        "normalized_question": "Q",
        "subquestions": [],
        "model_name": "ornith:latest",
        "sources": [
            {
                "source_id": "src-1",
                "url": "https://example.com/1",
                "final_url": "https://example.com/1",
                "canonical_url": "https://example.com/1",
                "title": "Doc 1",
                "status": "fetched",
                "extracted_content": "Some real content.",
            }
        ],
        "findings": [{"finding_id": "f1", "claim": "Existing verified finding."}],
        "evidence_items": [],
        "events": [],
        "stage_history": [],
    }
    res = await node(state)  # type: ignore[arg-type]
    # Must NOT invoke LLM when budget < 45s
    assert deps.ollama.chat.call_count == 0
    # Must NOT hash unprocessed source (stays retryable!)
    assert res["extracted_source_hashes"] == {}
    # Must preserve existing findings
    assert len(res["findings"]) == 1
    assert any(e.get("payload", {}).get("time_budget_stop") is True for e in res["events"])
