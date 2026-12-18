"""Service layer for persistent Memory Management with secret scrubbing and provenance safety."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError, ValidationAppError
from app.db.models.memory import MemoryRecord
from app.db.models.research import ResearchTask
from app.db.repositories.memory_repository import MemoryRepository
from app.services.event_service import record_audit

MEMORY_CATEGORIES = frozenset(
    {
        "research_fact",
        "user_context",
        "research_preference",
        "project_context",
        "temporary_context",
        "system_summary",
    }
)
MEMORY_PROVENANCES = frozenset({"user", "research_task", "system"})

_SECRET_PATTERN = re.compile(
    r"(?:api[_-]?key\s*[:=]\s*\S{8,}|password\s*[:=]\s*\S{4,}|bearer\s+[A-Za-z0-9._\-]{16,}|sk-[A-Za-z0-9]{16,}|tvly-[A-Za-z0-9]{16,}|BSA[A-Za-z0-9]{16,})",
    re.IGNORECASE,
)


def compute_content_hash(content: str) -> str:
    norm = re.sub(r"\s+", " ", (content or "").strip().lower())
    return hashlib.sha256(norm.encode("utf-8", errors="replace")).hexdigest()


def _assert_no_secrets(text: str) -> None:
    if _SECRET_PATTERN.search(text or ""):
        raise ValidationAppError(
            "Memory content appears to contain a secret or credential and cannot be stored."
        )


def create_memory(
    db: Session,
    *,
    category: str,
    title: str,
    content: str,
    provenance: str = "user",
    source_ref: str = "",
    task_id: str | None = None,
    importance: int = 3,
    expires_at: datetime | None = None,
    metadata_json: dict[str, Any] | None = None,
) -> MemoryRecord:
    if category not in MEMORY_CATEGORIES:
        raise ValidationAppError(f"Unsupported memory category '{category}'.")
    if provenance not in MEMORY_PROVENANCES:
        raise ValidationAppError(f"Unsupported memory provenance '{provenance}'.")
    _assert_no_secrets(title)
    _assert_no_secrets(content)
    if task_id is not None and db.get(ResearchTask, task_id) is None:
        raise NotFoundError(f"Referenced task '{task_id}' not found.")

    c_hash = compute_content_hash(content)
    repo = MemoryRepository(db)
    dup = repo.find_active_by_hash(category, c_hash)
    if dup is not None:
        raise ConflictError(
            f"An active memory record with identical content already exists in category '{category}' (id={dup.id})."
        )

    record = MemoryRecord(
        category=category,
        title=title.strip(),
        content=content.strip(),
        content_hash=c_hash,
        provenance=provenance,
        source_ref=source_ref.strip()[:500],
        task_id=task_id,
        importance=importance,
        status="active",
        expires_at=expires_at,
        metadata_json=dict(metadata_json or {}),
    )
    repo.create(record)
    db.commit()
    db.refresh(record)
    record_audit(
        action="memory.create",
        resource_type="memory_record",
        resource_id=record.id,
        details={"category": category, "provenance": provenance},
    )
    return record


def get_memory(db: Session, memory_id: str, *, touch_access: bool = True) -> MemoryRecord:
    record = MemoryRepository(db).get(memory_id)
    if record is None:
        raise NotFoundError(f"Memory '{memory_id}' not found.")
    if touch_access:
        record.last_accessed_at = datetime.now(UTC)
        db.commit()
        db.refresh(record)
    return record


def update_memory(
    db: Session,
    memory_id: str,
    *,
    category: str | None = None,
    title: str | None = None,
    content: str | None = None,
    source_ref: str | None = None,
    importance: int | None = None,
    expires_at: datetime | None = None,
    update_expires_at: bool = False,
    metadata_json: dict[str, Any] | None = None,
) -> MemoryRecord:
    repo = MemoryRepository(db)
    record = repo.get(memory_id)
    if record is None:
        raise NotFoundError(f"Memory '{memory_id}' not found.")
    if category is not None:
        if category not in MEMORY_CATEGORIES:
            raise ValidationAppError(f"Unsupported memory category '{category}'.")
        record.category = category
    if title is not None:
        _assert_no_secrets(title)
        record.title = title.strip()
    if content is not None:
        _assert_no_secrets(content)
        new_hash = compute_content_hash(content)
        dup = repo.find_active_by_hash(record.category, new_hash)
        if dup is not None and dup.id != record.id:
            raise ConflictError(
                f"Another active memory record already stores identical content (id={dup.id})."
            )
        record.content = content.strip()
        record.content_hash = new_hash
    if source_ref is not None:
        record.source_ref = source_ref.strip()[:500]
    if importance is not None:
        record.importance = importance
    if update_expires_at:
        record.expires_at = expires_at
    if metadata_json is not None:
        record.metadata_json = dict(metadata_json)
    db.commit()
    db.refresh(record)
    record_audit(
        action="memory.update",
        resource_type="memory_record",
        resource_id=record.id,
        details={"category": record.category},
    )
    return record


def archive_memory(db: Session, memory_id: str) -> MemoryRecord:
    record = MemoryRepository(db).get(memory_id)
    if record is None:
        raise NotFoundError(f"Memory '{memory_id}' not found.")
    record.status = "archived"
    db.commit()
    db.refresh(record)
    record_audit(action="memory.archive", resource_type="memory_record", resource_id=record.id)
    return record


def restore_memory(db: Session, memory_id: str) -> MemoryRecord:
    repo = MemoryRepository(db)
    record = repo.get(memory_id)
    if record is None:
        raise NotFoundError(f"Memory '{memory_id}' not found.")
    dup = repo.find_active_by_hash(record.category, record.content_hash)
    if dup is not None and dup.id != record.id:
        raise ConflictError(
            f"Cannot restore: an active duplicate already exists in category '{record.category}' (id={dup.id})."
        )
    record.status = "active"
    db.commit()
    db.refresh(record)
    record_audit(action="memory.restore", resource_type="memory_record", resource_id=record.id)
    return record


def delete_memory(db: Session, memory_id: str) -> None:
    repo = MemoryRepository(db)
    record = repo.get(memory_id)
    if record is None:
        raise NotFoundError(f"Memory '{memory_id}' not found.")
    repo.delete(record)
    db.commit()
    record_audit(action="memory.delete", resource_type="memory_record", resource_id=memory_id)


def get_contextual_memories_for_research(db: Session, *, limit: int = 8) -> list[dict[str, Any]]:
    """Return active non-expired context/preference memories strictly labeled as internal memory.

    NEVER treats memory records as verified external source citations.
    """
    rows, _ = MemoryRepository(db).list(
        status="active",
        include_expired=False,
        sort_by="importance",
        sort_order="desc",
        limit=limit,
    )
    return [
        {
            "memory_id": r.id,
            "category": r.category,
            "title": r.title,
            "content": r.content,
            "provenance": r.provenance,
            "evidence_class": "INTERNAL_MEMORY_NOT_EXTERNAL_EVIDENCE",
            "citable_as_source": False,
        }
        for r in rows
        if r.category in {"user_context", "research_preference", "project_context"}
    ]
