"""Phase 7.0.5 — True OS-level multiprocessing concurrency, event integrity & terminal snapshot tests.

Uses `multiprocessing.get_context("spawn")` (Windows-native) with distinct OS worker PIDs,
explicit barriers, bounded timeouts, exit-code checks, and collected exceptions.
"""

from __future__ import annotations

import inspect as py_inspect
import multiprocessing as mp
import os
from pathlib import Path
from typing import Any

import pytest
from app.core.config import reset_settings_cache
from app.db.base import Base
from app.db.models import ExecutionEvent, ResearchSession, ResearchTask, TaskEventSequence
from app.db.repositories.repositories import AgentRepository
from app.db.session import create_db_engine, db_session, dispose_engine, init_engine
from app.schemas.api import ResearchTaskCreateRequest, ResearchTaskDetailOut
from app.services.event_service import (
    _load_replay_events,
    _next_task_event_seq,
    emit_and_persist_event,
    event_broker,
    persist_event,
)
from app.services.research_service import (
    _persist_terminal_state_with_diagnostics,
    create_research_task,
    finalize_execution_diagnostics,
    request_task_cancellation_with_event,
)
from sqlalchemy import inspect, text
from sqlalchemy.orm import sessionmaker

# ---------------------------------------------------------------------------
# Top-level spawnable worker functions (required for Windows & Linux `spawn`)
# ---------------------------------------------------------------------------


def _mp_emit_worker(
    db_url: str,
    task_id: str,
    count: int,
    barrier: Any | None,
    out_q: Any,
    *,
    worker_label: str = "",
) -> None:
    """Independent OS process creating its own SQLAlchemy engine & allocating events."""
    os.environ["DATABASE_URL"] = db_url
    reset_settings_cache()
    init_engine(db_url)
    seqs: list[int] = []
    err: str | None = None
    try:
        if barrier is not None:
            barrier.wait(timeout=20)
        for i in range(count):
            env = persist_event(
                event_type="stage_progress",
                stage="search",
                severity="info",
                message=f"{worker_label}-msg-{i}",
                task_id=task_id,
            )
            if env is None or env.event_seq is None:
                raise RuntimeError(f"persist_event returned None for {worker_label}-{i}")
            seqs.append(env.event_seq)
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
    finally:
        dispose_engine()
        reset_settings_cache()
    out_q.put({"pid": os.getpid(), "task_id": task_id, "seqs": seqs, "error": err})


def _supervise_and_collect(
    procs: list[Any],
    out_q: Any,
    *,
    timeout: float = 30.0,
) -> list[dict[str, Any]]:
    """Supervise spawned workers with bounded join, exit-code checks, and queue cleanup."""
    results: list[dict[str, Any]] = []
    try:
        for p in procs:
            p.start()
        for idx in range(len(procs)):
            try:
                results.append(out_q.get(timeout=timeout))
            except Exception as exc:
                status = [(p.pid, p.exitcode, p.is_alive()) for p in procs]
                raise AssertionError(
                    f"Timed out waiting for worker result {idx + 1}/{len(procs)}: "
                    f"{type(exc).__name__}: {exc}; workers={status}"
                ) from exc
        for p in procs:
            p.join(timeout=timeout)
            if p.is_alive():
                p.terminate()
                p.join(timeout=5)
                raise AssertionError(f"Worker PID {p.pid} did not exit within {timeout}s.")
            assert p.exitcode == 0, f"Worker PID {p.pid} exited with code {p.exitcode}"
        return results
    finally:
        for p in procs:
            if p.is_alive():
                p.terminate()
                p.join(timeout=5)
        out_q.close()
        out_q.join_thread()


def _mp_rollback_worker(db_url: str, task_id: str, out_q: Any) -> None:
    """Independent OS process that allocates a sequence and intentionally rolls back."""
    eng = create_db_engine(db_url)
    SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    allocated: int | None = None
    rolled_back = False
    err: str | None = None
    try:
        with SessionLocal() as db:
            allocated = _next_task_event_seq(db, task_id)
            db.add(
                ExecutionEvent(
                    task_id=task_id,
                    event_type="stage_progress",
                    stage="search",
                    severity="info",
                    message="should-rollback",
                    payload_json={"event_seq": allocated},
                )
            )
            db.flush()
            db.rollback()
            rolled_back = True
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
    finally:
        eng.dispose()
    out_q.put({"pid": os.getpid(), "allocated": allocated, "rolled_back": rolled_back, "error": err})


