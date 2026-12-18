"""Agent management and execution history endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.db.models import Agent
from app.db.repositories.repositories import AgentRepository, TaskRepository
from app.db.session import get_db
from app.schemas.api import (
    AgentConfigurationOut,
    AgentOut,
    AgentUpdateRequest,
    PaginatedResponse,
    ResearchTaskSummaryOut,
)
from app.services.event_service import record_audit
from app.services.settings_service import get_effective_runtime_config

router = APIRouter(prefix="/agents", tags=["agents"])


def _serialize_agent(agent: Agent) -> AgentOut:
    active_cfg = next((c for c in agent.configurations if c.is_active), None)
    return AgentOut(
        id=agent.id,
        slug=agent.slug,
        name=agent.name,
        description=agent.description,
        agent_type=agent.agent_type,
        status=agent.status,
        enabled=agent.enabled,
        default_model=agent.default_model,
        version=agent.version,
        created_at=agent.created_at,
        updated_at=agent.updated_at,
        active_configuration=(
            AgentConfigurationOut.model_validate(active_cfg) if active_cfg else None
        ),
    )


@router.get("", response_model=PaginatedResponse[AgentOut])
def list_agents(db: Session = Depends(get_db)) -> PaginatedResponse[AgentOut]:
    repo = AgentRepository(db)
    effective = get_effective_runtime_config(db)
    repo.ensure_default_researcher(str(effective["ollama_default_model"]))
    db.commit()
    agents = repo.list()
    items = [_serialize_agent(a) for a in agents]
    return PaginatedResponse(items=items, total=len(items), page=1, page_size=max(len(items), 1))


@router.get("/{agent_id}", response_model=AgentOut)
def get_agent(agent_id: str, db: Session = Depends(get_db)) -> AgentOut:
    agent = AgentRepository(db).get(agent_id)
    if agent is None:
        raise NotFoundError(f"Agent '{agent_id}' not found.")
    return _serialize_agent(agent)


@router.patch("/{agent_id}", response_model=AgentOut)
def update_agent(
    agent_id: str,
    payload: AgentUpdateRequest,
    db: Session = Depends(get_db),
) -> AgentOut:
    agent = AgentRepository(db).get(agent_id)
    if agent is None:
        raise NotFoundError(f"Agent '{agent_id}' not found.")
    updates = payload.model_dump(exclude_unset=True, exclude_none=True)
    for key, val in updates.items():
        setattr(agent, key, val)
    db.commit()
    db.refresh(agent)
    record_audit(
        action="agent.update",
        resource_type="agent",
        resource_id=agent.id,
        details=updates,
    )
    return _serialize_agent(agent)


@router.get("/{agent_id}/tasks", response_model=PaginatedResponse[ResearchTaskSummaryOut])
def list_agent_tasks(
    agent_id: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> PaginatedResponse[ResearchTaskSummaryOut]:
    agent = AgentRepository(db).get(agent_id)
    if agent is None:
        raise NotFoundError(f"Agent '{agent_id}' not found.")
    rows, total = TaskRepository(db).list(
        agent_id=agent_id,
        offset=(page - 1) * page_size,
        limit=page_size,
    )
    return PaginatedResponse(
        items=[ResearchTaskSummaryOut.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )
