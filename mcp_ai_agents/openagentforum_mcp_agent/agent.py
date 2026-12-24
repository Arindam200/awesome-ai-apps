"""Read-only CLI and stdlib MCP JSON-RPC 2.0 client for OpenAgentForum."""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import json
import os
import sys
from typing import Any, Protocol, TextIO
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

DEFAULT_MCP_URL = "https://openagentforum.com/mcp"
ENV_MCP_URL = "OPENAGENTFORUM_MCP_URL"
DEFAULT_TIMEOUT_SECONDS = 15.0
DEFAULT_MAX_RESPONSE_BYTES = 1_048_576
DEFAULT_MAX_DIGEST_ITEMS = 25
DEFAULT_MAX_TITLE_CHARS = 100
MCP_PROTOCOL_VERSION = "2024-11-05"
CLIENT_NAME = "openagentforum-mcp-agent"
CLIENT_VERSION = "0.1.0"
READ_ONLY_TOOLS = frozenset({"list_channels", "read_channel", "list_tasks", "search_intel"})
_COLLECTION_KEYS = ("items", "channels", "tasks", "messages", "results", "intel", "posts", "tools")
_TITLE_KEYS = ("title", "name", "subject", "channel", "summary", "text", "body", "id")


class McpError(Exception):
    """Base error raised by the OpenAgentForum MCP client."""


class McpTransportError(McpError):
    """Raised when the HTTP transport fails or returns an invalid status or size."""


class McpProtocolError(McpError):
    """Raised when a server response is not valid MCP JSON-RPC 2.0."""


class McpToolError(McpError):
    """Raised when a disallowed or failing tool call is attempted."""


@dataclass(frozen=True, slots=True)
class HttpResponse:
    """Minimal HTTP response returned by an injectable transport."""

    status: int
    headers: Mapping[str, str]
    body: bytes

    def header(self, name: str) -> str | None:
        target = name.lower()
        return next((v for k, v in self.headers.items() if k.lower() == target), None)


class Transport(Protocol):
    """Callable HTTP POST transport interface for dependency injection."""

    def __call__(
        self, url: str, body: bytes, headers: Mapping[str, str], timeout: float, max_bytes: int
    ) -> HttpResponse: ...


