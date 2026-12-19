"""Wave 4.4 adversarial tests: deterministic query provenance, guaranteed Persian
original-query preservation, and fail-closed checkpoint dictionary-key redaction.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from app.agents.checkpointer import (
    _REDACTED_KEY_MARKER,
    SQLAlchemyCheckpointSaver,
    _sanitize_value,
)
from app.agents.multilingual import classify_query_origin
from app.agents.nodes import (
    ResearchGraphDeps,
    make_intake_node,
    make_planning_node,
    make_search_node,
)
from app.db.base import Base
from app.db.models import LangGraphCheckpoint, LangGraphCheckpointWrite
from app.integrations.ollama.client import OllamaGenerationResult
from app.integrations.search.providers import SearchResultItem
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

FA_QUESTION = "مکانیسم WAL در PostgreSQL 16 چگونه دوام داده را تضمین می‌کند؟"


@pytest.fixture
def isolated_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    @contextmanager
    def _ctx() -> Iterator[Session]:
        session = factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    yield engine, factory, _ctx
    Base.metadata.drop_all(engine)
    engine.dispose()


class _SeqLLM:
    def __init__(self, responses: list[dict[str, Any] | Exception]) -> None:
        self.responses = responses
        self._idx = 0

    async def chat(self, model: str, messages: list[dict[str, str]], **_kw: Any) -> OllamaGenerationResult:
        item = self.responses[min(self._idx, len(self.responses) - 1)]
        self._idx += 1
        if isinstance(item, Exception):
            raise item
        return OllamaGenerationResult(model=model, content=json.dumps(item, ensure_ascii=False), latency_ms=1)


class _RecordingSearch:
    name = "mock"
    requires_api_key = False

    def __init__(self) -> None:
        self.queries_seen: list[str] = []

    def is_configured(self) -> bool:
        return True

    async def search(self, query: str, *, max_results: int = 6) -> list[SearchResultItem]:
        self.queries_seen.append(query)
        return [
            SearchResultItem(
                title=f"Result for {query[:20]}",
                url=f"https://example.org/{len(self.queries_seen)}",
                snippet="Sample snippet.",
                provider=self.name,
            )
        ][:max_results]


# ---------------------------------------------------------------------------
# Workstreams A, B, C — Adversarial Query Provenance Cases 1–10
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_case1_llm_lies_english_query_is_original() -> None:
    llm = _SeqLLM(
        [
            {
                "methodology": "Check docs.",
                "planned_queries": ["PostgreSQL 16 WAL durability"],
                "query_metadata": [
                    {
                        "query": "PostgreSQL 16 WAL durability",
                        "language": "en",
                        "origin": "original",  # LIE!
                        "subquestion": "WAL durability",
                    }
                ],
                "quality_criteria": [],
            }
        ]
    )
    deps = ResearchGraphDeps(ollama=llm, search_provider=_RecordingSearch())  # type: ignore[arg-type]
    intake = await make_intake_node(deps)({"raw_question": FA_QUESTION})
    plan = await make_planning_node(deps)(
        {
            **intake,
            "objective": "Obj",
            "subquestions": [FA_QUESTION],
            "model_name": "qwen2.5:7b-instruct",
            "research_depth": "quick",
            "max_searches": 2,
        }
    )
    assert plan["pending_queries"] == [FA_QUESTION, "PostgreSQL 16 WAL durability"]
    meta = plan["pending_query_metadata"]
    assert meta[0]["origin"] == "original"
    assert meta[0]["language"] == "fa"
    assert meta[1]["origin"] == "english_equivalent"
    assert meta[1]["language"] == "en"


@pytest.mark.asyncio
async def test_case2_llm_persian_paraphrase_cannot_displace_exact_original() -> None:
    paraphrase = "دوام داده و بازیابی WAL در PostgreSQL 16"
    llm = _SeqLLM(
        [
            {
                "methodology": "Check docs.",
                "planned_queries": [paraphrase],
                "query_metadata": [
                    {"query": paraphrase, "language": "fa", "origin": "original", "subquestion": "SQ"}
                ],
                "quality_criteria": [],
            }
        ]
    )
    deps = ResearchGraphDeps(ollama=llm, search_provider=_RecordingSearch())  # type: ignore[arg-type]
    intake = await make_intake_node(deps)({"raw_question": FA_QUESTION})
    plan = await make_planning_node(deps)(
        {
            **intake,
            "objective": "Obj",
            "subquestions": [FA_QUESTION],
            "model_name": "qwen2.5:7b-instruct",
            "research_depth": "quick",
            "max_searches": 2,
        }
    )
    assert plan["pending_queries"] == [FA_QUESTION, paraphrase]
    assert plan["pending_query_metadata"][0]["origin"] == "original"
    assert plan["pending_query_metadata"][1]["origin"] == "original_variant"


@pytest.mark.asyncio
async def test_case3_llm_lies_exact_original_is_english_equivalent() -> None:
    llm = _SeqLLM(
        [
            {
                "methodology": "Check docs.",
                "planned_queries": [FA_QUESTION],
                "query_metadata": [
                    {
                        "query": FA_QUESTION,
                        "language": "en",
                        "origin": "english_equivalent",  # LIE!
                        "subquestion": "SQ",
                    }
                ],
                "quality_criteria": [],
            }
        ]
    )
    deps = ResearchGraphDeps(ollama=llm, search_provider=_RecordingSearch())  # type: ignore[arg-type]
    intake = await make_intake_node(deps)({"raw_question": FA_QUESTION})
    plan = await make_planning_node(deps)(
        {
            **intake,
            "objective": "Obj",
            "subquestions": [FA_QUESTION],
            "model_name": "qwen2.5:7b-instruct",
            "research_depth": "quick",
            "max_searches": 2,
        }
    )
    assert plan["pending_queries"] == [FA_QUESTION]
    assert plan["pending_query_metadata"][0]["origin"] == "original"
    assert plan["pending_query_metadata"][0]["language"] == "fa"


@pytest.mark.asyncio
async def test_case4_budget_one_retains_only_original_persian_query() -> None:
    llm = _SeqLLM(
        [
            {
                "methodology": "Check docs.",
                "planned_queries": ["PostgreSQL 16 WAL durability", "دوام داده WAL در پستگرس"],
                "query_metadata": [],
                "quality_criteria": [],
            }
        ]
    )
    deps = ResearchGraphDeps(ollama=llm, search_provider=_RecordingSearch())  # type: ignore[arg-type]
    intake = await make_intake_node(deps)({"raw_question": FA_QUESTION})
    plan = await make_planning_node(deps)(
        {
            **intake,
            "objective": "Obj",
            "subquestions": [FA_QUESTION],
            "model_name": "qwen2.5:7b-instruct",
            "research_depth": "quick",
            "max_searches": 1,
        }
    )
    assert plan["pending_queries"] == [FA_QUESTION]
    assert len(plan["pending_query_metadata"]) == 1
    assert plan["pending_query_metadata"][0]["origin"] == "original"


@pytest.mark.asyncio
async def test_case5_duplicate_conflicting_and_orphan_metadata_ignored() -> None:
    en_q = "PostgreSQL 16 WAL crash recovery"
    llm = _SeqLLM(
        [
            {
                "methodology": "Check docs.",
                "planned_queries": [en_q, en_q],
                "query_metadata": [
                    {"query": en_q, "language": "fa", "origin": "original", "subquestion": "First subq"},
                    {"query": en_q, "language": "en", "origin": "follow_up", "subquestion": "Second subq"},
                    {"query": "orphan query never planned", "language": "en", "origin": "original", "subquestion": "Bad"},
                ],
                "quality_criteria": [],
            }
        ]
    )
    deps = ResearchGraphDeps(ollama=llm, search_provider=_RecordingSearch())  # type: ignore[arg-type]
    intake = await make_intake_node(deps)({"raw_question": FA_QUESTION})
    plan = await make_planning_node(deps)(
        {
            **intake,
            "objective": "Obj",
            "subquestions": [FA_QUESTION],
            "model_name": "qwen2.5:7b-instruct",
            "research_depth": "standard",
            "max_searches": 4,
        }
    )
    assert plan["pending_queries"] == [FA_QUESTION, en_q]
    assert all(m["query"] != "orphan query never planned" for m in plan["pending_query_metadata"])
    assert plan["pending_query_metadata"][1]["origin"] == "english_equivalent"
    assert plan["pending_query_metadata"][1]["language"] == "en"
    assert plan["pending_query_metadata"][1]["subquestion"] == "First subq"


@pytest.mark.asyncio
async def test_case6_english_input_excludes_persian_query() -> None:
    en_raw = "How does PostgreSQL 16 WAL ensure durability?"
    llm = _SeqLLM(
        [
            {
                "methodology": "English docs.",
                "planned_queries": ["دوام داده PostgreSQL", "PostgreSQL 16 WAL durability", en_raw],
                "query_metadata": [
                    {"query": "PostgreSQL 16 WAL durability", "language": "en", "origin": "original", "subquestion": "SQ"}
                ],
                "quality_criteria": [],
            }
        ]
    )
    deps = ResearchGraphDeps(ollama=llm, search_provider=_RecordingSearch())  # type: ignore[arg-type]
    intake = await make_intake_node(deps)({"raw_question": en_raw})
    plan = await make_planning_node(deps)(
        {
            **intake,
            "objective": "Obj",
            "subquestions": [en_raw],
            "model_name": "qwen2.5:7b-instruct",
            "research_depth": "quick",
            "max_searches": 2,
        }
    )
    assert all("دوام" not in q for q in plan["pending_queries"])
    origins = {m["query"]: m["origin"] for m in plan["pending_query_metadata"]}
    assert origins["PostgreSQL 16 WAL durability"] == "original_variant"
    assert origins[en_raw] == "original"


@pytest.mark.asyncio
async def test_case7_and_case8_llm_exception_and_unknown_language() -> None:
    failing_deps = ResearchGraphDeps(ollama=_SeqLLM([RuntimeError("timeout")]), search_provider=_RecordingSearch())  # type: ignore[arg-type]
    intake = await make_intake_node(failing_deps)({"raw_question": FA_QUESTION})
    plan = await make_planning_node(failing_deps)(
        {
            **intake,
            "objective": "Obj",
            "subquestions": [FA_QUESTION],
            "model_name": "qwen2.5:7b-instruct",
            "research_depth": "quick",
            "max_searches": 2,
        }
    )
    assert plan["pending_queries"] == [FA_QUESTION]
    assert plan["pending_query_metadata"][0]["origin"] == "original"
    assert plan["pending_query_metadata"][0]["language"] == "fa"

    # Case 8: unknown language (Arabic-script text not flagged as Persian)
    ar_q = "ما هي أفضل طريقة لتحسين أداء قاعدة البيانات؟"
    ok_deps = ResearchGraphDeps(
        ollama=_SeqLLM([{"methodology": "M", "planned_queries": ["database tuning"], "quality_criteria": []}]),  # type: ignore[arg-type]
        search_provider=_RecordingSearch(),
    )
    u_intake = await make_intake_node(ok_deps)({"raw_question": ar_q})
    assert u_intake["question_language"] == "unknown"
    u_plan = await make_planning_node(ok_deps)(
        {
            **u_intake,
            "objective": "Obj",
            "subquestions": [ar_q],
            "model_name": "qwen2.5:7b-instruct",
            "research_depth": "quick",
            "max_searches": 2,
        }
    )
    assert u_plan["pending_queries"][0] == ar_q
    assert u_plan["pending_query_metadata"][0]["origin"] == "original"
    assert u_plan["pending_query_metadata"][0]["language"] == "unknown"


@pytest.mark.asyncio
async def test_case9_and_case10_search_propagation_tamper_resistance_and_resume_idempotency() -> None:
    search = _RecordingSearch()
    deps = ResearchGraphDeps(ollama=_SeqLLM([{}]), search_provider=search)  # type: ignore[arg-type]
    en_equiv = "PostgreSQL 16 WAL durability"
    state: dict[str, Any] = {
        "raw_question": FA_QUESTION,
        "normalized_question": FA_QUESTION,
        "question_language": "fa",
        "max_searches": 4,
        "iteration": 0,
        "pending_queries": [FA_QUESTION, en_equiv],
        # Tampered pending metadata claiming English query is `original` and Persian is `english_equivalent`
        "pending_query_metadata": [
            {"query": FA_QUESTION, "language": "en", "origin": "english_equivalent", "subquestion": "SQ1"},
            {"query": en_equiv, "language": "fa", "origin": "original", "subquestion": "SQ2"},
        ],
    }
    search_node = make_search_node(deps)
    res1 = await search_node(state)
    assert search.queries_seen == [FA_QUESTION, en_equiv]
    meta1 = res1["executed_query_metadata"]
    assert len(meta1) == 2
    assert meta1[0]["query"] == FA_QUESTION and meta1[0]["origin"] == "original" and meta1[0]["language"] == "fa"
    assert meta1[1]["query"] == en_equiv and meta1[1]["origin"] == "english_equivalent" and meta1[1]["language"] == "en"

    # Follow-up iteration MUST classify new queries as `follow_up`, never `original`
    assert (
        classify_query_origin(
            "PostgreSQL WAL fsync",
            raw_question=FA_QUESTION,
            question_language="fa",
            is_follow_up=True,
        )
        == "follow_up"
    )

    # Re-invoking search node with already-executed queries (checkpoint resume) MUST NOT duplicate provenance
    res2 = await search_node({**state, **res1, "pending_queries": [FA_QUESTION, en_equiv]})
    assert len(res2["executed_query_metadata"]) == 2
    assert search.queries_seen == [FA_QUESTION, en_equiv]


# ---------------------------------------------------------------------------
# Workstream D — Checkpoint Dictionary-Key Redaction (Persisted Bytes)
# ---------------------------------------------------------------------------


def test_w44_checkpoint_redacts_credential_pattern_dict_keys_in_persisted_bytes(isolated_db) -> None:
    _eng, _fac, ctx = isolated_db
    saver = SQLAlchemyCheckpointSaver(session_factory=ctx)
    tid = "44444444-4444-4444-4444-444444444444"
    thread_id = f"task-{tid}-exec-dddddddd"

    # Construct synthetic credentials dynamically (no static secrets)
    bearer_k = "Bearer " + "SYNTHETICKEYBEARER123456789"
    api_k = "tvly-" + "SYNTHETICAPIKEY1234567890"
    sk_k = "sk-" + "SYNTHETICOPENKEY1234567890"
    write_k = "ghp_" + "SYNTHETICWRITEKEY1234567890AB"
    bytes_k = ("Bearer " + "BYTESKEYSECRET1234567890").encode("utf-8")

    checkpoint = {
        "v": 1,
        "id": "cp-w44-keys",
        "ts": "2026-12-19T00:00:00+00:00",
        "channel_values": {
            "raw_question": "Normal safe question",
            bearer_k: "val-under-bearer-key",
            "nested": {
                api_k: "val-under-api-key",
                sk_k: {"inner_safe": 1},
                _REDACTED_KEY_MARKER: "preexisting-collision-safe",
                "api_key": "MARKER_KEY_MUST_VANISH",
            },
            "safe_bytes_map": {bytes_k: "bytes-val"},
        },
        "pending_sends": [{api_k: "pending-send-val"}],
        "channel_versions": {"raw_question": "1"},
        "versions_seen": {"intake": {"step": 1}},
    }

    saver.put(
        {"configurable": {"thread_id": thread_id}},
        checkpoint,  # type: ignore[arg-type]
        {"source": "loop", bearer_k: "meta-val", "authorization": "removed"},  # type: ignore[arg-type]
        {},
    )
    saver.put_writes(
        {"configurable": {"thread_id": thread_id, "checkpoint_id": "cp-w44-keys"}},
        [
            ("safe_channel", {write_k: "write-val", "ok": True}),
            (write_k, "val-under-secret-channel-name"),
        ],
        "lg-w44",
    )

    with ctx() as db:
        cp_row = db.execute(select(LangGraphCheckpoint)).scalar_one()
        w_rows = db.execute(select(LangGraphCheckpointWrite)).scalars().all()
        raw_blobs = b"||".join(
            [cp_row.checkpoint_blob, cp_row.metadata_blob, *(w.write_blob for w in w_rows)]
        )
        for forbidden in (
            bearer_k.encode("utf-8"),
            api_k.encode("utf-8"),
            sk_k.encode("utf-8"),
            write_k.encode("utf-8"),
            bytes_k,
            b"MARKER_KEY_MUST_VANISH",
            b"val-under-secret-channel-name",
        ):
            assert forbidden not in raw_blobs, f"Credential leaked in persisted blob: {forbidden[:10]!r}"

        assert _REDACTED_KEY_MARKER.encode("utf-8") in cp_row.checkpoint_blob

    loaded = saver.get_tuple({"configurable": {"thread_id": thread_id}})
    assert loaded is not None
    cv = loaded.checkpoint["channel_values"]
    assert cv["raw_question"] == "Normal safe question"
    assert "api_key" not in cv["nested"]
    assert "authorization" not in (loaded.metadata or {})
    # Collision safety: all 3 non-marker entries in `nested` survive without silently overwriting!
    assert len(cv["nested"]) == 3
    assert "preexisting-collision-safe" in cv["nested"].values()

    # Non-UTF-8 bytes key fails closed to redacted key
    sanitized_bad = _sanitize_value({b"\xff\xfe": "ok"})
    assert _REDACTED_KEY_MARKER in sanitized_bad
