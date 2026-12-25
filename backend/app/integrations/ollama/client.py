"""Async client wrapper for local Ollama API with typed transport/protocol contracts."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from app.core.exceptions import (
    ExternalServiceError,
    OllamaConnectionError,
    OllamaEmptyResponseError,
    OllamaHTTPError,
    OllamaInvalidResponseError,
    OllamaProtocolError,
    OllamaTimeoutError,
    OllamaTransportError,
    OllamaUnexpectedError,
)
from app.core.security import validate_local_ollama_url

RuntimeReadinessState = Literal[
    "service_unavailable",
    "service_available",
    "model_not_installed",
    "model_available",
    "inference_ready",
    "inference_failed",
    "invalid_runtime_response",
    "unknown",
]
RunningModelsStatus = Literal["available", "unavailable", "degraded", "invalid_response"]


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


@dataclass(slots=True)
class OllamaHealthResult:
    """Structured result from `/api/version` transport health check."""

    reachable: bool
    latency_ms: int | None
    status: str
    error_code: str | None = None
    message: str = ""
    version: str | None = None
    http_status: int | None = None
    retryable: bool = False


@dataclass(slots=True)
class OllamaRunningModelsResult:
    """Structured result distinguishing zero running models from observation/partial failure."""

    status: RunningModelsStatus
    models: list[dict[str, Any]] = field(default_factory=list)
    error_code: str | None = None
    message: str = ""
    malformed_entries_count: int = 0
    http_status: int | None = None
    retryable: bool = False


@dataclass(slots=True)
class OllamaInstalledModelsResult:
    """Structured result distinguishing empty installed models from partial/failed discovery."""

    status: RunningModelsStatus
    models: list[OllamaModelInfo] = field(default_factory=list)
    error_code: str | None = None
    message: str = ""
    malformed_entries_count: int = 0
    inventory_complete: bool = False
    trustworthy_for_persistence: bool = False
    http_status: int | None = None
    retryable: bool = False


@dataclass(slots=True)
class OllamaRuntimeReadiness:
    """Independent assessment of service health, model installation, and optional inference."""

    state: RuntimeReadinessState
    service_available: bool
    model_installed: bool | None = None
    model_metadata_valid: bool | None = None
    inference_checked: bool = False
    inference_succeeded: bool | None = None
    error_code: str | None = None
    message: str = ""
    running_models_status: RunningModelsStatus | None = None
    running_models_count: int | None = None
    malformed_entries_count: int = 0


def _classify_httpx_exception(
    exc: httpx.HTTPError,
    *,
    operation: str,
    timeout: float,
    model: str = "",
) -> OllamaTransportError:
    """Map HTTPX exceptions into typed Ollama errors without exposing sensitive details."""
    suffix = f" for model '{model}'" if model else ""
    if isinstance(exc, httpx.ConnectTimeout):
        return OllamaTimeoutError(
            f"Ollama {operation} connect timed out after {timeout}s{suffix}.",
            timeout_type="connect",
            details={"operation": operation},
        )
    if isinstance(exc, httpx.ReadTimeout):
        return OllamaTimeoutError(
            f"Ollama {operation} read timed out after {timeout}s{suffix}.",
            timeout_type="read",
            details={"operation": operation},
        )
    if isinstance(exc, httpx.WriteTimeout):
        return OllamaTimeoutError(
            f"Ollama {operation} write timed out after {timeout}s{suffix}.",
            timeout_type="write",
            details={"operation": operation},
        )
    if isinstance(exc, httpx.PoolTimeout):
        return OllamaTimeoutError(
            f"Ollama {operation} pool timed out after {timeout}s{suffix}.",
            timeout_type="pool",
            details={"operation": operation},
        )
    if isinstance(exc, httpx.TimeoutException):
        return OllamaTimeoutError(
            f"Ollama {operation} request timed out after {timeout}s{suffix}.",
            timeout_type="read",
            details={"operation": operation},
        )
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code if exc.response is not None else None
        return OllamaHTTPError(
            f"Ollama {operation} failed with HTTP {status}{suffix}.",
            http_status=status,
            details={"operation": operation},
        )
    if isinstance(exc, (httpx.ConnectError, httpx.NetworkError)):
        return OllamaConnectionError(
            f"Ollama server unreachable during {operation}{suffix}.",
            details={"operation": operation},
        )
    if isinstance(
        exc,
        (
            httpx.RemoteProtocolError,
            httpx.DecodingError,
            httpx.TooManyRedirects,
            httpx.UnsupportedProtocol,
            httpx.InvalidURL,
        ),
    ):
        return OllamaProtocolError(
            f"Ollama protocol/decoding error during {operation}{suffix}.",
            details={"operation": operation},
        )
    return OllamaUnexpectedError(
        f"Unexpected Ollama transport failure during {operation}{suffix}.",
        details={"operation": operation},
    )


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

    async def check_health_detailed(self) -> OllamaHealthResult:
        """Verify Ollama server reachability with typed, sanitized failure semantics."""
        start = time.perf_counter()
        timeout = 5.0
        client, owns = self._client(timeout=timeout)
        try:
            resp = await client.get(f"{self.base_url}/api/version")
            latency = int((time.perf_counter() - start) * 1000)
            if resp.status_code >= 400:
                code = "http_server_error" if resp.status_code >= 500 else "http_client_error"
                return OllamaHealthResult(
                    reachable=False,
                    latency_ms=latency,
                    status=code,
                    error_code=code,
                    message=f"Ollama health check failed with HTTP {resp.status_code}.",
                    http_status=resp.status_code,
                    retryable=(resp.status_code == 429 or resp.status_code >= 500),
                )
            try:
                data = resp.json()
            except (json.JSONDecodeError, ValueError):
                return OllamaHealthResult(
                    reachable=False,
                    latency_ms=latency,
                    status="invalid_response",
                    error_code="invalid_json",
                    message="Ollama health endpoint returned invalid JSON.",
                )
            if not isinstance(data, dict):
                return OllamaHealthResult(
                    reachable=False,
                    latency_ms=latency,
                    status="invalid_response",
                    error_code="invalid_json",
                    message="Ollama health endpoint returned a non-object JSON payload.",
                )
            version = str(data.get("version") or "unknown")
            return OllamaHealthResult(
                reachable=True,
                latency_ms=latency,
                status="reachable",
                error_code=None,
                message=f"Ollama v{version} reachable",
                version=version,
            )
        except httpx.HTTPError as exc:
            latency = int((time.perf_counter() - start) * 1000)
            typed = _classify_httpx_exception(exc, operation="check_health", timeout=timeout)
            return OllamaHealthResult(
                reachable=False,
                latency_ms=latency,
                status=typed.error_code,
                error_code=typed.error_code,
                message=typed.message,
                http_status=typed.http_status,
                retryable=typed.retryable,
            )
        except Exception:
            latency = int((time.perf_counter() - start) * 1000)
            return OllamaHealthResult(
                reachable=False,
                latency_ms=latency,
                status="unexpected_provider_error",
                error_code="unexpected_provider_error",
                message="Unexpected error while checking Ollama health.",
            )
        finally:
            if owns:
                await client.aclose()

    async def check_health(self) -> tuple[bool, int | None, str | None]:
        """Backward-compatible wrapper returning `(reachable, latency_ms, safe_message)`."""
        res = await self.check_health_detailed()
        return res.reachable, res.latency_ms, res.message

    async def observe_installed_models(self) -> OllamaInstalledModelsResult:
        """Query `/api/tags` and distinguish empty lists, partial malformed entries, and failures."""
        timeout = 10.0
        client, owns = self._client(timeout=timeout)
        try:
            resp = await client.get(f"{self.base_url}/api/tags")
            if resp.status_code >= 400:
                code = "http_server_error" if resp.status_code >= 500 else "http_client_error"
                return OllamaInstalledModelsResult(
                    status="degraded",
                    models=[],
                    error_code=code,
                    message=f"Failed to list Ollama models (HTTP {resp.status_code}).",
                    http_status=resp.status_code,
                    retryable=(resp.status_code == 429 or resp.status_code >= 500),
                )
            try:
                payload = resp.json()
            except (json.JSONDecodeError, ValueError):
                return OllamaInstalledModelsResult(
                    status="invalid_response",
                    models=[],
                    error_code="invalid_json",
                    message="Ollama `/api/tags` returned invalid JSON.",
                )
            if not isinstance(payload, dict) or not isinstance(payload.get("models"), list):
                return OllamaInstalledModelsResult(
                    status="invalid_response",
                    models=[],
                    error_code="invalid_json",
                    message="Ollama `/api/tags` response is missing a valid `models` list.",
                )
            models: list[OllamaModelInfo] = []
            malformed = 0
            for entry in payload["models"]:
                if not isinstance(entry, dict):
                    malformed += 1
                    continue
                name = str(entry.get("name") or "").strip()
                if not name:
                    malformed += 1
                    continue
                raw_details = entry.get("details")
                details: dict[str, Any] = raw_details if isinstance(raw_details, dict) else {}
                raw_size = entry.get("size")
                size_bytes: int | None = None
                if isinstance(raw_size, (int, float)) and not isinstance(raw_size, bool):
                    size_bytes = int(raw_size)
                models.append(
                    OllamaModelInfo(
                        name=name,
                        family=str(details.get("family") or ""),
                        parameter_size=str(details.get("parameter_size") or ""),
                        quantization=str(details.get("quantization_level") or ""),
                        size_bytes=size_bytes,
                        details=details,
                    )
                )
            if malformed > 0:
                if not models:
                    return OllamaInstalledModelsResult(
                        status="invalid_response",
                        models=[],
                        error_code="invalid_schema",
                        message=f"Ollama `/api/tags` contained only malformed entries ({malformed}).",
                        malformed_entries_count=malformed,
                    )
                return OllamaInstalledModelsResult(
                    status="degraded",
                    models=models,
                    error_code="partial_malformed_response",
                    message=f"Discovered {len(models)} model(s) with {malformed} malformed entry(ies) skipped.",
                    malformed_entries_count=malformed,
                )
            return OllamaInstalledModelsResult(
                status="available",
                models=models,
                error_code=None,
                message=f"{len(models)} installed model(s) discovered.",
                malformed_entries_count=0,
                inventory_complete=True,
                trustworthy_for_persistence=True,
            )
        except httpx.HTTPError as exc:
            typed = _classify_httpx_exception(exc, operation="list_models", timeout=timeout)
            return OllamaInstalledModelsResult(
                status="unavailable" if isinstance(typed, (OllamaConnectionError, OllamaTimeoutError)) else "degraded",
                models=[],
                error_code=typed.error_code,
                message=typed.message,
                http_status=typed.http_status,
                retryable=typed.retryable,
            )
        finally:
            if owns:
                await client.aclose()

    async def list_models(self) -> list[OllamaModelInfo]:
        """Discover locally pulled models via `/api/tags`.

        Raises typed `OllamaTransportError` subclasses on transport/HTTP/schema errors
        so a genuine empty model list is never confused with a failed request.
        """
        timeout = 10.0
        client, owns = self._client(timeout=timeout)
        try:
            resp = await client.get(f"{self.base_url}/api/tags")
            if resp.status_code >= 400:
                raise OllamaHTTPError(
                    f"Failed to list Ollama models (HTTP {resp.status_code}).",
                    http_status=resp.status_code,
                    details={"operation": "list_models"},
                )
            try:
                payload = resp.json()
            except (json.JSONDecodeError, ValueError) as exc:
                raise OllamaInvalidResponseError(
                    "Ollama `/api/tags` returned invalid JSON.",
                    details={"operation": "list_models"},
                ) from exc
            if not isinstance(payload, dict) or not isinstance(payload.get("models"), list):
                raise OllamaInvalidResponseError(
                    "Ollama `/api/tags` response is missing a valid `models` list.",
                    details={"operation": "list_models"},
                )
            models: list[OllamaModelInfo] = []
            for entry in payload["models"]:
                if not isinstance(entry, dict):
                    continue
                name = str(entry.get("name") or "").strip()
                if not name:
                    continue
                raw_details = entry.get("details")
                details: dict[str, Any] = raw_details if isinstance(raw_details, dict) else {}
                raw_size = entry.get("size")
                size_bytes: int | None = None
                if isinstance(raw_size, (int, float)) and not isinstance(raw_size, bool):
                    size_bytes = int(raw_size)
                models.append(
                    OllamaModelInfo(
                        name=name,
                        family=str(details.get("family") or ""),
                        parameter_size=str(details.get("parameter_size") or ""),
                        quantization=str(details.get("quantization_level") or ""),
                        size_bytes=size_bytes,
                        details=details,
                    )
                )
            return models
        except OllamaTransportError:
            raise
        except httpx.HTTPError as exc:
            raise _classify_httpx_exception(exc, operation="list_models", timeout=timeout) from exc
        finally:
            if owns:
                await client.aclose()

    async def observe_running_models(self) -> OllamaRunningModelsResult:
        """Query `/api/ps` and distinguish zero running models from observation failure."""
        timeout = 5.0
        client, owns = self._client(timeout=timeout)
        try:
            resp = await client.get(f"{self.base_url}/api/ps")
            if resp.status_code >= 400:
                code = "http_server_error" if resp.status_code >= 500 else "http_client_error"
                return OllamaRunningModelsResult(
                    status="degraded",
                    models=[],
                    error_code=code,
                    message=f"Ollama `/api/ps` failed with HTTP {resp.status_code}.",
                    http_status=resp.status_code,
                    retryable=(resp.status_code == 429 or resp.status_code >= 500),
                )
            try:
                data = resp.json()
            except (json.JSONDecodeError, ValueError):
                return OllamaRunningModelsResult(
                    status="invalid_response",
                    models=[],
                    error_code="invalid_json",
                    message="Ollama `/api/ps` returned invalid JSON.",
                )
            if not isinstance(data, dict) or not isinstance(data.get("models"), list):
                return OllamaRunningModelsResult(
                    status="invalid_response",
                    models=[],
                    error_code="invalid_json",
                    message="Ollama `/api/ps` response is missing a valid `models` list.",
                )
            normalized: list[dict[str, Any]] = []
            malformed = 0
            for entry in data["models"]:
                if not isinstance(entry, dict):
                    malformed += 1
                    continue
                name = str(entry.get("name") or entry.get("model") or "").strip()
                if not name:
                    malformed += 1
                    continue
                raw_details = entry.get("details")
                details: dict[str, Any] = raw_details if isinstance(raw_details, dict) else {}
                raw_size = entry.get("size")
                raw_vram = entry.get("size_vram")
                raw_ctx = entry.get("context_length")
                normalized.append(
                    {
                        "name": name,
                        "model": str(entry.get("model") or name),
                        "size_bytes": int(raw_size) if isinstance(raw_size, (int, float)) and not isinstance(raw_size, bool) else None,
                        "size_vram_bytes": int(raw_vram) if isinstance(raw_vram, (int, float)) and not isinstance(raw_vram, bool) else None,
                        "context_length": int(raw_ctx) if isinstance(raw_ctx, (int, float)) and not isinstance(raw_ctx, bool) else None,
                        "expires_at": entry.get("expires_at"),
                        "parameter_size": details.get("parameter_size") or None,
                        "quantization": details.get("quantization_level") or None,
                    }
                )
            if malformed > 0:
                if not normalized:
                    return OllamaRunningModelsResult(
                        status="invalid_response",
                        models=[],
                        error_code="invalid_schema",
                        message=f"Ollama `/api/ps` contained only malformed entries ({malformed}).",
                        malformed_entries_count=malformed,
                    )
                return OllamaRunningModelsResult(
                    status="degraded",
                    models=normalized,
                    error_code="partial_malformed_response",
                    message=f"Observed {len(normalized)} running model(s) with {malformed} malformed entry(ies) skipped.",
                    malformed_entries_count=malformed,
                )
            return OllamaRunningModelsResult(
                status="available",
                models=normalized,
                error_code=None,
                message=f"{len(normalized)} running model(s) observed.",
                malformed_entries_count=0,
            )
        except httpx.HTTPError as exc:
            typed = _classify_httpx_exception(exc, operation="list_running_models", timeout=timeout)
            return OllamaRunningModelsResult(
                status="unavailable" if isinstance(typed, (OllamaConnectionError, OllamaTimeoutError)) else "degraded",
                models=[],
                error_code=typed.error_code,
                message=typed.message,
                http_status=typed.http_status,
                retryable=typed.retryable,
            )
        except Exception:
            return OllamaRunningModelsResult(
                status="degraded",
                models=[],
                error_code="unexpected_provider_error",
                message="Unexpected error while observing running Ollama models.",
            )
        finally:
            if owns:
                await client.aclose()

    async def list_running_models(self, *, strict: bool = True) -> list[dict[str, Any]]:
        """Return running model entries; raises typed `OllamaTransportError` on any non-available status when `strict=True`."""
        res = await self.observe_running_models()
        if strict and res.status != "available":
            if res.status == "unavailable":
                if res.error_code and res.error_code.endswith("_timeout"):
                    t_type = res.error_code.replace("_timeout", "")
                    raise OllamaTimeoutError(res.message, timeout_type=t_type)
                raise OllamaConnectionError(res.message)
            if res.status == "invalid_response":
                raise OllamaInvalidResponseError(res.message)
            if res.error_code in {"http_server_error", "http_client_error"}:
                raise OllamaHTTPError(
                    res.message,
                    http_status=res.http_status,
                    error_code=res.error_code,
                    retryable=res.retryable,
                )
            if res.error_code == "partial_malformed_response":
                raise OllamaInvalidResponseError(res.message)
            if res.error_code == "protocol_error":
                raise OllamaProtocolError(res.message)
            raise OllamaUnexpectedError(res.message)
        return res.models

    async def assess_runtime_readiness(
        self,
        model_name: str,
        *,
        probe_inference: bool = False,
        probe_timeout_seconds: int = 15,
    ) -> OllamaRuntimeReadiness:
        """Separately evaluate service availability, model installation, metadata validity, and optional inference.

        Never pulls, loads, unloads, or deletes models. Does NOT run inference unless
        `probe_inference=True` is explicitly requested.
        """
        health = await self.check_health_detailed()
        if not health.reachable:
            state: RuntimeReadinessState = (
                "invalid_runtime_response"
                if health.error_code == "invalid_json"
                else "service_unavailable"
            )
            return OllamaRuntimeReadiness(
                state=state,
                service_available=False,
                error_code=health.error_code,
                message=health.message,
            )

        running = await self.observe_running_models()
        running_count = len(running.models) if running.status in {"available", "degraded"} else None
        target = model_name.strip()
        if not target:
            return OllamaRuntimeReadiness(
                state="service_available",
                service_available=True,
                model_installed=None,
                model_metadata_valid=None,
                message="Ollama service is reachable; no target model specified.",
                running_models_status=running.status,
                running_models_count=running_count,
                malformed_entries_count=running.malformed_entries_count,
            )

        installed_obs = await self.observe_installed_models()
        total_malformed = running.malformed_entries_count + installed_obs.malformed_entries_count
        if installed_obs.status == "invalid_response":
            return OllamaRuntimeReadiness(
                state="invalid_runtime_response",
                service_available=True,
                model_installed=None,
                model_metadata_valid=False,
                error_code=installed_obs.error_code,
                message=installed_obs.message,
                running_models_status=running.status,
                running_models_count=running_count,
                malformed_entries_count=total_malformed,
            )
        if installed_obs.status == "unavailable" or (installed_obs.status == "degraded" and not installed_obs.models):
            return OllamaRuntimeReadiness(
                state="unknown",
                service_available=True,
                model_installed=None,
                model_metadata_valid=None,
                error_code=installed_obs.error_code,
                message=installed_obs.message,
                running_models_status=running.status,
                running_models_count=running_count,
                malformed_entries_count=total_malformed,
            )

        names = {m.name for m in installed_obs.models}
        metadata_valid = installed_obs.malformed_entries_count == 0
        if target not in names:
            # Fail-closed: absence from a partial/degraded inventory NEVER proves model is not installed.
            if not installed_obs.inventory_complete:
                return OllamaRuntimeReadiness(
                    state="unknown",
                    service_available=True,
                    model_installed=None,
                    model_metadata_valid=False,
                    error_code=installed_obs.error_code or "partial_malformed_response",
                    message=f"Cannot confirm whether model '{target}' is installed because discovery was incomplete.",
                    running_models_status=running.status,
                    running_models_count=running_count,
                    malformed_entries_count=total_malformed,
                )
            return OllamaRuntimeReadiness(
                state="model_not_installed",
                service_available=True,
                model_installed=False,
                model_metadata_valid=metadata_valid,
                error_code="model_not_installed",
                message=f"Model '{target}' is not installed in Ollama.",
                running_models_status=running.status,
                running_models_count=running_count,
                malformed_entries_count=total_malformed,
            )

        if not probe_inference:
            return OllamaRuntimeReadiness(
                state="model_available",
                service_available=True,
                model_installed=True,
                model_metadata_valid=metadata_valid,
                inference_checked=False,
                error_code=installed_obs.error_code,
                message=(
                    f"Model '{target}' is installed in Ollama with {installed_obs.malformed_entries_count} malformed metadata entry(ies) skipped (inference not probed)."
                    if not metadata_valid
                    else f"Model '{target}' is installed in Ollama (inference not probed)."
                ),
                running_models_status=running.status,
                running_models_count=running_count,
                malformed_entries_count=total_malformed,
            )

        try:
            await self.chat(
                target,
                [{"role": "user", "content": "ping"}],
                temperature=0.0,
                timeout_seconds=probe_timeout_seconds,
            )
            return OllamaRuntimeReadiness(
                state="inference_ready",
                service_available=True,
                model_installed=True,
                model_metadata_valid=metadata_valid,
                inference_checked=True,
                inference_succeeded=True,
                message=f"Model '{target}' completed an explicit inference probe.",
                running_models_status=running.status,
                running_models_count=running_count,
                malformed_entries_count=total_malformed,
            )
        except OllamaTransportError as exc:
            return OllamaRuntimeReadiness(
                state="inference_failed",
                service_available=True,
                model_installed=True,
                model_metadata_valid=metadata_valid,
                inference_checked=True,
                inference_succeeded=False,
                error_code=exc.error_code,
                message=exc.message,
                running_models_status=running.status,
                running_models_count=running_count,
                malformed_entries_count=total_malformed,
            )

    async def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.2,
        json_mode: bool = False,
        think: bool | None = None,
        num_predict: int | None = None,
        timeout_seconds: int | float | None = None,
    ) -> OllamaGenerationResult:
        """Send a non-streaming chat completion request to Ollama."""
        if not model:
            raise OllamaHTTPError(
                "No Ollama model specified.",
                http_status=None,
                error_code="http_client_error",
                retryable=False,
                details={"operation": "chat"},
            )

        options: dict[str, Any] = {
            "temperature": temperature,
            "num_ctx": self.num_ctx,
        }
        if num_predict is not None:
            options["num_predict"] = num_predict
        elif json_mode:
            # Bound structured JSON generation so verbose models (e.g. qwen3.5:9b)
            # do not stall a per-source loop with 2,500+ token responses.
            options["num_predict"] = 1536

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": options,
        }
        if json_mode:
            payload["format"] = "json"
            # Disable hidden reasoning tokens by default in structured JSON mode so
            # thinking models (e.g. qwen3.5) do not stall or return empty/corrupt JSON.
            payload["think"] = False if think is None else think
        elif think is not None:
            payload["think"] = think

        effective_timeout = float(timeout_seconds or self.timeout_seconds)
        start = time.perf_counter()
        client, owns = self._client(timeout=effective_timeout)
        try:
            resp = await client.post(f"{self.base_url}/api/chat", json=payload)
            if resp.status_code == 404:
                raise OllamaHTTPError(
                    f"Model '{model}' is not available in Ollama. Pull it before running.",
                    http_status=404,
                    error_code="http_client_error",
                    retryable=False,
                    details={"operation": "chat"},
                )
            if resp.status_code >= 400:
                raise OllamaHTTPError(
                    f"Ollama chat request failed with HTTP {resp.status_code} for model '{model}'.",
                    http_status=resp.status_code,
                    details={"operation": "chat"},
                )
            try:
                data = resp.json()
            except (json.JSONDecodeError, ValueError) as exc:
                raise OllamaInvalidResponseError(
                    f"Ollama returned invalid JSON for model '{model}'.",
                    details={"operation": "chat"},
                ) from exc
            if not isinstance(data, dict):
                raise OllamaInvalidResponseError(
                    f"Ollama returned a non-object JSON payload for model '{model}'.",
                    details={"operation": "chat"},
                )
            message = data.get("message") or {}
            if not isinstance(message, dict):
                raise OllamaInvalidResponseError(
                    f"Ollama returned a malformed message payload for model '{model}'.",
                    details={"operation": "chat"},
                )
            content = str(message.get("content", "")).strip()
            if not content:
                raise OllamaEmptyResponseError(
                    f"Ollama returned an empty response for model '{model}'.",
                    details={"operation": "chat"},
                )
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
        except (OllamaTransportError, ExternalServiceError):
            raise
        except httpx.HTTPError as exc:
            raise _classify_httpx_exception(
                exc,
                operation="chat",
                timeout=effective_timeout,
                model=model,
            ) from exc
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
