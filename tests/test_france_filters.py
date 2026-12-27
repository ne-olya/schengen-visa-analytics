from shutil import which

import pytest
from demo import france
from demo.france_filters import case_filter
from retrieval.france_eval import questions, routes, snapshot


def card(**events):
    return {
        "filing_city": "Москва",
        "outcome": "approved" if "approved" in events else None,
        "events": [{"type": k, "date": v} for k, v in events.items()],
    }


def accepts(question, **events):
    return case_filter(question, "Все города", "")(card(**events))


@pytest.mark.parametrize(
    "query,expected",
    [
        ("начали искать запись без подачи", True),
        ("есть запись", False),
        ("поиск записи и подача", False),
        ("поиск записи без одобрения", True),
    ],
)
def test_distinct_stages(query, expected):
    assert accepts(query, search_started=None) == expected


def test_unknown_dates():
    stages = dict(submitted="2024-06-01", approved=None, passport_ready="2024-06-03")
    assert accepts("от подачи до готовности два дня", **stages)
    assert not accepts("от подачи до одобрения два дня", **stages)
    assert not accepts("дата решения 3 июня", **stages)
    assert not accepts("получение паспорта", **stages)
    assert accepts("одобрение без даты", **stages)


def test_periods_and_calendar():
    stages = dict(submitted="2024-01-31", refused="2024-02-29")
    assert accepts("от подачи до отказа ровно месяц", **stages)
    assert not accepts("от подачи до отказа больше месяца", **stages)
    assert accepts("подача 31.01.2024, отказ в феврале", **stages)
    assert not accepts("отказ в 2023 году", **stages)
    assert not accepts("отказ 30 февраля", **stages)
    assert not accepts(
        "от подачи до отказа меньше недели", submitted="2024-02-04", refused="2024-02-01"
    )


def test_outcome_and_absence():
    assert not case_filter("подали", "Москва", "refused")(card(submitted=None, approved=None))
    assert not accepts("подача без результата", submitted=None, approved=None)
    assert accepts("подали без записи", submitted=None)
    assert not accepts("подали без записи", submitted=None, booked=None)


@pytest.mark.skipif(not which("node"), reason="demo router needs Node")
def test_router():
    queries = [
        "Подберите похожие случаи из Питера",
        "Пример московской подачи",
        "История из СПб",
        "Сервис VFS включает визовый сбор?",
        "Медиана по Москве",
        "Есть кейсы с дозапросом?",
    ]
    result = routes([{"question": q} for q in queries])
    assert [r["city"] for r in result[:3]] == ["Санкт-Петербург", "Москва", "Санкт-Петербург"]
    assert result[3]["evidence"] == "__retrieve__"
    assert "directAnswer" in result[4]
    assert "missing" in result[5]


def test_top_five_context():
    rows = [
        (10, 4, 0, "https://example.org", text)
        for text in [
            "Прочее",
            "Про фотографии",
            "Полис страхования",
            "Про фотографии",
            "Анкета",
            "Сервисный сбор",
        ]
    ]
    result = france.search("Какие нужны фото и страховка?", ranked=rows)
    assert [r["text"] for r in result] == ["Про фотографии", "Полис страхования"]
    assert not france.search("Как оплатить сервисный сбор?", ranked=rows)
    assert not france.search("Какой фон фото?", ranked=rows)


@pytest.mark.parametrize("split", ["france_holdout", "france_control"])
def test_holdout_ids(split):
    _, data, docs = snapshot()
    ids = {c["case_id"] for c in data["cards"]}
    items = questions(split)
    assert len({q["id"] for q in items}) == len(items) == 14
    assert not {q["question"] for q in items} & {q["question"] for q in questions("france")}
    for q in items:
        assert q["answer"] == bool(q["expected"])
        if q["source_type"] == "official":
            assert [docs[i - 1][0] for i in q["expected"]] == q["sources"]
        else:
            assert set(q["expected"]) <= ids


def test_wrong_route_does_not_match_same_number(monkeypatch):
    from retrieval.france_eval import evaluate

    monkeypatch.setattr(france, "rank", lambda *args: [(2, 1, 0, "url", "body")])
    query = {"id": "sample", "question": "test", "source_type": "telegram", "expected": [1]}
    result = evaluate(query, {"evidence": "__retrieve__"}, [], {"body": 1})
    assert result["sent"] == [1] and result["wrong_route"]
    assert result["recall"] == 0 and not result["refused"]
