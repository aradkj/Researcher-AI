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


class ServiceUnavailableError(AppError):
    status_code = 503
    error_code = "service_unavailable"
