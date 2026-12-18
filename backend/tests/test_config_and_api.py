"""Tests for configuration validation, health, API CRUD, reports, and persistence."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from app.core.config import Settings
from app.db.models import ResearchReport, ResearchSource, ResearchTask
from app.db.session import db_session
from app.services.report_service import build_structured_report, write_report_files
from fastapi.testclient import TestClient
from pydantic import ValidationError


def test_wildcard_cors_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(cors_origins="*")


def test_health_and_ready_endpoints(client: TestClient) -> None:
    with (
        patch("app.integrations.ollama.client.OllamaClient.check_health", new=AsyncMock(return_value=(True, 12, "Ollama v0.40 reachable"))),
        patch("app.integrations.ollama.client.OllamaClient.list_models", new=AsyncMock(return_value=[])),
    ):
        resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["components"]["backend"]["status"] == "healthy"
    assert body["components"]["database"]["status"] == "healthy"
    assert body["components"]["ollama"]["status"] == "degraded"  # 0 models
    assert resp.headers.get("x-content-type-options") == "nosniff"
    assert resp.headers.get("x-frame-options") == "DENY"

    ready = client.get("/api/v1/ready")
    assert ready.status_code == 200
    assert ready.json() == {"ready": True}


def test_agents_list_and_toggle(client: TestClient) -> None:
    res = client.get("/api/v1/agents")
    assert res.status_code == 200
    items = res.json()["items"]
    assert len(items) == 1
    agent_id = items[0]["id"]

    patched = client.patch(f"/api/v1/agents/{agent_id}", json={"enabled": False})
    assert patched.status_code == 200
    assert patched.json()["enabled"] is False


def test_task_lifecycle_create_cancel_delete(client: TestClient) -> None:
    # Create without auto-start for deterministic lifecycle test
    created = client.post(
        "/api/v1/tasks",
        json={
            "title": "PostgreSQL Indexing Study",
            "question": "How do B-tree and GIN indexes compare in PostgreSQL 16?",
            "research_depth": "quick",
            "auto_start": False,
        },
    )
    assert created.status_code == 201
    task = created.json()
    task_id = task["id"]
    assert task["status"] == "pending"

    listed = client.get("/api/v1/tasks?search=Indexing")
    assert listed.status_code == 200
    assert listed.json()["total"] == 1

    cancelled = client.post(f"/api/v1/tasks/{task_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    deleted = client.delete(f"/api/v1/tasks/{task_id}")
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/tasks/{task_id}").status_code == 404


def test_report_export_and_no_overwrite(isolated_env: Path, client: TestClient) -> None:
    reports_dir = isolated_env / "reports"
    md, html, rjson = build_structured_report(
        task_id="task-123",
        title="Sample Report",
        question="What is RAG?",
        objective="Explain retrieval-augmented generation.",
        methodology="Mocked test methodology.",
        subquestions=["How does retrieval work?"],
        executive_summary="RAG combines retrieval with generation.",
        synthesis_notes="Evidence is consistent.",
        findings=[
            {
                "claim": "RAG grounds LLM answers in retrieved documents.",
                "claim_type": "fact",
                "confidence": 0.85,
                "source_url": "https://example.org/rag",
                "source_title": "Example RAG",
            }
        ],
        sources=[
            {
                "title": "Example RAG",
                "url": "https://example.org/rag",
                "domain": "example.org",
                "status": "fetched",
                "quality_score": 0.82,
                "retrieved_at": "2026-12-18T12:00:00+00:00",
                "evidence_summary": "Overview of RAG.",
            }
        ],
        contradictions=[],
        gaps=[],
        limitations=[],
        confidence_level="high",
        confidence_score=0.85,
        model_name="qwen2.5:7b-instruct",
        search_provider="duckduckgo",
        iterations=1,
    )
    assert "<script>" not in html
    p1 = write_report_files(
        reports_dir, report_id="aaaaaaaa-1111", title="Sample Report", markdown_content=md, html_content=html, report_json=rjson
    )
    p2 = write_report_files(
        reports_dir, report_id="aaaaaaaa-1111", title="Sample Report", markdown_content=md, html_content=html, report_json=rjson
    )
    assert p1[0] != p2[0]  # Never silently overwrites existing file

    with db_session() as db:
        t = ResearchTask(title="Sample", question="What is RAG?", status="completed", progress=100)
        db.add(t)
        db.flush()
        s = ResearchSource(task_id=t.id, title="Example RAG", url="https://example.org/rag", domain="example.org", status="fetched")
        db.add(s)
        r = ResearchReport(
            task_id=t.id,
            title="Sample Report",
            question="What is RAG?",
            executive_summary="RAG combines retrieval with generation.",
            markdown_content=md,
            html_content=html,
            report_json=rjson,
            confidence_level="high",
            confidence_score=0.85,
            sources_count=1,
            findings_count=1,
        )
        db.add(r)
        db.flush()
        report_id = r.id

    for fmt, expected_ct in [
        ("markdown", "text/markdown"),
        ("html", "text/html"),
        ("json", "application/json"),
    ]:
        exp = client.get(f"/api/v1/reports/{report_id}/export/{fmt}")
        assert exp.status_code == 200
        assert expected_ct in exp.headers["content-type"]
        assert "attachment;" in exp.headers["content-disposition"]


def test_settings_never_expose_secrets(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-super-secret-value")
    from app.core.config import reset_settings_cache

    reset_settings_cache()
    res = client.get("/api/v1/settings")
    assert res.status_code == 200
    raw = res.text
    assert "tvly-super-secret-value" not in raw
    assert res.json()["tavily_configured"] is True

    upd = client.patch("/api/v1/settings", json={"max_searches_per_task": 8})
    assert upd.status_code == 200
    assert upd.json()["max_searches_per_task"] == 8

    bad = client.patch("/api/v1/settings", json={"ollama_base_url": "http://evil.example.com:11434"})
    assert bad.status_code == 403
