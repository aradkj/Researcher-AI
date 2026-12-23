"""Execution event persistence and in-process SSE pub/sub broker."""

from __future__ import annotations

import asyncio
import json
import random
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import OperationalError

from app.core.logging import get_logger
from app.db.models import AuditRecord, ExecutionEvent, TaskEventSequence
from app.db.session import db_session

logger = get_logger(__name__)


def _next_task_event_seq(db: Any, task_id: str) -> int:
    """Allocate a strictly monotonic per-task event_seq atomically in the database.

    Uses `INSERT ... ON CONFLICT (task_id) DO UPDATE SET last_seq = last_seq + 1
    RETURNING last_seq` on both PostgreSQL and SQLite (3.35+), guaranteeing uniqueness
    and monotonicity across multiple processes and restarts with zero in-memory state.
    On first insert for a legacy task, seeds from existing `execution_events` count.
    """
    existing_count = int(
        db.execute(
            select(func.count(ExecutionEvent.id)).where(ExecutionEvent.task_id == task_id)
        ).scalar_one()
    )
    initial_seq = existing_count + 1
    dialect_name = db.bind.dialect.name if db.bind is not None else "sqlite"

    if dialect_name == "postgresql":
        stmt = (
            pg_insert(TaskEventSequence)
            .values(task_id=task_id, last_seq=initial_seq)
            .on_conflict_do_update(
                index_elements=[TaskEventSequence.task_id],
                set_={"last_seq": TaskEventSequence.last_seq + 1},
            )
            .returning(TaskEventSequence.last_seq)
        )
        return int(db.execute(stmt).scalar_one())

    stmt_sqlite = (
        sqlite_insert(TaskEventSequence)
        .values(task_id=task_id, last_seq=initial_seq)
        .on_conflict_do_update(
            index_elements=[TaskEventSequence.task_id],
            set_={"last_seq": TaskEventSequence.last_seq + 1},
        )
        .returning(TaskEventSequence.last_seq)
    )
    return int(db.execute(stmt_sqlite).scalar_one())


@dataclass(slots=True)
class EventEnvelope:
    """Published event delivered to SSE subscribers."""

    id: str
    task_id: str | None
    agent_id: str | None
    event_type: str
    stage: str
    severity: str
    message: str
    payload_json: dict[str, Any]
    created_at: str
    event_seq: int | None = None

    def to_sse_data(self) -> str:
        return json.dumps(
            {
                "id": self.id,
                "task_id": self.task_id,
                "agent_id": self.agent_id,
                "event_type": self.event_type,
                "stage": self.stage,
                "severity": self.severity,
                "message": self.message,
                "payload_json": self.payload_json,
                "created_at": self.created_at,
                "event_seq": self.event_seq,
            }
        )


def _is_valid_event_id(value: str) -> bool:
    clean = value.strip()
    return 1 <= len(clean) <= 64 and all(ch.isalnum() or ch in "-_" for ch in clean)


def _load_replay_events(
    last_event_id: str,
    task_id: str | None = None,
    limit: int = 200,
) -> tuple[list[EventEnvelope], bool]:
    from app.db.repositories.repositories import EventRepository

    try:
        with db_session() as db:
            rows, found = EventRepository(db).list_events_after_id(
                last_event_id,
                task_id=task_id,
                limit=limit,
            )
            if not found:
                return [], False
            return [
                EventEnvelope(
                    id=r.id,
                    task_id=r.task_id,
                    agent_id=r.agent_id,
                    event_type=r.event_type,
                    stage=r.stage,
                    severity=r.severity,
                    message=r.message,
                    payload_json=dict(r.payload_json or {}),
                    created_at=r.created_at.isoformat(),
                    event_seq=(
                        int(r.payload_json["event_seq"])
                        if isinstance((r.payload_json or {}).get("event_seq"), int)
                        else None
                    ),
                )
                for r in rows
            ], True
    except Exception as exc:
        logger.warning("sse_replay_load_failed", error=str(exc), last_event_id=last_event_id)
        return [], False


