"""Versioned API v1 router aggregating all feature routes."""

from fastapi import APIRouter

from app.api.routes import (
    activity,
    agents,
    dashboard,
    health,
    memories,
    models,
    reports,
    research,
    settings,
    sources,
    tasks,
)

api_v1_router = APIRouter()
api_v1_router.include_router(health.router)
api_v1_router.include_router(dashboard.router)
api_v1_router.include_router(agents.router)
api_v1_router.include_router(tasks.router)
api_v1_router.include_router(research.router)
api_v1_router.include_router(reports.router)
api_v1_router.include_router(sources.router)
api_v1_router.include_router(memories.router)
api_v1_router.include_router(activity.router)
api_v1_router.include_router(models.router)
api_v1_router.include_router(settings.router)
