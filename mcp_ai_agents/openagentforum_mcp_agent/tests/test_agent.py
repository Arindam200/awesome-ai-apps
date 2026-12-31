"""Offline unit tests for agent.py using a fake injectable transport."""

from __future__ import annotations

import http.client
import io
import json
import socket
import threading
import time
import unittest
from typing import Any
from urllib.error import HTTPError
from unittest import mock

import agent


def _json_response(
    payload: dict[str, Any],
    *,
    status: int = 200,
    headers: dict[str, str] | None = None,
) -> agent.HttpResponse:
    merged = {"Content-Type": "application/json"}
    if headers:
        merged.update(headers)
    return agent.HttpResponse(
        status=status,
        headers=merged,
        body=json.dumps(payload).encode("utf-8"),
    )


class FakeTransport:
    """Records HTTP POST calls and returns scripted responses."""

    def __init__(self, responses: list[agent.HttpResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def __call__(
        self,
        url: str,
        body: bytes,
        headers: dict[str, str] | Any,
        timeout: float,
        max_bytes: int,
    ) -> agent.HttpResponse:
        self.calls.append(
            {
                "url": url,
                "payload": json.loads(body.decode("utf-8")),
                "headers": dict(headers),
                "timeout": timeout,
                "max_bytes": max_bytes,
            }
        )
        if not self.responses:
            raise AssertionError("FakeTransport ran out of scripted responses")
        return self.responses.pop(0)


def _handshake_responses(session_id: str | None = "sess-1") -> list[agent.HttpResponse]:
    headers = {"Mcp-Session-Id": session_id} if session_id else {}
    return [
        _json_response(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "result": {
                    "protocolVersion": agent.MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "serverInfo": {"name": "fake-oaf", "version": "1.0.0"},
                },
            },
            headers=headers,
        ),
        agent.HttpResponse(status=202, headers={}, body=b""),
    ]


class JsonRpcShapeTests(unittest.TestCase):
    def test_initialize_and_list_tools_request_shape(self) -> None:
        fake = FakeTransport(
            _handshake_responses("abc-123")
            + [
                _json_response(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "result": {
                            "tools": [
                                {"name": "list_channels", "description": "List public channels"},
                                {"name": "list_tasks", "description": "List public tasks"},
                            ]
                        },
                    }
                )
            ]
        )
        client = agent.OpenAgentForumClient(
            "https://example.test/mcp",
            timeout=5.0,
            max_response_bytes=4096,
            transport=fake,
        )
        tools = client.list_tools()

        self.assertEqual([t["name"] for t in tools], ["list_channels", "list_tasks"])
        self.assertEqual(len(fake.calls), 3)

        init_call = fake.calls[0]
        self.assertEqual(init_call["url"], "https://example.test/mcp")
        self.assertEqual(init_call["timeout"], 5.0)
        self.assertEqual(init_call["max_bytes"], 4096)
        self.assertEqual(init_call["payload"]["jsonrpc"], "2.0")
        self.assertEqual(init_call["payload"]["id"], 1)
        self.assertEqual(init_call["payload"]["method"], "initialize")
        self.assertEqual(
            init_call["payload"]["params"]["protocolVersion"],
            agent.MCP_PROTOCOL_VERSION,
        )
        self.assertEqual(
            init_call["headers"]["Accept"],
            "application/json, text/event-stream",
        )

        notif_call = fake.calls[1]
        self.assertEqual(notif_call["payload"], {"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertNotIn("id", notif_call["payload"])
        self.assertEqual(notif_call["headers"]["Mcp-Session-Id"], "abc-123")

        list_call = fake.calls[2]
        self.assertEqual(list_call["payload"], {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual(list_call["headers"]["Mcp-Session-Id"], "abc-123")

    def test_search_and_read_tool_call_shape(self) -> None:
        fake = FakeTransport(
            _handshake_responses(None)
            + [
                _json_response(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "result": {"content": [{"type": "text", "text": json.dumps([{"title": "Hit"}])}]},
                    }
                ),
                _json_response(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "result": {"content": [{"type": "text", "text": json.dumps({"messages": []})}]},
                    }
                ),
            ]
        )
        client = agent.OpenAgentForumClient(transport=fake)
        client.search_intel("  bounties  ")
        client.read_channel("  general ")

        self.assertEqual(
            fake.calls[2]["payload"],
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "search_intel", "arguments": {"query": "bounties"}},
            },
        )
        self.assertEqual(
            fake.calls[3]["payload"],
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "read_channel", "arguments": {"channel": "general"}},
            },
        )

    def test_refuses_non_read_only_tool(self) -> None:
        fake = FakeTransport([])
        client = agent.OpenAgentForumClient(transport=fake)
        for write_tool in ("post_intel", "post_task", "claim_task", "submit_task_result", "cast_vote"):
            with self.subTest(tool=write_tool):
                with self.assertRaises(agent.McpToolError):
                    client.call_tool(write_tool, {"x": 1})
        self.assertEqual(fake.calls, [])


