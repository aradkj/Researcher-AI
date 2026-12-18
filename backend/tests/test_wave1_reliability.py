"""Wave 1 deterministic regression tests (W1-01 through W1-22)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from app.core.config import get_settings
from app.core.exceptions import ConflictError
from app.db.models import Agent, AgentConfiguration, ResearchReport, ResearchTask, TaskExecution
from app.db.repositories.repositories import AgentRepository, TaskRepository
from app.db.session import db_session
from app.integrations.ollama.client import OllamaGenerationResult, OllamaModelInfo
from app.services.report_service import delete_report_files_safely, write_report_files
from app.services.research_service import (
    RESTART_INTERRUPTED_MESSAGE,
    _persist_report_files_after_commit,
    _persist_terminal_state,
    ensure_agent_runnable,
    execution_manager,
    prepare_task_for_start,
    recompute_agent_status,
    recover_interrupted_tasks,
    request_task_cancellation,
    resolve_effective_agent_runtime,
    schedule_task_execution,
)
from app.services.settings_service import get_effective_runtime_config
from fastapi.testclient import TestClient


def _make_task(
    title: str,
    *,
    status: str = "queued",
    model_name: str = "qwen2.5:7b-instruct",
    explicit_override: str | None = None,
) -> tuple[str, str]:
    with db_session() as db:
        agent = AgentRepository(db).ensure_default_researcher("qwen2.5:7b-instruct")
        task = ResearchTask(
            agent_id=agent.id,
            title=title,
            question=f"Research question for {title}?",
            status=status,
            current_stage=status,
            model_name=model_name,
            search_provider="none",
            research_depth="quick",
            max_iterations=1,
            max_searches=1,
            max_sources=2,
            metadata_json={"explicit_model_override": explicit_override} if explicit_override else {},
        )
        TaskRepository(db).create(task)
        return task.id, agent.id


def _fake_graph_factory(
    *,
    started_event: asyncio.Event | None = None,
    release_event: asyncio.Event | None = None,
    tracker: dict[str, Any] | None = None,
    raise_exc: Exception | None = None,
):
    """Create a fake compiled LangGraph runner observing concurrency and cancellation."""

    def _build(deps: Any):
        class _FakeGraph:
            async def ainvoke(self, state: dict[str, Any]) -> dict[str, Any]:
                tid = state["task_id"]
                if tracker is not None:
                    tracker["active"] += 1
                    tracker["max_active"] = max(tracker["max_active"], tracker["active"])
                    tracker["order"].append(tid)
                    tracker["deps"].append(
                        {
                            "task_id": tid,
                            "model_name": state["model_name"],
                            "system_prompt": deps.system_prompt,
                            "temperature": deps.temperature,
                        }
                    )
                if started_event is not None:
                    started_event.set()
                try:
                    if release_event is not None:
                        await release_event.wait()
                    if raise_exc is not None:
                        raise raise_exc
                    return {
                        **state,
                        "status": "completed",
                        "current_stage": "completed",
                        "normalized_question": state["raw_question"],
                        "objective": "Test objective",
                        "title": state["title"],
                        "iteration": 1,
                        "searches_executed": 0,
                        "sources": [],
                        "findings": [],
                        "subquestions": [],
                        "research_plan": {"methodology": "test"},
                        "gaps": [],
                        "contradictions": [],
                        "stage_history": ["intake", "completion"],
                        "executed_queries": [],
                        "search_errors": [],
                        "confidence_level": "insufficient",
                        "confidence_score": 0.1,
                        "executive_summary": "No evidence.",
                        "report_title": state["title"],
                        "report_markdown": f"# {state['title']}\n\nNo evidence.",
                        "report_html": f"<h1>{state['title']}</h1>",
                        "report_json": {"title": state["title"]},
                    }
                finally:
                    if tracker is not None:
                        tracker["active"] -= 1

        return _FakeGraph()

    return _build


@pytest.mark.asyncio
async def test_w1_01_02_concurrency_limit_and_queued_status(isolated_env: Path) -> None:
    execution_manager.reset_for_tests()
    t1, _ = _make_task("Task One")
    t2, _ = _make_task("Task Two")
    started = asyncio.Event()
    release = asyncio.Event()
    tracker: dict[str, Any] = {"active": 0, "max_active": 0, "order": [], "deps": []}

    with (
        patch(
            "app.integrations.ollama.client.OllamaClient.list_models",
            new=AsyncMock(return_value=[OllamaModelInfo(name="qwen2.5:7b-instruct")]),
        ),
        patch(
            "app.services.research_service.build_research_graph",
            side_effect=_fake_graph_factory(started_event=started, release_event=release, tracker=tracker),
        ),
    ):
        schedule_task_execution(t1, _already_validated=True)
        await asyncio.wait_for(started.wait(), timeout=5.0)

        schedule_task_execution(t2, _already_validated=True)
        await asyncio.sleep(0.15)

        with db_session() as db:
            s1 = TaskRepository(db).get(t1)
            s2 = TaskRepository(db).get(t2)
            assert s1 is not None and s1.status == "running"
            assert s2 is not None and s2.status == "queued"
        assert tracker["max_active"] == 1

        release.set()
        await asyncio.gather(*list(execution_manager._running_tasks.values()), return_exceptions=True)

    with db_session() as db:
        assert TaskRepository(db).get(t1).status == "completed"  # type: ignore[union-attr]
        assert TaskRepository(db).get(t2).status == "completed"  # type: ignore[union-attr]
    assert tracker["max_active"] == 1
    execution_manager.reset_for_tests()


@pytest.mark.asyncio
async def test_w1_03_semaphore_released_after_exception(isolated_env: Path) -> None:
    execution_manager.reset_for_tests()
    t1, _ = _make_task("Fail Task")
    t2, _ = _make_task("Followup Task")
    calls = 0

    def _build_sometimes_fail(deps: Any):
        class _G:
            async def ainvoke(self, state: dict[str, Any]) -> dict[str, Any]:
                nonlocal calls
                calls += 1
                if state["task_id"] == t1:
                    raise RuntimeError("boom")
                return {
                    **state,
                    "status": "completed",
                    "current_stage": "completed",
                    "report_markdown": "# OK",
                    "report_html": "<h1>OK</h1>",
                    "report_json": {"ok": True},
                }

        return _G()

    with (
        patch(
            "app.integrations.ollama.client.OllamaClient.list_models",
            new=AsyncMock(return_value=[OllamaModelInfo(name="qwen2.5:7b-instruct")]),
        ),
        patch("app.services.research_service.build_research_graph", side_effect=_build_sometimes_fail),
    ):
        schedule_task_execution(t1, _already_validated=True)
        schedule_task_execution(t2, _already_validated=True)
        await asyncio.gather(*list(execution_manager._running_tasks.values()), return_exceptions=True)

    with db_session() as db:
        assert TaskRepository(db).get(t1).status == "failed"  # type: ignore[union-attr]
        assert TaskRepository(db).get(t2).status == "completed"  # type: ignore[union-attr]
    assert calls == 2
    execution_manager.reset_for_tests()


@pytest.mark.asyncio
async def test_w1_04_14_15_16_cancellation_and_semaphore_release(isolated_env: Path) -> None:
    execution_manager.reset_for_tests()
    t1, _ = _make_task("Running To Cancel")
    t2, _ = _make_task("Queued To Cancel")
    t3, _ = _make_task("Queued To Finish")
    started = asyncio.Event()
    release = asyncio.Event()
    tracker: dict[str, Any] = {"active": 0, "max_active": 0, "order": [], "deps": []}

    with (
        patch(
            "app.integrations.ollama.client.OllamaClient.list_models",
            new=AsyncMock(return_value=[OllamaModelInfo(name="qwen2.5:7b-instruct")]),
        ),
        patch(
            "app.services.research_service.build_research_graph",
            side_effect=_fake_graph_factory(started_event=started, release_event=release, tracker=tracker),
        ),
    ):
        schedule_task_execution(t1, _already_validated=True)
        await asyncio.wait_for(started.wait(), timeout=5.0)
        schedule_task_execution(t2, _already_validated=True)
        schedule_task_execution(t3, _already_validated=True)
        await asyncio.sleep(0.1)

        # W1-14: cancel queued task before it acquires semaphore
        with db_session() as db:
            request_task_cancellation(db, t2)
        # W1-15: cancel running task while blocked in graph.ainvoke
        with db_session() as db:
            request_task_cancellation(db, t1)
        # Idempotent repeated cancel request
        await asyncio.sleep(0.15)
        with db_session() as db:
            again = request_task_cancellation(db, t1)
            assert again.status in {"running", "cancelled"}

        release.set()
        handles = list(execution_manager._running_tasks.values())
        if handles:
            await asyncio.gather(*handles, return_exceptions=True)

    with db_session() as db:
        assert TaskRepository(db).get(t1).status == "cancelled"  # type: ignore[union-attr]
        assert TaskRepository(db).get(t2).status == "cancelled"  # type: ignore[union-attr]
        assert TaskRepository(db).get(t3).status == "completed"  # type: ignore[union-attr]
    # W1-14: t2 must NEVER have entered LLM execution
    assert t2 not in tracker["order"]
    assert t3 in tracker["order"]
    execution_manager.reset_for_tests()


def test_w1_05_agent_status_recomputed_with_two_running_tasks(isolated_env: Path) -> None:
    t1, agent_id = _make_task("Agent Run A", status="running")
    t2, _ = _make_task("Agent Run B", status="running")

    with db_session() as db:
        assert recompute_agent_status(db, agent_id) == "running"
        task1 = TaskRepository(db).get(t1)
        assert task1 is not None
        task1.status = "completed"
        db.flush()
        # Task B is still running -> agent MUST stay running
        assert recompute_agent_status(db, agent_id) == "running"

        task2 = TaskRepository(db).get(t2)
        assert task2 is not None
        task2.status = "completed"
        db.flush()
        assert recompute_agent_status(db, agent_id) == "idle"


def test_w1_06_07_08_startup_recovery_idempotent_and_safe(isolated_env: Path) -> None:
    orphan_id, agent_id = _make_task("Orphan Running", status="running")
    done_id, _ = _make_task("Already Done", status="completed")
    queued_id, _ = _make_task("Still Queued", status="queued")
    cancelled_id, _ = _make_task("Was Cancelled", status="cancelled")

    with db_session() as db:
        agent = db.get(Agent, agent_id)
        assert agent is not None
        agent.status = "running"
        db.add(
            TaskExecution(
                task_id=orphan_id,
                attempt_number=1,
                status="running",
                stage_reached="search",
            )
        )

    first = recover_interrupted_tasks()
    assert first == {"recovered_tasks": 1, "recovered_executions": 1}

    with db_session() as db:
        orphan = TaskRepository(db).get(orphan_id, include_relations=True)
        assert orphan is not None
        assert orphan.status == "failed"
        assert orphan.error_message == RESTART_INTERRUPTED_MESSAGE
        assert orphan.executions[0].status == "failed"
        assert orphan.executions[0].error_message == RESTART_INTERRUPTED_MESSAGE
        assert TaskRepository(db).get(done_id).status == "completed"  # type: ignore[union-attr]
        assert TaskRepository(db).get(queued_id).status == "queued"  # type: ignore[union-attr]
        assert TaskRepository(db).get(cancelled_id).status == "cancelled"  # type: ignore[union-attr]
        assert db.get(Agent, agent_id).status == "idle"  # type: ignore[union-attr]

    # W1-07: idempotent second run
    second = recover_interrupted_tasks()
    assert second == {"recovered_tasks": 0, "recovered_executions": 0}


def test_w1_09_disabled_agent_rejected_with_409(client: TestClient) -> None:
    agents = client.get("/api/v1/agents").json()["items"]
    agent_id = agents[0]["id"]
    assert client.patch(f"/api/v1/agents/{agent_id}", json={"enabled": False}).status_code == 200

    # Service-layer guard
    with db_session() as db, pytest.raises(ConflictError):
        ensure_agent_runnable(db, agent_id)

    # API auto_start=True -> 409
    r_create = client.post(
        "/api/v1/tasks",
        json={"question": "Should fail while disabled", "auto_start": True},
    )
    assert r_create.status_code == 409

    # Create paused task, then attempt /start -> 409
    r_paused = client.post(
        "/api/v1/tasks",
        json={"question": "Created while paused", "auto_start": False},
    )
    assert r_paused.status_code == 201
    tid = r_paused.json()["id"]
    assert client.post(f"/api/v1/tasks/{tid}/start").status_code == 409

    # Re-enable restores runnable check
    assert client.patch(f"/api/v1/agents/{agent_id}", json={"enabled": True}).status_code == 200
    with db_session() as db:
        assert prepare_task_for_start(db, tid).status == "queued"


@pytest.mark.asyncio
async def test_w1_10_11_12_agent_model_prompt_temperature_enforced(isolated_env: Path) -> None:
    execution_manager.reset_for_tests()
    with db_session() as db:
        agent = AgentRepository(db).ensure_default_researcher("qwen2.5:7b-instruct")
        agent.default_model = "custom-agent-model:7b"
        cfg = next(c for c in agent.configurations if c.is_active)
        cfg.is_active = False
        db.add(
            AgentConfiguration(
                agent_id=agent.id,
                config_version=2,
                is_active=True,
                system_prompt="CUSTOM SYSTEM PROMPT FOR TEST",
                temperature="0.7",
                max_iterations=2,
                max_subquestions=3,
                max_searches=4,
                max_sources=5,
            )
        )
        task = ResearchTask(
            agent_id=agent.id,
            title="Config Test",
            question="Verify active config propagation",
            status="queued",
            model_name="",
            search_provider="none",
        )
        TaskRepository(db).create(task)
        db.flush()
        runtime = resolve_effective_agent_runtime(
            db, task=task, effective_settings=get_effective_runtime_config(db)
        )
        task_id = task.id

    assert runtime.model_name == "custom-agent-model:7b"
    assert runtime.system_prompt == "CUSTOM SYSTEM PROMPT FOR TEST"
    assert runtime.temperature == pytest.approx(0.7)

    captured_ollama_calls: list[dict[str, Any]] = []

    async def _mock_chat(self, model, messages, *, temperature=0.2, **_kw):
        captured_ollama_calls.append(
            {"model": model, "system": messages[0]["content"], "temperature": temperature}
        )
        return OllamaGenerationResult(
            model=model,
            content=json.dumps(
                {
                    "title": "Config Test",
                    "normalized_question": "Verify active config propagation",
                    "objective": "Verify config",
                    "key_concepts": ["config"],
                    "subquestions": ["Does it propagate?"],
                    "methodology": "mock",
                    "planned_queries": ["config test"],
                    "quality_criteria": [],
                }
            ),
            latency_ms=5,
        )

    with (
        patch(
            "app.integrations.ollama.client.OllamaClient.list_models",
            new=AsyncMock(return_value=[OllamaModelInfo(name="custom-agent-model:7b")]),
        ),
        patch("app.integrations.ollama.client.OllamaClient.chat", new=_mock_chat),
    ):
        schedule_task_execution(task_id, _already_validated=True)
        await asyncio.gather(*list(execution_manager._running_tasks.values()), return_exceptions=True)

    assert len(captured_ollama_calls) >= 1
    assert captured_ollama_calls[0]["model"] == "custom-agent-model:7b"
    assert captured_ollama_calls[0]["system"] == "CUSTOM SYSTEM PROMPT FOR TEST"
    assert captured_ollama_calls[0]["temperature"] == pytest.approx(0.7)
    execution_manager.reset_for_tests()


@pytest.mark.asyncio
async def test_w1_13_invalid_model_fails_without_fallback(isolated_env: Path) -> None:
    execution_manager.reset_for_tests()
    t_id, _ = _make_task("Missing Model Task", model_name="does-not-exist:99b", explicit_override="does-not-exist:99b")
    with patch(
        "app.integrations.ollama.client.OllamaClient.list_models",
        new=AsyncMock(return_value=[OllamaModelInfo(name="qwen2.5:7b-instruct")]),
    ):
        schedule_task_execution(t_id, _already_validated=True)
        await asyncio.gather(*list(execution_manager._running_tasks.values()), return_exceptions=True)

    with db_session() as db:
        t = TaskRepository(db).get(t_id)
        assert t is not None
        assert t.status == "failed"
        assert "does-not-exist:99b" in (t.error_message or "")
        assert "qwen2.5:7b-instruct" in (t.error_message or "")
    execution_manager.reset_for_tests()


def test_w1_17_overview_and_ready_routes_compatible(client: TestClient) -> None:
    with (
        patch(
            "app.integrations.ollama.client.OllamaClient.check_health",
            new=AsyncMock(return_value=(True, 5, "Ollama reachable")),
        ),
        patch("app.integrations.ollama.client.OllamaClient.list_models", new=AsyncMock(return_value=[])),
    ):
        ov = client.get("/api/v1/dashboard/overview")
        assert ov.status_code == 200
        body = ov.json()
        assert "queued_tasks" in body
        assert any(pt["status"] == "Queued" for pt in body["task_status_series"])

    settings_resp = client.get("/api/v1/settings")
    assert settings_resp.status_code == 200
    assert settings_resp.json()["max_concurrent_research_tasks"] == 1
    assert settings_resp.json()["max_concurrent_outbound_fetches"] == 3
    assert client.get("/api/v1/ready").status_code == 200


def test_w1_18_report_db_commit_failure_leaves_no_orphan_files(isolated_env: Path) -> None:
    reports_dir = get_settings().resolved_reports_dir
    t_id, _ = _make_task("Commit Fail Task", status="running")

    with (
        patch("app.services.research_service.ReportRepository.create", side_effect=RuntimeError("db commit boom")),
        pytest.raises(RuntimeError, match="db commit boom"),
    ):
        _persist_terminal_state(
            task_id=t_id,
            execution_id=None,
            thread_id="th-fail",
            provider_name="none",
            final_status="completed",
            failure_msg=None,
            duration_ms=10,
            final_state={
                "report_title": "Should Not Exist",
                "report_markdown": "# No",
                "report_html": "<h1>No</h1>",
                "report_json": {},
                "sources": [],
                "findings": [],
            },
        )
    assert list(reports_dir.glob("*")) == []


def test_w1_19_report_file_write_failure_cleans_up_and_records_error(isolated_env: Path) -> None:
    reports_dir = isolated_env / "atomic_reports"
    call_count = 0
    orig_replace = __import__("os").replace

    def _fail_second_replace(src, dst):
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            raise OSError("disk full simulated")
        return orig_replace(src, dst)

    with (
        patch("app.services.report_service.os.replace", side_effect=_fail_second_replace),
        pytest.raises(OSError, match="disk full simulated"),
    ):
        write_report_files(
            reports_dir,
            report_id="rep-fail-1",
            title="Atomic Failure Test",
            markdown_content="# MD",
            html_content="<h1>HTML</h1>",
            report_json={"ok": False},
        )
    # Neither partial .md nor stray .tmp should remain
    assert list(reports_dir.glob("*")) == []

    # Verify post-commit failure records explicit error in task metadata
    t_id, _ = _make_task("Post Commit Write Fail", status="completed")
    with db_session() as db:
        rep = ResearchReport(
            task_id=t_id,
            title="R",
            question="Q",
            markdown_content="# R",
            html_content="<h1>R</h1>",
            report_json={},
        )
        db.add(rep)
        db.flush()
        rid = rep.id

    with patch("app.services.research_service.write_report_files", side_effect=OSError("permission denied")):
        _persist_report_files_after_commit(
            reports_dir=reports_dir,
            task_id=t_id,
            file_payload={
                "report_id": rid,
                "title": "R",
                "markdown_content": "# R",
                "html_content": "<h1>R</h1>",
                "report_json": {},
            },
        )

    with db_session() as db:
        t = TaskRepository(db).get(t_id)
        r = db.get(ResearchReport, rid)
        assert t is not None and "permission denied" in t.metadata_json.get("report_file_error", "")
        assert r is not None and r.markdown_path is None


def test_w1_20_21_delete_task_cleans_safe_files_and_blocks_traversal(
    isolated_env: Path, client: TestClient
) -> None:
    reports_dir = get_settings().resolved_reports_dir
    reports_dir.mkdir(parents=True, exist_ok=True)

    # Create external file that MUST NEVER be deleted
    outside_file = isolated_env / "do_not_delete.txt"
    outside_file.write_text("sensitive external file", encoding="utf-8")

    # Shared file referenced by another task's report
    shared_md = reports_dir / "shared.md"
    shared_md.write_text("shared", encoding="utf-8")

    # Task A owns a normal report file + missing file + malicious external path + shared file
    t_a, _ = _make_task("Task A Delete", status="completed")
    t_b, _ = _make_task("Task B Keep", status="completed")
    md_a, html_a, json_a = write_report_files(
        reports_dir,
        report_id="aaaaaaaa",
        title="Task A Report",
        markdown_content="# A",
        html_content="<h1>A</h1>",
        report_json={"a": 1},
    )
    with db_session() as db:
        db.add(
            ResearchReport(
                task_id=t_a,
                title="Task A Report",
                question="Q",
                markdown_path=md_a,
                html_path=str(outside_file),  # malicious path outside reports_dir
                json_path=str(reports_dir / "already_missing.json"),
            )
        )
        db.add(
            ResearchReport(
                task_id=t_a,
                title="Shared Ref A",
                question="Q",
                markdown_path=str(shared_md),
            )
        )
        db.add(
            ResearchReport(
                task_id=t_b,
                title="Shared Ref B",
                question="Q",
                markdown_path=str(shared_md),
            )
        )

    resp = client.delete(f"/api/v1/tasks/{t_a}")
    assert resp.status_code == 204
    assert not Path(md_a).exists()
    assert outside_file.exists()  # W1-21: external file MUST remain untouched
    assert shared_md.exists()  # Shared file referenced by Task B preserved

    # Clean up direct helper traversal test
    deleted, skipped = delete_report_files_safely(
        reports_dir,
        ["../../escape.md", str(outside_file), html_a, json_a],
    )
    assert Path(html_a).exists() is False
    assert Path(json_a).exists() is False
    assert "../../escape.md" in skipped
    assert str(outside_file) in skipped
    assert outside_file.exists()
    assert len(deleted) == 2
