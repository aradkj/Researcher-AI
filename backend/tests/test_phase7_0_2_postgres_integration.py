"""Environment-gated PostgreSQL 16 integration tests for Phase 7.0.2.

Set `TEST_POSTGRES_URL` to an ISOLATED PostgreSQL test database URL (never production)
to execute these checks:

    $env:TEST_POSTGRES_URL = "postgresql+psycopg://user:pass@127.0.0.1:5432/researcher_test"
    pytest tests/test_phase7_0_2_postgres_integration.py -v
"""

from __future__ import annotations

import os
from collections.abc import Generator
from typing import Any

import pytest
from app.db.base import Base
from app.db.models import ExecutionEvent, ResearchSession, ResearchTask
from app.db.session import db_session, dispose_engine, init_engine
from app.schemas.api import ResearchTaskCreateRequest, ResearchTaskDetailOut
from app.services.research_service import (
    _persist_terminal_state,
    create_research_task,
    request_task_cancellation_with_event,
)

PG_URL = os.getenv("TEST_POSTGRES_URL", "").strip()

pytestmark = pytest.mark.skipif(
    not PG_URL,
    reason="TEST_POSTGRES_URL not set; PostgreSQL integration tests require an isolated PG instance.",
)


@pytest.fixture()
def pg_engine() -> Generator[Any, None, None]:
    dispose_engine()
    engine = init_engine(PG_URL)
    Base.metadata.create_all(bind=engine)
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
