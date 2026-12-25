"""Report listing, detail viewing, and safe export endpoints (Markdown, HTML, JSON, DOCX)."""

from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.core.security import sanitize_filename
from app.db.repositories.repositories import ReportRepository
from app.db.session import get_db
from app.schemas.api import PaginatedResponse, ReportDetailOut, ReportSummaryOut
from app.services.docx_export_service import (
    DOCX_MIME_TYPE,
    build_safe_docx_filename,
    generate_report_docx,
)
from app.services.event_service import record_audit

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("", response_model=PaginatedResponse[ReportSummaryOut])
def list_reports(
    task_id: str | None = Query(default=None),
    confidence_level: str | None = Query(default=None),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> PaginatedResponse[ReportSummaryOut]:
    rows, total = ReportRepository(db).list(
        task_id=task_id,
        confidence_level=confidence_level,
        search=search,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    return PaginatedResponse(
        items=[ReportSummaryOut.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{report_id}", response_model=ReportDetailOut)
def get_report(report_id: str, db: Session = Depends(get_db)) -> ReportDetailOut:
    report = ReportRepository(db).get(report_id)
    if report is None:
        raise NotFoundError(f"Report '{report_id}' not found.")
    return ReportDetailOut.model_validate(report)


@router.get("/{report_id}/export/{export_format}")
def export_report(
    report_id: str,
    export_format: Literal["markdown", "md", "html", "json", "docx"],
    db: Session = Depends(get_db),
) -> Response:
    """Export a persisted report safely as Markdown, HTML, JSON, or Word (.docx) download."""
    report = ReportRepository(db).get(report_id)
    if report is None:
        raise NotFoundError(f"Report '{report_id}' not found.")

    if export_format == "docx":
        docx_bytes = generate_report_docx(report)
        filename = build_safe_docx_filename(report.title, report.id)
        record_audit(
            action="report.export",
            resource_type="research_report",
            resource_id=report.id,
            details={"format": "docx"},
        )
        return Response(
            content=docx_bytes,
            media_type=DOCX_MIME_TYPE,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "X-Content-Type-Options": "nosniff",
            },
        )

    slug = sanitize_filename(report.title.lower().replace(" ", "-"), max_length=60)
    short_id = sanitize_filename(report.id[:8], max_length=12)

    if export_format in {"markdown", "md"}:
        content = report.markdown_content
        media_type = "text/markdown; charset=utf-8"
        filename = f"{slug}-{short_id}.md"
    elif export_format == "html":
        content = report.html_content
        media_type = "text/html; charset=utf-8"
        filename = f"{slug}-{short_id}.html"
    else:
        content = json.dumps(report.report_json, indent=2, ensure_ascii=False)
        media_type = "application/json; charset=utf-8"
        filename = f"{slug}-{short_id}.json"

    record_audit(
        action="report.export",
        resource_type="research_report",
        resource_id=report.id,
        details={"format": export_format},
    )
    return Response(
        content=content.encode("utf-8"),
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
