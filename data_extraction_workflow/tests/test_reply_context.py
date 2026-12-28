from datetime import datetime, timezone
from unittest import TestCase

from data_extraction_workflow.telegram.reply_context import build_window
from data_extraction_workflow.telegram.desktop_export import Message


class ReplyContextTest(TestCase):
    def test_retains_an_earlier_message_by_the_focus_author(self) -> None:
        chain = [
            Message(
                message_id=message_id,
                author_key="applicant" if message_id in {13, 17} else f"user:{message_id}",
                author_kind="user",
                published_at=datetime(2026, 11, message_id, tzinfo=timezone.utc),
                edited_at=None,
                text="" if message_id == 11 else "Text",
                content_kind="photo" if message_id == 11 else "text",
                reply_to_message_id=8 if message_id == 11 else message_id - 1,
            )
            for message_id in range(17, 10, -1)
        ]

        result = build_window(chain)
        visible = result["messages"]

        self.assertEqual(result["focus_message_id"], 17)
        self.assertEqual(result["available_ancestor_count"], 6)
        self.assertEqual(result["missing_parent_id"], 8)
        self.assertEqual([message["message_id"] for message in visible], [11, 13, 14, 15, 16, 17])
        self.assertEqual(visible[0]["content_kind"], "photo")
        self.assertEqual(visible[0]["text"], "")
        self.assertEqual(visible[1]["author"], visible[-1]["author"])
        self.assertNotEqual(visible[1]["author"], "applicant")
