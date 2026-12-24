"""Phase 8.1 — PostgreSQL full system-catalog emptiness certification tests."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from tests.test_phase7_0_2_postgres_integration import find_non_empty_user_objects


class _FakeResult:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def all(self) -> list[tuple[Any, ...]]:
        return self._rows


class _FakePGConn:
    def __init__(self, responses: dict[str, list[tuple[Any, ...]]]) -> None:
        self._responses = responses

    def __enter__(self) -> _FakePGConn:
        return self

    def __exit__(self, *_: Any) -> None:
        return None

    def execute(self, stmt: Any) -> _FakeResult:
        sql = str(stmt)
        if "pg_namespace" in sql and "pg_class" not in sql and "pg_proc" not in sql and "pg_type" not in sql:
            return _FakeResult(self._responses.get("schemas", []))
        if "pg_extension" in sql:
            return _FakeResult(self._responses.get("extensions", []))
        if "pg_class" in sql and "pg_type" not in sql:
            return _FakeResult(self._responses.get("relations", []))
        if "pg_proc" in sql:
            return _FakeResult(self._responses.get("procs", []))
        if "pg_type" in sql:
            return _FakeResult(self._responses.get("types", []))
        return _FakeResult([])


class _FakePGEngine:
    dialect = SimpleNamespace(name="postgresql")

    def __init__(self, responses: dict[str, list[tuple[Any, ...]]], *, fail: bool = False) -> None:
        self._responses = responses
        self._fail = fail

    def connect(self) -> _FakePGConn:
        if self._fail:
            raise RuntimeError("catalog query failed")
        return _FakePGConn(self._responses)


def test_p81_pg_catalog_clean_database_returns_empty() -> None:
    assert find_non_empty_user_objects(_FakePGEngine({})) == {}


@pytest.mark.parametrize(
    ("key", "rows", "expected_schema", "expected_bucket", "expected_name"),
    [
        ("relations", [("public", "r", "stray_tbl")], "public", "tables", "stray_tbl"),
        ("relations", [("public", "p", "part_tbl")], "public", "partitioned_tables", "part_tbl"),
        ("relations", [("public", "v", "stray_view")], "public", "views", "stray_view"),
        ("relations", [("public", "m", "stray_mv")], "public", "materialized_views", "stray_mv"),
        ("relations", [("public", "f", "stray_ft")], "public", "foreign_tables", "stray_ft"),
        ("relations", [("public", "S", "stray_seq")], "public", "sequences", "stray_seq"),
        ("procs", [("custom", "my_fn")], "custom", "functions", "my_fn"),
        ("types", [("public", "status_enum", "e")], "public", "types", "status_enum"),
        ("types", [("custom", "pos_int", "d")], "custom", "types", "pos_int"),
        ("schemas", [("custom_ns",)], "_schemas", "user_schemas", "custom_ns"),
        ("extensions", [("uuid-ossp",)], "_extensions", "extensions", "uuid-ossp"),
    ],
)
def test_p81_pg_catalog_detects_each_user_object_category(
    key: str,
    rows: list[tuple[Any, ...]],
    expected_schema: str,
    expected_bucket: str,
    expected_name: str,
) -> None:
    found = find_non_empty_user_objects(_FakePGEngine({key: rows}))
    assert expected_name in found[expected_schema][expected_bucket]


def test_p81_pg_catalog_inspection_failure_fails_closed() -> None:
    with pytest.raises(RuntimeError, match="Fail-closed"):
        find_non_empty_user_objects(_FakePGEngine({}, fail=True))
