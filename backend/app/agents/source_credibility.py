"""Explainable, evidence-aware source credibility & provenance assessment (Phase 9.3).

Design principles:
- Never trust a domain solely because it ends in `.gov`, `.edu`, or `.org`.
- Never auto-reject an unfamiliar domain that provides direct primary evidence.
- Distinguish search-result snippets from retrieved full page content.
- Keep missing metadata (`author`, `published_date`, `updated_date`) explicitly unknown.
- Every credibility classification carries human-readable `reasons` and `warnings`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field

from app.agents.research_quality import content_tokens

SourceCategory = Literal[
    "peer_reviewed_academic",
    "official_government",
    "official_standard",
    "official_documentation",
    "original_dataset_or_repo",
    "scientific_institution",
    "reputable_journalism",
    "expert_analysis",
    "industry_publication",
    "general_web",
    "forum_or_social",
    "unknown",
]
SourceTier = Literal["primary", "secondary", "unknown"]
CredibilityLevel = Literal["high", "moderate", "low", "unknown"]

_ACADEMIC_HOSTS = (
    "arxiv.org",
    "doi.org",
    "pubmed.ncbi.nlm.nih.gov",
    "ncbi.nlm.nih.gov",
    "nature.com",
    "science.org",
    "ieee.org",
    "acm.org",
    "springer.com",
    "sciencedirect.com",
    "cell.com",
    "thelancet.com",
    "nejm.org",
    "scholar.google.com",
)
_STANDARDS_HOSTS = (
    "ietf.org",
    "datatracker.ietf.org",
    "rfc-editor.org",
    "w3.org",
    "iso.org",
    "nist.gov",
    "who.int",
    "ecma-international.org",
)
_OFFICIAL_DOC_HOSTS = (
    "docs.python.org",
    "postgresql.org",
    "sqlite.org",
    "developer.mozilla.org",
    "docs.langchain.com",
    "fastapi.tiangolo.com",
    "react.dev",
    "docs.microsoft.com",
    "learn.microsoft.com",
    "kubernetes.io",
    "graphql.org",
    "doc.rust-lang.org",
    "go.dev",
)
_REPO_OR_DATASET_HOSTS = (
    "github.com",
    "gitlab.com",
    "huggingface.co",
    "zenodo.org",
    "kaggle.com",
    "data.gov",
    "data.worldbank.org",
    "ourworldindata.org",
)
_FORUM_OR_SOCIAL_HOSTS = (
    "reddit.com",
    "news.ycombinator.com",
    "stackoverflow.com",
    "stackexchange.com",
    "quora.com",
    "medium.com",
    "x.com",
    "twitter.com",
    "facebook.com",
    "linkedin.com",
    "youtube.com",
    "tiktok.com",
)
_CITATION_RE = re.compile(
    r"(?:\[\d+\]|\bdoi\s*:|\barxiv\s*:|\brfc\s+\d+\b|\breferences\b|\bcitations\b|https?://[^\s\)]+)",
    re.IGNORECASE,
)
_METHODOLOGY_RE = re.compile(
    r"\b(?:methodology|methods|experimental setup|benchmark|sample size|p-value|confidence interval|dataset|reproducib|روش\s*تحقیق|روش‌شناسی|داده‌ها)\b",
    re.IGNORECASE,
)


class SourceCredibilityAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_category: SourceCategory = "unknown"
    source_tier: SourceTier = "unknown"
    credibility_level: CredibilityLevel = "unknown"
    credibility_score: float | None = None
    domain: str = ""
    author_present: bool = False
    publication_date_present: bool = False
    updated_date_present: bool = False
    full_content_retrieved: bool = False
    snippet_only: bool = False
    has_citations_or_references: bool = False
    methodology_transparent: bool = False
    relevance_score: float | None = None
    accessible: bool = True
    reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def _host_matches(host: str, patterns: tuple[str, ...]) -> bool:
    h = host.lower().strip(".")
    return any(h == p or h.endswith("." + p) for p in patterns)


def _classify_category_and_tier(host: str, path: str, text: str) -> tuple[SourceCategory, SourceTier, str]:
    h = host.lower().strip(".")
    p = path.lower()

    if _host_matches(h, _FORUM_OR_SOCIAL_HOSTS):
        return "forum_or_social", "secondary", "User-generated forum, social platform, or blog host."
    if _host_matches(h, _STANDARDS_HOSTS) or re.search(r"/rfc\d+", p):
        return "official_standard", "primary", "Standards body or formal specification document."
    if _host_matches(h, _ACADEMIC_HOSTS) or "doi.org" in h:
        return "peer_reviewed_academic", "primary", "Academic publication or scientific repository signal."
    if _host_matches(h, _OFFICIAL_DOC_HOSTS) or p.startswith("/docs/") or "/documentation/" in p:
        return "official_documentation", "primary", "Official or structured technical documentation path."
    if _host_matches(h, _REPO_OR_DATASET_HOSTS) or "/dataset" in p:
        return "original_dataset_or_repo", "primary", "Source repository or dataset platform."
    if h.endswith(".gov") or ".gov." in h or h.endswith(".mil"):
        return "official_government", "primary", "Government domain signal (not sufficient alone without relevant evidence)."
    if h.endswith(".edu") or ".ac." in h:
        return "scientific_institution", "secondary", "Educational/academic institution domain signal."
    if re.search(r"\b(?:reuters|associated press|bbc|nytimes|theguardian|nature news)\b", text[:600], re.IGNORECASE):
        return "reputable_journalism", "secondary", "Recognized journalism attribution signal."
    if _METHODOLOGY_RE.search(text[:2000]) and _CITATION_RE.search(text[:4000]):
        return "expert_analysis", "primary", "Unfamiliar/general host with transparent methodology and citations."
    if not h:
        return "unknown", "unknown", "Missing hostname; source identity cannot be verified."
    return "general_web", "unknown", "General web source; primary/secondary status cannot be established automatically."


def assess_source_credibility(
    source: dict[str, Any],
    *,
    research_question: str = "",
) -> SourceCredibilityAssessment:
    """Assess one source transparently without fabricating missing attributes."""
    raw_url = str(source.get("final_url") or source.get("canonical_url") or source.get("url") or "").strip()
    parsed = urlparse(raw_url) if raw_url else None
    host = (parsed.hostname or str(source.get("domain") or "")).lower().strip(".") if parsed else str(source.get("domain") or "").lower().strip(".")
    path = parsed.path if parsed else ""

    status = str(source.get("status") or "").lower()
    accessible = status not in {"blocked", "failed", "error", "unreachable"}
    extracted = str(source.get("extracted_content") or "").strip()
    snippet = str(source.get("snippet") or "").strip()
    full_content = bool(accessible and len(extracted) >= 120)
    snippet_only = bool(accessible and not full_content and snippet)
    text_for_signals = extracted if full_content else snippet

    author_present = bool(str(source.get("author") or "").strip())
    pub_date_present = bool(str(source.get("published_date") or "").strip())
    upd_date_present = bool(str(source.get("updated_date") or source.get("last_modified") or "").strip())
    has_citations = bool(_CITATION_RE.search(text_for_signals)) if text_for_signals else False
    methodology_ok = bool(_METHODOLOGY_RE.search(text_for_signals)) if text_for_signals else False

    category, tier, cat_reason = _classify_category_and_tier(host, path, text_for_signals)
    reasons: list[str] = [cat_reason]
    warnings: list[str] = []

    relevance_score: float | None = None
    if research_question.strip():
        q_tokens = content_tokens(research_question)
        s_tokens = content_tokens(f"{source.get('title', '')} {text_for_signals[:1500]}")
        if q_tokens:
            overlap = len(q_tokens & s_tokens) / len(q_tokens)
            relevance_score = round(min(1.0, overlap), 3)
            if relevance_score < 0.15 and full_content:
                warnings.append("Low lexical relevance to research question despite retrieved content.")

    if not accessible:
        warnings.append("Source is inaccessible or blocked; cannot verify claims against it.")
        return SourceCredibilityAssessment(
            source_category=category,
            source_tier="unknown",
            credibility_level="unknown",
            credibility_score=None,
            domain=host,
            author_present=author_present,
            publication_date_present=pub_date_present,
            updated_date_present=upd_date_present,
            full_content_retrieved=False,
            snippet_only=False,
            has_citations_or_references=False,
            methodology_transparent=False,
            relevance_score=relevance_score,
            accessible=False,
            reasons=reasons,
            warnings=warnings,
        )

    if snippet_only:
        warnings.append("Only search snippet available; full source page was not retrieved or verified.")
    if not pub_date_present:
        warnings.append("Publication date missing; temporal freshness cannot be verified.")

    # Evidence-grounded scoring: domain suffix ALONE never yields high credibility!
    score = 0.0
    if full_content:
        score += 0.30
        reasons.append("Full source content retrieved.")
    elif snippet_only:
        score += 0.10
    if has_citations:
        score += 0.15
        reasons.append("Contains citations or external references.")
    if methodology_ok:
        score += 0.15
        reasons.append("Includes methodology or empirical detail.")
    if author_present:
        score += 0.08
        reasons.append("Author attribution present.")
    if pub_date_present:
        score += 0.07
        reasons.append("Publication date present.")
    if category in {
        "peer_reviewed_academic",
        "official_standard",
        "official_documentation",
        "original_dataset_or_repo",
        "official_government",
    }:
        score += 0.20
    elif category in {"scientific_institution", "reputable_journalism", "expert_analysis"}:
        score += 0.15
    elif category == "forum_or_social":
        score -= 0.10
        warnings.append("Forum or social media content requires independent primary corroboration.")

    if relevance_score is not None:
        if relevance_score >= 0.4:
            score += 0.10
        elif relevance_score < 0.15:
            score -= 0.20

    # Keep unfamiliar/empty sources honestly unknown when no usable evidence exists.
    if not full_content and not snippet_only:
        return SourceCredibilityAssessment(
            source_category=category,
            source_tier=tier,
            credibility_level="unknown",
            credibility_score=None,
            domain=host,
            author_present=author_present,
            publication_date_present=pub_date_present,
            updated_date_present=upd_date_present,
            full_content_retrieved=False,
            snippet_only=False,
            has_citations_or_references=False,
            methodology_transparent=False,
            relevance_score=relevance_score,
            accessible=accessible,
            reasons=reasons,
            warnings=[*warnings, "No usable text retrieved; credibility remains unknown."],
        )

    score = round(max(0.0, min(1.0, score)), 3)
    # Cap snippet-only sources strictly below "high" credibility.
    if snippet_only and score >= 0.70:
        score = 0.55

    if score >= 0.70:
        level: CredibilityLevel = "high"
    elif score >= 0.45:
        level = "moderate"
    elif score >= 0.20:
        level = "low"
    else:
        level = "unknown"

    return SourceCredibilityAssessment(
        source_category=category,
        source_tier=tier,
        credibility_level=level,
        credibility_score=score,
        domain=host,
        author_present=author_present,
        publication_date_present=pub_date_present,
        updated_date_present=upd_date_present,
        full_content_retrieved=full_content,
        snippet_only=snippet_only,
        has_citations_or_references=has_citations,
        methodology_transparent=methodology_ok,
        relevance_score=relevance_score,
        accessible=accessible,
        reasons=reasons,
        warnings=warnings,
    )


def summarize_source_credibility(
    sources: Sequence[dict[str, Any]],
    *,
    research_question: str = "",
) -> dict[str, Any]:
    """Summarize source credibility, tier, accessibility, and independence across a source list."""
    cred_counts: dict[str, int] = {"high": 0, "moderate": 0, "low": 0, "unknown": 0}
    tier_counts: dict[str, int] = {"primary": 0, "secondary": 0, "unknown": 0}
    domains: set[str] = set()
    full_count = 0
    snippet_only_count = 0
    inaccessible_count = 0

    for src in sources:
        if not isinstance(src, dict):
            continue
        existing = src.get("credibility")
        if isinstance(existing, dict) and existing.get("credibility_level") in cred_counts:
            assessment = SourceCredibilityAssessment.model_validate(existing)
        else:
            assessment = assess_source_credibility(src, research_question=research_question)
        cred_counts[assessment.credibility_level] = cred_counts.get(assessment.credibility_level, 0) + 1
        tier_counts[assessment.source_tier] = tier_counts.get(assessment.source_tier, 0) + 1
        if assessment.domain:
            domains.add(assessment.domain)
        if assessment.full_content_retrieved:
            full_count += 1
        elif assessment.snippet_only:
            snippet_only_count += 1
        if not assessment.accessible:
            inaccessible_count += 1

    return {
        "total_urls": len(sources),
        "unique_domains": len(domains),
        "credibility_counts": cred_counts,
        "tier_counts": tier_counts,
        "full_content_sources": full_count,
        "snippet_only_sources": snippet_only_count,
        "inaccessible_sources": inaccessible_count,
    }
