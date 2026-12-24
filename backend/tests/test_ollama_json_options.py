"""Unit tests verifying OllamaClient.chat() bounded JSON options."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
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
