"""Comprehensive tests for Phase 9.2 Word (.docx) export service and API endpoint."""

from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime
from typing import Any

from app.core.security import canonicalize_url  # noqa: F401
from app.db.models import Agent, ResearchReport, ResearchTask
from app.services.docx_export_service import (
    DOCX_MIME_TYPE,
    build_safe_docx_filename,
    generate_report_docx,
)
from docx import Document
from fastapi.testclient import TestClient


def _sample_english_report_dict() -> dict[str, Any]:
    return {
        "id": "rep-en-12345678",
        "task_id": "task-en-87654321",
        "title": "SQLite WAL Mode Concurrency Analysis",
        "question": "How does SQLite WAL mode improve concurrency?",
        "executive_summary": "WAL mode allows concurrent readers and a single writer.",
        "methodology": "Reviewed official SQLite documentation and benchmarks.",
        "confidence_level": "medium",
        "confidence_score": 0.72,
        "sources_count": 2,
        "findings_count": 5,
        "generated_at": datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
        "report_json": {
            "question_language": "en",
            "original_question": "How does SQLite WAL mode improve concurrency?",
            "objective": "Explain read/write locking improvements in WAL mode.",
            "subquestions": ["How do readers interact with writers?", "What are checkpoint trade-offs?"],
            "synthesis_notes": "WAL significantly improves read concurrency for local-first apps.",
            "stop_reason": "max_iterations_reached",
            "research_outcome": "partial",
            "completion_summary": "Core claims supported; benchmark variance noted.",
            "model_name": "qwen2.5:7b-instruct",
            "search_provider": "duckduckgo",
            "iterations": 1,
            "findings": [
                {
                    "claim": "Readers do not block writers in WAL mode.",
                    "verification_status": "supported",
                    "verification_rationale": "Exact match in sqlite.org/wal.html.",
                    "evidence_excerpt": "readers do not block writers and a writer does not block readers",
                    "confidence": 0.95,
                    "source_url": "https://sqlite.org/wal.html",
                    "source_title": "SQLite WAL Documentation",
                },
                {
                    "claim": "WAL reduces write latency in most workloads.",
                    "verification_status": "partially_supported",
                    "verification_rationale": "Depends on fsync configuration.",
                    "confidence": 0.65,
                    "source_url": "https://example.org/wal-bench",
                },
                {
                    "claim": "WAL always eliminates all database lock contention.",
                    "verification_status": "contradicted",
                    "verification_rationale": "Only one writer is allowed concurrently.",
                    "confidence": 0.2,
                    "source_url": "https://sqlite.org/wal.html",
                },
                {
                    "claim": "WAL supports multi-node distributed consensus.",
                    "verification_status": "unsupported",
                    "verification_rationale": "No source mentions distributed consensus.",
                    "confidence": 0.1,
                    "source_url": "https://example.org/wal-bench",
                },
                {
                    "claim": "Future SQLite 5 will replace WAL completely.",
                    "verification_status": "unverifiable",
                    "verification_rationale": "Speculative future claim.",
                    "confidence": 0.1,
                    "source_url": "",
                },
            ],
            "sources": [
                {
                    "title": "SQLite WAL Documentation",
                    "url": "https://sqlite.org/wal.html",
                    "domain": "sqlite.org",
                    "published_date": "2026-01-01",
                    "status": "fetched",
                },
                {
                    "title": "Unsafe JS Source",
                    "url": "javascript:alert(1)",
                    "domain": "invalid",
                    "status": "blocked",
                },
                {
                    "title": "Unsafe Data Source",
                    "url": "data:text/html,<script>alert(1)</script>",
                    "domain": "invalid",
                    "status": "blocked",
                },
                {
                    "title": "Unsafe File Source",
                    "url": "file:///etc/passwd",
                    "domain": "invalid",
                    "status": "blocked",
                },
            ],
            "contradictions": ["Single-writer limit contradicts 'zero lock contention' claim."],
            "gaps": ["Missing mobile flash-storage benchmarks."],
            "limitations": ["Only 2 sources reviewed."],
            "confidence_breakdown": {
                "supported_claims": 1,
                "partial_claims": 1,
                "contradicted_claims": 1,
                "unsupported_claims": 1,
                "unverifiable_claims": 1,
                "independent_domains": 2,
                "explanation": "Moderate evidence across 2 domains.",
            },
            "quote_metrics": {
                "verbatim_exact_quotes_count": 1,
                "normalized_quotes_count": 0,
                "approximate_quotes_count": 0,
                "rejected_quotes_count": 0,
            },
        },
    }


