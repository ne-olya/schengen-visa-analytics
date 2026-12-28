from datetime import UTC, datetime
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from data_extraction_workflow.db.cases import validate
from data_extraction_workflow.pipeline.contracts import PROMPT_V2, PROMPT_VERSION
from data_extraction_workflow.pipeline.openrouter import make_payload, reserve
from data_extraction_workflow.pipeline.report import routing_metrics
from data_extraction_workflow.pipeline.run import Corpus
from data_extraction_workflow.telegram.desktop_export import Message


class ExtractionContractTests(TestCase):
    def setUp(self):
        self.message = Message(
            55, "author", "user", datetime(2026, 12, 12, tzinfo=UTC),
            None, "Визу вчера одобрили.", "text", 54,
        )
        self.window = {
            "window_id": "w0", "focus_message_id": 55, "candidates": [{"case_id": 7, "outcome": None}],
            "messages": [{
                "message_id": 55, "published_at": "2026-12-12T05:00:00+05:00",
                "text": self.message.text,
            }],
        }
        self.event = {
            "event_type": "approved", "occurred_on": "2026-12-11",
            "source_message_id": 55, "quote": "вчера одобрили",
        }

    def test_confirmed_event_uses_target_and_existing_candidate(self):
        result = validate(self.window, {
            "action": "update_case", "case_id": 7, "events": [self.event],
        }, self.message, version=PROMPT_VERSION)
        self.assertEqual(result["action"], "update_case")
        self.assertEqual(result["events"], [self.event])

    def test_wrong_window_cannot_supply_a_fact(self):
        result = validate(self.window, {
            "action": "update_case", "case_id": 7, "events": [{**self.event, "source_message_id": 54}],
        }, self.message, version=PROMPT_VERSION)
        self.assertEqual(result["action"], "needs_context")
        self.assertEqual(result["reason"], "unsupported_evidence")

    def test_case_id_must_be_in_candidates(self):
        result = validate(self.window, {
            "action": "update_case", "case_id": 999, "events": [self.event],
        }, self.message, version=PROMPT_VERSION)
        self.assertEqual(result["reason"], "invalid_case_link")

    def test_future_date_is_not_used_for_completed_event(self):
        result = validate(self.window, {
            "action": "update_case", "case_id": 7,
            "events": [{**self.event, "occurred_on": "2026-12-20"}],
        }, self.message, version=PROMPT_VERSION)
        self.assertIsNone(result["events"][0]["occurred_on"])

    def test_pack_has_one_named_jev_question_per_window(self):
        import json
        windows = [{"window_id": f"w{i}"} for i in range(5)]
        body = make_payload("jev", windows)
        self.assertEqual(set(json.loads(body)["questions"]), {w["window_id"] for w in windows})
        self.assertGreater(reserve("jev", body), 0)

    def test_jev_metrics_preserve_ambiguous_windows_and_count_low_confidence_skips(self):
        labels = [
            {"chat_id": 1, "id": 1, "route": "event"},
            {"chat_id": 1, "id": 2, "route": "needs_context"},
            {"chat_id": 1, "id": 3, "route": "skip"},
            {"chat_id": 1, "id": 4, "route": "skip"},
        ]
        jev = {
            (1, 1): {"choice": "skip", "confidence": 0.79},
            (1, 2): {"choice": "unclear", "confidence": 0.95},
            (1, 3): {"choice": "skip", "confidence": 0.80},
            (1, 4): {"choice": "send", "confidence": 0.90},
        }
        result = routing_metrics(labels, jev)
        self.assertEqual(result["decision_by_gold"]["event"], {"keep": 1, "discard": 0})
        self.assertEqual(result["keep_recall"], 1)
        self.assertEqual(result["keep_precision"], 0.6667)
        self.assertEqual(result["discard_recall"], 0.5)
        self.assertEqual(result["accuracy"], 0.75)

    def test_v2_resolves_evidence_and_preserves_independent_valid_events(self):
        result = validate(self.window, {
            "action": "update_case", "case_id": 7,
            "events": [
                {"event_type": "approved", "occurred_on": "2026-12-11", "span": 1},
                {"event_type": "passport_received", "occurred_on": None, "span": 99},
            ],
        }, self.message, version=PROMPT_V2)
        self.assertEqual(result["action"], "update_case")
        self.assertEqual(result["events"], [
            {**self.event, "quote": self.message.text},
        ])

    def test_accepts_an_unambiguous_singleton_with_a_misnamed_window(self):
        corpus = Corpus.__new__(Corpus)
        corpus.by_chat = {1: {55: self.message}}
        corpus.cases = {}
        reply = SimpleNamespace(results=[{"window_id": "wrong", "action": "skip", "events": []}])
        connection = Mock()

        results, cases = corpus.commit_model(connection, "qwen", [(1, 55)], [self.window], reply)

        self.assertFalse(cases)
        self.assertEqual(results[0]["message_id"], 55)
        self.assertEqual(results[0]["action"], "skip")
        connection.execute.assert_called_once()

    def test_rejects_ambiguous_window_ids_in_a_batch(self):
        corpus = Corpus.__new__(Corpus)
        windows = [self.window, {**self.window, "window_id": "w1"}]
        reply = SimpleNamespace(results=[{"window_id": "w0", "action": "skip"}])
        connection = Mock()

        results, cases = corpus.commit_model(connection, "qwen", [(1, 55), (1, 56)], windows, reply)

        self.assertIsNone(results)
        self.assertFalse(cases)
        self.assertTrue(reply.retry)
        self.assertEqual(reply.error, "window_id_mismatch")
        connection.execute.assert_not_called()
