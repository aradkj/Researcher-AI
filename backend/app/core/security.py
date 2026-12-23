"""Security controls: SSRF protection, DNS pinning, URL canonicalization, safe paths, redaction."""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import httpcore
import httpx
from httpcore._backends.anyio import AnyIOBackend
from publicsuffixlist import PublicSuffixList

from app.core.exceptions import SecurityViolationError

# Offline bundled Mozilla Public Suffix List snapshot (zero runtime network calls).
# Update by bumping the pinned `publicsuffixlist==1.1.2.YYYYMMDD` version in requirements.txt.
_PSL = PublicSuffixList(accept_unknown=True, only_icann=False)

ALLOWED_EXTERNAL_SCHEMES = frozenset({"http", "https"})
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
MAX_REDIRECTS = 3
MAX_URL_LENGTH = 2048

TRACKING_PARAM_EXACT = frozenset(
    {"fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "igshid", "ref_src", "_ga"}
)
TRACKING_PARAM_PREFIXES = ("utm_",)

HostResolver = Callable[[str, int], list[str]]


@dataclass(slots=True)
class SafeFetchResult:
    """Actual HTTP fetch result with redirect provenance."""

    final_url: str
    status_code: int
    content_type: str
    body: bytes
    redirect_chain: list[str] = field(default_factory=list)


def is_ip_disallowed(ip_text: str) -> bool:
    """Return True if an IP address is loopback, private, link-local, multicast, or reserved."""
    try:
        addr = ipaddress.ip_address(ip_text)
    except ValueError:
        return True

    # Unwrap IPv4-mapped IPv6 addresses (e.g., ::ffff:127.0.0.1)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped

    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or getattr(addr, "is_site_local", False)
    )


def resolve_host_ips(hostname: str, port: int) -> list[str]:
    """Resolve hostname via DNS into unique IP strings."""
    try:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SecurityViolationError(
            f"Unable to resolve hostname '{hostname}'.",
            details={"reason": str(exc)},
        ) from exc

    ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and isinstance(sockaddr[0], str) and sockaddr[0] not in ips:
            ips.append(sockaddr[0])
    if not ips:
        raise SecurityViolationError(f"Hostname '{hostname}' resolved to no IP addresses.")
    return ips


def _is_tracking_param(key: str) -> bool:
    lowered = key.lower()
    return lowered in TRACKING_PARAM_EXACT or lowered.startswith(TRACKING_PARAM_PREFIXES)


def _format_netloc(hostname: str, port: int | None, scheme: str) -> str:
    """Format normalized host[:port] preserving IPv6 brackets and dropping default ports."""
    normalized_host = hostname.lower().rstrip(".")
    # Encode IDN domains safely without corrupting ASCII/IP literals
    try:
        ipaddress.ip_address(normalized_host)
        formatted_host = f"[{normalized_host}]" if ":" in normalized_host else normalized_host
    except ValueError:
        formatted_host = normalized_host.encode("idna").decode("ascii")

    default_port = 443 if scheme == "https" else 80
    if port is not None and port != default_port:
        return f"{formatted_host}:{port}"
    return formatted_host


def canonicalize_url(url: str) -> str:
    """Normalize an HTTP/HTTPS URL for deduplication and identity comparison.

    Does NOT replace SSRF validation; rejects unsafe schemes, credentials, and malformed URLs.
    Preserves original query parameter ordering for meaningful parameters.
    """
    if not url or not isinstance(url, str):
        raise SecurityViolationError("URL must be a non-empty string.")
    raw = url.strip()
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw):
        raise SecurityViolationError("URL must not contain control characters.")
    if len(raw) > MAX_URL_LENGTH:
        raise SecurityViolationError(f"URL exceeds maximum allowed length ({MAX_URL_LENGTH}).")

    parsed = urlparse(raw)
    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_EXTERNAL_SCHEMES:
        raise SecurityViolationError(
            f"Disallowed URL scheme '{parsed.scheme}'. Only HTTP and HTTPS are allowed."
        )
    if parsed.username or parsed.password:
        raise SecurityViolationError("URLs with embedded credentials are prohibited.")
    if not parsed.hostname:
        raise SecurityViolationError("URL is missing a valid hostname.")

    try:
        port = parsed.port
    except ValueError as exc:
        raise SecurityViolationError(f"Invalid port in URL '{raw}'.") from exc

    netloc = _format_netloc(parsed.hostname, port, scheme)
    path = parsed.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/") or "/"

    kept_params = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not _is_tracking_param(k)
    ]
    query = urlencode(kept_params, doseq=True)
    return urlunparse((scheme, netloc, path, "", query, ""))


