"""Safe web page text extraction, metadata parsing, and explainable source quality scoring."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
from bs4 import BeautifulSoup

from app.core.security import (
    HostResolver,
    canonicalize_url,
    extract_domain,
    safe_fetch_url_with_status,
)

# Specific recognized official documentation, standards, and primary academic hosts.
# NO blanket `.org` bonus — generic `.org` blogs receive 0.0 authority bonus!
OFFICIAL_DOC_DOMAINS = frozenset(
    {
        "postgresql.org",
        "python.org",
        "developer.mozilla.org",
        "nodejs.org",
        "react.dev",
        "typescriptlang.org",
        "fastapi.tiangolo.com",
        "sqlalchemy.org",
        "docs.sqlalchemy.org",
        "w3.org",
        "ietf.org",
        "rfc-editor.org",
        "nist.gov",
        "arxiv.org",
        "pubmed.ncbi.nlm.nih.gov",
        "dl.acm.org",
        "ieeexplore.ieee.org",
        "kubernetes.io",
        "docker.com",
        "docs.docker.com",
        "learn.microsoft.com",
        "cloud.google.com",
        "docs.aws.amazon.com",
    }
)
LOW_SIGNAL_DOMAINS = frozenset(
    {"pinterest.com", "quora.com", "facebook.com", "twitter.com", "x.com", "tiktok.com"}
)
RELEVANCE_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "from", "into", "about", "what", "how", "are", "does",
        "that", "their", "between", "when", "where", "which", "this", "have", "will", "more",
        "than", "diff", "differ", "compare", "comparison", "versus",
        "و", "در", "به", "از", "با", "برای", "که", "این", "آن", "را", "یک", "یا", "تا",
        "است", "هست", "بود", "شد", "چیست", "چگونه", "چرا", "کدام", "مقایسه", "تفاوت",
    }
)
DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(slots=True)
class SourceMetadata:
    """Extracted page text and verified HTTP/publication provenance."""

    extracted_text: str
    final_url: str
    canonical_url: str
    http_status: int | None
    content_type: str
    published_date: str | None = None
    author: str | None = None
    redirect_chain: list[str] = field(default_factory=list)
    error_reason: str | None = None


@dataclass(slots=True)
class SourceScore:
    """Explainable decomposition separating authority from query relevance."""

    total: float
    authority: float
    relevance: float
    metadata_quality: float
    retrieval: float
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "authority": self.authority,
            "relevance": self.relevance,
            "metadata_quality": self.metadata_quality,
            "retrieval": self.retrieval,
            "reasons": self.reasons,
        }


def extract_readable_text(html_bytes: bytes, content_type: str, *, max_chars: int = 4000) -> str:
    """Convert fetched HTML or plain text into clean, bounded UTF-8 text."""
    decoded = html_bytes.decode("utf-8", errors="replace")
    if "html" not in content_type.lower():
        return re.sub(r"\s+", " ", decoded).strip()[:max_chars]

    soup = BeautifulSoup(decoded, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "aside", "svg"]):
        tag.decompose()

    main = soup.find("main") or soup.find("article") or soup.body or soup
    text = main.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_chars]


def _normalize_date_value(raw: str | None) -> str | None:
    """Normalize explicit publication dates; preserve date-only values honestly."""
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    if DATE_ONLY_RE.match(text):
        try:
            datetime.strptime(text, "%Y-%m-%d")
            return text
        except ValueError:
            return None
    candidate = text.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(candidate)
    except ValueError:
        return None
    dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    return dt.isoformat()


def _iter_json_ld_objects(soup: BeautifulSoup) -> list[dict[str, Any]]:
    objects: list[dict[str, Any]] = []
    for script in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.IGNORECASE)}):
        raw = script.string or script.get_text()
        if not raw or not raw.strip():
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        stack: list[Any] = [parsed]
        while stack:
            item = stack.pop(0)
            if isinstance(item, dict):
                objects.append(item)
                graph = item.get("@graph")
                if isinstance(graph, list):
                    stack.extend(graph)
            elif isinstance(item, list):
                stack.extend(item)
    return objects


def extract_publication_date(soup: BeautifulSoup) -> str | None:
    """Extract explicit publication date (never modification dates, never guessed)."""
    meta_selectors = [
        ("meta", {"property": "article:published_time"}),
        ("meta", {"name": "article:published_time"}),
        ("meta", {"itemprop": "datePublished"}),
        ("meta", {"name": "pubdate"}),
        ("meta", {"name": "publishdate"}),
        ("meta", {"name": "DC.date.issued"}),
    ]
    for tag_name, attrs in meta_selectors:
        tag = soup.find(tag_name, attrs=dict[str, Any](attrs))
        if tag is not None:
            norm = _normalize_date_value(str(tag.get("content", "")))
            if norm:
                return norm

    # JSON-LD explicit datePublished (then dateCreated only if present)
    ld_objects = _iter_json_ld_objects(soup)
    for key in ("datePublished", "dateCreated"):
        for obj in ld_objects:
            val = obj.get(key)
            if isinstance(val, str):
                norm = _normalize_date_value(val)
                if norm:
                    return norm

    # Explicit <time itemprop="datePublished" datetime="...">
    time_tag = soup.find("time", attrs={"itemprop": "datePublished"})
    if time_tag is not None:
        norm = _normalize_date_value(str(time_tag.get("datetime", "")))
        if norm:
            return norm

    return None


def _parse_author_value(value: Any) -> list[str]:
    names: list[str] = []
    if isinstance(value, str):
        cleaned = re.sub(r"\s+", " ", value).strip()
        if cleaned and len(cleaned) <= 120:
            names.append(cleaned)
    elif isinstance(value, dict):
        name = value.get("name")
        if isinstance(name, str) and name.strip():
            names.append(re.sub(r"\s+", " ", name).strip()[:120])
    elif isinstance(value, list):
        for entry in value:
            names.extend(_parse_author_value(entry))
    return names


def extract_author(soup: BeautifulSoup) -> str | None:
    """Extract author(s) from explicit meta/JSON-LD metadata; return None when absent."""
    authors: list[str] = []
    for attrs in ({"name": "author"}, {"property": "article:author"}, {"name": "DC.creator"}):
        for tag in soup.find_all("meta", attrs=dict[str, Any](attrs)):
            raw = str(tag.get("content", "")).strip()
            if raw and not raw.lower().startswith(("http://", "https://")):
                authors.extend(_parse_author_value(raw))
        if authors:
            break

    if not authors:
        for obj in _iter_json_ld_objects(soup):
            raw_author = obj.get("author")
            if raw_author is not None:
                authors.extend(_parse_author_value(raw_author))
            if authors:
                break

    deduped: list[str] = []
    for name in authors:
        if name.lower() not in {d.lower() for d in deduped}:
            deduped.append(name)
    return ", ".join(deduped[:5]) if deduped else None


def _domain_matches_host(domain: str, candidate: str) -> bool:
    return domain == candidate or domain.endswith(f".{candidate}")


def _compute_query_relevance(query: str, title: str, text: str, url: str) -> tuple[float, list[str]]:
    if not query.strip():
        return 0.5, ["no query supplied for relevance"]
    norm_q = query.replace("ي", "ی").replace("ك", "ک").lower()
    tokens = [
        t
        for t in re.findall(r"[\u0600-\u06FF]+|[a-z0-9]+", norm_q)
        if len(t) >= 2 and t not in RELEVANCE_STOPWORDS
    ]
    unique_tokens = list(dict.fromkeys(tokens))
    if not unique_tokens:
        return 0.5, ["no substantive query tokens"]

    haystack_title = f"{title} {url}".replace("ي", "ی").replace("ك", "ک").lower()
    haystack_body = text[:2500].replace("ي", "ی").replace("ك", "ک").lower()
    matched_title = sum(1 for t in unique_tokens if t in haystack_title)
    matched_body = sum(1 for t in unique_tokens if t in haystack_body)
    weighted_hits = min(len(unique_tokens), matched_title * 1.0 + matched_body * 0.7)
    ratio = weighted_hits / len(unique_tokens)
    score = round(max(0.0, min(1.0, ratio)), 2)
    return score, [f"relevance {matched_title} title / {matched_body} body hits of {len(unique_tokens)} terms"]


def evaluate_source_quality(
    url: str,
    *,
    has_content: bool,
    snippet_len: int,
    http_status: int | None,
    query: str = "",
    title: str = "",
    extracted_text: str = "",
    published_date: str | None = None,
    author: str | None = None,
) -> SourceScore:
    """Compute a transparent heuristic source quality score separating authority & relevance.

    Note: Heuristic scoring does NOT prove factual correctness.
    - NO blanket `.org` authority bonus.
    - NO HTTPS authority bonus.
    """
    domain = extract_domain(url)
    reasons: list[str] = []

    # 1. Authority component [0.0 .. 1.0]
    authority = 0.25
    if any(_domain_matches_host(domain, host) for host in OFFICIAL_DOC_DOMAINS):
        authority = 0.85
        reasons.append(f"recognized official/standards/academic host: {domain}")
    elif domain.startswith("docs."):
        authority = 0.72
        reasons.append(f"documentation subdomain: {domain}")
    elif domain.endswith(".gov") or domain.endswith(".mil"):
        authority = 0.70
        reasons.append(f"government domain: {domain}")
    elif domain.endswith(".edu") or domain.endswith(".ac.uk"):
        authority = 0.65
        reasons.append(f"academic institution domain: {domain}")
    elif domain in LOW_SIGNAL_DOMAINS:
        authority = 0.10
        reasons.append(f"low-signal social/aggregator domain: {domain}")
    else:
        reasons.append(f"unclassified domain (no TLD bonus): {domain}")

    # 2. Query relevance component [0.0 .. 1.0]
    relevance, rel_reasons = _compute_query_relevance(query, title, extracted_text, url)
    reasons.extend(rel_reasons)

    # 3. Metadata completeness component [0.0 .. 1.0]
    metadata_quality = 0.0
    if published_date:
        metadata_quality += 0.5
        reasons.append(f"explicit publication date: {published_date}")
    if author:
        metadata_quality += 0.5
        reasons.append(f"explicit author: {author}")

    # 4. Retrieval quality component [0.0 .. 1.0]
    if http_status is not None and 200 <= http_status < 300:
        retrieval = 1.0 if has_content else (0.55 if snippet_len > 80 else 0.35)
        reasons.append(f"HTTP {http_status} retrieval")
    elif http_status is not None and http_status >= 400:
        retrieval = 0.05
        reasons.append(f"HTTP error {http_status}")
    else:
        retrieval = 0.2 if snippet_len > 80 else 0.1
        reasons.append("page body not fetched")

    # Weighted blend emphasizing relevance so a relevant primary source outranks an irrelevant .gov
    if http_status is not None and http_status >= 400:
        total = min(0.30, 0.10 * authority + 0.15 * relevance + 0.05 * retrieval)
    elif not has_content and http_status is None:
        total = min(0.45, 0.25 * authority + 0.45 * relevance + 0.10 * metadata_quality + 0.20 * retrieval)
    else:
        total = 0.30 * authority + 0.40 * relevance + 0.10 * metadata_quality + 0.20 * retrieval

    total = round(max(0.05, min(0.95, total)), 2)
    return SourceScore(
        total=total,
        authority=round(authority, 2),
        relevance=round(relevance, 2),
        metadata_quality=round(metadata_quality, 2),
        retrieval=round(retrieval, 2),
        reasons=reasons,
    )


def score_source_quality(
    url: str,
    *,
    has_content: bool,
    snippet_len: int,
    http_status: int | None,
    query: str = "",
    title: str = "",
    extracted_text: str = "",
    published_date: str | None = None,
    author: str | None = None,
) -> float:
    """Backward-compatible helper returning only the bounded scalar score."""
    return evaluate_source_quality(
        url,
        has_content=has_content,
        snippet_len=snippet_len,
        http_status=http_status,
        query=query,
        title=title,
        extracted_text=extracted_text,
        published_date=published_date,
        author=author,
    ).total


async def fetch_and_extract_source_metadata(
    url: str,
    *,
    timeout_seconds: int = 12,
    max_bytes: int = 1_048_576,
    resolve_dns: bool = True,
    resolver: HostResolver | None = None,
    client: httpx.AsyncClient | None = None,
) -> SourceMetadata:
    """Fetch a URL safely and preserve actual final_url, HTTP status, date, and author."""
    try:
        canon_initial = canonicalize_url(url)
    except Exception:
        canon_initial = url

    try:
        fetched = await safe_fetch_url_with_status(
            url,
            timeout_seconds=timeout_seconds,
            max_bytes=max_bytes,
            resolve_dns=resolve_dns,
            resolver=resolver,
            client=client,
        )
        try:
            canon_final = canonicalize_url(fetched.final_url)
        except Exception:
            canon_final = fetched.final_url

        if "text" not in fetched.content_type.lower() and "html" not in fetched.content_type.lower():
            return SourceMetadata(
                extracted_text="",
                final_url=fetched.final_url,
                canonical_url=canon_final,
                http_status=fetched.status_code,
                content_type=fetched.content_type,
                redirect_chain=fetched.redirect_chain,
                error_reason=f"Skipped non-text content-type: {fetched.content_type}",
            )

        decoded = fetched.body.decode("utf-8", errors="replace")
        published_date: str | None = None
        author: str | None = None
        if "html" in fetched.content_type.lower():
            soup = BeautifulSoup(decoded, "html.parser")
            published_date = extract_publication_date(soup)
            author = extract_author(soup)
            for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "aside", "svg"]):
                tag.decompose()
            main = soup.find("main") or soup.find("article") or soup.body or soup
            raw_joined = main.get_text(" ", strip=True)
            # Remove spurious inline-tag whitespace inserted by get_text(" ") around punctuation/possessives
            cleaned = re.sub(r"\s+", " ", raw_joined).strip()
            cleaned = re.sub(r"\s+([,.;:!?%)\]])", r"\1", cleaned)
            cleaned = re.sub(r"([(\[])\s+", r"\1", cleaned)
            cleaned = re.sub(r"\s+(['’](?:s|t|re|ve|ll|d|m))\b", r"\1", cleaned)
            text = cleaned[:12000]
        else:
            text = re.sub(r"\s+", " ", decoded).strip()[:4000]

        return SourceMetadata(
            extracted_text=text,
            final_url=fetched.final_url,
            canonical_url=canon_final,
            http_status=fetched.status_code,
            content_type=fetched.content_type,
            published_date=published_date,
            author=author,
            redirect_chain=fetched.redirect_chain,
        )
    except httpx.HTTPStatusError as exc:
        status_code = int(exc.response.status_code) if exc.response is not None else None
        return SourceMetadata(
            extracted_text="",
            final_url=str(exc.request.url) if exc.request is not None else url,
            canonical_url=canon_initial,
            http_status=status_code,
            content_type="",
            error_reason=f"HTTP error {status_code}: {exc}",
        )
    except Exception as exc:
        return SourceMetadata(
            extracted_text="",
            final_url=url,
            canonical_url=canon_initial,
            http_status=None,
            content_type="",
            error_reason=str(exc),
        )


async def fetch_and_extract_source(
    url: str,
    *,
    timeout_seconds: int = 12,
    max_bytes: int = 1_048_576,
    resolve_dns: bool = True,
) -> tuple[str, int | None, str | None]:
    """Backward-compatible wrapper returning `(extracted_text, http_status, error_reason)`."""
    meta = await fetch_and_extract_source_metadata(
        url,
        timeout_seconds=timeout_seconds,
        max_bytes=max_bytes,
        resolve_dns=resolve_dns,
    )
    return meta.extracted_text, meta.http_status, meta.error_reason
