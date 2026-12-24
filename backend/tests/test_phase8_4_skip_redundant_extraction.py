"""Phase 8.4 regression tests for content-hash redundant-extraction prevention."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from app.agents.nodes.evidence_extraction import make_evidence_extraction_node
from app.integrations.ollama.client import OllamaGenerationResult


def _make_deps(llm_responses: list[dict[str, Any]]) -> MagicMock:
    deps = MagicMock()
    deps.chunk_size = 1500
    deps.chunk_overlap = 150
    deps.max_chunks_per_source = 3
    deps.temperature = 0.2
    deps.system_prompt = "Return valid JSON."
    deps.cancel_check = None
    deps.is_cancelled = lambda: False
    deps.emit_event = AsyncMock()
    deps.ollama = MagicMock()
    deps.ollama.chat = AsyncMock(
        side_effect=[
            OllamaGenerationResult(
                model="qwen3.5:9b",
                content=json.dumps(resp),
                latency_ms=10,
                eval_count=20,
            )
            for resp in llm_responses
        ]
    )
    return deps


def _src(url: str, content: str, source_id: str | None = None) -> dict[str, Any]:
    s: dict[str, Any] = {
        "url": url,
        "final_url": url,
        "canonical_url": url,
        "title": url,
        "status": "fetched",
        "extracted_content": content,
    }
    if source_id:
        s["source_id"] = source_id
    return s


@pytest.mark.asyncio
async def test_first_iter_extracts_and_second_iter_skips_unchanged_sources() -> None:
    payload = {
        "findings": [
            {
                "subquestion": "What are benefits?",
                "claim": "Face recognition enables fast authentication.",
                "evidence_excerpt": "Face recognition enables fast authentication in devices.",
                "source_url": "https://example.com/a",
                "claim_type": "fact",
                "confidence": 0.8,
            }
        ],
        "source_summaries": {"https://example.com/a": "Summary A"},
    }
    deps = _make_deps([payload])
    node = make_evidence_extraction_node(deps)

    state1: dict[str, Any] = {
        "normalized_question": "Face recognition pros and cons",
        "subquestions": ["What are benefits?"],
        "model_name": "qwen3.5:9b",
        "sources": [_src("https://example.com/a", "Face recognition enables fast authentication in devices.")],
        "findings": [],
        "evidence_items": [],
        "events": [],
        "stage_history": [],
    }
    res1 = await node(state1)  # type: ignore[arg-type]
    assert deps.ollama.chat.call_count == 1
    assert len(res1["findings"]) == 1
    assert len(res1["extracted_source_hashes"]) == 1

    # Iteration 2 with exact same unchanged source -> MUST skip LLM call!
    state2 = {**state1, **res1}
    res2 = await node(state2)  # type: ignore[arg-type]
    assert deps.ollama.chat.call_count == 1  # NO second LLM call!
    assert res2["events"][-1]["payload"]["extraction_skipped"] is True
    assert res2["events"][-1]["payload"]["skipped_already_extracted_count"] == 1
    assert "Skipped redundant evidence extraction" in res2["events"][-1]["message"]


@pytest.mark.asyncio
async def test_new_source_is_extracted_while_existing_unchanged_is_skipped() -> None:
    p1 = {
        "findings": [
            {
                "subquestion": "Benefits",
                "claim": "Fast matching.",
                "evidence_excerpt": "Fast matching on mobile.",
                "source_url": "https://example.com/a",
                "claim_type": "fact",
                "confidence": 0.8,
            }
        ],
        "source_summaries": {},
    }
    p2 = {
        "findings": [
            {
                "subquestion": "Risks",
                "claim": "Privacy concerns exist.",
                "evidence_excerpt": "Privacy concerns exist in public deployments.",
                "source_url": "https://example.com/b",
                "claim_type": "fact",
                "confidence": 0.75,
            }
        ],
        "source_summaries": {},
    }
    deps = _make_deps([p1, p2])
    node = make_evidence_extraction_node(deps)

    state1: dict[str, Any] = {
        "normalized_question": "Face recognition pros and cons",
        "subquestions": ["Benefits", "Risks"],
        "model_name": "qwen3.5:9b",
        "sources": [_src("https://example.com/a", "Fast matching on mobile.")],
        "findings": [],
        "evidence_items": [],
        "events": [],
        "stage_history": [],
    }
    res1 = await node(state1)  # type: ignore[arg-type]
    assert deps.ollama.chat.call_count == 1

    # Add genuinely new source B alongside unchanged A -> only B should be extracted
    state2 = {
        **state1,
        **res1,
        "sources": [
            *res1["sources"],
            _src("https://example.com/b", "Privacy concerns exist in public deployments."),
        ],
    }
    res2 = await node(state2)  # type: ignore[arg-type]
    assert deps.ollama.chat.call_count == 2  # +1 call ONLY for B
    assert len(res2["findings"]) == 2
    assert res2["skipped_extraction_sources_count"] == 1


@pytest.mark.asyncio
async def test_changed_source_content_triggers_reextraction() -> None:
    p1 = {
        "findings": [
            {
                "subquestion": "Q",
                "claim": "Old claim.",
                "evidence_excerpt": "Old source text version 1.",
                "source_url": "https://example.com/a",
                "claim_type": "fact",
                "confidence": 0.7,
            }
        ],
        "source_summaries": {},
    }
    p2 = {
        "findings": [
            {
                "subquestion": "Q",
                "claim": "Updated claim.",
                "evidence_excerpt": "Updated source text version 2.",
                "source_url": "https://example.com/a",
                "claim_type": "fact",
                "confidence": 0.85,
            }
        ],
        "source_summaries": {},
    }
    deps = _make_deps([p1, p2])
    node = make_evidence_extraction_node(deps)

    state1: dict[str, Any] = {
        "normalized_question": "Topic",
        "subquestions": ["Q"],
        "model_name": "qwen3.5:9b",
        "sources": [_src("https://example.com/a", "Old source text version 1.")],
        "findings": [],
        "evidence_items": [],
        "events": [],
        "stage_history": [],
    }
    res1 = await node(state1)  # type: ignore[arg-type]
    assert deps.ollama.chat.call_count == 1

    # Same URL, NEW content -> hash changed -> MUST re-extract
    state2 = {
        **state1,
        **res1,
        "sources": [
            _src(
                "https://example.com/a",
                "Updated source text version 2.",
                source_id=res1["sources"][0]["source_id"],
            )
        ],
    }
    res2 = await node(state2)  # type: ignore[arg-type]
    assert deps.ollama.chat.call_count == 2
    assert any("Updated claim." in f["claim"] for f in res2["findings"])


@pytest.mark.asyncio
async def test_cancelled_before_extraction_does_not_call_llm() -> None:
    deps = _make_deps([])
    deps.is_cancelled = lambda: True
    node = make_evidence_extraction_node(deps)
    res = await node(
        {  # type: ignore[arg-type]
            "normalized_question": "Q",
            "model_name": "qwen3.5:9b",
            "sources": [_src("https://example.com/a", "Some text.")],
        }
    )
    assert res["cancelled"] is True
    assert res["status"] == "cancelled"
    assert deps.ollama.chat.call_count == 0