def validate_external_url(
    url: str,
    *,
    resolve_dns: bool = True,
    resolver: HostResolver | None = None,
) -> tuple[str, list[str]]:
    """Validate an externally supplied URL against SSRF rules.

    Returns the normalized URL and resolved public IP addresses (empty if resolve_dns=False).
    """
    if not url or not isinstance(url, str):
        raise SecurityViolationError("URL must be a non-empty string.")
    if len(url) > MAX_URL_LENGTH:
        raise SecurityViolationError(f"URL exceeds maximum allowed length ({MAX_URL_LENGTH}).")

    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in ALLOWED_EXTERNAL_SCHEMES:
        raise SecurityViolationError(
            f"Disallowed URL scheme '{parsed.scheme}'. Only HTTP and HTTPS are allowed."
        )
    if parsed.username or parsed.password:
        raise SecurityViolationError("URLs with embedded credentials are prohibited.")
    if not parsed.hostname:
        raise SecurityViolationError("URL is missing a valid hostname.")

    hostname = parsed.hostname.lower().rstrip(".")
    if hostname in LOOPBACK_HOSTS or hostname.endswith(".local") or hostname.endswith(".internal"):
        raise SecurityViolationError(f"Access to internal host '{hostname}' is prohibited.")

    # Direct IP literal check
    try:
        ipaddress.ip_address(hostname)
        if is_ip_disallowed(hostname):
            raise SecurityViolationError(f"Access to non-public IP '{hostname}' is prohibited.")
        return parsed.geturl(), [hostname]
    except ValueError:
        pass

    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    if not resolve_dns:
        return parsed.geturl(), []

    resolve_fn = resolver or resolve_host_ips
    resolved_ips = resolve_fn(hostname, port)
    if not resolved_ips:
        raise SecurityViolationError(f"Hostname '{hostname}' resolved to no IP addresses.")
    for ip in resolved_ips:
        if is_ip_disallowed(ip):
            raise SecurityViolationError(
                f"Host '{hostname}' resolved to disallowed IP '{ip}'."
            )
    return parsed.geturl(), resolved_ips


def validate_local_ollama_url(url: str) -> str:
    """Ensure the Ollama endpoint uses http/https and binds to localhost/loopback only."""
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in ALLOWED_EXTERNAL_SCHEMES:
        raise SecurityViolationError("Ollama URL must use http or https.")
    if parsed.username or parsed.password:
        raise SecurityViolationError("Ollama URL must not include embedded credentials.")
    hostname = (parsed.hostname or "").lower()
    if hostname not in LOOPBACK_HOSTS:
        raise SecurityViolationError(
            "Ollama endpoint must point to a loopback address (127.0.0.1, localhost, or ::1)."
        )
    return parsed.geturl().rstrip("/")


