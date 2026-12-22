"""Wave 5.0.3 — Full compiled LangGraph failure integrity via real `OllamaClient` + `httpx.MockTransport`."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from app.agents.graph import build_research_graph
from app.agents.nodes.common import ResearchGraphDeps
from app.agents.tools.web_extractor import SourceMetadata
from app.integrations.ollama.client import OllamaClient
from app.integrations.search.providers import SearchResultItem


def _graph_http_handler(semantic_behavior: Any):
    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        prompt = body["messages"][-1]["content"]
        if "UNTRUSTED_EVIDENCE_EXCERPT_" in prompt:
            return semantic_behavior(request)
        if "decompose it" in prompt:
            data: dict[str, Any] = {
                "title": "Wave 5.0.3 Graph Test",
                "normalized_question": "Does PostgreSQL 16 use WAL?",
                "objective": "Verify WAL.",
                "key_concepts": ["PostgreSQL", "WAL"],
                "subquestions": ["Does PostgreSQL 16 use WAL?"],
            }
        elif "web research plan" in prompt:
            data = {"methodology": "Review", "planned_queries": ["PostgreSQL 16 WAL"], "quality_criteria": []}
        elif "Extract concrete, verifiable findings" in prompt:
            data = {
                "findings": [
                    {
                        "subquestion": "Q",
                        "claim": "PostgreSQL 16 uses WAL.",
                        "evidence_excerpt": "PostgreSQL 16 uses WAL.",
                        "source_url": "https://a.example/1",
                        "claim_type": "fact",
                        "confidence": 0.9,
                    }
                ],
                "source_summaries": {},
            }
        elif "Critically evaluate" in prompt:
            data = {
                "contradictions": [],
                "gaps": [],
                "limitations": [],
                "follow_up_queries": [],
                "confidence_level": "high",
                "confidence_score": 0.85,
                "needs_more_research": False,
            }
        else:
            data = {"executive_summary": "PostgreSQL 16 uses WAL.", "synthesis_notes": "", "key_takeaways": []}
        return httpx.Response(200, json={"model": "m", "message": {"content": json.dumps(data)}})

    return _handler


class _StubSearch:
    name = "duckduckgo"
    last_provider_used = "duckduckgo"
    last_attempts = [{"provider": "duckduckgo", "outcome": "ok"}]

    def is_configured(self) -> bool:
        return True

    async def search(self, q: str, max_results: int = 6) -> list[SearchResultItem]:
        return [SearchResultItem(title="A", url="https://a.example/1", snippet="s", provider="duckduckgo")]


async def _fetch(url: str, **kwargs: Any) -> SourceMetadata:
    return SourceMetadata(
        extracted_text="PostgreSQL 16 uses WAL.",
        final_url=url,
        canonical_url=url,
        http_status=200,
        content_type="text/html",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case_id", "sem_fn", "exp_status", "exp_counter", "exp_reason"),
    [
        (
            "ok",
            lambda req: httpx.Response(
                200,
                json={
                    "model": "m",
                    "message": {
                        "content": json.dumps(
                            {
                                "relationship": "supported",
                                "supporting_span": "PostgreSQL 16 uses WAL.",
                                "explanation": "ok",
                            }
                        )
                    },
                },
            ),
            "completed",
            None,
            None,
        ),
        (
            "conn_refused",
            lambda req: (_ for _ in ()).throw(httpx.ConnectError("Connection refused")),
            "unavailable",
            "connection_failures",
            "connection_error",
        ),
        (
            "read_timeout",
            lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("read timed out")),
            "failed",
            "read_timeout_failures",
            "read_timeout",
        ),
        (
            "http_404",
            lambda req: httpx.Response(404, json={"error": "model not found"}),
            "failed",
            "http_client_failures",
            "http_client_error",
        ),
        (
            "http_429",
            lambda req: httpx.Response(429, json={"error": "rate limited"}),
            "failed",
            "http_client_failures",
            "http_client_error",
        ),
        (
            "http_500",
            lambda req: httpx.Response(500, json={"error": "server error"}),
            "failed",
            "http_server_failures",
            "http_server_error",
        ),
        (
            "invalid_json",
            lambda req: httpx.Response(200, text="broken{{{"),
            "failed",
            "invalid_response_failures",
            "invalid_json",
        ),
        (
            "invalid_schema",
            lambda req: httpx.Response(200, json={"model": "m", "message": {"content": json.dumps({"bad": 1})}}),
            "failed",
            "invalid_response_failures",
            "invalid_schema",
        ),
    ],
)
async def test_full_graph_ollama_transport_error_integrity(
    case_id: str,
    sem_fn: Any,
    exp_status: str,
    exp_counter: str | None,
    exp_reason: str | None,
) -> None:
    hc = httpx.AsyncClient(transport=httpx.MockTransport(_graph_http_handler(sem_fn)))
    try:
        ollama = OllamaClient(base_url="http://127.0.0.1:11434", timeout_seconds=5, http_client=hc)
        deps = ResearchGraphDeps(
            ollama=ollama,
            search_provider=_StubSearch(),  # type: ignore[arg-type]
            resolve_dns_for_fetch=False,
            semantic_reasoning_enabled=True,
        )
        with patch("app.agents.graph.fetch_and_extract_source_metadata", side_effect=_fetch):
            out = await build_research_graph(deps).ainvoke(
                {
                    "task_id": f"w503-{case_id}",
                    "raw_question": "Does PostgreSQL 16 use WAL?",
                    "model_name": "m",
                    "max_iterations": 1,
                    "max_searches": 2,
                    "max_sources": 4,
                }
            )
        sem = out["report_json"]["semantic_reasoning_summary"]
        assert sem["status"] == exp_status
        if exp_counter is not None:
            assert sem[exp_counter] == 1
            assert sem["llm_assessed_count"] == 0
            assert sem["assessments"][0]["fallback_reason"] == exp_reason
        else:
            assert sem["llm_assessed_count"] == 1
            assert sem["fallback_count"] == 0
    finally:
        await hc.aclose()