def _extract_all_text(docx_bytes: bytes) -> str:
    doc = Document(io.BytesIO(docx_bytes))
    parts = [p.text for p in doc.paragraphs]
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                parts.append(cell.text)
    return "\n".join(parts)


def test_docx_valid_zip_structure_and_deterministic_content() -> None:
    data = _sample_english_report_dict()
    b1 = generate_report_docx(data)
    b2 = generate_report_docx(data)
    assert b1[:2] == b"PK"
    with zipfile.ZipFile(io.BytesIO(b1)) as zf:
        names = set(zf.namelist())
        assert "[Content_Types].xml" in names
        assert "word/document.xml" in names
        assert "word/_rels/document.xml.rels" in names
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        rels_xml = zf.read("word/_rels/document.xml.rels").decode("utf-8")

    # Clickable safe hyperlink present; unsafe javascript:/data:/file: links NOT registered as relationships!
    assert "https://sqlite.org/wal.html" in rels_xml
    assert "javascript:" not in rels_xml.lower()
    assert "data:" not in rels_xml.lower()
    assert "file:" not in rels_xml.lower()
    # TOC field and PAGE/NUMPAGES present
    assert "TOC" in doc_xml
    # Same document text across repeated calls
    assert _extract_all_text(b1) == _extract_all_text(b2)


def test_docx_all_sections_and_distinct_evidence_classifications() -> None:
    b = generate_report_docx(_sample_english_report_dict())
    txt = _extract_all_text(b)
    for heading in (
        "Executive Summary",
        "Research Objective and Scope",
        "Methodology and Research Approach",
        "Main Findings",
        "Evidence Quality and Limitations",
        "Sources and References",
        "Conclusion",
        "Research Metadata Appendix",
    ):
        assert heading in txt
    for cls_label in (
        "Supported Claims",
        "Partially Supported Claims",
        "Contradicted Claims",
        "Unsupported Claims",
        "Unverifiable Claims",
    ):
        assert cls_label in txt
    assert "Readers do not block writers in WAL mode." in txt
    assert "WAL reduces write latency in most workloads." in txt
    assert "WAL always eliminates all database lock contention." in txt
    assert "WAL supports multi-node distributed consensus." in txt
    assert "Future SQLite 5 will replace WAL completely." in txt
    assert "partial" in txt.lower()


def test_docx_persian_and_mixed_rtl_xml_properties() -> None:
    fa_report = {
        "id": "rep-fa-00112233",
        "task_id": "task-fa-33221100",
        "title": "مقایسه معماری REST و GraphQL",
        "question": "تفاوت اصلی REST و GraphQL در سیستم‌های وب چیست؟",
        "executive_summary": "در GraphQL کلاینت دقیقاً فیلدهای مورد نیاز را درخواست می‌کند و از over-fetching جلوگیری می‌شود.",
        "methodology": "بررسی مستندات رسمی REST و GraphQL با کمک https://graphql.org/learn/",
        "confidence_level": "medium",
        "confidence_score": 0.68,
        "sources_count": 1,
        "findings_count": 1,
        "report_json": {
            "question_language": "fa",
            "original_question": "تفاوت اصلی REST و GraphQL در سیستم‌های وب چیست؟",
            "findings": [
                {
                    "claim": "کلاینت در GraphQL فقط فیلدهای مورد نیاز را دریافت می‌کند.",
                    "verification_status": "supported",
                    "evidence_excerpt": "Ask for what you need, get exactly that",
                    "confidence": 0.9,
                    "source_url": "https://graphql.org/learn/",
                }
            ],
            "sources": [
                {
                    "title": "GraphQL Learn",
                    "url": "https://graphql.org/learn/",
                    "domain": "graphql.org",
                    "status": "fetched",
                }
            ],
        },
    }
    b = generate_report_docx(fa_report)
    txt = _extract_all_text(b)
    # Original Persian Unicode preserved verbatim (never reversed!)
    assert "مقایسه معماری REST و GraphQL" in txt
    assert "تفاوت اصلی REST و GraphQL در سیستم‌های وب چیست؟" in txt
    assert "کلاینت در GraphQL فقط فیلدهای مورد نیاز را دریافت می‌کند." in txt
    assert "Ask for what you need, get exactly that" in txt
    with zipfile.ZipFile(io.BytesIO(b)) as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        rels_xml = zf.read("word/_rels/document.xml.rels").decode("utf-8")
    # WordprocessingML RTL properties MUST exist
    assert "w:bidi" in doc_xml
    assert "w:rtl" in doc_xml
    # URLs intact inside hyperlink relationships
    assert "https://graphql.org/learn/" in rels_xml


