"""Deterministic research quality engines: chunking, provenance, dedup, verification, calibration."""

from __future__ import annotations

import contextlib
import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.security import canonicalize_url, extract_domain, extract_registrable_domain

VerificationStatus = Literal[
    "supported",
    "partially_supported",
    "unsupported",
    "contradicted",
    "unverifiable",
]
ExcerptMatchStatus = Literal["exact", "normalized", "approximate", "unverified"]
ConfidenceLevel = Literal["high", "medium", "low", "insufficient"]

STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "from", "into", "about", "what", "how", "are", "is",
        "was", "were", "does", "that", "this", "their", "they", "them", "been", "being",
        "have", "has", "had", "will", "would", "could", "should", "may", "might", "can",
        "than", "then", "also", "very", "more", "most", "such", "only", "each", "some",
        "when", "where", "which", "while", "whereas", "between", "under", "over", "both",
        "in", "on", "of", "to", "at", "by", "as", "an", "a", "it", "its", "or", "be",
        "و", "در", "به", "از", "با", "برای", "که", "این", "آن", "را", "یک", "یا", "تا",
        "بر", "روی", "هم", "نیز", "اما", "ولی", "اگر", "زیرا", "است", "هست", "هستند",
        "بود", "شد", "می", "شود", "می‌شود", "میشود", "کند", "می‌کند", "میکند",
    }
)
NEGATION_WORDS = frozenset(
    {
        "not", "no", "never", "none", "neither", "cannot", "cant", "doesn", "doesnt",
        "dont", "isn", "isnt", "wasn", "wasnt", "aren", "arent", "won", "wont",
        "without", "lacks", "lack", "unsupported", "absent", "unable", "fails", "fail",
        "false", "unlikely", "impossible", "excluded", "disables", "disabled",
        "نیست", "نیستند", "نمی‌شود", "نمیشود", "نخواهد", "نخواهند", "نمی‌کند", "نمیکند",
        "ندارد", "ندارند", "بدون", "عدم", "فاقد", "هرگز", "هیچ", "نبود", "نشده", "نه",
        "غیرممکن", "ناممکن",
    }
)
HEDGING_WORDS = frozenset(
    {
        "may", "might", "could", "possibly", "possible", "potential", "potentially",
        "appears", "appear", "likely", "suggests", "suggest", "suggested",
        "estimated", "estimate", "unclear", "perhaps", "tentative", "seem", "seems",
        "احتمالاً", "احتمالا", "شاید", "تخمینی", "تقریباً", "تقریبا", "احتمال", "نامشخص",
    }
)
_PERSIAN_HEDGING_PHRASES_RE = re.compile(
    r"(?:ممکن\s+است|به\s+نظر\s+می[\u200c ]?رسد|احتمال\s+دارد|گمان\s+می[\u200c ]?رود)"
)
CORRELATION_TERMS = frozenset(
    {
        "correlated", "correlates", "correlation", "associated", "association",
        "linked", "coincides", "coincide", "همبستگی", "مرتبط",
    }
)
CAUSAL_TERMS = frozenset(
    {
        "causes", "caused", "cause", "causing", "induces", "induce", "produces",
        "proves", "proven", "باعث", "موجب", "سبب", "علت",
    }
)
CAUSAL_PHRASE_RE = re.compile(
    r"(?:\b(?:leads?\s+to|results?\s+in|due\s+to|drives?|triggers?)\b|منجر\s+به|باعث\s+می[\u200c ]?شود)",
    re.IGNORECASE,
)
CONDITIONAL_PHRASE_RE = re.compile(
    r"(?:\b(?:only\s+when|only\s+if|unless|provided\s+that|when\s+enabled|requires?|under\s+certain|conditionally|in\s+some\s+cases)\b|فقط\s+اگر|تنها\s+در\s+صورتی|مگر\s+اینکه|در\s+صورت\s+فعال|در\s+برخی\s+موارد|مشروط\s+به)",
    re.IGNORECASE,
)
UNIVERSAL_TERMS = frozenset(
    {
        "always", "every", "unconditionally", "guaranteed", "guarantees",
        "automatically", "universally", "همیشه", "تضمینی", "بدون‌قیدوشرط",
    }
)
UPPER_BOUND_RE = re.compile(
    r"(?:\b(?:up\s+to|at\s+most|maximum\s+of|max|under|less\s+than|below)\b|حداکثر|کمتر\s+از|زیر|تا\s+سقف)",
    re.IGNORECASE,
)
LOWER_BOUND_RE = re.compile(
    r"(?:\b(?:at\s+least|minimum\s+of|min|over|more\s+than|above|exceeds?)\b|حداقل|بیش\s+از|بالای|بیشتر\s+از)",
    re.IGNORECASE,
)
_DIGIT_TRANSLATION = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_PERSIAN_ENTITY_ALIASES: dict[str, str] = {
    "پستگرس": "postgresql",
    "پستگرس‌کیوال": "postgresql",
    "پستگرسکیوال": "postgresql",
    "پایتون": "python",
    "ری‌اکت": "react",
    "ریاکت": "react",
    "مای‌اس‌کیوال": "mysql",
    "داکر": "docker",
    "کوبرنتیز": "kubernetes",
}

NUMBER_UNIT_RE = re.compile(
    r"(?P<prefix>\$|€|£)?\s*(?P<val>\d+(?:,\d{3})*(?:\.\d+)?)\s*"
    r"(?P<unit>%|percent|pct|ms|sec|secs|seconds?|s|min|mins|minutes?|hours?|h|days?|years?|yr|gb|tb|mb|kb|bytes?|x|times|€|eur|usd|gbp|\$|درصد|ثانیه|دقیقه|ساعت|روز|سال|گیگابایت|مگابایت|کیلوبایت)?(?![A-Za-z0-9_\u0620-\u06D5])",
    re.IGNORECASE,
)
YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
VERSION_RE = re.compile(
    r"(?:\b(?:postgresql|postgres|python|node|react|version|ver\.?|v)|نسخه)\s*(\d+(?:\.\d+)*)\b",
    re.IGNORECASE,
)
ENTITY_RE = re.compile(r"\b[A-Z][A-Za-z0-9_-]{1,}(?:\s+[A-Z][A-Za-z0-9_-]{1,}){0,2}\b")


# ---------------------------------------------------------------------------
# Strict Pydantic Models (extra="forbid")
# ---------------------------------------------------------------------------


class DecomposedClauseResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clause: str
    status: VerificationStatus
    matched_evidence_ids: list[str] = Field(default_factory=list)
    mismatches: list[str] = Field(default_factory=list)


class VerificationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: str
    original_claim: str
    decomposed_claims: list[DecomposedClauseResult] = Field(default_factory=list)
    verification_status: VerificationStatus
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    contradicting_evidence_ids: list[str] = Field(default_factory=list)
    missing_evidence: str | None = None
    numeric_consistency: bool = True
    temporal_consistency: bool = True
    rationale: str
    verification_method: str = "deterministic_grounding_v1"


