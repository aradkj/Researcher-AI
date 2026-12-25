"""Phase 9.3.2 deterministic adversarial suite (25 cases: peer review, claim roles, retrieval provenance)."""

from __future__ import annotations

from app.agents.source_credibility import (
    SourceCredibilityAssessment,
    assess_claim_evidence_role,
    assess_source_credibility,
)


def test_peer_review_never_inferred_from_arbitrary_body_text() -> None:
    # 1. Mentions peer-reviewed studies -> MUST stay unknown
    c1 = assess_source_credibility(
        {
            "url": "https://example.org/blog/review",
            "title": "Overview of AI",
            "extracted_content": "This article discusses peer-reviewed studies and our results differ from peer-reviewed research.",
            "status": "fetched",
        }
    )
    assert c1.peer_review_status == "unknown"

    # 2. Publisher/journal self-description -> MUST stay unknown
    c2 = assess_source_credibility(
        {
            "url": "https://nature.com/articles/editorial-note",
            "title": "Editorial Note",
            "extracted_content": "This journal uses peer review for original research articles.",
            "status": "fetched",
        }
    )
    assert c2.peer_review_status == "unknown"

    # 3. Preprint server -> not_peer_reviewed
    c3 = assess_source_credibility(
        {
            "url": "https://arxiv.org/abs/2601.12345",
            "title": "New Preprint",
            "extracted_content": "This preprint has not yet been peer-reviewed.",
            "status": "fetched",
        }
    )
    assert c3.document_type == "preprint"
    assert c3.peer_review_status == "not_peer_reviewed"

    # 4. DOI resolver -> unknown
    c4 = assess_source_credibility({"url": "https://doi.org/10.1000/test", "status": "fetched", "extracted_content": "DOI link."})
    assert c4.peer_review_status == "unknown"

    # 5. Google Scholar index -> unknown
    c5 = assess_source_credibility({"url": "https://scholar.google.com/scholar?q=test", "status": "search_result"})
    assert c5.peer_review_status == "unknown"
    assert c5.document_type == "search_index"

    # 6. Trusted verified publication metadata -> peer_reviewed
    c6 = assess_source_credibility(
        {
            "url": "https://nature.com/articles/verified-1",
            "title": "Verified Paper",
            "extracted_content": "Experimental results reported with full methodology.",
            "status": "fetched",
            "content_complete": True,
            "verified_publication_metadata": {
                "peer_review_status": "peer_reviewed",
                "verification_source": "crossref",
            },
        }
    )
    assert c6.peer_review_status == "peer_reviewed"
    assert c6.document_type == "journal_article"

    # 6b. Untrusted caller-supplied peer_review_status WITHOUT verified source -> MUST stay unknown
    c6b = assess_source_credibility(
        {
            "url": "https://nature.com/articles/untrusted-1",
            "title": "Spoofed Metadata Paper",
            "extracted_content": "Some text.",
            "status": "fetched",
            "peer_review_status": "peer_reviewed",
        }
    )
    assert c6b.peer_review_status == "unknown"


