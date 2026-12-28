import json
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from data_extraction_workflow.telegram.reply_context import build_window
from data_extraction_workflow.telegram.desktop_export import ExportError, load_export


class TelegramExportTest(TestCase):
    def test_preserves_mixed_text_orphan_reply_and_local_date(self) -> None:
        published_at = datetime(2026, 12, 12, 20, 30, tzinfo=UTC)
        raw = self.export(
            {
                "id": 25,
                "date": "2026-12-13T01:30:00",
                "date_unixtime": str(int(published_at.timestamp())),
                "from_id": "user123",
                "reply_to_message_id": 10,
                "text": ["Подали ", {"type": "bold", "text": "вчера"}],
                "text_entities": [{"type": "plain", "text": "Подали вчера"}],
            }
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "result.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            export = load_export(path, "@test_chat")

        message = export.messages[0]
        window = build_window(export.messages)
        self.assertEqual(export.source.username, "test_chat")
        self.assertEqual(message.text, "Подали вчера")
        self.assertEqual(message.published_at, published_at)
        self.assertEqual(window["messages"][0]["published_at"], "2026-12-13T01:30:00+05:00")
        self.assertEqual(window["missing_parent_id"], 10)

    def test_keeps_reply_to_unsupported_placeholder_as_missing_parent(self) -> None:
        raw = self.export(
            {"id": 24, "type": "unsupported"},
            {"id": 25, "date_unixtime": "1797107400", "reply_to_message_id": 24, "text": "Текст"},
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "result.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            export = load_export(path)

        self.assertEqual(export.unsupported_count, 1)
        self.assertEqual([message.message_id for message in export.messages], [25])
        self.assertEqual(build_window(export.messages)["missing_parent_id"], 24)

    def test_rejects_duplicate_message_ids(self) -> None:
        message = {"id": 25, "date_unixtime": "1797107400", "text": "Текст"}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "result.json"
            path.write_text(json.dumps(self.export(message, message)), encoding="utf-8")
            with self.assertRaisesRegex(ExportError, "duplicate message id 25"):
                load_export(path)

    @staticmethod
    def export(*messages: dict) -> dict:
        return {"id": 100, "name": "Test", "type": "public_supergroup", "messages": messages}
