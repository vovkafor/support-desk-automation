from __future__ import annotations

import io
import json
import unittest
from unittest.mock import patch

from desk.engine import Message, load_articles
from desk.model import LocalChat


class TestLocalChat(unittest.TestCase):
    def test_refuses_non_loopback_urls_and_embedded_credentials(self) -> None:
        for endpoint in ("https://example.com/v1", "http://me@127.0.0.1/v1", "http://127.0.0.1/random"):
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                LocalChat(endpoint, "test")

    def test_parses_structured_response_and_usage(self) -> None:
        client = LocalChat("http://127.0.0.1:8081/v1", "test")
        payload = {"choices": [{"message": {"content": '{"article_id":"KB-101"}'}}],
                   "usage": {"prompt_tokens": 119, "completion_tokens": 7}}
        with patch.object(client.opener, "open", return_value=io.BytesIO(json.dumps(payload).encode())) as opener:
            selected = client.choose([Message("customer", "I forgot my password.")], load_articles()[:1])
            request = opener.call_args.args[0]
            self.assertEqual(request.full_url, "http://127.0.0.1:8081/v1/chat/completions")
            self.assertEqual(json.loads(request.data)["response_format"]["type"], "json_object")
        self.assertEqual((selected.article_id, selected.input_tokens, selected.output_tokens), ("KB-101", 119, 7))

    def test_rejects_extra_model_output_fields(self) -> None:
        client = LocalChat("http://127.0.0.1:8081/v1", "test")
        raw = b'{"choices":[{"message":{"content":"{\\"article_id\\":null,\\"draft\\":\\"untrusted\\"}"}}]}'
        with patch.object(client.opener, "open", return_value=io.BytesIO(raw)), self.assertRaises(ValueError):
            client.choose([Message("customer", "I need help signing in.")], load_articles()[:1])
