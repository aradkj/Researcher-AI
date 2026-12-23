"""Environment-gated PostgreSQL 16 integration tests for Phase 7.0.2 / 7.0.3.

Fail-closed safety: refuses to run if `TEST_POSTGRES_URL` matches `DATABASE_URL`
or does not target a database name containing `test`.

Set `TEST_POSTGRES_URL` to an ISOLATED PostgreSQL test database URL (never production):

    $env:TEST_POSTGRES_URL = "postgresql+psycopg://user:pass@127.0.0.1:5432/researcher_test"
    pytest tests/test_phase7_0_2_postgres_integration.py -v
"""

from __future__ import annotations

import os
from collections.abc import Generator
from typing import Any
from urllib.parse import urlparse

import pytest
from app.db.base import Base
from app.db.models import ExecutionEvent, ResearchSession, ResearchTask
from app.db.session import db_session, dispose_engine, init_engine
from app.schemas.api import ResearchTaskCreateRequest, ResearchTaskDetailOut
from app.services.event_service import persist_event
from app.services.research_service import (
    _persist_terminal_state,
    create_research_task,
    request_task_cancellation_with_event,
)

PG_URL = os.getenv("TEST_POSTGRES_URL", "").strip()
APP_DB_URL = os.getenv("DATABASE_URL", "").strip()

pytestmark = pytest.mark.skipif(
    not PG_URL,
    reason="TEST_POSTGRES_URL not set; PostgreSQL integration tests require an isolated PG instance.",
)


def _assert_safe_isolated_pg_target(url: str) -> None:
    if APP_DB_URL and url == APP_DB_URL:
        raise RuntimeError("Refusing to run PG integration tests against DATABASE_URL.")
    db_name = (urlparse(url).path or "").lstrip("/").lower()
    if "test" not in db_name:
        raise RuntimeError(
            f"Refusing to run PG integration tests against non-test database '{db_name}'."
        )


@pytest.fixture()
def pg_engine() -> Generator[Any, None, None]:
    """Isolated PostgreSQL integration fixture (for CRUD, sequencing, rollback, concurrency)."""
    _assert_safe_isolated_pg_target(PG_URL)
    dispose_engine()
    engine = init_engine(PG_URL)
    Base.metadata.create_all(bind=engine)
    yield engine
    dispose_engine()


@pytest.fixture()
def pg_empty_migration_engine() -> Generator[Any, None, None]:
    """Genuinely EMPTY isolated PostgreSQL fixture for Alembic migration certification.

    Refuses to run if application tables already exist (never calls `create_all`).
    """
    from sqlalchemy import inspect as sa_inspect

    _assert_safe_isolated_pg_target(PG_URL)
    dispose_engine()
    engine = init_engine(PG_URL)
    existing = set(sa_inspect(engine).get_table_names())
    forbidden = existing & {"research_tasks", "execution_events", "task_event_sequences", "alembic_version"}
    if forbidden:
        dispose_engine()
        raise RuntimeError(
            f"Migration certification requires a genuinely empty database; found existing tables: {sorted(forbidden)}"
        )
    yield engine
    dispose_engine()


def test_pg_diagnostics_json_roundtrip(pg_engine: Any) -> None:
    with db_session() as db:
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(question="PG diagnostics roundtrip test", auto_start=False),
        )
        tid = task.id

    _persist_terminal_state(
        task_id=tid,
        execution_id=None,
        thread_id=f"pg-thread-{tid}",
        provider_name="duckduckgo",
        final_status="completed",
        failure_msg=None,
        duration_ms=100,
        final_state={
            "current_stage": "completed",
            "stop_reason": "sufficient_evidence",
            "research_outcome": "sufficient",
            "execution_diagnostics": {
                "schema_version": "1.0",
                "search": {"executed_count": 3},
                "source_collection": {"active_sources_count": 2},
                "rate_limiter": {"scope": "task", "task_id": tid, "providers": {}},
            },
            "sources": [],
            "findings": [],
        },
    )

    with db_session() as db:
        reloaded = db.get(ResearchTask, tid)
        assert reloaded is not None
        detail = ResearchTaskDetailOut.model_validate(reloaded)
        assert detail.execution_diagnostics["schema_version"] == "1.0"
        assert detail.execution_diagnostics["search"]["executed_count"] == 3
        sess = db.query(ResearchSession).filter(ResearchSession.task_id == tid).one()
        assert sess.state_snapshot_json["execution_diagnostics"]["schema_version"] == "1.0"


