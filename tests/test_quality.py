import json
from unittest.mock import Mock

import numpy as np
import pytest
from retrieval.encoders import E5Encoder
from retrieval.evidence import concepts, normalize, reciprocal, supported
from retrieval.search import Retriever


def test_prefix_and_pool():
    model = E5Encoder.__new__(E5Encoder)
    model.tokenizer = Mock()
    model.tokenizer.encode_batch.return_value = [
        Mock(ids=[0, 1], attention_mask=[1, 0])
    ]
    model.session = Mock()
    model.session.run.return_value = [np.array([[[0.0, 2.0], [10.0, 10.0]]])]
    for query, prefix in [(True, "query: "), (False, "passage: ")]:
        actual = next(model.embed(["виза"], query=query))
        model.tokenizer.encode_batch.assert_called_with([prefix + "виза"])
        np.testing.assert_allclose(actual, [0.0, 1.0])


def test_rrf():
    scores = reciprocal(np.array([0.8, 0.7, 0.5]), np.array([0.0, 5.0, 1.0]))
    assert np.argmax(scores) == 1 and scores[0] == pytest.approx(1 / 61)


@pytest.mark.parametrize(
    "query,text",
    [
        ("Сколько стоит доставка?", "Визовый сбор 80 евро."),
        ("Сколько дней ждать?", "Сроки рассмотрения отличаются."),
        ("Сколько стоит сервисный сбор?", "Информация о сервисном сборе."),
        ("Когда откроются слоты?", "Приём по записи."),
    ],
)
def test_unanswered(query, text):
    q, t = normalize(query), normalize(text)
    assert not supported(q, concepts(q), t, concepts(t))


def test_contract_and_features(tmp_path):
    rule = dict(
        id="doc",
        sha256="test",
        country="France",
        source_type="official",
        text="Медицинская страховка покрывает расходы",
        published_at=None,
        updated_at=None,
    )
    (tmp_path / "chunks.jsonl").write_text(json.dumps(rule), encoding="utf8")
    card = dict(
        case_id=42,
        destination_country="Франция",
        filing_city="Москва",
        mentions=["delivery", "private"],
        outcome="approved",
    )
    engine = Retriever(tmp_path, semantic=False, cards=[card], use_features=True)
    results = engine.retrieve("страховка", "France", source_type="official")
    assert results["sufficient_evidence"] and results["evidence_ids"] == ["doc"]
    assert not engine.retrieve("курьер в Самаре", source_type="telegram")["results"]
    candidates = engine.retrieve("курьер в Москве", source_type="telegram")
    assert (
        not candidates["sufficient_evidence"]
        and candidates["results"][0]["case_id"] == 42
    )
    assert not any(
        token in str(candidates) for token in ("Москва", "private", "delivery")
    )
    assert not engine.search("Сколько случаев в Москве?", source_type="telegram")
    assert not engine.retrieve("Сколько стоит доставка?")["sufficient_evidence"]