def test_claim_scoped_evidence_roles_10_cases() -> None:
    api_doc = {"source_id": "s-api", "url": "https://docs.python.org/3/library/asyncio.html", "status": "fetched", "content_complete": True, "extracted_content": "TaskGroup API reference."}
    # 7 & 8
    r7 = assess_claim_evidence_role(claim_id="c7", claim_text="TaskGroup API supports structured concurrency context manager.", source=api_doc)
    r8 = assess_claim_evidence_role(claim_id="c8", claim_text="TaskGroup has lower latency in production benchmarks than Trio.", source=api_doc)
    assert r7.evidence_role == "primary"
    assert r8.evidence_role == "not_primary_for_claim"

    dataset = {"source_id": "s-ds", "url": "https://data.gov/dataset/unemployment", "status": "fetched", "content_complete": True, "extracted_content": "Unemployment rate data."}
    # 9 & 10
    r9 = assess_claim_evidence_role(claim_id="c9", claim_text="The published unemployment rate figure for May was 4.1 percent.", source=dataset)
    r10 = assess_claim_evidence_role(claim_id="c10", claim_text="The policy caused the unemployment drop directly.", source=dataset)
    assert r9.evidence_role == "primary"
    assert r10.evidence_role == "unknown"

    sys_rev = {"source_id": "s-sr", "url": "https://nature.com/articles/sr", "title": "A Systematic Review of X", "status": "fetched", "content_complete": True, "extracted_content": "Systematic review of 30 studies."}
    # 11 & 12
    r11 = assess_claim_evidence_role(claim_id="c11", claim_text="Across studies, the overall evidence shows moderate effect.", source=sys_rev)
    r12 = assess_claim_evidence_role(claim_id="c12", claim_text="This original experiment measured 12 samples in their trial.", source=sys_rev)
    assert r11.evidence_role == "secondary"
    assert r12.evidence_role == "not_primary_for_claim"

    news = {"source_id": "s-news", "url": "https://reuters.com/science/study", "title": "New Study", "status": "fetched", "content_complete": True, "extracted_content": "The minister stated that funding will double."}
    # 13 & 14
    r13 = assess_claim_evidence_role(claim_id="c13", claim_text="The outlet reported that the minister stated funding will double.", source=news)
    r14 = assess_claim_evidence_role(claim_id="c14", claim_text="The battery achieved 500 Wh/kg in laboratory cycling.", source=news)
    assert r13.evidence_role == "primary"
    assert r14.evidence_role == "secondary"

    repo = {"source_id": "s-repo", "url": "https://github.com/org/project", "title": "Project Repo", "status": "fetched", "content_complete": True, "extracted_content": "class DeadlinePolicy: pass"}
    # 15 & 16
    r15 = assess_claim_evidence_role(claim_id="c15", claim_text="The module implements the DeadlinePolicy class.", source=repo)
    r16 = assess_claim_evidence_role(claim_id="c16", claim_text="The library outperforms competitors in production performance.", source=repo)
    assert r15.evidence_role == "primary"
    assert r16.evidence_role == "not_primary_for_claim"


def test_retrieval_provenance_9_cases() -> None:
    # 17. HTTP success + extraction failure
    p17 = assess_source_credibility({"url": "https://example.org/a", "status": "fetched", "extraction_status": "failed", "extracted_content": ""})
    assert p17.retrieval_state == "failed"
    assert p17.retrieval_provenance.http_outcome == "ok"
    assert p17.retrieval_provenance.extraction_outcome == "failed"

    # 18. HTTP success + empty content
    p18 = assess_source_credibility({"url": "https://example.org/b", "status": "fetched", "extracted_content": "", "snippet": ""})
    assert p18.retrieval_state == "empty_content"
    assert p18.credibility_level == "unknown"

    # 19. Long text BUT explicitly truncated -> MUST be partial_extraction!
    p19 = assess_source_credibility({"url": "https://example.org/c", "status": "fetched", "truncated": True, "extracted_content": "word " * 100})
    assert p19.retrieval_state == "partial_extraction"
    assert p19.retrieval_provenance.truncated is True
    assert p19.full_content_retrieved is False

    # 20. Short document with explicit completeness metadata -> full_content_retrieved!
    p20 = assess_source_credibility({"url": "https://example.org/d", "status": "fetched", "content_complete": True, "extracted_content": "Short complete note."})
    assert p20.retrieval_state == "full_content_retrieved"
    assert p20.retrieval_provenance.extraction_outcome == "complete"

    # 21. Search snippet only
    p21 = assess_source_credibility({"url": "https://example.org/e", "status": "search_result", "snippet": "Only a snippet."})
    assert p21.retrieval_state == "snippet_only"
    assert p21.accessible is False

    # 22. Unknown retrieval status
    p22 = assess_source_credibility({"url": "https://example.org/f", "status": "unknown_custom", "extracted_content": "Text."})
    assert p22.retrieval_state == "unknown"
    assert p22.accessible is False

    # 23. Redirect followed by complete extraction
    p23 = assess_source_credibility({"url": "https://example.org/g", "status": "fetched", "redirect_chain": ["https://old.example/g"], "content_complete": True, "extracted_content": "Redirected complete text."})
    assert p23.retrieval_provenance.http_outcome == "redirected"
    assert p23.retrieval_state == "full_content_retrieved"

    # 24. Partial PDF extraction
    p24 = assess_source_credibility({"url": "https://example.org/doc.pdf", "status": "fetched", "extraction_status": "partial", "extracted_content": "Page 1 of 20."})
    assert p24.retrieval_state == "partial_extraction"
    assert p24.full_content_retrieved is False

    # 25. Retrieval timeout after partial content
    p25 = assess_source_credibility({"url": "https://example.org/slow", "status": "timeout", "extracted_content": "Partial chunk before timeout."})
    assert p25.retrieval_state == "partial_extraction"
    assert p25.retrieval_provenance.http_outcome == "timeout"

    # 26. Long text WITHOUT explicit completeness metadata -> MUST NOT be full_content_retrieved!
    p26 = assess_source_credibility({"url": "https://example.org/long-no-flag", "status": "fetched", "extracted_content": "word " * 200})
    assert p26.retrieval_state == "partial_extraction"
    assert p26.full_content_retrieved is False
    assert p26.retrieval_provenance.extraction_outcome == "unknown"
    assert p26.retrieval_provenance.extracted_char_count == len(("word " * 200).strip())

    # 27. HTTP success + explicit parse failure -> failed (never full_content_retrieved!)
    p27 = assess_source_credibility({"url": "https://example.org/bad-parse", "status": "fetched", "parse_status": "failed", "extracted_content": ""})
    assert p27.retrieval_state == "failed"
    assert p27.retrieval_provenance.parse_outcome == "failed"


