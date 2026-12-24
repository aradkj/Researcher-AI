"""Live PostgreSQL integration, migration & OS-level multiprocessing tests (Phase 7.0.2–7.0.7).

Fail-closed safety: refuses to run if `TEST_POSTGRES_URL` matches `DATABASE_URL`
or does not target a database name containing `test`.

Uses two strictly separate isolated databases:
- `TEST_POSTGRES_URL`: ordinary PG integration, rollback, terminal snapshot & multiprocessing.
- `TEST_POSTGRES_MIGRATION_URL`: genuinely EMPTY DB for Alembic migration certification
  (required explicitly; never falls back to `TEST_POSTGRES_URL`).
"""

from __future__ import annotations

import multiprocessing as mp
import os
from collections.abc import Generator
from typing import Any
from urllib.parse import urlparse

import pytest
from app.core.config import reset_settings_cache
from app.db.base import Base
from app.db.models import ExecutionEvent, ResearchSession, ResearchTask, TaskEventSequence
from app.db.session import db_session, dispose_engine, init_engine
from app.schemas.api import ResearchTaskCreateRequest, ResearchTaskDetailOut
from app.services.event_service import _load_replay_events, _next_task_event_seq, persist_event
from app.services.research_service import (
    _persist_terminal_state,
    _persist_terminal_state_with_diagnostics,
    create_research_task,
    finalize_execution_diagnostics,
    request_task_cancellation_with_event,
)
from sqlalchemy import inspect as sa_inspect
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

PG_URL = os.getenv("TEST_POSTGRES_URL", "").strip()
PG_MIGRATION_URL = os.getenv("TEST_POSTGRES_MIGRATION_URL", "").strip()
APP_DB_URL = os.getenv("DATABASE_URL", "").strip()

ALLOWED_PG_SCHEMES = frozenset({"postgresql", "postgresql+psycopg", "postgresql+psycopg2"})

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(
        not PG_URL,
        reason="TEST_POSTGRES_URL not set; PostgreSQL integration tests require an isolated PG instance.",
    ),
]


def _normalized_pg_identity(url: str) -> tuple[str, int, str]:
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_PG_SCHEMES:
        raise RuntimeError(
            f"Unsupported PostgreSQL URL scheme '{scheme}'. "
            f"Allowed: {sorted(ALLOWED_PG_SCHEMES)}."
        )
    host = (parsed.hostname or "127.0.0.1").lower()
    port = int(parsed.port or 5432)
    db_name = (parsed.path or "").lstrip("/").lower()
    if not db_name:
        raise RuntimeError("PostgreSQL test URL must specify a non-empty database name.")
    return host, port, db_name


