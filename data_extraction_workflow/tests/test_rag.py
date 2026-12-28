from decimal import Decimal
from unittest import TestCase
from unittest.mock import Mock

from data_extraction_workflow.pipeline.openrouter import Reply
from data_extraction_workflow.pipeline.rag import answer


class AnswerTests(TestCase):
    def test_empty_retrieval_costs_nothing(self):
        client = Mock()
        result = answer("Есть похожие случаи?", [], client=client)
        self.assertEqual(result["status"], "insufficient_evidence")
        client.call.assert_not_called()

    def test_refs_from_retrieval_are_resolved_in_code(self):
        card = {"case_id": 2, "events": [{
            "message_id": 3, "url": "https://t.me/somechat/3", "type": "approved",
            "date": None, "reported_at": "2026-12-12", "quote": "Одобрили",
        }]}
        client = Mock()
        client.call.return_value = Reply([
            {"text": "Есть сообщение об одобрении", "sources": [{"case_id": 2, "message_id": 3}]},
            {"text": "Неподтверждённый тезис", "sources": [{"case_id": 5, "message_id": 3}]},
            {"text": "Без источника", "sources": []},
        ], Decimal("0.00005"), 10, 20, None, None, 150)
        result = answer("Есть одобрения?", [card], client=client)
        self.assertEqual(result["status"], "answered")
        self.assertEqual(len(result["claims"]), 1)
        self.assertEqual(result["claims"][0]["sources"][0]["url"], "https://t.me/somechat/3")
