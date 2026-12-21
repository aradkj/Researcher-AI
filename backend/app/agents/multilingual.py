"""Lightweight, deterministic Persian/English language helpers and query metadata."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict

LanguageCode = Literal["fa", "en", "mixed", "unknown"]
LanguageConfidence = Literal["medium", "low", "none"]
QueryOrigin = Literal["original", "original_variant", "english_equivalent", "follow_up"]

# Unicode blocks & script-specific indicators
_ARABIC_SCRIPT_CHAR_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9._+-]*")
_ARABIC_SCRIPT_WORD_RE = re.compile(r"[\u0600-\u06FF\u200c]+")

# Characters distinctly used in Persian (rare/absent in standard Arabic orthography)
_PERSIAN_SPECIFIC_CHARS = frozenset("پچژگکیکی‌ی")  # p, ch, zh, g, Persian kaf/yeh, ZWNJ
_PERSIAN_UNIQUE_LETTERS = frozenset("پچژگک")
# Characters strongly associated with standard Arabic orthography (not Persian)
_ARABIC_UNIQUE_LETTERS = frozenset("ةىأإؤئ")

_PERSIAN_STOPWORDS = frozenset(
    {
        "است", "هست", "هستند", "بود", "شد", "می", "میشود", "می‌شود", "در", "به", "از", "با",
        "برای", "که", "این", "آن", "را", "یک", "یا", "و", "تا", "بر", "روی", "چگونه", "چیست",
        "چرا", "کدام", "مقایسه", "تفاوت", "کار", "کند", "می‌کند", "دارد", "دارند", "استفاده",
        "بررسی", "درباره", "بین", "هم", "نیز", "اما", "ولی", "اگر", "زیرا", "باید", "می‌تواند",
        "مناسب", "بهترین", "روش", "سیستم", "داده", "نسخه",
    }
)
_ARABIC_STOPWORDS = frozenset(
    {
        "في", "من", "على", "إلى", "الى", "هذا", "هذه", "التي", "الذي", "عن", "مع", "كان",
        "هو", "هي", "ما", "كيف", "لماذا", "أو", "بين", "عند", "ذلك", "تلك", "لقد", "قد",
    }
)
_ENGLISH_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "from", "into", "about", "what", "how", "why", "which",
        "are", "is", "was", "were", "does", "do", "that", "this", "their", "between", "under",
        "over", "in", "on", "of", "to", "at", "by", "as", "an", "or", "be", "vs", "versus",
        "using", "used", "use", "can", "will", "not", "compare", "comparison", "difference",
    }
)
# Common technical acronyms/tokens embedded inside Persian technical text
_TECH_ACRONYM_RE = re.compile(r"^[A-Z0-9][A-Z0-9._+-]{1,}$")


class QueryMetadata(BaseModel):
    """Validated metadata describing a planned or executed search query."""

    model_config = ConfigDict(extra="forbid")

    query: str
    language: LanguageCode = "unknown"
    origin: QueryOrigin = "original"
    subquestion: str = ""
    provider: str = ""
    outcome: Literal["pending", "ok", "empty", "error", "skipped"] = "pending"


def contains_persian_or_arabic_script(text: str) -> bool:
    """Return True if text contains Arabic/Persian Unicode script characters."""
    return bool(_ARABIC_SCRIPT_CHAR_RE.search(text or ""))


def detect_language(text: str) -> tuple[LanguageCode, LanguageConfidence, str]:
    """Deterministically classify text into `fa`, `en`, `mixed`, or `unknown`.

    Uses a lightweight script + lexical heuristic (NO heavyweight NLP model).
    Honesty guarantees:
    - Never reports `"high"` confidence because this is a heuristic classifier.
    - Does NOT classify all Arabic-script text as Persian: Arabic-marked text without
      Persian lexical/orthographic cues returns `"unknown"`.
    """
    sample = (text or "").strip()
    if not sample:
        return "unknown", "none", "script_and_lexical_heuristic"

    ar_script_words = _ARABIC_SCRIPT_WORD_RE.findall(sample)
    latin_words = [w for w in _LATIN_WORD_RE.findall(sample) if len(w) >= 2]

    # Separate Persian vs Arabic lexical/orthographic signals
    persian_letter_hits = sum(1 for ch in sample if ch in _PERSIAN_UNIQUE_LETTERS)
    persian_yeh = sample.count("ی")
    arabic_letter_hits = sum(1 for ch in sample if ch in _ARABIC_UNIQUE_LETTERS)
    norm_ar_tokens = {w.replace("\u200c", "") for w in ar_script_words}
    raw_ar_tokens = set(ar_script_words)
    persian_word_hits = sum(
        1
        for w in (raw_ar_tokens | norm_ar_tokens)
        if w in _PERSIAN_STOPWORDS or w.startswith("می‌") or w.startswith("می") and len(w) >= 5
    )
    arabic_word_hits = sum(1 for w in raw_ar_tokens if w in _ARABIC_STOPWORDS)

    has_persian_signal = (
        persian_letter_hits > 0
        or persian_yeh > 0
        or persian_word_hits > 0
    )
    looks_arabic_only = (
        len(ar_script_words) > 0
        and not has_persian_signal
        and (arabic_letter_hits > 0 or arabic_word_hits > 0)
    )

    if looks_arabic_only:
        return "unknown", "low", "script_and_lexical_heuristic"

    # Count substantive English words vs bare acronyms/version tokens (like WAL, 16, B-tree)
    en_stopword_hits = sum(1 for w in latin_words if w.lower() in _ENGLISH_STOPWORDS)
    non_acronym_latin = [
        w
        for w in latin_words
        if not _TECH_ACRONYM_RE.match(w) and not re.match(r"^[vV]?\d+(?:\.\d+)*$", w)
    ]
    en_word_count = len(latin_words)
    ar_word_count = len(ar_script_words)

    if ar_word_count == 0 and en_word_count == 0:
        return "unknown", "none", "script_and_lexical_heuristic"

    # Clearly non-Persian Arabic-script without enough cues -> unknown (avoid false `fa`)
    if ar_word_count > 0 and not has_persian_signal:
        if en_word_count >= 2 and en_stopword_hits >= 1:
            return "en", "low", "script_and_lexical_heuristic"
        return "unknown", "low", "script_and_lexical_heuristic"

    if ar_word_count > 0 and has_persian_signal:
        # Check for genuinely mixed Persian + English prose/technical content
        substantive_en = en_stopword_hits >= 1 or len(non_acronym_latin) >= 3
        if en_word_count >= 3 and substantive_en and (en_word_count / (ar_word_count + en_word_count)) >= 0.25:
            return "mixed", "medium", "script_and_lexical_heuristic"
        if persian_word_hits >= 1 or persian_letter_hits >= 1 or persian_yeh >= 2:
            return "fa", "medium", "script_and_lexical_heuristic"
        return "fa", "low", "script_and_lexical_heuristic"

    # Latin script only
    if en_stopword_hits >= 1 or len(non_acronym_latin) >= 2:
        return "en", "medium" if en_stopword_hits >= 1 else "low", "script_and_lexical_heuristic"
    if en_word_count >= 1:
        return "en", "low", "script_and_lexical_heuristic"
    return "unknown", "none", "script_and_lexical_heuristic"


def summarize_source_languages(sources: list[dict[str, object]]) -> tuple[dict[str, int], bool]:
    """Return `(counts_by_lang, english_only_flag)` for collected sources."""
    counts: dict[str, int] = {"fa": 0, "en": 0, "mixed": 0, "unknown": 0}
    for src in sources:
        lang = str(src.get("source_language") or "unknown")
        if lang not in counts:
            lang = "unknown"
        counts[lang] += 1
    english_only = counts["en"] > 0 and counts["fa"] == 0 and counts["mixed"] == 0
    return counts, english_only


def normalize_query_text(text: str) -> str:
    """Normalize whitespace for deterministic query identity and provenance comparisons."""
    return re.sub(r"\s+", " ", (text or "").strip())


def classify_query_origin(
    query: str,
    *,
    raw_question: str,
    question_language: LanguageCode | str,
    query_language: LanguageCode | str | None = None,
    is_follow_up: bool = False,
) -> QueryOrigin:
    """Deterministically classify query provenance. NEVER trusts LLM-supplied origin labels."""
    q_norm = normalize_query_text(query).lower()
    raw_norm = normalize_query_text(raw_question).lower()
    if q_norm and raw_norm and q_norm == raw_norm:
        return "original"
    if is_follow_up:
        return "follow_up"
    resolved_q_lang = query_language or detect_language(query)[0]
    if question_language in {"fa", "mixed"} and resolved_q_lang == "en":
        return "english_equivalent"
    return "original_variant"


def normalize_digits(text: str) -> str:
    """Convert Persian (۰-۹) and Arabic-Indic (٠-٩) digits to ASCII 0-9."""
    trans = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    return (text or "").translate(trans)


_PERSIAN_NEG_CHECK = frozenset(
    {
        "نیست", "نیستند", "نمی‌شود", "نمیشود", "نخواهد", "نمی‌کند", "نمیکند",
        "ندارد", "ندارند", "بدون", "عدم", "فاقد", "هرگز", "هیچ", "نبود", "نشده", "نه",
    }
)
_ENGLISH_NEG_CHECK = frozenset(
    {"not", "no", "never", "none", "neither", "cannot", "without", "lack", "lacks", "fails"}
)


def _has_question_negation(text: str) -> bool:
    norm = (text or "").replace("ي", "ی").replace("ك", "ک").lower()
    tokens = set(re.findall(r"[^\W_']+", norm, flags=re.UNICODE))
    norm_tokens = {t.replace("\u200c", "") for t in tokens}
    return bool((tokens & _ENGLISH_NEG_CHECK) or ((tokens | norm_tokens) & _PERSIAN_NEG_CHECK))


def validate_normalized_question(raw_question: str, normalized_question: str) -> tuple[str, list[str]]:
    """Verify LLM-rewritten question preserves polarity and critical numeric/version tokens.

    If negation flips or a version/year/numeric literal from `raw_question` is dropped,
    falls back deterministically to `raw_question` and returns structured warning messages.
    """
    raw = normalize_query_text(raw_question)
    norm = normalize_query_text(normalized_question)
    if not norm:
        return raw, ["Normalized question was empty; preserved original question."]

    warnings: list[str] = []
    if _has_question_negation(raw) != _has_question_negation(norm):
        warnings.append(
            "Question normalization altered negation polarity; reverted to original question."
        )

    raw_nums = set(re.findall(r"\b\d+(?:\.\d+)*\b", normalize_digits(raw)))
    norm_nums = set(re.findall(r"\b\d+(?:\.\d+)*\b", normalize_digits(norm)))
    dropped_nums = sorted(raw_nums - norm_nums)
    if dropped_nums:
        warnings.append(
            f"Question normalization dropped numeric/version constraint(s) {dropped_nums}; reverted to original question."
        )

    if warnings:
        return raw, warnings
    return norm, []


def dedupe_query_metadata(entries: list[QueryMetadata], *, max_queries: int) -> list[QueryMetadata]:
    """Deduplicate query metadata entries case-insensitively while enforcing `max_queries`."""
    deduped: list[QueryMetadata] = []
    seen: set[str] = set()
    for entry in entries:
        q = normalize_query_text(entry.query)
        if not q:
            continue
        key = q.lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(entry.model_copy(update={"query": q}))
        if len(deduped) >= max_queries:
            break
    return deduped
