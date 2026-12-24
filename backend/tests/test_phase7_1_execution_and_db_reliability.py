"""Phase 7.1 — Comprehensive database isolation, agent selection, memory CRUD,
research execution lifecycle, sufficiency, background task reliability & integration tests.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from app.agents.graph import ResearchGraphDeps, build_research_graph
from app.agents.nodes.common import resolve_stop_reason_and_outcome
from app.agents.nodes.source_collection import make_source_collection_node
from app.core.exceptions import ConflictError, NotFoundError
from app.db.models import Agent, AgentConfiguration, ResearchSession, ResearchTask, TaskExecution
from app.db.repositories.repositories import AgentRepository, TaskRepository
from app.db.session import db_session
from app.integrations.search.providers import SearchProvider, SearchResultItem
from app.schemas.api import ResearchTaskCreateRequest, ResearchTaskDetailOut
from app.services.memory_service import (
    archive_memory,
    create_memory,
    delete_memory,
    get_memory,
    restore_memory,
    update_memory,
)
from app.services.research_service import (
    _persist_terminal_state_with_diagnostics,
    create_research_task,
    ensure_agent_runnable,
    execution_manager,
    prepare_task_for_start,
    recompute_agent_status,
    recover_interrupted_tasks,
    resolve_effective_agent_runtime,
)

from tests.test_phase7_0_2_postgres_integration import (
    validate_distinct_postgres_targets,
    validate_isolated_postgres_url,
)


class _StubProvider(SearchProvider):
    name = "duckduckgo"

    def __init__(self, items: list[SearchResultItem] | None = None) -> None:
        self._items = list(items or [])

    def is_configured(self) -> bool:
        return True

    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        return self._items[:max_results]


class _StubOllama:
    async def chat(self, *args: Any, **kwargs: Any) -> SimpleNamespace:
        return SimpleNamespace(content="{}", model="stub", duration_ms=1)


# ---------------------------------------------------------------------------
# 1. Strict PostgreSQL Database Isolation Guards (12 tests)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "sqlite:///tmp/test.db",
        "mysql+pymysql://u:p@127.0.0.1:3306/test_db",
        "postgresql+psycopg://u:p@127.0.0.1:5432/",
        "postgresql+psycopg://u:p@127.0.0.1:5432/researcher_agent",
        "postgresql+psycopg://u:p@127.0.0.1:5432/production",
    ],
)
def test_p71_pg_isolation_rejects_unsafe_urls(bad_url: str) -> None:
    with pytest.raises(RuntimeError):
        validate_isolated_postgres_url(bad_url, label="TEST_POSTGRES_URL", app_db_url="")


def test_p71_pg_isolation_rejects_matching_app_db_url() -> None:
    app_url = "postgresql+psycopg://u:p@127.0.0.1:5432/researcher_test"
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        validate_isolated_postgres_url(app_url, label="TEST_POSTGRES_URL", app_db_url=app_url)


def test_p71_pg_isolation_rejects_normalized_host_port_match() -> None:
    app_url = "postgresql://u:p@localhost/app_test"
    test_url = "postgresql+psycopg://other:pw@LOCALHOST:5432/APP_TEST"
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        validate_isolated_postgres_url(test_url, label="TEST_POSTGRES_URL", app_db_url=app_url)


def test_p71_pg_distinct_targets_rejects_missing_migration_url() -> None:
    integ = "postgresql+psycopg://u:p@127.0.0.1:5432/researcher_ci_test"
    with pytest.raises(RuntimeError, match="TEST_POSTGRES_MIGRATION_URL"):
        validate_distinct_postgres_targets(integ, "", app_db_url="")


def test_p71_pg_distinct_targets_rejects_identical_integration_and_migration_db() -> None:
    integ = "postgresql+psycopg://u:p@127.0.0.1:5432/researcher_ci_test"
    mig = "postgresql://u:p@127.0.0.1/researcher_ci_test"
    with pytest.raises(RuntimeError, match="separate database"):
        validate_distinct_postgres_targets(integ, mig, app_db_url="")


def test_p71_pg_distinct_targets_accepts_separate_isolated_test_dbs() -> None:
    integ = "postgresql+psycopg://u:p@127.0.0.1:5432/researcher_ci_test"
    mig = "postgresql+psycopg://u:p@127.0.0.1:5432/researcher_ci_migration_test"
    validate_distinct_postgres_targets(
        integ, mig, app_db_url="postgresql+psycopg://u:p@127.0.0.1:5432/researcher_agent"
    )


# ---------------------------------------------------------------------------
# 2. Agent Selection, Configuration & Disabled Guard (6 tests)
# ---------------------------------------------------------------------------


def test_p71_agent_missing_raises_not_found(isolated_env: Any) -> None:
    with db_session() as db, pytest.raises(NotFoundError):
        ensure_agent_runnable(db, "nonexistent-agent-id")


def test_p71_agent_disabled_raises_conflict(isolated_env: Any) -> None:
    with db_session() as db:
        agent = AgentRepository(db).ensure_default_researcher("qwen2.5:7b-instruct")
        agent.enabled = False
        db.commit()
        with pytest.raises(ConflictError, match="disabled"):
            ensure_agent_runnable(db, agent.id)


def test_p71_agent_runtime_respects_explicit_model_override(isolated_env: Any) -> None:
    with db_session() as db:
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(
                question="Model override precedence check",
                model_name="qwen3.5:9b",
                auto_start=False,
            ),
        )
        runtime = resolve_effective_agent_runtime(
            db,
            task=task,
            effective_settings={
                "ollama_default_model": "qwen2.5:7b-instruct",
                "max_research_iterations": 2,
                "max_subquestions": 4,
                "max_searches_per_task": 6,
                "max_sources_per_task": 10,
            },
        )
        assert runtime.model_name == "qwen3.5:9b"


def test_p71_agent_runtime_respects_active_configuration(isolated_env: Any) -> None:
    with db_session() as db:
        agent = AgentRepository(db).ensure_default_researcher("qwen2.5:7b-instruct")
        for c in agent.configurations:
            c.is_active = False
        db.add(
            AgentConfiguration(
                agent_id=agent.id,
                config_version=99,
                is_active=True,
                system_prompt="Custom researcher prompt.",
                max_iterations=3,
                max_subquestions=5,
                max_searches=9,
                max_sources=15,
                temperature="0.4",
            )
        )
        db.commit()
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(question="Active config precedence check", auto_start=False),
        )
        runtime = resolve_effective_agent_runtime(
            db,
            task=task,
            effective_settings={
                "ollama_default_model": "qwen2.5:7b-instruct",
                "max_research_iterations": 1,
                "max_subquestions": 2,
                "max_searches_per_task": 3,
                "max_sources_per_task": 4,
            },
        )
        assert runtime.system_prompt == "Custom researcher prompt."
        assert runtime.temperature == pytest.approx(0.4)
        assert runtime.max_subquestions == 5


def test_p71_recompute_agent_status_running_and_idle(isolated_env: Any) -> None:
    with db_session() as db:
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(question="Agent status toggle test", auto_start=False),
        )
        agent_id = task.agent_id
        task.status = "running"
        assert recompute_agent_status(db, agent_id) == "running"
        task.status = "completed"
        assert recompute_agent_status(db, agent_id) == "idle"


def test_p71_prepare_task_for_start_rejects_completed_task(isolated_env: Any) -> None:
    with db_session() as db:
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(question="Cannot restart completed task", auto_start=False),
        )
        task.status = "completed"
        db.commit()
        with pytest.raises(ConflictError):
            prepare_task_for_start(db, task.id)


# ---------------------------------------------------------------------------
# 3. Memory CRUD & Persistence Lifecycle (6 tests)
# ---------------------------------------------------------------------------


def test_p71_memory_full_crud_lifecycle(isolated_env: Any) -> None:
    with db_session() as db:
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(question="Memory CRUD task link", auto_start=False),
        )
        rec = create_memory(
            db,
            category="research_fact",
            title="Key Finding",
            content="PostgreSQL supports atomic ON CONFLICT upserts.",
            provenance="research_task",
            task_id=task.id,
            importance=4,
        )
        mid = rec.id

    with db_session() as db:
        loaded = get_memory(db, mid)
        assert loaded.title == "Key Finding"
        assert loaded.importance == 4
        updated = update_memory(db, mid, title="Updated Finding", importance=5)
        assert updated.title == "Updated Finding"
        assert updated.importance == 5
        archived = archive_memory(db, mid)
        assert archived.status == "archived"
        restored = restore_memory(db, mid)
        assert restored.status == "active"
        delete_memory(db, mid)

    with db_session() as db, pytest.raises(NotFoundError):
        get_memory(db, mid)


def test_p71_memory_missing_raises_not_found(isolated_env: Any) -> None:
    with db_session() as db, pytest.raises(NotFoundError):
        get_memory(db, "does-not-exist")


def test_p71_memory_rollback_leaves_no_orphan(isolated_env: Any) -> None:
    from app.db.models import MemoryRecord

    created_id: str | None = None
    with pytest.raises(RuntimeError), db_session() as db:
        rec = MemoryRecord(
            category="project_context",
            title="Rollback Mem",
            content="Should roll back cleanly.",
            content_hash="abc123rollbackhash",
            provenance="user",
            importance=3,
        )
        db.add(rec)
        db.flush()
        created_id = rec.id
        raise RuntimeError("force rollback")
    assert created_id is not None
    with db_session() as db, pytest.raises(NotFoundError):
        get_memory(db, created_id)


def test_p71_memory_update_nonexistent_raises_not_found(isolated_env: Any) -> None:
    with db_session() as db, pytest.raises(NotFoundError):
        update_memory(db, "missing-id", title="Nope")


def test_p71_memory_archive_nonexistent_raises_not_found(isolated_env: Any) -> None:
    with db_session() as db, pytest.raises(NotFoundError):
        archive_memory(db, "missing-id")


def test_p71_memory_delete_nonexistent_raises_not_found(isolated_env: Any) -> None:
    with db_session() as db, pytest.raises(NotFoundError):
        delete_memory(db, "missing-id")


# ---------------------------------------------------------------------------
# 4. Research Lifecycle, Sufficiency, Completion & Recovery (10 tests)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "expected_reason", "expected_outcome"),
    [
        ({"cancelled": True}, "cancelled", "cancelled"),
        ({"provider_configured": False, "findings_count": 0}, "provider_unconfigured", "failed"),
        (
            {"provider_configured": False, "findings_count": 2, "supported_or_partial_count": 1},
            "provider_unconfigured",
            "partial",
        ),
        (
            {"provider_configured": False, "findings_count": 2, "supported_or_partial_count": 0},
            "provider_unconfigured",
            "insufficient",
        ),
        ({"has_search_errors": True, "findings_count": 0}, "search_failed", "failed"),
        (
            {"needs_more_research": True, "iteration": 2, "max_iterations": 2, "supported_or_partial_count": 1},
            "max_iterations_reached",
            "partial",
        ),
        (
            {"needs_more_research": True, "searches_executed": 12, "max_searches": 12, "supported_or_partial_count": 0},
            "max_searches_reached",
            "insufficient",
        ),
        (
            {"needs_more_research": True, "has_new_queries": False, "iteration": 1, "max_iterations": 3},
            "no_new_queries",
            "insufficient",
        ),
        (
            {"supported_or_partial_count": 2, "confidence_level": "high", "has_gaps": False},
            "sufficient_evidence",
            "sufficient",
        ),
        (
            {"supported_or_partial_count": 2, "confidence_level": "low", "has_gaps": True},
            "insufficient_evidence",
            "partial",
        ),
    ],
)
def test_p71_stop_reason_and_outcome_matrix(
    kwargs: dict[str, Any],
    expected_reason: str,
    expected_outcome: str,
) -> None:
    reason, outcome, summary = resolve_stop_reason_and_outcome(**kwargs)
    assert reason == expected_reason
    assert outcome == expected_outcome
    assert summary


def test_p71_recover_interrupted_tasks_resets_running_to_failed_and_agent_idle(isolated_env: Any) -> None:
    with db_session() as db:
        repo = TaskRepository(db)
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(question="Interrupted recovery test", auto_start=False),
        )
        task.status = "running"
        execution = TaskExecution(
            task_id=task.id,
            attempt_number=1,
            status="running",
            stage_reached="search",
        )
        repo.add_execution(execution)
        agent = db.get(Agent, task.agent_id)
        assert agent is not None
        agent.status = "running"
        tid, aid, eid = task.id, agent.id, execution.id

    stats = recover_interrupted_tasks()
    assert stats["recovered_tasks"] == 1
    assert stats["recovered_executions"] == 1

    with db_session() as db:
        reloaded_t = db.get(ResearchTask, tid)
        reloaded_e = db.get(TaskExecution, eid)
        reloaded_a = db.get(Agent, aid)
        assert reloaded_t is not None and reloaded_t.status == "failed"
        assert reloaded_e is not None and reloaded_e.status == "failed"
        assert reloaded_a is not None and reloaded_a.status == "idle"


# ---------------------------------------------------------------------------
# 5. Background Task Reliability & Exception Observation (4 tests)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p71_execution_manager_observes_background_exception() -> None:
    async def boom() -> None:
        raise RuntimeError("background boom")

    task_id = "bg-exc-task"
    handle = asyncio.create_task(boom())
    execution_manager.register(task_id, handle)
    await asyncio.sleep(0.02)
    assert not execution_manager.is_task_active(task_id)
    assert not execution_manager.is_cancel_requested(task_id)


@pytest.mark.asyncio
async def test_p71_execution_manager_shutdown_cancels_active_and_resets_limiter() -> None:
    started = asyncio.Event()

    async def sleeper() -> None:
        started.set()
        await asyncio.sleep(30)

    tid = "bg-shutdown-task"
    handle = asyncio.create_task(sleeper())
    execution_manager.register(tid, handle)
    await started.wait()
    sem = await execution_manager.get_rate_limiter().acquire_slot("duckduckgo", task_id=tid)
    execution_manager.get_rate_limiter().release_slot("duckduckgo", sem, task_id=tid)
    await execution_manager.shutdown()
    assert handle.cancelled()
    assert execution_manager.get_rate_limiter().diagnostics()["providers"] == {}


def test_p71_persist_terminal_updates_task_execution_row(isolated_env: Any) -> None:
    with db_session() as db:
        repo = TaskRepository(db)
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(question="TaskExecution terminal update test", auto_start=False),
        )
        ex = TaskExecution(
            task_id=task.id,
            attempt_number=1,
            status="running",
            stage_reached="intake",
        )
        repo.add_execution(ex)
        tid, eid = task.id, ex.id

    _, _, auth_diag = _persist_terminal_state_with_diagnostics(
        task_id=tid,
        execution_id=eid,
        thread_id=f"thr-{tid}",
        provider_name="duckduckgo",
        final_status="completed",
        failure_msg=None,
        duration_ms=321,
        final_state={
            "current_stage": "completed",
            "searches_executed": 2,
            "sources": [],
            "findings": [],
            "stop_reason": "insufficient_evidence",
            "research_outcome": "insufficient",
            "execution_diagnostics": {"schema_version": "1.0", "search": {"executed_count": 2}},
        },
    )
    with db_session() as db:
        reloaded_e = db.get(TaskExecution, eid)
        assert reloaded_e is not None
        assert reloaded_e.status == "completed"
        assert reloaded_e.searches_executed == 2
        assert reloaded_e.duration_ms == 321
        assert auth_diag["terminal"]["research_outcome"] == "insufficient"


def test_p71_research_session_and_api_detail_agree_with_terminal_diag(isolated_env: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db,
            ResearchTaskCreateRequest(question="Session and API agreement", auto_start=False),
        ).id
    _, _, auth = _persist_terminal_state_with_diagnostics(
        task_id=tid,
        execution_id=None,
        thread_id=f"thr-{tid}",
        provider_name="duckduckgo",
        final_status="completed",
        failure_msg=None,
        duration_ms=100,
        final_state={
            "current_stage": "completed",
            "stop_reason": "sufficient_evidence",
            "research_outcome": "sufficient",
            "execution_diagnostics": {"schema_version": "1.0", "search": {"executed_count": 1}},
            "sources": [],
            "findings": [],
        },
    )
    with db_session() as db:
        task = db.get(ResearchTask, tid)
        assert task is not None
        sess = db.query(ResearchSession).filter(ResearchSession.task_id == tid).one()
        detail = ResearchTaskDetailOut.model_validate(task)
        assert detail.execution_diagnostics == auth
        assert sess.state_snapshot_json["execution_diagnostics"] == auth


# ---------------------------------------------------------------------------
# 6. Search-to-Intelligence Handoff (2 tests)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_p71_blocked_ssrf_sources_never_counted_as_active_evidence() -> None:
    deps = ResearchGraphDeps(
        ollama=_StubOllama(),  # type: ignore[arg-type]
        search_provider=_StubProvider(),
        resolve_dns_for_fetch=False,
    )
    node = make_source_collection_node(deps)
    out = await node(
        {
            "max_sources": 3,
            "raw_search_results": [
                {"url": "http://127.0.0.1/secret", "title": "bad1"},
                {"url": "http://169.254.169.254/latest/meta-data", "title": "bad2"},
            ],
        }
    )
    sc = out["execution_diagnostics"]["source_collection"]
    assert sc["blocked_count"] == 2
    assert sc["active_sources_count"] == 0
    assert sc["retrieval_attempts"] == 0


@pytest.mark.asyncio
async def test_p71_compiled_graph_preserves_diagnostics_and_stop_reason() -> None:
    deps = ResearchGraphDeps(
        ollama=_StubOllama(),  # type: ignore[arg-type]
        search_provider=_StubProvider([]),
        resolve_dns_for_fetch=False,
    )
    graph = build_research_graph(deps)
    out = await graph.ainvoke(
        {
            "task_id": "p71-graph-handoff",
            "raw_question": "Test graph handoff?",
            "title": "Handoff",
            "model_name": "stub",
            "search_provider_name": "duckduckgo",
            "max_iterations": 1,
            "max_searches": 2,
            "max_sources": 2,
        }
    )
    diag = out["execution_diagnostics"]
    assert diag["schema_version"] == "1.0"
    assert "search" in diag
    assert "source_collection" in diag
    assert "terminal" in diag
    assert out["status"] == "completed"
    assert out["research_outcome"] in {"insufficient", "partial", "sufficient"}
