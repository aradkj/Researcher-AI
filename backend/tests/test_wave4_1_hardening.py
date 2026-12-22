"""Wave 4.1 targeted hardening tests for checkpointer, event_service, ollama client/service, and resume guards."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from app.agents.checkpointer import (
    CheckpointIntegrityError,
    SQLAlchemyCheckpointSaver,
    _extract_task_id_from_thread,
    validate_checkpoint_for_resume,
)
from app.core.exceptions import ExternalServiceError
from app.db.base import Base
from app.db.models import LangGraphCheckpoint, ResearchTask
from app.integrations.ollama.client import (
    OllamaClient,
    OllamaHealthResult,
    OllamaInstalledModelsResult,
    OllamaModelInfo,
    OllamaRunningModelsResult,
    extract_json_object,
)
from app.services import ollama_service
from app.services.event_service import (
    EventBroker,
    EventEnvelope,
    _is_valid_event_id,
    _load_replay_events,
    emit_and_persist_event,
    persist_event,
    record_audit,
)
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
# Workstream B: Checkpoint secret scrubbing, identifier validation, concurrency
# ---------------------------------------------------------------------------


def test_w41_checkpoint_scrubs_secrets_in_state_and_writes(isolated_db) -> None:
    _eng, _fac, ctx = isolated_db
    saver = SQLAlchemyCheckpointSaver(session_factory=ctx)
    tid = "11111111-1111-1111-1111-111111111111"
    thread_id = f"task-{tid}-exec-aaaaaaaa"

    checkpoint = {
        "v": 1,
        "id": "cp-sec-1",
        "ts": "2026-12-18T00:00:00+00:00",
        "channel_values": {
            "raw_question": "Safe question using Bearer abcdefghijklmnopqrstuvwx1234",
            "api_key": "SHOULD_VANISH",
            "nested": {"cookie": "session=secret", "note": "tvly-1234567890abcdefghijklmnop"},
            "items": ["normal fact", "sk-1234567890abcdefghijklmnop"],
        },
        "channel_versions": {},
        "versions_seen": {},
    }
    saver.put(
        {"configurable": {"thread_id": thread_id}},
        checkpoint,  # type: ignore[arg-type]
        {"source": "loop", "authorization": "Bearer xyz1234567890123456789"},  # type: ignore[arg-type]
        {},
    )
    saver.put_writes(
        {"configurable": {"thread_id": thread_id, "checkpoint_id": "cp-sec-1"}},
        [("msg", {"password": "pw", "text": "ghp_1234567890abcdefghijklmnopqrstuvwx"})],
        "lg-task-1",
    )

    loaded = saver.get_tuple({"configurable": {"thread_id": thread_id}})
    assert loaded is not None
    cv = loaded.checkpoint["channel_values"]
    assert "api_key" not in cv
    assert "cookie" not in cv["nested"]
    assert "[REDACTED_SECRET]" in cv["raw_question"]
    assert "[REDACTED_SECRET]" in cv["nested"]["note"]
    assert "[REDACTED_SECRET]" in cv["items"][1]
    assert cv["items"][0] == "normal fact"
    assert "authorization" not in (loaded.metadata or {})
    assert loaded.pending_writes is not None
    write_val = loaded.pending_writes[0][2]
    assert "password" not in write_val
    assert "[REDACTED_SECRET]" in write_val["text"]


def test_w41_checkpoint_rejects_malformed_ids_and_cross_task_mismatch(isolated_db) -> None:
    _eng, _fac, ctx = isolated_db
    saver = SQLAlchemyCheckpointSaver(session_factory=ctx)
    cp = {
        "v": 1,
        "id": "cp-1",
        "ts": "2026-12-18T00:00:00+00:00",
        "channel_values": {},
        "channel_versions": {},
        "versions_seen": {},
    }
    with pytest.raises(CheckpointIntegrityError):
        saver.put({"configurable": {"thread_id": ""}}, cp, {"source": "loop"}, {})  # type: ignore[arg-type]
    with pytest.raises(CheckpointIntegrityError):
        saver.put({"configurable": {"thread_id": "bad\x00id"}}, cp, {"source": "loop"}, {})  # type: ignore[arg-type]
    with pytest.raises(CheckpointIntegrityError):
        saver.put({"configurable": {"thread_id": "t" * 121}}, cp, {"source": "loop"}, {})  # type: ignore[arg-type]

    # Cross-task mismatch: checkpoint row linked to task B while thread_id embeds task A
    with ctx() as db:
        ta = ResearchTask(title="A", question="Q?", status="failed")
        tb = ResearchTask(title="B", question="Q?", status="failed")
        db.add_all([ta, tb])
        db.flush()
        tid_a, tid_b = ta.id, tb.id

    saver.put(
        {"configurable": {"thread_id": f"task-{tid_a}-exec-11111111", "research_task_id": tid_b}},
        cp,  # type: ignore[arg-type]
        {"source": "loop"},  # type: ignore[arg-type]
        {},
    )
    decision = validate_checkpoint_for_resume(task_id=tid_b, session_factory=ctx, saver=saver)
    assert decision.resumable is False
    assert "does not match" in decision.reason
    assert _extract_task_id_from_thread("not-canonical") is None


def test_w41_checkpoint_corrupt_write_blob_fails_closed(isolated_db) -> None:
    _eng, _fac, ctx = isolated_db
    saver = SQLAlchemyCheckpointSaver(session_factory=ctx)
    th = "task-22222222-2222-2222-2222-222222222222-exec-bbbbbbbb"
    saver.put(
        {"configurable": {"thread_id": th}},
        {"v": 1, "id": "cp-w", "ts": "2026-12-18T00:00:00+00:00", "channel_values": {}, "channel_versions": {}, "versions_seen": {}},  # type: ignore[arg-type]
        {"source": "loop"},  # type: ignore[arg-type]
        {},
    )
    saver.put_writes({"configurable": {"thread_id": th, "checkpoint_id": "cp-w"}}, [("ch", "ok")], "lg-1")
    from app.db.models import LangGraphCheckpointWrite

    with ctx() as db:
        w = db.execute(select(LangGraphCheckpointWrite)).scalar_one()
        w.write_type = "json"
        w.write_blob = b"{broken-json"

    with pytest.raises(CheckpointIntegrityError):
        saver.get_tuple({"configurable": {"thread_id": th}})

    # Missing checkpoint id in dict fails closed
    with ctx() as db:
        row = db.execute(select(LangGraphCheckpoint)).scalar_one()
        row.checkpoint_type = "json"
        row.checkpoint_blob = b'{"no_id": true}'
    with pytest.raises(CheckpointIntegrityError):
        saver.get_tuple({"configurable": {"thread_id": th}})


@pytest.mark.asyncio
async def test_w41_checkpoint_concurrent_async_reads_and_writes(isolated_db) -> None:
    _eng, _fac, ctx = isolated_db
    saver = SQLAlchemyCheckpointSaver(session_factory=ctx)

    async def _worker(idx: int) -> None:
        th = f"concurrent-thread-{idx}"
        cfg = await saver.aput(
            {"configurable": {"thread_id": th}},
            {"v": 1, "id": f"cp-{idx}", "ts": "2026-12-18T00:00:00+00:00", "channel_values": {"idx": idx}, "channel_versions": {}, "versions_seen": {}},  # type: ignore[arg-type]
            {"source": "loop"},  # type: ignore[arg-type]
            {},
        )
        await saver.aput_writes(cfg, [("ch", f"val-{idx}")], f"lg-{idx}")
        tup = await saver.aget_tuple({"configurable": {"thread_id": th}})
        assert tup is not None and tup.checkpoint["id"] == f"cp-{idx}"
        items = [x async for x in saver.alist({"configurable": {"thread_id": th}})]
        assert len(items) == 1
        await saver.adelete_thread(th)

    await asyncio.gather(*[_worker(i) for i in range(6)])


# ---------------------------------------------------------------------------
# Workstream E: Event service replay, queue overflow, persistence, audit
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_w41_event_service_full_paths(isolated_db) -> None:
    _eng, _fac, ctx = isolated_db
    assert _is_valid_event_id("abc-123_XYZ") is True
    assert _is_valid_event_id("../bad") is False
    assert _is_valid_event_id("") is False

    with patch("app.services.event_service.db_session", side_effect=ctx):
        env1 = persist_event(event_type="stage_progress", stage="intake", message="m1", payload={"k": "v"})
        env2 = persist_event(event_type="stage_progress", stage="search", message="m2")
        assert env1 is not None and env2 is not None
        assert env1.to_sse_data().find("m1") >= 0
        record_audit(action="test.action", resource_type="task", resource_id="r1")

        replayed, found = _load_replay_events(env1.id)
        assert found is True
        assert any(e.id == env2.id for e in replayed)

        missing, m_found = _load_replay_events("does-not-exist")
        assert m_found is False and missing == []

        await emit_and_persist_event(event_type="stage_progress", stage="done", message="m3")

    # Full queue drop-oldest behavior
    broker = EventBroker()
    q = await broker.subscribe(None)
    for i in range(205):
        await broker.publish(
            EventEnvelope(
                id=f"id-{i}",
                task_id=None,
                agent_id=None,
                event_type="stage_progress",
                stage="s",
                severity="info",
                message=f"msg-{i}",
                payload_json={},
                created_at=(datetime.now(UTC) + timedelta(milliseconds=i)).isoformat(),
            )
        )
    assert q.full()
    await broker.unsubscribe(None, q)


# ---------------------------------------------------------------------------
# Workstream E: Ollama client & ollama_service coverage
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_w41_ollama_client_full_error_and_success_paths() -> None:
    def _handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.40.22"})
        if req.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "qwen2.5:7b-instruct",
                            "size": 4683087332,
                            "details": {"family": "qwen2", "parameter_size": "7.6B", "quantization_level": "Q4_K_M"},
                        }
                    ]
                },
            )
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": "not-a-list"})
        if req.url.path == "/api/chat":
            body = json.loads(req.content.decode())
            if body["model"] == "missing":
                return httpx.Response(404)
            if body["model"] == "empty":
                return httpx.Response(200, json={"model": "empty", "message": {"content": "   "}})
            if body["model"] == "boom":
                return httpx.Response(500, text="server error")
            return httpx.Response(
                200,
                json={"model": body["model"], "message": {"content": "OK"}, "prompt_eval_count": 5, "eval_count": 2},
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as http:
        client = OllamaClient("http://127.0.0.1:11434", http_client=http)
        ok, latency, msg = await client.check_health()
        assert ok is True and latency is not None and "0.40.22" in (msg or "")

        models = await client.list_models()
        assert len(models) == 1 and models[0].quantization == "Q4_K_M"

        with pytest.raises(ExternalServiceError):
            await client.list_running_models()
        assert await client.list_running_models(strict=False) == []

        res = await client.chat("qwen2.5:7b-instruct", [{"role": "user", "content": "hi"}], json_mode=True)
        assert res.content == "OK" and res.eval_count == 2

        with pytest.raises(ExternalServiceError):
            await client.chat("", [])
        with pytest.raises(ExternalServiceError, match="not available"):
            await client.chat("missing", [{"role": "user", "content": "hi"}])
        with pytest.raises(ExternalServiceError, match="empty response"):
            await client.chat("empty", [{"role": "user", "content": "hi"}])
        with pytest.raises(ExternalServiceError):
            await client.chat("boom", [{"role": "user", "content": "hi"}])

    # Timeout path
    def _timeout_handler(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    async with httpx.AsyncClient(transport=httpx.MockTransport(_timeout_handler)) as http:
        client = OllamaClient("http://127.0.0.1:11434", http_client=http)
        ok, _, msg = await client.check_health()
        assert ok is False and "timed out" in (msg or "").lower()
        with pytest.raises(ExternalServiceError):
            await client.list_models()
        with pytest.raises(ExternalServiceError, match="timed out"):
            await client.chat("m", [{"role": "user", "content": "hi"}])

    # Markdown fence JSON extraction
    assert extract_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(ValueError):
        extract_json_object("no json here")


@pytest.mark.asyncio
async def test_w41_ollama_service_sync_and_inference(isolated_db) -> None:
    _eng, _fac, ctx = isolated_db
    fake_cfg = {
        "ollama_base_url": "http://127.0.0.1:11434",
        "ollama_default_model": "qwen2.5:7b-instruct",
        "ollama_request_timeout_seconds": 30,
        "ollama_num_ctx": 16384,
    }
    discovered = [
        OllamaModelInfo(
            name="qwen2.5:7b-instruct",
            family="qwen2",
            parameter_size="7.6B",
            quantization="Q4_K_M",
            size_bytes=4683087332,
            details={"family": "qwen2"},
        )
    ]
    with (
        patch("app.services.ollama_service.db_session", side_effect=ctx),
        patch("app.services.ollama_service.get_effective_runtime_config", return_value=fake_cfg),
        patch(
            "app.integrations.ollama.client.OllamaClient.check_health_detailed",
            new=AsyncMock(return_value=OllamaHealthResult(reachable=True, latency_ms=5, status="reachable", message="ok")),
        ),
        patch(
            "app.integrations.ollama.client.OllamaClient.observe_running_models",
            new=AsyncMock(return_value=OllamaRunningModelsResult(status="available", models=[])),
        ),
        patch(
            "app.integrations.ollama.client.OllamaClient.observe_installed_models",
            new=AsyncMock(
                return_value=OllamaInstalledModelsResult(
                    status="available",
                    models=discovered,
                    inventory_complete=True,
                    trustworthy_for_persistence=True,
                )
            ),
        ),
    ):
        status = await ollama_service.sync_and_get_models_status_async()
        assert status.ollama_connected is True
        assert len(status.models) == 1
        assert status.models[0].is_default is True

    # Disconnected status reports error honestly
    with (
        patch("app.services.ollama_service.db_session", side_effect=ctx),
        patch("app.services.ollama_service.get_effective_runtime_config", return_value=fake_cfg),
        patch(
            "app.integrations.ollama.client.OllamaClient.check_health_detailed",
            new=AsyncMock(return_value=OllamaHealthResult(reachable=False, latency_ms=5, status="connection_error", error_code="connection_error", message="refused")),
        ),
    ):
        down = await ollama_service.sync_and_get_models_status_async()
        assert down.ollama_connected is False and down.error == "refused"

    # Inference error path
    with (
        patch("app.services.ollama_service.db_session", side_effect=ctx),
        patch("app.services.ollama_service.get_effective_runtime_config", return_value=fake_cfg),
        patch("app.integrations.ollama.client.OllamaClient.chat", new=AsyncMock(side_effect=ExternalServiceError("boom"))),
    ):
        inf_err = await ollama_service.test_model_inference_async(model_name=None, prompt="hi")
        assert inf_err.success is False and inf_err.error == "boom"

    # Inference success path
    from app.integrations.ollama.client import OllamaGenerationResult

    with (
        patch("app.services.ollama_service.db_session", side_effect=ctx),
        patch("app.services.ollama_service.get_effective_runtime_config", return_value=fake_cfg),
        patch(
            "app.integrations.ollama.client.OllamaClient.chat",
            new=AsyncMock(return_value=OllamaGenerationResult(model="qwen2.5:7b-instruct", content="OK", latency_ms=12)),
        ),
    ):
        inf_ok = await ollama_service.test_model_inference_async(model_name="qwen2.5:7b-instruct", prompt="hi")
        assert inf_ok.success is True and inf_ok.response_text == "OK"
