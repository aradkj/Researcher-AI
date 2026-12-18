"""Repository helpers for ResearchTask and related persistence operations."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.db.models import (
    Agent,
    AgentConfiguration,
    ApplicationSetting,
    AuditRecord,
    ExecutionEvent,
    ModelConfiguration,
    ResearchFinding,
    ResearchReport,
    ResearchSession,
    ResearchSource,
    ResearchTask,
    TaskExecution,
)


class TaskRepository:
    """Data access layer for research tasks and executions."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, task: ResearchTask) -> ResearchTask:
        self.db.add(task)
        self.db.flush()
        return task

    def get(self, task_id: str, *, include_relations: bool = False) -> ResearchTask | None:
        stmt = select(ResearchTask).where(ResearchTask.id == task_id)
        if include_relations:
            stmt = stmt.options(
                selectinload(ResearchTask.executions),
                selectinload(ResearchTask.sessions),
                selectinload(ResearchTask.sources),
                selectinload(ResearchTask.findings),
                selectinload(ResearchTask.reports),
            )
        return self.db.execute(stmt).scalar_one_or_none()

    def list(
        self,
        *,
        status: str | None = None,
        agent_id: str | None = None,
        search: str | None = None,
        offset: int = 0,
        limit: int = 25,
    ) -> tuple[list[ResearchTask], int]:
        stmt = select(ResearchTask)
        count_stmt = select(func.count(ResearchTask.id))
        filters: list[Any] = []
        if status:
            filters.append(ResearchTask.status == status)
        if agent_id:
            filters.append(ResearchTask.agent_id == agent_id)
        if search:
            pattern = f"%{search.strip()}%"
            filters.append(
                or_(
                    ResearchTask.title.ilike(pattern),
                    ResearchTask.question.ilike(pattern),
                )
            )
        if filters:
            stmt = stmt.where(*filters)
            count_stmt = count_stmt.where(*filters)
        total = int(self.db.execute(count_stmt).scalar_one())
        rows = (
            self.db.execute(stmt.order_by(ResearchTask.created_at.desc()).offset(offset).limit(limit))
            .scalars()
            .all()
        )
        return list(rows), total

    def count_by_status(self) -> dict[str, int]:
        stmt = select(ResearchTask.status, func.count(ResearchTask.id)).group_by(ResearchTask.status)
        return {str(status): int(count) for status, count in self.db.execute(stmt).all()}

    def next_attempt_number(self, task_id: str) -> int:
        stmt = select(func.coalesce(func.max(TaskExecution.attempt_number), 0)).where(
            TaskExecution.task_id == task_id
        )
        return int(self.db.execute(stmt).scalar_one()) + 1

    def add_execution(self, execution: TaskExecution) -> TaskExecution:
        self.db.add(execution)
        self.db.flush()
        return execution

    def upsert_session(self, task_id: str, thread_id: str, **fields: Any) -> ResearchSession:
        existing = self.db.execute(
            select(ResearchSession).where(ResearchSession.thread_id == thread_id)
        ).scalar_one_or_none()
        if existing is None:
            existing = ResearchSession(task_id=task_id, thread_id=thread_id, **fields)
            self.db.add(existing)
        else:
            for key, value in fields.items():
                setattr(existing, key, value)
        self.db.flush()
        return existing

    def upsert_source(self, task_id: str, url: str, **fields: Any) -> ResearchSource:
        existing = self.db.execute(
            select(ResearchSource).where(
                ResearchSource.task_id == task_id,
                ResearchSource.url == url,
            )
        ).scalar_one_or_none()
        if existing is None:
            existing = ResearchSource(task_id=task_id, url=url, **fields)
            self.db.add(existing)
        else:
            for key, value in fields.items():
                setattr(existing, key, value)
        self.db.flush()
        return existing

    def add_finding(self, finding: ResearchFinding) -> ResearchFinding:
        self.db.add(finding)
        self.db.flush()
        return finding

    def delete(self, task: ResearchTask) -> None:
        self.db.delete(task)
        self.db.flush()