class EventBroker:
    """Lightweight asyncio pub/sub broker for Server-Sent Events."""

    def __init__(self) -> None:
        self._subscribers: set[tuple[str | None, asyncio.Queue[EventEnvelope]]] = set()
        self._lock = asyncio.Lock()

    async def subscribe(
        self, task_id: str | None = None
    ) -> asyncio.Queue[EventEnvelope]:
        queue: asyncio.Queue[EventEnvelope] = asyncio.Queue(maxsize=200)
        async with self._lock:
            self._subscribers.add((task_id, queue))
        return queue

    async def unsubscribe(
        self, task_id: str | None, queue: asyncio.Queue[EventEnvelope]
    ) -> None:
        async with self._lock:
            self._subscribers.discard((task_id, queue))

    async def publish(self, envelope: EventEnvelope) -> None:
        async with self._lock:
            targets = [
                q
                for filter_task_id, q in self._subscribers
                if filter_task_id is None or filter_task_id == envelope.task_id
            ]
        for queue in targets:
            try:
                queue.put_nowait(envelope)
            except asyncio.QueueFull:
                try:
                    queue.get_nowait()
                    queue.put_nowait(envelope)
                except Exception:
                    pass

    async def stream(
        self,
        *,
        task_id: str | None = None,
        last_event_id: str | None = None,
        heartbeat_seconds: float = 15.0,
    ) -> AsyncIterator[dict[str, str]]:
        """Yield SSE event dicts with bounded Last-Event-ID replay and keep-alive heartbeats."""
        queue = await self.subscribe(task_id)
        seen_ids: set[str] = set()
        try:
            yield {
                "event": "connected",
                "data": json.dumps({"task_id": task_id, "status": "listening"}),
            }
            if last_event_id is not None and last_event_id.strip():
                clean_id = last_event_id.strip()
                if not _is_valid_event_id(clean_id):
                    yield {
                        "event": "replay_gap",
                        "data": json.dumps({"reason": "malformed_last_event_id"}),
                    }
                else:
                    replayed, found = await asyncio.to_thread(
                        _load_replay_events,
                        clean_id,
                        task_id,
                        200,
                    )
                    if not found:
                        yield {
                            "event": "replay_gap",
                            "data": json.dumps(
                                {"reason": "anchor_event_unavailable", "last_event_id": clean_id}
                            ),
                        }
                    else:
                        for env in replayed:
                            seen_ids.add(env.id)
                            yield {
                                "id": env.id,
                                "event": env.event_type,
                                "data": env.to_sse_data(),
                            }
            while True:
                try:
                    envelope = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
                    if envelope.id in seen_ids:
                        continue
                    seen_ids.add(envelope.id)
                    if len(seen_ids) > 1000:
                        seen_ids.clear()
                    yield {
                        "id": envelope.id,
                        "event": envelope.event_type,
                        "data": envelope.to_sse_data(),
                    }
                except TimeoutError:
                    yield {"event": "heartbeat", "data": json.dumps({"ok": True})}
        finally:
            await self.unsubscribe(task_id, queue)


event_broker = EventBroker()


def persist_event(
    *,
    event_type: str,
    message: str,
    stage: str = "",
    severity: str = "info",
    task_id: str | None = None,
    agent_id: str | None = None,
    payload: dict[str, Any] | None = None,
) -> EventEnvelope | None:
    """Persist an ExecutionEvent in the database and return its SSE envelope.

    Retries transiently locked SQLite transactions in fresh sessions up to 5 times
    so concurrent OS processes do not silently drop events under write contention.
    """
    max_attempts = 5
    for attempt in range(max_attempts):
        try:
            with db_session() as db:
                final_payload = dict(payload or {})
                seq: int | None = None
                if task_id:
                    seq = _next_task_event_seq(db, task_id)
                    final_payload["event_seq"] = seq
                event = ExecutionEvent(
                    task_id=task_id,
                    agent_id=agent_id,
                    event_type=event_type,
                    stage=stage,
                    severity=severity,
                    message=message,
                    payload_json=final_payload,
                )
                db.add(event)
                db.flush()
                return EventEnvelope(
                    id=event.id,
                    task_id=event.task_id,
                    agent_id=event.agent_id,
                    event_type=event.event_type,
                    stage=event.stage,
                    severity=event.severity,
                    message=event.message,
                    payload_json=dict(event.payload_json or {}),
                    created_at=event.created_at.isoformat(),
                    event_seq=seq,
                )
        except OperationalError as exc:
            msg = str(exc).lower()
            is_transient_lock = "database is locked" in msg or "database is busy" in msg
            if is_transient_lock and attempt < max_attempts - 1:
                time.sleep(0.01 * (2**attempt) + random.uniform(0.0, 0.015))
                continue
            logger.warning("event_persist_failed", error=str(exc), event_type=event_type)
            return None
        except Exception as exc:
            logger.warning("event_persist_failed", error=str(exc), event_type=event_type)
            return None
    return None


async def emit_and_persist_event(
    *,
    event_type: str,
    message: str,
    stage: str = "",
    severity: str = "info",
    task_id: str | None = None,
    agent_id: str | None = None,
    payload: dict[str, Any] | None = None,
) -> None:
    """Persist event to DB and fan it out to active SSE listeners."""
    envelope = await asyncio.to_thread(
        persist_event,
        event_type=event_type,
        message=message,
        stage=stage,
        severity=severity,
        task_id=task_id,
        agent_id=agent_id,
        payload=payload,
    )
    if envelope is not None:
        await event_broker.publish(envelope)


def record_audit(
    *,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    outcome: str = "success",
    details: dict[str, Any] | None = None,
    actor: str = "local-admin",
) -> None:
    """Persist an administrative audit record safely."""
    try:
        with db_session() as db:
            db.add(
                AuditRecord(
                    actor=actor,
                    action=action,
                    resource_type=resource_type,
                    resource_id=resource_id,
                    outcome=outcome,
                    details_json=details or {},
                )
            )
    except Exception as exc:
        logger.warning("audit_record_failed", error=str(exc), action=action)
