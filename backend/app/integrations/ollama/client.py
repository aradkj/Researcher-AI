"""Async client wrapper for local Ollama API."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.exceptions import ExternalServiceError
from app.core.security import validate_local_ollama_url


@dataclass(slots=True)
class OllamaModelInfo:
    """Discovered local model metadata from Ollama `/api/tags`."""

    name: str
    family: str = ""
    parameter_size: str = ""
    quantization: str = ""
    size_bytes: int | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class OllamaGenerationResult:
    """Structured result from an Ollama chat completion."""

    model: str
    content: str
    latency_ms: int
    prompt_eval_count: int | None = None
    eval_count: int | None = None
    raw_metadata: dict[str, Any] = field(default_factory=dict)


class OllamaClient:
    """Dedicated HTTP client for loopback-only Ollama runtime."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: int = 120,
        num_ctx: int = 16384,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = validate_local_ollama_url(base_url)
        self.timeout_seconds = timeout_seconds
        self.num_ctx = num_ctx
        self._external_client = http_client

    def _client(self, timeout: float | None = None) -> tuple[httpx.AsyncClient, bool]:
        if self._external_client is not None:
            return self._external_client, False
        return (
            httpx.AsyncClient(timeout=httpx.Timeout(timeout or self.timeout_seconds, connect=5.0)),
            True,
        )

    async def check_health(self) -> tuple[bool, int | None, str | None]:
        """Verify Ollama server reachability."""
        start = time.perf_counter()
        client, owns = self._client(timeout=5.0)
        try:
            resp = await client.get(f"{self.base_url}/api/version")
            latency = int((time.perf_counter() - start) * 1000)
            resp.raise_for_status()
            data = resp.json()
            version = data.get("version", "unknown")
            return True, latency, f"Ollama v{version} reachable"
        except Exception as exc:
            latency = int((time.perf_counter() - start) * 1000)
            return False, latency, f"Ollama unreachable: {exc}"
        finally:
            if owns:
                await client.aclose()

    async def list_models(self) -> list[OllamaModelInfo]:
        """Discover locally pulled models via `/api/tags`."""
        client, owns = self._client(timeout=10.0)
        try:
            resp = await client.get(f"{self.base_url}/api/tags")
            resp.raise_for_status()
            payload = resp.json()
            models: list[OllamaModelInfo] = []
            for entry in payload.get("models", []):
                details = entry.get("details") or {}
                models.append(
                    OllamaModelInfo(
                        name=str(entry.get("name", "")),
                        family=str(details.get("family", "")),
                        parameter_size=str(details.get("parameter_size", "")),
                        quantization=str(details.get("quantization_level", "")),
                        size_bytes=int(entry["size"]) if entry.get("size") is not None else None,
                        details=details,
                    )
                )
            return [m for m in models if m.name]
        except httpx.HTTPError as exc:
            raise ExternalServiceError(f"Failed to list Ollama models: {exc}") from exc
        finally:
            if owns:
                await client.aclose()

    async def list_running_models(self) -> list[dict[str, Any]]:
        """Query `/api/ps` to observe currently loaded models and real VRAM/RAM usage.

        Preserves None when a metric is unavailable rather than inventing zero values.
        """
        client, owns = self._client(timeout=5.0)
        try:
            resp = await client.get(f"{self.base_url}/api/ps")
            resp.raise_for_status()
            data = resp.json()
            models = data.get("models", [])
            if not isinstance(models, list):
                return []
            normalized: list[dict[str, Any]] = []
            for entry in models:
                if not isinstance(entry, dict):
                    continue
                raw_details = entry.get("details")
                details: dict[str, Any] = raw_details if isinstance(raw_details, dict) else {}
                normalized.append(
                    {
                        "name": str(entry.get("name") or entry.get("model") or ""),
                        "model": str(entry.get("model") or entry.get("name") or ""),
                        "size_bytes": int(entry["size"]) if entry.get("size") is not None else None,
                        "size_vram_bytes": (
                            int(entry["size_vram"]) if entry.get("size_vram") is not None else None
                        ),
                        "context_length": (
                            int(entry["context_length"])
                            if entry.get("context_length") is not None
                            else None
                        ),
                        "expires_at": entry.get("expires_at"),
                        "parameter_size": details.get("parameter_size") or None,
                        "quantization": details.get("quantization_level") or None,
                    }
                )
            return [m for m in normalized if m["name"]]
        except Exception:
            return []
        finally:
            if owns:
                await client.aclose()

    async def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        json_mode: bool = False,
        timeout_seconds: int | None = None,
    ) -> OllamaGenerationResult:
        """Send a non-streaming chat completion request to Ollama."""
        if not model:
            raise ExternalServiceError("No Ollama model specified.")

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_ctx": self.num_ctx,
            },
        }
        if json_mode:
            payload["format"] = "json"

        start = time.perf_counter()
        client, owns = self._client(timeout=float(timeout_seconds or self.timeout_seconds))
        try:
            resp = await client.post(f"{self.base_url}/api/chat", json=payload)
            if resp.status_code == 404:
                raise ExternalServiceError(
                    f"Model '{model}' is not available in Ollama. Pull it before running."
                )
            resp.raise_for_status()
            data = resp.json()
            message = data.get("message") or {}
            content = str(message.get("content", "")).strip()
            if not content:
                raise ExternalServiceError(f"Ollama returned an empty response for model '{model}'.")
            latency = int((time.perf_counter() - start) * 1000)
            return OllamaGenerationResult(
                model=str(data.get("model", model)),
                content=content,
                latency_ms=latency,
                prompt_eval_count=data.get("prompt_eval_count"),
                eval_count=data.get("eval_count"),
                raw_metadata={
                    "total_duration": data.get("total_duration"),
                    "eval_duration": data.get("eval_duration"),
                    "done_reason": data.get("done_reason"),
                },
            )
        except ExternalServiceError:
            raise
        except httpx.TimeoutException as exc:
            raise ExternalServiceError(
                f"Ollama request timed out after {timeout_seconds or self.timeout_seconds}s for model '{model}'."
            ) from exc
        except httpx.HTTPError as exc:
            raise ExternalServiceError(f"Ollama chat request failed: {exc}") from exc
        finally:
            if owns:
                await client.aclose()


def extract_json_object(text: str) -> dict[str, Any]:
    """Robustly parse a JSON object from an LLM response (handling optional markdown fences)."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if match:
        parsed = json.loads(match.group(0))
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("Model response did not contain a valid JSON object.")
