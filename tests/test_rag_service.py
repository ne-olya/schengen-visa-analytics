from unittest.mock import Mock

from ui.rag_service import RagVisaAnalyticsService


def test_official_answer_requires_retriever_evidence_and_known_citations():
    candidate = {
        "id": "fr-fees:1",
        "country": "France",
        "source_type": "official",
        "category": "fees",
        "title": "France-Visas",
        "url": "https://france-visas.gouv.fr/ru/russie",
        "text": "Сервисный сбор 36 евро.",
    }
    retriever = Mock()
    generator = Mock()
    service = RagVisaAnalyticsService(retriever, generator, [])
    question = "Сколько составляет сервисный сбор во Франции?"

    retriever.retrieve.return_value = {"sufficient_evidence": False, "results": [candidate]}
    assert service.ask(question).insufficient_data
    generator.assert_not_called()

    retriever.retrieve.return_value = {
        "sufficient_evidence": True, "results": [candidate], "evidence_ids": [candidate["id"]],
    }
    generator.return_value = {
        "answer": "Сбор 36 евро [bad-id]", "insufficient_data": False, "evidence_ids": ["bad-id"],
    }
    assert service.ask(question).insufficient_data

    generator.return_value = {
        "answer": "Сбор 36 евро [fr-fees:1]", "insufficient_data": False, "evidence_ids": [candidate["id"]],
    }
    answer = service.ask(question)
    assert not answer.insufficient_data
    assert [source.url for source in answer.official_sources] == [candidate["url"]]
    retriever.retrieve.assert_called_with(question, "Франция", source_type="official")


def test_case_answer_uses_the_same_city_filtered_cards_as_the_ui():
    retriever = Mock()
    retriever.search.return_value = [
        {"id": "case:42", "case_id": 42, "country": "France", "source_type": "telegram", "text": "Кейс"},
    ]
    generator = Mock(return_value={
        "answer": "Кейс [case:42]", "insufficient_data": False, "evidence_ids": ["case:42"],
    })
    service = RagVisaAnalyticsService(retriever, generator, [{
        "case_id": 42, "destination_country": "France", "filing_city": "Москва", "outcome": "approved",
    }])
    question = "Есть похожие кейсы по Франции?"
    assert service.ask(question, city="Санкт-Петербург").insufficient_data
    generator.assert_not_called()
    answer = service.ask(question, city="Москва")
    assert [case.case_id for case in answer.case_sources] == [42]
    assert not answer.official_sources
