"""Background task orchestration connecting FastAPI, LangGraph, Ollama, Search, and PostgreSQL."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.checkpointer import (
    SQLAlchemyCheckpointSaver,
    validate_checkpoint_for_resume,
)
from app.agents.graph import ResearchGraphDeps, build_research_graph
from app.agents.prompts.templates import SYSTEM_RESEARCHER
from app.core.config import get_settings
from app.core.exceptions import (
    ConflictError,
    ExternalServiceError,
    NotFoundError,
    OllamaTransportError,
    ValidationAppError,
)
from app.core.logging import get_logger
from app.db.models import (
    Agent,
    AgentConfiguration,
    ResearchFinding,
    ResearchReport,
    ResearchTask,
    TaskExecution,
)
from app.db.repositories.repositories import AgentRepository, ReportRepository, TaskRepository
from app.db.session import db_session
from app.integrations.ollama.client import OllamaClient
from app.integrations.search.providers import (
    ProviderRateLimiter,
    ProviderRateLimitError,
    SearchAuthError,
    SearchTransientError,
    build_search_provider,
)
from app.schemas.api import ResearchTaskCreateRequest
from app.services.event_service import (
    EventEnvelope,
    emit_and_persist_event,
    event_broker,
    persist_event,
    record_audit,
)
from app.services.report_service import delete_report_files_safely, write_report_files
from app.services.settings_service import get_effective_runtime_config

logger = get_logger(__name__)

RESTART_INTERRUPTED_MESSAGE = "Interrupted by server restart."
ACTIVE_TASK_STATUSES = frozenset({"pending", "queued", "running"})
TERMINAL_TASK_STATUSES = frozenset({"completed", "failed", "cancelled"})


@dataclass(frozen=True, slots=True)
class EffectiveAgentRuntime:
    """Resolved non-secret runtime settings from agent + active AgentConfiguration."""

    agent_id: str | None
    model_name: str
    system_prompt: str
    temperature: float
    max_iterations: int
    max_subquestions: int
    max_searches: int
    max_sources: int


class ResearchExecutionManager:
    """Service-owned lifecycle manager for concurrency limiters, handles, and cancellation."""

    def __init__(self) -> None:
        self._running_tasks: dict[str, asyncio.Task[None]] = {}
        self._cancel_flags: set[str] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._research_semaphore: asyncio.Semaphore | None = None
        self._research_limit: int = 1
        self._fetch_semaphore: asyncio.Semaphore | None = None
        self._fetch_limit: int = 3
        self._rate_limiter: ProviderRateLimiter = ProviderRateLimiter(
            max_concurrency=2,
            min_interval_seconds=0.0,
            max_waiters=32,
            max_wait_seconds=30.0,
        )

    def get_rate_limiter(self) -> ProviderRateLimiter:
        """Return the process-wide shared search provider rate limiter."""
        return self._rate_limiter

    def _ensure_loop_semaphores(self, *, research_limit: int, fetch_limit: int) -> tuple[asyncio.Semaphore, asyncio.Semaphore]:
        if research_limit < 1 or research_limit > 16:
            raise ValidationAppError("max_concurrent_research_tasks must be between 1 and 16.")
        if fetch_limit < 1 or fetch_limit > 32:
            raise ValidationAppError("max_concurrent_outbound_fetches must be between 1 and 32.")

        loop = asyncio.get_running_loop()
        if self._loop is not loop:
            self._loop = loop
            self._research_semaphore = asyncio.Semaphore(research_limit)
            self._research_limit = research_limit
            self._fetch_semaphore = asyncio.Semaphore(fetch_limit)
            self._fetch_limit = fetch_limit
        else:
            if self._research_semaphore is None or self._research_limit != research_limit:
                self._research_semaphore = asyncio.Semaphore(research_limit)
                self._research_limit = research_limit
            if self._fetch_semaphore is None or self._fetch_limit != fetch_limit:
                self._fetch_semaphore = asyncio.Semaphore(fetch_limit)
                self._fetch_limit = fetch_limit

        assert self._research_semaphore is not None
        assert self._fetch_semaphore is not None
        return self._research_semaphore, self._fetch_semaphore

    def is_task_active(self, task_id: str) -> bool:
        handle = self._running_tasks.get(task_id)
        return handle is not None and not handle.done()

    def is_cancel_requested(self, task_id: str) -> bool:
        return task_id in self._cancel_flags

    def mark_cancelled(self, task_id: str) -> asyncio.Task[None] | None:
        self._cancel_flags.add(task_id)
        handle = self._running_tasks.get(task_id)
        if handle is not None and not handle.done():
            return handle
        return None

    def register(self, task_id: str, handle: asyncio.Task[None]) -> None:
        self._running_tasks[task_id] = handle

        def _cleanup(done: asyncio.Task[None]) -> None:
            if self._running_tasks.get(task_id) is done:
                self._running_tasks.pop(task_id, None)
            self._cancel_flags.discard(task_id)
            if not done.cancelled():
                exc = done.exception()
                if exc is not None:
                    logger.error(
                        "background_research_task_unhandled_exception",
                        task_id=task_id,
                        error=type(exc).__name__,
                    )

        handle.add_done_callback(_cleanup)

    def clear_cancel(self, task_id: str) -> None:
        self._cancel_flags.discard(task_id)

    async def shutdown(self) -> None:
        """Gracefully cancel all tracked queued/running tasks and await their cleanup."""
        handles: list[asyncio.Task[None]] = []
        for task_id, handle in list(self._running_tasks.items()):
            self._cancel_flags.add(task_id)
            if not handle.done():
                handle.cancel()
                handles.append(handle)
        if handles:
            await asyncio.gather(*handles, return_exceptions=True)
        self._running_tasks.clear()
        self._cancel_flags.clear()
        self._loop = None
        self._research_semaphore = None
        self._fetch_semaphore = None
        self._rate_limiter.reset()

    def reset_for_tests(self) -> None:
        """Clear in-memory handles and semaphores between isolated tests."""
        self._running_tasks.clear()
        self._cancel_flags.clear()
        self._loop = None
        self._research_semaphore = None
        self._fetch_semaphore = None
        self._research_limit = 1
        self._fetch_limit = 3
        self._rate_limiter.reset()


execution_manager = ResearchExecutionManager()


def _parse_temperature(raw: str | float | int | None, default: float = 0.2) -> float:
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValidationAppError(f"Invalid agent temperature '{raw}'.") from exc
    if not 0.0 <= value <= 2.0:
        raise ValidationAppError("Agent temperature must be between 0.0 and 2.0.")
    return value


def _depth_defaults(depth: str, effective: dict[str, Any]) -> tuple[int, int, int]:
    max_iter_cap = int(effective["max_research_iterations"])
    max_search_cap = int(effective["max_searches_per_task"])
    max_src_cap = int(effective["max_sources_per_task"])
    if depth == "quick":
        return 1, min(2, max_search_cap), min(6, max_src_cap)
    if depth == "deep":
        return min(3, max(2, max_iter_cap)), max_search_cap, max_src_cap
    return min(2, max_iter_cap), min(6, max_search_cap), min(12, max_src_cap)


def recompute_agent_status(db: Session, agent_id: str | None) -> str | None:
    """Recompute and persist agent status from active running tasks in DB."""
    if not agent_id:
        return None
    db.flush()
    agent = AgentRepository(db).get(agent_id)
    if agent is None:
        return None
    running_count = int(
        db.execute(
            select(func.count(ResearchTask.id)).where(
                ResearchTask.agent_id == agent_id,
                ResearchTask.status == "running",
            )
        ).scalar_one()
    )
    agent.status = "running" if running_count > 0 else "idle"
    db.flush()
    return agent.status


def ensure_agent_runnable(db: Session, agent_id: str | None) -> Agent | None:
    """Service-layer guard preventing disabled agents from executing tasks."""
    if not agent_id:
        return None
    agent = AgentRepository(db).get(agent_id)
    if agent is None:
        raise NotFoundError(f"Agent '{agent_id}' not found.")
    if not agent.enabled:
        raise ConflictError(f"Agent '{agent.name}' is disabled and cannot execute tasks.")
    return agent


def resolve_effective_agent_runtime(
    db: Session,
    *,
    task: ResearchTask,
    effective_settings: dict[str, Any],
) -> EffectiveAgentRuntime:
    """Resolve model, system prompt, temperature, and caps with clear precedence.

    Precedence:
      1. Model: explicit task.model_name > agent.default_model > effective ollama_default_model
      2. Prompt/Temperature: active AgentConfiguration > system defaults
      3. Limits: explicit task fields > active AgentConfiguration > effective settings
    """
    agent = AgentRepository(db).get(task.agent_id) if task.agent_id else None
    active_cfg: AgentConfiguration | None = (
        db.execute(
            select(AgentConfiguration)
            .where(
                AgentConfiguration.agent_id == agent.id,
                AgentConfiguration.is_active.is_(True),
            )
            .order_by(AgentConfiguration.config_version.desc())
        )
        .scalars()
        .first()
        if agent
        else None
    )

    task_model_override = str(task.metadata_json.get("explicit_model_override", "")).strip()
    if task_model_override:
        model_name = task_model_override
    elif agent is not None and agent.default_model.strip():
        model_name = agent.default_model.strip()
    elif task.model_name.strip():
        model_name = task.model_name.strip()
    else:
        model_name = str(effective_settings["ollama_default_model"]).strip()

    system_prompt = (
        active_cfg.system_prompt.strip()
        if (active_cfg and active_cfg.system_prompt.strip())
        else SYSTEM_RESEARCHER
    )
    temperature = _parse_temperature(active_cfg.temperature if active_cfg else None, default=0.2)

    cfg_max_iter = active_cfg.max_iterations if active_cfg else int(effective_settings["max_research_iterations"])
    cfg_max_subq = active_cfg.max_subquestions if active_cfg else int(effective_settings["max_subquestions"])
    cfg_max_searches = active_cfg.max_searches if active_cfg else int(effective_settings["max_searches_per_task"])
    cfg_max_sources = active_cfg.max_sources if active_cfg else int(effective_settings["max_sources_per_task"])

    return EffectiveAgentRuntime(
        agent_id=agent.id if agent else None,
        model_name=model_name,
        system_prompt=system_prompt,
        temperature=temperature,
        max_iterations=max(1, int(task.max_iterations or cfg_max_iter)),
        max_subquestions=max(1, int(cfg_max_subq)),
        max_searches=max(1, int(task.max_searches or cfg_max_searches)),
        max_sources=max(1, int(task.max_sources or cfg_max_sources)),
    )


def recover_interrupted_tasks() -> dict[str, int]:
    """Idempotently recover orphaned `running` tasks and executions after restart."""
    now = datetime.now(UTC)
    affected_agents: set[str] = set()
    recovered_tasks = 0
    recovered_executions = 0

    with db_session() as db:
        stuck_executions = list(
            db.execute(select(TaskExecution).where(TaskExecution.status == "running")).scalars().all()
        )
        for execution in stuck_executions:
            execution.status = "failed"
            execution.stage_reached = "failed"
            execution.error_message = RESTART_INTERRUPTED_MESSAGE
            execution.finished_at = now
            recovered_executions += 1

        stuck_tasks = list(
            db.execute(select(ResearchTask).where(ResearchTask.status == "running")).scalars().all()
        )
        for task in stuck_tasks:
            task.status = "failed"
            task.current_stage = "failed"
            task.error_message = RESTART_INTERRUPTED_MESSAGE
            task.completed_at = now
            recovered_tasks += 1
            if task.agent_id:
                affected_agents.add(task.agent_id)

        # Also check any agent still marked running with zero running tasks
        running_agents = list(
            db.execute(select(Agent).where(Agent.status == "running")).scalars().all()
        )
        for agent in running_agents:
            affected_agents.add(agent.id)

        for agent_id in affected_agents:
            recompute_agent_status(db, agent_id)

    if recovered_tasks or recovered_executions:
        logger.warning(
            "startup_recovered_interrupted_tasks",
            recovered_tasks=recovered_tasks,
            recovered_executions=recovered_executions,
            affected_agents=len(affected_agents),
        )
    return {
        "recovered_tasks": recovered_tasks,
        "recovered_executions": recovered_executions,
    }


def create_research_task(db: Session, payload: ResearchTaskCreateRequest) -> ResearchTask:
    """Create and persist a new ResearchTask record."""
    settings = get_settings()
    effective = get_effective_runtime_config(db, settings)
    agent_repo = AgentRepository(db)
    agent = agent_repo.ensure_default_researcher(str(effective["ollama_default_model"]))
    if payload.auto_start:
        ensure_agent_runnable(db, agent.id)

    active_cfg = next((c for c in agent.configurations if c.is_active), None)
    effective_for_depth = dict(effective)
    if active_cfg is not None:
        effective_for_depth["max_research_iterations"] = active_cfg.max_iterations
        effective_for_depth["max_searches_per_task"] = active_cfg.max_searches
        effective_for_depth["max_sources_per_task"] = active_cfg.max_sources

    task_repo = TaskRepository(db)
    d_iter, d_searches, d_sources = _depth_defaults(payload.research_depth, effective_for_depth)
    title = (payload.title or payload.question.strip()[:90]).strip()
    explicit_model = (payload.model_name or "").strip()
    model_name = explicit_model or agent.default_model.strip() or str(effective["ollama_default_model"]).strip()
    provider_name = (payload.search_provider or effective["search_provider"]).strip()

    task = ResearchTask(
        agent_id=agent.id,
        title=title[:200],
        question=payload.question.strip(),
        normalized_question=payload.question.strip(),
        status="pending",
        current_stage="queued",
        progress=0,
        model_name=model_name,
        search_provider=provider_name,
        research_depth=payload.research_depth,
        max_iterations=payload.max_iterations or d_iter,
        max_searches=payload.max_searches or d_searches,
        max_sources=payload.max_sources or d_sources,
        metadata_json={"explicit_model_override": explicit_model} if explicit_model else {},
    )
    task_repo.create(task)
    db.commit()
    db.refresh(task)
    record_audit(
        action="task.create",
        resource_type="research_task",
        resource_id=task.id,
        details={"model": model_name, "provider": provider_name, "depth": payload.research_depth},
    )
    return task


def is_task_running(task_id: str) -> bool:
    """Return True if an asyncio execution handle for `task_id` is currently active."""
    return execution_manager.is_task_active(task_id)


def prepare_task_for_start(db: Session, task_id: str) -> ResearchTask:
    """Validate agent state and transition task to `queued` before scheduling."""
    task = TaskRepository(db).get(task_id)
    if task is None:
        raise NotFoundError(f"Task '{task_id}' not found.")
    if is_task_running(task.id):
        raise ConflictError(f"Task '{task.id}' is already running or queued.")
    if task.status not in {"pending", "queued", "failed", "cancelled"}:
        raise ConflictError(f"Cannot start task in status '{task.status}'.")
    ensure_agent_runnable(db, task.agent_id)

    task.cancel_requested = False
    task.status = "queued"
    task.current_stage = "queued"
    task.progress = 0
    task.error_message = None
    db.commit()
    db.refresh(task)
    record_audit(action="task.start", resource_type="research_task", resource_id=task.id)
    return task


def schedule_task_execution(
    task_id: str,
    *,
    _already_validated: bool = False,
    resume_thread_id: str | None = None,
) -> None:
    """Schedule background execution of a task, preventing duplicate concurrent runs."""
    if is_task_running(task_id):
        raise ConflictError(f"Task '{task_id}' is already running or queued.")
    if not _already_validated:
        with db_session() as db:
            task = TaskRepository(db).get(task_id)
            if task is None:
                raise NotFoundError(f"Task '{task_id}' not found.")
            ensure_agent_runnable(db, task.agent_id)
            if task.status == "pending":
                task.status = "queued"
                task.current_stage = "queued"

    execution_manager.clear_cancel(task_id)
    handle = asyncio.create_task(
        _execute_research_task(task_id, resume_thread_id=resume_thread_id),
        name=f"research-task-{task_id[:8]}",
    )
    execution_manager.register(task_id, handle)


def prepare_task_for_resume(db: Session, task_id: str) -> tuple[ResearchTask, str]:
    """Validate task + checkpoint integrity before scheduling an explicit resume."""
    decision = validate_checkpoint_for_resume(task_id=task_id)
    if not decision.resumable or not decision.thread_id:
        raise ConflictError(f"Cannot resume task '{task_id}': {decision.reason}")
    task = TaskRepository(db).get(task_id)
    if task is None:
        raise NotFoundError(f"Task '{task_id}' not found.")
    if is_task_running(task.id):
        raise ConflictError(f"Task '{task.id}' is already running or queued.")
    ensure_agent_runnable(db, task.agent_id)
    task.cancel_requested = False
    task.status = "queued"
    task.current_stage = decision.current_stage or "queued"
    task.error_message = None
    db.commit()
    db.refresh(task)
    record_audit(
        action="task.resume",
        resource_type="research_task",
        resource_id=task.id,
        details={"thread_id": decision.thread_id, "checkpoint_id": decision.checkpoint_id},
    )
    return task, decision.thread_id


def request_task_cancellation(db: Session, task_id: str) -> ResearchTask:
    """Signal and actively cancel a queued or running task."""
    task, _ = request_task_cancellation_with_event(db, task_id)
    return task


def request_task_cancellation_with_event(
    db: Session,
    task_id: str,
    *,
    publish_live: bool = True,
) -> tuple[ResearchTask, EventEnvelope | None]:
    """Signal and actively cancel a queued or running task, emitting terminal event for queued cancels."""
    repo = TaskRepository(db)
    task = repo.get(task_id)
    if task is None:
        raise NotFoundError(f"Task '{task_id}' not found.")
    if task.status in TERMINAL_TASK_STATUSES:
        # Idempotent cancellation for already-cancelled tasks
        if task.status == "cancelled":
            return task, None
        raise ConflictError(f"Task '{task_id}' is already in terminal state '{task.status}'.")

    task.cancel_requested = True
    queued_cancelled = False
    handle = execution_manager.mark_cancelled(task_id)
    if handle is None and task.status in {"pending", "queued"}:
        task.status = "cancelled"
        task.current_stage = "cancelled"
        task.completed_at = datetime.now(UTC)
        meta = dict(task.metadata_json or {})
        existing_diag = dict(meta.get("execution_diagnostics") or {})
        existing_diag["terminal"] = {
            "execution_status": "cancelled",
            "stop_reason": "cancelled",
            "research_outcome": "cancelled",
            "completion_summary": "Research task was cancelled before execution began.",
        }
        meta["execution_diagnostics"] = existing_diag
        meta["stop_reason"] = "cancelled"
        meta["research_outcome"] = "cancelled"
        task.metadata_json = meta
        recompute_agent_status(db, task.agent_id)
        queued_cancelled = True
    db.commit()
    db.refresh(task)

    envelope: EventEnvelope | None = None
    if queued_cancelled:
        envelope = persist_event(
            event_type="task_cancelled",
            stage="cancelled",
            severity="warning",
            message="Task cancelled while queued.",
            task_id=task.id,
            agent_id=task.agent_id,
            payload={
                "status": "cancelled",
                "stop_reason": "cancelled",
                "research_outcome": "cancelled",
                "execution_diagnostics": task.execution_diagnostics,
            },
        )
        if envelope is not None and publish_live:
            try:
                loop = asyncio.get_running_loop()
                loop.create_task(event_broker.publish(envelope))
            except RuntimeError:
                pass

    if handle is not None:
        handle.cancel()

    record_audit(
        action="task.cancel",
        resource_type="research_task",
        resource_id=task.id,
    )
    return task, envelope


def delete_task_with_cleanup(db: Session, task_id: str) -> dict[str, Any]:
    """Delete a non-running task and safely remove unreferenced report files after DB commit."""
    repo = TaskRepository(db)
    task = repo.get(task_id, include_relations=True)
    if task is None:
        raise NotFoundError(f"Task '{task_id}' not found.")
    if is_task_running(task.id) or task.status == "running":
        raise ConflictError("Cannot delete a running task. Cancel it first.")

    candidate_paths: list[str | None] = []
    for report in task.reports:
        candidate_paths.extend([report.markdown_path, report.html_path, report.json_path])

    # Collect paths still referenced by OTHER tasks' reports so shared paths are never deleted
    other_rows = db.execute(
        select(
            ResearchReport.markdown_path,
            ResearchReport.html_path,
            ResearchReport.json_path,
        ).where(ResearchReport.task_id != task_id)
    ).all()
    protected_paths: set[Path] = set()
    for row in other_rows:
        for p in row:
            if p:
                with contextlib.suppress(OSError):
                    protected_paths.add(Path(p).resolve())

    repo.delete(task)
    db.commit()

    settings = get_settings()
    deleted_files, skipped_files = delete_report_files_safely(
        settings.resolved_reports_dir,
        candidate_paths,
        still_referenced=protected_paths,
    )
    record_audit(
        action="task.delete",
        resource_type="research_task",
        resource_id=task_id,
        details={"deleted_files_count": len(deleted_files), "skipped_files_count": len(skipped_files)},
    )
    return {"deleted_files": deleted_files, "skipped_files": skipped_files}


def _classify_failure_stop_reason(exc: BaseException | None) -> str:
    """Map an uncaught task execution exception to an explicit terminal stop reason."""
    if isinstance(exc, asyncio.CancelledError):
        return "cancelled"
    if isinstance(exc, TimeoutError):
        return "execution_timeout"
    if isinstance(exc, OllamaTransportError):
        return "model_failed"
    if isinstance(exc, (SearchAuthError, SearchTransientError, ProviderRateLimitError)):
        return "search_failed"
    if isinstance(exc, ExternalServiceError):
        if exc.service == "ollama":
            return "model_failed"
        if exc.service in {"duckduckgo", "tavily", "brave", "search"}:
            return "search_failed"
        return "provider_failed"
    return "workflow_failed"


def finalize_execution_diagnostics(
    *,
    task_id: str,
    final_status: str,
    duration_ms: int,
    final_state: dict[str, Any] | None = None,
    failure_msg: str | None = None,
    stop_reason: str | None = None,
    rate_limiter: ProviderRateLimiter | None = None,
    existing_diagnostics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Idempotently build and finalize the authoritative v1.0 execution diagnostics snapshot.

    Always preserves task-scoped rate-limiter metrics even when direct cancellation
    or timeout interrupts execution before LangGraph returns a `final_state`.
    """
    merged: dict[str, Any] = {}
    if isinstance(existing_diagnostics, dict):
        merged.update(existing_diagnostics)
    if isinstance(final_state, dict) and isinstance(final_state.get("execution_diagnostics"), dict):
        for k, v in final_state["execution_diagnostics"].items():
            if v is not None:
                merged[k] = v

    if rate_limiter is not None:
        final_rl = rate_limiter.finalize_task_metrics(task_id)
        if isinstance(final_rl, dict) and final_rl.get("providers"):
            merged["rate_limiter"] = final_rl

    merged["schema_version"] = "1.0"
    stop_reason_val = str(
        stop_reason
        or (final_state or {}).get("stop_reason")
        or (merged.get("terminal") or {}).get("stop_reason")
        or (
            "cancelled"
            if final_status == "cancelled"
            else ("workflow_failed" if final_status == "failed" else "")
        )
    )
    research_outcome_val = str(
        (final_state or {}).get("research_outcome")
        or (merged.get("terminal") or {}).get("research_outcome")
        or (final_status if final_status in {"cancelled", "failed"} else "")
    )
    completion_summary_val = str(
        (final_state or {}).get("completion_summary")
        or (merged.get("terminal") or {}).get("completion_summary")
        or failure_msg
        or ""
    )
    merged["terminal"] = {
        "execution_status": final_status,
        "stop_reason": stop_reason_val,
        "research_outcome": research_outcome_val,
        "completion_summary": completion_summary_val[:400],
        "duration_ms": duration_ms,
    }
    prev_exec = dict(merged.get("execution") or {})
    merged["execution"] = {
        **prev_exec,
        "stage": final_status,
        "cancelled": final_status == "cancelled",
        "partial": bool(
            final_status == "cancelled"
            or (merged.get("search") or {}).get("partial_execution")
            or (merged.get("source_collection") or {}).get("partial_acquisition")
            or prev_exec.get("partial")
        ),
    }
    return merged