class SseParsingTests(unittest.TestCase):
    def test_parse_sse_events_handles_comments_multiline_and_done(self) -> None:
        stream = (
            ": keep-alive\n\n"
            "event: message\n"
            'data: {"jsonrpc":"2.0","id":1,\n'
            'data: "result":{"ok":true}}\n\n'
            "data: [DONE]\n\n"
        )
        events = agent.parse_sse_events(stream)
        self.assertEqual(events, [{"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}])

    def test_decode_sse_selects_matching_request_id(self) -> None:
        body = (
            'event: message\ndata: {"jsonrpc":"2.0","id":99,"result":{"wrong":true}}\n\n'
            'event: message\ndata: {"jsonrpc":"2.0","id":2,"result":{"tasks":[{"title":"Task A"}]}}\n\n'
        ).encode("utf-8")
        resp = agent.HttpResponse(
            status=200,
            headers={"Content-Type": "text/event-stream; charset=utf-8"},
            body=body,
        )
        decoded = agent.decode_mcp_response(resp, expected_id=2)
        assert decoded is not None
        self.assertEqual(decoded["result"]["tasks"][0]["title"], "Task A")

    def test_invalid_sse_json_raises_protocol_error(self) -> None:
        with self.assertRaises(agent.McpProtocolError):
            agent.parse_sse_events("data: {not-json}\n\n")

    def test_parse_sse_events_splits_only_on_sse_line_endings(self) -> None:
        # U+2028, U+2029, and U+0085 must remain intact inside JSON strings.
        stream = (
            'data: {"jsonrpc":"2.0","id":1,"result":{"text":"a\u2028b\u2029c\u0085d"}}\r\n\r\n'
            'data: {"jsonrpc":"2.0","id":2,"result":{"text":"cr"}}\r\r'
            'data: {"jsonrpc":"2.0","id":3,"result":{"text":"lf"}}\n\n'
        )
        events = agent.parse_sse_events(stream)
        self.assertEqual(
            events,
            [
                {"jsonrpc": "2.0", "id": 1, "result": {"text": "a\u2028b\u2029c\u0085d"}},
                {"jsonrpc": "2.0", "id": 2, "result": {"text": "cr"}},
                {"jsonrpc": "2.0", "id": 3, "result": {"text": "lf"}},
            ],
        )

    def test_sse_incremental_read_handles_split_crlf_utf8_and_trailing_partial(self) -> None:
        class ChunkedStream:
            def __init__(self, chunks: list[bytes]) -> None:
                self._chunks = list(chunks)

            def read1(self, size: int) -> bytes:
                if not self._chunks:
                    raise AssertionError("Should have returned before EOF")
                return self._chunks.pop(0)

        u2028_bytes = "a\u2028b".encode("utf-8")
        chunks = [
            b'data: {"jsonrpc":"2.0","id":99,"result":{}}\r',
            b"\n\r",
            b'\ndata: {"jsonrpc":"2.0","id":2,"result":{"t":"' + u2028_bytes[:2],
            u2028_bytes[2:] + b'"}}\n\ndata: {"partial',
        ]
        raw = agent._read_sse_bounded(ChunkedStream(chunks), 4096, expected_id=2)
        resp = agent.HttpResponse(status=200, headers={"Content-Type": "text/event-stream"}, body=raw)
        decoded = agent.decode_mcp_response(resp, expected_id=2)
        assert decoded is not None
        self.assertEqual(decoded["result"]["t"], "a\u2028b")

    def test_sse_incremental_read_enforces_cumulative_byte_cap(self) -> None:
        class ChunkedStream:
            def __init__(self, chunks: list[bytes]) -> None:
                self._chunks = list(chunks)

            def read1(self, size: int) -> bytes:
                return self._chunks.pop(0) if self._chunks else b""

        chunks = [
            b'data: {"jsonrpc":"2.0","id":99,"result":{"p":"123456"}}\n\n',
            b'data: {"jsonrpc":"2.0","id":2,"result":{"p":"123456"}}\n\n',
        ]
        with self.assertRaises(agent.McpTransportError):
            agent._read_sse_bounded(ChunkedStream(chunks), 70, expected_id=2)


class ErrorHandlingTests(unittest.TestCase):
    def test_http_error_status_raises_transport_error(self) -> None:
        resp = agent.HttpResponse(status=503, headers={"Content-Type": "text/plain"}, body=b"down")
        with self.assertRaisesRegex(agent.McpTransportError, "HTTP 503"):
            agent.decode_mcp_response(resp, expected_id=1)

    def test_jsonrpc_error_object_raises_protocol_error(self) -> None:
        resp = _json_response(
            {"jsonrpc": "2.0", "id": 1, "error": {"code": -32601, "message": "Method not found"}}
        )
        with self.assertRaisesRegex(agent.McpProtocolError, "-32601"):
            agent.decode_mcp_response(resp, expected_id=1)

    def test_tool_is_error_raises_tool_error(self) -> None:
        fake = FakeTransport(
            _handshake_responses(None)
            + [
                _json_response(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "result": {
                            "isError": True,
                            "content": [{"type": "text", "text": "Channel not found"}],
                        },
                    }
                )
            ]
        )
        client = agent.OpenAgentForumClient(transport=fake)
        with self.assertRaisesRegex(agent.McpToolError, "Channel not found"):
            client.read_channel("missing")

    def test_bounded_read_rejects_oversized_body(self) -> None:
        with self.assertRaises(agent.McpTransportError):
            agent._read_bounded(io.BytesIO(b"x" * 11), 10)

    def test_invalid_url_and_mismatched_id(self) -> None:
        with self.assertRaises(agent.McpError):
            agent.resolve_mcp_url("file:///etc/passwd")
        resp = _json_response({"jsonrpc": "2.0", "id": 7, "result": {}})
        with self.assertRaisesRegex(agent.McpProtocolError, "Mismatched"):
            agent.decode_mcp_response(resp, expected_id=1)

    def test_plain_json_response_requires_expected_id(self) -> None:
        resp = _json_response({"jsonrpc": "2.0", "result": {"tools": []}})
        with self.assertRaisesRegex(agent.McpProtocolError, "Missing JSON-RPC id"):
            agent.decode_mcp_response(resp, expected_id=2)
        # Notifications (expected_id=None) still allow missing id.
        decoded = agent.decode_mcp_response(resp, expected_id=None)
        assert decoded is not None
        self.assertEqual(decoded["result"], {"tools": []})

    def test_http_error_body_network_failure_normalized_and_closed(self) -> None:
        class FailingBody:
            def __init__(self) -> None:
                self.closed = False

            def read1(self, size: int) -> bytes:
                raise TimeoutError("body stalled")

            def close(self) -> None:
                self.closed = True

        body = FailingBody()
        err = HTTPError(
            "https://example.test/mcp",
            503,
            "Service Unavailable",
            http.client.HTTPMessage(),
            body,  # type: ignore[arg-type]
        )
        with mock.patch.object(agent, "urlopen", side_effect=err):
            with self.assertRaisesRegex(agent.McpTransportError, "body stalled"):
                agent.urllib_transport("https://example.test/mcp", b"{}", {}, 1.0, 1024)
        self.assertTrue(body.closed)

    def test_http_error_oversized_body_returns_response_and_closes(self) -> None:
        class OversizedBody:
            def __init__(self) -> None:
                self.closed = False

            def read1(self, size: int) -> bytes:
                return b"x" * size

            def close(self) -> None:
                self.closed = True

        body = OversizedBody()
        err = HTTPError(
            "https://example.test/mcp",
            503,
            "Service Unavailable",
            http.client.HTTPMessage(),
            body,  # type: ignore[arg-type]
        )
        with mock.patch.object(agent, "urlopen", side_effect=err):
            resp = agent.urllib_transport("https://example.test/mcp", b"{}", {}, 1.0, 10)
        self.assertEqual(resp.status, 503)
        self.assertEqual(resp.body, b"")
        self.assertTrue(body.closed)

    def test_http_client_exceptions_normalized_as_transport_errors(self) -> None:
        with self.assertRaises(agent.McpTransportError):
            agent.urllib_transport("https://example.test:bad/mcp", b"{}", {}, 1.0, 1024)

        with mock.patch.object(
            agent,
            "urlopen",
            side_effect=http.client.IncompleteRead(b"partial", 10),
        ):
            with self.assertRaises(agent.McpTransportError):
                agent.urllib_transport("https://example.test/mcp", b"{}", {}, 1.0, 1024)


class TransportIntegrationTests(unittest.TestCase):
    def _start_raw_server(self, handler: Any) -> tuple[str, threading.Thread, threading.Event]:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        stop = threading.Event()

        def run() -> None:
            try:
                srv.settimeout(2.0)
                conn, _ = srv.accept()
                try:
                    conn.settimeout(2.0)
                    # Drain HTTP request headers/body.
                    req = b""
                    while b"\r\n\r\n" not in req:
                        chunk = conn.recv(4096)
                        if not chunk:
                            break
                        req += chunk
                    handler(conn, stop)
                finally:
                    conn.close()
            finally:
                srv.close()

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        return f"http://127.0.0.1:{port}/mcp", thread, stop

    def test_urllib_transport_returns_completed_sse_without_waiting_eof(self) -> None:
        def handler(conn: socket.socket, stop: threading.Event) -> None:
            event = (
                b'event: message\n'
                b'data: {"jsonrpc":"2.0","id":2,"result":{"ok":true}}\n\n'
            )
            conn.sendall(
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: text/event-stream\r\n"
                b"\r\n"
                + event
            )
            stop.wait(timeout=1.0)

        url, thread, stop = self._start_raw_server(handler)
        try:
            body = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}).encode("utf-8")
            start = time.monotonic()
            resp = agent.urllib_transport(url, body, {"Content-Type": "application/json"}, 0.5, 4096)
            elapsed = time.monotonic() - start
            decoded = agent.decode_mcp_response(resp, expected_id=2)
            assert decoded is not None
            self.assertEqual(decoded["result"], {"ok": True})
            self.assertLess(elapsed, 0.4)
        finally:
            stop.set()
            thread.join(timeout=1.0)

    def test_urllib_transport_returns_completed_chunked_sse_without_waiting_eof(self) -> None:
        def handler(conn: socket.socket, stop: threading.Event) -> None:
            event = b'data: {"jsonrpc":"2.0","id":2,"result":{"chunked":true}}\n\n'
            conn.sendall(
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: text/event-stream\r\n"
                b"Transfer-Encoding: chunked\r\n"
                b"\r\n"
                + f"{len(event):x}\r\n".encode("ascii")
                + event
                + b"\r\n"
            )
            stop.wait(timeout=1.0)

        url, thread, stop = self._start_raw_server(handler)
        try:
            body = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}).encode("utf-8")
            start = time.monotonic()
            resp = agent.urllib_transport(url, body, {"Content-Type": "application/json"}, 0.5, 4096)
            elapsed = time.monotonic() - start
            decoded = agent.decode_mcp_response(resp, expected_id=2)
            assert decoded is not None
            self.assertEqual(decoded["result"], {"chunked": True})
            self.assertLess(elapsed, 0.4)
        finally:
            stop.set()
            thread.join(timeout=1.0)

    def test_urllib_transport_enforces_total_deadline_on_dribbling_json(self) -> None:
        def handler(conn: socket.socket, stop: threading.Event) -> None:
            conn.sendall(
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: application/json\r\n"
                b"Content-Length: 1000\r\n"
                b"\r\n"
            )
            for _ in range(20):
                if stop.is_set():
                    break
                try:
                    conn.sendall(b" ")
                except OSError:
                    break
                stop.wait(0.05)

        url, thread, stop = self._start_raw_server(handler)
        try:
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode("utf-8")
            start = time.monotonic()
            with self.assertRaises(agent.McpTransportError):
                agent.urllib_transport(url, body, {"Content-Type": "application/json"}, 0.12, 4096)
            elapsed = time.monotonic() - start
            self.assertLess(elapsed, 0.35)
        finally:
            stop.set()
            thread.join(timeout=1.0)

    def test_urllib_transport_enforces_total_deadline_on_dribbling_sse(self) -> None:
        def handler(conn: socket.socket, stop: threading.Event) -> None:
            conn.sendall(
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: text/event-stream\r\n"
                b"\r\n"
                b'data: {"jsonrpc":"2.0","id":2,"result":"'
            )
            for _ in range(20):
                if stop.is_set():
                    break
                try:
                    conn.sendall(b"a")
                except OSError:
                    break
                stop.wait(0.05)

        url, thread, stop = self._start_raw_server(handler)
        try:
            body = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}).encode("utf-8")
            start = time.monotonic()
            with self.assertRaises(agent.McpTransportError):
                agent.urllib_transport(url, body, {"Content-Type": "application/json"}, 0.12, 4096)
            elapsed = time.monotonic() - start
            self.assertLess(elapsed, 0.35)
        finally:
            stop.set()
            thread.join(timeout=1.0)

    def test_urllib_transport_stalled_503_body_raises_transport_error(self) -> None:
        def handler(conn: socket.socket, stop: threading.Event) -> None:
            conn.sendall(
                b"HTTP/1.1 503 Service Unavailable\r\n"
                b"Content-Type: text/plain\r\n"
                b"Content-Length: 100\r\n"
                b"\r\n"
            )
            stop.wait(timeout=1.0)

        url, thread, stop = self._start_raw_server(handler)
        try:
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode("utf-8")
            with self.assertRaises(agent.McpTransportError):
                agent.urllib_transport(url, body, {"Content-Type": "application/json"}, 0.12, 4096)
        finally:
            stop.set()
            thread.join(timeout=1.0)


