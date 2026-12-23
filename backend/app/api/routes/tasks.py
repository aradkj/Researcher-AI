"""Research task CRUD, lifecycle actions (start/cancel/retry), and task SSE stream."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Header, Query, status
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app.agents.checkpointer import validate_checkpoint_for_resume
from app.core.exceptions import NotFoundError
from app.db.repositories.repositories import TaskRepository
from app.db.session import db_session, get_db
from app.schemas.api import (
    CheckpointStatusOut,
    PaginatedResponse,
    ResearchTaskCreateRequest,
    ResearchTaskDetailOut,
    ResearchTaskSummaryOut,
)
from app.services.event_service import event_broker
from app.services.research_service import (
    create_research_task,
    delete_task_with_cleanup,
    prepare_task_for_resume,
    prepare_task_for_start,
    request_task_cancellation_with_event,
    schedule_task_execution,
)

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _create_task_in_thread(payload: ResearchTaskCreateRequest) -> ResearchTaskSummaryOut:
    with db_session() as db:
        task = create_research_task(db, payload)
        return ResearchTaskSummaryOut.model_validate(task)


def _prepare_start_in_thread(task_id: str) -> ResearchTaskSummaryOut:
    with db_session() as db:
        task = prepare_task_for_start(db, task_id)
        return ResearchTaskSummaryOut.model_validate(task)


def _task_exists_in_thread(task_id: str) -> bool:
    with db_session() as db:
        return TaskRepository(db).get(task_id) is not None


@router.get("", response_model=PaginatedResponse[ResearchTaskSummaryOut])
def list_tasks(
    status_filter: str | None = Query(default=None, alias="status"),
    agent_id: str | None = Query(default=None),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> PaginatedResponse[ResearchTaskSummaryOut]:
    rows, total = TaskRepository(db).list(
        status=status_filter,
        agent_id=agent_id,
        search=search,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    return PaginatedResponse(
        items=[ResearchTaskSummaryOut.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=ResearchTaskSummaryOut, status_code=status.HTTP_201_CREATED)
async def create_task(payload: ResearchTaskCreateRequest) -> ResearchTaskSummaryOut:
    task_out = await asyncio.to_thread(_create_task_in_thread, payload)
    if payload.auto_start:
        await asyncio.to_thread(_prepare_start_in_thread, task_out.id)
        schedule_task_execution(task_out.id, _already_validated=True)
        task_out = task_out.model_copy(update={"status": "queued", "current_stage": "queued"})
    return task_out


@router.get("/{task_id}", response_model=ResearchTaskDetailOut)
def get_task(task_id: str, db: Session = Depends(get_db)) -> ResearchTaskDetailOut:
    task = TaskRepository(db).get(task_id, include_relations=True)
    if task is None:
        raise NotFoundError(f"Task '{task_id}' not found.")
    return ResearchTaskDetailOut.model_validate(task)


@router.post("/{task_id}/start", response_model=ResearchTaskSummaryOut)
async def start_task(task_id: str) -> ResearchTaskSummaryOut:
    task_out = await asyncio.to_thread(_prepare_start_in_thread, task_id)
    schedule_task_execution(task_out.id)
    return task_out


@router.post("/{task_id}/retry", response_model=ResearchTaskSummaryOut)
async def retry_task(task_id: str) -> ResearchTaskSummaryOut:
    return await start_task(task_id)


@router.post("/{task_id}/cancel", response_model=ResearchTaskSummaryOut)
async def cancel_task(task_id: str, db: Session = Depends(get_db)) -> ResearchTaskSummaryOut:
    task, envelope = request_task_cancellation_with_event(db, task_id, publish_live=False)
    if envelope is not None:
        await event_broker.publish(envelope)
    return ResearchTaskSummaryOut.model_validate(task)


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(task_id: str, db: Session = Depends(get_db)) -> None:
    delete_task_with_cleanup(db, task_id)


def _prepare_resume_in_thread(task_id: str) -> tuple[ResearchTaskSummaryOut, str]:
    with db_session() as db:
        task, thread_id = prepare_task_for_resume(db, task_id)
        return ResearchTaskSummaryOut.model_validate(task), thread_id


@router.get("/{task_id}/checkpoint", response_model=CheckpointStatusOut)
def get_task_checkpoint_status(task_id: str) -> CheckpointStatusOut:
    decision = validate_checkpoint_for_resume(task_id=task_id)
    return CheckpointStatusOut(
        resumable=decision.resumable,
        reason=decision.reason,
        thread_id=decision.thread_id,
        checkpoint_id=decision.checkpoint_id,
        current_stage=decision.current_stage,
    )


@router.post("/{task_id}/resume", response_model=ResearchTaskSummaryOut)
async def resume_task(task_id: str) -> ResearchTaskSummaryOut:
    task_out, thread_id = await asyncio.to_thread(_prepare_resume_in_thread, task_id)
    schedule_task_execution(task_out.id, _already_validated=True, resume_thread_id=thread_id)
    return task_out


@router.get("/{task_id}/events")
async def stream_task_events(
    task_id: str,
    last_event_id_query: str | None = Query(default=None, alias="last_event_id"),
    last_event_id_header: str | None = Header(default=None, alias="Last-Event-ID"),
) -> EventSourceResponse:
    """Server-Sent Events stream for live progress updates with Last-Event-ID replay."""
    exists = await asyncio.to_thread(_task_exists_in_thread, task_id)
    if not exists:
        raise NotFoundError(f"Task '{task_id}' not found.")
    replay_id = last_event_id_header or last_event_id_query
    return EventSourceResponse(event_broker.stream(task_id=task_id, last_event_id=replay_id))