def _mp_crash_before_commit_worker(db_url: str, task_id: str) -> None:
    """Independent OS process that aborts abruptly mid-transaction via `os._exit(2)`."""
    eng = create_db_engine(db_url)
    SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    with SessionLocal() as db:
        _next_task_event_seq(db, task_id)
        db.flush()
        os._exit(2)


def _init_shared_sqlite_db(tmp_path: Path, name: str = "mp_shared.db") -> tuple[str, str]:
    db_file = tmp_path / name
    db_url = f"sqlite:///{db_file.as_posix()}"
    eng = create_db_engine(db_url)
    Base.metadata.create_all(bind=eng)
    SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    with SessionLocal() as db:
        AgentRepository(db).ensure_default_researcher("stub")
        task = ResearchTask(
            title="MP Task",
            question="True multiprocessing event sequence test",
            normalized_question="True multiprocessing event sequence test",
            status="running",
            current_stage="search",
        )
        db.add(task)
        db.commit()
        tid = task.id
    eng.dispose()
    return db_url, tid


def _create_extra_task(db_url: str, title: str = "MP Task 2") -> str:
    eng = create_db_engine(db_url)
    SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    with SessionLocal() as db:
        task = ResearchTask(
            title=title,
            question=title,
            normalized_question=title,
            status="running",
            current_stage="search",
        )
        db.add(task)
        db.commit()
        tid = task.id
    eng.dispose()
    return tid


# ---------------------------------------------------------------------------
# True OS-Level Multiprocessing Tests (SQLite WAL shared file)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("num_procs", "per_proc"), [(2, 5), (4, 4)])
def test_p705_mp_same_task_unique_contiguous_sequences(
    tmp_path: Path, num_procs: int, per_proc: int
) -> None:
    db_url, tid = _init_shared_sqlite_db(tmp_path, f"mp_same_{num_procs}x{per_proc}.db")
    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(num_procs)
    out_q = ctx.Queue()
    procs = [
        ctx.Process(
            target=_mp_emit_worker,
            args=(db_url, tid, per_proc, barrier, out_q),
            kwargs={"worker_label": f"w{i}"},
        )
        for i in range(num_procs)
    ]
    results = _supervise_and_collect(procs, out_q)

    pids = {r["pid"] for r in results}
    assert len(pids) == num_procs
    assert os.getpid() not in pids
    assert all(r["error"] is None for r in results), results

    all_seqs = [s for r in results for s in r["seqs"]]
    expected = list(range(1, num_procs * per_proc + 1))
    assert sorted(all_seqs) == expected

    # Verify DB row matches exact count
    eng = create_db_engine(db_url)
    with sessionmaker(bind=eng)() as db:
        seq_row = db.get(TaskEventSequence, tid)
        assert seq_row is not None
        assert seq_row.last_seq == num_procs * per_proc
        ev_count = db.query(ExecutionEvent).filter(ExecutionEvent.task_id == tid).count()
        assert ev_count == num_procs * per_proc
    eng.dispose()


def test_p705_mp_four_processes_two_tasks_independent_sequences(tmp_path: Path) -> None:
    db_url, tid1 = _init_shared_sqlite_db(tmp_path, "mp_two_tasks.db")
    tid2 = _create_extra_task(db_url, "MP Task B")
    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(4)
    out_q = ctx.Queue()
    targets = [tid1, tid1, tid2, tid2]
    procs = [
        ctx.Process(
            target=_mp_emit_worker,
            args=(db_url, targets[i], 3, barrier, out_q),
            kwargs={"worker_label": f"w{i}"},
        )
        for i in range(4)
    ]
    results = _supervise_and_collect(procs, out_q)

    assert all(r["error"] is None for r in results), results
    t1_seqs = sorted(s for r in results if r["task_id"] == tid1 for s in r["seqs"])
    t2_seqs = sorted(s for r in results if r["task_id"] == tid2 for s in r["seqs"])
    assert t1_seqs == [1, 2, 3, 4, 5, 6]
    assert t2_seqs == [1, 2, 3, 4, 5, 6]


