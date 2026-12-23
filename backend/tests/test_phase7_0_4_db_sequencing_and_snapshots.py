"""Phase 7.0.4 — DB-coordinated event sequencing, authoritative terminal snapshots & concurrency tests."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest
from app.db.models import ExecutionEvent, ResearchTask, TaskEventSequence
from app.db.session import db_session
from app.schemas.api import ResearchTaskCreateRequest, ResearchTaskDetailOut
from app.services.event_service import _next_task_event_seq, persist_event
from app.services.research_service import (
    _persist_terminal_state_with_diagnostics,
    create_research_task,
    finalize_execution_diagnostics,
)
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker


def test_p704_db_event_seq_survives_restart_with_zero_memory_state(isolated_env: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="DB seq restart survival", auto_start=False)
        ).id

    e1 = persist_event(event_type="stage_progress", stage="intake", message="1", task_id=tid)
    e2 = persist_event(event_type="stage_progress", stage="search", message="2", task_id=tid)
    assert e1 is not None and e2 is not None
    assert (e1.event_seq, e2.event_seq) == (1, 2)

    # Confirm authoritative counter lives in DB table `task_event_sequences`
    with db_session() as db:
        row = db.get(TaskEventSequence, tid)
        assert row is not None
        assert row.last_seq == 2


def test_p704_db_event_seq_seeds_from_legacy_events(isolated_env: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="Legacy event seeding", auto_start=False)
        ).id
        for i in range(3):
            db.add(
                ExecutionEvent(
                    task_id=tid,
                    event_type="stage_progress",
                    stage="search",
                    severity="info",
                    message=f"legacy-{i}",
                    payload_json={},
                )
            )
        db.flush()

    ev = persist_event(event_type="stage_progress", stage="synthesis", message="new", task_id=tid)
    assert ev is not None
    assert ev.event_seq == 4


def test_p704_independent_engines_allocate_unique_monotonic_sequences(tmp_path: Path) -> None:
    """Simulate two independent worker processes using separate SQLAlchemy engines."""
    db_file = tmp_path / "shared_workers.db"
    url = f"sqlite:///{db_file.as_posix()}"

    from app.db.base import Base
    from app.db.repositories.repositories import AgentRepository

    def _make_engine() -> Any:
        eng = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

        @event.listens_for(eng, "connect")
        def _set_busy(dbapi_conn: Any, _rec: Any) -> None:
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=30000")
            cur.close()

        return eng

    eng_a = _make_engine()
    eng_b = _make_engine()
    Base.metadata.create_all(bind=eng_a)

    SessionA = sessionmaker(bind=eng_a)
    SessionB = sessionmaker(bind=eng_b)

    with SessionA() as db:
        AgentRepository(db).ensure_default_researcher("stub")
        task = ResearchTask(
            title="Multi-worker",
            question="Concurrent sequence test",
            normalized_question="Concurrent sequence test",
            status="running",
            current_stage="search",
        )
        db.add(task)
        db.commit()
        tid = task.id

    results: list[int] = []
    errors: list[Exception] = []
    lock = threading.Lock()
    barrier = threading.Barrier(2)

    def worker(sess_factory: Any, count: int) -> None:
        try:
            barrier.wait()
            for _ in range(count):
                with sess_factory() as db:
                    seq = _next_task_event_seq(db, tid)
                    db.add(
                        ExecutionEvent(
                            task_id=tid,
                            event_type="stage_progress",
                            stage="search",
                            severity="info",
                            message=f"seq-{seq}",
                            payload_json={"event_seq": seq},
                        )
                    )
                    db.commit()
                    with lock:
                        results.append(seq)
        except Exception as exc:
            with lock:
                errors.append(exc)

    ta = threading.Thread(target=worker, args=(SessionA, 8))
    tb = threading.Thread(target=worker, args=(SessionB, 8))
    ta.start()
    tb.start()
    ta.join()
    tb.join()

    eng_a.dispose()
    eng_b.dispose()

    assert errors == []
    assert len(results) == 16
    assert sorted(results) == list(range(1, 17))


def test_p704_event_seq_rollback_does_not_commit_orphan_sequence(isolated_env: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="Seq rollback test", auto_start=False)
        ).id

    with pytest.raises(RuntimeError), db_session() as db:
        seq = _next_task_event_seq(db, tid)
        assert seq == 1
        raise RuntimeError("simulated insert failure")

    # Because transaction rolled back, next allocated sequence is cleanly 1 again
    ev = persist_event(event_type="stage_progress", stage="intake", message="after-rollback", task_id=tid)
    assert ev is not None
    assert ev.event_seq == 1


def test_p704_authoritative_terminal_snapshot_matches_merged_db_and_api(isolated_env: Any) -> None:
    """P7.3-AUD-02: returned authoritative snapshot includes pre-existing DB diagnostics."""
    with db_session() as db:
        task = create_research_task(
            db, ResearchTaskCreateRequest(question="Authoritative terminal snapshot test", auto_start=False)
        )
        task.metadata_json = {
            "execution_diagnostics": {
                "schema_version": "1.0",
                "search": {"executed_count": 3, "ok_count": 2},
                "source_collection": {"active_sources_count": 2},
            }
        }
        db.commit()
        tid = task.id

    finalized = finalize_execution_diagnostics(
        task_id=tid,
        final_status="cancelled",
        duration_ms=111,
        final_state=None,
    )
    # Pre-persist object does NOT yet contain prior DB `search`/`source_collection`
    assert "search" not in finalized

    _, _, authoritative = _persist_terminal_state_with_diagnostics(
        task_id=tid,
        execution_id=None,
        thread_id=None,
        provider_name="duckduckgo",
        final_status="cancelled",
        failure_msg=None,
        duration_ms=111,
        final_state=None,
        finalized_diagnostics=finalized,
    )

    # Returned authoritative snapshot MUST contain merged prior DB sections!
    assert authoritative["schema_version"] == "1.0"
    assert authoritative["search"]["executed_count"] == 3
    assert authoritative["source_collection"]["active_sources_count"] == 2
    assert authoritative["terminal"]["execution_status"] == "cancelled"

    with db_session() as db:
        reloaded = db.get(ResearchTask, tid)
        assert reloaded is not None
        detail = ResearchTaskDetailOut.model_validate(reloaded)
        assert authoritative == reloaded.execution_diagnostics
        assert authoritative == detail.execution_diagnostics


def test_p704_cancelled_race_returns_existing_authoritative_diagnostics(isolated_env: Any) -> None:
    with db_session() as db:
        task = create_research_task(
            db, ResearchTaskCreateRequest(question="Cancelled race diag return", auto_start=False)
        )
        task.status = "cancelled"
        task.metadata_json = {
            "execution_diagnostics": {
                "schema_version": "1.0",
                "terminal": {"execution_status": "cancelled", "stop_reason": "cancelled"},
            }
        }
        db.commit()
        tid = task.id

    _, _, authoritative = _persist_terminal_state_with_diagnostics(
        task_id=tid,
        execution_id=None,
        thread_id=None,
        provider_name="duckduckgo",
        final_status="failed",
        failure_msg="late crash",
        duration_ms=5,
        final_state=None,
        finalized_diagnostics={"schema_version": "1.0", "terminal": {"execution_status": "failed"}},
    )
    assert authoritative["terminal"]["execution_status"] == "cancelled"


def test_p704_task_event_sequences_table_cascades_on_task_delete(isolated_env: Any) -> None:
    from sqlalchemy import text

    with db_session() as db:
        task = create_research_task(
            db, ResearchTaskCreateRequest(question="Cascade delete seq row", auto_start=False)
        )
        tid = task.id
    persist_event(event_type="stage_progress", stage="intake", message="hi", task_id=tid)
    with db_session() as db:
        if db.bind is not None and db.bind.dialect.name == "sqlite":
            db.execute(text("PRAGMA foreign_keys=ON"))
        assert db.get(TaskEventSequence, tid) is not None
        t = db.get(ResearchTask, tid)
        assert t is not None
        db.delete(t)
    with db_session() as db:
        assert db.get(TaskEventSequence, tid) is None
