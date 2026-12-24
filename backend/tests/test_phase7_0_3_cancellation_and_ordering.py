"""Phase 7.0.3 — Cancellation diagnostics finalization, monotonic event ordering & lifecycle tests."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from app.db.models import ExecutionEvent, ResearchTask
from app.db.session import db_session
from app.integrations.search.providers import (
    ProviderRateLimiter,
    SearchResultItem,
    SearchTransientError,
)
from app.schemas.api import ResearchTaskCreateRequest, ResearchTaskDetailOut
from app.services.event_service import _load_replay_events, persist_event
from app.services.research_service import (
    _persist_terminal_state,
    create_research_task,
    finalize_execution_diagnostics,
)


def test_p703_finalize_preserves_limiter_metrics_when_final_state_is_none() -> None:
    limiter = ProviderRateLimiter(max_concurrency=2)

    async def _acquire_release() -> None:
        sem = await limiter.acquire_slot("tavily", task_id="t-none")
        limiter.release_slot("tavily", sem, task_id="t-none")

    asyncio.run(_acquire_release())

    diag = finalize_execution_diagnostics(
        task_id="t-none",
        final_status="cancelled",
        duration_ms=123,
        final_state=None,
        failure_msg=None,
        rate_limiter=limiter,
    )
    assert diag["schema_version"] == "1.0"
    assert diag["rate_limiter"]["scope"] == "task"
    assert diag["rate_limiter"]["task_id"] == "t-none"
    assert diag["rate_limiter"]["providers"]["tavily"]["acquired_count"] == 1
    assert diag["rate_limiter"]["providers"]["tavily"]["released_count"] == 1
    assert diag["terminal"]["execution_status"] == "cancelled"
    assert diag["terminal"]["stop_reason"] == "cancelled"
    assert diag["terminal"]["duration_ms"] == 123
    assert diag["execution"]["cancelled"] is True
    assert diag["execution"]["partial"] is True
    # Entry removed from in-memory limiter collector
    assert limiter.task_diagnostics("t-none")["providers"] == {}


def test_p703_finalize_is_idempotent_and_preserves_existing_sections() -> None:
    limiter = ProviderRateLimiter(max_concurrency=2)

    async def _work() -> None:
        sem = await limiter.acquire_slot("duckduckgo", task_id="t-idem")
        limiter.release_slot("duckduckgo", sem, task_id="t-idem")

    asyncio.run(_work())

    first = finalize_execution_diagnostics(
        task_id="t-idem",
        final_status="cancelled",
        duration_ms=50,
        final_state={"execution_diagnostics": {"search": {"executed_count": 2}}},
        rate_limiter=limiter,
    )
    second = finalize_execution_diagnostics(
        task_id="t-idem",
        final_status="cancelled",
        duration_ms=55,
        final_state=None,
        rate_limiter=limiter,
        existing_diagnostics=first,
    )
    assert second["search"]["executed_count"] == 2
    assert second["rate_limiter"]["providers"]["duckduckgo"]["acquired_count"] == 1
    assert second["terminal"]["duration_ms"] == 55


def test_p703_finalize_minimal_snapshot_does_not_fabricate_activity() -> None:
    limiter = ProviderRateLimiter(max_concurrency=2)
    diag = finalize_execution_diagnostics(
        task_id="t-empty",
        final_status="cancelled",
        duration_ms=5,
        final_state=None,
        rate_limiter=limiter,
    )
    assert diag["schema_version"] == "1.0"
    assert "search" not in diag
    assert "source_collection" not in diag
    assert "rate_limiter" not in diag
    assert diag["terminal"]["execution_status"] == "cancelled"


def test_p703_finalize_timeout_and_unexpected_exception_outcomes() -> None:
    timeout_diag = finalize_execution_diagnostics(
        task_id="t-timeout",
        final_status="failed",
        duration_ms=30000,
        final_state=None,
        failure_msg="Research task exceeded execution timeout.",
        stop_reason="execution_timeout",
    )
    assert timeout_diag["terminal"]["execution_status"] == "failed"
    assert timeout_diag["terminal"]["stop_reason"] == "execution_timeout"
    assert "timeout" in timeout_diag["terminal"]["completion_summary"].lower()

    exc_diag = finalize_execution_diagnostics(
        task_id="t-exc",
        final_status="failed",
        duration_ms=99,
        final_state=None,
        failure_msg="Unexpected worker crash",
    )
    assert exc_diag["terminal"]["completion_summary"] == "Unexpected worker crash"


@pytest.mark.asyncio
async def test_p703_direct_cancel_while_waiting_persists_cancelled_metric(isolated_env: Any) -> None:
    with db_session() as db:
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(question="Cancel while waiting persistence test", auto_start=False),
        )
        tid = task.id

    limiter = ProviderRateLimiter(max_concurrency=1, max_wait_seconds=5.0)
    holder_sem = await limiter.acquire_slot("tavily", task_id="other-active")
    waiter = asyncio.create_task(limiter.acquire_slot("tavily", task_id=tid))
    await asyncio.sleep(0.01)
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    limiter.release_slot("tavily", holder_sem, task_id="other-active")

    finalized = finalize_execution_diagnostics(
        task_id=tid,
        final_status="cancelled",
        duration_ms=42,
        final_state=None,
        rate_limiter=limiter,
    )
    _persist_terminal_state(
        task_id=tid,
        execution_id=None,
        thread_id=None,
        provider_name="tavily",
        final_status="cancelled",
        failure_msg=None,
        duration_ms=42,
        final_state=None,
        finalized_diagnostics=finalized,
    )

    with db_session() as db:
        reloaded = db.get(ResearchTask, tid)
        assert reloaded is not None
        assert reloaded.status == "cancelled"
        detail = ResearchTaskDetailOut.model_validate(reloaded)
        rl = detail.execution_diagnostics["rate_limiter"]
        assert rl["task_id"] == tid
        assert rl["providers"]["tavily"]["cancelled_count"] == 1
        assert rl["providers"]["tavily"]["acquired_count"] == 0
        # Other active task untouched
        assert limiter.task_diagnostics("other-active")["providers"]["tavily"]["acquired_count"] == 1


def test_p703_persist_terminal_state_preserves_prior_partial_diagnostics(isolated_env: Any) -> None:
    with db_session() as db:
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(question="Partial diagnostics merge on cancel", auto_start=False),
        )
        task.metadata_json = {
            "execution_diagnostics": {
                "schema_version": "1.0",
                "search": {"executed_count": 2, "ok_count": 1},
                "source_collection": {"fetched_count": 1},
            }
        }
        db.commit()
        tid = task.id

    finalized = finalize_execution_diagnostics(
        task_id=tid,
        final_status="cancelled",
        duration_ms=88,
        final_state=None,
        rate_limiter=None,
    )
    _persist_terminal_state(
        task_id=tid,
        execution_id=None,
        thread_id=None,
        provider_name="duckduckgo",
        final_status="cancelled",
        failure_msg=None,
        duration_ms=88,
        final_state=None,
        finalized_diagnostics=finalized,
    )

    with db_session() as db:
        reloaded = db.get(ResearchTask, tid)
        assert reloaded is not None
        diag = reloaded.execution_diagnostics
        assert diag["search"]["executed_count"] == 2
        assert diag["source_collection"]["fetched_count"] == 1
        assert diag["terminal"]["execution_status"] == "cancelled"


def test_p703_persist_terminal_state_cancelled_race_guard_with_finalized_diag(isolated_env: Any) -> None:
    with db_session() as db:
        task = create_research_task(
            db,
            ResearchTaskCreateRequest(question="Cancelled race guard test", auto_start=False),
        )
        task.status = "cancelled"
        db.commit()
        tid = task.id

    _persist_terminal_state(
        task_id=tid,
        execution_id=None,
        thread_id=None,
        provider_name="duckduckgo",
        final_status="failed",
        failure_msg="late error",
        duration_ms=20,
        final_state=None,
        finalized_diagnostics={"schema_version": "1.0", "terminal": {"execution_status": "failed"}},
    )
    with db_session() as db:
        reloaded = db.get(ResearchTask, tid)
        assert reloaded is not None
        assert reloaded.status == "cancelled"


@pytest.mark.asyncio
async def test_p703_cancel_during_retry_backoff_keeps_limiter_metrics_clean() -> None:
    from app.integrations.search.providers import FallbackSearchProvider, SearchProvider

    class _Always503(SearchProvider):
        name = "tavily"

        def is_configured(self) -> bool:
            return True

        async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
            raise SearchTransientError("503", http_status=503, retry_after_seconds=5.0)

    limiter = ProviderRateLimiter(max_concurrency=1)
    started_sleep = asyncio.Event()

    async def slow_sleep(_: float) -> None:
        started_sleep.set()
        await asyncio.sleep(10)

    fb = FallbackSearchProvider(
        providers=[_Always503()],
        max_retries_per_provider=1,
        rate_limiter=limiter,
        task_id="t-retry-cancel",
        sleep_fn=slow_sleep,
    )
    t = asyncio.create_task(fb.search("q"))
    await started_sleep.wait()
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t

    diag = finalize_execution_diagnostics(
        task_id="t-retry-cancel",
        final_status="cancelled",
        duration_ms=10,
        final_state=None,
        rate_limiter=limiter,
    )
    tm = diag["rate_limiter"]["providers"]["tavily"]
    assert tm["acquired_count"] == 1
    assert tm["released_count"] == 1
    assert tm["wait_count"] == 0


def test_p703_concurrent_tasks_only_one_cancelled_no_leak() -> None:
    limiter = ProviderRateLimiter(max_concurrency=2)

    async def _run() -> tuple[dict[str, Any], dict[str, Any]]:
        s1 = await limiter.acquire_slot("duckduckgo", task_id="task-ok")
        s2 = await limiter.acquire_slot("duckduckgo", task_id="task-cancel")
        limiter.release_slot("duckduckgo", s1, task_id="task-ok")
        limiter.release_slot("duckduckgo", s2, task_id="task-cancel")
        d_cancel = finalize_execution_diagnostics(
            task_id="task-cancel",
            final_status="cancelled",
            duration_ms=15,
            final_state=None,
            rate_limiter=limiter,
        )
        d_ok = finalize_execution_diagnostics(
            task_id="task-ok",
            final_status="completed",
            duration_ms=30,
            final_state={"stop_reason": "sufficient_evidence", "research_outcome": "sufficient"},
            rate_limiter=limiter,
        )
        return d_cancel, d_ok

    dc, do = asyncio.run(_run())
    assert dc["rate_limiter"]["task_id"] == "task-cancel"
    assert do["rate_limiter"]["task_id"] == "task-ok"
    assert dc["rate_limiter"]["providers"]["duckduckgo"]["acquired_count"] == 1
    assert do["rate_limiter"]["providers"]["duckduckgo"]["acquired_count"] == 1
    assert limiter.diagnostics()["tracked_tasks"] == 0


def test_p703_event_seq_monotonic_per_task_and_independent_across_tasks(isolated_env: Any) -> None:
    with db_session() as db:
        t1 = create_research_task(
            db, ResearchTaskCreateRequest(question="Seq task one question", auto_start=False)
        ).id
        t2 = create_research_task(
            db, ResearchTaskCreateRequest(question="Seq task two question", auto_start=False)
        ).id

    e1 = persist_event(event_type="stage_progress", stage="intake", message="1", task_id=t1)
    e2 = persist_event(event_type="stage_progress", stage="search", message="2", task_id=t1)
    e3 = persist_event(event_type="task_completed", stage="completed", message="3", task_id=t1)
    f1 = persist_event(event_type="stage_progress", stage="intake", message="1", task_id=t2)
    f2 = persist_event(event_type="task_cancelled", stage="cancelled", message="2", task_id=t2)

    assert e1 is not None and e2 is not None and e3 is not None
    assert f1 is not None and f2 is not None
    assert (e1.event_seq, e2.event_seq, e3.event_seq) == (1, 2, 3)
    assert (f1.event_seq, f2.event_seq) == (1, 2)

    sse_obj = json.loads(e2.to_sse_data())
    assert sse_obj["event_seq"] == 2
    assert sse_obj["payload_json"]["event_seq"] == 2


def test_p703_event_replay_preserves_event_seq(isolated_env: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="Replay seq preservation test", auto_start=False)
        ).id

    first = persist_event(event_type="stage_progress", stage="intake", message="first", task_id=tid)
    second = persist_event(event_type="stage_progress", stage="search", message="second", task_id=tid)
    assert first is not None and second is not None

    replayed, found = _load_replay_events(first.id, task_id=tid)
    assert found is True
    assert len(replayed) == 1
    assert replayed[0].id == second.id
    assert replayed[0].event_seq == second.event_seq


def test_p703_legacy_event_without_event_seq_remains_readable(isolated_env: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="Legacy event without seq test", auto_start=False)
        ).id
        ev = ExecutionEvent(
            task_id=tid,
            event_type="stage_progress",
            stage="search",
            severity="info",
            message="legacy",
            payload_json={"progress": 40},
        )
        db.add(ev)
        db.flush()
        ev_id = ev.id

    ev2 = persist_event(event_type="task_completed", stage="completed", message="done", task_id=tid)
    assert ev2 is not None
    # Seeded from existing DB count (1) -> next seq is 2
    assert ev2.event_seq == 2
    replayed, found = _load_replay_events(ev_id, task_id=tid)
    assert found is True
    assert replayed[0].event_seq == 2


def test_p703_terminal_event_matches_persisted_diagnostics(isolated_env: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="Terminal event matches DB test", auto_start=False)
        ).id

    limiter = ProviderRateLimiter(max_concurrency=2)

    async def _use_limiter() -> None:
        s = await limiter.acquire_slot("duckduckgo", task_id=tid)
        limiter.release_slot("duckduckgo", s, task_id=tid)

    asyncio.run(_use_limiter())
    finalized = finalize_execution_diagnostics(
        task_id=tid,
        final_status="cancelled",
        duration_ms=77,
        final_state=None,
        rate_limiter=limiter,
    )
    _persist_terminal_state(
        task_id=tid,
        execution_id=None,
        thread_id=None,
        provider_name="duckduckgo",
        final_status="cancelled",
        failure_msg=None,
        duration_ms=77,
        final_state=None,
        finalized_diagnostics=finalized,
    )
    ev = persist_event(
        event_type="task_cancelled",
        stage="cancelled",
        severity="warning",
        message="cancelled",
        task_id=tid,
        payload={
            "status": "cancelled",
            "stop_reason": finalized["terminal"]["stop_reason"],
            "research_outcome": finalized["terminal"]["research_outcome"],
            "execution_diagnostics": finalized,
        },
    )
    assert ev is not None
    with db_session() as db:
        reloaded = db.get(ResearchTask, tid)
        assert reloaded is not None
        assert ev.payload_json["execution_diagnostics"] == reloaded.execution_diagnostics


def test_p703_finalize_handles_empty_rate_limiter_after_double_call() -> None:
    limiter = ProviderRateLimiter(max_concurrency=2)
    snap1 = limiter.finalize_task_metrics("never-used")
    snap2 = limiter.finalize_task_metrics("never-used")
    assert snap1["providers"] == {}
    assert snap2["providers"] == {}


def test_p703_event_seq_handles_many_events_without_collision(isolated_env: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="Many events seq uniqueness test", auto_start=False)
        ).id
    seqs = [
        persist_event(event_type="stage_progress", stage="search", message=f"m{i}", task_id=tid).event_seq  # type: ignore[union-attr]
        for i in range(15)
    ]
    assert seqs == list(range(1, 16))


def test_p703_persist_terminal_state_preserves_stop_reason_and_outcome_on_cancel(isolated_env: Any) -> None:
    with db_session() as db:
        tid = create_research_task(
            db, ResearchTaskCreateRequest(question="Cancel stop reason persisted test", auto_start=False)
        ).id
    finalized = finalize_execution_diagnostics(
        task_id=tid,
        final_status="cancelled",
        duration_ms=33,
        final_state=None,
    )
    _persist_terminal_state(
        task_id=tid,
        execution_id=None,
        thread_id=None,
        provider_name="duckduckgo",
        final_status="cancelled",
        failure_msg=None,
        duration_ms=33,
        final_state=None,
        finalized_diagnostics=finalized,
    )
    with db_session() as db:
        reloaded = db.get(ResearchTask, tid)
        assert reloaded is not None
        assert reloaded.stop_reason == "cancelled"
        assert reloaded.research_outcome == "cancelled"
