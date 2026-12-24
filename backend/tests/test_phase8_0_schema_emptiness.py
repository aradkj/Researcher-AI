"""Phase 8.0 — Non-default PostgreSQL schema emptiness detection tests."""

from __future__ import annotations

import pytest

from tests.test_phase7_0_2_postgres_integration import (
    _is_user_schema,
    find_non_empty_user_objects,
)


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        ("public", True),
        ("app_custom", True),
        ("research", True),
        ("pg_catalog", False),
        ("information_schema", False),
        ("pg_toast", False),
        ("pg_temp_1", False),
        ("pg_toast_temp_3", False),
    ],
)
def test_p80_is_user_schema_filters_system_schemas(schema: str, expected: bool) -> None:
    assert _is_user_schema(schema) is expected


def test_p80_find_non_empty_user_objects_detects_non_default_schema_tables_and_views(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _FakeInspector:
        def get_schema_names(self) -> list[str]:
            return ["pg_catalog", "information_schema", "public", "custom_schema", "pg_temp_1"]

        def get_table_names(self, schema: str | None = None) -> list[str]:
            if schema == "pg_catalog":
                return ["pg_class"]
            if schema == "custom_schema":
                return ["stray_table"]
            return []

        def get_view_names(self, schema: str | None = None) -> list[str]:
            if schema == "custom_schema":
                return ["stray_view"]
            return []

    import tests.test_phase7_0_2_postgres_integration as pg_mod

    monkeypatch.setattr(pg_mod, "sa_inspect", lambda _eng: _FakeInspector())
    found = find_non_empty_user_objects(object())
    assert found == {"custom_schema": {"tables": ["stray_table"], "views": ["stray_view"]}}


def test_p80_find_non_empty_user_objects_returns_empty_for_clean_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _CleanInspector:
        def get_schema_names(self) -> list[str]:
            return ["pg_catalog", "information_schema", "public"]

        def get_table_names(self, schema: str | None = None) -> list[str]:
            return ["pg_tables"] if schema == "pg_catalog" else []

        def get_view_names(self, schema: str | None = None) -> list[str]:
            return []

    import tests.test_phase7_0_2_postgres_integration as pg_mod

    monkeypatch.setattr(pg_mod, "sa_inspect", lambda _eng: _CleanInspector())
    assert find_non_empty_user_objects(object()) == {}
