"""Security controls tests: SSRF, redirects, path traversal, filename sanitization, redaction."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from app.core.exceptions import SecurityViolationError
from app.core.security import (
    is_ip_disallowed,
    redact_mapping,
    resolve_safe_path,
    safe_fetch_url,
    sanitize_filename,
    validate_external_url,
    validate_local_ollama_url,
)


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "10.0.0.5",
        "172.16.1.1",
        "192.168.1.10",
        "169.254.169.254",
        "0.0.0.0",
        "::1",
        "::ffff:127.0.0.1",
        "fc00::1",
        "fe80::1",
    ],
)
def test_disallowed_ips_are_rejected(ip: str) -> None:
    assert is_ip_disallowed(ip) is True


def test_public_ip_is_allowed() -> None:
    assert is_ip_disallowed("93.184.216.34") is False


@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///C:/Windows/win.ini",
        "ftp://example.com/resource",
        "gopher://127.0.0.1:6379/",
        "http://127.0.0.1:8000/api/v1/health",
        "http://localhost:11434/api/tags",
        "http://169.254.169.254/latest/meta-data/",
        "http://192.168.1.1/admin",
        "https://user:pass@example.com/secret",
        "http://internal.local/status",
    ],
)
def test_validate_external_url_blocks_ssrf(bad_url: str) -> None:
    with pytest.raises(SecurityViolationError):
        validate_external_url(bad_url, resolve_dns=False)


def test_validate_external_url_allows_public_https() -> None:
    url, ips = validate_external_url("https://93.184.216.34/doc", resolve_dns=False)
    assert url == "https://93.184.216.34/doc"
    assert ips == ["93.184.216.34"]


@pytest.mark.asyncio
async def test_safe_fetch_blocks_redirect_to_loopback() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "93.184.216.34":
            return httpx.Response(302, headers={"location": "http://127.0.0.1:8000/secret"})
        return httpx.Response(200, text="should never reach")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as client:
        with pytest.raises(SecurityViolationError):
            await safe_fetch_url(
                "https://93.184.216.34/start",
                client=client,
                resolve_dns=False,
            )


def test_validate_local_ollama_url_requires_loopback() -> None:
    assert validate_local_ollama_url("http://127.0.0.1:11434/") == "http://127.0.0.1:11434"
    assert validate_local_ollama_url("http://localhost:11434") == "http://localhost:11434"
    with pytest.raises(SecurityViolationError):
        validate_local_ollama_url("http://example.com:11434")


def test_resolve_safe_path_blocks_traversal(tmp_path: Path) -> None:
    ok = resolve_safe_path(tmp_path, "report-1.md")
    assert ok.parent == tmp_path.resolve()
    with pytest.raises(SecurityViolationError):
        resolve_safe_path(tmp_path, "../../etc/passwd")
    with pytest.raises(SecurityViolationError):
        resolve_safe_path(tmp_path, "nested/../../escape.txt")


def test_sanitize_filename_removes_unsafe_chars() -> None:
    assert ".." not in sanitize_filename("../../evil?.md")
    assert "/" not in sanitize_filename("a/b\\c:d*e")
    assert sanitize_filename("CON") == "file-CON"


def test_redact_mapping_masks_secrets() -> None:
    masked = redact_mapping(
        {
            "tavily_api_key": "tvly-secret-123",
            "postgres_password": "super-secret-password",
            "search_provider": "tavily",
        }
    )
    assert masked["tavily_api_key"] == "***configured***"
    assert masked["postgres_password"] == "***configured***"
    assert masked["search_provider"] == "tavily"
