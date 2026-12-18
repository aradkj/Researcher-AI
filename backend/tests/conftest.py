"""Shared pytest fixtures using an isolated SQLite database for deterministic tests."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from app.core.config import reset_settings_cache
from app.db.base import Base
from app.db.repositories.repositories import AgentRepository
from app.db.session import db_session, dispose_engine, init_engine
from app.main import create_app
from fastapi.testclient import TestClient


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    db_file = tmp_path / "test_researcher.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    reports_dir = tmp_path / "reports"
    logs_dir = tmp_path / "logs"

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("REPORTS_DIR", str(reports_dir))
    monkeypatch.setenv("LOGS_DIR", str(logs_dir))
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    monkeypatch.setenv("OLLAMA_DEFAULT_MODEL", "qwen2.5:7b-instruct")
    monkeypatch.setenv("SEARCH_PROVIDER", "duckduckgo")
    monkeypatch.setenv("TAVILY_API_KEY", "")
    monkeypatch.setenv("BRAVE_API_KEY", "")
    reset_settings_cache()

    dispose_engine()
    engine = init_engine(db_url)
    Base.metadata.create_all(bind=engine)
    with db_session() as db:
        AgentRepository(db).ensure_default_researcher("qwen2.5:7b-instruct")

    yield tmp_path

    dispose_engine()
    reset_settings_cache()


@pytest.fixture()
def client(isolated_env: Path) -> Generator[TestClient, None, None]:
    app = create_app()
    with TestClient(app) as tc:
        yield tc
