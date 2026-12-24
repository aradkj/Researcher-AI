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
        if "pg_class" in sql and "pg_type" not in sql:
            return _FakeResult(self._responses.get("relations", []))
        if "pg_proc" in sql:
            return _FakeResult(self._responses.get("procs", []))
        if "pg_type" in sql:
            return _FakeResult(self._responses.get("types", []))
        if "pg_operator" in sql:
            return _FakeResult(self._responses.get("operators", []))
        if "pg_collation" in sql:
            return _FakeResult(self._responses.get("collations", []))
        if "pg_opclass" in sql:
            return _FakeResult(self._responses.get("opclasses", []))
        if "pg_opfamily" in sql:
            return _FakeResult(self._responses.get("opfamilies", []))
        if "pg_ts_config" in sql:
            return _FakeResult(self._responses.get("ts_configs", []))
        if "pg_ts_dict" in sql:
            return _FakeResult(self._responses.get("ts_dicts", []))
        if "pg_conversion" in sql:
            return _FakeResult(self._responses.get("conversions", []))
        if "pg_foreign_data_wrapper" in sql:
            return _FakeResult(self._responses.get("fdws", []))
        if "pg_foreign_server" in sql:
            return _FakeResult(self._responses.get("fservers", []))
        if "pg_event_trigger" in sql:
            return _FakeResult(self._responses.get("event_triggers", []))
        if "pg_publication" in sql:
            return _FakeResult(self._responses.get("publications", []))
        if "pg_extension" in sql:
            return _FakeResult(self._responses.get("extensions", []))
        if "pg_namespace" in sql:
            return _FakeResult(self._responses.get("schemas", []))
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
        ("operators", [("public", "====")], "public", "operators", "===="),
        ("collations", [("public", "fa_custom")], "public", "collations", "fa_custom"),
        ("opclasses", [("public", "my_opc")], "public", "opclasses", "my_opc"),
        ("opfamilies", [("public", "my_opf")], "public", "opfamilies", "my_opf"),
        ("ts_configs", [("public", "my_tsc")], "public", "ts_configs", "my_tsc"),
        ("ts_dicts", [("public", "my_tsd")], "public", "ts_dicts", "my_tsd"),
        ("conversions", [("public", "my_conv")], "public", "conversions", "my_conv"),
        ("fdws", [("my_fdw",)], "_global", "foreign_data_wrappers", "my_fdw"),
        ("fservers", [("my_srv",)], "_global", "foreign_servers", "my_srv"),
        ("event_triggers", [("my_evt",)], "_global", "event_triggers", "my_evt"),
        ("publications", [("my_pub",)], "_global", "publications", "my_pub"),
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
