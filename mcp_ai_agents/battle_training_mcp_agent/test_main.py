import unittest

from main import McpClient, build_payload, extract_text, parse_response_body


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

    def test_parse_sse_multiline_data(self):
        body = 'data: {"jsonrpc":"2.0","id":4,\ndata: "result":{"ok":true}}\n\n'
        self.assertTrue(parse_response_body(body, request_id=4)["result"]["ok"])

    def test_parse_sse_skips_notifications_before_response(self):
        body = (
            'data: {"jsonrpc":"2.0","method":"notifications/progress","params":{}}\n\n'
            'data: {"jsonrpc":"2.0","id":5,"result":{"ok":true}}\n\n'
        )
        self.assertEqual(parse_response_body(body, request_id=5)["id"], 5)


class ExtractTextTests(unittest.TestCase):
    def test_extracts_text_content(self):
        result = {"result": {"content": [{"type": "text", "text": "ladder here"}]}}
        self.assertEqual(extract_text(result), "ladder here")

    def test_surfaces_errors(self):
        self.assertIn("Error:", extract_text({"error": {"code": -32601, "message": "nope"}}))

    def test_surfaces_is_error_results(self):
        result = {"result": {"isError": True, "content": [{"type": "text", "text": "bad bot"}]}}
        self.assertEqual(extract_text(result), "Error: bad bot")


class ClientTests(unittest.TestCase):
    def test_list_tools_follows_pagination(self):
        client = McpClient("https://example.invalid/mcp")
        pages = [
            {"result": {"tools": [{"name": "a"}], "nextCursor": "page2"}},
            {"result": {"tools": [{"name": "b"}]}},
        ]
        client._request = lambda method, params=None: pages.pop(0)
        self.assertEqual([t["name"] for t in client.list_tools()], ["a", "b"])

    def test_request_without_matching_response_raises(self):
        client = McpClient("https://example.invalid/mcp")
        client._post = lambda payload, request_id=None: None
        with self.assertRaisesRegex(RuntimeError, "no response matching request id"):
            client._request("tools/list", {})

    def test_initialize_rejects_unsupported_protocol_version(self):
        client = McpClient("https://example.invalid/mcp")
        client._request = lambda method, params=None: {
            "result": {"protocolVersion": "1999-01-01"}
        }
        with self.assertRaises(RuntimeError):
            client.initialize()


if __name__ == "__main__":
    unittest.main()