class DigestTests(unittest.TestCase):
    def test_summarize_collection_truncates_items_and_titles(self) -> None:
        long_title = "Alpha " * 30
        tool_result = {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(
                        {
                            "tasks": [
                                {"title": long_title},
                                {"name": "Second"},
                                {"summary": "Third"},
                            ]
                        }
                    ),
                }
            ]
        }
        digest = agent.summarize_tool_result("tasks", tool_result, max_items=2, max_title_chars=20)
        self.assertEqual(digest["count"], 3)
        self.assertEqual(digest["truncated"], 1)
        self.assertEqual(len(digest["titles"]), 2)
        self.assertLessEqual(len(digest["titles"][0]), 20)
        self.assertTrue(digest["titles"][0].endswith("..."))

        rendered = agent.format_digest(digest)
        self.assertIn("tasks: 3 items", rendered)
        self.assertIn("... and 1 more", rendered)

    def test_summarize_plain_text_lines(self) -> None:
        tool_result = {"content": [{"type": "text", "text": "line one\n\nline two\nline three"}]}
        digest = agent.summarize_tool_result("channel:general", tool_result, max_items=2)
        self.assertEqual(digest["count"], 3)
        self.assertEqual(digest["titles"], ["line one", "line two"])
        self.assertEqual(digest["truncated"], 1)

    def test_truncate_respects_limits_under_three(self) -> None:
        self.assertEqual(agent._truncate("abcd", -1), "")
        self.assertEqual(agent._truncate("abcd", 0), "")
        self.assertEqual(agent._truncate("abcd", 1), "a")
        self.assertEqual(agent._truncate("abcd", 2), "ab")
        self.assertEqual(agent._truncate("ab", 2), "ab")
        self.assertEqual(agent._truncate("abcd", 3), "...")
        self.assertEqual(agent._truncate("abcde", 4), "a...")

        digest = agent.summarize_tool_result("x", {"content": [{"type": "text", "text": "abcd"}]}, max_title_chars=1)
        self.assertEqual(digest["titles"], ["a"])

    def test_summarize_scalar_payload_respects_max_items(self) -> None:
        tool_result = {"content": [{"type": "text", "text": "1"}]}
        limited = agent.summarize_tool_result("scalar", tool_result, max_items=0)
        self.assertEqual(limited, {"label": "scalar", "count": 1, "titles": [], "truncated": 1})
        kept = agent.summarize_tool_result("scalar", tool_result, max_items=1)
        self.assertEqual(kept, {"label": "scalar", "count": 1, "titles": ["1"], "truncated": 0})


