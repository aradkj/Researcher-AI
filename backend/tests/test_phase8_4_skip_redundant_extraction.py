"""Phase 8.4 regression tests for content-hash redundant-extraction prevention."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from app.agents.nodes.evidence_extraction import make_evidence_extraction_node
from app.integrations.ollama.client import OllamaGenerationResult


def _make_deps(llm_responses: list[dict[str, Any] | Exception]) -> MagicMock:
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
    side_effects: list[Any] = []
    for resp in llm_responses:
        if isinstance(resp, Exception):
            side_effects.append(resp)
        else:
            side_effects.append(
                OllamaGenerationResult(
                    model="qwen3.5:9b",
                    content=json.dumps(resp),
                    latency_ms=10,
                    eval_count=20,
                )
            )
    deps.ollama.chat = AsyncMock(side_effect=side_effects)
    return deps


def _src(
    url: str,
    content: str = "",
    *,
    snippet: str = "",
    source_id: str | None = None,
) -> dict[str, Any]:
    s: dict[str, Any] = {
        "url": url,
        "final_url": url,
        "canonical_url": url,
        "title": url,
        "status": "fetched",
        "extracted_content": content,
        "snippet": snippet,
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
        "sources": [
            _src("https://example.com/a", "Face recognition enables fast authentication in devices.")
        ],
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
async def test_failed_extraction_is_not_hashed_and_remains_retryable() -> None:
    p_ok = {
        "findings": [
            {
                "subquestion": "Q",
                "claim": "Recovered claim.",
                "evidence_excerpt": "Recovered fact text.",
                "source_url": "https://example.com/retry",
                "claim_type": "fact",
                "confidence": 0.8,
            }
        ],
        "source_summaries": {},
    }
    deps = _make_deps([RuntimeError("transient error"), p_ok])
    node = make_evidence_extraction_node(deps)
    base_state: dict[str, Any] = {
        "normalized_question": "Retry topic",
        "subquestions": ["Q"],
        "model_name": "qwen3.5:9b",
        "sources": [_src("https://example.com/retry", "Recovered fact text.")],
        "findings": [],
        "evidence_items": [],
        "events": [],
        "stage_history": [],
    }
    res1 = await node(base_state)  # type: ignore[arg-type]
    assert deps.ollama.chat.call_count == 1
    assert res1["extracted_source_hashes"] == {}
    assert res1["sources"][0]["extraction_status"] == "failed"

    # Retry succeeds and records hash only after valid extraction
    res2 = await node({**base_state, **res1})  # type: ignore[arg-type]
    assert deps.ollama.chat.call_count == 2
    assert len(res2["extracted_source_hashes"]) == 1
    assert len(res2["findings"]) == 1


@pytest.mark.asyncio
async def test_checkpoint_roundtrip_preserves_hashes_and_contradictions() -> None:
    payload = {
        "findings": [
            {
                "subquestion": "Q",
                "claim": "Accuracy is high.",
                "evidence_excerpt": "Accuracy is high in benchmarks.",
                "source_url": "https://example.com/a",
                "claim_type": "fact",
                "confidence": 0.9,
            }
        ],
        "source_summaries": {},
    }
    deps = _make_deps([payload])
    node = make_evidence_extraction_node(deps)
    state1: dict[str, Any] = {
        "normalized_question": "Topic",
        "subquestions": ["Q"],
        "model_name": "qwen3.5:9b",
        "sources": [_src("https://example.com/a", "Accuracy is high in benchmarks.")],
        "findings": [],
        "evidence_items": [],
        "contradictions": ["Existing conflict preserved."],
        "events": [],
        "stage_history": [],
    }
    res1 = await node(state1)  # type: ignore[arg-type]
    merged = {**state1, **res1}
    # Simulate JSON checkpoint serialization & restoration
    restored = json.loads(json.dumps(merged))

    res2 = await node(restored)  # type: ignore[arg-type]
    assert deps.ollama.chat.call_count == 1  # skipped via restored hash
    assert res2["events"][-1]["payload"]["extraction_skipped"] is True
    assert restored["contradictions"] == ["Existing conflict preserved."]
    assert len(restored["findings"]) == 1


@pytest.mark.asyncio
async def test_duplicate_source_entries_in_same_batch_are_deduped() -> None:
    p = {
        "findings": [],
        "source_summaries": {},
    }
    deps = _make_deps([p])
    node = make_evidence_extraction_node(deps)
    dup_a = _src("https://example.com/dup", "Identical text.", source_id="src-dup")
    dup_b = _src("https://example.com/dup", "Identical text.", source_id="src-dup")
    res = await node(
        {  # type: ignore[arg-type]
            "normalized_question": "Topic",
            "subquestions": [],
            "model_name": "qwen3.5:9b",
            "sources": [dup_a, dup_b],
            "findings": [],
            "evidence_items": [],
            "events": [],
            "stage_history": [],
        }
    )
    assert deps.ollama.chat.call_count == 1
    assert res["skipped_extraction_sources_count"] == 1


@pytest.mark.asyncio
async def test_whitespace_only_sources_ignored_and_snippet_fallback_distinct_by_url() -> None:
    p = {"findings": [], "source_summaries": {}}
    deps = _make_deps([p, p])
    node = make_evidence_extraction_node(deps)
    res = await node(
        {  # type: ignore[arg-type]
            "normalized_question": "Topic",
            "subquestions": [],
            "model_name": "qwen3.5:9b",
            "sources": [
                _src("https://example.com/blank", "   ", snippet="   "),
                _src("https://example.com/s1", "", snippet="Shared generic snippet."),
                _src("https://example.com/s2", "", snippet="Shared generic snippet."),
            ],
            "findings": [],
            "evidence_items": [],
            "events": [],
            "stage_history": [],
        }
    )
    # Blank source ignored; s1 and s2 have distinct URLs -> BOTH extracted!
    assert deps.ollama.chat.call_count == 2
    assert len(res["extracted_source_hashes"]) == 2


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
    assert "extracted_source_hashes" not in res
