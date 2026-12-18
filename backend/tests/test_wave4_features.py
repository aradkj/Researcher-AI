"""Wave 4 deterministic tests: checkpointing, recovery, memory CRUD/provenance, SSE replay, Ollama monitoring."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from app.agents.checkpointer import (
    CheckpointIntegrityError,
    SQLAlchemyCheckpointSaver,
    validate_checkpoint_for_resume,
)
from app.agents.graph import ResearchGraphDeps, build_research_graph
from app.agents.tools.web_extractor import SourceMetadata
from app.db.base import Base
from app.db.models import (
    ExecutionEvent,
    LangGraphCheckpoint,
    ResearchTask,
)
from app.db.repositories.repositories import EventRepository
from app.db.session import get_db
from app.integrations.ollama.client import OllamaClient, OllamaGenerationResult
from app.integrations.search.providers import SearchResultItem
from app.main import create_app
from app.services.event_service import EventBroker, EventEnvelope
from app.services.memory_service import get_contextual_memories_for_research
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool


@pytest.fixture
def isolated_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    @contextmanager
    def _ctx() -> Iterator[Session]:
        session = factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    yield engine, factory, _ctx
    Base.metadata.drop_all(engine)
    engine.dispose()


# ---------------------------------------------------------------------------
# AUD-M-007: SQLAlchemyCheckpointSaver & safe resume decisions
# ---------------------------------------------------------------------------


def test_w4_checkpoint_crud_isolation_and_secret_scrubbing(isolated_db) -> None:
    _engine, _factory, ctx = isolated_db
    with ctx() as db:
        t1 = ResearchTask(title="T1", question="Q1?", status="failed")
        t2 = ResearchTask(title="T2", question="Q2?", status="failed")
        db.add_all([t1, t2])
        db.flush()
        tid1, tid2 = t1.id, t2.id

    saver = SQLAlchemyCheckpointSaver(session_factory=ctx)
    th1 = f"task-{tid1}-exec-11111111"
    th2 = f"task-{tid2}-exec-22222222"

    cp1 = {"v": 1, "id": "cp-001", "ts": "2026-12-18T00:00:00+00:00", "channel_values": {"current_stage": "search", "status": "running"}, "channel_versions": {}, "versions_seen": {}}
    cp2 = {"v": 1, "id": "cp-002", "ts": "2026-12-18T00:01:00+00:00", "channel_values": {"current_stage": "synthesis", "status": "running"}, "channel_versions": {}, "versions_seen": {}}

    saver.put({"configurable": {"thread_id": th1}}, cp1, {"source": "loop", "step": 1, "api_key": "SHOULD_NOT_PERSIST"}, {})  # type: ignore[arg-type]
    saver.put({"configurable": {"thread_id": th2}}, cp2, {"source": "loop", "step": 2}, {})  # type: ignore[arg-type]
    saver.put_writes({"configurable": {"thread_id": th1, "checkpoint_id": "cp-001"}}, [("stage", "search")], "lg-1")

    g1 = saver.get_tuple({"configurable": {"thread_id": th1}})
    g2 = saver.get_tuple({"configurable": {"thread_id": th2}})
    assert g1 is not None and g1.checkpoint["id"] == "cp-001"
    assert "api_key" not in (g1.metadata or {})
    assert g1.pending_writes == [("lg-1", "stage", "search")]
    assert g2 is not None and g2.checkpoint["id"] == "cp-002"

    listed = list(saver.list({"configurable": {"thread_id": th1}}))
    assert len(listed) == 1

    saver.delete_thread(th1)
    assert saver.get_tuple({"configurable": {"thread_id": th1}}) is None
    assert saver.get_tuple({"configurable": {"thread_id": th2}}) is not None


def test_w4_checkpoint_resume_validation_rules(isolated_db) -> None:
    _engine, _factory, ctx = isolated_db
    saver = SQLAlchemyCheckpointSaver(session_factory=ctx)

    with ctx() as db:
        t_ok = ResearchTask(title="Resumable", question="Q?", status="failed")
        t_done = ResearchTask(title="Done", question="Q?", status="completed")
        t_cancel = ResearchTask(title="Cancel", question="Q?", status="cancelled", cancel_requested=True)
        t_run = ResearchTask(title="Running", question="Q?", status="running")
        t_corrupt = ResearchTask(title="Corrupt", question="Q?", status="failed")
        db.add_all([t_ok, t_done, t_cancel, t_run, t_corrupt])
        db.flush()
        ids = (t_ok.id, t_done.id, t_cancel.id, t_run.id, t_corrupt.id)

    for tid, st in zip(ids, ("running", "completed", "running", "running", "running"), strict=True):
        saver.put(
            {"configurable": {"thread_id": f"task-{tid}-exec-aaaaaaaa"}},
            {"v": 1, "id": f"cp-{tid[:6]}", "ts": "2026-12-18T00:00:00+00:00", "channel_values": {"current_stage": "search", "status": st}, "channel_versions": {}, "versions_seen": {}},  # type: ignore[arg-type]
            {"source": "loop"},  # type: ignore[arg-type]
            {},
        )

    # Corrupt the blob for t_corrupt
    with ctx() as db:
        row = db.execute(select(LangGraphCheckpoint).where(LangGraphCheckpoint.task_id == ids[4])).scalar_one()
        row.checkpoint_blob = b"NOT-VALID-MSGPACK-DATA!!!"

    assert validate_checkpoint_for_resume(task_id="missing-id", session_factory=ctx, saver=saver).resumable is False
    ok_dec = validate_checkpoint_for_resume(task_id=ids[0], session_factory=ctx, saver=saver)
    assert ok_dec.resumable is True and ok_dec.current_stage == "search"
    assert validate_checkpoint_for_resume(task_id=ids[1], session_factory=ctx, saver=saver).resumable is False
    assert validate_checkpoint_for_resume(task_id=ids[2], session_factory=ctx, saver=saver).resumable is False
    assert validate_checkpoint_for_resume(task_id=ids[3], session_factory=ctx, saver=saver).resumable is False
    corrupt_dec = validate_checkpoint_for_resume(task_id=ids[4], session_factory=ctx, saver=saver)
    assert corrupt_dec.resumable is False and "integrity" in corrupt_dec.reason.lower()

    with pytest.raises(CheckpointIntegrityError):
        saver.get_tuple({"configurable": {"thread_id": f"task-{ids[4]}-exec-aaaaaaaa"}})


@pytest.mark.asyncio
async def test_w4_langgraph_persists_checkpoints_end_to_end(isolated_db) -> None:
    _engine, _factory, ctx = isolated_db
    with ctx() as db:
        task = ResearchTask(title="Graph CP", question="What is WAL?", status="running")
        db.add(task)
        db.flush()
        task_id = task.id

    saver = SQLAlchemyCheckpointSaver(session_factory=ctx)
    responses = [
        {"title": "WAL", "normalized_question": "What is WAL?", "objective": "Explain WAL.", "key_concepts": ["WAL"], "subquestions": ["How does WAL work?"]},
        {"methodology": "Check docs.", "planned_queries": ["PostgreSQL WAL"], "quality_criteria": []},
        {"findings": [{"subquestion": "How does WAL work?", "claim": "WAL records changes before applying them.", "evidence_excerpt": "WAL records changes before applying them.", "source_url": "https://www.postgresql.org/docs/16/wal.html", "claim_type": "fact", "confidence": 0.9}], "source_summaries": {}},
        {"contradictions": [], "gaps": [], "limitations": [], "follow_up_queries": [], "confidence_level": "medium", "confidence_score": 0.6, "needs_more_research": False},
        {"executive_summary": "WAL ensures durability.", "synthesis_notes": "Done.", "key_takeaways": ["Durability."]},
    ]

    class _LLM:
        def __init__(self) -> None:
            self.i = 0

        async def chat(self, model: str, messages: list[dict[str, str]], **_kw: Any) -> OllamaGenerationResult:
            p = responses[min(self.i, len(responses) - 1)]
            self.i += 1
            return OllamaGenerationResult(model=model, content=json.dumps(p), latency_ms=2)

    class _Search:
        name = "mock"
        requires_api_key = False
        def is_configured(self) -> bool: return True
        async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
            return [SearchResultItem(title="WAL", url="https://www.postgresql.org/docs/16/wal.html", snippet="WAL records changes before applying them.", provider="mock")]

    deps = ResearchGraphDeps(ollama=_LLM(), search_provider=_Search(), resolve_dns_for_fetch=False)  # type: ignore[arg-type]
    thread_id = f"task-{task_id}-exec-99999999"
    with patch(
        "app.agents.graph.fetch_and_extract_source_metadata",
        new=AsyncMock(return_value=SourceMetadata(extracted_text="WAL records changes before applying them.", final_url="https://www.postgresql.org/docs/16/wal.html", canonical_url="https://www.postgresql.org/docs/16/wal.html", http_status=200, content_type="text/html")),
    ):
        graph = build_research_graph(deps, checkpointer=saver)
        res = await graph.ainvoke(
            {"task_id": task_id, "thread_id": thread_id, "model_name": "qwen2.5:7b-instruct", "search_provider_name": "mock", "research_depth": "quick", "max_iterations": 1, "max_subquestions": 2, "max_searches": 2, "max_sources": 3, "raw_question": "What is WAL?"},
            config={"configurable": {"thread_id": thread_id, "research_task_id": task_id}},
        )
    assert res["status"] == "completed"
    persisted = list(saver.list({"configurable": {"thread_id": thread_id}}))
    assert len(persisted) >= 5
    # Completed workflow checkpoint MUST NOT be marked resumable
    assert validate_checkpoint_for_resume(task_id=task_id, session_factory=ctx, saver=saver).resumable is False


# ---------------------------------------------------------------------------
# AUD-M-008: Memory Management API, secret scrubbing & provenance separation
# ---------------------------------------------------------------------------


def test_w4_memory_api_full_lifecycle_and_provenance(isolated_db) -> None:
    _engine, factory, ctx = isolated_db
    app = create_app()

    def _override_db():
        db = factory()
        try:
            yield db
            db.commit()
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)

    # Secret rejected
    bad_secret = client.post(
        "/api/v1/memories",
        json={"category": "user_context", "title": "Leak", "content": "api_key=supersecret1234567890"},
    )
    assert bad_secret.status_code == 422

    # Create
    created = client.post(
        "/api/v1/memories",
        json={
            "category": "project_context",
            "title": "PostgreSQL Version",
            "content": "Target deployment runs PostgreSQL 16.16 on Windows.",
            "provenance": "user",
            "source_ref": "arch-spec",
            "importance": 5,
        },
    )
    assert created.status_code == 201
    mem_id = created.json()["id"]

    # Duplicate rejected (409)
    dup = client.post(
        "/api/v1/memories",
        json={
            "category": "project_context",
            "title": "Duplicate",
            "content": "target deployment runs postgresql 16.16 on windows.",
            "provenance": "user",
        },
    )
    assert dup.status_code == 409

    # Get touches last_accessed_at
    detail = client.get(f"/api/v1/memories/{mem_id}")
    assert detail.status_code == 200
    assert detail.json()["last_accessed_at"] is not None

    # Search, filter, allowlisted sort
    listing = client.get("/api/v1/memories?category=project_context&search=PostgreSQL&sort_by=importance&sort_order=desc")
    assert listing.status_code == 200
    assert listing.json()["total"] == 1

    # Invalid sort rejected by FastAPI validation
    assert client.get("/api/v1/memories?sort_by=DROP_TABLE").status_code == 422

    # Contextual memory helper strictly forbids source citation reuse
    with ctx() as db:
        ctx_mems = get_contextual_memories_for_research(db)
        assert len(ctx_mems) == 1
        assert ctx_mems[0]["evidence_class"] == "INTERNAL_MEMORY_NOT_EXTERNAL_EVIDENCE"
        assert ctx_mems[0]["citable_as_source"] is False

    # Update
    upd = client.patch(f"/api/v1/memories/{mem_id}", json={"importance": 4, "title": "PG 16 Target"})
    assert upd.status_code == 200 and upd.json()["importance"] == 4

    # Archive -> Restore
    arch = client.post(f"/api/v1/memories/{mem_id}/archive")
    assert arch.status_code == 200 and arch.json()["status"] == "archived"
    rest = client.post(f"/api/v1/memories/{mem_id}/restore")
    assert rest.status_code == 200 and rest.json()["status"] == "active"

    # Delete -> 404
    assert client.delete(f"/api/v1/memories/{mem_id}").status_code == 204
    assert client.get(f"/api/v1/memories/{mem_id}").status_code == 404


# ---------------------------------------------------------------------------
# AUD-M-011: SSE Last-Event-ID replay, malformed ID & disconnect cleanup
# ---------------------------------------------------------------------------


def test_w4_event_repo_list_after_id_tie_break(isolated_db) -> None:
    _engine, _factory, ctx = isolated_db
    same_ts = datetime.now(UTC) - timedelta(seconds=10)
    with ctx() as db:
        e1 = ExecutionEvent(id="0001-a", event_type="stage_progress", stage="intake", severity="info", message="1", created_at=same_ts)
        e2 = ExecutionEvent(id="0002-b", event_type="stage_progress", stage="search", severity="info", message="2", created_at=same_ts)
        e3 = ExecutionEvent(id="0003-c", event_type="stage_progress", stage="done", severity="info", message="3", created_at=same_ts + timedelta(seconds=1))
        db.add_all([e1, e2, e3])
        db.flush()

        rows, found = EventRepository(db).list_events_after_id("0001-a")
        assert found is True
        assert [r.id for r in rows] == ["0002-b", "0003-c"]

        missing, m_found = EventRepository(db).list_events_after_id("nonexistent")
        assert m_found is False and missing == []


@pytest.mark.asyncio
async def test_w4_sse_broker_replay_gap_and_cleanup() -> None:
    broker = EventBroker()

    # Malformed Last-Event-ID emits explicit replay_gap and unsubscribes cleanly
    gen_bad = broker.stream(last_event_id="../bad;id", heartbeat_seconds=0.1)
    first = await anext(gen_bad)
    second = await anext(gen_bad)
    assert first["event"] == "connected"
    assert second["event"] == "replay_gap"
    assert "malformed_last_event_id" in second["data"]
    await gen_bad.aclose()
    assert len(broker._subscribers) == 0

    # Valid replay delivers missed events without duplicates on live stream
    replayed_env = EventEnvelope(
        id="ev-100",
        task_id=None,
        agent_id=None,
        event_type="stage_progress",
        stage="search",
        severity="info",
        message="replayed",
        payload_json={},
        created_at=datetime.now(UTC).isoformat(),
    )
    with patch("app.services.event_service._load_replay_events", return_value=([replayed_env], True)):
        gen = broker.stream(last_event_id="ev-099", heartbeat_seconds=0.2)
        c = await anext(gen)
        r = await anext(gen)
        assert c["event"] == "connected"
        assert r["id"] == "ev-100"
        # Publishing duplicate id must be suppressed
        await broker.publish(replayed_env)
        hb = await anext(gen)
        assert hb["event"] == "heartbeat"
        await gen.aclose()
    assert len(broker._subscribers) == 0


# ---------------------------------------------------------------------------
# AUD-M-011: Ollama /api/ps honest normalization (None when unavailable)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_w4_ollama_ps_preserves_none_for_unavailable_metrics() -> None:
    def _handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "qwen2.5:7b-instruct",
                        "size": 5600000000,
                        "size_vram": 5600000000,
                        "details": {"parameter_size": "7.6B", "quantization_level": "Q4_K_M"},
                    },
                    {
                        "name": "minimal-model:latest",
                    },
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as http:
        client = OllamaClient("http://127.0.0.1:11434", http_client=http)
        running = await client.list_running_models()

    assert len(running) == 2
    assert running[0]["size_vram_bytes"] == 5600000000
    assert running[0]["context_length"] is None  # unavailable -> None, NOT 0!
    assert running[1]["size_bytes"] is None
    assert running[1]["size_vram_bytes"] is None
