"""Deterministic mocked-clock adversarial tests for DeadlinePolicy and budget-aware nodes."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from app.agents.nodes.claim_verification import make_claim_verification_node
from app.agents.nodes.common import (
    DEFAULT_DEADLINE_POLICY,
    DeadlinePolicy,
    bounded_call_timeout,
    call_llm_json,
    remaining_budget_seconds,
)
from app.agents.nodes.evidence_evaluation import make_evidence_evaluation_node
from app.agents.nodes.evidence_extraction import make_evidence_extraction_node
from app.agents.nodes.gap_analysis import make_gap_analysis_node
from app.agents.nodes.synthesis import make_synthesis_node
from app.integrations.ollama.client import OllamaGenerationResult, OllamaTimeoutError


def _make_deps(
    *,
    llm_responses: list[dict[str, Any] | str | Exception] | None = None,
    deadline_monotonic: float | None = None,
    deadline_policy: DeadlinePolicy | None = None,
    client_timeout_s: float = 120.0,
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
    deps.deadline_policy = deadline_policy
    deps.search_provider = MagicMock()
    deps.search_provider.is_configured = lambda: True
    deps.search_provider.name = "duckduckgo"
    deps.semantic_engine = None
    deps.semantic_reasoning_enabled = False
    deps.semantic_reasoning_timeout_seconds = 30
    deps.semantic_reasoning_max_pairs = 12
    deps.ollama = MagicMock()
    deps.ollama.timeout_seconds = client_timeout_s

    side_effects: list[Any] = []
    for item in llm_responses or []:
        if isinstance(item, Exception):
            side_effects.append(item)
        elif isinstance(item, str):
            side_effects.append(
                OllamaGenerationResult(model="ornith:latest", content=item, latency_ms=10, eval_count=20)
            )
        else:
            side_effects.append(
                OllamaGenerationResult(
                    model="ornith:latest",
                    content=json.dumps(item),
                    latency_ms=10,
                    eval_count=20,
                )
            )
    deps.ollama.chat = AsyncMock(side_effect=side_effects)
    return deps


def test_deadline_policy_ordering_invariants() -> None:
    p = DEFAULT_DEADLINE_POLICY
    assert p.follow_up_iteration_reserve_s > p.extraction_source_reserve_s
    assert p.extraction_source_reserve_s > p.optional_analysis_reserve_s
    assert p.optional_analysis_reserve_s > p.finalization_reserve_s
    assert p.finalization_reserve_s > p.persistence_margin_s
    assert p.persistence_margin_s > p.min_llm_call_timeout_s > 0.0


def test_remaining_budget_seconds_mocked_clock() -> None:
    with patch("app.agents.nodes.common.time.monotonic", return_value=1000.0):
        assert remaining_budget_seconds(_make_deps(deadline_monotonic=None)) is None
        assert remaining_budget_seconds(_make_deps(deadline_monotonic=1120.0)) == 120.0
        assert remaining_budget_seconds(_make_deps(deadline_monotonic=995.0)) == -5.0
        bad_deps = _make_deps()
        bad_deps.deadline_monotonic = MagicMock()
        assert remaining_budget_seconds(bad_deps) is None


def test_bounded_call_timeout_boundaries() -> None:
    with patch("app.agents.nodes.common.time.monotonic", return_value=1000.0):
        assert bounded_call_timeout(_make_deps(deadline_monotonic=None), reserve_s=40.0) is None
        # Ample budget -> clamped to client timeout
        assert (
            bounded_call_timeout(
                _make_deps(deadline_monotonic=1300.0, client_timeout_s=120.0),
                reserve_s=40.0,
            )
            == 120.0
        )
        # Tight budget -> clamped to remaining - reserve
        assert (
            bounded_call_timeout(
                _make_deps(deadline_monotonic=1065.0, client_timeout_s=120.0),
                reserve_s=40.0,
            )
            == 25.0
        )
        # Exact floor boundary (40 + 5 == 45)
        assert (
            bounded_call_timeout(
                _make_deps(deadline_monotonic=1045.0, client_timeout_s=120.0),
                reserve_s=40.0,
                min_timeout_s=5.0,
            )
            == 5.0
        )
        # Just below floor -> 0.0 (skip / fallback)
        assert (
            bounded_call_timeout(
                _make_deps(deadline_monotonic=1044.9, client_timeout_s=120.0),
                reserve_s=40.0,
                min_timeout_s=5.0,
            )
            == 0.0
        )


@pytest.mark.asyncio
async def test_call_llm_json_passes_bounded_timeout_and_skips_when_depleted() -> None:
    deps_low = _make_deps(llm_responses=[{"ok": True}], deadline_monotonic=1042.0)
    with (
        patch("app.agents.nodes.common.time.monotonic", return_value=1000.0),
        pytest.raises(TimeoutError, match="Insufficient task time budget"),
    ):
        await call_llm_json(deps_low, "ornith:latest", "prompt", reserve_s=40.0)
    assert deps_low.ollama.chat.call_count == 0

    deps_ok = _make_deps(llm_responses=[{"ok": True}], deadline_monotonic=1070.0)
    with patch("app.agents.nodes.common.time.monotonic", return_value=1000.0):
        out = await call_llm_json(deps_ok, "ornith:latest", "prompt", reserve_s=40.0)
    assert out == {"ok": True}
    assert deps_ok.ollama.chat.call_args.kwargs["timeout_seconds"] == 30.0


@pytest.mark.asyncio
async def test_call_llm_json_does_not_retry_json_repair_when_budget_exhausted() -> None:
    clock = [1000.0]

    def _now() -> float:
        return clock[0]

    async def _slow_bad_json(*args: Any, **kwargs: Any) -> OllamaGenerationResult:
        clock[0] = 1058.0  # consumes 58s; only 42s left (< 40 + 5)
        return OllamaGenerationResult(
            model="ornith:latest",
            content="not valid json",
            latency_ms=58000,
            eval_count=10,
        )

    deps = _make_deps(deadline_monotonic=1100.0)
    deps.ollama.chat = AsyncMock(side_effect=_slow_bad_json)
    with (
        patch("app.agents.nodes.common.time.monotonic", side_effect=_now),
        pytest.raises(TimeoutError, match="Insufficient task time budget"),
    ):
        await call_llm_json(deps, "ornith:latest", "prompt", reserve_s=40.0)
    # Only the initial call fired; retry was blocked by remaining budget check!
    assert deps.ollama.chat.call_count == 1


@pytest.mark.asyncio
async def test_call_llm_json_wait_for_guards_unresponsive_client() -> None:
    import time as _real_time

    async def _hang(*args: Any, **kwargs: Any) -> OllamaGenerationResult:
        await asyncio.sleep(10.0)
        return OllamaGenerationResult(model="m", content="{}", latency_ms=10000)

    policy = DeadlinePolicy(min_llm_call_timeout_s=0.05)
    deps = _make_deps(deadline_monotonic=_real_time.monotonic() + 0.2, deadline_policy=policy)
    deps.ollama.chat = AsyncMock(side_effect=_hang)
    # Do NOT patch time.monotonic here because asyncio's event loop relies on it.
    with pytest.raises(TimeoutError):
        await call_llm_json(deps, "ornith:latest", "prompt", reserve_s=0.1)


@pytest.mark.asyncio
async def test_gap_analysis_stops_gracefully_below_policy_threshold() -> None:
    deps = _make_deps(deadline_monotonic=1089.9)
    node = make_gap_analysis_node(deps)
    state: dict[str, Any] = {
        "iteration": 1,
        "max_iterations": 2,
        "searches_executed": 4,
        "max_searches": 12,
        "needs_more_research": True,
        "pending_queries": ["follow-up query 1"],
        "executed_queries": ["initial query 1"],
        "findings": [{"claim": "Supported claim", "verification_status": "supported"}],
        "events": [],
        "stage_history": [],
    }
    with patch("app.agents.nodes.common.time.monotonic", return_value=1000.0):
        res = await node(state)  # type: ignore[arg-type]
    assert res["needs_more_research"] is False
    assert res["stop_reason"] == "time_budget_reached"
    assert res["research_outcome"] == "partial"
    assert "time budget" in res["completion_summary"].lower()
    assert res["pending_queries"] == []


@pytest.mark.asyncio
async def test_gap_analysis_stops_gracefully_with_insufficient_when_no_supported_findings() -> None:
    deps = _make_deps(deadline_monotonic=1015.0)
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
    with patch("app.agents.nodes.common.time.monotonic", return_value=1000.0):
        res = await node(state)  # type: ignore[arg-type]
    assert res["needs_more_research"] is False
    assert res["stop_reason"] == "time_budget_reached"
    assert res["research_outcome"] == "insufficient"


@pytest.mark.asyncio
async def test_gap_analysis_continues_at_exact_policy_boundary() -> None:
    deps = _make_deps(deadline_monotonic=1090.0)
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
    with patch("app.agents.nodes.common.time.monotonic", return_value=1000.0):
        res = await node(state)  # type: ignore[arg-type]
    assert res["needs_more_research"] is True
    assert res["pending_queries"] == ["follow-up query 1"]


@pytest.mark.asyncio
async def test_evidence_extraction_stops_before_first_source_leaving_unhashed() -> None:
    deps = _make_deps(llm_responses=[], deadline_monotonic=1059.0)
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
    with patch("app.agents.nodes.common.time.monotonic", return_value=1000.0):
        res = await node(state)  # type: ignore[arg-type]
    assert deps.ollama.chat.call_count == 0
    assert res["extracted_source_hashes"] == {}
    assert len(res["findings"]) == 1
    assert any(e.get("payload", {}).get("time_budget_stop") is True for e in res["events"])


@pytest.mark.asyncio
async def test_evidence_extraction_stops_mid_batch_after_first_source() -> None:
    clock = [1000.0]

    def _now() -> float:
        return clock[0]

    async def _extract_and_advance(*args: Any, **kwargs: Any) -> OllamaGenerationResult:
        clock[0] = 1045.0  # drops remaining from 100s to 55s (< 60s extraction reserve)
        return OllamaGenerationResult(
            model="ornith:latest",
            content=json.dumps(
                {
                    "findings": [
                        {
                            "subquestion": "Q",
                            "claim": "Alpha fact verified.",
                            "evidence_excerpt": "Alpha fact verified.",
                            "source_url": "https://example.com/1",
                            "claim_type": "fact",
                            "confidence": 0.9,
                        }
                    ],
                    "source_summaries": {"https://example.com/1": "Summary 1"},
                }
            ),
            latency_ms=45000,
        )

    deps = _make_deps(deadline_monotonic=1100.0)
    deps.ollama.chat = AsyncMock(side_effect=_extract_and_advance)
    node = make_evidence_extraction_node(deps)
    state: dict[str, Any] = {
        "normalized_question": "Q",
        "subquestions": ["Q"],
        "model_name": "ornith:latest",
        "sources": [
            {
                "source_id": "src-1",
                "url": "https://example.com/1",
                "final_url": "https://example.com/1",
                "canonical_url": "https://example.com/1",
                "title": "Doc 1",
                "status": "fetched",
                "extracted_content": "Alpha fact verified.",
            },
            {
                "source_id": "src-2",
                "url": "https://example.com/2",
                "final_url": "https://example.com/2",
                "canonical_url": "https://example.com/2",
                "title": "Doc 2",
                "status": "fetched",
                "extracted_content": "Beta fact waiting.",
            },
        ],
        "findings": [],
        "evidence_items": [],
        "events": [],
        "stage_history": [],
    }
    with patch("app.agents.nodes.common.time.monotonic", side_effect=_now):
        res = await node(state)  # type: ignore[arg-type]
    assert deps.ollama.chat.call_count == 1
    assert "src-1" in res["extracted_source_hashes"]
    assert "src-2" not in res["extracted_source_hashes"]
    assert len(res["findings"]) == 1


@pytest.mark.asyncio
async def test_evidence_extraction_breaks_cleanly_on_ollama_timeout() -> None:
    deps = _make_deps(
        llm_responses=[OllamaTimeoutError("Timed out", timeout_type="read")],
        deadline_monotonic=1120.0,
    )
    node = make_evidence_extraction_node(deps)
    state: dict[str, Any] = {
        "normalized_question": "Q",
        "subquestions": ["Q"],
        "model_name": "ornith:latest",
        "sources": [
            {
                "source_id": "src-1",
                "url": "https://example.com/1",
                "final_url": "https://example.com/1",
                "canonical_url": "https://example.com/1",
                "title": "Doc 1",
                "status": "fetched",
                "extracted_content": "Alpha content.",
            },
            {
                "source_id": "src-2",
                "url": "https://example.com/2",
                "final_url": "https://example.com/2",
                "canonical_url": "https://example.com/2",
                "title": "Doc 2",
                "status": "fetched",
                "extracted_content": "Beta content.",
            },
        ],
        "findings": [{"finding_id": "f-keep", "claim": "Keep me."}],
        "evidence_items": [],
        "events": [],
        "stage_history": [],
    }
    with patch("app.agents.nodes.common.time.monotonic", return_value=1000.0):
        res = await node(state)  # type: ignore[arg-type]
    # Must break after timeout on source 1 without calling LLM on source 2
    assert deps.ollama.chat.call_count == 1
    assert res["extracted_source_hashes"] == {}
    assert len(res["findings"]) == 1
    assert any("timed out" in msg.lower() for msg in res["extraction_failures"])


@pytest.mark.asyncio
async def test_evidence_extraction_skips_quote_retry_when_budget_tight() -> None:
    clock = [1000.0]

    def _now() -> float:
        return clock[0]

    async def _extract_with_paraphrase(*args: Any, **kwargs: Any) -> OllamaGenerationResult:
        clock[0] = 1058.0  # 42s remaining (< 40 + 5), quote retry must be skipped
        return OllamaGenerationResult(
            model="ornith:latest",
            content=json.dumps(
                {
                    "findings": [
                        {
                            "subquestion": "Q",
                            "claim": "Paraphrased claim.",
                            "evidence_excerpt": "not verbatim in source text",
                            "source_url": "https://example.com/1",
                            "claim_type": "fact",
                            "confidence": 0.7,
                        }
                    ],
                    "source_summaries": {},
                }
            ),
            latency_ms=58000,
        )

    deps = _make_deps(deadline_monotonic=1100.0)
    deps.ollama.chat = AsyncMock(side_effect=_extract_with_paraphrase)
    node = make_evidence_extraction_node(deps)
    state: dict[str, Any] = {
        "normalized_question": "Q",
        "subquestions": ["Q"],
        "model_name": "ornith:latest",
        "sources": [
            {
                "source_id": "src-1",
                "url": "https://example.com/1",
                "final_url": "https://example.com/1",
                "canonical_url": "https://example.com/1",
                "title": "Doc 1",
                "status": "fetched",
                "extracted_content": "Completely different original wording.",
            }
        ],
        "findings": [],
        "evidence_items": [],
        "events": [],
        "stage_history": [],
    }
    with patch("app.agents.nodes.common.time.monotonic", side_effect=_now):
        res = await node(state)  # type: ignore[arg-type]
    # Main extraction ran once; quote retry was skipped due to low remaining budget
    assert deps.ollama.chat.call_count == 1
    assert len(res["findings"]) == 1
    assert res["excerpt_retries"] == 0


@pytest.mark.asyncio
async def test_claim_verification_skips_optional_semantic_llm_on_low_budget() -> None:
    fake_engine = MagicMock()
    fake_engine.assess_pair = AsyncMock()
    deps = _make_deps(deadline_monotonic=1030.0)  # 30s < 40s optional_analysis_reserve_s
    deps.semantic_engine = fake_engine
    deps.semantic_reasoning_enabled = True
    node = make_claim_verification_node(deps)
    state: dict[str, Any] = {
        "model_name": "ornith:latest",
        "findings": [
            {
                "finding_id": "f-1",
                "claim": "Water boils at 100C.",
                "source_url": "https://example.com/1",
                "evidence_ids": ["ev-1"],
            }
        ],
        "evidence_items": [
            {
                "evidence_id": "ev-1",
                "source_id": "src-1",
                "source_url": "https://example.com/1",
                "exact_excerpt": "Water boils at 100C.",
                "excerpt_verified": True,
                "excerpt_match_type": "exact",
                "statement": "Water boils at 100C.",
            }
        ],
        "events": [],
        "stage_history": [],
    }
    with patch("app.agents.nodes.common.time.monotonic", return_value=1000.0):
        res = await node(state)  # type: ignore[arg-type]
    assert fake_engine.assess_pair.call_count == 0
    assert res["semantic_reasoning_summary"]["budget_skipped_pairs"] == 1
    assert len(res["verification_results"]) == 1


@pytest.mark.asyncio
async def test_evidence_evaluation_skips_or_falls_back_on_low_budget_or_timeout() -> None:
    state: dict[str, Any] = {
        "normalized_question": "What is LangGraph?",
        "subquestions": ["What is LangGraph?"],
        "model_name": "ornith:latest",
        "findings": [
            {
                "finding_id": "f-1",
                "claim": "LangGraph builds stateful workflows.",
                "claim_type": "fact",
                "verification_status": "supported",
                "confidence": 0.9,
                "source_url": "https://example.com/1",
            }
        ],
        "verification_results": [
            {
                "claim_id": "f-1",
                "original_claim": "LangGraph builds stateful workflows.",
                "verification_status": "supported",
                "rationale": "Exact match.",
                "supporting_evidence_ids": ["ev-1"],
                "contradicting_evidence_ids": [],
            }
        ],
        "sources": [{"source_id": "src-1", "url": "https://example.com/1", "domain": "example.com"}],
        "contradictions": [],
        "limitations": [],
        "events": [],
        "stage_history": [],
    }

    # Case A: insufficient budget -> skips LLM entirely
    deps_skip = _make_deps(llm_responses=[], deadline_monotonic=1025.0)
    node_skip = make_evidence_evaluation_node(deps_skip)
    with patch("app.agents.nodes.common.time.monotonic", return_value=1000.0):
        res_skip = await node_skip(state)  # type: ignore[arg-type]
    assert deps_skip.ollama.chat.call_count == 0
    assert res_skip["confidence_level"] is not None
    assert any("skipped" in lim.lower() for lim in res_skip["limitations"])

    # Case B: bounded LLM times out -> falls back gracefully
    deps_to = _make_deps(
        llm_responses=[OllamaTimeoutError("Timed out", timeout_type="read")],
        deadline_monotonic=1080.0,
    )
    node_to = make_evidence_evaluation_node(deps_to)
    with patch("app.agents.nodes.common.time.monotonic", return_value=1000.0):
        res_to = await node_to(state)  # type: ignore[arg-type]
    assert deps_to.ollama.chat.call_count == 1
    assert res_to["confidence_level"] is not None
    assert any("timed out" in lim.lower() for lim in res_to["limitations"])


@pytest.mark.asyncio
async def test_synthesis_falls_back_deterministically_on_low_budget_and_timeout() -> None:
    state: dict[str, Any] = {
        "normalized_question": "What is LangGraph?",
        "objective": "Summarize",
        "subquestions": ["What is LangGraph?"],
        "model_name": "ornith:latest",
        "findings": [
            {
                "finding_id": "f-1",
                "claim": "Verified claim A.",
                "verification_status": "supported",
                "source_url": "https://example.com/1",
            },
            {
                "finding_id": "f-2",
                "claim": "Contradicted claim B.",
                "verification_status": "contradicted",
                "source_url": "https://example.com/2",
            },
            {
                "finding_id": "f-3",
                "claim": "Unverified claim C.",
                "verification_status": "unverifiable",
                "source_url": "https://example.com/3",
            },
        ],
        "sources": [{"source_id": "s1", "url": "https://example.com/1"}],
        "evidence_items": [],
        "contradictions": [],
        "gaps": [],
        "limitations": [],
        "events": [],
        "stage_history": [],
    }

    # Case A: insufficient budget -> deterministic synthesis with 0 LLM calls
    deps_skip = _make_deps(deadline_monotonic=1012.0)  # 12s < 10 + 5
    node_skip = make_synthesis_node(deps_skip)
    with patch("app.agents.nodes.common.time.monotonic", return_value=1000.0):
        res_skip = await node_skip(state)  # type: ignore[arg-type]
    assert deps_skip.ollama.chat.call_count == 0
    assert "deterministic mode" in res_skip["executive_summary"].lower()
    assert "Verified claim A." in res_skip["synthesis_notes"]
    assert "Contradicted claim B." in res_skip["synthesis_notes"]
    assert "Unverified claim C." in res_skip["synthesis_notes"]
    assert "### Contradicted Claims" in res_skip["synthesis_notes"]

    # Case B: bounded LLM times out -> deterministic synthesis
    deps_to = _make_deps(
        llm_responses=[OllamaTimeoutError("Timed out", timeout_type="read")],
        deadline_monotonic=1060.0,
    )
    node_to = make_synthesis_node(deps_to)
    with patch("app.agents.nodes.common.time.monotonic", return_value=1000.0):
        res_to = await node_to(state)  # type: ignore[arg-type]
    assert deps_to.ollama.chat.call_count == 1
    assert "deterministic mode" in res_to["executive_summary"].lower()
    assert any("timed out" in lim.lower() for lim in res_to["limitations"])