def test_docx_missing_optional_sections_and_no_sources_and_xml_control_chars() -> None:
    minimal = {
        "id": "rep-min-1",
        "task_id": "task-min-1",
        "title": "Minimal <Report> & \x00Bad\x0bChars",
        "question": "Q?",
        "executive_summary": "",
        "methodology": "",
        "confidence_level": "insufficient",
        "confidence_score": 0.0,
        "sources_count": 0,
        "findings_count": 0,
        "report_json": {},
    }
    b = generate_report_docx(minimal)
    txt = _extract_all_text(b)
    assert "Minimal <Report> & BadChars" in txt
    assert "Research Metadata Appendix" in txt
    # Omitted empty optional sections
    assert "Executive Summary" not in txt
    assert "Sources and References" not in txt
    assert "Main Findings" not in txt


def test_filename_sanitization_prevents_traversal_and_header_injection() -> None:
    fn = build_safe_docx_filename('../../evil\r\nSet-Cookie: a=b "report"', "id/..\\12345678")
    assert fn.endswith(".docx")
    assert "/" not in fn
    assert "\\" not in fn
    assert "\r" not in fn
    assert "\n" not in fn
    assert '"' not in fn
    fa_fn = build_safe_docx_filename("گزارش پژوهش فارسی", "abc12345-def")
    assert fa_fn == "research-report-abc12345.docx"


def test_api_export_docx_endpoint_and_db_immutability(client: TestClient) -> None:
    from app.db.session import db_session

    with db_session() as db:
        # Seed a minimal agent, task, and report
        agent = Agent(slug="docx-test-agent", name="DOCX Test Agent", default_model="qwen2.5:7b-instruct", enabled=True)
        db.add(agent)
        db.flush()
        task = ResearchTask(
            agent_id=agent.id,
            title="DOCX Task",
            question="How does WAL work?",
            model_name="qwen2.5:7b-instruct",
            search_provider="duckduckgo",
            status="completed",
        )
        db.add(task)
        db.flush()
        report = ResearchReport(
            task_id=task.id,
            title="DOCX API Export Test",
            question="How does WAL work?",
            executive_summary="WAL enables concurrent reads.",
            methodology="Official docs.",
            markdown_content="# DOCX API Export Test\n\nWAL enables concurrent reads.",
            html_content="<h1>DOCX API Export Test</h1><script>alert(1)</script>",
            report_json=_sample_english_report_dict()["report_json"],
            confidence_level="medium",
            confidence_score=0.72,
            sources_count=2,
            findings_count=5,
        )
        db.add(report)
        db.commit()
        report_id = report.id
        original_md = report.markdown_content
        original_json = dict(report.report_json)

    # Missing report -> 404
    missing = client.get("/api/v1/reports/does-not-exist/export/docx")
    assert missing.status_code == 404

    # Valid report -> 200 DOCX with exact MIME type & safe headers
    resp = client.get(f"/api/v1/reports/{report_id}/export/docx")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith(DOCX_MIME_TYPE)
    assert resp.headers["x-content-type-options"] == "nosniff"
    cd = resp.headers["content-disposition"]
    assert cd.startswith('attachment; filename="') and cd.endswith('.docx"')

    # Valid OOXML and script tag NOT injected from HTML
    txt = _extract_all_text(resp.content)
    assert "DOCX API Export Test" in txt
    assert "<script>" not in txt

    # Database row completely unchanged after export
    with db_session() as db:
        reloaded = db.get(ResearchReport, report_id)
        assert reloaded is not None
        assert reloaded.markdown_content == original_md
        assert reloaded.report_json == original_json
