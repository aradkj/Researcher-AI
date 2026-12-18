"""Activity log listing and global SSE event stream endpoints."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app.db.repositories.repositories import EventRepository
from app.db.session import get_db
from app.schemas.api import ExecutionEventOut, PaginatedResponse
from app.services.event_service import event_broker

router = APIRouter(prefix="/activity", tags=["activity"])


@router.get("", response_model=PaginatedResponse[ExecutionEventOut])
def list_activity_events(
    task_id: str | None = Query(default=None),
    agent_id: str | None = Query(default=None),
    event_type: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> PaginatedResponse[ExecutionEventOut]:
    rows, total = EventRepository(db).list_events(
        task_id=task_id,
        agent_id=agent_id,
        event_type=event_type,
        severity=severity,
        since=since,
        until=until,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    return PaginatedResponse(
        items=[ExecutionEventOut.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/stream")
async def stream_activity_events(
    task_id: str | None = Query(default=None),
    last_event_id_query: str | None = Query(default=None, alias="last_event_id"),
    last_event_id_header: str | None = Header(default=None, alias="Last-Event-ID"),
) -> EventSourceResponse:
    """Global (or task-filtered) Server-Sent Events feed with Last-Event-ID replay."""
    replay_id = last_event_id_header or last_event_id_query
    return EventSourceResponse(event_broker.stream(task_id=task_id, last_event_id=replay_id))
