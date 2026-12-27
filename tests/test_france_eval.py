from collections import Counter
from difflib import SequenceMatcher

import pytest
from retrieval.france_eval import metrics, questions, snapshot, summary


def test_french_gold():
    _, data, docs = snapshot()
    cards = {c["case_id"] for c in data["cards"] if c["destination_country"] == "France"}
    assert len(cards) == 55
    assert len(docs) == len(set(body for _, body in docs)) == 13
    items = questions("france")
    assert len({q["id"] for q in items}) == len(items) == 60
    assert Counter((q["source_type"], q["answer"]) for q in items) == {
        (k, flag): n for k in ("official", "telegram") for flag, n in [(True, 25), (False, 5)]
    }
    old = [q for split in ("dev", "test", "final") for q in questions(split)]
    for q in items:
        assert q["country"] == "Франция" and q["criterion"] and q["category"]
        assert q["question"] and q["split"] == "france"
        gold = q["expected"]
        assert q["answer"] == bool(gold) and len(set(gold)) == len(gold)
        if q["source_type"] == "official":
            assert all(1 <= i <= len(docs) for i in gold)
            assert set(q["sources"].values()) == {docs[i - 1][0] for i in gold}
        else:
            assert not q["sources"] and set(gold) <= cards
        for other in old:
            assert q["id"] != other["id"]
            assert (
                SequenceMatcher(None, q["question"].lower(), other["question"].lower()).ratio()
                < 0.85
            )
        old.append(q)


def test_partial_recall_and_cutoff():
    m = metrics([2, 6], [1, 2, 3, 4, 5, 6])
    assert m == dict(hits=1, first=2, recall=0.5, rr5=0.5, rr=0.5, hit=1, precision=0.2)
    late = metrics([6], [1, 2, 3, 4, 5, 6])
    assert late["rr"] == 1 / 6 and late["rr5"] == late["recall"] == 0
    assert metrics([1], [])["first"] is None
    with pytest.raises(ValueError):
        metrics([1], [1, 1])


def test_abstention_separate():
    assert metrics([], [1]) == {}
    stats = summary(
        [
            dict(answer=True, expected=[1], sent=[1], ms=2, **metrics([1], [1])),
            dict(answer=False, refused=True),
            dict(answer=False, refused=False),
        ]
    )
    assert stats["abstention"] == 0.5 and stats["recall"] == 1
