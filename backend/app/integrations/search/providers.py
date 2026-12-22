"""Search provider abstraction supporting DuckDuckGo (no-key), Tavily, Brave, and fallback."""

from __future__ import annotations

import abc
import asyncio
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from bs4 import BeautifulSoup, Tag

from app.core.exceptions import ExternalServiceError
from app.core.logging import get_logger
from app.core.security import canonicalize_url, extract_domain, validate_external_url

logger = get_logger(__name__)


def _parse_retry_after(header_val: str | None) -> float | None:
    """Safely parse a numeric `Retry-After` header (seconds), capped at 60s."""
    if not header_val:
        return None
    raw = str(header_val).strip()
    try:
        val = float(raw)
        if val < 0:
            return None
        return min(60.0, val)
    except ValueError:
        return None


class SearchAuthError(ExternalServiceError):
    """Permanent authentication or configuration error from a search provider."""

    def __init__(self, message: str, *, http_status: int | None = None) -> None:
        super().__init__(message, http_status=http_status, retryable=False, service="search")


class SearchTransientError(ExternalServiceError):
    """Transient network, timeout, rate-limit, or 5xx error eligible for fallback."""

    def __init__(
        self,
        message: str,
        *,
        http_status: int | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message, http_status=http_status, retryable=True, service="search")
        self.retry_after_seconds = retry_after_seconds


@dataclass(slots=True)
class ProviderCapabilities:
    """Explicit, non-speculative capability metadata for a search provider."""

    name: str
    configured: bool
    requires_api_key: bool
    supports_persian: bool = True
    max_results_hint: int = 20
    timeout_seconds: int = 20
    fallback_available: bool = False


class ProviderRateLimiter:
    """Bounded async per-provider concurrency and minimum-interval guard."""

    def __init__(
        self,
        *,
        max_concurrency: int = 2,
        min_interval_seconds: float = 0.0,
    ) -> None:
        self._max_concurrency = max(1, max_concurrency)
        self._min_interval_seconds = max(0.0, min_interval_seconds)
        self._semaphores: dict[str, asyncio.Semaphore] = {}
        self._last_call: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def _get_sem(self, provider: str) -> asyncio.Semaphore:
        if provider not in self._semaphores:
            self._semaphores[provider] = asyncio.Semaphore(self._max_concurrency)
        return self._semaphores[provider]

    def _get_lock(self, provider: str) -> asyncio.Lock:
        if provider not in self._locks:
            self._locks[provider] = asyncio.Lock()
        return self._locks[provider]

    async def acquire_slot(self, provider: str) -> asyncio.Semaphore:
        sem = self._get_sem(provider)
        await sem.acquire()
        try:
            if self._min_interval_seconds > 0:
                async with self._get_lock(provider):
                    now = time.monotonic()
                    prev = self._last_call.get(provider)
                    if prev is not None:
                        wait = self._min_interval_seconds - (now - prev)
                        if wait > 0:
                            await asyncio.sleep(wait)
                    self._last_call[provider] = time.monotonic()
        except BaseException:
            sem.release()
            raise
        return sem


@dataclass(slots=True)
class SearchResultItem:
    """Normalized search result returned by any search provider."""

    title: str
    url: str
    snippet: str
    provider: str
    domain: str = ""
    canonical_url: str = ""

    def __post_init__(self) -> None:
        if not self.domain and self.url:
            self.domain = extract_domain(self.url)
        if not self.canonical_url and self.url:
            try:
                self.canonical_url = canonicalize_url(self.url)
            except Exception:
                self.canonical_url = self.url


def decode_utf8_bytes(raw: bytes | str) -> str:
    """Decode raw HTTP response bytes as UTF-8 with replacement, avoiding mojibake."""
    if isinstance(raw, str):
        return raw
    return raw.decode("utf-8", errors="replace")