class PinnedPublicIPBackend(httpcore.AsyncNetworkBackend):
    """HTTPX/httpcore network backend that pins TCP connections to validated public IPs.

    Eliminates DNS TOCTOU / DNS rebinding between URL validation and socket connection
    while keeping the original hostname intact for HTTP `Host` header, TLS SNI, and
    certificate hostname verification (handled by `httpcore` in `start_tls`).
    """

    def __init__(
        self,
        *,
        inner: httpcore.AsyncNetworkBackend | None = None,
        resolver: HostResolver | None = None,
        pinned_hosts: Mapping[str, str] | None = None,
    ) -> None:
        self._inner = inner or AnyIOBackend()
        self._resolver = resolver or resolve_host_ips
        self._pinned_hosts: dict[str, str] = {
            k.lower().rstrip("."): v for k, v in (pinned_hosts or {}).items()
        }
        self.last_connected_peer: str | None = None

    def _select_validated_ip(self, host: str, port: int) -> str:
        normalized = host.lower().rstrip(".")
        if normalized in LOOPBACK_HOSTS or normalized.endswith(".local") or normalized.endswith(".internal"):
            raise SecurityViolationError(f"Access to internal host '{normalized}' is prohibited.")

        try:
            ipaddress.ip_address(normalized)
            if is_ip_disallowed(normalized):
                raise SecurityViolationError(f"Access to non-public IP '{normalized}' is prohibited.")
            return normalized
        except ValueError:
            pass

        if normalized in self._pinned_hosts:
            pinned = self._pinned_hosts[normalized]
            if is_ip_disallowed(pinned):
                raise SecurityViolationError(
                    f"Pinned IP '{pinned}' for host '{normalized}' is disallowed."
                )
            return pinned

        resolved_ips = self._resolver(normalized, port)
        if not resolved_ips:
            raise SecurityViolationError(f"Hostname '{normalized}' resolved to no IP addresses.")
        for ip in resolved_ips:
            if is_ip_disallowed(ip):
                raise SecurityViolationError(
                    f"Host '{normalized}' resolved to disallowed IP '{ip}'."
                )
        return resolved_ips[0]

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        pinned_ip = self._select_validated_ip(host, port)
        self.last_connected_peer = pinned_ip
        return await self._inner.connect_tcp(
            pinned_ip,
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        raise SecurityViolationError("Unix domain socket connections are prohibited.")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


def _create_pinned_async_client(
    *,
    timeout_seconds: int,
    user_agent: str,
    pinned_hosts: Mapping[str, str],
    resolver: HostResolver | None = None,
) -> httpx.AsyncClient:
    """Create a fresh single-use HTTPX client pinned to validated public IPs with strict TLS."""
    ssl_context = httpx.create_ssl_context(verify=True)
    transport = httpx.AsyncHTTPTransport(verify=ssl_context, retries=0)
    backend = PinnedPublicIPBackend(resolver=resolver, pinned_hosts=pinned_hosts)
    # Replace pool with dedicated non-keepalive pinned pool so connections are never reused across hops
    transport._pool = httpcore.AsyncConnectionPool(
        ssl_context=ssl_context,
        max_connections=1,
        max_keepalive_connections=0,
        http1=True,
        http2=False,
        retries=0,
        network_backend=backend,
    )
    return httpx.AsyncClient(
        transport=transport,
        timeout=httpx.Timeout(timeout_seconds),
        follow_redirects=False,
        trust_env=False,
        headers={"User-Agent": user_agent, "Accept": "text/html,application/xhtml+xml,text/plain"},
    )


async def safe_fetch_url_with_status(
    url: str,
    *,
    timeout_seconds: int = 12,
    max_bytes: int = 1_048_576,
    user_agent: str = "ResearcherAgent/1.0 (+local-research-tool)",
    client: httpx.AsyncClient | None = None,
    resolve_dns: bool = True,
    resolver: HostResolver | None = None,
) -> SafeFetchResult:
    """Fetch an external URL with SSRF validation, DNS IP pinning, TLS verify, and redirect tracking."""
    current_url, resolved_ips = validate_external_url(
        url, resolve_dns=resolve_dns, resolver=resolver
    )
    visited: set[str] = set()
    redirect_chain: list[str] = []

    for _ in range(MAX_REDIRECTS + 1):
        if current_url in visited:
            raise SecurityViolationError(f"Redirect loop detected at '{current_url}'.")
        visited.add(current_url)

        parsed = urlparse(current_url)
        host_key = (parsed.hostname or "").lower().rstrip(".")
        pinned_map = {host_key: resolved_ips[0]} if (resolve_dns and resolved_ips and host_key) else {}

        owns_client = client is None
        http = client or _create_pinned_async_client(
            timeout_seconds=timeout_seconds,
            user_agent=user_agent,
            pinned_hosts=pinned_map,
            resolver=resolver,
        )
        try:
            async with http.stream("GET", current_url) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        raise SecurityViolationError("Redirect response missing Location header.")
                    redirect_chain.append(current_url)
                    next_url = urljoin(current_url, location)
                    current_url, resolved_ips = validate_external_url(
                        next_url, resolve_dns=resolve_dns, resolver=resolver
                    )
                    continue

                response.raise_for_status()
                content_type = response.headers.get("content-type", "text/plain").split(";")[0].strip()

                chunks: list[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        chunks.append(chunk[: max_bytes - (total - len(chunk))])
                        break
                    chunks.append(chunk)
                return SafeFetchResult(
                    final_url=current_url,
                    status_code=int(response.status_code),
                    content_type=content_type,
                    body=b"".join(chunks),
                    redirect_chain=redirect_chain,
                )
        finally:
            if owns_client:
                await http.aclose()

    raise SecurityViolationError(f"Exceeded maximum allowed redirects ({MAX_REDIRECTS}).")


async def safe_fetch_url(
    url: str,
    *,
    timeout_seconds: int = 12,
    max_bytes: int = 1_048_576,
    user_agent: str = "ResearcherAgent/1.0 (+local-research-tool)",
    client: httpx.AsyncClient | None = None,
    resolve_dns: bool = True,
    resolver: HostResolver | None = None,
) -> tuple[str, str, bytes]:
    """Backward-compatible wrapper returning `(final_url, content_type, body_bytes)`."""
    result = await safe_fetch_url_with_status(
        url,
        timeout_seconds=timeout_seconds,
        max_bytes=max_bytes,
        user_agent=user_agent,
        client=client,
        resolve_dns=resolve_dns,
        resolver=resolver,
    )
    return result.final_url, result.content_type, result.body


def sanitize_filename(name: str, *, default: str = "report", max_length: int = 120) -> str:
    """Produce a safe filesystem filename component with no path separators."""
    cleaned = SAFE_FILENAME_RE.sub("-", name.strip()).strip(".-_")
    if not cleaned:
        cleaned = default
    if cleaned.upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
        cleaned = f"file-{cleaned}"
    return cleaned[:max_length]


def resolve_safe_path(base_dir: Path, relative_name: str) -> Path:
    """Resolve a path strictly inside `base_dir`, preventing path traversal."""
    if "\x00" in relative_name or ".." in Path(relative_name).parts:
        raise SecurityViolationError("Path traversal attempt detected.")
    base_resolved = base_dir.resolve()
    target = (base_resolved / relative_name).resolve()
    if not target.is_relative_to(base_resolved):
        raise SecurityViolationError("Resolved path escapes the allowed directory.")
    return target


def redact_secret(value: str | None) -> str:
    """Return a masked representation of a secret without exposing its value."""
    if not value:
        return ""
    return "***configured***"


def redact_mapping(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return a shallow copy of a mapping with secret-like keys redacted."""
    redacted: dict[str, Any] = {}
    for key, val in data.items():
        lowered = key.lower()
        if any(marker in lowered for marker in ("api_key", "secret", "password", "token")):
            redacted[key] = redact_secret(str(val)) if val else ""
        else:
            redacted[key] = val
    return redacted


def extract_domain(url: str) -> str:
    """Extract normalized lowercase hostname from a URL (NOT registrable domain)."""
    if not url or not isinstance(url, str):
        return ""
    parsed = urlparse(url.strip())
    return (parsed.hostname or "").lower().rstrip(".")


def extract_registrable_domain(url_or_host: str) -> str:
    """Resolve the PSL-aware eTLD+1 registrable domain (offline snapshot, zero network calls).

    Note: A registrable domain is a domain-level independence proxy and does NOT prove
    that two distinct domains are operated by independent organizations/publishers.

    - Supports multi-level public suffixes (e.g., `co.uk`, `com.au`) and private suffixes
      (e.g., `github.io`).
    - Normalizes casing, trailing dots, ports, `www.`, and IDN/punycode.
    - Returns normalized IP literal for valid IPv4/IPv6 addresses.
    - Returns `""` for malformed URLs, unsupported schemes, or public-suffix-only hosts.
    """
    if not url_or_host or not isinstance(url_or_host, str):
        return ""
    raw = url_or_host.strip()
    if not raw or any(ch.isspace() for ch in raw):
        return ""

    # Handle bare IPv4/IPv6 literals (with or without brackets) before URI parsing
    try:
        return str(ipaddress.ip_address(raw.strip("[]")))
    except ValueError:
        pass

    host = ""
    if "://" in raw:
        parsed = urlparse(raw)
        if parsed.scheme.lower() not in ALLOWED_EXTERNAL_SCHEMES:
            return ""
        try:
            _ = parsed.port
        except ValueError:
            return ""
        host = (parsed.hostname or "").strip()
    else:
        # Reject non-HTTP URI schemes like `javascript:alert(1)` or `mailto:a@b.com`
        if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", raw) and not re.match(
            r"^[^:/?#]+:\d+(?:[/?#].*)?$", raw
        ):
            return ""
        parsed = urlparse(f"http://{raw}")
        try:
            _ = parsed.port
        except ValueError:
            return ""
        host = (parsed.hostname or "").strip()

    host = host.lower().rstrip(".")
    if not host:
        return ""

    try:
        addr = ipaddress.ip_address(host)
        return str(addr)
    except ValueError:
        pass

    # Normalize IDN / punycode consistently via IDNA so Unicode and ACE forms match identically
    try:
        ascii_host = host.encode("idna").decode("ascii").lower().rstrip(".")
    except UnicodeError:
        return ""

    # Reject labels that are invalid/empty (e.g., `foo..bar`)
    labels = ascii_host.split(".")
    if len(labels) < 2 or any(not lbl for lbl in labels):
        return ""

    registrable = _PSL.privatesuffix(ascii_host)
    if not registrable:
        return ""
    return registrable.lower()
