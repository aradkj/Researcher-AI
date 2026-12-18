"""Dashboard overview endpoint aggregating real persisted metrics."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter
from sqlalchemy import func, select

from app.api.routes.health import compute_health
from app.db.models import ResearchReport, ResearchSource
from app.db.repositories.repositories import EventRepository, ReportRepository, TaskRepository
from app.db.session import db_session
from app.schemas.api import (
    DashboardOverviewResponse,
    ExecutionEventOut,
    ReportSummaryOut,
)
from app.services.settings_service import get_effective_runtime_config

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _read_dashboard_snapshot() -> dict[str, Any]:
    """Read aggregated dashboard metrics in a worker thread with its own DB session."""
    with db_session() as db:
        effective = get_effective_runtime_config(db)
        counts = TaskRepository(db).count_by_status()
        total_reports = int(db.execute(select(func.count(ResearchReport.id))).scalar_one())
        total_sources = int(db.execute(select(func.count(ResearchSource.id))).scalar_one())
        recent_events, _ = EventRepository(db).list_events(limit=12)
        recent_reports, _ = ReportRepository(db).list(limit=6)
        return {
            "active_model": str(effective["ollama_default_model"]),
            "counts": counts,
            "total_reports": total_reports,
            "total_sources": total_sources,
            "recent_activity": [ExecutionEventOut.model_validate(e) for e in recent_events],
            "recent_reports": [ReportSummaryOut.model_validate(r) for r in recent_reports],
        }


@router.get("/overview", response_model=DashboardOverviewResponse)
async def get_dashboard_overview() -> DashboardOverviewResponse:
    """Return real-time dashboard overview metrics without blocking the event loop."""
    health, snap = await asyncio.gather(
        compute_health(),
        asyncio.to_thread(_read_dashboard_snapshot),
    )
    health_resp, _ = health
    counts: dict[str, int] = snap["counts"]

    pending = counts.get("pending", 0)
    queued = counts.get("queued", 0)
    running = counts.get("running", 0)
    completed = counts.get("completed", 0)
    failed = counts.get("failed", 0)
    cancelled = counts.get("cancelled", 0)
    total_tasks = pending + queued + running + completed + failed + cancelled

    ollama_details = health_resp.components["ollama"].details
    models_count = int(ollama_details.get("models_count", 0))

    series = [
        {"status": "Completed", "count": completed},
        {"status": "Running", "count": running},
        {"status": "Queued", "count": queued},
        {"status": "Pending", "count": pending},
        {"status": "Failed", "count": failed},
        {"status": "Cancelled", "count": cancelled},
    ]

    return DashboardOverviewResponse(
        system_status=health_resp.status,
        backend_health=health_resp.components["backend"],
        database_health=health_resp.components["database"],
        ollama_health=health_resp.components["ollama"],
        search_health=health_resp.components["search"],
        active_model=str(snap["active_model"]),
        available_models_count=models_count,
        total_tasks=total_tasks,
        pending_tasks=pending,
        queued_tasks=queued,
        running_tasks=running,
        completed_tasks=completed,
        failed_tasks=failed,
        cancelled_tasks=cancelled,
        total_reports=int(snap["total_reports"]),
        total_sources=int(snap["total_sources"]),
        recent_activity=snap["recent_activity"],
        recent_reports=snap["recent_reports"],
        task_status_series=series,
    )
