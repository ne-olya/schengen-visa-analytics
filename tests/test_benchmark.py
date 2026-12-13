import os
from datetime import date, datetime, timezone
from unittest.mock import Mock

import pytest
import requests

from retrieval import prepare
from retrieval.benchmark import measure, questions
from retrieval.search import Retriever, project


def test_splits():
    dev, test = questions("dev"), questions("test")
    for key in ["topic", "question", "id"]:
        assert not {x[key] for x in dev} & {x[key] for x in test}
    for split in (dev, test):
        assert {x["country"] for x in split} == {"Франция", "Италия", "Испания"}
        assert all(
            bool(q["expected"]) == (q["expected_behavior"] == "answer") for q in split
        )


def test_metrics():
    engine = Mock()
    engine.search.side_effect = [
        [{"case_id": 3}, {"case_id": 1}],
        [],
        [],
        [{"case_id": 2}],
    ]
    qs = [
        dict(question="?", country="Spain", expected=ids)
        for ids in [[1, 2], [5], [], []]
    ]
    result = measure(engine, qs, "telegram")
    assert result["recall@1"] == 0 and result["recall@3"] == result["recall@5"] == 0.25
    assert result["mrr@5"] == 0.25 and result["precision@5"] == 0.1
    assert result["correct_abstention"] == result["false_abstention"] == 0.5


def test_403(tmp_path, monkeypatch):
    response = Mock()
    response.raise_for_status.side_effect = requests.HTTPError("403 Forbidden")
    monkeypatch.setattr(requests, "get", Mock(return_value=response))
    doc, check = prepare.collect(
        dict(id="fr", url="https://example.org"), tmp_path, prepare.parse
    )
    assert doc is None and check["status"] == "unavailable" and "403" in check["error"]


@pytest.mark.parametrize(
    "outcome,label",
    [("approved", "одобрение"), ("withdrawn", "отзыв"), ("refused", "отказ")],
)
def test_pg_fields(outcome, label):
    card = dict(
        case_id=2**40,
        destination_country="Италия",
        outcome=outcome,
        updated_at=None,
        last_reported_at=datetime(2026, 1, 7, tzinfo=timezone.utc),
        events=[
            None,
            dict(type="submitted", date=date(2025, 12, 1), quote="hidden"),
            dict(type=outcome, date=None),
        ],
    )
    row = project(card)
    assert row["published_at"] == "2026-01-07" and row["updated_at"] is None
    assert label in row["text"] and "hidden" not in str(row)
    assert project(dict(card, events=None, outcome=None)) is None
    assert project(dict(card, destination_country=None)) is None
    assert project({}) is None


@pytest.mark.skipif(
    not os.getenv("RETRIEVAL_TEST_DSN"), reason="requires a PostgreSQL case_cards view"
)
def test_live_case_cards(tmp_path):
    import psycopg

    from retrieval.cases import load_cards

    with psycopg.connect(os.environ["RETRIEVAL_TEST_DSN"]) as conn:
        conn.read_only = True
        columns = dict(
            conn.execute(
                "SELECT column_name,data_type FROM information_schema.columns WHERE table_name='case_cards'"
            ).fetchall()
        )
        assert columns["case_id"] == "bigint" and columns["events"] == "jsonb"
        assert columns["last_reported_at"] == "timestamp with time zone"
        cards = load_cards(conn)
        assert cards, "No shareable case cards to test"
        assert all(
            set(event) == {"type", "date"} for card in cards for event in card["events"]
        )
        (tmp_path / "chunks.jsonl").write_text("", encoding="utf8")
        engine = Retriever.from_postgres(conn, directory=tmp_path, semantic=False)
        row = next(x for x in engine.rows if x["published_at"])
        day = row["published_at"]
        hits = engine.search(
            row["text"],
            country=row["country"],
            date_from=day,
            date_to=day,
            source_type="telegram",
        )
        assert hits and all(
            x["published_at"] == day and x["country"] == row["country"] for x in hits
        )
        assert not engine.search(row["text"], source_type="official")
