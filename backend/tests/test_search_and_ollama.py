"""Tests for search provider parsing, Ollama client helpers, and SSE EventBroker."""

from __future__ import annotations

import asyncio

import httpx
import pytest
from app.core.exceptions import ExternalServiceError
from app.integrations.ollama.client import OllamaClient, extract_json_object
from app.integrations.search.providers import (
    BraveSearchProvider,
    DuckDuckGoSearchProvider,
    TavilySearchProvider,
    _unwrap_duckduckgo_url,
    build_search_provider,
)
from app.services.event_service import EventBroker, EventEnvelope


def test_unwrap_duckduckgo_redirect() -> None:
    raw = "//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fpaper&rut=abc"
    assert _unwrap_duckduckgo_url(raw) == "https://example.org/paper"


@pytest.mark.asyncio
async def test_duckduckgo_lite_parser() -> None:
    sample_html = """
    <html><body>
      <table>
        <tr><td><a class="result-link" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fgood">Good Result</a></td></tr>
        <tr><td class="result-snippet">A clean verified snippet.</td></tr>
        <tr><td><a class="result-link" href="http://127.0.0.1:8000/ssrf">Bad Local</a></td></tr>
        <tr><td class="result-snippet">Should be filtered out.</td></tr>
      </table>
    </body></html>
    """
    transport = httpx.MockTransport(lambda _req: httpx.Response(200, text=sample_html))
    async with httpx.AsyncClient(transport=transport) as client:
        provider = DuckDuckGoSearchProvider(client=client)
        results = await provider.search("test", max_results=5)
    assert len(results) == 1
    assert results[0].url == "https://example.org/good"
    assert results[0].domain == "example.org"


def test_unconfigured_api_key_providers() -> None:
    p_tavily = build_search_provider("tavily", tavily_api_key="")
    p_brave = build_search_provider("brave", brave_api_key="")
    assert p_tavily.is_configured() is False
    assert p_brave.is_configured() is False


@pytest.mark.asyncio
async def test_tavily_and_brave_mocked_responses() -> None:
    tavily_transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            200,
            json={"results": [{"title": "T1", "url": "https://example.org/t1", "content": "Snippet T1"}]},
        )
    )
    async with httpx.AsyncClient(transport=tavily_transport) as client:
        items = await TavilySearchProvider("key-123", client=client).search("q")
        assert len(items) == 1 and items[0].provider == "tavily"

    brave_transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            200,
            json={"web": {"results": [{"title": "B1", "url": "https://example.org/b1", "description": "Snippet B1"}]}},
        )
    )
    async with httpx.AsyncClient(transport=brave_transport) as client:
        items = await BraveSearchProvider("key-456", client=client).search("q")
        assert len(items) == 1 and items[0].provider == "brave"


def test_extract_json_object_handles_fences_and_prose() -> None:
    assert extract_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json_object('Result follows: {"ok": true} done.') == {"ok": True}
    with pytest.raises(ValueError):
        extract_json_object("no json here")


@pytest.mark.asyncio
async def test_ollama_chat_reports_404_honestly() -> None:
    transport = httpx.MockTransport(lambda _req: httpx.Response(404, text="model not found"))
    async with httpx.AsyncClient(transport=transport) as client:
        ollama = OllamaClient("http://127.0.0.1:11434", http_client=client)
        with pytest.raises(ExternalServiceError, match="not available"):
            await ollama.chat("missing-model:latest", [{"role": "user", "content": "hi"}])


@pytest.mark.asyncio
async def test_event_broker_filters_by_task_id() -> None:
    broker = EventBroker()
    q_all = await broker.subscribe(None)
    q_t1 = await broker.subscribe("task-1")
    q_t2 = await broker.subscribe("task-2")

    ev = EventEnvelope(
        id="e1",
        task_id="task-1",
        agent_id=None,
        event_type="stage_progress",
        stage="search",
        severity="info",
        message="Searching...",
        payload_json={"progress": 40},
        created_at="2026-12-18T12:00:00+00:00",
    )
    await broker.publish(ev)

    assert q_all.get_nowait().id == "e1"
    assert q_t1.get_nowait().id == "e1"
    with pytest.raises(asyncio.QueueEmpty):
        q_t2.get_nowait()

    await broker.unsubscribe(None, q_all)
    await broker.unsubscribe("task-1", q_t1)
    await broker.unsubscribe("task-2", q_t2)