def validate_isolated_postgres_url(
    url: str,
    *,
    label: str = "TEST_POSTGRES_URL",
    app_db_url: str | None = None,
) -> tuple[str, int, str]:
    """Fail-closed validation ensuring a URL targets an explicit isolated test PostgreSQL DB."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise RuntimeError(f"{label} must be explicitly configured and non-empty.")
    host, port, db_name = _normalized_pg_identity(cleaned)
    if "test" not in db_name:
        raise RuntimeError(
            f"Refusing to run PG tests via {label} against non-test database '{db_name}'."
        )
    effective_app_url = APP_DB_URL if app_db_url is None else app_db_url.strip()
    if effective_app_url:
        try:
            app_id = _normalized_pg_identity(effective_app_url)
        except RuntimeError:
            app_id = None
        if app_id is not None and (host, port, db_name) == app_id:
            raise RuntimeError(
                f"Refusing to run PG tests via {label} against application DATABASE_URL target."
            )
    return host, port, db_name


def validate_distinct_postgres_targets(
    integration_url: str,
    migration_url: str,
    *,
    app_db_url: str | None = None,
) -> None:
    """Require integration and migration PostgreSQL URLs to target distinct databases."""
    integ_id = validate_isolated_postgres_url(
        integration_url, label="TEST_POSTGRES_URL", app_db_url=app_db_url
    )
    mig_id = validate_isolated_postgres_url(
        migration_url, label="TEST_POSTGRES_MIGRATION_URL", app_db_url=app_db_url
    )
    if integ_id == mig_id:
        raise RuntimeError(
            "TEST_POSTGRES_MIGRATION_URL must target a separate database from TEST_POSTGRES_URL "
            f"(both resolved to {integ_id[0]}:{integ_id[1]}/{integ_id[2]})."
        )


def _assert_safe_isolated_pg_target(url: str) -> None:
    validate_isolated_postgres_url(url, label="TEST_POSTGRES_URL")


def _supervise_pg_workers(
    procs: list[Any],
    out_q: Any,
    *,
    timeout: float = 30.0,
) -> list[dict[str, Any]]:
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
                    f"Timed out waiting for PG worker {idx + 1}/{len(procs)}: {exc}; workers={status}"
                ) from exc
        for p in procs:
            p.join(timeout=timeout)
            if p.is_alive():
                p.terminate()
                p.join(timeout=5)
                raise AssertionError(f"PG worker PID {p.pid} did not exit within {timeout}s.")
            assert p.exitcode == 0, f"PG worker PID {p.pid} exited with code {p.exitcode}"
        return results
    finally:
        for p in procs:
            if p.is_alive():
                p.terminate()
                p.join(timeout=5)
        out_q.close()
        out_q.join_thread()


def _pg_mp_worker(
    pg_url: str,
    task_id: str,
    count: int,
    barrier: Any | None,
    out_q: Any,
) -> None:
    os.environ["DATABASE_URL"] = pg_url
    reset_settings_cache()
    dispose_engine()
    init_engine(pg_url)
    seqs: list[int] = []
    err: str | None = None
    try:
        if barrier is not None:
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
    out_q.put({"pid": os.getpid(), "task_id": task_id, "seqs": seqs, "error": err})


def _pg_rollback_worker(pg_url: str, task_id: str, out_q: Any) -> None:
    from app.db.session import create_db_engine

    eng = create_db_engine(pg_url)
    allocated: int | None = None
    rolled_back = False
    err: str | None = None
    try:
        with sessionmaker(bind=eng, autoflush=False, autocommit=False)() as db:
            allocated = _next_task_event_seq(db, task_id)
            db.add(
                ExecutionEvent(
                    task_id=task_id,
                    event_type="stage_progress",
                    stage="search",
                    severity="info",
                    message="pg-rollback",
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


@pytest.fixture()
def pg_engine() -> Generator[Any, None, None]:
    """Isolated PostgreSQL integration fixture (for CRUD, sequencing, rollback, concurrency)."""
    _assert_safe_isolated_pg_target(PG_URL)
    dispose_engine()
    engine = init_engine(PG_URL)
    Base.metadata.create_all(bind=engine)
    yield engine
    dispose_engine()


SYSTEM_PG_SCHEMAS = frozenset({"pg_catalog", "information_schema", "pg_toast"})


def _is_user_schema(name: str) -> bool:
    low = (name or "").lower()
    if low in SYSTEM_PG_SCHEMAS:
        return False
    return not (low.startswith("pg_temp_") or low.startswith("pg_toast_temp_"))


def find_non_empty_user_objects(engine: Any) -> dict[str, dict[str, list[str]]]:
    """Return any persistent user-created objects across ALL non-system schemas.

    On PostgreSQL, queries `pg_catalog` directly for tables, partitioned tables, views,
    materialized views, foreign tables, sequences, functions/procedures, user-defined
    types/domains/enums, non-default user schemas, and non-builtin extensions.
    Fails closed if catalog inspection cannot complete.
    """
    dialect = getattr(getattr(engine, "dialect", None), "name", "")
    found: dict[str, dict[str, list[str]]] = {}

    if dialect == "postgresql":
        try:
            with engine.connect() as conn:
                # 1. Non-default user-created schemas
                extra_schemas = [
                    r[0]
                    for r in conn.execute(
                        text(
                            "SELECT nspname FROM pg_catalog.pg_namespace "
                            "WHERE nspname NOT IN ('public', 'pg_catalog', 'information_schema', 'pg_toast') "
                            "AND nspname NOT LIKE 'pg_temp_%' AND nspname NOT LIKE 'pg_toast_temp_%' "
                            "ORDER BY nspname"
                        )
                    ).all()
                ]
                if extra_schemas:
                    found["_schemas"] = {"user_schemas": extra_schemas}

                # 2. User-installed extensions (exclude built-in plpgsql)
                exts = [
                    r[0]
                    for r in conn.execute(
                        text("SELECT extname FROM pg_catalog.pg_extension WHERE extname <> 'plpgsql' ORDER BY extname")
                    ).all()
                ]
                if exts:
                    found["_extensions"] = {"extensions": exts}

                # 3. Relations: tables (r), partitioned tables (p), views (v), matviews (m), foreign (f), sequences (S)
                kind_map = {
                    "r": "tables",
                    "p": "partitioned_tables",
                    "v": "views",
                    "m": "materialized_views",
                    "f": "foreign_tables",
                    "S": "sequences",
                }
                rel_rows = conn.execute(
                    text(
                        "SELECT n.nspname, c.relkind, c.relname "
                        "FROM pg_catalog.pg_class c "
                        "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                        "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
                        "AND n.nspname NOT LIKE 'pg_temp_%' AND n.nspname NOT LIKE 'pg_toast_temp_%' "
                        "AND c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S') "
                        "ORDER BY n.nspname, c.relkind, c.relname"
                    )
                ).all()
                for schema, relkind, relname in rel_rows:
                    bucket = kind_map.get(str(relkind), "other_relations")
                    found.setdefault(str(schema), {}).setdefault(bucket, []).append(str(relname))

                # 4. User-defined functions & procedures
                proc_rows = conn.execute(
                    text(
                        "SELECT n.nspname, p.proname "
                        "FROM pg_catalog.pg_proc p "
                        "JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace "
                        "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
                        "AND n.nspname NOT LIKE 'pg_temp_%' AND n.nspname NOT LIKE 'pg_toast_temp_%' "
                        "ORDER BY n.nspname, p.proname"
                    )
                ).all()
                for schema, proname in proc_rows:
                    found.setdefault(str(schema), {}).setdefault("functions", []).append(str(proname))

                # 5. User-defined types, domains, enums, ranges, standalone composites
                type_rows = conn.execute(
                    text(
                        "SELECT n.nspname, t.typname, t.typtype "
                        "FROM pg_catalog.pg_type t "
                        "JOIN pg_catalog.pg_namespace n ON n.oid = t.typnamespace "
                        "LEFT JOIN pg_catalog.pg_class c ON c.oid = t.typrelid "
                        "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
                        "AND n.nspname NOT LIKE 'pg_temp_%' AND n.nspname NOT LIKE 'pg_toast_temp_%' "
                        "AND t.typtype IN ('d', 'e', 'r', 'm', 'c') "
                        "AND (t.typtype <> 'c' OR c.relkind = 'c') "
                        "ORDER BY n.nspname, t.typname"
                    )
                ).all()
                for schema, typname, _typtype in type_rows:
                    found.setdefault(str(schema), {}).setdefault("types", []).append(str(typname))

                # 6. Additional schema-scoped persistent user-created catalog objects
                # (excludes pg_catalog, information_schema, pg_toast, and temp schemas)
                schema_object_queries = [
                    (
                        "operators",
                        "SELECT n.nspname, o.oprname FROM pg_catalog.pg_operator o "
                        "JOIN pg_catalog.pg_namespace n ON n.oid = o.oprnamespace "
                        "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
                        "AND n.nspname NOT LIKE 'pg_temp_%' AND n.nspname NOT LIKE 'pg_toast_temp_%' "
                        "ORDER BY n.nspname, o.oprname",
                    ),
                    (
                        "collations",
                        "SELECT n.nspname, c.collname FROM pg_catalog.pg_collation c "
                        "JOIN pg_catalog.pg_namespace n ON n.oid = c.collnamespace "
                        "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
                        "AND n.nspname NOT LIKE 'pg_temp_%' AND n.nspname NOT LIKE 'pg_toast_temp_%' "
                        "ORDER BY n.nspname, c.collname",
                    ),
                    (
                        "opclasses",
                        "SELECT n.nspname, oc.opcname FROM pg_catalog.pg_opclass oc "
                        "JOIN pg_catalog.pg_namespace n ON n.oid = oc.opcnamespace "
                        "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
                        "AND n.nspname NOT LIKE 'pg_temp_%' AND n.nspname NOT LIKE 'pg_toast_temp_%' "
                        "ORDER BY n.nspname, oc.opcname",
                    ),
                    (
                        "opfamilies",
                        "SELECT n.nspname, ofm.opfname FROM pg_catalog.pg_opfamily ofm "
                        "JOIN pg_catalog.pg_namespace n ON n.oid = ofm.opfnamespace "
                        "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
                        "AND n.nspname NOT LIKE 'pg_temp_%' AND n.nspname NOT LIKE 'pg_toast_temp_%' "
                        "ORDER BY n.nspname, ofm.opfname",
                    ),
                    (
                        "ts_configs",
                        "SELECT n.nspname, tc.cfgname FROM pg_catalog.pg_ts_config tc "
                        "JOIN pg_catalog.pg_namespace n ON n.oid = tc.cfgnamespace "
                        "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
                        "AND n.nspname NOT LIKE 'pg_temp_%' AND n.nspname NOT LIKE 'pg_toast_temp_%' "
                        "ORDER BY n.nspname, tc.cfgname",
                    ),
                    (
                        "ts_dicts",
                        "SELECT n.nspname, td.dictname FROM pg_catalog.pg_ts_dict td "
                        "JOIN pg_catalog.pg_namespace n ON n.oid = td.dictnamespace "
                        "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
                        "AND n.nspname NOT LIKE 'pg_temp_%' AND n.nspname NOT LIKE 'pg_toast_temp_%' "
                        "ORDER BY n.nspname, td.dictname",
                    ),
                    (
                        "conversions",
                        "SELECT n.nspname, cv.conname FROM pg_catalog.pg_conversion cv "
                        "JOIN pg_catalog.pg_namespace n ON n.oid = cv.connamespace "
                        "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
                        "AND n.nspname NOT LIKE 'pg_temp_%' AND n.nspname NOT LIKE 'pg_toast_temp_%' "
                        "ORDER BY n.nspname, cv.conname",
                    ),
                ]
                for bucket, sql in schema_object_queries:
                    for schema, obj_name in conn.execute(text(sql)).all():
                        found.setdefault(str(schema), {}).setdefault(bucket, []).append(str(obj_name))

                # 7. Database-global persistent user-created objects (empty on fresh PG 16 DBs)
                global_object_queries = [
                    (
                        "foreign_data_wrappers",
                        "SELECT fdwname FROM pg_catalog.pg_foreign_data_wrapper ORDER BY fdwname",
                    ),
                    (
                        "foreign_servers",
                        "SELECT srvname FROM pg_catalog.pg_foreign_server ORDER BY srvname",
                    ),
                    (
                        "event_triggers",
                        "SELECT evtname FROM pg_catalog.pg_event_trigger ORDER BY evtname",
                    ),
                    (
                        "publications",
                        "SELECT pubname FROM pg_catalog.pg_publication ORDER BY pubname",
                    ),
                ]
                for bucket, sql in global_object_queries:
                    names = [str(r[0]) for r in conn.execute(text(sql)).all()]
                    if names:
                        found.setdefault("_global", {})[bucket] = names
        except Exception as exc:
            raise RuntimeError(
                f"Fail-closed: unable to inspect PostgreSQL catalog for emptiness: {type(exc).__name__}: {exc}"
            ) from exc
        return found

    try:
        insp = sa_inspect(engine)
        for schema in insp.get_schema_names():
            if not _is_user_schema(schema):
                continue
            tables = sorted(insp.get_table_names(schema=schema))
            views = sorted(insp.get_view_names(schema=schema))
            if tables or views:
                found[schema] = {"tables": tables, "views": views}
    except Exception as exc:
        raise RuntimeError(
            f"Fail-closed: unable to inspect database schema for emptiness: {type(exc).__name__}: {exc}"
        ) from exc
    return found


@pytest.fixture()
def pg_empty_migration_engine() -> Generator[Any, None, None]:
    """Genuinely EMPTY isolated PostgreSQL fixture for Alembic migration certification.

    Never falls back to `TEST_POSTGRES_URL`, never calls `create_all`, and refuses
    to run if ANY table or view already exists in ANY user schema.
    """
    validate_distinct_postgres_targets(PG_URL, PG_MIGRATION_URL)
    dispose_engine()
    engine = init_engine(PG_MIGRATION_URL)
    non_empty = find_non_empty_user_objects(engine)
    if non_empty:
        dispose_engine()
        raise RuntimeError(
            "Migration certification requires a genuinely empty database across all user schemas; "
            f"found objects={non_empty}"
        )
    yield engine
    dispose_engine()


# ---------------------------------------------------------------------------
# Migration Certification (empty DB -> Alembic head)
# ---------------------------------------------------------------------------


def test_pg_alembic_upgrade_head_from_empty_db(pg_empty_migration_engine: Any) -> None:
    from alembic import command
    from alembic.config import Config

    validate_distinct_postgres_targets(PG_URL, PG_MIGRATION_URL)
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", PG_MIGRATION_URL)
    command.upgrade(cfg, "head")

    insp = sa_inspect(pg_empty_migration_engine)
    tables = set(insp.get_table_names())
    expected_tables = {
        "research_tasks",
        "task_executions",
        "research_sessions",
        "execution_events",
        "task_event_sequences",
        "research_reports",
        "research_sources",
        "research_findings",
        "agents",
        "agent_configurations",
        "application_settings",
        "model_configurations",
        "memory_records",
        "langgraph_checkpoints",
        "langgraph_checkpoint_writes",
        "audit_records",
    }
    assert expected_tables.issubset(tables), f"Missing tables: {expected_tables - tables}"

    cols = {c["name"] for c in insp.get_columns("task_event_sequences")}
    assert cols == {"task_id", "last_seq"}
    pk = insp.get_pk_constraint("task_event_sequences")
    assert pk["constrained_columns"] == ["task_id"]
    fks = insp.get_foreign_keys("task_event_sequences")
    assert any(fk["referred_table"] == "research_tasks" for fk in fks)

    with pg_empty_migration_engine.connect() as conn:
        ver = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert ver == "b2d5f8a1c309"

    # Idempotent re-upgrade
    command.upgrade(cfg, "head")

    # Verify event persistence works against the Alembic-migrated schema
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="Post-migration PG smoke test", auto_start=False)
        ).id
    ev = persist_event(event_type="stage_progress", stage="intake", message="migrated", task_id=tid)
    assert ev is not None and ev.event_seq == 1


# ---------------------------------------------------------------------------
# Diagnostics, Cancellation, Sequencing & Rollback
# ---------------------------------------------------------------------------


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


def test_pg_terminal_snapshot_consistency_on_cancel(pg_engine: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="PG terminal snapshot cancel", auto_start=False)
        ).id
    finalized = finalize_execution_diagnostics(
        task_id=tid,
        final_status="cancelled",
        duration_ms=75,
        final_state=None,
    )
    _, _, auth_diag = _persist_terminal_state_with_diagnostics(
        task_id=tid,
        execution_id=None,
        thread_id=f"pg-thr-{tid}",
        provider_name="duckduckgo",
        final_status="cancelled",
        failure_msg=None,
        duration_ms=75,
        final_state=None,
        finalized_diagnostics=finalized,
    )
    with db_session() as db:
        task = db.get(ResearchTask, tid)
        assert task is not None
        assert task.status == "cancelled"
        assert auth_diag == task.execution_diagnostics
        detail = ResearchTaskDetailOut.model_validate(task)
        assert auth_diag == detail.execution_diagnostics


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


def test_pg_event_sequence_uniqueness_and_replay(pg_engine: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="PG seq uniqueness test", auto_start=False)
        ).id
    e1 = persist_event(event_type="stage_progress", stage="intake", message="1", task_id=tid)
    e2 = persist_event(event_type="stage_progress", stage="search", message="2", task_id=tid)
    e3 = persist_event(event_type="stage_progress", stage="synthesis", message="3", task_id=tid)
    assert e1 is not None and e2 is not None and e3 is not None
    assert (e1.event_seq, e2.event_seq, e3.event_seq) == (1, 2, 3)

    replayed, found = _load_replay_events(e1.id, task_id=tid)
    assert found is True
    assert [e.event_seq for e in replayed] == [2, 3]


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


# ---------------------------------------------------------------------------
# True OS-Level Multiprocessing on PostgreSQL (`spawn`)
# ---------------------------------------------------------------------------


def test_pg_two_process_concurrent_event_sequencing(pg_engine: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="PG 2-process seq test", auto_start=False)
        ).id
    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(2)
    out_q = ctx.Queue()
    procs = [
        ctx.Process(target=_pg_mp_worker, args=(PG_URL, tid, 5, barrier, out_q))
        for _ in range(2)
    ]
    results = _supervise_pg_workers(procs, out_q)
    assert len({r["pid"] for r in results}) == 2
    assert os.getpid() not in {r["pid"] for r in results}
    assert all(r["error"] is None for r in results), results
    assert sorted(s for r in results for s in r["seqs"]) == list(range(1, 11))


def test_pg_four_process_concurrent_event_sequencing(pg_engine: Any) -> None:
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
    results = _supervise_pg_workers(procs, out_q)
    assert len({r["pid"] for r in results}) == 4
    assert all(r["error"] is None for r in results), results
    assert sorted(s for r in results for s in r["seqs"]) == list(range(1, 17))


def test_pg_four_process_two_tasks_independent_sequences(pg_engine: Any) -> None:
    with db_session() as db:
        tid1 = create_research_task(
            db, ResearchTaskCreateRequest(question="PG MP Task A", auto_start=False)
        ).id
        tid2 = create_research_task(
            db, ResearchTaskCreateRequest(question="PG MP Task B", auto_start=False)
        ).id
    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(4)
    out_q = ctx.Queue()
    targets = [tid1, tid1, tid2, tid2]
    procs = [
        ctx.Process(target=_pg_mp_worker, args=(PG_URL, targets[i], 3, barrier, out_q))
        for i in range(4)
    ]
    results = _supervise_pg_workers(procs, out_q)
    assert all(r["error"] is None for r in results), results
    assert sorted(s for r in results if r["task_id"] == tid1 for s in r["seqs"]) == [1, 2, 3, 4, 5, 6]
    assert sorted(s for r in results if r["task_id"] == tid2 for s in r["seqs"]) == [1, 2, 3, 4, 5, 6]


def test_pg_mp_process_restart_continuity(pg_engine: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="PG MP restart test", auto_start=False)
        ).id
    ctx = mp.get_context("spawn")
    q1 = ctx.Queue()
    r1 = _supervise_pg_workers([ctx.Process(target=_pg_mp_worker, args=(PG_URL, tid, 3, None, q1))], q1)[0]
    assert r1["error"] is None and r1["seqs"] == [1, 2, 3]

    q2 = ctx.Queue()
    r2 = _supervise_pg_workers([ctx.Process(target=_pg_mp_worker, args=(PG_URL, tid, 3, None, q2))], q2)[0]
    assert r2["error"] is None and r2["pid"] != r1["pid"] and r2["seqs"] == [4, 5, 6]


def test_pg_mp_rollback_leaves_no_orphan_sequence(pg_engine: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="PG MP rollback test", auto_start=False)
        ).id
    ctx = mp.get_context("spawn")
    q1 = ctx.Queue()
    rr = _supervise_pg_workers([ctx.Process(target=_pg_rollback_worker, args=(PG_URL, tid, q1))], q1)[0]
    assert rr["error"] is None and rr["rolled_back"] is True and rr["allocated"] == 1

    q2 = ctx.Queue()
    rn = _supervise_pg_workers([ctx.Process(target=_pg_mp_worker, args=(PG_URL, tid, 2, None, q2))], q2)[0]
    assert rn["error"] is None and rn["seqs"] == [1, 2]
    with db_session() as db:
        row = db.get(TaskEventSequence, tid)
        assert row is not None and row.last_seq == 2


def test_pg_catalog_emptiness_detects_user_objects_and_cleans_up(
    pg_engine: Any,
) -> None:
    """Create representative PG 16 user objects, prove detection, clean up, re-verify absent."""
    eng = pg_engine
    schema = "p82_catalog_probe"
    with eng.begin() as conn:
        conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
    assert schema not in find_non_empty_user_objects(eng)
    assert schema not in find_non_empty_user_objects(eng).get("_schemas", {}).get("user_schemas", [])

    try:
        with eng.begin() as conn:
            conn.execute(text(f"CREATE SCHEMA {schema}"))
            conn.execute(text(f"CREATE TABLE {schema}.probe_tbl (id INT PRIMARY KEY)"))
            conn.execute(
                text(
                    f"CREATE TABLE {schema}.probe_part (id INT) PARTITION BY RANGE (id)"
                )
            )
            conn.execute(text(f"CREATE VIEW {schema}.probe_view AS SELECT 1 AS x"))
            conn.execute(
                text(f"CREATE MATERIALIZED VIEW {schema}.probe_mv AS SELECT 1 AS x")
            )
            conn.execute(text(f"CREATE SEQUENCE {schema}.probe_seq"))
            conn.execute(
                text(
                    f"CREATE FUNCTION {schema}.probe_fn(a INT, b INT) RETURNS INT "
                    "LANGUAGE SQL IMMUTABLE AS $$ SELECT a + b $$"
                )
            )
            conn.execute(
                text(
                    f"CREATE PROCEDURE {schema}.probe_proc() "
                    "LANGUAGE SQL AS $$ SELECT 1 $$"
                )
            )
            conn.execute(text(f"CREATE TYPE {schema}.probe_enum AS ENUM ('a', 'b')"))
            conn.execute(
                text(f"CREATE DOMAIN {schema}.probe_dom AS INT CHECK (VALUE > 0)")
            )
            conn.execute(
                text(f"CREATE TYPE {schema}.probe_comp AS (k TEXT, v INT)")
            )
            conn.execute(
                text(
                    f"CREATE OPERATOR {schema}.===+ "
                    f"(LEFTARG = INT, RIGHTARG = INT, FUNCTION = {schema}.probe_fn)"
                )
            )

        found = find_non_empty_user_objects(eng)
        assert schema in found.get("_schemas", {}).get("user_schemas", [])
        s = found[schema]
        assert "probe_tbl" in s.get("tables", [])
        assert "probe_part" in s.get("partitioned_tables", [])
        assert "probe_view" in s.get("views", [])
        assert "probe_mv" in s.get("materialized_views", [])
        assert "probe_seq" in s.get("sequences", [])
        assert "probe_fn" in s.get("functions", [])
        assert "probe_proc" in s.get("functions", [])
        assert "probe_enum" in s.get("types", [])
        assert "probe_dom" in s.get("types", [])
        assert "probe_comp" in s.get("types", [])
        assert "===+" in s.get("operators", [])
    finally:
        with eng.begin() as conn:
            conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))

    after = find_non_empty_user_objects(eng)
    assert schema not in after
    assert schema not in after.get("_schemas", {}).get("user_schemas", [])