def _sanitize_error_message(message: str, secrets: tuple[str, ...] = ()) -> str:
    cleaned = message
    for secret in secrets:
        if secret:
            cleaned = cleaned.replace(secret, "***REDACTED***")
    import re as _re

    cleaned = _re.sub(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{8,}", "Bearer ***REDACTED***", cleaned)
    cleaned = _re.sub(
        r"(?i)([?&](?:api[_-]?key|apikey|token|access[_-]?token|key|secret|password|auth)=)[^&#\s]+",
        r"\1***REDACTED***",
        cleaned,
    )
    cleaned = _re.sub(
        r"(?i)(authorization|x-subscription-token|x-api-key|cookie)\s*[:=]\s*[^\r\n;,]{4,}",
        r"\1: ***REDACTED***",
        cleaned,
    )
    cleaned = _re.sub(
        r"\b(?:sk-[A-Za-z0-9_\-]{12,}|tvly-[A-Za-z0-9_\-]{12,}|BSA[A-Za-z0-9_\-]{12,}|gh[pousr]_[A-Za-z0-9]{16,}|AIza[A-Za-z0-9_\-]{20,})",
        "***REDACTED***",
        cleaned,
    )
    return cleaned[:400]


class SearchProvider(abc.ABC):
    """Abstract base interface for web search providers."""

    name: str
    requires_api_key: bool = False

    @abc.abstractmethod
    def is_configured(self) -> bool:
        """Return True if the provider has the credentials/setup needed to execute."""

    @abc.abstractmethod
    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        """Execute a web search and return normalized results."""

    def capabilities(self) -> ProviderCapabilities:
        """Return explicit capability metadata for this provider."""
        return ProviderCapabilities(
            name=self.name,
            configured=self.is_configured(),
            requires_api_key=self.requires_api_key,
            timeout_seconds=int(getattr(self, "timeout_seconds", 20)),
        )


class UnconfiguredSearchProvider(SearchProvider):
    """Explicit placeholder when search is disabled or missing credentials."""

    name = "none"
    requires_api_key = False

    def __init__(self, reason: str = "Search provider is disabled.") -> None:
        self.reason = reason

    def is_configured(self) -> bool:
        return False

    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        raise SearchAuthError(self.reason)


class TavilySearchProvider(SearchProvider):
    """Tavily Search API provider (requires TAVILY_API_KEY)."""

    name = "tavily"
    requires_api_key = True

    def __init__(
        self,
        api_key: str,
        *,
        timeout_seconds: int = 20,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key.strip()
        self.timeout_seconds = timeout_seconds
        self._client = client

    def is_configured(self) -> bool:
        return bool(self.api_key)

    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        if not self.is_configured():
            raise SearchAuthError("Tavily API key (TAVILY_API_KEY) is not configured.")
        owns = self._client is None
        http = self._client or httpx.AsyncClient(timeout=httpx.Timeout(self.timeout_seconds))
        try:
            resp = await http.post(
                "https://api.tavily.com/search",
                json={
                    "api_key": self.api_key,
                    "query": query,
                    "max_results": max_results,
                    "search_depth": "basic",
                    "include_answer": False,
                },
            )
            if resp.status_code in {401, 403}:
                raise SearchAuthError(
                    f"Tavily authentication failed (HTTP {resp.status_code}). Check TAVILY_API_KEY.",
                    http_status=resp.status_code,
                )
            if resp.status_code in {429, 500, 502, 503, 504}:
                raise SearchTransientError(
                    f"Tavily temporarily unavailable (HTTP {resp.status_code}).",
                    http_status=resp.status_code,
                    retry_after_seconds=_parse_retry_after(resp.headers.get("retry-after")),
                )
            resp.raise_for_status()
            try:
                data = resp.json()
            except ValueError as exc:
                raise SearchTransientError("Tavily returned invalid JSON.") from exc
            if not isinstance(data, dict) or not isinstance(data.get("results", []), list):
                raise SearchTransientError("Tavily returned a malformed JSON response.")
            results: list[SearchResultItem] = []
            seen: set[str] = set()
            for item in data.get("results", []):
                if len(results) >= max_results:
                    break
                raw_url = str(item.get("url", "")).strip()
                if not raw_url:
                    continue
                try:
                    validate_external_url(raw_url, resolve_dns=False)
                    canon = canonicalize_url(raw_url)
                except Exception:
                    continue
                if canon in seen:
                    continue
                seen.add(canon)
                results.append(
                    SearchResultItem(
                        title=str(item.get("title", "")).strip() or raw_url,
                        url=raw_url,
                        snippet=str(item.get("content", "")).strip(),
                        provider=self.name,
                        canonical_url=canon,
                    )
                )
            return results
        except (SearchAuthError, SearchTransientError):
            raise
        except httpx.TimeoutException as exc:
            raise SearchTransientError(f"Tavily search timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            msg = _sanitize_error_message(str(exc), (self.api_key,))
            raise SearchTransientError(f"Tavily search failed: {msg}") from exc
        finally:
            if owns:
                await http.aclose()


class BraveSearchProvider(SearchProvider):
    """Brave Web Search API provider (requires BRAVE_API_KEY)."""

    name = "brave"
    requires_api_key = True

    def __init__(
        self,
        api_key: str,
        *,
        timeout_seconds: int = 20,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key.strip()
        self.timeout_seconds = timeout_seconds
        self._client = client

    def is_configured(self) -> bool:
        return bool(self.api_key)

    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        if not self.is_configured():
            raise SearchAuthError("Brave Search API key (BRAVE_API_KEY) is not configured.")
        owns = self._client is None
        http = self._client or httpx.AsyncClient(timeout=httpx.Timeout(self.timeout_seconds))
        try:
            resp = await http.get(
                "https://api.search.brave.com/res/v1/web/search",
                params={"q": query, "count": max_results},
                headers={
                    "Accept": "application/json",
                    "X-Subscription-Token": self.api_key,
                },
            )
            if resp.status_code in {401, 403}:
                raise SearchAuthError(
                    f"Brave authentication failed (HTTP {resp.status_code}). Check BRAVE_API_KEY.",
                    http_status=resp.status_code,
                )
            if resp.status_code in {429, 500, 502, 503, 504}:
                raise SearchTransientError(
                    f"Brave temporarily unavailable (HTTP {resp.status_code}).",
                    http_status=resp.status_code,
                    retry_after_seconds=_parse_retry_after(resp.headers.get("retry-after")),
                )
            resp.raise_for_status()
            try:
                data = resp.json()
            except ValueError as exc:
                raise SearchTransientError("Brave returned invalid JSON.") from exc
            if not isinstance(data, dict) or not isinstance(data.get("web", {}), dict):
                raise SearchTransientError("Brave returned a malformed JSON response.")
            web_results = (data.get("web") or {}).get("results") or []
            if not isinstance(web_results, list):
                raise SearchTransientError("Brave returned a malformed results list.")
            results: list[SearchResultItem] = []
            seen: set[str] = set()
            for item in web_results:
                if len(results) >= max_results:
                    break
                raw_url = str(item.get("url", "")).strip()
                if not raw_url:
                    continue
                try:
                    validate_external_url(raw_url, resolve_dns=False)
                    canon = canonicalize_url(raw_url)
                except Exception:
                    continue
                if canon in seen:
                    continue
                seen.add(canon)
                results.append(
                    SearchResultItem(
                        title=str(item.get("title", "")).strip() or raw_url,
                        url=raw_url,
                        snippet=str(item.get("description", "")).strip(),
                        provider=self.name,
                        canonical_url=canon,
                    )
                )
            return results
        except (SearchAuthError, SearchTransientError):
            raise
        except httpx.TimeoutException as exc:
            raise SearchTransientError(f"Brave search timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            msg = _sanitize_error_message(str(exc), (self.api_key,))
            raise SearchTransientError(f"Brave search failed: {msg}") from exc
        finally:
            if owns:
                await http.aclose()


def _unwrap_duckduckgo_url(href: str) -> str:
    """Decode DuckDuckGo redirect links (`//duckduckgo.com/l/?uddg=...`)."""
    if href.startswith("//"):
        href = f"https:{href}"
    parsed = urlparse(href)
    if "duckduckgo.com" in (parsed.hostname or "") and parsed.path.startswith("/l/"):
        uddg = parse_qs(parsed.query).get("uddg")
        if uddg:
            return unquote(uddg[0])
    return href


_PERSIAN_QUERY_STOPWORDS = frozenset(
    {
        "و", "در", "به", "از", "با", "برای", "که", "این", "آن", "را", "یک", "یا", "تا",
        "بر", "روی", "هم", "نیز", "اما", "ولی", "اگر", "زیرا", "درباره", "بین", "آیا",
        "چه", "چگونه", "چیست", "چرا", "کدام", "است", "هست", "هستند", "بود", "شد", "می",
        "شود", "می‌شود", "میشود", "کند", "می‌کند", "میکند", "باعث", "استفاده", "مزایای",
    }
)
_ENGLISH_QUERY_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "from", "into", "about", "what", "how", "are",
        "does", "that", "their", "between", "on", "in", "of", "to", "a", "an",
    }
)


def _has_persian_or_arabic_script(text: str) -> bool:
    return any("\u0600" <= ch <= "\u06ff" for ch in text)


def _is_technical_or_numeric_token(token: str) -> bool:
    """Return True for acronyms, product names, Latin identifiers, and ASCII/Persian digits."""
    return any(
        ("A" <= ch <= "Z")
        or ("a" <= ch <= "z")
        or ("0" <= ch <= "9")
        or ("\u06f0" <= ch <= "\u06f9")
        for ch in token
    )


def _select_prioritized_tokens(words: list[str], cap: int) -> list[str]:
    """Keep technical/version/numeric tokens over trailing filler while preserving original order."""
    if len(words) <= cap:
        return words
    selected_indices: set[int] = set()
    # Pass 1: prioritize technical acronyms, product names, identifiers, and numbers/versions
    for idx, word in enumerate(words):
        if _is_technical_or_numeric_token(word):
            selected_indices.add(idx)
            if len(selected_indices) >= cap:
                break
    # Pass 2: fill remaining slots with substantive non-stopword Persian tokens
    if len(selected_indices) < cap:
        for idx in range(len(words)):
            if idx not in selected_indices:
                selected_indices.add(idx)
                if len(selected_indices) >= cap:
                    break
    return [words[i] for i in sorted(selected_indices)]


def _simplify_query(query: str, max_words: int = 6) -> str:
    """Shorten verbose queries into search-friendly keywords without damaging meaning.

    - For Persian/Arabic-script queries: normalizes Arabic yeh/kaf, strips Persian/Latin
      punctuation, removes ONLY Persian filler/interrogative stopwords (NEVER English
      stopwords on Persian words), and prioritizes English acronyms, product names,
      version numbers, and Persian/ASCII digits over trailing generic words.
    - For Latin queries: removes English filler stopwords and caps to `max_words`.
    - For other non-Latin scripts: strips punctuation without destructive word stripping.
    """
    normalized = (
        (query or "")
        .replace("ي", "ی")
        .replace("ك", "ک")
        .replace(":", " ")
        .replace(",", " ")
        .replace(";", " ")
        .replace("?", " ")
        .replace("؟", " ")
        .replace("،", " ")
        .replace("؛", " ")
        .replace("(", " ")
        .replace(")", " ")
        .replace("«", " ")
        .replace("»", " ")
    )
    cleaned = " ".join(normalized.split())
    if not cleaned:
        return ""

    if _has_persian_or_arabic_script(cleaned):
        words = [
            w
            for w in cleaned.split()
            if w not in _PERSIAN_QUERY_STOPWORDS
            and w.replace("\u200c", "") not in _PERSIAN_QUERY_STOPWORDS
        ]
        if not words:
            words = cleaned.split()
        # Preserve technical/version/numeric tokens over trailing filler words
        return " ".join(_select_prioritized_tokens(words, max(max_words, 6)))

    if any(ord(ch) > 0x024f for ch in cleaned):
        return cleaned

    words = [w for w in cleaned.split() if len(w) > 1 and w.lower() not in _ENGLISH_QUERY_STOPWORDS]
    if not words:
        words = cleaned.split()
    return " ".join(words[:max_words])


class DuckDuckGoSearchProvider(SearchProvider):
    """No-key fallback search provider using DuckDuckGo Lite HTML endpoint."""

    name = "duckduckgo"
    requires_api_key = False

    def __init__(
        self,
        *,
        timeout_seconds: int = 20,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self._client = client

    def is_configured(self) -> bool:
        return True

    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        owns = self._client is None
        http = self._client or httpx.AsyncClient(
            timeout=httpx.Timeout(self.timeout_seconds),
            follow_redirects=False,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ResearcherAgent/1.0",
                "Accept": "text/html",
            },
        )
        try:
            resp = await http.post(
                "https://lite.duckduckgo.com/lite/",
                data={"q": query},
            )
            if resp.status_code in {403, 429, 500, 502, 503, 504}:
                raise SearchTransientError(
                    f"DuckDuckGo search rate-limited or blocked (HTTP {resp.status_code}).",
                    http_status=resp.status_code,
                    retry_after_seconds=_parse_retry_after(resp.headers.get("retry-after")),
                )
            resp.raise_for_status()
            html_text = decode_utf8_bytes(resp.content)
            parsed = self._parse_lite_html(html_text, max_results=max_results)
            if not parsed:
                compact = _simplify_query(query, max_words=6)
                if compact and compact.lower() != query.strip().lower():
                    retry = await http.post(
                        "https://lite.duckduckgo.com/lite/",
                        data={"q": compact},
                    )
                    if retry.status_code in {403, 429, 500, 502, 503, 504}:
                        raise SearchTransientError(
                            f"DuckDuckGo compact retry rate-limited or blocked (HTTP {retry.status_code}).",
                            http_status=retry.status_code,
                            retry_after_seconds=_parse_retry_after(retry.headers.get("retry-after")),
                        )
                    if retry.status_code == 200:
                        parsed = self._parse_lite_html(
                            decode_utf8_bytes(retry.content), max_results=max_results
                        )
            return parsed
        except (SearchAuthError, SearchTransientError):
            raise
        except httpx.TimeoutException as exc:
            raise SearchTransientError(f"DuckDuckGo search timed out: {_sanitize_error_message(str(exc))}") from exc
        except httpx.HTTPError as exc:
            raise SearchTransientError(f"DuckDuckGo search failed: {_sanitize_error_message(str(exc))}") from exc
        finally:
            if owns:
                await http.aclose()

    def _parse_lite_html(self, html: str | bytes, *, max_results: int) -> list[SearchResultItem]:
        """Parse DuckDuckGo Lite results structurally per result row, never by global index."""
        decoded = decode_utf8_bytes(html)
        soup = BeautifulSoup(decoded, "html.parser")
        results: list[SearchResultItem] = []
        seen: set[str] = set()

        anchors = soup.select("a.result-link")
        for anchor in anchors:
            if len(results) >= max_results:
                break
            href = str(anchor.get("href", "")).strip()
            if not href:
                continue
            target_url = _unwrap_duckduckgo_url(href)
            try:
                validate_external_url(target_url, resolve_dns=False)
                canon = canonicalize_url(target_url)
            except Exception:
                continue
            if canon in seen:
                continue

            title = anchor.get_text(" ", strip=True)
            if not title:
                # Ignore malformed anchor rows without a title
                continue

            snippet = self._find_row_snippet(anchor)
            seen.add(canon)
            results.append(
                SearchResultItem(
                    title=title,
                    url=target_url,
                    snippet=snippet,
                    provider=self.name,
                    canonical_url=canon,
                )
            )
        return results

    @staticmethod
    def _find_row_snippet(anchor: Tag) -> str:
        """Locate the snippet belonging strictly to this result link's owning row group."""
        owner_row = anchor.find_parent("tr")
        if owner_row is None:
            # Support div/article-based container layouts safely
            container = anchor.find_parent(["div", "article", "li"])
            if container is not None:
                snip = container.select_one(".result-snippet")
                return snip.get_text(" ", strip=True) if snip else ""
            return ""

        # First check inside the same <tr>
        inline_snip = owner_row.select_one("td.result-snippet, .result-snippet")
        if inline_snip is not None:
            return inline_snip.get_text(" ", strip=True)

        # DuckDuckGo Lite puts snippet in the immediately following sibling <tr>(s)
        # before the next result link row (or empty spacer row ending a group).
        for sibling in owner_row.find_next_siblings("tr"):
            if sibling.select_one("a.result-link") is not None:
                # Reached the next result item; this result had NO snippet.
                break
            snip = sibling.select_one("td.result-snippet, .result-snippet")
            if snip is not None:
                return snip.get_text(" ", strip=True)
        return ""


@dataclass(slots=True)
class FallbackSearchProvider(SearchProvider):
    """Controlled ordered fallback chain across search providers.

    - Falls back on transient errors (`SearchTransientError`).
    - Surfaces permanent auth errors (`SearchAuthError`) immediately without hiding them.
    - Empty-result fallback is explicit via `fallback_on_empty`:
      - `False` (default, backward-compatible): accepts a legitimate `[]` response without
        calling secondary providers.
      - `True`: tries the next configured provider when an earlier provider returns `[]`.
    - Controlled outcome precedence:
      - Returns results immediately as soon as any provider returns non-empty hits.
      - An empty result (`[]`) is returned only when the configured fallback policy
        completes without unresolved transient provider failures and without being
        truncated by `max_provider_attempts`.
      - Unresolved transient errors or attempt-limit truncation raise `SearchTransientError`
        rather than silently reporting a definitive empty search.
    - Bounds total provider calls per search via `max_provider_attempts`.
    - Records per-attempt outcomes in `last_attempts` and errors in `last_errors` (no secrets).
    """

    providers: list[SearchProvider]
    name: str = "fallback"
    requires_api_key: bool = False
    fallback_on_empty: bool = False
    max_provider_attempts: int = 3
    rate_limiter: ProviderRateLimiter | None = None
    last_errors: list[str] = field(default_factory=list)
    last_attempts: list[dict[str, str]] = field(default_factory=list)
    last_attempt_durations_ms: list[dict[str, Any]] = field(default_factory=list)
    last_provider_used: str = ""

    def __post_init__(self) -> None:
        if self.providers:
            self.name = self.providers[0].name

    def is_configured(self) -> bool:
        return any(p.is_configured() for p in self.providers)

    def capabilities(self) -> ProviderCapabilities:
        configured_count = sum(1 for p in self.providers if p.is_configured())
        return ProviderCapabilities(
            name=self.name,
            configured=configured_count > 0,
            requires_api_key=False,
            fallback_available=configured_count > 1,
        )

    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        self.last_errors = []
        self.last_attempts = []
        self.last_attempt_durations_ms = []
        self.last_provider_used = ""
        auth_errors: list[str] = []
        transient_errors: list[str] = []
        attempts = 0
        max_attempts = max(1, self.max_provider_attempts)
        saw_empty_success = False
        chain_incomplete = False

        for provider in self.providers:
            if not provider.is_configured():
                self.last_attempts.append({"provider": provider.name, "outcome": "skipped_unconfigured"})
                continue
            if attempts >= max_attempts:
                chain_incomplete = True
                break
            attempts += 1
            t0 = time.monotonic()
            sem: asyncio.Semaphore | None = None
            try:
                if self.rate_limiter is not None:
                    sem = await self.rate_limiter.acquire_slot(provider.name)
                results = await provider.search(query, max_results=max_results)
                dur_ms = round((time.monotonic() - t0) * 1000, 1)
                if results:
                    self.last_provider_used = provider.name
                    self.last_attempts.append({"provider": provider.name, "outcome": "ok"})
                    self.last_attempt_durations_ms.append({"provider": provider.name, "outcome": "ok", "duration_ms": dur_ms})
                    return results
                saw_empty_success = True
                self.last_attempts.append({"provider": provider.name, "outcome": "empty"})
                self.last_attempt_durations_ms.append({"provider": provider.name, "outcome": "empty", "duration_ms": dur_ms})
                if not self.fallback_on_empty:
                    if transient_errors:
                        break
                    return []
                logger.info("search_provider_empty_fallback", provider=provider.name)
                continue
            except SearchAuthError as exc:
                dur_ms = round((time.monotonic() - t0) * 1000, 1)
                msg = f"{provider.name}: {_sanitize_error_message(exc.message)}"
                self.last_errors.append(msg)
                auth_errors.append(msg)
                self.last_attempts.append({"provider": provider.name, "outcome": "auth_error"})
                self.last_attempt_durations_ms.append({"provider": provider.name, "outcome": "auth_error", "duration_ms": dur_ms})
                logger.warning("search_provider_auth_error", provider=provider.name, error=msg)
                # Permanent auth errors are NOT silently hidden — fail immediately
                raise SearchAuthError(msg, http_status=exc.http_status) from exc
            except SearchTransientError as exc:
                dur_ms = round((time.monotonic() - t0) * 1000, 1)
                msg = f"{provider.name}: {_sanitize_error_message(exc.message)}"
                self.last_errors.append(msg)
                transient_errors.append(msg)
                self.last_attempts.append({"provider": provider.name, "outcome": "transient_error"})
                self.last_attempt_durations_ms.append({"provider": provider.name, "outcome": "transient_error", "duration_ms": dur_ms})
                logger.warning(
                    "search_provider_transient_fallback",
                    provider=provider.name,
                    error=msg,
                )
                continue
            finally:
                if sem is not None:
                    sem.release()

        if auth_errors:
            raise SearchAuthError("; ".join(auth_errors))
        if transient_errors:
            if chain_incomplete:
                raise SearchTransientError(
                    f"All search providers failed (max_provider_attempts={max_attempts} "
                    f"reached): {'; '.join(transient_errors)}"
                )
            if saw_empty_success:
                raise SearchTransientError(
                    "Search fallback chain completed with unresolved transient "
                    f"provider failure(s): {'; '.join(transient_errors)}"
                )
            raise SearchTransientError(
                f"All search providers failed: {'; '.join(transient_errors)}"
            )
        if chain_incomplete:
            raise SearchTransientError(
                "Search fallback chain did not complete before reaching "
                f"max_provider_attempts={max_attempts}."
            )
        if saw_empty_success:
            return []
        raise SearchAuthError("No search provider is configured.")


def build_search_provider(
    provider_name: str,
    *,
    tavily_api_key: str = "",
    brave_api_key: str = "",
    timeout_seconds: int = 20,
    client: httpx.AsyncClient | None = None,
    enable_fallback: bool = True,
    fallback_on_empty: bool = False,
) -> SearchProvider:
    """Instantiate the requested search provider with optional controlled fallback."""
    normalized = provider_name.strip().lower()
    if normalized == "tavily":
        tavily = TavilySearchProvider(
            tavily_api_key, timeout_seconds=timeout_seconds, client=client
        )
        if not tavily.is_configured():
            return UnconfiguredSearchProvider(
                "Tavily search selected, but TAVILY_API_KEY is not configured."
            )
        if enable_fallback:
            return FallbackSearchProvider(
                providers=[tavily, DuckDuckGoSearchProvider(timeout_seconds=timeout_seconds, client=client)],
                fallback_on_empty=fallback_on_empty,
            )
        return tavily
    if normalized == "brave":
        brave = BraveSearchProvider(
            brave_api_key, timeout_seconds=timeout_seconds, client=client
        )
        if not brave.is_configured():
            return UnconfiguredSearchProvider(
                "Brave Search selected, but BRAVE_API_KEY is not configured."
            )
        if enable_fallback:
            return FallbackSearchProvider(
                providers=[brave, DuckDuckGoSearchProvider(timeout_seconds=timeout_seconds, client=client)],
                fallback_on_empty=fallback_on_empty,
            )
        return brave
    if normalized == "duckduckgo":
        return DuckDuckGoSearchProvider(timeout_seconds=timeout_seconds, client=client)
    return UnconfiguredSearchProvider("Web search provider is set to 'none'.")


def describe_search_provider(
    provider_name: str,
    *,
    tavily_api_key: str = "",
    brave_api_key: str = "",
) -> dict[str, Any]:
    """Return non-secret status metadata about the active search provider."""
    normalized = provider_name.strip().lower()
    if normalized == "tavily":
        ok = bool(tavily_api_key.strip())
        return {
            "provider": "tavily",
            "configured": ok,
            "requires_api_key": True,
            "fallback": "duckduckgo" if ok else None,
            "message": (
                "Tavily API key configured (DuckDuckGo Lite fallback enabled)."
                if ok
                else "TAVILY_API_KEY not set."
            ),
        }
    if normalized == "brave":
        ok = bool(brave_api_key.strip())
        return {
            "provider": "brave",
            "configured": ok,
            "requires_api_key": True,
            "fallback": "duckduckgo" if ok else None,
            "message": (
                "Brave API key configured (DuckDuckGo Lite fallback enabled)."
                if ok
                else "BRAVE_API_KEY not set."
            ),
        }
    if normalized == "duckduckgo":
        return {
            "provider": "duckduckgo",
            "configured": True,
            "requires_api_key": False,
            "fallback": None,
            "message": "DuckDuckGo Lite no-key fallback enabled.",
        }
    return {
        "provider": "none",
        "configured": False,
        "requires_api_key": False,
        "fallback": None,
        "message": "Search provider disabled.",
    }
