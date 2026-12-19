"""PostgreSQL/SQLAlchemy-backed LangGraph checkpoint saver using official BaseCheckpointSaver API."""

from __future__ import annotations

import asyncio
import re
import threading
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
    get_checkpoint_metadata,
)
from sqlalchemy import and_, delete, desc, select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.db.models.checkpoint import LangGraphCheckpoint, LangGraphCheckpointWrite
from app.db.models.research import ResearchTask
from app.db.session import db_session

logger = get_logger(__name__)

SessionFactory = Callable[[], AbstractContextManager[Session]]

# Metadata/state keys that must never be persisted into checkpoint payloads
_SECRET_KEY_MARKERS = (
    "api_key",
    "password",
    "secret",
    "token",
    "credential",
    "authorization",
    "cookie",
)
_SECRET_VALUE_RE = re.compile(
    r"(?:bearer\s+[A-Za-z0-9._\-]{16,}|sk-[A-Za-z0-9]{16,}|tvly-[A-Za-z0-9]{16,}|BSA[A-Za-z0-9]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|(?:api[_-]?key|password|secret)\s*[:=]\s*\S{6,})",
    re.IGNORECASE,
)


# Maximum recursive container depth before failing closed (subtrees beyond this limit are
# replaced with "[REDACTED_DEPTH_LIMIT]" and NEVER returned unsanitized).
_MAX_SANITIZE_DEPTH = 8
_REDACTED_DEPTH_MARKER = "[REDACTED_DEPTH_LIMIT]"
_REDACTED_CYCLE_MARKER = "[REDACTED_CYCLE]"
_REDACTED_SECRET_MARKER = "[REDACTED_SECRET]"
_REDACTED_KEY_MARKER = "[REDACTED_KEY]"


def _validate_identifier(value: str, field_name: str) -> str:
    clean = str(value or "")
    if "\x00" in clean or len(clean) > 120:
        raise CheckpointIntegrityError(f"Invalid {field_name} format.")
    if field_name == "thread_id" and not clean.strip():
        raise CheckpointIntegrityError("thread_id must not be empty.")
    return clean


def _is_secret_key(key: Any) -> bool:
    lowered = str(key).lower()
    return any(marker in lowered for marker in _SECRET_KEY_MARKERS)


def _is_credential_pattern_key(key: Any) -> bool:
    """Detect credential-like patterns inside dictionary keys (str or UTF-8 bytes)."""
    if isinstance(key, str):
        return bool(_SECRET_VALUE_RE.search(key))
    if isinstance(key, (bytes, bytearray)):
        try:
            decoded = key.decode("utf-8")
        except UnicodeDecodeError:
            return True
        return bool(_SECRET_VALUE_RE.search(decoded))
    return False


def _next_redacted_key(existing: dict[Any, Any]) -> str:
    """Return a deterministic collision-free replacement key that never overwrites safe entries."""
    if _REDACTED_KEY_MARKER not in existing:
        return _REDACTED_KEY_MARKER
    idx = 2
    while f"[REDACTED_KEY_{idx}]" in existing:
        idx += 1
    return f"[REDACTED_KEY_{idx}]"