def test_build_structured_report_integrates_claim_evidence_roles() -> None:
    from app.services.report_service import build_structured_report

    sources = [
        {
            "source_id": "src-doc-1",
            "url": "https://docs.python.org/3/library/asyncio-task.html",
            "title": "Python asyncio Docs",
            "status": "fetched",
            "content_complete": True,
            "extracted_content": "asyncio.TaskGroup provides a structured concurrency context manager.",
        }
    ]
    findings = [
        {
            "finding_id": "fnd-1",
            "claim": "The TaskGroup API supports structured concurrency context manager semantics.",
            "source_id": "src-doc-1",
            "source_url": "https://docs.python.org/3/library/asyncio-task.html",
            "evidence_excerpt": "asyncio.TaskGroup provides a structured concurrency context manager.",
            "verification_status": "supported",
        },
        {
            "finding_id": "fnd-2",
            "claim": "TaskGroup outperforms Trio in production performance benchmarks.",
            "source_id": "src-doc-1",
            "source_url": "https://docs.python.org/3/library/asyncio-task.html",
            "evidence_excerpt": "",
            "verification_status": "unsupported",
        },
    ]
    _, _, report_json = build_structured_report(
        task_id="task-9321",
        title="Claim Role Integration Test",
        question="How does TaskGroup work?",
        objective="Verify role integration",
        methodology="Docs",
        subquestions=[],
        executive_summary="Summary",
        synthesis_notes="Notes",
        findings=findings,
        sources=sources,
        contradictions=[],
        gaps=[],
        limitations=[],
        confidence_level="medium",
        confidence_score=0.6,
        model_name="qwen2.5:7b-instruct",
        search_provider="duckduckgo",
        iterations=1,
    )
    roles = report_json["claim_evidence_roles"]
    assert len(roles) == 2
    assert roles[0]["claim_id"] == "fnd-1"
    assert roles[0]["source_id"] == "src-doc-1"
    assert roles[0]["evidence_role"] == "primary"
    assert roles[1]["claim_id"] == "fnd-2"
    assert roles[1]["source_id"] == "src-doc-1"
    assert roles[1]["evidence_role"] == "not_primary_for_claim"
    # Claim verification status MUST NOT be overwritten by role classification
    assert report_json["findings"][0]["verification_status"] == "supported"
    assert report_json["findings"][1]["verification_status"] == "unsupported"


def test_legacy_assessment_dict_still_validates() -> None:
    parsed = SourceCredibilityAssessment.model_validate({"domain": "example.org", "credibility_level": "unknown"})
    assert parsed.retrieval_provenance.final_retrieval_state == "unknown"
    assert parsed.peer_review_status == "unknown"
