"""Deterministic tests for LangGraph workflow routing, retry caps, citations, and honesty."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from app.agents.graph import ResearchGraphDeps, build_research_graph
from app.integrations.ollama.client import OllamaGenerationResult
from app.integrations.search.providers import SearchResultItem, UnconfiguredSearchProvider


class MockOllama:
    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self._responses = responses
        self._idx = 0

    async def chat(self, model: str, messages: list[dict[str, str]], **_kwargs: Any) -> OllamaGenerationResult:
        payload = self._responses[min(self._idx, len(self._responses) - 1)]
        self._idx += 1
        return OllamaGenerationResult(model=model, content=json.dumps(payload), latency_ms=10)


class MockSearch:
    name = "mock"
    requires_api_key = False

    def __init__(self, hits: list[SearchResultItem]) -> None:
        self.hits = hits
        self.calls: list[str] = []

    def is_configured(self) -> bool:
        return True

    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        self.calls.append(query)
        return self.hits[:max_results]


@pytest.mark.asyncio
async def test_graph_iterates_on_gap_and_filters_fabricated_urls() -> None:
    mock_ollama = MockOllama(
        [
            # question_analysis
            {
                "title": "Vector Index Comparison",
                "normalized_question": "How do HNSW and IVF compare?",
                "objective": "Compare recall and latency.",
                "key_concepts": ["HNSW", "IVF"],
                "subquestions": ["What is HNSW recall?", "What is IVF memory use?"],
            },
            # research_planning
            {
                "methodology": "Compare benchmark docs.",
                "planned_queries": ["HNSW vs IVF benchmark"],
                "quality_criteria": ["Primary docs"],
            },
            # evidence_extraction (pass 1) — includes one FABRICATED url that MUST be dropped!
            {
                "findings": [
                    {
                        "subquestion": "What is HNSW recall?",
                        "claim": "HNSW achieves high recall with low query latency.",
                        "evidence_excerpt": "HNSW provides high recall approximate nearest neighbor search.",
                        "source_url": "https://example.org/hnsw",
                        "claim_type": "fact",
                        "confidence": 0.85,
                    },
                    {
                        "subquestion": "Fake",
                        "claim": "Fabricated claim must be dropped.",
                        "evidence_excerpt": "N/A",
                        "source_url": "https://fabricated-never-collected.example/fake",
                        "claim_type": "fact",
                        "confidence": 0.99,
                    },
                ],
                "source_summaries": {"https://example.org/hnsw": "Explains HNSW indexing."},
            },
            # evidence_evaluation (pass 1) -> triggers additional_research!
            {
                "contradictions": [],
                "gaps": ["Missing IVF memory benchmarks"],
                "limitations": [],
                "follow_up_queries": ["IVF memory footprint benchmarks"],
                "confidence_level": "medium",
                "confidence_score": 0.55,
                "needs_more_research": True,
            },
            # evidence_extraction (pass 2)
            {
                "findings": [],
                "source_summaries": {},
            },
            # evidence_evaluation (pass 2) -> loop capped by max_iterations=2
            {
                "contradictions": [],
                "gaps": ["Still minor gap"],
                "limitations": ["Limited benchmark sources"],
                "follow_up_queries": ["another query that must not run"],
                "confidence_level": "medium",
                "confidence_score": 0.65,
                "needs_more_research": True,
            },
            # synthesis
            {
                "executive_summary": "HNSW provides high recall at low latency.",
                "synthesis_notes": "Evidence grounded in collected documentation.",
                "key_takeaways": ["HNSW excels on recall/latency trade-off."],
            },
        ]
    )
    mock_search = MockSearch(
        [
            SearchResultItem(
                title="HNSW Guide",
                url="https://example.org/hnsw",
                snippet="HNSW provides high recall approximate nearest neighbor search.",
                provider="mock",
            )
        ]
    )
    deps = ResearchGraphDeps(
        ollama=mock_ollama,  # type: ignore[arg-type]
        search_provider=mock_search,  # type: ignore[arg-type]
        resolve_dns_for_fetch=False,
    )
    from app.agents.tools.web_extractor import SourceMetadata

    with patch(
        "app.agents.graph.fetch_and_extract_source_metadata",
        new=AsyncMock(
            return_value=SourceMetadata(
                extracted_text="HNSW provides high recall approximate nearest neighbor search.",
                final_url="https://example.org/hnsw",
                canonical_url="https://example.org/hnsw",
                http_status=200,
                content_type="text/html",
            )
        ),
    ):
        graph = build_research_graph(deps)
        result = await graph.ainvoke(
            {
                "task_id": "t-1",
                "thread_id": "th-1",
                "model_name": "qwen2.5:7b-instruct",
                "search_provider_name": "mock",
                "research_depth": "standard",
                "max_iterations": 2,
                "max_subquestions": 3,
                "max_searches": 5,
                "max_sources": 5,
                "raw_question": "How do HNSW and IVF compare?",
            }
        )

    assert result["status"] == "completed"
    assert result["iteration"] == 2
    assert "additional_research" in result["stage_history"]
    # Fabricated citation URL MUST be excluded
    assert all(f["source_url"] == "https://example.org/hnsw" for f in result["findings"])
    assert len(result["findings"]) == 1
    assert "Vector Index Comparison" in result["report_markdown"]


@pytest.mark.asyncio
async def test_graph_handles_unconfigured_search_honestly() -> None:
    mock_ollama = MockOllama(
        [
            {
                "title": "Test Unconfigured",
                "normalized_question": "What happened yesterday?",
                "objective": "Check recent events.",
                "key_concepts": ["events"],
                "subquestions": ["What happened?"],
            },
            {
                "methodology": "Web check.",
                "planned_queries": ["recent events"],
                "quality_criteria": [],
            },
        ]
    )
    deps = ResearchGraphDeps(
        ollama=mock_ollama,  # type: ignore[arg-type]
        search_provider=UnconfiguredSearchProvider("Tavily key missing"),
        resolve_dns_for_fetch=False,
    )
    graph = build_research_graph(deps)
    result = await graph.ainvoke(
        {
            "task_id": "t-2",
            "thread_id": "th-2",
            "model_name": "qwen2.5:7b-instruct",
            "search_provider_name": "tavily",
            "research_depth": "quick",
            "max_iterations": 1,
            "max_subquestions": 2,
            "max_searches": 2,
            "max_sources": 4,
            "raw_question": "What happened yesterday?",
        }
    )
    assert result["status"] == "completed"
    assert result["confidence_level"] == "insufficient"
    assert "No verified external evidence" in result["executive_summary"]
    assert len(result["findings"]) == 0
    assert any("Tavily key missing" in e for e in result["search_errors"])