def _sanitize_value(
    value: Any,
    _depth: int = 0,
    _seen: set[int] | None = None,
) -> Any:
    """Recursively scrub secret keys, credential-pattern keys, and credential values (fail-closed).

    Protection boundary:
    - Removes mapping entries whose keys contain known secret markers (`api_key`, `password`,
      `secret`, `token`, `credential`, `authorization`, `cookie`).
    - Replaces mapping keys matching credential-like patterns (Bearer, `sk-`, `tvly-`, `BSA`,
      `gh*_`, `key=...`) with collision-safe `[REDACTED_KEY]` markers while still sanitizing values.
    - Redacts credential-like string patterns in values and UTF-8 bytes.
    - Fails closed beyond `_MAX_SANITIZE_DEPTH` (replaces subtree with `_REDACTED_DEPTH_MARKER`),
      on cyclic containers (`_REDACTED_CYCLE_MARKER`), non-UTF-8 bytes, and opaque objects.
    - NOTE: Pattern-based redaction cannot detect every arbitrary unlabelled/high-entropy secret.
    """
    if value is None or isinstance(value, (bool, int, float)):
        return value

    if _depth > _MAX_SANITIZE_DEPTH:
        return _REDACTED_DEPTH_MARKER

    if isinstance(value, str):
        return _SECRET_VALUE_RE.sub(_REDACTED_SECRET_MARKER, value)

    if isinstance(value, (bytes, bytearray)):
        try:
            decoded = value.decode("utf-8")
        except UnicodeDecodeError:
            return _REDACTED_SECRET_MARKER
        scrubbed = _SECRET_VALUE_RE.sub(_REDACTED_SECRET_MARKER, decoded)
        if scrubbed != decoded:
            return scrubbed.encode("utf-8")
        return bytes(value)

    seen = set() if _seen is None else _seen
    if isinstance(value, dict):
        obj_id = id(value)
        if obj_id in seen:
            return _REDACTED_CYCLE_MARKER
        seen.add(obj_id)
        try:
            sanitized: dict[Any, Any] = {}
            for k, v in value.items():
                if _is_secret_key(k):
                    continue
                if _is_credential_pattern_key(k):
                    safe_k = _next_redacted_key(sanitized)
                    sanitized[safe_k] = _sanitize_value(v, _depth + 1, seen)
                else:
                    # Also handle rare edge case where a pre-existing key collides with a redacted key
                    target_k = _next_redacted_key(sanitized) if k in sanitized else k
                    sanitized[target_k] = _sanitize_value(v, _depth + 1, seen)
            return sanitized
        finally:
            seen.discard(obj_id)

    if isinstance(value, list):
        obj_id = id(value)
        if obj_id in seen:
            return _REDACTED_CYCLE_MARKER
        seen.add(obj_id)
        try:
            return [_sanitize_value(item, _depth + 1, seen) for item in value]
        finally:
            seen.discard(obj_id)

    if isinstance(value, tuple):
        obj_id = id(value)
        if obj_id in seen:
            return _REDACTED_CYCLE_MARKER
        seen.add(obj_id)
        try:
            return tuple(_sanitize_value(item, _depth + 1, seen) for item in value)
        finally:
            seen.discard(obj_id)

    if isinstance(value, set):
        obj_id = id(value)
        if obj_id in seen:
            return _REDACTED_CYCLE_MARKER
        seen.add(obj_id)
        try:
            return {_sanitize_value(item, _depth + 1, seen) for item in value}
        finally:
            seen.discard(obj_id)

    # Unsupported opaque objects cannot be safely inspected for nested secrets; fail closed.
    return _REDACTED_SECRET_MARKER


def _scrub_metadata(meta: dict[str, Any]) -> dict[str, Any]:
    """Remove secret-like keys and credential values before checkpoint serialization."""
    scrubbed = _sanitize_value(dict(meta))
    if not isinstance(scrubbed, dict):
        raise CheckpointIntegrityError("Checkpoint metadata failed safe sanitization.")
    return scrubbed


class CheckpointIntegrityError(RuntimeError):
    """Raised when a persisted checkpoint blob cannot be deserialized or fails validation."""


@dataclass(slots=True)
class CheckpointRecoveryDecision:
    """Explicit result of checking whether an interrupted task checkpoint is safe to resume."""

    resumable: bool
    reason: str
    thread_id: str | None = None
    checkpoint_id: str | None = None
    current_stage: str | None = None


def _extract_task_id_from_thread(thread_id: str) -> str | None:
    """Extract UUID task_id from canonical thread IDs formatted as `task-<uuid>-exec-<short>`."""
    if not thread_id.startswith("task-"):
        return None
    marker = "-exec-"
    if marker in thread_id:
        candidate = thread_id[len("task-") : thread_id.index(marker)]
        return candidate[:36] if len(candidate) == 36 else None
    return None


