"""Centralized application exception hierarchy."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Base application exception mapped to HTTP responses."""

    status_code: int = 500
    error_code: str = "internal_error"

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        error_code: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code
        if error_code is not None:
            self.error_code = error_code
        self.details = details or {}


class NotFoundError(AppError):
    status_code = 404
    error_code = "not_found"


class ValidationAppError(AppError):
    status_code = 422
    error_code = "validation_error"


class ConflictError(AppError):
    status_code = 409
    error_code = "conflict"


class SecurityViolationError(AppError):
    status_code = 403
    error_code = "security_violation"


class ExternalServiceError(AppError):
    status_code = 502
    error_code = "external_service_error"

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        error_code: str | None = None,
        details: dict[str, Any] | None = None,
        service: str = "",
        http_status: int | None = None,
        retryable: bool = False,
        timeout_type: str | None = None,
    ) -> None:
        super().__init__(
            message,
            status_code=status_code,
            error_code=error_code,
            details=details,
        )
        self.service = service
        self.http_status = http_status
        self.retryable = retryable
        self.timeout_type = timeout_type


class OllamaTransportError(ExternalServiceError):
    """Typed base error for local Ollama transport/protocol failures."""

    error_code = "ollama_transport_error"

    def __init__(
        self,
        message: str,
        *,
        error_code: str | None = None,
        http_status: int | None = None,
        retryable: bool = False,
        timeout_type: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            message,
            error_code=error_code or self.error_code,
            details=details,
            service="ollama",
            http_status=http_status,
            retryable=retryable,
            timeout_type=timeout_type,
        )


class OllamaConnectionError(OllamaTransportError):
    error_code = "connection_error"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, error_code="connection_error", retryable=True, details=details)


class OllamaTimeoutError(OllamaTransportError):
    error_code = "read_timeout"

    def __init__(
        self,
        message: str,
        *,
        timeout_type: str = "read",
        details: dict[str, Any] | None = None,
    ) -> None:
        norm_type = timeout_type if timeout_type in {"connect", "read", "write", "pool"} else "read"
        super().__init__(
            message,
            error_code=f"{norm_type}_timeout",
            retryable=True,
            timeout_type=norm_type,
            details=details,
        )


class OllamaHTTPError(OllamaTransportError):
    error_code = "http_server_error"

    def __init__(
        self,
        message: str,
        *,
        http_status: int | None = None,
        error_code: str | None = None,
        retryable: bool | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        is_server = http_status is not None and http_status >= 500
        resolved_code = error_code or ("http_server_error" if is_server else "http_client_error")
        resolved_retryable = (
            retryable
            if retryable is not None
            else (http_status == 429 or is_server)
        )
        super().__init__(
            message,
            error_code=resolved_code,
            http_status=http_status,
            retryable=resolved_retryable,
            details=details,
        )


class OllamaInvalidResponseError(OllamaTransportError):
    error_code = "invalid_json"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, error_code="invalid_json", retryable=False, details=details)


class OllamaEmptyResponseError(OllamaTransportError):
    error_code = "empty_response"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, error_code="empty_response", retryable=False, details=details)


class OllamaProtocolError(OllamaTransportError):
    error_code = "protocol_error"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, error_code="protocol_error", retryable=False, details=details)


class OllamaUnexpectedError(OllamaTransportError):
    error_code = "unexpected_provider_error"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            message,
            error_code="unexpected_provider_error",
            retryable=False,
            details=details,
        )


class ServiceUnavailableError(AppError):
    status_code = 503
    error_code = "service_unavailable"
