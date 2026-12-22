import unittest

from main import build_payload, extract_text, parse_response_body


class PayloadTests(unittest.TestCase):
    def test_request_payload_has_id(self):
        payload = build_payload("tools/list", {}, request_id=2)
        self.assertEqual(payload, {"jsonrpc": "2.0", "method": "tools/list", "id": 2, "params": {}})

    def test_notification_payload_has_no_id(self):
        payload = build_payload("notifications/initialized", {})
        self.assertNotIn("id", payload)


class ParseTests(unittest.TestCase):
    def test_parse_plain_json(self):
        self.assertEqual(parse_response_body('{"jsonrpc":"2.0","id":1,"result":{}}')["id"], 1)

    def test_parse_sse_frames(self):
        body = 'event: message\ndata: {"jsonrpc":"2.0","id":3,"result":{"ok":true}}\n\n'
        self.assertTrue(parse_response_body(body)["result"]["ok"])

    def test_parse_empty_body(self):
        self.assertIsNone(parse_response_body(""))


class ExtractTextTests(unittest.TestCase):
    def test_extracts_text_content(self):
        result = {"result": {"content": [{"type": "text", "text": "ladder here"}]}}
        self.assertEqual(extract_text(result), "ladder here")

    def test_surfaces_errors(self):
        self.assertIn("Error:", extract_text({"error": {"code": -32601, "message": "nope"}}))


if __name__ == "__main__":
    unittest.main()