class SQLAlchemyCheckpointSaver(BaseCheckpointSaver[str]):
    """Durable checkpoint saver implementing the official langgraph-checkpoint 4.x contract.

    Works seamlessly against PostgreSQL 16 in production and SQLite in isolated unit tests.
    """

    def __init__(self, session_factory: SessionFactory = db_session) -> None:
        super().__init__()
        self._session_factory = session_factory
        self._lock = threading.RLock()

    def _deserialize_row(self, row: LangGraphCheckpoint, db: Session) -> CheckpointTuple:
        try:
            checkpoint: Checkpoint = self.serde.loads_typed(
                (row.checkpoint_type, row.checkpoint_blob)
            )
            metadata: CheckpointMetadata = self.serde.loads_typed(
                (row.metadata_type, row.metadata_blob)
            )
        except Exception as exc:
            raise CheckpointIntegrityError(
                f"Corrupt or incompatible checkpoint '{row.checkpoint_id}' on thread '{row.thread_id}': {exc}"
            ) from exc
        if not isinstance(checkpoint, dict) or "id" not in checkpoint or not isinstance(metadata, dict):
            raise CheckpointIntegrityError(
                f"Corrupt or incompatible checkpoint structure '{row.checkpoint_id}' on thread '{row.thread_id}'."
            )

        write_rows = (
            db.execute(
                select(LangGraphCheckpointWrite)
                .where(
                    and_(
                        LangGraphCheckpointWrite.thread_id == row.thread_id,
                        LangGraphCheckpointWrite.checkpoint_ns == row.checkpoint_ns,
                        LangGraphCheckpointWrite.checkpoint_id == row.checkpoint_id,
                    )
                )
                .order_by(LangGraphCheckpointWrite.lg_task_id.asc(), LangGraphCheckpointWrite.idx.asc())
            )
            .scalars()
            .all()
        )
        pending_writes: list[tuple[str, str, Any]] = []
        for w in write_rows:
            try:
                value = self.serde.loads_typed((w.write_type, w.write_blob))
            except Exception as exc:
                raise CheckpointIntegrityError(
                    f"Corrupt pending write '{w.channel}' on checkpoint '{row.checkpoint_id}': {exc}"
                ) from exc
            pending_writes.append((w.lg_task_id, w.channel, value))

        config: RunnableConfig = {
            "configurable": {
                "thread_id": row.thread_id,
                "checkpoint_ns": row.checkpoint_ns,
                "checkpoint_id": row.checkpoint_id,
            }
        }
        parent_config: RunnableConfig | None = None
        if row.parent_checkpoint_id:
            parent_config = {
                "configurable": {
                    "thread_id": row.thread_id,
                    "checkpoint_ns": row.checkpoint_ns,
                    "checkpoint_id": row.parent_checkpoint_id,
                }
            }
        return CheckpointTuple(
            config=config,
            checkpoint=checkpoint,
            metadata=metadata,
            parent_config=parent_config,
            pending_writes=pending_writes,
        )

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        configurable = config.get("configurable", {})
        thread_id = str(configurable.get("thread_id", ""))
        checkpoint_ns = str(configurable.get("checkpoint_ns", ""))
        checkpoint_id = get_checkpoint_id(config)
        if not thread_id:
            return None

        with self._lock, self._session_factory() as db:
            stmt = select(LangGraphCheckpoint).where(
                and_(
                    LangGraphCheckpoint.thread_id == thread_id,
                    LangGraphCheckpoint.checkpoint_ns == checkpoint_ns,
                )
            )
            if checkpoint_id:
                stmt = stmt.where(LangGraphCheckpoint.checkpoint_id == checkpoint_id)
            else:
                stmt = stmt.order_by(
                    desc(LangGraphCheckpoint.created_at),
                    desc(LangGraphCheckpoint.checkpoint_id),
                ).limit(1)
            row = db.execute(stmt).scalar_one_or_none()
            if row is None:
                return None
            return self._deserialize_row(row, db)

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        with self._lock, self._session_factory() as db:
            stmt = select(LangGraphCheckpoint)
            if config is not None:
                configurable = config.get("configurable", {})
                if configurable.get("thread_id"):
                    stmt = stmt.where(
                        LangGraphCheckpoint.thread_id == str(configurable["thread_id"])
                    )
                if "checkpoint_ns" in configurable:
                    stmt = stmt.where(
                        LangGraphCheckpoint.checkpoint_ns == str(configurable["checkpoint_ns"])
                    )
                cp_id = get_checkpoint_id(config)
                if cp_id:
                    stmt = stmt.where(LangGraphCheckpoint.checkpoint_id == cp_id)
            if before is not None:
                before_id = get_checkpoint_id(before)
                if before_id:
                    stmt = stmt.where(LangGraphCheckpoint.checkpoint_id < before_id)

            stmt = stmt.order_by(
                desc(LangGraphCheckpoint.created_at),
                desc(LangGraphCheckpoint.checkpoint_id),
            )
            if limit is not None:
                stmt = stmt.limit(max(1, limit))

            rows = db.execute(stmt).scalars().all()
            for row in rows:
                tup = self._deserialize_row(row, db)
                if filter:
                    meta = tup.metadata or {}
                    if not all(meta.get(k) == v for k, v in filter.items()):
                        continue
                yield tup

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        del new_versions
        configurable = config.get("configurable", {})
        thread_id = _validate_identifier(str(configurable.get("thread_id", "")), "thread_id")
        checkpoint_ns = _validate_identifier(str(configurable.get("checkpoint_ns", "")), "checkpoint_ns")
        parent_id = configurable.get("checkpoint_id")
        checkpoint_id = _validate_identifier(str(checkpoint["id"]), "checkpoint_id")
        explicit_task_id = configurable.get("research_task_id") or _extract_task_id_from_thread(thread_id)

        # Sanitize the ENTIRE checkpoint payload (channel_values, pending_sends, versions, etc.),
        # not only channel_values. Fail closed if the resulting structure is invalid.
        safe_checkpoint = _sanitize_value(dict(checkpoint))
        if not isinstance(safe_checkpoint, dict) or "id" not in safe_checkpoint:
            raise CheckpointIntegrityError("Checkpoint failed safe sanitization.")
        try:
            cp_type, cp_blob = self.serde.dumps_typed(safe_checkpoint)
            safe_meta = _scrub_metadata(dict(get_checkpoint_metadata(config, metadata)))
            meta_type, meta_blob = self.serde.dumps_typed(safe_meta)
        except CheckpointIntegrityError:
            raise
        except Exception as exc:
            raise CheckpointIntegrityError("Failed to serialize sanitized checkpoint.") from exc

        with self._lock, self._session_factory() as db:
            # Verify optional task foreign key exists to prevent orphan FK errors
            resolved_task_id: str | None = None
            if explicit_task_id and db.get(ResearchTask, str(explicit_task_id)) is not None:
                resolved_task_id = str(explicit_task_id)

            existing = db.execute(
                select(LangGraphCheckpoint).where(
                    and_(
                        LangGraphCheckpoint.thread_id == thread_id,
                        LangGraphCheckpoint.checkpoint_ns == checkpoint_ns,
                        LangGraphCheckpoint.checkpoint_id == checkpoint_id,
                    )
                )
            ).scalar_one_or_none()
            if existing is None:
                db.add(
                    LangGraphCheckpoint(
                        thread_id=thread_id,
                        checkpoint_ns=checkpoint_ns,
                        checkpoint_id=checkpoint_id,
                        parent_checkpoint_id=str(parent_id) if parent_id else None,
                        task_id=resolved_task_id,
                        checkpoint_type=cp_type,
                        checkpoint_blob=cp_blob,
                        metadata_type=meta_type,
                        metadata_blob=meta_blob,
                    )
                )
            else:
                existing.checkpoint_type = cp_type
                existing.checkpoint_blob = cp_blob
                existing.metadata_type = meta_type
                existing.metadata_blob = meta_blob
                existing.parent_checkpoint_id = str(parent_id) if parent_id else existing.parent_checkpoint_id
                if resolved_task_id:
                    existing.task_id = resolved_task_id
            db.flush()

        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint_id,
            }
        }

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        configurable = config.get("configurable", {})
        thread_id = _validate_identifier(str(configurable.get("thread_id", "")), "thread_id")
        checkpoint_ns = _validate_identifier(str(configurable.get("checkpoint_ns", "")), "checkpoint_ns")
        checkpoint_id = _validate_identifier(str(configurable.get("checkpoint_id", "")), "checkpoint_id")

        with self._lock, self._session_factory() as db:
            for idx, (channel, value) in enumerate(writes):
                mapped_idx = WRITES_IDX_MAP.get(channel, idx)
                safe_value = (
                    _REDACTED_SECRET_MARKER
                    if (_is_secret_key(channel) or _is_credential_pattern_key(channel))
                    else _sanitize_value(value)
                )
                try:
                    write_type, write_blob = self.serde.dumps_typed(safe_value)
                except Exception as exc:
                    raise CheckpointIntegrityError("Failed to serialize sanitized checkpoint write.") from exc
                existing = db.execute(
                    select(LangGraphCheckpointWrite).where(
                        and_(
                            LangGraphCheckpointWrite.thread_id == thread_id,
                            LangGraphCheckpointWrite.checkpoint_ns == checkpoint_ns,
                            LangGraphCheckpointWrite.checkpoint_id == checkpoint_id,
                            LangGraphCheckpointWrite.lg_task_id == task_id,
                            LangGraphCheckpointWrite.idx == mapped_idx,
                        )
                    )
                ).scalar_one_or_none()
                if existing is None:
                    db.add(
                        LangGraphCheckpointWrite(
                            thread_id=thread_id,
                            checkpoint_ns=checkpoint_ns,
                            checkpoint_id=checkpoint_id,
                            lg_task_id=task_id,
                            idx=mapped_idx,
                            channel=channel,
                            write_type=write_type,
                            write_blob=write_blob,
                            task_path=task_path,
                        )
                    )
                elif mapped_idx >= 0:
                    # Preserve earlier error/interrupt writes unless regular channel update
                    existing.channel = channel
                    existing.write_type = write_type
                    existing.write_blob = write_blob
                    existing.task_path = task_path
            db.flush()

    def delete_thread(self, thread_id: str) -> None:
        with self._lock, self._session_factory() as db:
            db.execute(
                delete(LangGraphCheckpointWrite).where(
                    LangGraphCheckpointWrite.thread_id == thread_id
                )
            )
            db.execute(
                delete(LangGraphCheckpoint).where(LangGraphCheckpoint.thread_id == thread_id)
            )
            db.flush()

    # Async wrappers running sync SQLAlchemy strictly in worker threads
    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        return await asyncio.to_thread(self.get_tuple, config)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        items = await asyncio.to_thread(
            lambda: list(self.list(config, filter=filter, before=before, limit=limit))
        )
        for item in items:
            yield item

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return await asyncio.to_thread(self.put, config, checkpoint, metadata, new_versions)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)

    async def adelete_thread(self, thread_id: str) -> None:
        await asyncio.to_thread(self.delete_thread, thread_id)