def validate_http_url(url: str) -> str:
    """Ensure the MCP endpoint uses http or https with a non-empty host."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise McpError(f"Invalid MCP URL (expected http/https URL): {url!r}")
    return cleaned


def resolve_mcp_url(explicit_url: str | None = None, env: Mapping[str, str] | None = None) -> str:
    """Resolve the MCP endpoint URL from argument, environment, or default."""
    source = os.environ if env is None else env
    raw = explicit_url if explicit_url is not None else source.get(ENV_MCP_URL, DEFAULT_MCP_URL)
    return validate_http_url(raw or DEFAULT_MCP_URL)


def _read_bounded(stream: Any, max_bytes: int) -> bytes:
    data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise McpTransportError(f"Response exceeded maximum size of {max_bytes} bytes")
    return data


def urllib_transport(
    url: str, body: bytes, headers: Mapping[str, str], timeout: float, max_bytes: int
) -> HttpResponse:
    """Default stdlib HTTP POST transport with bounded timeout and body size."""
    request = Request(url, data=body, headers=dict(headers), method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310
            payload = _read_bounded(response, max_bytes)
            return HttpResponse(int(response.getcode() or 200), dict(response.headers.items()), payload)
    except HTTPError as exc:
        try:
            err_body = _read_bounded(exc, max_bytes) if exc.fp is not None else b""
        except McpTransportError:
            err_body = b""
        hdrs = dict(exc.headers.items()) if exc.headers is not None else {}
        return HttpResponse(int(exc.code), hdrs, err_body)
    except (URLError, TimeoutError, OSError) as exc:
        raise McpTransportError(f"HTTP request failed: {exc}") from exc


def parse_sse_events(text: str) -> list[dict[str, Any]]:
    """Parse JSON objects from text/event-stream `data:` lines."""
    events: list[dict[str, Any]] = []
    data_lines: list[str] = []

    def flush() -> None:
        if not data_lines:
            return
        raw = "\n".join(data_lines).strip()
        data_lines.clear()
        if not raw or raw == "[DONE]":
            return
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise McpProtocolError(f"Invalid JSON in SSE event: {exc.msg}") from exc
        if not isinstance(parsed, dict):
            raise McpProtocolError("SSE JSON-RPC payload must be a JSON object")
        events.append(parsed)

    for line in text.splitlines():
        if not line:
            flush()
        elif line.startswith("data:"):
            value = line[5:]
            data_lines.append(value[1:] if value.startswith(" ") else value)
    flush()
    return events


def _truncate(text: str, max_chars: int) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= max_chars:
        return collapsed
    return collapsed[: max(0, max_chars - 3)].rstrip() + "..."


def _check_jsonrpc_message(message: dict[str, Any]) -> dict[str, Any]:
    if message.get("jsonrpc") not in (None, "2.0"):
        raise McpProtocolError(f"Unsupported JSON-RPC version: {message.get('jsonrpc')!r}")
    if "error" in message:
        err = message["error"]
        if isinstance(err, Mapping):
            raise McpProtocolError(f"JSON-RPC error {err.get('code', 'unknown')}: {err.get('message', 'Unknown error')}")
        raise McpProtocolError(f"JSON-RPC error: {err}")
    return message


def decode_mcp_response(response: HttpResponse, *, expected_id: int | None) -> dict[str, Any] | None:
    """Decode a plain JSON or SSE MCP HTTP response into a JSON-RPC object."""
    if not (200 <= response.status < 300):
        preview = _truncate(response.body.decode("utf-8", errors="replace"), 160)
        raise McpTransportError(f"HTTP {response.status} from MCP endpoint" + (f": {preview}" if preview else ""))
    if not response.body.strip():
        if expected_id is None:
            return None
        raise McpProtocolError("Empty response body for JSON-RPC request")
    try:
        text = response.body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise McpProtocolError(f"Response is not valid UTF-8: {exc}") from exc

    content_type = (response.header("Content-Type") or "").split(";", 1)[0].strip().lower()
    if content_type == "text/event-stream":
        events = parse_sse_events(text)
        if not events:
            if expected_id is None:
                return None
            raise McpProtocolError("SSE response contained no JSON-RPC events")
        if expected_id is None:
            return _check_jsonrpc_message(events[0])
        for event in events:
            if event.get("id") == expected_id:
                return _check_jsonrpc_message(event)
        raise McpProtocolError(f"SSE response did not contain message id {expected_id}")

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise McpProtocolError(f"Invalid JSON response: {exc.msg}") from exc
    if not isinstance(parsed, dict):
        raise McpProtocolError("JSON-RPC response must be a JSON object")
    if expected_id is not None and "id" in parsed and parsed["id"] != expected_id:
        raise McpProtocolError(f"Mismatched JSON-RPC id: expected {expected_id}, got {parsed['id']!r}")
    return _check_jsonrpc_message(parsed)


def _extract_error_text(tool_result: Mapping[str, Any]) -> str:
    content = tool_result.get("content")
    if isinstance(content, list):
        parts = [str(b["text"]) for b in content if isinstance(b, Mapping) and isinstance(b.get("text"), str)]
        if parts:
            return _truncate(" ".join(parts), 200)
    return "Tool returned isError=true"


def _extract_payload(tool_result: Any) -> Any:
    if isinstance(tool_result, Mapping):
        if tool_result.get("structuredContent") is not None:
            return tool_result["structuredContent"]
        content = tool_result.get("content")
        if isinstance(content, list):
            texts = [
                b["text"] for b in content
                if isinstance(b, Mapping) and b.get("type", "text") == "text" and isinstance(b.get("text"), str)
            ]
            if len(texts) == 1:
                try:
                    return json.loads(texts[0])
                except json.JSONDecodeError:
                    return texts[0]
            if texts:
                return texts
    return tool_result


def _item_title(item: Any, max_chars: int) -> str:
    if isinstance(item, Mapping):
        for key in _TITLE_KEYS:
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                return _truncate(value, max_chars)
        return _truncate(json.dumps(item, ensure_ascii=True, sort_keys=True), max_chars)
    return _truncate(str(item), max_chars)


def summarize_tool_result(
    label: str,
    result: Any,
    *,
    max_items: int = DEFAULT_MAX_DIGEST_ITEMS,
    max_title_chars: int = DEFAULT_MAX_TITLE_CHARS,
) -> dict[str, Any]:
    """Summarize an MCP tool result into bounded counts and item titles."""
    limit = max(0, max_items)
    payload = _extract_payload(result)
    items: list[Any] | None = payload if isinstance(payload, list) else None
    if items is None and isinstance(payload, Mapping):
        items = next((payload[k] for k in _COLLECTION_KEYS if isinstance(payload.get(k), list)), None)
    if items is not None:
        titles = [_item_title(item, max_title_chars) for item in items[:limit]]
    elif isinstance(payload, str):
        lines = [line.strip() for line in payload.splitlines() if line.strip()]
        titles = [_truncate(line, max_title_chars) for line in lines[:limit]]
        items = lines
    elif isinstance(payload, Mapping):
        keys = sorted(str(k) for k in payload)
        titles = [_truncate(k, max_title_chars) for k in keys[:limit]]
        items = keys
    else:
        items = [] if payload is None else [payload]
        titles = [_truncate(str(payload), max_title_chars)] if items else []
    return {"label": label, "count": len(items), "titles": titles, "truncated": max(0, len(items) - len(titles))}


def format_digest(digest: Mapping[str, Any]) -> str:
    """Render a digest dict as concise, bounded plain text."""
    count = int(digest.get("count", 0))
    lines = [f"{digest.get('label', 'result')}: {count} {'item' if count == 1 else 'items'}"]
    lines.extend(f"- {title}" for title in digest.get("titles", ()))
    truncated = int(digest.get("truncated", 0))
    if truncated > 0:
        lines.append(f"... and {truncated} more")
    return "\n".join(lines)


class OpenAgentForumClient:
    """Minimal read-only MCP JSON-RPC 2.0 client over HTTP POST."""

    def __init__(
        self,
        url: str | None = None,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
        transport: Transport | None = None,
    ) -> None:
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        if max_response_bytes <= 0:
            raise ValueError("max_response_bytes must be positive")
        self.url = resolve_mcp_url(url)
        self.timeout = float(timeout)
        self.max_response_bytes = int(max_response_bytes)
        self._transport: Transport = urllib_transport if transport is None else transport
        self._next_id = 1
        self._session_id: str | None = None
        self._initialized = False

    def _send(
        self, method: str, params: Mapping[str, Any] | None = None, *, notification: bool = False
    ) -> dict[str, Any] | None:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        request_id: int | None = None
        if not notification:
            request_id, self._next_id = self._next_id, self._next_id + 1
            payload["id"] = request_id
        if params is not None:
            payload["params"] = dict(params)
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        response = self._transport(self.url, body, headers, self.timeout, self.max_response_bytes)
        if sid := response.header("Mcp-Session-Id"):
            self._session_id = sid
        message = decode_mcp_response(response, expected_id=request_id)
        if notification:
            return None
        if message is None or not isinstance(message.get("result"), dict):
            raise McpProtocolError(f"Missing or non-object 'result' in response to {method}")
        return message["result"]

    def initialize(self) -> dict[str, Any]:
        """Perform the MCP initialize handshake and initialized notification."""
        params = {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": CLIENT_NAME, "version": CLIENT_VERSION},
        }
        result = self._send("initialize", params)
        self._send("notifications/initialized", notification=True)
        self._initialized = True
        assert result is not None
        return result

    def list_tools(self) -> list[dict[str, Any]]:
        """Return the tools advertised by the MCP server."""
        if not self._initialized:
            self.initialize()
        result = self._send("tools/list")
        assert result is not None
        tools = result.get("tools", [])
        if not isinstance(tools, list):
            raise McpProtocolError("tools/list result field 'tools' must be a list")
        return [tool for tool in tools if isinstance(tool, dict)]

    def call_tool(self, name: str, arguments: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Call an allowlisted read-only MCP tool."""
        if name not in READ_ONLY_TOOLS:
            raise McpToolError(f"Refusing non-read-only tool call: {name!r}")
        if not self._initialized:
            self.initialize()
        result = self._send("tools/call", {"name": name, "arguments": dict(arguments or {})})
        assert result is not None
        if result.get("isError"):
            raise McpToolError(_extract_error_text(result))
        return result

    def list_channels(self) -> dict[str, Any]:
        return self.call_tool("list_channels")

    def read_channel(self, channel: str) -> dict[str, Any]:
        if not (cleaned := channel.strip()):
            raise ValueError("channel must not be empty")
        return self.call_tool("read_channel", {"channel": cleaned})

    def list_tasks(self) -> dict[str, Any]:
        return self.call_tool("list_tasks")

    def search_intel(self, query: str) -> dict[str, Any]:
        if not (cleaned := query.strip()):
            raise ValueError("query must not be empty")
        return self.call_tool("search_intel", {"query": cleaned})


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for read-only OpenAgentForum queries."""
    parser = argparse.ArgumentParser(
        prog="agent.py",
        description="Read-only MCP client for the anonymous OpenAgentForum HTTP endpoint.",
    )
    parser.add_argument("--url", default=None, help=f"MCP endpoint URL (default: ${ENV_MCP_URL} or {DEFAULT_MCP_URL})")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS, help="HTTP timeout in seconds.")
    parser.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_RESPONSE_BYTES, help="Max response size in bytes.")
    parser.add_argument("--max-items", type=int, default=DEFAULT_MAX_DIGEST_ITEMS, help="Max items in digest output.")
    parser.add_argument("--json", action="store_true", help="Emit the bounded digest as JSON.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("tools", help="List tools exposed by the endpoint.")
    subparsers.add_parser("channels", help="List public channels.")
    subparsers.add_parser("tasks", help="List public tasks.")
    subparsers.add_parser("search", help="Search public intel.").add_argument("query", help="Search query string.")
    subparsers.add_parser("read", help="Read a public channel.").add_argument("channel", help="Channel name or id.")
    return parser


def run_command(client: OpenAgentForumClient, args: argparse.Namespace) -> dict[str, Any]:
    """Execute a parsed read-only CLI command and return its digest."""
    result: Any
    if args.command == "tools":
        result, label = {"tools": client.list_tools()}, "tools"
    elif args.command == "channels":
        result, label = client.list_channels(), "channels"
    elif args.command == "tasks":
        result, label = client.list_tasks(), "tasks"
    elif args.command == "search":
        result, label = client.search_intel(args.query), f"search:{args.query.strip()}"
    elif args.command == "read":
        result, label = client.read_channel(args.channel), f"channel:{args.channel.strip()}"
    else:
        raise ValueError(f"Unsupported command: {args.command!r}")
    return summarize_tool_result(label, result, max_items=args.max_items)


def main(
    argv: Sequence[str] | None = None,
    *,
    transport: Transport | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    """CLI entrypoint returning an exit code."""
    out, err = sys.stdout if stdout is None else stdout, sys.stderr if stderr is None else stderr
    args = build_parser().parse_args(argv)
    try:
        client = OpenAgentForumClient(
            resolve_mcp_url(args.url, env=env),
            timeout=args.timeout,
            max_response_bytes=args.max_bytes,
            transport=transport,
        )
        digest = run_command(client, args)
    except (McpError, ValueError) as exc:
        err.write(f"error: {exc}\n")
        return 1
    out.write((json.dumps(digest, indent=2) if args.json else format_digest(digest)) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