def _persist_terminal_state(
    *,
    task_id: str,
    execution_id: str | None,
    thread_id: str | None,
    provider_name: str,
    final_status: str,
    failure_msg: str | None,
    duration_ms: int,
    final_state: dict[str, Any] | None,
    finalized_diagnostics: dict[str, Any] | None = None,
    stop_reason: str | None = None,
) -> tuple[str | None, dict[str, Any] | None]:
    """Backward-compatible wrapper returning `(report_id, pending_file_payload)`."""
    report_id, file_payload, _ = _persist_terminal_state_with_diagnostics(
        task_id=task_id,
        execution_id=execution_id,
        thread_id=thread_id,
        provider_name=provider_name,
        final_status=final_status,
        failure_msg=failure_msg,
        duration_ms=duration_ms,
        final_state=final_state,
        finalized_diagnostics=finalized_diagnostics,
        stop_reason=stop_reason,
    )
    return report_id, file_payload


def _persist_terminal_state_with_diagnostics(
    *,
    task_id: str,
    execution_id: str | None,
    thread_id: str | None,
    provider_name: str,
    final_status: str,
    failure_msg: str | None,
    duration_ms: int,
    final_state: dict[str, Any] | None,
    finalized_diagnostics: dict[str, Any] | None = None,
    stop_reason: str | None = None,
) -> tuple[str | None, dict[str, Any] | None, dict[str, Any]]:
    """Commit task, execution, sources, findings, session, and report DB rows FIRST.

    Returns `(report_id, pending_file_payload, authoritative_diagnostics)`.
    The returned `authoritative_diagnostics` is guaranteed identical to what was
    persisted in `ResearchTask.metadata_json["execution_diagnostics"]` so terminal
    SSE delivery never diverges from the stored snapshot.
    """
    report_id: str | None = None
    file_payload: dict[str, Any] | None = None
    authoritative_diag: dict[str, Any] = dict(finalized_diagnostics or {})
    now = datetime.now(UTC)

    with db_session() as db:
        repo = TaskRepository(db)
        task = repo.get(task_id)
        if task is None:
            return None, None, authoritative_diag

        # Idempotent terminal guard: never overwrite an already-cancelled task on a race
        if task.status == "cancelled" and final_status != "cancelled":
            recompute_agent_status(db, task.agent_id)
            return None, None, task.execution_diagnostics

        execution = db.get(TaskExecution, execution_id) if execution_id else None
        existing_meta_diag = (
            dict(task.metadata_json["execution_diagnostics"])
            if isinstance((task.metadata_json or {}).get("execution_diagnostics"), dict)
            else {}
        )
        exec_diag: dict[str, Any] = dict(existing_meta_diag)
        if final_state is not None and isinstance(final_state.get("execution_diagnostics"), dict):
            exec_diag.update(dict(final_state["execution_diagnostics"]))
        if isinstance(finalized_diagnostics, dict):
            for k, v in finalized_diagnostics.items():
                if v is not None:
                    exec_diag[k] = v
        exec_diag["schema_version"] = "1.0"
        stop_reason_val = str(
            stop_reason
            or (final_state or {}).get("stop_reason")
            or (exec_diag.get("terminal") or {}).get("stop_reason")
            or (
                "cancelled"
                if final_status == "cancelled"
                else ("workflow_failed" if final_status == "failed" else "")
            )
        )
        research_outcome_val = str(
            (final_state or {}).get("research_outcome")
            or (exec_diag.get("terminal") or {}).get("research_outcome")
            or (final_status if final_status in {"cancelled", "failed"} else "")
        )
        completion_summary_val = str(
            (final_state or {}).get("completion_summary")
            or (exec_diag.get("terminal") or {}).get("completion_summary")
            or failure_msg
            or ""
        )
        exec_diag["terminal"] = {
            "execution_status": final_status,
            "stop_reason": stop_reason_val,
            "research_outcome": research_outcome_val,
            "completion_summary": completion_summary_val[:400],
            "duration_ms": duration_ms,
        }

        if final_state is not None and thread_id is not None:
            sources_list = list(final_state.get("sources") or [])
            findings_list = list(final_state.get("findings") or [])
            url_to_source_id: dict[str, str] = {}

            for src in sources_list:
                url = str(src.get("url", "")).strip()
                if not url:
                    continue
                retrieved_raw = src.get("retrieved_at")
                try:
                    retrieved_dt = (
                        datetime.fromisoformat(str(retrieved_raw)) if retrieved_raw else now
                    )
                except ValueError:
                    retrieved_dt = now
                row = repo.upsert_source(
                    task.id,
                    url,
                    title=str(src.get("title", url))[:300],
                    domain=str(src.get("domain", ""))[:255],
                    provider=str(src.get("provider", provider_name))[:40],
                    query_used=str(src.get("query_used", "")),
                    snippet=str(src.get("snippet", "")),
                    extracted_content=str(src.get("extracted_content", "")),
                    evidence_summary=str(src.get("evidence_summary", "")),
                    quality_score=float(src.get("quality_score", 0.5)),
                    status=str(src.get("status", "collected"))[:32],
                    http_status=src.get("http_status"),
                    error_reason=src.get("error_reason"),
                    retrieved_at=retrieved_dt,
                )
                url_to_source_id[url] = row.id

            # Idempotency guard: never duplicate findings already persisted for this task
            existing_finding_keys = {
                (r[0].strip().lower(), r[1] or "")
                for r in db.execute(
                    select(ResearchFinding.claim, ResearchFinding.source_id).where(
                        ResearchFinding.task_id == task.id
                    )
                ).all()
            }
            for f in findings_list:
                src_url = str(f.get("source_url", ""))
                mapped_src_id = url_to_source_id.get(src_url)
                claim_str = str(f.get("claim", ""))
                dedup_key = (claim_str.strip().lower(), mapped_src_id or "")
                if dedup_key in existing_finding_keys:
                    continue
                existing_finding_keys.add(dedup_key)
                repo.add_finding(
                    ResearchFinding(
                        task_id=task.id,
                        source_id=mapped_src_id,
                        subquestion=str(f.get("subquestion", "")),
                        claim=claim_str,
                        evidence_excerpt=str(f.get("evidence_excerpt", "")),
                        claim_type=str(f.get("claim_type", "fact"))[:32],
                        confidence=float(f.get("confidence", 0.5)),
                        contradicts_other=bool(f.get("contradicts_other", False)),
                    )
                )

            repo.upsert_session(
                task.id,
                thread_id,
                current_node=str(final_state.get("current_stage", final_status)),
                subquestions_json=list(final_state.get("subquestions") or []),
                research_plan_json=dict(final_state.get("research_plan") or {}),
                gaps_json=list(final_state.get("gaps") or []),
                contradictions_json=list(final_state.get("contradictions") or []),
                state_snapshot_json={
                    "stage_history": list(final_state.get("stage_history") or []),
                    "executed_queries": list(final_state.get("executed_queries") or []),
                    "search_errors": list(final_state.get("search_errors") or []),
                    "confidence_level": final_state.get("confidence_level"),
                    "confidence_score": final_state.get("confidence_score"),
                    "confidence_breakdown": dict(final_state.get("confidence_breakdown") or {}),
                    "verification_results": list(final_state.get("verification_results") or []),
                    "duplicate_findings_removed": int(final_state.get("duplicate_findings_removed", 0)),
                    "truncated_sources_count": int(final_state.get("truncated_sources_count", 0)),
                    "extraction_failures": list(final_state.get("extraction_failures") or []),
                    "stop_reason": stop_reason_val,
                    "research_outcome": research_outcome_val,
                    "execution_diagnostics": exec_diag,
                },
                iteration_count=int(final_state.get("iteration", 0)),
            )

            task.normalized_question = str(final_state.get("normalized_question") or task.question)
            task.objective = str(final_state.get("objective") or "")
            task.title = str(final_state.get("title") or task.title)[:200]
            task.iterations_completed = int(final_state.get("iteration", 0))

            if final_status == "completed" and final_state.get("report_markdown"):
                report_title = str(final_state.get("report_title") or task.title)[:240]
                existing_report = db.execute(
                    select(ResearchReport)
                    .where(
                        ResearchReport.task_id == task.id,
                        ResearchReport.title == report_title,
                    )
                    .limit(1)
                ).scalar_one_or_none()
                if existing_report is not None:
                    report_id = existing_report.id
                else:
                    report_repo = ReportRepository(db)
                    report = ResearchReport(
                        task_id=task.id,
                        title=report_title,
                        question=task.normalized_question,
                        executive_summary=str(final_state.get("executive_summary") or ""),
                        methodology=str((final_state.get("research_plan") or {}).get("methodology", "")),
                        markdown_content=str(final_state.get("report_markdown") or ""),
                        html_content=str(final_state.get("report_html") or ""),
                        report_json=dict(final_state.get("report_json") or {}),
                        confidence_level=str(final_state.get("confidence_level") or "insufficient"),
                        confidence_score=float(final_state.get("confidence_score") or 0.0),
                        sources_count=len(sources_list),
                        findings_count=len(findings_list),
                    )
                    report_repo.create(report)
                    report_id = report.id
                    file_payload = {
                        "report_id": report.id,
                        "title": report.title,
                        "markdown_content": report.markdown_content,
                        "html_content": report.html_content,
                        "report_json": report.report_json,
                    }

            if execution is not None:
                execution.searches_executed = int(final_state.get("searches_executed", 0))
                execution.sources_collected = len(sources_list)
                execution.findings_extracted = len(findings_list)
                execution.stage_reached = str(final_state.get("current_stage", final_status))

        meta = dict(task.metadata_json or {})
        meta["execution_diagnostics"] = exec_diag
        if stop_reason_val:
            meta["stop_reason"] = stop_reason_val
        if research_outcome_val:
            meta["research_outcome"] = research_outcome_val
        task.metadata_json = meta
        task.status = final_status
        task.current_stage = final_status
        task.progress = 100 if final_status == "completed" else task.progress
        task.error_message = failure_msg
        task.completed_at = now

        if execution is not None:
            execution.status = final_status
            execution.error_message = failure_msg
            execution.duration_ms = duration_ms
            execution.finished_at = now

        recompute_agent_status(db, task.agent_id)
        authoritative_diag = dict(exec_diag)

    return report_id, file_payload, authoritative_diag