def test_p705_mp_process_restart_continuity(tmp_path: Path) -> None:
    db_url, tid = _init_shared_sqlite_db(tmp_path, "mp_restart.db")
    ctx = mp.get_context("spawn")

    out_q1 = ctx.Queue()
    p1 = ctx.Process(
        target=_mp_emit_worker,
        args=(db_url, tid, 3, None, out_q1),
        kwargs={"worker_label": "gen1"},
    )
    r1 = _supervise_and_collect([p1], out_q1)[0]
    assert r1["error"] is None
    assert r1["seqs"] == [1, 2, 3]

    out_q2 = ctx.Queue()
    p2 = ctx.Process(
        target=_mp_emit_worker,
        args=(db_url, tid, 3, None, out_q2),
        kwargs={"worker_label": "gen2"},
    )
    r2 = _supervise_and_collect([p2], out_q2)[0]
    assert r2["error"] is None
    assert r2["pid"] != r1["pid"]
    assert r2["seqs"] == [4, 5, 6]


def test_p705_mp_concurrent_legacy_seeding_four_processes(tmp_path: Path) -> None:
    db_url, tid = _init_shared_sqlite_db(tmp_path, "mp_legacy_seed.db")
    eng = create_db_engine(db_url)
    with sessionmaker(bind=eng)() as db:
        for i in range(5):
            db.add(
                ExecutionEvent(
                    task_id=tid,
                    event_type="stage_progress",
                    stage="intake",
                    severity="info",
                    message=f"legacy-{i}",
                    payload_json={},
                )
            )
        db.commit()
    eng.dispose()

    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(4)
    out_q = ctx.Queue()
    procs = [
        ctx.Process(
            target=_mp_emit_worker,
            args=(db_url, tid, 3, barrier, out_q),
            kwargs={"worker_label": f"seed{i}"},
        )
        for i in range(4)
    ]
    results = _supervise_and_collect(procs, out_q)

    assert all(r["error"] is None for r in results), results
    all_seqs = sorted(s for r in results for s in r["seqs"])
    assert all_seqs == list(range(6, 18))


def test_p705_mp_rollback_leaves_no_orphan_sequence(tmp_path: Path) -> None:
    db_url, tid = _init_shared_sqlite_db(tmp_path, "mp_rollback.db")
    ctx = mp.get_context("spawn")

    out_q1 = ctx.Queue()
    pr = ctx.Process(target=_mp_rollback_worker, args=(db_url, tid, out_q1))
    rr = _supervise_and_collect([pr], out_q1)[0]
    assert rr["error"] is None
    assert rr["rolled_back"] is True
    assert rr["allocated"] == 1

    # Next fresh process cleanly gets sequence 1 (no Barrier needed for single worker)
    out_q2 = ctx.Queue()
    p_next = ctx.Process(
        target=_mp_emit_worker,
        args=(db_url, tid, 2, None, out_q2),
        kwargs={"worker_label": "after_rb"},
    )
    rn = _supervise_and_collect([p_next], out_q2)[0]
    assert rn["error"] is None
    assert rn["seqs"] == [1, 2]


def test_p705_mp_abrupt_worker_exit_does_not_corrupt_sequence(tmp_path: Path) -> None:
    db_url, tid = _init_shared_sqlite_db(tmp_path, "mp_crash.db")
    ctx = mp.get_context("spawn")
    p_crash = ctx.Process(target=_mp_crash_before_commit_worker, args=(db_url, tid))
    p_crash.start()
    p_crash.join(timeout=30)
    assert p_crash.exitcode == 2

    out_q = ctx.Queue()
    p_ok = ctx.Process(
        target=_mp_emit_worker,
        args=(db_url, tid, 2, None, out_q),
        kwargs={"worker_label": "recovered"},
    )
    rok = _supervise_and_collect([p_ok], out_q)[0]
    assert rok["error"] is None
    assert rok["seqs"] == [1, 2]


# ---------------------------------------------------------------------------
# Real Alembic Migration Execution on Isolated SQLite Database
# ---------------------------------------------------------------------------


def test_p705_alembic_full_upgrade_from_initial_to_head_sqlite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from alembic import command
    from alembic.config import Config

    db_file = tmp_path / "alembic_fresh.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    reset_settings_cache()

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    eng = create_db_engine(db_url)
    insp = inspect(eng)
    tables = set(insp.get_table_names())
    assert "research_tasks" in tables
    assert "execution_events" in tables
    assert "task_event_sequences" in tables
    with eng.connect() as conn:
        ver = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert ver == "b2d5f8a1c309"
    eng.dispose()
    reset_settings_cache()


