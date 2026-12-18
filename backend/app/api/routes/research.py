"""Convenience research submission endpoint delegating to task orchestration."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, status

from app.api.routes.tasks import _create_task_in_thread, _prepare_start_in_thread
from app.schemas.api import ResearchTaskCreateRequest, ResearchTaskSummaryOut
from app.services.research_service import schedule_task_execution

router = APIRouter(prefix="/research", tags=["research"])


@router.post("/submit", response_model=ResearchTaskSummaryOut, status_code=status.HTTP_201_CREATED)
async def submit_research(payload: ResearchTaskCreateRequest) -> ResearchTaskSummaryOut:
    """Submit a new research question and enqueue the LangGraph workflow."""
    task_out = await asyncio.to_thread(_create_task_in_thread, payload)
    if payload.auto_start:
        await asyncio.to_thread(_prepare_start_in_thread, task_out.id)
        schedule_task_execution(task_out.id, _already_validated=True)
        task_out = task_out.model_copy(update={"status": "queued", "current_stage": "queued"})
    return task_out
