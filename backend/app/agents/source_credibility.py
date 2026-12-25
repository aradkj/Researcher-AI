"""Conservative, explainable source credibility & provenance assessment (Phase 9.3.1).

Design principles:
- Separate four distinct concepts:
  1. Publisher / hosting platform identity (`hosting_platform`, `publisher_identity`)
  2. Document type (`document_type`)
  3. Evidence role (`source_tier`: primary / secondary / unknown — claim-dependent)
  4. Claim-specific evidential support (handled strictly by claim_verification, never inferred here)
- Never label arXiv preprints, DOI resolver URLs, or Google Scholar indexes as peer-reviewed.
- Never infer peer review solely from publisher/host name.
- Never assume `.gov`, `.edu`, or `.org` is relevant or authoritative for every claim.
- Never auto-reject an unfamiliar domain carrying direct evidence.
- Use explicit retrieval states (`retrieval_state`); never assume accessibility by blacklist exclusion.
- Mark numeric heuristic scores explicitly as `uncalibrated_heuristic` (not probabilities).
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
DocumentType = Literal[
    "journal_article",
    "preprint",
    "conference_paper",
    "systematic_review",
    "meta_analysis",
    "dataset",
    "repository",
    "technical_documentation",
    "specification_or_standard",
    "government_publication",
    "journalism",
    "opinion",
    "user_generated",
    "search_index",
    "unknown",
]
PeerReviewStatus = Literal["peer_reviewed", "not_peer_reviewed", "unknown"]
SourceTier = Literal["primary", "secondary", "unknown"]
CredibilityLevel = Literal["high", "moderate", "low", "unknown"]
RetrievalState = Literal[
    "search_result_only",
    "snippet_only",
    "full_content_retrieved",
    "partial_extraction",
    "empty_content",
    "blocked",
    "failed",
    "unreachable",
    "paywalled",
    "unknown",
]

# Separated by actual role — NEVER conflate search indexes, resolvers, preprints, and journals.
_SEARCH_INDEX_HOSTS = ("scholar.google.com",)
_DOI_RESOLVER_HOSTS = ("doi.org", "dx.doi.org")
_PREPRINT_HOSTS = ("arxiv.org", "biorxiv.org", "medrxiv.org", "ssrn.com")
_ACADEMIC_PLATFORM_HOSTS = (
    "pubmed.ncbi.nlm.nih.gov",
    "ncbi.nlm.nih.gov",
    "nature.com",
    "science.org",
    "ieee.org",
    "ieeexplore.ieee.org",
    "acm.org",
    "springer.com",
    "sciencedirect.com",
    "cell.com",
    "thelancet.com",
    "nejm.org",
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
_REPO_HOSTS = ("github.com", "gitlab.com", "huggingface.co")
_DATASET_HOSTS = ("zenodo.org", "kaggle.com", "data.gov", "data.worldbank.org", "ourworldindata.org")
_JOURNALISM_HOSTS = ("reuters.com", "apnews.com", "bbc.com", "bbc.co.uk", "nytimes.com", "theguardian.com")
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
_SYSTEMATIC_REVIEW_RE = re.compile(r"\b(?:systematic review|meta-analysis|meta analysis)\b", re.IGNORECASE)
_OPINION_RE = re.compile(r"\b(?:opinion|editorial|commentary|op-ed|my view|i believe)\b", re.IGNORECASE)
_EXPLICIT_PEER_REVIEW_RE = re.compile(r"\bpeer[- ]reviewed\b", re.IGNORECASE)
_EXPLICIT_NOT_PEER_REVIEW_RE = re.compile(r"\b(?:not peer[- ]reviewed|preprint)\b", re.IGNORECASE)


class SourceCredibilityAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Backward-compatible Phase 9.3 fields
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
    accessible: bool = False
    reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    # Phase 9.3.1 separated semantic fields (safe defaults for legacy records)
    hosting_platform: str = "unknown"
    publisher_identity: str = "unknown"
    document_type: DocumentType = "unknown"
    peer_review_status: PeerReviewStatus = "unknown"
    retrieval_state: RetrievalState = "unknown"
    evidence_role_note: str = ""
    score_kind: Literal["uncalibrated_heuristic", "none"] = "none"


def _host_matches(host: str, patterns: tuple[str, ...]) -> bool:
    h = host.lower().strip(".")
    return any(h == p or h.endswith("." + p) for p in patterns)


def _classify_retrieval_state(source: dict[str, Any]) -> tuple[RetrievalState, bool, bool, bool]:
    """Explicitly classify `(retrieval_state, accessible, full_content, snippet_only)`.

    Never assumes accessibility merely because `status` is absent from a short blacklist.
    """
    raw_status = str(source.get("status") or "").strip().lower()
    extraction_status = str(source.get("extraction_status") or "").strip().lower()
    extracted = str(source.get("extracted_content") or "").strip()
    snippet = str(source.get("snippet") or "").strip()

    if raw_status == "blocked":
        return "blocked", False, False, False
    if raw_status == "paywalled":
        return "paywalled", False, False, False
    if raw_status in {"unreachable", "timeout", "dns_error"}:
        return "unreachable", False, False, False
    if raw_status in {"failed", "error", "fetch_failed"}:
        return "failed", False, False, False

    if raw_status in {"fetched", "retrieved", "ok", "success"}:
        if extraction_status == "truncated":
            return "partial_extraction", True, False, False
        if extraction_status == "failed" and not extracted:
            return ("snippet_only", True, False, True) if snippet else ("failed", False, False, False)
        if len(extracted) >= 120:
            return "full_content_retrieved", True, True, False
        if extracted:
            return "partial_extraction", True, False, False
        if snippet:
            return "snippet_only", True, False, True
        return "empty_content", True, False, False

    if raw_status in {"search_result", "pending", "discovered"}:
        return ("snippet_only", False, False, True) if snippet else ("search_result_only", False, False, False)

    # Unknown status: never blindly assume accessible
    return "unknown", False, False, False


def _classify_identity_and_type(
    host: str,
    path: str,
    title: str,
    text: str,
    source: dict[str, Any],
) -> tuple[str, str, DocumentType, SourceCategory, PeerReviewStatus, SourceTier, str, str]:
    """Return `(hosting_platform, publisher_identity, document_type, category, peer_review_status, tier, reason, role_note)`."""
    h = host.lower().strip(".")
    p = path.lower()
    combined_head = f"{title} {text[:2500]}"

    # Explicit metadata overrides (only when genuinely supplied by upstream metadata)
    explicit_pr = str(source.get("peer_review_status") or "").strip().lower()
    if explicit_pr in {"peer_reviewed", "not_peer_reviewed"}:
        peer_review: PeerReviewStatus = explicit_pr  # type: ignore[assignment]
    elif _EXPLICIT_NOT_PEER_REVIEW_RE.search(combined_head):
        peer_review = "not_peer_reviewed"
    elif _EXPLICIT_PEER_REVIEW_RE.search(combined_head):
        peer_review = "peer_reviewed"
    else:
        peer_review = "unknown"

    # Search index (NOT a publisher, NOT peer-reviewed)
    if _host_matches(h, _SEARCH_INDEX_HOSTS):
        return (
            "google_scholar_index",
            "unknown",
            "search_index",
            "unknown",
            "unknown",
            "unknown",
            "Google Scholar is a search/indexing platform, not the publisher or primary evidence.",
            "Resolve the underlying original document before evaluating evidence role.",
        )

    # DOI resolver (NOT proof of peer review or publisher identity)
    if _host_matches(h, _DOI_RESOLVER_HOSTS):
        return (
            "doi_resolver",
            "unknown",
            "unknown",
            "unknown",
            peer_review,
            "unknown",
            "DOI resolver identifies a persistent link; peer-review status cannot be inferred from DOI alone.",
            "Follow the resolved document metadata to classify publisher and evidence role.",
        )

    # Preprint servers (NOT automatically peer-reviewed)
    if _host_matches(h, _PREPRINT_HOSTS):
        pr_out: PeerReviewStatus = peer_review if explicit_pr == "peer_reviewed" else "not_peer_reviewed"
        return (
            h,
            "unknown",
            "preprint",
            "scientific_institution",
            pr_out,
            "unknown",
            "Preprint repository host; preprints are not automatically peer-reviewed.",
            "Evidence role depends on whether the preprint reports original findings vs. a review.",
        )

    # Systematic reviews / meta-analyses are ALWAYS secondary syntheses
    if _SYSTEMATIC_REVIEW_RE.search(title) or _SYSTEMATIC_REVIEW_RE.search(text[:1200]):
        doc_t: DocumentType = "meta_analysis" if "meta-analysis" in combined_head.lower() or "meta analysis" in combined_head.lower() else "systematic_review"
        return (
            h or "unknown",
            "unknown",
            doc_t,
            "scientific_institution" if _host_matches(h, _ACADEMIC_PLATFORM_HOSTS) else "expert_analysis",
            peer_review,
            "secondary",
            "Systematic review or meta-analysis synthesizes existing studies (secondary evidence).",
            "Secondary synthesis; trace key claims back to underlying primary studies when needed.",
        )

    # Forum / social media
    if _host_matches(h, _FORUM_OR_SOCIAL_HOSTS):
        return (
            h,
            "user_generated",
            "user_generated",
            "forum_or_social",
            "not_peer_reviewed",
            "secondary",
            "User-generated forum, social platform, or blog host.",
            "Requires independent primary corroboration for factual claims.",
        )

    # Official standards / RFCs
    if _host_matches(h, _STANDARDS_HOSTS) or re.search(r"/rfc\d+", p):
        return (
            h,
            h,
            "specification_or_standard",
            "official_standard",
            "unknown",
            "primary",
            "Standards body or formal specification document.",
            "Primary for what the specification defines; secondary/unknown for unrelated real-world benchmarks.",
        )

    # Academic publisher/platform (DO NOT assert peer review without explicit metadata)
    if _host_matches(h, _ACADEMIC_PLATFORM_HOSTS):
        return (
            h,
            h,
            "journal_article" if peer_review == "peer_reviewed" else "unknown",
            "peer_reviewed_academic" if peer_review == "peer_reviewed" else "scientific_institution",
            peer_review,
            "unknown",
            "Recognized academic platform/publisher; peer-review status requires explicit metadata.",
            "Evidence role depends on whether this specific item is original research, review, or editorial.",
        )

    # Official technical documentation
    if _host_matches(h, _OFFICIAL_DOC_HOSTS) or p.startswith("/docs/") or "/documentation/" in p:
        return (
            h,
            h,
            "technical_documentation",
            "official_documentation",
            "not_peer_reviewed",
            "primary",
            "Official or structured technical documentation.",
            "Primary for documented API/behavior; not automatically primary for independent benchmarks.",
        )

    # Datasets vs source repositories (mirrors are not assumed original)
    if _host_matches(h, _DATASET_HOSTS) or "/dataset" in p:
        return (
            h,
            h,
            "dataset",
            "original_dataset_or_repo",
            "unknown",
            "primary",
            "Dataset hosting platform.",
            "Primary for its published measurements when provenance is intact.",
        )
    if _host_matches(h, _REPO_HOSTS):
        return (
            h,
            "unknown",
            "repository",
            "original_dataset_or_repo",
            "not_peer_reviewed",
            "unknown",
            "Code/document repository host; mirrors are not automatically the original source.",
            "Verify repository ownership before treating as primary evidence.",
        )

    # Government domains (do NOT assume relevance or primary role universally)
    if h.endswith(".gov") or ".gov." in h or h.endswith(".mil"):
        return (
            h,
            h,
            "government_publication",
            "official_government",
            "unknown",
            "unknown",
            "Government domain signal (does not guarantee relevance or primary evidence for every claim).",
            "Treat as primary only for official policies, statutes, or government-published measurements.",
        )

    # Journalism (secondary for claims quoting studies)
    if _host_matches(h, _JOURNALISM_HOSTS):
        return (
            h,
            h,
            "journalism",
            "reputable_journalism",
            "not_peer_reviewed",
            "secondary",
            "Recognized journalism host.",
            "Secondary reporting; trace cited studies to original publications when available.",
        )

    # Opinion / commentary (never primary)
    if _OPINION_RE.search(title) or "/opinion/" in p or "/editorial/" in p:
        return (
            h or "unknown",
            "unknown",
            "opinion",
            "expert_analysis",
            "not_peer_reviewed",
            "secondary",
            "Opinion, commentary, or editorial indicator detected.",
            "Commentary represents a viewpoint, not primary factual evidence.",
        )

    # Educational domains
    if h.endswith(".edu") or ".ac." in h:
        return (
            h,
            h,
            "unknown",
            "scientific_institution",
            peer_review,
            "unknown",
            "Educational institution domain signal; document type and evidence role remain unknown.",
            "Verify whether the page is an original study, course note, press release, or commentary.",
        )

    # Unfamiliar host with methodology and citations -> expert_analysis, tier stays CONSERVATIVE `unknown`
    if _METHODOLOGY_RE.search(text[:2000]) and _CITATION_RE.search(text[:4000]):
        return (
            h or "unknown",
            "unknown",
            "unknown",
            "expert_analysis",
            peer_review,
            "unknown",
            "Unfamiliar host containing methodology and citations; not automatically discarded or assumed primary.",
            "Review provenance and cited primary sources to confirm evidence role.",
        )

    if not h:
        return "unknown", "unknown", "unknown", "unknown", "unknown", "unknown", "Missing hostname; source identity cannot be verified.", ""

    return (
        h,
        "unknown",
        "unknown",
        "general_web",
        "unknown",
        "unknown",
        "General web source; publisher identity and evidence role cannot be established automatically.",
        "",
    )


def assess_source_credibility(
    source: dict[str, Any],
    *,
    research_question: str = "",
) -> SourceCredibilityAssessment:
    """Assess one source conservatively without fabricating metadata or equating host with truth."""
    raw_url = str(source.get("final_url") or source.get("canonical_url") or source.get("url") or "").strip()
    parsed = urlparse(raw_url) if raw_url else None
    host = (
        (parsed.hostname or str(source.get("domain") or "")).lower().strip(".")
        if parsed
        else str(source.get("domain") or "").lower().strip(".")
    )
    path = parsed.path if parsed else ""
    title = str(source.get("title") or "").strip()

    retrieval_state, accessible, full_content, snippet_only = _classify_retrieval_state(source)
    extracted = str(source.get("extracted_content") or "").strip()
    snippet = str(source.get("snippet") or "").strip()
    text_for_signals = extracted if (full_content or retrieval_state == "partial_extraction") else snippet

    author_present = bool(str(source.get("author") or "").strip())
    pub_date_present = bool(str(source.get("published_date") or "").strip())
    upd_date_present = bool(str(source.get("updated_date") or source.get("last_modified") or "").strip())
    has_citations = bool(_CITATION_RE.search(text_for_signals)) if text_for_signals else False
    methodology_ok = bool(_METHODOLOGY_RE.search(text_for_signals)) if text_for_signals else False

    (
        hosting_platform,
        publisher_identity,
        document_type,
        category,
        peer_review_status,
        tier,
        cat_reason,
        role_note,
    ) = _classify_identity_and_type(host, path, title, text_for_signals, source)

    reasons: list[str] = [cat_reason]
    warnings: list[str] = []

    relevance_score: float | None = None
    if research_question.strip() and text_for_signals:
        q_tokens = content_tokens(research_question)
        s_tokens = content_tokens(f"{title} {text_for_signals[:1500]}")
        if q_tokens:
            overlap = len(q_tokens & s_tokens) / len(q_tokens)
            relevance_score = round(min(1.0, overlap), 3)
            if relevance_score < 0.15 and full_content:
                warnings.append("Low lexical relevance to research question despite retrieved content.")

    if not accessible or retrieval_state in {"blocked", "failed", "unreachable", "paywalled", "empty_content", "search_result_only", "unknown"}:
        if not accessible:
            warnings.append(f"Source retrieval state is '{retrieval_state}'; claims cannot be verified against it.")
        elif retrieval_state == "empty_content":
            warnings.append("No usable text retrieved; credibility remains unknown.")
        return SourceCredibilityAssessment(
            source_category=category,
            source_tier="unknown" if not accessible else tier,
            credibility_level="unknown",
            credibility_score=None,
            domain=host,
            author_present=author_present,
            publication_date_present=pub_date_present,
            updated_date_present=upd_date_present,
            full_content_retrieved=False,
            snippet_only=snippet_only,
            has_citations_or_references=False,
            methodology_transparent=False,
            relevance_score=relevance_score,
            accessible=accessible,
            reasons=reasons,
            warnings=warnings,
            hosting_platform=hosting_platform,
            publisher_identity=publisher_identity,
            document_type=document_type,
            peer_review_status=peer_review_status,
            retrieval_state=retrieval_state,
            evidence_role_note=role_note,
            score_kind="none",
        )

    if snippet_only:
        warnings.append("Only search snippet available; full source page was not retrieved or verified.")
    if retrieval_state == "partial_extraction":
        warnings.append("Only partial/truncated content was extracted; verify against full source.")
    if not pub_date_present:
        warnings.append("Publication date missing; temporal freshness cannot be verified.")
    if peer_review_status == "unknown" and document_type in {"preprint", "journal_article", "unknown"}:
        warnings.append("Peer-review status is unknown (never inferred from host or DOI alone).")

    # Clearly labeled UNCALIBRATED HEURISTIC score (not a probability or scientific trust measure).
    score = 0.0
    if full_content:
        score += 0.30
        reasons.append("Full source content retrieved.")
    elif retrieval_state == "partial_extraction":
        score += 0.18
        reasons.append("Partial source content retrieved.")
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
    if category in {"official_standard", "official_documentation", "original_dataset_or_repo", "official_government"}:
        score += 0.15
    elif category in {"peer_reviewed_academic", "scientific_institution", "reputable_journalism", "expert_analysis"}:
        score += 0.12
    elif category == "forum_or_social":
        score -= 0.10
        warnings.append("Forum or social media content requires independent primary corroboration.")

    if relevance_score is not None:
        if relevance_score >= 0.4:
            score += 0.10
        elif relevance_score < 0.15:
            score -= 0.25

    score = round(max(0.0, min(1.0, score)), 3)
    # Cap snippet-only and partial-extraction sources strictly below "high".
    if (snippet_only or retrieval_state == "partial_extraction") and score >= 0.70:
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
        hosting_platform=hosting_platform,
        publisher_identity=publisher_identity,
        document_type=document_type,
        peer_review_status=peer_review_status,
        retrieval_state=retrieval_state,
        evidence_role_note=role_note,
        score_kind="uncalibrated_heuristic",
    )


def summarize_source_credibility(
    sources: Sequence[dict[str, Any]],
    *,
    research_question: str = "",
) -> dict[str, Any]:
    """Summarize source credibility, document types, retrieval states, and tiers across sources."""
    cred_counts: dict[str, int] = {"high": 0, "moderate": 0, "low": 0, "unknown": 0}
    tier_counts: dict[str, int] = {"primary": 0, "secondary": 0, "unknown": 0}
    retrieval_counts: dict[str, int] = {}
    peer_review_counts: dict[str, int] = {"peer_reviewed": 0, "not_peer_reviewed": 0, "unknown": 0}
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
        retrieval_counts[assessment.retrieval_state] = retrieval_counts.get(assessment.retrieval_state, 0) + 1
        peer_review_counts[assessment.peer_review_status] = peer_review_counts.get(assessment.peer_review_status, 0) + 1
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
        "retrieval_state_counts": retrieval_counts,
        "peer_review_counts": peer_review_counts,
        "full_content_sources": full_count,
        "snippet_only_sources": snippet_only_count,
        "inaccessible_sources": inaccessible_count,
        "score_kind": "uncalibrated_heuristic",
    }