def test_pg_queued_cancellation_idempotency(pg_engine: Any) -> None:
    with db_session() as db:
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(question="PG cancel idempotency test", auto_start=False),
        )
        task.status = "queued"
        db.commit()
        tid = task.id

        t1, ev1 = request_task_cancellation_with_event(db, tid, publish_live=False)
        assert t1.status == "cancelled"
        assert ev1 is not None and ev1.event_type == "task_cancelled"

        t2, ev2 = request_task_cancellation_with_event(db, tid, publish_live=False)
        assert t2.status == "cancelled"
        assert ev2 is None
        events = db.query(ExecutionEvent).filter(ExecutionEvent.task_id == tid).all()
        assert sum(1 for e in events if e.event_type == "task_cancelled") == 1


def test_pg_event_sequence_uniqueness_and_monotonicity(pg_engine: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="PG seq uniqueness test", auto_start=False)
        ).id
    e1 = persist_event(event_type="stage_progress", stage="intake", message="1", task_id=tid)
    e2 = persist_event(event_type="stage_progress", stage="search", message="2", task_id=tid)
    assert e1 is not None and e2 is not None
    assert e1.event_seq is not None and e2.event_seq is not None
    assert e2.event_seq > e1.event_seq


def test_pg_transaction_rollback_preserves_prior_state(pg_engine: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="PG rollback test", auto_start=False)
        ).id
    with pytest.raises(RuntimeError), db_session() as db:
        t = db.get(ResearchTask, tid)
        assert t is not None
        t.status = "failed"
        raise RuntimeError("force rollback")
    with db_session() as db:
        reloaded = db.get(ResearchTask, tid)
        assert reloaded is not None
        assert reloaded.status == "pending"


def _pg_mp_worker(pg_url: str, task_id: str, count: int, barrier: Any, out_q: Any) -> None:
    import os

    from app.core.config import reset_settings_cache

    os.environ["DATABASE_URL"] = pg_url
    reset_settings_cache()
    dispose_engine()
    init_engine(pg_url)
    seqs: list[int] = []
    err: str | None = None
    try:
        barrier.wait(timeout=20)
        for i in range(count):
            env = persist_event(
                event_type="stage_progress",
                stage="search",
                message=f"pg-{os.getpid()}-{i}",
                task_id=task_id,
            )
            if env is None or env.event_seq is None:
                raise RuntimeError("persist_event failed on PostgreSQL")
            seqs.append(env.event_seq)
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
    finally:
        dispose_engine()
        reset_settings_cache()
    out_q.put({"pid": os.getpid(), "seqs": seqs, "error": err})


def test_pg_four_process_concurrent_event_sequencing(pg_engine: Any) -> None:
    import multiprocessing as mp

    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="PG 4-process seq test", auto_start=False)
        ).id
    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(4)
    out_q = ctx.Queue()
    procs = [
        ctx.Process(target=_pg_mp_worker, args=(PG_URL, tid, 4, barrier, out_q))
        for _ in range(4)
    ]
    try:
        for p in procs:
            p.start()
        results = [out_q.get(timeout=30) for _ in procs]
        for p in procs:
            p.join(timeout=30)
            assert p.exitcode == 0, f"PG worker PID {p.pid} exited with code {p.exitcode}"
    finally:
        for p in procs:
            if p.is_alive():
                p.terminate()
                p.join(timeout=5)
        out_q.close()
        out_q.join_thread()
    assert all(r["error"] is None for r in results), results
    all_seqs = sorted(s for r in results for s in r["seqs"])
    assert all_seqs == list(range(1, 17))


def test_pg_alembic_upgrade_head(pg_empty_migration_engine: Any) -> None:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect as sa_inspect
    from sqlalchemy import text

    _assert_safe_isolated_pg_target(PG_URL)
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", PG_URL)
    command.upgrade(cfg, "head")
    tables = set(sa_inspect(pg_empty_migration_engine).get_table_names())
    assert {"research_tasks", "execution_events", "task_event_sequences"}.issubset(tables)
    with pg_empty_migration_engine.connect() as conn:
        ver = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert ver == "b2d5f8a1c309"