def _persist_report_files_after_commit(
    *,
    reports_dir: Path,
    task_id: str,
    file_payload: dict[str, Any],
) -> None:
    """Write report files atomically AFTER DB commit, updating DB paths or recording error."""
    report_id = str(file_payload["report_id"])
    try:
        md_p, html_p, json_p = write_report_files(
            reports_dir,
            report_id=report_id,
            title=str(file_payload["title"]),
            markdown_content=str(file_payload["markdown_content"]),
            html_content=str(file_payload["html_content"]),
            report_json=dict(file_payload["report_json"]),
        )
    except Exception as exc:
        logger.warning("report_file_write_failed", task_id=task_id, report_id=report_id, error=str(exc))
        with db_session() as db:
            task = TaskRepository(db).get(task_id)
            if task is not None:
                meta = dict(task.metadata_json or {})
                meta["report_file_error"] = f"Failed to write report files: {exc}"
                task.metadata_json = meta
        return

    try:
        with db_session() as db:
            report = ReportRepository(db).get(report_id)
            if report is not None:
                report.markdown_path = md_p
                report.html_path = html_p
                report.json_path = json_p
    except Exception as exc:
        logger.warning("report_path_update_failed", task_id=task_id, report_id=report_id, error=str(exc))
        delete_report_files_safely(reports_dir, [md_p, html_p, json_p])


