"""Collected research sources listing endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.repositories.repositories import SourceRepository
from app.db.session import get_db
from app.schemas.api import PaginatedResponse, SourceOut

router = APIRouter(prefix="/sources", tags=["sources"])


@router.get("", response_model=PaginatedResponse[SourceOut])
def list_sources(
    task_id: str | None = Query(default=None),
    domain: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> PaginatedResponse[SourceOut]:
    rows, total = SourceRepository(db).list(
        task_id=task_id,
        domain=domain,
        status=status_filter,
        search=search,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    return PaginatedResponse(
        items=[SourceOut.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )
