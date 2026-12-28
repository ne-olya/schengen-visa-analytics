from unittest import TestCase
from unittest.mock import MagicMock, patch

from data_extraction_workflow.pipeline.openrouter import OpenRouter


class OpenRouterTimeoutTests(TestCase):
    @patch.dict("os.environ", {"OPENROUTER_API_KEY": "fixture-key"})
    @patch("data_extraction_workflow.pipeline.openrouter.monotonic", side_effect=(100, 120, 161))
    @patch("data_extraction_workflow.pipeline.openrouter.build_opener")
    def test_response_bytes_do_not_extend_wall_clock_deadline(self, opener, _clock):
        response = MagicMock()
        response.read1.side_effect = (b" ", b" ")
        opener.return_value.open.return_value.__enter__.return_value = response

        with self.assertRaises(TimeoutError):
            OpenRouter().request("/api/v1/chat/completions", b"{}")

        self.assertEqual(response.read1.call_count, 2)