async def _validate_model_available(client: OllamaClient, model_name: str) -> None:
    """Verify the target model exists in Ollama; raise clear error with no silent fallback."""
    models = await client.list_models()
    available = {m.name for m in models}
    if model_name not in available:
        available_list = ", ".join(sorted(available)) if available else "none installed"
        raise ValueError(
            f"Requested model '{model_name}' is not available in Ollama. Available models: {available_list}."
        )


async def _execute_research_task(
    task_id: str,
    *,
    resume_thread_id: str | None = None,
) -> None:
    """Queue on shared semaphore, validate runtime/agent, run LangGraph, persist safely."""
    settings = get_settings()

    def _read_concurrency_limits() -> tuple[int, int]:
        with db_session() as db:
            effective = get_effective_runtime_config(db, settings)
            return (
                int(effective["max_concurrent_research_tasks"]),
                int(effective["max_concurrent_outbound_fetches"]),
            )

    try:
        research_limit, fetch_limit = await asyncio.to_thread(_read_concurrency_limits)
        research_sem, fetch_sem = execution_manager._ensure_loop_semaphores(
            research_limit=research_limit,
            fetch_limit=fetch_limit,
        )
    except asyncio.CancelledError:
        await asyncio.shield(
            asyncio.to_thread(
                _persist_terminal_state,
                task_id=task_id,
                execution_id=None,
                thread_id=None,
                provider_name="",
                final_status="cancelled",
                failure_msg=None,
                duration_ms=0,
                final_state=None,
            )
        )
        return
    except Exception as exc:
        await asyncio.to_thread(
            _persist_terminal_state,
            task_id=task_id,
            execution_id=None,
            thread_id=None,
            provider_name="",
            final_status="failed",
            failure_msg=str(exc),
            duration_ms=0,
            final_state=None,
        )
        return

    acquired = False
    start_ts = time.perf_counter()
    execution_id: str | None = None
    thread_id: str | None = None
    agent_id: str | None = None
    provider_name = ""
    final_state: dict[str, Any] | None = None
    failure_msg: str | None = None
    failure_stop_reason: str | None = None
    final_status = "failed"
    title = ""
    model_name = ""

    try:
        # Wait in `queued` state until a research execution slot is free
        await research_sem.acquire()
        acquired = True

        if execution_manager.is_cancel_requested(task_id):
            final_status = "cancelled"
        else:
            def _claim_and_load() -> dict[str, Any] | None:
                with db_session() as db:
                    repo = TaskRepository(db)
                    task = repo.get(task_id)
                    if task is None:
                        return None
                    if task.cancel_requested or execution_manager.is_cancel_requested(task_id):
                        return {"cancelled": True, "agent_id": task.agent_id}

                    ensure_agent_runnable(db, task.agent_id)
                    effective = get_effective_runtime_config(db, settings)
                    runtime = resolve_effective_agent_runtime(db, task=task, effective_settings=effective)

                    attempt = repo.next_attempt_number(task.id)
                    task.status = "running"
                    task.current_stage = "intake"
                    task.progress = 2
                    task.model_name = runtime.model_name
                    task.error_message = None
                    task.started_at = datetime.now(UTC)
                    task.completed_at = None

                    execution = TaskExecution(
                        task_id=task.id,
                        attempt_number=attempt,
                        status="running",
                        stage_reached="intake",
                        model_used=runtime.model_name,
                        search_provider_used=task.search_provider or str(effective["search_provider"]),
                        started_at=datetime.now(UTC),
                    )
                    repo.add_execution(execution)
                    recompute_agent_status(db, task.agent_id)

                    return {
                        "cancelled": False,
                        "execution_id": execution.id,
                        "agent_id": runtime.agent_id,
                        "title": task.title,
                        "question": task.question,
                        "model_name": runtime.model_name,
                        "system_prompt": runtime.system_prompt,
                        "temperature": runtime.temperature,
                        "provider_name": task.search_provider or str(effective["search_provider"]),
                        "research_depth": task.research_depth,
                        "max_iterations": runtime.max_iterations,
                        "max_subquestions": runtime.max_subquestions,
                        "max_searches": runtime.max_searches,
                        "max_sources": runtime.max_sources,
                        "ollama_url": str(effective["ollama_base_url"]),
                        "ollama_timeout": int(effective["ollama_request_timeout_seconds"]),
                        "ollama_ctx": int(effective["ollama_num_ctx"]),
                        "search_timeout": int(effective["search_timeout_seconds"]),
                        "search_max_results": int(effective["search_max_results_per_query"]),
                        "search_fallback_on_empty": bool(effective.get("search_fallback_on_empty", False)),
                        "task_timeout": int(effective["task_execution_timeout_seconds"]),
                    }

            claimed = await asyncio.to_thread(_claim_and_load)
            if claimed is None:
                return
            agent_id = claimed.get("agent_id")
            if claimed["cancelled"]:
                final_status = "cancelled"
            else:
                execution_id = str(claimed["execution_id"])
                thread_id = resume_thread_id or f"task-{task_id}-exec-{execution_id[:8]}"
                title = str(claimed["title"])
                model_name = str(claimed["model_name"])
                provider_name = str(claimed["provider_name"])

                await emit_and_persist_event(
                    event_type="task_started",
                    stage="intake",
                    severity="info",
                    message=f"Started research task: {title}",
                    task_id=task_id,
                    agent_id=agent_id,
                    payload={"model": model_name, "search_provider": provider_name},
                )

                ollama_client = OllamaClient(
                    base_url=str(claimed["ollama_url"]),
                    timeout_seconds=int(claimed["ollama_timeout"]),
                    num_ctx=int(claimed["ollama_ctx"]),
                )
                await _validate_model_available(ollama_client, model_name)

                search_provider = build_search_provider(
                    provider_name,
                    tavily_api_key=settings.tavily_api_key,
                    brave_api_key=settings.brave_api_key,
                    timeout_seconds=int(claimed["search_timeout"]),
                    fallback_on_empty=bool(claimed.get("search_fallback_on_empty", False)),
                    rate_limiter=execution_manager.get_rate_limiter(),
                    task_id=task_id,
                )

                async def on_stage_event(
                    stage: str, severity: str, message: str, progress: int, payload: dict[str, Any]
                ) -> None:
                    def _update_progress() -> None:
                        with db_session() as db:
                            t = TaskRepository(db).get(task_id)
                            if t is not None and t.status == "running":
                                t.current_stage = stage
                                t.progress = progress

                    await asyncio.to_thread(_update_progress)
                    await emit_and_persist_event(
                        event_type="stage_progress",
                        stage=stage,
                        severity=severity,
                        message=message,
                        task_id=task_id,
                        agent_id=agent_id,
                        payload={**payload, "progress": progress},
                    )

                def check_cancelled() -> bool:
                    return execution_manager.is_cancel_requested(task_id)

                deps = ResearchGraphDeps(
                    ollama=ollama_client,
                    search_provider=search_provider,
                    fetch_timeout_seconds=settings.outbound_fetch_timeout_seconds,
                    fetch_max_bytes=settings.outbound_max_bytes,
                    search_max_results=int(claimed["search_max_results"]),
                    resolve_dns_for_fetch=True,
                    system_prompt=str(claimed["system_prompt"]),
                    temperature=float(claimed["temperature"]),
                    fetch_semaphore=fetch_sem,
                    emit_event=on_stage_event,
                    is_cancelled=check_cancelled,
                    semantic_reasoning_enabled=settings.semantic_reasoning_enabled,
                    semantic_reasoning_timeout_seconds=settings.semantic_reasoning_timeout_seconds,
                    semantic_reasoning_max_pairs=settings.semantic_reasoning_max_pairs,
                    deadline_monotonic=time.monotonic() + float(claimed["task_timeout"]),
                )
                checkpointer = SQLAlchemyCheckpointSaver(db_session)
                graph_params = inspect.signature(build_research_graph).parameters
                if "checkpointer" in graph_params:
                    graph = build_research_graph(deps, checkpointer=checkpointer)
                else:
                    graph = build_research_graph(deps)
                graph_config = {
                    "configurable": {
                        "thread_id": thread_id,
                        "research_task_id": task_id,
                    }
                }

                initial_state: dict[str, Any] | None = (
                    None
                    if resume_thread_id is not None
                    else {
                        "task_id": task_id,
                        "thread_id": thread_id,
                        "model_name": model_name,
                        "search_provider_name": provider_name,
                        "research_depth": str(claimed["research_depth"]),
                        "max_iterations": int(claimed["max_iterations"]),
                        "max_subquestions": int(claimed["max_subquestions"]),
                        "max_searches": int(claimed["max_searches"]),
                        "max_sources": int(claimed["max_sources"]),
                        "raw_question": str(claimed["question"]),
                        "title": title,
                    }
                )

                invoke_params = inspect.signature(graph.ainvoke).parameters
                if "config" in invoke_params or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in invoke_params.values()
                ):
                    coro = graph.ainvoke(initial_state, config=graph_config)  # type: ignore[arg-type]
                else:
                    coro = graph.ainvoke(initial_state)  # type: ignore[arg-type]

                invoked = await asyncio.wait_for(coro, timeout=float(claimed["task_timeout"]))
                final_state = dict(invoked)
                final_status = str(final_state.get("status", "completed"))
                if execution_manager.is_cancel_requested(task_id):
                    final_status = "cancelled"
                    failure_msg = None
                elif final_status == "failed":
                    failure_msg = str(final_state.get("error_message") or "Workflow reported failure.")

    except asyncio.CancelledError:
        final_status = "cancelled"
        failure_msg = None
        failure_stop_reason = "cancelled"
    except TimeoutError:
        final_status = "failed"
        failure_msg = "Research task exceeded execution timeout."
        failure_stop_reason = "execution_timeout"
    except Exception as exc:
        logger.exception("research_task_failed", task_id=task_id, error=str(exc))
        final_status = "failed"
        failure_msg = str(exc)
        failure_stop_reason = _classify_failure_stop_reason(exc)
    finally:
        if acquired:
            research_sem.release()

    duration_ms = int((time.perf_counter() - start_ts) * 1000)

    # P7.2-AUD-01: Finalize task-scoped rate-limiter metrics and merge into authoritative
    # diagnostics envelope EVEN when direct cancellation or timeout leaves `final_state` as None.
    finalized_diagnostics = finalize_execution_diagnostics(
        task_id=task_id,
        final_status=final_status,
        duration_ms=duration_ms,
        final_state=final_state,
        failure_msg=failure_msg,
        stop_reason=failure_stop_reason,
        rate_limiter=execution_manager.get_rate_limiter(),
    )
    if final_state is not None:
        final_state["execution_diagnostics"] = finalized_diagnostics

    # Shield final DB persistence so cancellation never leaves a task stuck in `running`
    persist_task = asyncio.ensure_future(
        asyncio.to_thread(
            _persist_terminal_state_with_diagnostics,
            task_id=task_id,
            execution_id=execution_id,
            thread_id=thread_id,
            provider_name=provider_name,
            final_status=final_status,
            failure_msg=failure_msg,
            duration_ms=duration_ms,
            final_state=final_state,
            finalized_diagnostics=finalized_diagnostics,
            stop_reason=failure_stop_reason,
        )
    )
    report_id: str | None = None
    file_payload: dict[str, Any] | None = None
    authoritative_diagnostics: dict[str, Any] = finalized_diagnostics
    try:
        report_id, file_payload, authoritative_diagnostics = await asyncio.shield(persist_task)
    except asyncio.CancelledError:
        report_id, file_payload, authoritative_diagnostics = await persist_task

    if file_payload is not None:
        await asyncio.to_thread(
            _persist_report_files_after_commit,
            reports_dir=settings.resolved_reports_dir,
            task_id=task_id,
            file_payload=file_payload,
        )

    await emit_and_persist_event(
        event_type=f"task_{final_status}",
        stage=final_status,
        severity="info" if final_status == "completed" else ("warning" if final_status == "cancelled" else "error"),
        message=(
            f"Task completed in {duration_ms}ms."
            if final_status == "completed"
            else (failure_msg or f"Task ended with status '{final_status}'.")
        ),
        task_id=task_id,
        agent_id=agent_id,
        payload={
            "duration_ms": duration_ms,
            "report_id": report_id,
            "status": final_status,
            "stop_reason": (authoritative_diagnostics.get("terminal") or {}).get("stop_reason"),
            "research_outcome": (authoritative_diagnostics.get("terminal") or {}).get("research_outcome"),
            "execution_diagnostics": authoritative_diagnostics,
        },
    )


async def shutdown_running_tasks() -> None:
    """Gracefully cancel all tracked background tasks on server shutdown."""
    await execution_manager.shutdown()