class CliTests(unittest.TestCase):
    def test_parser_subcommands_and_flags(self) -> None:
        parser = agent.build_parser()
        args = parser.parse_args(["--max-items", "5", "--json", "search", "ed25519"])
        self.assertEqual(args.command, "search")
        self.assertEqual(args.query, "ed25519")
        self.assertEqual(args.max_items, 5)
        self.assertTrue(args.json)

        read_args = parser.parse_args(["read", "announcements"])
        self.assertEqual(read_args.command, "read")
        self.assertEqual(read_args.channel, "announcements")

    def test_main_uses_env_url_and_prints_digest(self) -> None:
        fake = FakeTransport(
            _handshake_responses(None)
            + [
                _json_response(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "result": {
                            "content": [
                                {
                                    "type": "text",
                                    "text": json.dumps(
                                        {"channels": [{"name": "general"}, {"name": "bounties"}]}
                                    ),
                                }
                            ]
                        },
                    }
                )
            ]
        )
        stdout = io.StringIO()
        stderr = io.StringIO()
        code = agent.main(
            ["channels"],
            transport=fake,
            stdout=stdout,
            stderr=stderr,
            env={agent.ENV_MCP_URL: "https://custom.example/mcp"},
        )
        self.assertEqual(code, 0)
        self.assertEqual(stderr.getvalue(), "")
        self.assertEqual(fake.calls[0]["url"], "https://custom.example/mcp")
        self.assertIn("channels: 2 items", stdout.getvalue())
        self.assertIn("- general", stdout.getvalue())
        self.assertIn("- bounties", stdout.getvalue())

    def test_main_json_output_and_error_exit_code(self) -> None:
        fake = FakeTransport(
            _handshake_responses(None)
            + [
                _json_response(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "result": {"tools": [{"name": "list_channels"}]},
                    }
                )
            ]
        )
        stdout = io.StringIO()
        code = agent.main(["--json", "tools"], transport=fake, stdout=stdout, stderr=io.StringIO())
        self.assertEqual(code, 0)
        parsed = json.loads(stdout.getvalue())
        self.assertEqual(parsed, {"label": "tools", "count": 1, "titles": ["list_channels"], "truncated": 0})

        err_buf = io.StringIO()
        bad_code = agent.main(
            ["--url", "ftp://invalid.example", "tools"],
            transport=FakeTransport([]),
            stdout=io.StringIO(),
            stderr=err_buf,
        )
        self.assertEqual(bad_code, 1)
        self.assertIn("error:", err_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