def get_latest_thread_for_task(
    db: Session,
    task_id: str,
) -> tuple[str, str] | None:
    """Return `(thread_id, checkpoint_id)` for the most recent checkpoint linked to `task_id`."""
    row = db.execute(
        select(LangGraphCheckpoint.thread_id, LangGraphCheckpoint.checkpoint_id)
        .where(LangGraphCheckpoint.task_id == task_id)
        .order_by(desc(LangGraphCheckpoint.created_at), desc(LangGraphCheckpoint.checkpoint_id))
        .limit(1)
    ).first()
    if row is None:
        return None
    return str(row[0]), str(row[1])


def validate_checkpoint_for_resume(
    *,
    task_id: str,
    session_factory: SessionFactory = db_session,
    saver: SQLAlchemyCheckpointSaver | None = None,
) -> CheckpointRecoveryDecision:
    """Strictly validate whether a task has a safe, non-corrupt, resumable checkpoint."""
    checkpointer = saver or SQLAlchemyCheckpointSaver(session_factory=session_factory)
    with session_factory() as db:
        task = db.get(ResearchTask, task_id)
        if task is None:
            return CheckpointRecoveryDecision(
                resumable=False,
                reason=f"Task '{task_id}' does not exist.",
            )
        if task.status == "completed":
            return CheckpointRecoveryDecision(
                resumable=False,
                reason="Task is already completed and must not be resumed.",
            )
        if task.status == "cancelled" or task.cancel_requested:
            return CheckpointRecoveryDecision(
                resumable=False,
                reason="Task was explicitly cancelled and must not be auto-resumed.",
            )
        if task.status == "running":
            return CheckpointRecoveryDecision(
                resumable=False,
                reason="Task is currently running.",
            )
        latest = get_latest_thread_for_task(db, task_id)
        if latest is None:
            return CheckpointRecoveryDecision(
                resumable=False,
                reason="No persisted checkpoint exists for this task.",
            )
        thread_id, cp_id = latest
        embedded_task_id = _extract_task_id_from_thread(thread_id)
        if embedded_task_id is not None and embedded_task_id != task_id:
            return CheckpointRecoveryDecision(
                resumable=False,
                reason="Checkpoint thread identity does not match the requested task.",
                thread_id=thread_id,
                checkpoint_id=cp_id,
            )

    try:
        tup = checkpointer.get_tuple(
            {"configurable": {"thread_id": thread_id, "checkpoint_id": cp_id}}
        )
    except CheckpointIntegrityError as exc:
        logger.warning("checkpoint_resume_corrupt", task_id=task_id, error=str(exc))
        return CheckpointRecoveryDecision(
            resumable=False,
            reason=f"Checkpoint integrity validation failed: {exc}",
            thread_id=thread_id,
            checkpoint_id=cp_id,
        )

    if tup is None:
        return CheckpointRecoveryDecision(
            resumable=False,
            reason="Referenced checkpoint record could not be loaded.",
            thread_id=thread_id,
            checkpoint_id=cp_id,
        )
    channel_values = tup.checkpoint.get("channel_values") or {}
    stage = str(channel_values.get("current_stage") or "")
    if channel_values.get("status") == "completed":
        return CheckpointRecoveryDecision(
            resumable=False,
            reason="Checkpoint indicates workflow already reached completion.",
            thread_id=thread_id,
            checkpoint_id=cp_id,
            current_stage=stage,
        )
    if channel_values.get("cancelled"):
        return CheckpointRecoveryDecision(
            resumable=False,
            reason="Checkpoint indicates workflow was cancelled.",
            thread_id=thread_id,
            checkpoint_id=cp_id,
            current_stage=stage,
        )
    return CheckpointRecoveryDecision(
        resumable=True,
        reason="Valid resumable checkpoint verified.",
        thread_id=thread_id,
        checkpoint_id=cp_id,
        current_stage=stage or None,
    )