class AgentRepository:
    """Data access layer for agents and configurations."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_slug(self, slug: str) -> Agent | None:
        stmt = (
            select(Agent)
            .where(Agent.slug == slug)
            .options(selectinload(Agent.configurations))
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def get(self, agent_id: str) -> Agent | None:
        stmt = (
            select(Agent)
            .where(Agent.id == agent_id)
            .options(selectinload(Agent.configurations))
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def list(self) -> list[Agent]:
        stmt = (
            select(Agent)
            .options(selectinload(Agent.configurations))
            .order_by(Agent.created_at.asc())
        )
        return list(self.db.execute(stmt).scalars().all())

    def ensure_default_researcher(self, default_model: str) -> Agent:
        existing = self.get_by_slug("primary-researcher")
        if existing is not None:
            return existing
        agent = Agent(
            slug="primary-researcher",
            name="Primary Researcher Agent",
            description=(
                "Autonomous LangGraph multi-stage research agent that decomposes questions, "
                "plans searches, collects and validates web sources, evaluates evidence and gaps, "
                "checks contradictions, and produces cited structured reports."
            ),
            agent_type="researcher",
            status="idle",
            enabled=True,
            default_model=default_model,
            version="1.0.0",
        )
        self.db.add(agent)
        self.db.flush()
        config = AgentConfiguration(
            agent_id=agent.id,
            config_version=1,
            is_active=True,
            system_prompt=(
                "You are a rigorous, evidence-driven research analyst. Distinguish verified facts "
                "from assumptions, cite real source URLs only, surface contradictions, and "
                "explicitly state uncertainty and missing evidence."
            ),
            max_iterations=2,
            max_subquestions=5,
            max_searches=12,
            max_sources=20,
            temperature="0.2",
            parameters_json={"workflow": "langgraph-v1", "requires_citations": True},
        )
        self.db.add(config)
        self.db.flush()
        return agent


class ReportRepository:
    """Data access layer for generated reports."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def create(self, report: ResearchReport) -> ResearchReport:
        self.db.add(report)
        self.db.flush()
        return report

    def get(self, report_id: str) -> ResearchReport | None:
        return self.db.execute(
            select(ResearchReport).where(ResearchReport.id == report_id)
        ).scalar_one_or_none()

    def list(
        self,
        *,
        task_id: str | None = None,
        confidence_level: str | None = None,
        search: str | None = None,
        offset: int = 0,
        limit: int = 25,
    ) -> tuple[list[ResearchReport], int]:
        stmt = select(ResearchReport)
        count_stmt = select(func.count(ResearchReport.id))
        filters: list[Any] = []
        if task_id:
            filters.append(ResearchReport.task_id == task_id)
        if confidence_level:
            filters.append(ResearchReport.confidence_level == confidence_level)
        if search:
            pattern = f"%{search.strip()}%"
            filters.append(
                or_(
                    ResearchReport.title.ilike(pattern),
                    ResearchReport.question.ilike(pattern),
                    ResearchReport.executive_summary.ilike(pattern),
                )
            )
        if filters:
            stmt = stmt.where(*filters)
            count_stmt = count_stmt.where(*filters)
        total = int(self.db.execute(count_stmt).scalar_one())
        rows = (
            self.db.execute(
                stmt.order_by(ResearchReport.generated_at.desc()).offset(offset).limit(limit)
            )
            .scalars()
            .all()
        )
        return list(rows), total


