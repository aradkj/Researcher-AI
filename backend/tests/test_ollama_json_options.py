"""Unit tests verifying OllamaClient.chat() bounded JSON options and truncation safety."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
from app.agents.nodes.common import call_llm_json, extract_json_object
from app.core.exceptions import OllamaEmptyResponseError
from app.integrations.ollama.client import OllamaClient


@pytest.mark.asyncio
async def test_ollama_chat_json_mode_sets_think_false_and_num_predict() -> None:
    captured: dict[str, Any] = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "model": "qwen3.5:9b",
                "message": {"content": '{"ok": true}'},
                "eval_count": 6,
            },
        )

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = OllamaClient(
            base_url="http://127.0.0.1:11434",
            timeout_seconds=30,
            num_ctx=4096,
            http_client=http_client,
        )
        res = await client.chat(
            "qwen3.5:9b",
            [{"role": "user", "content": "test"}],
            json_mode=True,
        )
    assert res.content == '{"ok": true}'
    assert captured["format"] == "json"
    assert captured["think"] is False
    assert captured["options"]["num_predict"] == 1536


@pytest.mark.asyncio
async def test_ollama_chat_allows_explicit_num_predict_and_think_override() -> None:
    captured: dict[str, Any] = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "model": "qwen3.5:9b",
                "message": {"content": '{"ok": true}'},
                "eval_count": 6,
            },
        )

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = OllamaClient(
            base_url="http://127.0.0.1:11434",
            timeout_seconds=30,
            num_ctx=4096,
            http_client=http_client,
        )
        await client.chat(
            "qwen3.5:9b",
            [{"role": "user", "content": "test"}],
            json_mode=True,
            think=True,
            num_predict=512,
        )
    assert captured["think"] is True
    assert captured["options"]["num_predict"] == 512


@pytest.mark.asyncio
async def test_ollama_chat_non_json_mode_leaves_options_unchanged() -> None:
    captured: dict[str, Any] = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={"model": "qwen3.5:9b", "message": {"content": "hello"}, "eval_count": 2},
        )

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = OllamaClient(
            base_url="http://127.0.0.1:11434",
            timeout_seconds=30,
            num_ctx=4096,
            http_client=http_client,
        )
        res = await client.chat("qwen3.5:9b", [{"role": "user", "content": "hi"}], json_mode=False)
    assert res.content == "hello"
    assert "format" not in captured
    assert "think" not in captured
    assert "num_predict" not in captured["options"]


def test_extract_json_object_accepts_large_valid_payload() -> None:
    payload = {
        "findings": [
            {"claim": f"Fact number {i} about algorithm accuracy.", "source_url": "https://example.com"}
            for i in range(40)
        ]
    }
    parsed = extract_json_object(json.dumps(payload))
    assert len(parsed["findings"]) == 40


def test_extract_json_object_rejects_truncated_json() -> None:
    truncated = '{"findings": [{"claim": "Face recognition accuracy improves under good light'
    with pytest.raises(ValueError):
        extract_json_object(truncated)


@pytest.mark.asyncio
async def test_ollama_chat_empty_response_raises_typed_error() -> None:
    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"model": "qwen3.5:9b", "message": {"content": "   "}})

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = OllamaClient(
            base_url="http://127.0.0.1:11434",
            timeout_seconds=30,
            num_ctx=4096,
            http_client=http_client,
        )
        with pytest.raises(OllamaEmptyResponseError):
            await client.chat("qwen3.5:9b", [{"role": "user", "content": "test"}], json_mode=True)


@pytest.mark.asyncio
async def test_call_llm_json_bounded_single_retry_on_malformed_json() -> None:
    calls = 0

    def _handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={"model": "qwen3.5:9b", "message": {"content": '{"findings": [truncated'}},
        )

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = OllamaClient(
            base_url="http://127.0.0.1:11434",
            timeout_seconds=30,
            num_ctx=4096,
            http_client=http_client,
        )
        deps = MagicMock()
        deps.ollama = client
        deps.temperature = 0.2
        deps.system_prompt = "Return JSON."
        with pytest.raises(ValueError):
            await call_llm_json(deps, "qwen3.5:9b", "extract findings")

    # Must retry at most ONCE (no unbounded regeneration loop)
    assert calls == 2
