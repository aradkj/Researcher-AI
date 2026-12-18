"""REST API routes for persistent Memory Management."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.db.repositories.memory_repository import MemoryRepository
from app.db.session import get_db
from app.schemas.api import (
    MemoryCategory,
    MemoryCreateRequest,
    MemoryOut,
    MemoryStatus,
    MemoryUpdateRequest,
    PaginatedResponse,
)
from app.services.memory_service import (
    archive_memory,
    create_memory,
    delete_memory,
    get_memory,
    restore_memory,
    update_memory,
)

router = APIRouter(prefix="/memories", tags=["memories"])


@router.get("", response_model=PaginatedResponse[MemoryOut])
def list_memories(
    category: MemoryCategory | None = Query(default=None),
    memory_status: MemoryStatus | None = Query(default=None, alias="status"),
    task_id: str | None = Query(default=None),
    search: str | None = Query(default=None),
    sort_by: str = Query(default="updated_at", pattern="^(created_at|updated_at|importance|title)$"),
    sort_order: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> PaginatedResponse[MemoryOut]:
    rows, total = MemoryRepository(db).list(
        category=category,
        status=memory_status,
        task_id=task_id,
        search=search,
        sort_by=sort_by,
        sort_order=sort_order,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    return PaginatedResponse(
        items=[MemoryOut.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=MemoryOut, status_code=status.HTTP_201_CREATED)
def create_memory_endpoint(
    payload: MemoryCreateRequest,
    db: Session = Depends(get_db),
) -> MemoryOut:
    rec = create_memory(
        db,
        category=payload.category,
        title=payload.title,
        content=payload.content,
        provenance=payload.provenance,
        source_ref=payload.source_ref,
        task_id=payload.task_id,
        importance=payload.importance,
        expires_at=payload.expires_at,
        metadata_json=payload.metadata_json,
    )
    return MemoryOut.model_validate(rec)


@router.get("/{memory_id}", response_model=MemoryOut)
def get_memory_endpoint(
    memory_id: str,
    db: Session = Depends(get_db),
) -> MemoryOut:
    return MemoryOut.model_validate(get_memory(db, memory_id))


@router.patch("/{memory_id}", response_model=MemoryOut)
def update_memory_endpoint(
    memory_id: str,
    payload: MemoryUpdateRequest,
    db: Session = Depends(get_db),
) -> MemoryOut:
    fields_set = payload.model_fields_set
    rec = update_memory(
        db,
        memory_id,
        category=payload.category,
        title=payload.title,
        content=payload.content,
        source_ref=payload.source_ref,
        importance=payload.importance,
        expires_at=payload.expires_at,
        update_expires_at="expires_at" in fields_set,
        metadata_json=payload.metadata_json,
    )
    return MemoryOut.model_validate(rec)


@router.post("/{memory_id}/archive", response_model=MemoryOut)
def archive_memory_endpoint(
    memory_id: str,
    db: Session = Depends(get_db),
) -> MemoryOut:
    return MemoryOut.model_validate(archive_memory(db, memory_id))


@router.post("/{memory_id}/restore", response_model=MemoryOut)
def restore_memory_endpoint(
    memory_id: str,
    db: Session = Depends(get_db),
) -> MemoryOut:
    return MemoryOut.model_validate(restore_memory(db, memory_id))


@router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_memory_endpoint(
    memory_id: str,
    db: Session = Depends(get_db),
) -> None:
    delete_memory(db, memory_id)