class SourceRepository:
    """Data access layer for collected research sources."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def list(
        self,
        *,
        task_id: str | None = None,
        domain: str | None = None,
        status: str | None = None,
        search: str | None = None,
        offset: int = 0,
        limit: int = 25,
    ) -> tuple[list[ResearchSource], int]:
        stmt = select(ResearchSource)
        count_stmt = select(func.count(ResearchSource.id))
        filters: list[Any] = []
        if task_id:
            filters.append(ResearchSource.task_id == task_id)
        if domain:
            filters.append(ResearchSource.domain.ilike(f"%{domain.strip()}%"))
        if status:
            filters.append(ResearchSource.status == status)
        if search:
            pattern = f"%{search.strip()}%"
            filters.append(
                or_(
                    ResearchSource.title.ilike(pattern),
                    ResearchSource.url.ilike(pattern),
                    ResearchSource.evidence_summary.ilike(pattern),
                )
            )
        if filters:
            stmt = stmt.where(*filters)
            count_stmt = count_stmt.where(*filters)
        total = int(self.db.execute(count_stmt).scalar_one())
        rows = (
            self.db.execute(
                stmt.order_by(ResearchSource.retrieved_at.desc()).offset(offset).limit(limit)
            )
            .scalars()
            .all()
        )
        return list(rows), total


class EventRepository:
    """Data access layer for execution events and audit logs."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def add_event(self, event: ExecutionEvent) -> ExecutionEvent:
        self.db.add(event)
        self.db.flush()
        return event

    def add_audit(self, record: AuditRecord) -> AuditRecord:
        self.db.add(record)
        self.db.flush()
        return record

    def list_events(
        self,
        *,
        task_id: str | None = None,
        agent_id: str | None = None,
        event_type: str | None = None,
        severity: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[ExecutionEvent], int]:
        stmt = select(ExecutionEvent)
        count_stmt = select(func.count(ExecutionEvent.id))
        filters: list[Any] = []
        if task_id:
            filters.append(ExecutionEvent.task_id == task_id)
        if agent_id:
            filters.append(ExecutionEvent.agent_id == agent_id)
        if event_type:
            filters.append(ExecutionEvent.event_type == event_type)
        if severity:
            filters.append(ExecutionEvent.severity == severity)
        if since:
            filters.append(ExecutionEvent.created_at >= since)
        if until:
            filters.append(ExecutionEvent.created_at <= until)
        if filters:
            stmt = stmt.where(*filters)
            count_stmt = count_stmt.where(*filters)
        total = int(self.db.execute(count_stmt).scalar_one())
        rows = (
            self.db.execute(
                stmt.order_by(ExecutionEvent.created_at.desc(), ExecutionEvent.id.desc())
                .offset(offset)
                .limit(limit)
            )
            .scalars()
            .all()
        )
        return list(rows), total

    def list_events_after_id(
        self,
        after_event_id: str,
        *,
        task_id: str | None = None,
        limit: int = 200,
    ) -> tuple[list[ExecutionEvent], bool]:
        """Return persisted events strictly after `after_event_id` in chronological order.

        Returns `(events, anchor_found)`. If `anchor_found` is False, the caller must
        emit an explicit `replay_gap` warning rather than pretending history is complete.
        """
        anchor = self.db.get(ExecutionEvent, after_event_id)
        if anchor is None:
            return [], False
        if task_id and anchor.task_id != task_id:
            return [], False

        stmt = select(ExecutionEvent).where(
            or_(
                ExecutionEvent.created_at > anchor.created_at,
                and_(
                    ExecutionEvent.created_at == anchor.created_at,
                    ExecutionEvent.id > anchor.id,
                ),
            )
        )
        if task_id:
            stmt = stmt.where(ExecutionEvent.task_id == task_id)
        rows = (
            self.db.execute(
                stmt.order_by(ExecutionEvent.created_at.asc(), ExecutionEvent.id.asc())
                .limit(max(1, min(limit, 500)))
            )
            .scalars()
            .all()
        )
        return list(rows), True


class ConfigRepository:
    """Data access layer for model configs and application settings."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def list_models(self) -> list[ModelConfiguration]:
        stmt = select(ModelConfiguration).order_by(
            ModelConfiguration.is_default.desc(), ModelConfiguration.name.asc()
        )
        return list(self.db.execute(stmt).scalars().all())

    def get_model(self, name: str) -> ModelConfiguration | None:
        return self.db.execute(
            select(ModelConfiguration).where(ModelConfiguration.name == name)
        ).scalar_one_or_none()

    def set_default_model(self, name: str) -> ModelConfiguration:
        models = self.list_models()
        target: ModelConfiguration | None = None
        for model in models:
            if model.name == name:
                model.is_default = True
                target = model
            else:
                model.is_default = False
        if target is None:
            target = ModelConfiguration(name=name, is_default=True, is_available=False)
            self.db.add(target)
        self.db.flush()
        return target

    def list_settings(self) -> list[ApplicationSetting]:
        return list(
            self.db.execute(select(ApplicationSetting).order_by(ApplicationSetting.key.asc()))
            .scalars()
            .all()
        )

    def get_setting(self, key: str) -> ApplicationSetting | None:
        return self.db.execute(
            select(ApplicationSetting).where(ApplicationSetting.key == key)
        ).scalar_one_or_none()

    def upsert_setting(
        self,
        key: str,
        value_json: dict[str, Any],
        *,
        category: str = "general",
        description: str = "",
        is_secret: bool = False,
    ) -> ApplicationSetting:
        existing = self.get_setting(key)
        if existing is None:
            existing = ApplicationSetting(
                key=key,
                value_json=value_json,
                category=category,
                description=description,
                is_secret=is_secret,
            )
            self.db.add(existing)
        else:
            existing.value_json = value_json
            if category:
                existing.category = category
            if description:
                existing.description = description
            existing.is_secret = is_secret
        self.db.flush()
        return existing
