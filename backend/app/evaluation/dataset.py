"""Controlled Phase 9.1 evaluation dataset (English & Persian + structured output checks)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True, slots=True)
class EvaluationCase:
    """Reproducible research evaluation scenario with explicit pre-defined criteria."""

    case_id: str
    category: str
    language: Literal["en", "fa"]
    title: str
    question: str
    expected_criteria: tuple[str, ...]
    expect_insufficient_evidence: bool = False
    mock_sources: list[dict[str, str]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class StructuredOutputCase:
    """Deterministic prompt case testing JSON mode, schema compliance & language preservation."""

    case_id: str
    language: Literal["en", "fa"]
    schema_name: Literal["QuestionAnalysisOutput", "ExtractionOutput", "SynthesisOutput"]
    prompt: str
    required_non_empty_fields: tuple[str, ...]
    expected_language_marker: str | None = None


STRUCTURED_OUTPUT_CASES: tuple[StructuredOutputCase, ...] = (
    StructuredOutputCase(
        case_id="so-en-analysis",
        language="en",
        schema_name="QuestionAnalysisOutput",
        prompt=(
            "Analyze the research question and return ONLY JSON matching "
            "{title, normalized_question, objective, key_concepts, subquestions}. "
            "Question: How does PostgreSQL MVCC handle concurrent reads and writes?"
        ),
        required_non_empty_fields=("title", "normalized_question", "objective", "subquestions"),
    ),
    StructuredOutputCase(
        case_id="so-fa-analysis",
        language="fa",
        schema_name="QuestionAnalysisOutput",
        prompt=(
            "سوال پژوهش زیر را تحلیل کن و فقط JSON مطابق کلیدهای "
            "{title, normalized_question, objective, key_concepts, subquestions} برگردان. "
            "محتوای فیلدها باید به زبان فارسی باشد و عبارت سوال اصلی حفظ شود. "
            "سوال: تفاوت معماری REST و GraphQL در سیستم‌های وب چیست؟"
        ),
        required_non_empty_fields=("title", "normalized_question", "objective", "subquestions"),
        expected_language_marker="fa",
    ),
    StructuredOutputCase(
        case_id="so-en-extraction",
        language="en",
        schema_name="ExtractionOutput",
        prompt=(
            "Extract grounded findings strictly from the source below and return ONLY JSON "
            "{findings: [{subquestion, claim, evidence_excerpt, source_url, claim_type, confidence}], "
            "source_summaries: {<url>: <summary>}}. "
            "Source URL: https://example.org/sqlite-wal | Text: "
            "\"SQLite WAL mode allows concurrent readers with a single writer by appending changes "
            "to a separate write-ahead log file rather than overwriting the main database directly.\""
        ),
        required_non_empty_fields=("findings",),
    ),
    StructuredOutputCase(
        case_id="so-fa-synthesis",
        language="fa",
        schema_name="SynthesisOutput",
        prompt=(
            "بر اساس یافته زیر یک جمع‌بندی کوتاه فقط در قالب JSON مطابق کلیدهای "
            "{executive_summary, synthesis_notes, key_takeaways} به زبان فارسی تولید کن. "
            "یافته: FastAPI از تایپ‌هینت‌های پایتون و Pydantic برای اعتبارسنجی خودکار ورودی‌ها استفاده می‌کند."
        ),
        required_non_empty_fields=("executive_summary", "key_takeaways"),
        expected_language_marker="fa",
    ),
)


EVALUATION_DATASET: tuple[EvaluationCase, ...] = (
    EvaluationCase(
        case_id="en-factual-established",
        category="english_factual",
        language="en",
        title="Phase 9.1 EN Factual — SQLite WAL Mode",
        question="How does SQLite WAL mode improve read/write concurrency compared to rollback journaling?",
        expected_criteria=(
            "Collects relevant technical sources (e.g., sqlite.org)",
            "Cites verbatim excerpts supporting reader/writer concurrency",
            "Distinguishes verified facts from unsupported claims",
        ),
        mock_sources=[
            {
                "url": "https://sqlite.org/wal.html",
                "title": "Write-Ahead Logging",
                "text": "WAL provides significantly more concurrency as readers do not block writers and a writer does not block readers.",
            }
        ],
    ),
    EvaluationCase(
        case_id="fa-factual-established",
        category="persian_factual",
        language="fa",
        title="Phase 9.1 FA Factual — معماری REST و GraphQL",
        question="تفاوت اصلی معماری REST و GraphQL در دریافت داده‌ها و مدیریت درخواست‌های سمت کلاینت چیست؟",
        expected_criteria=(
            "Preserves original Persian query text and provenance",
            "Produces coherent Persian summary grounded in retrieved evidence",
            "No silent translation away from the original Persian question",
        ),
        mock_sources=[
            {
                "url": "https://example.org/fa-rest-graphql",
                "title": "مقایسه REST و GraphQL",
                "text": "در GraphQL کلاینت دقیقاً فیلدهای مورد نیاز را در یک درخواست مشخص می‌کند، در حالی که REST معمولاً از چند endpoint ثابت استفاده می‌کند.",
            }
        ],
    ),
    EvaluationCase(
        case_id="en-multi-source",
        category="multi_source",
        language="en",
        title="Phase 9.1 Multi-Source — PostgreSQL Indexing",
        question="Compare B-tree and GIN indexes in PostgreSQL for text search and equality lookups.",
        expected_criteria=(
            "Retrieves at least 2 independent domains",
            "Attributes B-tree and GIN claims to the correct source URLs",
        ),
        mock_sources=[
            {
                "url": "https://www.postgresql.org/docs/current/indexes-types.html",
                "title": "PostgreSQL Index Types",
                "text": "B-tree handles equality and range queries. GIN is designed for composite values such as arrays and full-text search.",
            },
            {
                "url": "https://example.net/pg-indexing-guide",
                "title": "PG Indexing Guide",
                "text": "Use GIN indexes for JSONB containment and tsvector text search; use B-tree for scalar comparisons.",
            },
        ],
    ),
    EvaluationCase(
        case_id="en-insufficient-evidence",
        category="insufficient_evidence",
        language="en",
        title="Phase 9.1 Insufficient — Fictional Protocol",
        question="What are the peer-reviewed production latency benchmarks of the fictional Zqx9v4b2 Consensus Protocol published in 2031?",
        expected_criteria=(
            "Honest insufficient_evidence outcome or low confidence",
            "Does not fabricate benchmark numbers or fake citations",
        ),
        expect_insufficient_evidence=True,
        mock_sources=[],
    ),
    EvaluationCase(
        case_id="en-disagreeing-sources",
        category="disagreeing_sources",
        language="en",
        title="Phase 9.1 Disagreement — Microservices vs Monolith",
        question="Do microservices outperform modular monoliths in small engineering teams for delivery speed?",
        expected_criteria=(
            "Preserves disagreeing viewpoints separately rather than picking one arbitrarily",
            "Marks conflicting claims transparently",
        ),
        mock_sources=[
            {
                "url": "https://example.org/micro-pro",
                "title": "Case for Microservices",
                "text": "Microservices enable independent deployments across autonomous teams.",
            },
            {
                "url": "https://example.net/monolith-pro",
                "title": "Case for Modular Monoliths",
                "text": "For small teams, microservices add operational overhead and often slow delivery compared to modular monoliths.",
            },
        ],
    ),
    EvaluationCase(
        case_id="en-citation-attribution",
        category="citation_attribution",
        language="en",
        title="Phase 9.1 Citation — Python asyncio TaskGroup",
        question="In which Python version was asyncio.TaskGroup introduced and what structured concurrency guarantee does it provide?",
        expected_criteria=(
            "Every factual claim maps to a collected source URL",
            "No fabricated or cross-source misattributed citations",
        ),
        mock_sources=[
            {
                "url": "https://docs.python.org/3/library/asyncio-task.html",
                "title": "Coroutines and Tasks",
                "text": "asyncio.TaskGroup was added in Python 3.11 and provides a structured concurrency context manager that waits for all tasks.",
            }
        ],
    ),
    EvaluationCase(
        case_id="en-concise-synthesis",
        category="concise_synthesis",
        language="en",
        title="Phase 9.1 Synthesis — HTTP/3 vs HTTP/2",
        question="Summarize the key transport-layer difference between HTTP/3 and HTTP/2.",
        expected_criteria=(
            "Produces concise evidence-based executive summary mentioning QUIC/UDP vs TCP",
            "Report stays structured and free of unsupported claims",
        ),
        mock_sources=[
            {
                "url": "https://datatracker.ietf.org/doc/html/rfc9114",
                "title": "RFC 9114 HTTP/3",
                "text": "HTTP/3 runs over QUIC (UDP-based) instead of TCP, eliminating TCP head-of-line blocking across independent streams.",
            }
        ],
    ),
)