# ---------------------------------------------------------------------------
# Event Persistence & SSE Gate Guarantees
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p705_emit_and_persist_event_never_publishes_on_db_failure(
    isolated_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.services.event_service as es

    published: list[Any] = []

    async def fake_publish(env: Any) -> None:
        published.append(env)

    monkeypatch.setattr(es, "persist_event", lambda **_: None)
    monkeypatch.setattr(event_broker, "publish", fake_publish)

    await emit_and_persist_event(
        event_type="task_completed",
        stage="completed",
        message="should not publish",
        task_id="missing-task",
    )
    assert published == []


def test_p705_replay_ordering_preserved_across_multiple_events(isolated_env: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="Replay order integrity test", auto_start=False)
        ).id

    envs = [
        persist_event(event_type="stage_progress", stage="search", message=f"e{i}", task_id=tid)
        for i in range(6)
    ]
    assert all(e is not None for e in envs)
    anchor = envs[1]
    assert anchor is not None
    replayed, found = _load_replay_events(anchor.id, task_id=tid)
    assert found is True
    assert [e.event_seq for e in replayed] == [3, 4, 5, 6]


# ---------------------------------------------------------------------------
# Terminal Snapshot Consistency & Cancellation/Completion Races
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("final_status", "stop_reason", "research_outcome"),
    [
        ("completed", "sufficient_evidence", "sufficient"),
        ("completed", "insufficient_evidence", "insufficient"),
        ("failed", "search_failed", "failed"),
        ("cancelled", "cancelled", "cancelled"),
    ],
)
def test_p705_terminal_snapshot_consistent_across_task_session_and_api(
    isolated_env: Any,
    final_status: str,
    stop_reason: str,
    research_outcome: str,
) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question=f"Consistency {final_status} {stop_reason}", auto_start=False)
        ).id

    finalized = finalize_execution_diagnostics(
        task_id=tid,
        final_status=final_status,
        duration_ms=200,
        final_state={
            "stop_reason": stop_reason,
            "research_outcome": research_outcome,
            "execution_diagnostics": {"search": {"executed_count": 2}},
        },
    )
    _, _, auth_diag = _persist_terminal_state_with_diagnostics(
        task_id=tid,
        execution_id=None,
        thread_id=f"thr-{tid}",
        provider_name="duckduckgo",
        final_status=final_status,
        failure_msg="err" if final_status == "failed" else None,
        duration_ms=200,
        final_state={
            "current_stage": final_status,
            "stop_reason": stop_reason,
            "research_outcome": research_outcome,
            "sources": [],
            "findings": [],
        },
        finalized_diagnostics=finalized,
    )

    with db_session() as db:
        task = db.get(ResearchTask, tid)
        assert task is not None
        detail = ResearchTaskDetailOut.model_validate(task)
        sess = db.query(ResearchSession).filter(ResearchSession.task_id == tid).one()
        assert auth_diag == task.execution_diagnostics
        assert auth_diag == detail.execution_diagnostics
        assert auth_diag == sess.state_snapshot_json["execution_diagnostics"]
        assert auth_diag["terminal"]["execution_status"] == final_status
        assert auth_diag["terminal"]["stop_reason"] == stop_reason


def test_p705_repeated_terminalization_cannot_overwrite_cancelled(isolated_env: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="Cancel wins over late completion", auto_start=False)
        ).id
        t = db.get(ResearchTask, tid)
        assert t is not None
        t.status = "queued"
        db.commit()
        _, ev1 = request_task_cancellation_with_event(db, tid, publish_live=False)
        assert ev1 is not None

    _, _, auth_diag = _persist_terminal_state_with_diagnostics(
        task_id=tid,
        execution_id=None,
        thread_id=f"thr-{tid}",
        provider_name="duckduckgo",
        final_status="completed",
        failure_msg=None,
        duration_ms=500,
        final_state={"stop_reason": "sufficient_evidence", "research_outcome": "sufficient"},
    )
    with db_session() as db:
        task = db.get(ResearchTask, tid)
        assert task is not None
        assert task.status == "cancelled"
        assert auth_diag["terminal"]["execution_status"] == "cancelled"
        cancel_events = (
            db.query(ExecutionEvent)
            .filter(ExecutionEvent.task_id == tid, ExecutionEvent.event_type == "task_cancelled")
            .count()
        )
        assert cancel_events == 1
        assert py_inspect.iscoroutinefunction(emit_and_persist_event)
