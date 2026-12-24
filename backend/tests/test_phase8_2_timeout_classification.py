"""Phase 8.2 regression tests for explicit timeout and failure stop_reason classification."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock, patch

import pytest
from app.core.exceptions import (
    ExternalServiceError,
    OllamaConnectionError,
    OllamaTimeoutError,
)
from app.db.models import Agent, ResearchReport, ResearchTask, TaskExecution
from app.db.session import db_session
from app.integrations.search.providers import (
    ProviderRateLimiter,
    ProviderRateLimitError,
    SearchAuthError,
    SearchTransientError,
)
from app.schemas.api import ResearchTaskCreateRequest
from app.services.research_service import (
    _classify_failure_stop_reason,
    _execute_research_task,
    _persist_terminal_state_with_diagnostics,
    create_research_task,
    finalize_execution_diagnostics,
)


@pytest.fixture(autouse=True)
def _use_isolated_env(isolated_env) -> None:
    """Isolate every test in this module on a disposable SQLite database."""


def _create_task(question: str = "What is PEP 703?") -> tuple[str, str]:
    import uuid

    with db_session() as db:
        agent = Agent(
            slug=f"p82-timeout-agent-{uuid.uuid4().hex[:8]}",
            name="P82 Timeout Agent",
            status="idle",
        )
        db.add(agent)
        db.flush()
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(
                question=question,
                agent_id=agent.id,
                research_depth="quick",
                max_iterations=1,
                max_searches=2,
                max_sources=2,
            ),
        )
        return task.id, agent.id


def test_p82_classify_failure_stop_reasons() -> None:
    assert _classify_failure_stop_reason(asyncio.CancelledError()) == "cancelled"
    assert _classify_failure_stop_reason(TimeoutError("timed out")) == "execution_timeout"
    assert _classify_failure_stop_reason(OllamaConnectionError("down")) == "model_failed"
    assert _classify_failure_stop_reason(OllamaTimeoutError("slow")) == "model_failed"
    assert _classify_failure_stop_reason(SearchTransientError("503")) == "search_failed"
    assert _classify_failure_stop_reason(SearchAuthError("401")) == "search_failed"
    assert _classify_failure_stop_reason(ProviderRateLimitError("429")) == "search_failed"
    assert (
        _classify_failure_stop_reason(ExternalServiceError("boom", service="ollama"))
        == "model_failed"
    )
    assert (
        _classify_failure_stop_reason(ExternalServiceError("boom", service="tavily"))
        == "search_failed"
    )
    assert (
        _classify_failure_stop_reason(ExternalServiceError("boom", service="custom"))
        == "provider_failed"
    )
    assert _classify_failure_stop_reason(RuntimeError("unexpected")) == "workflow_failed"


def test_p82_timeout_before_graph_returns_state_persists_execution_timeout() -> None:
    task_id, _ = _create_task()

    diag = finalize_execution_diagnostics(
        task_id=task_id,
        final_status="failed",
        duration_ms=1250,
        final_state=None,
        failure_msg="Research task exceeded execution timeout.",
        stop_reason="execution_timeout",
    )
    assert diag["schema_version"] == "1.0"
    assert diag["terminal"]["execution_status"] == "failed"
    assert diag["terminal"]["stop_reason"] == "execution_timeout"
    assert diag["terminal"]["research_outcome"] == "failed"
    assert diag["terminal"]["completion_summary"] == "Research task exceeded execution timeout."

    report_id, file_payload, auth_diag = _persist_terminal_state_with_diagnostics(
        task_id=task_id,
        execution_id=None,
        thread_id=None,
        provider_name="duckduckgo",
        final_status="failed",
        failure_msg="Research task exceeded execution timeout.",
        duration_ms=1250,
        final_state=None,
        finalized_diagnostics=diag,
        stop_reason="execution_timeout",
    )
    assert report_id is None
    assert file_payload is None
    assert auth_diag["terminal"]["stop_reason"] == "execution_timeout"

    # Survives DB reload (simulated restart)
    with db_session() as db:
        reloaded = db.get(ResearchTask, task_id)
        assert reloaded is not None
        assert reloaded.status == "failed"
        assert reloaded.metadata_json["stop_reason"] == "execution_timeout"
        assert reloaded.execution_diagnostics["terminal"]["stop_reason"] == "execution_timeout"
        assert reloaded.error_message == "Research task exceeded execution timeout."
        assert db.query(ResearchReport).filter(ResearchReport.task_id == task_id).count() == 0


@pytest.mark.asyncio
async def test_p82_timeout_after_partial_diagnostics_preserves_existing_and_rate_limiter() -> None:
    task_id, _ = _create_task()
    rl = ProviderRateLimiter()
    await rl.acquire_slot("duckduckgo", task_id=task_id)
    partial_diag = {
        "schema_version": "1.0",
        "search": {"queries_executed": 1, "partial_execution": True},
    }

    diag = finalize_execution_diagnostics(
        task_id=task_id,
        final_status="failed",
        duration_ms=5000,
        final_state=None,
        failure_msg="Research task exceeded execution timeout.",
        stop_reason="execution_timeout",
        rate_limiter=rl,
        existing_diagnostics=partial_diag,
    )
    assert diag["terminal"]["stop_reason"] == "execution_timeout"
    assert diag["search"]["queries_executed"] == 1
    assert diag["search"]["partial_execution"] is True
    assert "duckduckgo" in diag["rate_limiter"]["providers"]


def test_p82_genuine_search_failure_remains_search_failed() -> None:
    task_id, _ = _create_task()
    diag = finalize_execution_diagnostics(
        task_id=task_id,
        final_status="failed",
        duration_ms=800,
        final_state={"stop_reason": "search_failed", "research_outcome": "failed"},
        failure_msg="All search providers failed.",
    )
    assert diag["terminal"]["stop_reason"] == "search_failed"
    assert diag["terminal"]["research_outcome"] == "failed"


def test_p82_direct_cancellation_remains_cancelled() -> None:
    task_id, _ = _create_task()
    diag = finalize_execution_diagnostics(
        task_id=task_id,
        final_status="cancelled",
        duration_ms=300,
        final_state=None,
        stop_reason="cancelled",
    )
    assert diag["terminal"]["execution_status"] == "cancelled"
    assert diag["terminal"]["stop_reason"] == "cancelled"
    assert diag["terminal"]["research_outcome"] == "cancelled"


def test_p82_idempotent_finalization_preserves_timeout() -> None:
    task_id, _ = _create_task()
    first = finalize_execution_diagnostics(
        task_id=task_id,
        final_status="failed",
        duration_ms=1000,
        final_state=None,
        failure_msg="Research task exceeded execution timeout.",
        stop_reason="execution_timeout",
    )
    second = finalize_execution_diagnostics(
        task_id=task_id,
        final_status="failed",
        duration_ms=1000,
        final_state=None,
        failure_msg="Research task exceeded execution timeout.",
        existing_diagnostics=first,
    )
    assert second["terminal"]["stop_reason"] == "execution_timeout"
    assert second["terminal"] == first["terminal"]


@pytest.mark.asyncio
async def test_p82_execute_research_task_timeout_emits_and_persists_matching_diagnostics() -> None:
    task_id, _ = _create_task()
    captured_events: list[dict] = []

    async def _hanging_ainvoke(*_args, **_kwargs):
        await asyncio.sleep(5)

    async def _timeout_wait_for(coro, *args, **kwargs):
        coro.close()
        raise TimeoutError("simulated timeout")

    fake_graph = MagicMock()
    fake_graph.ainvoke = _hanging_ainvoke

    async def _fake_emit(**kwargs):
        captured_events.append(kwargs)
        return None

    async def _noop_validate(*_args, **_kwargs):
        return None

    with (
        patch("app.services.research_service._validate_model_available", side_effect=_noop_validate),
        patch("app.services.research_service.build_research_graph", return_value=fake_graph),
        patch("app.services.research_service.emit_and_persist_event", side_effect=_fake_emit),
        patch("app.services.research_service.asyncio.wait_for", side_effect=_timeout_wait_for),
    ):
        await _execute_research_task(task_id)

    terminal_events = [e for e in captured_events if e.get("event_type") == "task_failed"]
    assert len(terminal_events) == 1
    sse_payload = terminal_events[0]["payload"]
    assert sse_payload["stop_reason"] == "execution_timeout"
    assert sse_payload["research_outcome"] == "failed"

    with db_session() as db:
        task = db.get(ResearchTask, task_id)
        exec_row = (
            db.query(TaskExecution)
            .filter(TaskExecution.task_id == task_id)
            .order_by(TaskExecution.started_at.desc())
            .first()
        )
        assert task is not None
        assert exec_row is not None
        assert task.status == "failed"
        assert exec_row.status == "failed"
        assert task.metadata_json["stop_reason"] == "execution_timeout"
        assert task.execution_diagnostics == sse_payload["execution_diagnostics"]
        assert db.query(ResearchReport).filter(ResearchReport.task_id == task_id).count() == 0
