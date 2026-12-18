"""Repository for persistent MemoryRecord entities with safe allowlisted sorting."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models.memory import MemoryRecord

_SORT_COLUMNS: dict[str, Any] = {
    "created_at": MemoryRecord.created_at,
    "updated_at": MemoryRecord.updated_at,
    "importance": MemoryRecord.importance,
    "title": MemoryRecord.title,
}


class MemoryRepository:
    """Data access layer for persistent memory records."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get(self, memory_id: str) -> MemoryRecord | None:
        return self.db.get(MemoryRecord, memory_id)

    def find_active_by_hash(self, category: str, content_hash: str) -> MemoryRecord | None:
        stmt = (
            select(MemoryRecord)
            .where(
                MemoryRecord.category == category,
                MemoryRecord.content_hash == content_hash,
                MemoryRecord.status == "active",
            )
            .limit(1)
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def create(self, record: MemoryRecord) -> MemoryRecord:
        self.db.add(record)
        self.db.flush()
        return record

    def delete(self, record: MemoryRecord) -> None:
        self.db.delete(record)
        self.db.flush()

    def list(
        self,
        *,
        category: str | None = None,
        status: str | None = None,
        task_id: str | None = None,
        search: str | None = None,
        sort_by: str = "updated_at",
        sort_order: str = "desc",
        include_expired: bool = True,
        offset: int = 0,
        limit: int = 25,
    ) -> tuple[list[MemoryRecord], int]:
        stmt = select(MemoryRecord)
        count_stmt = select(func.count(MemoryRecord.id))
        filters: list[Any] = []
        if category:
            filters.append(MemoryRecord.category == category)
        if status:
            filters.append(MemoryRecord.status == status)
        if task_id:
            filters.append(MemoryRecord.task_id == task_id)
        if not include_expired:
            now = datetime.now(UTC)
            filters.append(or_(MemoryRecord.expires_at.is_(None), MemoryRecord.expires_at > now))
        if search:
            pattern = f"%{search.strip()}%"
            filters.append(or_(MemoryRecord.title.ilike(pattern), MemoryRecord.content.ilike(pattern)))
        if filters:
            stmt = stmt.where(*filters)
            count_stmt = count_stmt.where(*filters)

        total = int(self.db.execute(count_stmt).scalar_one())
        col = _SORT_COLUMNS.get(sort_by, MemoryRecord.updated_at)
        order_expr = col.asc() if sort_order.lower() == "asc" else col.desc()
        rows = (
            self.db.execute(
                stmt.order_by(order_expr, MemoryRecord.id.desc()).offset(offset).limit(limit)
            )
            .scalars()
            .all()
        )
        return list(rows), total