class ConfidenceBreakdown(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: float
    level: ConfidenceLevel
    components: dict[str, float] = Field(default_factory=dict)
    penalties: dict[str, float] = Field(default_factory=dict)
    independent_domains: int = 0
    unique_source_urls: int = 0
    unique_hostnames: int = 0
    unique_registrable_domains: int = 0
    total_claims: int = 0
    supported_claims: int = 0
    partial_claims: int = 0
    unsupported_claims: int = 0
    contradicted_claims: int = 0
    unverifiable_claims: int = 0
    explanation: str


# ---------------------------------------------------------------------------
# 1. Deterministic Chunking
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class SourceChunk:
    chunk_id: str
    index: int
    start_char: int
    end_char: int
    text: str


def _stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("|".join(parts).encode("utf-8", errors="replace")).hexdigest()[:12]
    return f"{prefix}-{digest}"


def chunk_source_text(
    source_id: str,
    text: str,
    *,
    chunk_size: int = 1200,
    overlap: int = 120,
    max_chunks: int = 4,
) -> tuple[list[SourceChunk], bool]:
    """Deterministically chunk text on paragraph/sentence boundaries with controlled overlap.

    Returns `(chunks, truncated)`.
    """
    cleaned = re.sub(r"\r\n?", "\n", text or "").strip()
    if not cleaned:
        return [], False
    if chunk_size < 100:
        raise ValueError("chunk_size must be at least 100 characters.")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap must be non-negative and smaller than chunk_size.")

    if len(cleaned) <= chunk_size:
        cid = _stable_id("chk", source_id, "0", cleaned[:64])
        return [SourceChunk(chunk_id=cid, index=0, start_char=0, end_char=len(cleaned), text=cleaned)], False

    chunks: list[SourceChunk] = []
    pos = 0
    length = len(cleaned)
    truncated = False

    while pos < length:
        if len(chunks) >= max_chunks:
            truncated = True
            break
        end = min(pos + chunk_size, length)
        if end < length:
            # Prefer paragraph boundary, then sentence boundary, then space boundary
            window = cleaned[pos:end]
            para_cut = window.rfind("\n\n")
            sent_cut = max(window.rfind(". "), window.rfind("? "), window.rfind("! "))
            space_cut = window.rfind(" ")
            if para_cut >= int(chunk_size * 0.5):
                end = pos + para_cut + 2
            elif sent_cut >= int(chunk_size * 0.5):
                end = pos + sent_cut + 2
            elif space_cut >= int(chunk_size * 0.6):
                end = pos + space_cut + 1

        segment = cleaned[pos:end].strip()
        if segment:
            cid = _stable_id("chk", source_id, str(len(chunks)), str(pos))
            chunks.append(
                SourceChunk(chunk_id=cid, index=len(chunks), start_char=pos, end_char=end, text=segment)
            )
        if end >= length:
            break
        next_pos = max(pos + 1, end - overlap)
        pos = next_pos

    return chunks, truncated


# ---------------------------------------------------------------------------
# 2. Normalization, Tokenization & Exact Excerpt Recoverability
# ---------------------------------------------------------------------------


def _norm_for_quote_match(text: str) -> str:
    """Case-PRESERVING normalization for quote recoverability ONLY.

    Normalizes pure formatting/orthographic variants (ZWNJ, NBSP, soft hyphen,
    Arabic Presentation yeh/kaf, typographic smart quotes, collapsed whitespace)
    without lowercasing so case-sensitive technical tokens (`TLS`, `FooBar`,
    `MAX_RETRY`) cannot pass as normalized quotations when altered.
    """
    normalized = (
        (text or "")
        .replace("\u200c", " ")
        .replace("\xa0", " ")
        .replace("\xad", "")
        .replace("ي", "ی")
        .replace("ك", "ک")
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )
    return re.sub(r"\s+", " ", normalized.strip())


def normalize_digits(text: str) -> str:
    """Convert Persian/Arabic-Indic digits to ASCII digits for deterministic numeric matching."""
    return (text or "").translate(_DIGIT_TRANSLATION)


def _norm_for_match(text: str) -> str:
    """Lowercased normalization for lexical similarity, negation, hedging, and dedup."""
    return normalize_digits(_norm_for_quote_match(text)).lower()


def content_tokens(text: str) -> set[str]:
    norm = _norm_for_match(text)
    words = re.findall(r"[^\W_]+", norm, flags=re.UNICODE)
    return {w for w in words if len(w) >= 2 and w not in STOPWORDS}


def has_negation(text: str) -> bool:
    norm = _norm_for_match(text)
    tokens = set(re.findall(r"[^\W_']+", norm, flags=re.UNICODE))
    raw_fa = (text or "").replace("ي", "ی").replace("ك", "ک")
    fa_tokens = set(re.findall(r"[\u0621-\u065F\u066E-\u06D5\u200c]+", raw_fa))
    fa_joined = {t.replace("\u200c", "") for t in fa_tokens}
    return any(t in NEGATION_WORDS for t in (tokens | fa_tokens | fa_joined))


def has_hedging(text: str) -> bool:
    norm = _norm_for_match(text)
    tokens = set(re.findall(r"[^\W_']+", norm, flags=re.UNICODE))
    return any(t in HEDGING_WORDS for t in tokens) or bool(_PERSIAN_HEDGING_PHRASES_RE.search(text or ""))


def has_correlation(text: str) -> bool:
    tokens = set(re.findall(r"[^\W_']+", _norm_for_match(text), flags=re.UNICODE))
    return any(t in CORRELATION_TERMS for t in tokens)


def has_causality(text: str) -> bool:
    norm = _norm_for_match(text)
    tokens = set(re.findall(r"[^\W_']+", norm, flags=re.UNICODE))
    return any(t in CAUSAL_TERMS for t in tokens) or bool(CAUSAL_PHRASE_RE.search(norm))


def has_conditional_scope(text: str) -> bool:
    return bool(CONDITIONAL_PHRASE_RE.search(_norm_for_match(text)))


def has_universal_scope(text: str) -> bool:
    tokens = set(re.findall(r"[^\W_']+", _norm_for_match(text), flags=re.UNICODE))
    return any(t in UNIVERSAL_TERMS for t in tokens)


def has_numeric_bound_conflict(claim: str, evidence_text: str) -> bool:
    c_up = bool(UPPER_BOUND_RE.search(claim or ""))
    c_lo = bool(LOWER_BOUND_RE.search(claim or ""))
    e_up = bool(UPPER_BOUND_RE.search(evidence_text or ""))
    e_lo = bool(LOWER_BOUND_RE.search(evidence_text or ""))
    return (c_lo and e_up and not e_lo) or (c_up and e_lo and not e_up)


def match_excerpt_in_source(excerpt: str, source_text: str) -> tuple[ExcerptMatchStatus, str | None]:
    """Classify excerpt recoverability without presenting approximate matches as exact quotes.

    Returns `(match_status, location)` where `match_status` is one of:
    - `exact`: verbatim case-sensitive character-preserving substring match
    - `normalized`: case-preserving substring match after whitespace/typographic/Arabic-variant normalization
    - `approximate`: high token overlap with matching polarity and numbers (NOT verbatim!)
    - `unverified`: could not be recovered reliably from source text
    """
    ex_raw = (excerpt or "").strip()
    src_raw = source_text or ""
    if not ex_raw or not src_raw.strip():
        return "unverified", None
    raw_idx = src_raw.find(ex_raw)
    if raw_idx >= 0:
        return "exact", f"char:{raw_idx}-{raw_idx + len(ex_raw)}"

    ex_qnorm = _norm_for_quote_match(ex_raw)
    src_qnorm = _norm_for_quote_match(src_raw)
    idx = src_qnorm.find(ex_qnorm)
    if idx >= 0:
        return "normalized", f"char:{idx}-{idx + len(ex_qnorm)}"

    src_norm = _norm_for_match(src_raw)

    # Approximate match requires matching negation AND matching numbers/units so altered quotes fail!
    ex_tokens = content_tokens(ex_raw)
    if len(ex_tokens) >= 4:
        ex_neg = has_negation(ex_raw)
        ex_nums = set(extract_numbers_and_units(ex_raw))
        sentences = re.split(r"(?<=[.!?])\s+", src_norm)
        for s_idx, sent in enumerate(sentences):
            s_tokens = content_tokens(sent)
            if not s_tokens:
                continue
            if has_negation(sent) != ex_neg:
                continue
            if ex_nums and not ex_nums.issubset(set(extract_numbers_and_units(sent))):
                continue
            overlap_ratio = len(ex_tokens & s_tokens) / len(ex_tokens)
            if overlap_ratio >= 0.90:
                return "approximate", f"sentence:{s_idx}"
    return "unverified", None


def verify_excerpt_in_source(excerpt: str, source_text: str) -> tuple[bool, str | None]:
    """Confirm excerpt is genuinely recoverable verbatim/normalized (NEVER approximate)."""
    status, loc = match_excerpt_in_source(excerpt, source_text)
    return status in {"exact", "normalized"}, loc


# ---------------------------------------------------------------------------
# 3. Numeric, Unit, Date & Version Extraction / Consistency
# ---------------------------------------------------------------------------


def extract_numbers_and_units(text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for m in NUMBER_UNIT_RE.finditer(normalize_digits(text or "")):
        prefix = (m.group("prefix") or "").strip()
        raw_val = m.group("val").replace(",", "")
        unit = (m.group("unit") or "").lower()
        if not unit and prefix:
            unit = prefix
        if unit in {"percent", "pct", "درصد"}:
            unit = "%"
        elif unit in {"$", "usd"}:
            unit = "usd"
        elif unit in {"€", "eur"}:
            unit = "eur"
        elif unit in {"£", "gbp"}:
            unit = "gbp"
        elif unit in {"second", "seconds", "sec", "secs", "ثانیه"}:
            unit = "s"
        elif unit in {"minute", "minutes", "min", "mins", "دقیقه"}:
            unit = "min"
        elif unit in {"hour", "hours", "ساعت"}:
            unit = "h"
        elif unit in {"day", "days", "روز"}:
            unit = "d"
        elif unit in {"year", "years", "سال"}:
            unit = "yr"
        elif unit == "گیگابایت":
            unit = "gb"
        elif unit == "مگابایت":
            unit = "mb"
        elif unit == "کیلوبایت":
            unit = "kb"
        elif unit in {"byte", "bytes"}:
            unit = "bytes"
        elif unit == "times":
            unit = "x"
        out.append((raw_val, unit))
    return out


def extract_dates_and_years(text: str) -> list[str]:
    norm = normalize_digits(text or "")
    found = list(dict.fromkeys([*ISO_DATE_RE.findall(norm), *YEAR_RE.findall(norm)]))
    return found


def extract_versions(text: str) -> list[str]:
    versions: list[str] = []
    for m in VERSION_RE.finditer(normalize_digits(text or "")):
        v = m.group(1)
        if v not in versions:
            versions.append(v)
    return versions


def extract_entities(text: str) -> list[str]:
    found: list[str] = []
    for m in ENTITY_RE.finditer(text or ""):
        ent = m.group(0).strip()
        if ent.lower() not in STOPWORDS and ent not in found:
            found.append(ent)
    # Recognize common Persian technical entity aliases deterministically
    lowered = (text or "").replace("ي", "ی").replace("ك", "ک")
    for fa_alias, canonical in _PERSIAN_ENTITY_ALIASES.items():
        if fa_alias in lowered and canonical not in {e.lower() for e in found}:
            found.append(canonical)
    return found[:12]


def check_numeric_and_temporal_consistency(
    claim: str,
    evidence_text: str,
) -> tuple[bool, bool, list[str]]:
    """Compare numbers/units, dates/years, and product versions in claim vs evidence."""
    mismatches: list[str] = []
    numeric_ok = True
    temporal_ok = True

    claim_years = set(YEAR_RE.findall(claim or ""))
    ev_years = set(YEAR_RE.findall(evidence_text or ""))
    claim_iso = set(ISO_DATE_RE.findall(claim or ""))
    ev_iso = set(ISO_DATE_RE.findall(evidence_text or ""))
    claim_vers = set(extract_versions(claim))
    ev_vers = set(extract_versions(evidence_text))

    # Version check (e.g., claim says version 4 / PostgreSQL 16 while evidence says version 5 / PostgreSQL 15)
    if claim_vers:
        missing_vers = claim_vers - ev_vers
        if missing_vers and ev_vers:
            temporal_ok = False
            mismatches.append(
                f"Version mismatch: claim cites {sorted(missing_vers)} but evidence cites {sorted(ev_vers)}."
            )
        elif missing_vers and not ev_vers:
            temporal_ok = False
            mismatches.append(f"Unverified version in claim: {sorted(missing_vers)}.")

    # ISO date / year check
    if claim_iso:
        missing_iso = claim_iso - ev_iso
        if missing_iso:
            temporal_ok = False
            mismatches.append(
                f"Date mismatch: claim cites {sorted(missing_iso)} not matched in evidence ({sorted(ev_iso)})."
            )
    elif claim_years:
        missing_years = claim_years - ev_years
        if missing_years:
            temporal_ok = False
            mismatches.append(
                f"Year mismatch: claim cites {sorted(missing_years)} not matched in evidence ({sorted(ev_years)})."
            )

    # Numeric + unit check (ignore pure year/version digits already checked)
    ignored_nums = claim_years | {v.split(".")[0] for v in claim_vers} | claim_vers
    claim_nums = [
        (val, unit)
        for val, unit in extract_numbers_and_units(claim)
        if val not in ignored_nums or unit != ""
    ]
    ev_nums = extract_numbers_and_units(evidence_text)

    if claim_nums:
        ev_pairs = set(ev_nums)
        ev_vals_by_unit: dict[str, set[str]] = {}
        for v, u in ev_nums:
            ev_vals_by_unit.setdefault(u, set()).add(v)
        for c_val, c_unit in claim_nums:
            if (c_val, c_unit) in ev_pairs:
                continue
            if c_unit and c_unit in ev_vals_by_unit and c_val not in ev_vals_by_unit[c_unit]:
                numeric_ok = False
                mismatches.append(
                    f"Numeric/unit mismatch: claim states '{c_val}{c_unit}' but evidence states {sorted(ev_vals_by_unit[c_unit])}{c_unit}."
                )
            elif c_unit and c_val in {v for v, _ in ev_nums}:
                other_units = sorted({u or "(unitless)" for v, u in ev_nums if v == c_val and u != c_unit})
                numeric_ok = False
                mismatches.append(
                    f"Unit mismatch for value '{c_val}': claim uses '{c_unit}' but evidence uses {other_units}."
                )
            else:
                numeric_ok = False
                mismatches.append(f"Unsupported numeric value in claim: '{c_val}{c_unit}'.")

    # Bound direction check (e.g. "at least 1000" vs "up to 100")
    if has_numeric_bound_conflict(claim, evidence_text):
        numeric_ok = False
        mismatches.append("Numeric bound conflict between claim and evidence (e.g., upper vs lower bound).")

    return numeric_ok, temporal_ok, mismatches


# ---------------------------------------------------------------------------
# 4. Contradiction Detection & Semantic Deduplication
# ---------------------------------------------------------------------------


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def classify_claim_pair_conflict(
    claim_a: str,
    claim_b: str,
) -> Literal["contradiction", "scope_different", "compatible", "unresolved"]:
    """Entity-, version-, and date-aware conflict classifier.

    Returns:
    - `contradiction`: compatible scope with opposite polarity, conflicting bounds, or disjoint numeric values for same unit.
    - `scope_different`: disjoint software versions, disjoint years/dates, or disjoint named entities.
    - `compatible`: no material conflict detected.
    - `unresolved`: ambiguous scope or insufficient shared topic.
    """
    tok_a = content_tokens(claim_a)
    tok_b = content_tokens(claim_b)
    topic_a = {t for t in tok_a if not t.isdigit()}
    topic_b = {t for t in tok_b if not t.isdigit()}
    sim = max(_jaccard(tok_a, tok_b), _jaccard(topic_a, topic_b))
    if sim < 0.40:
        return "unresolved"

    # Scope compatibility guards: avoid false-positive contradictions across versions/dates/entities
    vers_a = set(extract_versions(claim_a))
    vers_b = set(extract_versions(claim_b))
    if vers_a and vers_b and vers_a.isdisjoint(vers_b):
        return "scope_different"

    dates_a = set(extract_dates_and_years(claim_a))
    dates_b = set(extract_dates_and_years(claim_b))
    if dates_a and dates_b and dates_a.isdisjoint(dates_b):
        return "scope_different"

    ent_a = {e.lower() for e in extract_entities(claim_a)}
    ent_b = {e.lower() for e in extract_entities(claim_b)}
    if ent_a and ent_b and ent_a.isdisjoint(ent_b):
        return "scope_different"

    if has_negation(claim_a) != has_negation(claim_b):
        return "contradiction"
    if has_numeric_bound_conflict(claim_a, claim_b):
        return "contradiction"

    # Same topic & compatible scope, conflicting value for the same unit
    nums_a = {(v, u) for v, u in extract_numbers_and_units(claim_a) if u}
    nums_b = {(v, u) for v, u in extract_numbers_and_units(claim_b) if u}
    units_shared = {u for _, u in nums_a} & {u for _, u in nums_b}
    for u in units_shared:
        va = {v for v, unit in nums_a if unit == u}
        vb = {v for v, unit in nums_b if unit == u}
        if va and vb and va.isdisjoint(vb):
            return "contradiction"
    return "compatible"


def are_claims_contradictory(claim_a: str, claim_b: str) -> bool:
    """Detect material conflict while respecting version, date, and entity scope."""
    return classify_claim_pair_conflict(claim_a, claim_b) == "contradiction"


def _same_qualifiers(claim_a: str, claim_b: str) -> bool:
    """Ensure claims differing in polarity, dates, versions, numbers, units, scope, modality, causality, or entities are NEVER merged."""
    if has_negation(claim_a) != has_negation(claim_b):
        return False
    if has_hedging(claim_a) != has_hedging(claim_b):
        return False
    if has_causality(claim_a) != has_causality(claim_b):
        return False
    if has_correlation(claim_a) != has_correlation(claim_b):
        return False
    if has_conditional_scope(claim_a) != has_conditional_scope(claim_b):
        return False
    if has_universal_scope(claim_a) != has_universal_scope(claim_b):
        return False
    if has_numeric_bound_conflict(claim_a, claim_b):
        return False
    if set(ISO_DATE_RE.findall(claim_a)) != set(ISO_DATE_RE.findall(claim_b)):
        return False
    if set(YEAR_RE.findall(claim_a)) != set(YEAR_RE.findall(claim_b)):
        return False
    if set(extract_versions(claim_a)) != set(extract_versions(claim_b)):
        return False
    if set(extract_numbers_and_units(claim_a)) != set(extract_numbers_and_units(claim_b)):
        return False
    # Different proper-noun entities (e.g. Europe vs Asia, PostgreSQL vs MySQL) MUST NOT merge
    ent_a = {e.lower() for e in extract_entities(claim_a)}
    ent_b = {e.lower() for e in extract_entities(claim_b)}
    return ent_a == ent_b


def deduplicate_findings(
    findings: Sequence[dict[str, Any]],
    *,
    similarity_threshold: float = 0.68,
) -> tuple[list[dict[str, Any]], int, list[str]]:
    """Deduplicate exact & paraphrased findings while preserving independent source refs & contradictions.

    Returns `(deduped_findings, removed_count, contradiction_descriptions)`.
    """
    deduped: list[dict[str, Any]] = []
    removed = 0
    contradictions: list[str] = []
    seen_contradiction_pairs: set[tuple[str, str]] = set()

    for raw in findings:
        item = dict(raw)
        claim = str(item.get("claim", "")).strip()
        if not claim:
            continue
        src_url = str(item.get("source_url", "")).strip()
        src_id = str(item.get("source_id", "")).strip()
        ev_ids = list(item.get("evidence_ids") or [])
        item.setdefault("supporting_source_urls", [src_url] if src_url else [])
        item.setdefault("supporting_source_ids", [src_id] if src_id else [])
        item.setdefault("evidence_ids", ev_ids)

        merged = False
        claim_toks = content_tokens(claim)
        for existing in deduped:
            ex_claim = str(existing.get("claim", ""))
            # Detect contradiction FIRST — NEVER merge contradictory claims!
            if are_claims_contradictory(claim, ex_claim):
                existing["contradicts_other"] = True
                item["contradicts_other"] = True
                pair_key = tuple(sorted([ex_claim[:80], claim[:80]]))
                if pair_key not in seen_contradiction_pairs:
                    seen_contradiction_pairs.add((pair_key[0], pair_key[1]))
                    contradictions.append(
                        f"Conflict between [{existing.get('source_url')}] '{ex_claim}' "
                        f"and [{src_url}] '{claim}'."
                    )
                continue

            exact = claim.lower() == ex_claim.lower()
            sim = _jaccard(claim_toks, content_tokens(ex_claim))
            if (exact or sim >= similarity_threshold) and _same_qualifiers(claim, ex_claim):
                # Merge independent source references without losing provenance!
                if src_url and src_url not in existing["supporting_source_urls"]:
                    existing["supporting_source_urls"].append(src_url)
                if src_id and src_id not in existing["supporting_source_ids"]:
                    existing["supporting_source_ids"].append(src_id)
                for eid in ev_ids:
                    if eid not in existing["evidence_ids"]:
                        existing["evidence_ids"].append(eid)
                removed += 1
                merged = True
                break

        if not merged:
            deduped.append(item)

    return deduped, removed, contradictions


# ---------------------------------------------------------------------------
# 5. Claim Decomposition & Dedicated Claim Verification
# ---------------------------------------------------------------------------


def decompose_claim(claim: str) -> list[str]:
    """Split compound claims into independently verifiable factual clauses."""
    text = re.sub(r"\s+", " ", (claim or "").strip())
    if not text:
        return []
    # Split on clear multi-clause markers
    parts = re.split(
        r"\s*(?:;\s+|,\s+(?:while|whereas|but|however|and\s+also)\s+|\s+and\s+(?=[A-Z0-9]))",
        text,
        flags=re.IGNORECASE,
    )
    clauses = [p.strip(" ,.;") for p in parts if len(p.strip(" ,.;")) >= 6]
    return clauses if clauses else [text]


def _clause_supported_by_text(clause: str, evidence_text: str) -> tuple[bool, bool, bool, list[str]]:
    """Evaluate one clause against one evidence text.

    Returns `(topic_matched, numeric_ok, temporal_ok, mismatches)`.
    """
    c_toks = content_tokens(clause)
    e_toks = content_tokens(evidence_text)
    if not c_toks or not e_toks:
        return False, True, True, []

    overlap = len(c_toks & e_toks) / len(c_toks)
    num_ok, temp_ok, mismatches = check_numeric_and_temporal_consistency(clause, evidence_text)
    polarity_match = has_negation(clause) == has_negation(evidence_text)
    topic_matched = overlap >= 0.50 and polarity_match
    return topic_matched, num_ok, temp_ok, mismatches


def verify_claim_against_evidence(
    *,
    claim_id: str,
    claim: str,
    evidence_items: Sequence[dict[str, Any]],
    cited_source_url: str = "",
) -> VerificationResult:
    """Verify a factual claim (decomposed into clauses) strictly against collected evidence."""
    usable = [
        ev for ev in evidence_items if str(ev.get("exact_excerpt") or ev.get("statement") or "").strip()
    ]
    if not usable:
        return VerificationResult(
            claim_id=claim_id,
            original_claim=claim,
            verification_status="unverifiable",
            missing_evidence="No usable extracted source evidence is available.",
            numeric_consistency=True,
            temporal_consistency=True,
            rationale="Cannot verify claim because no readable source evidence was collected.",
        )

    clauses = decompose_claim(claim)
    supporting_ids: set[str] = set()
    contradicting_ids: set[str] = set()
    clause_results: list[DecomposedClauseResult] = []
    all_num_ok = True
    all_temp_ok = True

    # Prefer cited source items for support, but scan ALL items for contradictions.
    # NEVER silently fall back to unrelated sources when an explicit cited_source_url has no evidence!
    missing_cited_source = False
    if cited_source_url:
        cited_items = [
            ev
            for ev in usable
            if cited_source_url in {
                str(ev.get("source_url", "")),
                str(ev.get("final_url", "")),
                str(ev.get("canonical_url", "")),
            }
        ]
        if not cited_items:
            missing_cited_source = True
    else:
        cited_items = usable

    for clause in clauses:
        matched_ids: list[str] = []
        clause_mismatches: list[str] = []
        clause_contradicted = False
        clause_num_ok = True
        clause_temp_ok = True
        clause_overstated = False
        clause_overstatement_notes: list[str] = []

        # Check all evidence for contradictions first
        for ev in usable:
            ev_id = str(ev.get("evidence_id") or "")
            ev_text = f"{ev.get('statement', '')} {ev.get('exact_excerpt', '')}".strip()
            if are_claims_contradictory(clause, ev_text):
                clause_contradicted = True
                c_num_ok, c_temp_ok, c_mm = check_numeric_and_temporal_consistency(clause, ev_text)
                if not c_num_ok:
                    clause_num_ok = False
                    clause_mismatches.extend(c_mm)
                if not c_temp_ok:
                    clause_temp_ok = False
                    clause_mismatches.extend(c_mm)
                if ev_id:
                    contradicting_ids.add(ev_id)

        # Check cited evidence for direct support AND semantic overstatement guards
        for ev in cited_items:
            ev_id = str(ev.get("evidence_id") or "")
            ev_text = f"{ev.get('statement', '')} {ev.get('exact_excerpt', '')}".strip()
            matched, num_ok, temp_ok, mm = _clause_supported_by_text(clause, ev_text)
            if not num_ok:
                clause_num_ok = False
                clause_mismatches.extend(mm)
            if not temp_ok:
                clause_temp_ok = False
                clause_mismatches.extend(mm)

            # Fail closed on semantic overstatement (hedging dropped, correlation->causation, conditional->universal)
            c_toks = content_tokens(clause)
            e_toks = content_tokens(ev_text)
            shared_topic = bool(c_toks and e_toks and (len(c_toks & e_toks) / min(len(c_toks), len(e_toks))) >= 0.40)
            if shared_topic:
                if has_hedging(ev_text) and not has_hedging(clause):
                    clause_overstated = True
                    clause_overstatement_notes.append(
                        "Evidence is hedged/tentative while claim asserts certainty."
                    )
                if has_causality(clause) and has_correlation(ev_text) and not has_causality(ev_text):
                    clause_overstated = True
                    clause_overstatement_notes.append(
                        "Evidence states correlation/association while claim asserts causation."
                    )
                if has_conditional_scope(ev_text) and (
                    has_universal_scope(clause) or not has_conditional_scope(clause)
                ):
                    clause_overstated = True
                    clause_overstatement_notes.append(
                        "Evidence carries a conditional restriction omitted or universalized by claim."
                    )

            if (
                matched
                and num_ok
                and temp_ok
                and not clause_overstated
                and _is_excerpt_verified(ev)
                and ev_id
            ):
                matched_ids.append(ev_id)
                supporting_ids.add(ev_id)

        if matched_ids and not clause_contradicted and not clause_overstated:
            c_status: VerificationStatus = "supported"
        elif clause_contradicted:
            if not clause_num_ok:
                all_num_ok = False
            if not clause_temp_ok:
                all_temp_ok = False
            c_status = "contradicted"
        elif clause_overstated:
            clause_mismatches.extend(clause_overstatement_notes)
            # Conditional-omitted / universalized claim fails closed as unsupported;
            # hedging/causation overstatement fails closed as unverifiable (never supported!)
            c_status = (
                "unsupported"
                if any("conditional restriction" in n for n in clause_overstatement_notes)
                else "unverifiable"
            )
        elif (not clause_num_ok) or (not clause_temp_ok):
            if not clause_num_ok:
                all_num_ok = False
            if not clause_temp_ok:
                all_temp_ok = False
            c_status = "unsupported"
        else:
            c_status = "unsupported"

        clause_results.append(
            DecomposedClauseResult(
                clause=clause,
                status=c_status,
                matched_evidence_ids=matched_ids,
                mismatches=list(dict.fromkeys(clause_mismatches)),
            )
        )

    statuses = [c.status for c in clause_results]
    supported_count = sum(1 for s in statuses if s == "supported")
    contradicted_count = sum(1 for s in statuses if s == "contradicted")
    unverifiable_count = sum(1 for s in statuses if s == "unverifiable")

    final_status: VerificationStatus
    missing: str | None = None
    if contradicted_count > 0:
        final_status = "contradicted"
        missing = "Conflicting source evidence detected."
    elif missing_cited_source:
        final_status = "unsupported"
        missing = f"Cited source URL '{cited_source_url}' has no matching extracted evidence items."
    elif supported_count == len(statuses):
        final_status = "supported"
    elif supported_count > 0:
        final_status = "partially_supported"
        missing_clauses = [c.clause for c in clause_results if c.status != "supported"]
        missing = f"Unsupported/unverified clause(s): {'; '.join(missing_clauses)}"
    elif unverifiable_count > 0:
        final_status = "unverifiable"
        missing = "; ".join(
            dict.fromkeys(m for c in clause_results for m in c.mismatches)
        ) or "Claim overstates hedged or correlational evidence and cannot be verified as stated."
    else:
        final_status = "unsupported"
        missing = "Cited evidence does not support the claim wording, figures, or version/date."

    rationale = (
        f"Verified {supported_count}/{len(statuses)} clause(s) against {len(cited_items)} cited evidence item(s); "
        f"contradictions={len(contradicting_ids)}, numeric_ok={all_num_ok}, temporal_ok={all_temp_ok}."
    )
    return VerificationResult(
        claim_id=claim_id,
        original_claim=claim,
        decomposed_claims=clause_results,
        verification_status=final_status,
        supporting_evidence_ids=sorted(supporting_ids),
        contradicting_evidence_ids=sorted(contradicting_ids),
        missing_evidence=missing,
        numeric_consistency=all_num_ok,
        temporal_consistency=all_temp_ok,
        rationale=rationale,
    )


# ---------------------------------------------------------------------------
# 6. Deterministic Confidence Calibration
# ---------------------------------------------------------------------------


def classify_confidence(score: float) -> ConfidenceLevel:
    """Exact approved classification thresholds."""
    if score >= 0.80:
        return "high"
    if score >= 0.55:
        return "medium"
    if score >= 0.30:
        return "low"
    return "insufficient"


def calibrate_confidence(
    *,
    findings: Sequence[dict[str, Any]],
    verification_results: Sequence[VerificationResult],
    sources: Sequence[dict[str, Any]],
    subquestions_count: int = 0,
    unanswered_subquestions: int = 0,
    contradictions_count: int = 0,
    extraction_failures_count: int = 0,
    truncated_sources_count: int = 0,
    requires_freshness: bool = False,
    temporal_intent: str = "evergreen",
    reference_date: date | None = None,
) -> ConfidenceBreakdown:
    """Compute a strictly deterministic, explainable confidence score & level.

    Uses zero randomness, zero current clock, and zero opaque LLM numeric overrides.
    """
    total_claims = len(verification_results)
    if total_claims == 0 and not findings:
        return ConfidenceBreakdown(
            score=0.10,
            level="insufficient",
            components={"base_support": 0.0, "source_corroboration": 0.0, "source_quality": 0.0},
            penalties={"no_evidence": 0.90},
            independent_domains=0,
            explanation="Insufficient: no verified findings or usable source evidence collected.",
        )

    supported = sum(1 for v in verification_results if v.verification_status == "supported")
    partial = sum(1 for v in verification_results if v.verification_status == "partially_supported")
    unsupported = sum(1 for v in verification_results if v.verification_status == "unsupported")
    contradicted = sum(1 for v in verification_results if v.verification_status == "contradicted")
    unverifiable = sum(1 for v in verification_results if v.verification_status == "unverifiable")

    # Count unique canonical URLs, unique hostnames, and unique PSL registrable domains.
    # Registrable domains (eTLD+1) are used as a domain-level independence proxy (NOT proof
    # of distinct publishers/organizations). Duplicate URLs and same-domain subdomains never
    # inflate corroboration.
    unique_urls: set[str] = set()
    hostnames: set[str] = set()
    registrable_domains: set[str] = set()
    for f in findings:
        urls = list(f.get("supporting_source_urls") or [])
        if f.get("source_url"):
            urls.append(str(f["source_url"]))
        for u in urls:
            raw_u = str(u).strip()
            if not raw_u:
                continue
            try:
                unique_urls.add(canonicalize_url(raw_u))
            except Exception:
                unique_urls.add(raw_u)
            h = extract_domain(raw_u)
            if h:
                hostnames.add(h)
            reg = extract_registrable_domain(raw_u)
            if reg:
                registrable_domains.add(reg)
    unique_source_urls = len(unique_urls)
    unique_hostnames = len(hostnames)
    unique_registrable_domains = len(registrable_domains)
    independent_domains = unique_registrable_domains

    # Components
    denom = max(1, total_claims)
    support_ratio = (supported * 1.0 + partial * 0.5) / denom
    base_support = round(support_ratio * 0.60, 4)

    corroboration = round(min(independent_domains, 3) / 3 * 0.25, 4)
    avg_quality = (
        sum(float(s.get("quality_score", 0.4)) for s in sources) / len(sources) if sources else 0.3
    )
    quality_comp = round(min(1.0, max(0.0, avg_quality)) * 0.15, 4)

    raw_score = base_support + corroboration + quality_comp

    # Mandatory penalties
    penalties: dict[str, float] = {}
    if independent_domains <= 1:
        penalties["single_source"] = 0.18
    if contradicted > 0 or contradictions_count > 0:
        penalties["contradictions"] = round(min(0.40, 0.22 * max(contradicted, 1)), 4)
    if unsupported > 0:
        penalties["unsupported_claims"] = round(min(0.35, 0.12 * unsupported), 4)
    if partial > 0:
        penalties["partial_support"] = round(min(0.25, 0.08 * partial), 4)
    if unverifiable > 0:
        penalties["unverifiable_claims"] = round(min(0.30, 0.12 * unverifiable), 4)

    num_temp_failures = sum(
        1 for v in verification_results if (not v.numeric_consistency) or (not v.temporal_consistency)
    )
    if num_temp_failures > 0:
        penalties["numeric_or_temporal_mismatch"] = round(min(0.35, 0.15 * num_temp_failures), 4)

    if subquestions_count > 0 and unanswered_subquestions > 0:
        ratio = min(1.0, unanswered_subquestions / subquestions_count)
        penalties["unanswered_subquestions"] = round(0.15 * ratio, 4)

    if extraction_failures_count > 0 or truncated_sources_count > 0:
        penalties["incomplete_extraction"] = 0.08

    all_stale_for_time_sensitive = False
    effective_intent = temporal_intent if temporal_intent != "evergreen" else ("recent" if requires_freshness else "evergreen")
    if effective_intent in {"current", "recent"} and sources:
        freshness_evals = [
            evaluate_source_freshness(
                s.get("published_date"),
                reference_date=reference_date,
                temporal_intent=effective_intent,
            )
            for s in sources
        ]
        fresh_n = sum(1 for fe in freshness_evals if fe["status"] == "fresh")
        stale_n = sum(1 for fe in freshness_evals if fe["status"] == "stale")
        future_n = sum(1 for fe in freshness_evals if fe["status"] == "future_date")
        unknown_n = sum(1 for fe in freshness_evals if fe["status"] in {"unknown", "invalid"})
        if (stale_n > 0 or future_n > 0) and fresh_n == 0:
            penalties["stale_sources"] = 0.22
            all_stale_for_time_sensitive = True
        elif (stale_n > 0 or future_n > 0) and fresh_n > 0:
            bad_n = stale_n + future_n
            penalties["mixed_freshness"] = round(0.12 * (bad_n / (fresh_n + bad_n)), 4)
        elif unknown_n == len(sources):
            penalties["missing_publication_dates"] = 0.08

    score = max(0.0, min(1.0, raw_score - sum(penalties.values())))

    # Hard safety caps so unsupported/contradicted/single-source/all-stale research can NEVER be HIGH
    if supported == 0 and partial == 0:
        score = min(score, 0.25)
    elif contradicted > 0 or contradictions_count > 0:
        score = min(score, 0.64)
    elif all_stale_for_time_sensitive:
        score = min(score, 0.69)
    elif independent_domains <= 1:
        score = min(score, 0.74)
    elif unsupported > 0 or partial > 0:
        score = min(score, 0.78)

    score = round(score, 2)
    level = classify_confidence(score)
    explanation = (
        f"{level.upper()} ({score:.2f}): support={supported}/{denom} full, {partial} partial, "
        f"{unsupported} unsupported, {contradicted} contradicted across "
        f"{unique_registrable_domains} registrable domain(s) "
        f"({unique_hostnames} hostname(s), {unique_source_urls} unique URL(s); "
        "domain-level proxy, not verified publisher independence)."
    )
    return ConfidenceBreakdown(
        score=score,
        level=level,
        components={
            "base_support": base_support,
            "source_corroboration": corroboration,
            "source_quality": quality_comp,
        },
        penalties=penalties,
        independent_domains=independent_domains,
        unique_source_urls=unique_source_urls,
        unique_hostnames=unique_hostnames,
        unique_registrable_domains=unique_registrable_domains,
        total_claims=total_claims,
        supported_claims=supported,
        partial_claims=partial,
        unsupported_claims=unsupported,
        contradicted_claims=contradicted,
        unverifiable_claims=unverifiable,
        explanation=explanation,
    )


# ---------------------------------------------------------------------------
# 7. Wave 4.7 Helpers: Chunk Selection, Freshness, Syndication & Prose Validation
# ---------------------------------------------------------------------------


def select_relevant_chunks(
    chunks: list[SourceChunk],
    query: str,
    *,
    max_chunks: int = 4,
) -> tuple[list[SourceChunk], bool]:
    """Select up to `max_chunks` keeping chunk 0 (intro), optional last chunk (conclusion), + top query-overlap chunks.

    Restores original deterministic document order. Returns `(selected, was_truncated)`.
    """
    cap = max(1, max_chunks)
    if len(chunks) <= cap:
        return list(chunks), False
    q_toks = content_tokens(query)
    if not q_toks:
        return list(chunks[:cap]), True

    selected_indices: set[int] = {0}
    last_idx = len(chunks) - 1
    scored = sorted(
        ((len(q_toks & content_tokens(c.text)), -idx, idx) for idx, c in enumerate(chunks) if idx != 0),
        reverse=True,
    )
    for _score, _neg_idx, idx in scored:
        if len(selected_indices) >= cap:
            break
        selected_indices.add(idx)
    # Preserve conclusion/last chunk when room remains and last chunk is substantive
    if cap >= 3 and last_idx not in selected_indices and len(content_tokens(chunks[last_idx].text)) >= 5:
        drop_candidates = [i for i in selected_indices if i != 0]
        if drop_candidates:
            worst = min(drop_candidates, key=lambda i: len(q_toks & content_tokens(chunks[i].text)))
            if len(q_toks & content_tokens(chunks[worst].text)) == 0:
                selected_indices.remove(worst)
                selected_indices.add(last_idx)
    return [chunks[i] for i in sorted(selected_indices)], True


_FA_CURRENT_RE = re.compile(r"(?:جدیدترین|امروز|در\s+حال\s+حاضر|فعلی|آخرین\s+نسخه|همین\s+الان)")
_FA_RECENT_RE = re.compile(r"(?:اخیر|امسال|این\s+سال|اخیراً)")
_FA_HIST_RE = re.compile(r"(?:تاریخی|تاریخچه|قدیمی|در\s+سال|گذشته)")
_EN_CURRENT_RE = re.compile(r"\b(?:latest|current|currently|today|yesterday|now|right now)\b", re.IGNORECASE)
_EN_RECENT_RE = re.compile(r"\b(?:recent|recently|this year|202[4-9])\b", re.IGNORECASE)
_EN_HIST_RE = re.compile(r"\b(?:history|historical|originally|in\s+19\d{2}|in\s+20[01]\d)\b", re.IGNORECASE)


def detect_temporal_intent(question: str) -> Literal["current", "recent", "historical", "version_specific", "evergreen"]:
    """Detect temporal research intent across Persian and English questions.

    Preserves version-specific and historical distinctions instead of labeling every
    occurrence of 'new' / 'جدید' as a request for current information.
    """
    q = normalize_digits(question or "")
    if _EN_HIST_RE.search(q) or _FA_HIST_RE.search(q):
        return "historical"
    if _EN_CURRENT_RE.search(q) or _FA_CURRENT_RE.search(q):
        return "current"
    if _EN_RECENT_RE.search(q) or _FA_RECENT_RE.search(q):
        return "recent"
    if extract_versions(q):
        return "version_specific"
    return "evergreen"


def evaluate_source_freshness(
    published_date: str | None,
    *,
    reference_date: date | None = None,
    temporal_intent: str = "evergreen",
    recent_max_days: int = 365,
    current_max_days: int = 180,
) -> dict[str, Any]:
    """Evaluate actual publication-date age without equating retrieval time with publication time."""
    if not published_date or not isinstance(published_date, str):
        return {"status": "unknown", "age_days": None, "fresh": None}
    raw = published_date.strip()
    try:
        if re.match(r"^\d{4}-\d{2}-\d{2}$", raw):
            pub = datetime.strptime(raw, "%Y-%m-%d").date()
        else:
            pub = datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
    except ValueError:
        return {"status": "invalid", "age_days": None, "fresh": None}

    ref = reference_date or datetime.now(UTC).date()
    age_days = (ref - pub).days
    if age_days < 0:
        return {"status": "future_date", "age_days": age_days, "fresh": False}
    if temporal_intent in {"historical", "evergreen", "version_specific"}:
        return {"status": "not_time_sensitive", "age_days": age_days, "fresh": True}
    limit = current_max_days if temporal_intent == "current" else recent_max_days
    is_fresh = age_days <= limit
    return {
        "status": "fresh" if is_fresh else "stale",
        "age_days": age_days,
        "fresh": is_fresh,
        "threshold_days": limit,
    }


def detect_syndicated_sources(sources: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Conservative syndication / near-duplicate content detector across distinct domains.

    Never invents publisher ownership relationships. Marks true publisher independence as `unknown`.
    """
    items: list[tuple[str, str, set[str]]] = []
    for s in sources:
        url = str(s.get("canonical_url") or s.get("url") or "")
        dom = extract_registrable_domain(url) if url else ""
        text = str(s.get("extracted_content") or s.get("snippet") or "")
        toks = content_tokens(text)
        if url and len(toks) >= 20:
            items.append((url, dom, toks))

    pairs: list[dict[str, Any]] = []
    parent: dict[str, str] = {u: u for u, _, _ in items}

    def _find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(items)):
        u1, d1, t1 = items[i]
        for j in range(i + 1, len(items)):
            u2, d2, t2 = items[j]
            if d1 and d2 and d1 == d2:
                continue
            sim = _jaccard(t1, t2)
            if sim >= 0.85:
                pairs.append(
                    {"source_a": u1, "source_b": u2, "similarity": round(sim, 2)}
                )
                ra, rb = _find(u1), _find(u2)
                if ra != rb:
                    parent[rb] = ra

    groups = len({_find(u) for u, _, _ in items}) if items else len(sources)
    return {
        "potential_syndication_pairs": pairs,
        "syndication_detected": bool(pairs),
        "estimated_independent_content_groups": groups,
        "publisher_independence": "unknown",
        "note": "eTLD+1 and lexical overlap are proxies; true publisher ownership independence is unknown.",
    }


_URL_IN_PROSE_RE = re.compile(r"https?://[^\s)\]>\"']+")


_QUALITATIVE_OVERCLAIM_RE = re.compile(
    r"(?:\b(?:more\s+reliable|less\s+reliable|more\s+secure|faster\s+than|slower\s+than|significantly\s+improves?|improves?\s+significantly|degrades?\s+significantly|suitable\s+for\s+enterprise|superior\s+to|always\s+better|never\s+fails?|guarantees?|guaranteed|completely\s+eliminates?|causes?|proves?)\b|قابل\s+اعتمادتر|امن[\u200c ]?تر|سریع[\u200c ]?تر\s+از|به[\u200c ]?طور\s+قابل\s+توجهی\s+بهبود|مناسب\s+سازمانی|تضمینی|همیشه\s+بهتر|باعث\s+می[\u200c ]?شود)",
    re.IGNORECASE,
)

_CLAIM_TRACE_STATUSES: tuple[str, ...] = (
    "supported",
    "partially_supported",
    "unsupported",
    "unverifiable",
    "contradicted",
    "citation_invalid",
    "numeric_mismatch",
    "temporal_mismatch",
    "insufficient_attribution",
)
_MAX_SYNTHESIS_TRACE_CLAIMS = 40


def _is_excerpt_verified(record: Any) -> bool:
    """Fail-closed check: ONLY explicit boolean True qualifies evidence as verified."""
    if not isinstance(record, dict):
        return False
    return record.get("excerpt_verified") is True


def _empty_status_counts() -> dict[str, int]:
    counts: dict[str, int] = {"total": 0}
    for s in _CLAIM_TRACE_STATUSES:
        counts[s] = 0
    return counts


def validate_synthesis_prose(
    *,
    executive_summary: str,
    synthesis_notes: str,
    key_takeaways: Sequence[str],
    sources: Sequence[dict[str, Any]],
    evidence_items: Sequence[dict[str, Any]],
    findings: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """Claim-Level Evidence Attribution V2 (deterministic, fail-closed, evidence-specific).

    Decomposes executive_summary, synthesis_notes, and key_takeaways into individual
    traceable statements and validates every claim ONLY against compatible candidate
    evidence items — NEVER against a global merged numeric/date corpus.
    """
    combined = "\n".join([executive_summary, synthesis_notes, *key_takeaways]).strip()
    if not combined:
        return {
            "status": "empty",
            "verification_method": "claim_local_deterministic_v2",
            "validated_urls": [],
            "fabricated_urls": [],
            "unvalidated_numbers": [],
            "unit_mismatch_warnings": [],
            "unvalidated_dates": [],
            "qualitative_warnings": [],
            "status_counts": _empty_status_counts(),
            "claims_trace": [],
            "warnings": [],
            "total_claims_detected": 0,
            "claims_validated_count": 0,
            "claims_omitted_count": 0,
            "claims_requiring_review_count": 0,
            "validation_limit": _MAX_SYNTHESIS_TRACE_CLAIMS,
            "validation_truncated": False,
            "validation_complete": True,
            "truncated_claims_count": 0,
        }

    known_urls: set[str] = set()
    for s in sources:
        for k in ("url", "canonical_url", "final_url"):
            raw_u = str(s.get(k) or "").strip()
            if raw_u:
                known_urls.add(raw_u.rstrip(".,;:"))
                with contextlib.suppress(Exception):
                    known_urls.add(canonicalize_url(raw_u))

    found_urls = list(dict.fromkeys(u.rstrip(".,;:") for u in _URL_IN_PROSE_RE.findall(combined)))
    validated_urls: list[str] = []
    fabricated_urls: list[str] = []
    for u in found_urls:
        canon_u = u
        with contextlib.suppress(Exception):
            canon_u = canonicalize_url(u)
        if u in known_urls or canon_u in known_urls:
            validated_urls.append(u)
        else:
            fabricated_urls.append(u)

    # Index actual evidence records individually (fail-closed on malformed records & excerpt_verified)
    ev_records: list[dict[str, Any]] = []
    for e in evidence_items:
        if not isinstance(e, dict):
            continue
        eid = str(e.get("evidence_id") or "").strip()
        etxt = f"{e.get('exact_excerpt') or ''} {e.get('statement') or ''}".strip()
        if not eid or not etxt:
            continue
        url_keys: set[str] = set()
        raw_src_u = str(e.get("source_url") or e.get("canonical_url") or "").strip()
        for uk in ("source_url", "canonical_url", "final_url"):
            uv = str(e.get(uk) or "").strip()
            if uv:
                url_keys.add(uv.rstrip(".,;:"))
                with contextlib.suppress(Exception):
                    url_keys.add(canonicalize_url(uv))
        pub_d = str(e.get("published_date") or "").strip()
        full_text = f"{etxt} {pub_d}".strip()
        ev_records.append(
            {
                "evidence_id": eid,
                "source_url": raw_src_u,
                "url_keys": url_keys,
                "text": etxt,
                "full_text": full_text,
                "tokens": content_tokens(etxt),
                "nums": set(extract_numbers_and_units(full_text)),
                "dates": set(extract_dates_and_years(full_text)),
                "excerpt_verified": _is_excerpt_verified(e),
            }
        )

    # Build individual sentences without dropping ordinary factual or qualitative prose
    raw_sentences = [
        s.strip()
        for s in re.split(r"(?<=[.!?؟])\s+|\n+", combined)
        if len(s.strip()) >= 8 and not s.strip().startswith("#")
    ]
    truncated_claims_count = max(0, len(raw_sentences) - _MAX_SYNTHESIS_TRACE_CLAIMS)
    sentences = raw_sentences[:_MAX_SYNTHESIS_TRACE_CLAIMS]

    status_counts = _empty_status_counts()
    claims_trace: list[dict[str, Any]] = []
    unvalidated_numbers: list[str] = []
    unit_mismatch_warnings: list[str] = []
    unvalidated_dates: list[str] = []
    qualitative_warnings: list[str] = []
    seen_num_lbl: set[str] = set()
    seen_date_lbl: set[str] = set()

    for idx, sent in enumerate(sentences, start=1):
        sent_urls = [u.rstrip(".,;:") for u in _URL_IN_PROSE_RE.findall(sent)]
        sent_url_keys: set[str] = set()
        for su in sent_urls:
            sent_url_keys.add(su)
            with contextlib.suppress(Exception):
                sent_url_keys.add(canonicalize_url(su))
        sent_bad_urls = [u for u in sent_urls if u in fabricated_urls]
        sent_no_urls = _URL_IN_PROSE_RE.sub(" ", sent)
        sent_toks = content_tokens(sent_no_urls)
        sent_dates = extract_dates_and_years(sent_no_urls)
        sent_nums = [
            (v, u)
            for v, u in extract_numbers_and_units(sent_no_urls)
            if (u or len(v) > 1) and v not in sent_dates
        ]
        is_qual_overclaim = bool(_QUALITATIVE_OVERCLAIM_RE.search(sent_no_urls))

        # Select candidate evidence records strictly by explicit citation OR topic/scope match
        if sent_url_keys and not sent_bad_urls:
            candidates = [rec for rec in ev_records if rec["url_keys"] & sent_url_keys]
            explicit_citation = True
        else:
            candidates = [
                rec
                for rec in ev_records
                if sent_toks
                and rec["tokens"]
                and (len(sent_toks & rec["tokens"]) / max(1, len(sent_toks))) >= 0.35
                and classify_claim_pair_conflict(sent, rec["text"]) != "scope_different"
            ]
            explicit_citation = False

        considered_ids = [r["evidence_id"] for r in candidates[:5]]
        supporting_ids: list[str] = []
        contradicting_ids: list[str] = []
        associated_urls: list[str] = []
        claim_num_mismatches: list[str] = []
        claim_temp_mismatches: list[str] = []
        has_topic_overlap = False
        all_candidates_unverified_quote = bool(candidates) and not any(r["excerpt_verified"] for r in candidates)
        causal_overclaim = False
        sub_clauses = decompose_claim(sent_no_urls)
        partial_compound = False

        for rec in candidates:
            overlap = (
                len(sent_toks & rec["tokens"]) / max(1, len(sent_toks))
                if sent_toks and rec["tokens"]
                else 0.0
            )
            if overlap >= 0.35:
                has_topic_overlap = True
            pair_status = classify_claim_pair_conflict(sent_no_urls, rec["text"])
            if pair_status == "scope_different":
                continue

            num_ok, temp_ok, mm = check_numeric_and_temporal_consistency(sent_no_urls, rec["full_text"])
            if not num_ok:
                for m in mm:
                    if m not in claim_num_mismatches:
                        claim_num_mismatches.append(m)
            if not temp_ok:
                for m in mm:
                    if ("Date" in m or "Year" in m or "Version" in m) and m not in claim_temp_mismatches:
                        claim_temp_mismatches.append(m)

            if pair_status == "contradiction":
                contradicting_ids.append(rec["evidence_id"])
                if rec["source_url"] and rec["source_url"] not in associated_urls:
                    associated_urls.append(rec["source_url"])
                continue

            if has_causality(sent_no_urls) and has_correlation(rec["text"]) and not has_causality(rec["text"]):
                causal_overclaim = True
                continue

            if (
                overlap >= 0.45
                and num_ok
                and temp_ok
                and rec["excerpt_verified"]
                and not (is_qual_overclaim and overlap < 0.70)
            ):
                if len(sub_clauses) > 1:
                    # Verify every sub-clause of a compound claim is actually covered
                    all_clauses_covered = all(
                        (
                            content_tokens(cl)
                            and rec["tokens"]
                            and (len(content_tokens(cl) & rec["tokens"]) / max(1, len(content_tokens(cl)))) >= 0.45
                        )
                        for cl in sub_clauses
                    )
                    if not all_clauses_covered:
                        partial_compound = True
                supporting_ids.append(rec["evidence_id"])
                if rec["source_url"] and rec["source_url"] not in associated_urls:
                    associated_urls.append(rec["source_url"])

        # Track claim-local numeric/unit/date warnings (never global corpus suppression!)
        if sent_nums and not supporting_ids:
            for val, unit in sent_nums:
                lbl = f"{val}{unit}"
                if lbl not in seen_num_lbl:
                    seen_num_lbl.add(lbl)
                    unvalidated_numbers.append(lbl)
            for m in claim_num_mismatches:
                if ("Unit mismatch" in m or "Numeric/unit mismatch" in m) and m not in unit_mismatch_warnings:
                    unit_mismatch_warnings.append(m)
        if sent_dates and not supporting_ids:
            for d in sent_dates:
                if d not in seen_date_lbl:
                    seen_date_lbl.add(d)
                    unvalidated_dates.append(d)

        # Conservative status assignment
        if sent_bad_urls:
            c_status = "citation_invalid"
            explanation = f"Cited URL(s) not present in collected sources: {', '.join(sent_bad_urls[:2])}."
        elif contradicting_ids:
            c_status = "contradicted"
            explanation = f"Contradicted by compatible evidence record(s): {', '.join(contradicting_ids[:3])}."
        elif supporting_ids:
            if partial_compound:
                c_status = "partially_supported"
                explanation = "Compound claim is only partially covered by matched evidence; remaining clause(s) require verification."
            elif claim_num_mismatches or claim_temp_mismatches:
                c_status = "partially_supported"
                explanation = "Partially matched; some candidate evidence carried numeric/temporal differences."
            else:
                c_status = "supported"
                explanation = f"Matched {len(supporting_ids)} verified evidence record(s) directly."
        elif causal_overclaim:
            c_status = "unverifiable"
            qualitative_warnings.append(f"Causal claim overstates correlational evidence: {sent[:120]}")
            explanation = "Claim asserts causation while candidate evidence states correlation only."
        elif claim_num_mismatches or (sent_nums and candidates):
            c_status = "numeric_mismatch"
            explanation = (
                claim_num_mismatches[0]
                if claim_num_mismatches
                else "Numeric value(s) in claim could not be matched to compatible evidence."
            )
        elif claim_temp_mismatches or (sent_dates and candidates):
            c_status = "temporal_mismatch"
            explanation = (
                claim_temp_mismatches[0]
                if claim_temp_mismatches
                else "Date/year reference could not be matched to compatible evidence."
            )
        elif explicit_citation and (not candidates or not has_topic_overlap):
            c_status = "insufficient_attribution"
            explanation = "Cited source exists, but its extracted evidence does not substantively support this claim."
        elif is_qual_overclaim:
            c_status = "unverifiable"
            qualitative_warnings.append(f"Qualitative/causal claim lacks direct support: {sent[:120]}")
            explanation = "Qualitative, causal, or comparative assertion cannot be verified deterministically."
        elif all_candidates_unverified_quote and has_topic_overlap:
            c_status = "partially_supported"
            explanation = "Topic matches candidate evidence, but source excerpt was not verbatim-verified."
        elif sent_nums and not candidates:
            c_status = "numeric_mismatch"
            explanation = "Claim states numeric value(s) with no compatible supporting evidence record."
        elif sent_dates and not candidates:
            c_status = "temporal_mismatch"
            explanation = "Claim states date/year reference with no compatible supporting evidence record."
        else:
            c_status = "unsupported"
            explanation = "No compatible verified evidence record matched this statement."

        status_counts["total"] += 1
        status_counts[c_status] = status_counts.get(c_status, 0) + 1
        claims_trace.append(
            {
                "claim_id": _stable_id("pcl", str(idx), sent[:64]),
                "text": sent[:280],
                "status": c_status,
                "supporting_evidence_ids": supporting_ids[:5],
                "contradicting_evidence_ids": contradicting_ids[:5],
                "considered_evidence_ids": considered_ids,
                "cited_urls": sent_urls[:5],
                "associated_source_urls": associated_urls[:5],
                "numeric_mismatches": claim_num_mismatches[:5],
                "temporal_mismatches": claim_temp_mismatches[:5],
                "verification_method": "claim_local_deterministic_v2",
                "explanation": explanation,
            }
        )

    warnings: list[str] = []
    if fabricated_urls:
        warnings.append(f"Synthesis cited {len(fabricated_urls)} URL(s) not present in collected sources.")
    if unit_mismatch_warnings:
        warnings.append(f"Synthesis had {len(unit_mismatch_warnings)} numeric unit mismatch(es).")
    if unvalidated_numbers:
        warnings.append(
            f"Synthesis introduced {len(unvalidated_numbers)} numeric value(s) not matched to compatible evidence."
        )
    if unvalidated_dates:
        warnings.append(
            f"Synthesis cited {len(unvalidated_dates)} date/year reference(s) not matched to compatible evidence."
        )
    if qualitative_warnings:
        warnings.append(
            f"Synthesis contained {len(qualitative_warnings)} unverified qualitative/causal statement(s)."
        )
    if status_counts["insufficient_attribution"] > 0:
        warnings.append(
            f"{status_counts['insufficient_attribution']} claim(s) cited a valid URL without sufficient claim-level attribution."
        )
    if truncated_claims_count > 0:
        warnings.append(
            f"{truncated_claims_count} synthesis sentence(s) exceeded trace limit ({_MAX_SYNTHESIS_TRACE_CLAIMS})."
        )

    claims_requiring_review_count = (
        max(0, status_counts["total"] - status_counts["supported"]) + truncated_claims_count
    )
    status = "warnings" if warnings else "ok"
    return {
        "status": status,
        "verification_method": "claim_local_deterministic_v2",
        "validated_urls": validated_urls,
        "fabricated_urls": fabricated_urls,
        "unvalidated_numbers": unvalidated_numbers[:15],
        "unit_mismatch_warnings": unit_mismatch_warnings[:10],
        "unvalidated_dates": unvalidated_dates[:15],
        "qualitative_warnings": qualitative_warnings[:10],
        "status_counts": status_counts,
        "claims_trace": claims_trace,
        "warnings": warnings,
        "total_claims_detected": len(raw_sentences),
        "claims_validated_count": len(sentences),
        "claims_omitted_count": truncated_claims_count,
        "claims_requiring_review_count": claims_requiring_review_count,
        "validation_limit": _MAX_SYNTHESIS_TRACE_CLAIMS,
        "validation_truncated": truncated_claims_count > 0,
        "validation_complete": truncated_claims_count == 0,
        "truncated_claims_count": truncated_claims_count,
    }
