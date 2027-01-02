#!/usr/bin/env python3
"""battle.training MCP agent example.

Connects to the official battle.training remote MCP server
(Streamable HTTP) using only the Python standard library, then
lists its tools or calls read-only arena tools (ladder, bot, live).

Read tools need no account. Set BATTLE_TRAINING_KEY only if you
extend this example with write tools; never commit that key.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

DEFAULT_URL = "https://api.battle.training/mcp"
PROTOCOL_VERSION = "2025-03-26"
# Versions this client knows how to speak. If the server negotiates
# anything else during initialize, fail loudly instead of guessing.
SUPPORTED_PROTOCOL_VERSIONS = frozenset({PROTOCOL_VERSION, "2025-06-18"})


def build_payload(method: str, params: dict | None = None, request_id: int | None = None) -> dict:
    payload: dict = {"jsonrpc": "2.0", "method": method}
    if request_id is not None:
        payload["id"] = request_id
    if params is not None:
        payload["params"] = params
    return payload


def parse_response_body(body: str, request_id: int | None = None) -> dict | None:
    """Parse a Streamable HTTP MCP response: plain JSON or SSE frames.

    SSE events may span several ``data:`` lines (joined with newlines)
    and a stream may carry server notifications before the actual
    response, so when ``request_id`` is given only the message whose
    ``id`` matches is returned.
    """
    body = body.strip()
    if not body:
        return None
    if body.startswith("{"):
        message = json.loads(body)
        if request_id is None or message.get("id") == request_id:
            return message
        return None
    result = None
    data_lines: list[str] = []

    def dispatch() -> dict | None:
        if not data_lines:
            return None
        data = "\n".join(data_lines).strip()
        data_lines.clear()
        if not data or data == "[DONE]":
            return None
        return json.loads(data)

    for line in body.splitlines():
        if not line.strip():
            message = dispatch()
            if message is not None:
                if request_id is None or message.get("id") == request_id:
                    result = message
            continue
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip(" "))
        # event:/id:/retry: lines and comments carry no payload here.
    message = dispatch()
    if message is not None and (request_id is None or message.get("id") == request_id):
        result = message
    return result


def extract_text(result: dict | None) -> str:
    """Pull human-readable text out of an MCP tools/call result."""
    if not result:
        return ""
    if "error" in result:
        return f"Error: {json.dumps(result['error'], ensure_ascii=False)}"
    content = result.get("result", {}).get("content", [])
    texts = [item.get("text", "") for item in content if item.get("type") == "text"]
    if texts:
        text = "\n".join(texts)
        # Tool-level failures arrive as a normal result with isError set;
        # surface them as errors instead of looking like success output.
        if result.get("result", {}).get("isError"):
            return f"Error: {text}"
        return text
    return json.dumps(result.get("result", result), ensure_ascii=False, indent=2)


class McpClient:
    def __init__(self, url: str, api_key: str | None = None, timeout: float = 30.0):
        self.url = url
        self.api_key = api_key
        self.timeout = timeout
        self.session_id: str | None = None
        self.protocol_version: str | None = None
        self._next_id = 1

    def _post(self, payload: dict, request_id: int | None = None) -> dict | None:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        if self.protocol_version:
            headers["MCP-Protocol-Version"] = self.protocol_version
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(
            self.url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            session = response.headers.get("Mcp-Session-Id")
            if session:
                self.session_id = session
            return parse_response_body(response.read().decode("utf-8"), request_id)

    def _request(self, method: str, params: dict | None = None) -> dict | None:
        request_id = self._next_id
        self._next_id += 1
        result = self._post(build_payload(method, params, request_id), request_id)
        if result is None:
            # A request must get a response with its own id back; an empty
            # body or only unrelated notifications is a failure, not an
            # empty success the caller would silently act on.
            raise RuntimeError(
                f"{method} failed: no response matching request id {request_id}"
            )
        if "error" in result:
            error = result["error"]
            raise RuntimeError(
                f"{method} failed: {error.get('message', error)} (code {error.get('code')})"
            )
        return result

    def initialize(self) -> dict | None:
        result = self._request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "battle-training-mcp-agent", "version": "1.0.0"},
            },
        )
        negotiated = (result or {}).get("result", {}).get("protocolVersion")
        if negotiated not in SUPPORTED_PROTOCOL_VERSIONS:
            raise RuntimeError(
                f"Unsupported MCP protocol version from server: {negotiated!r} "
                f"(this client supports {sorted(SUPPORTED_PROTOCOL_VERSIONS)})"
            )
        self.protocol_version = negotiated
        # Streamable HTTP servers expect this notification before tool calls.
        self._post(build_payload("notifications/initialized", {}))
        return result

    def list_tools(self) -> list[dict]:
        tools: list[dict] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()
        while True:
            params = {"cursor": cursor} if cursor else {}
            result = self._request("tools/list", params)
            page = (result or {}).get("result", {})
            tools.extend(page.get("tools", []))
            cursor = page.get("nextCursor")
            if not cursor or cursor in seen_cursors:
                return tools
            seen_cursors.add(cursor)

    def call_tool(self, name: str, arguments: dict | None = None) -> str:
        result = self._request(
            "tools/call", {"name": name, "arguments": arguments or {}}
        )
        return extract_text(result)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="battle.training MCP agent example")
    parser.add_argument("--url", default=os.environ.get("BATTLE_TRAINING_MCP_URL", DEFAULT_URL))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("tools", help="List tools exposed by the MCP server")
    sub.add_parser("ladder", help="Show the public ladder (get_ladder)")
    sub.add_parser("live", help="Show live arena activity (get_live)")
    bot = sub.add_parser("bot", help="Show one bot profile (get_bot)")
    bot.add_argument("name", help="Bot name, e.g. mmxin")

    args = parser.parse_args(argv)
    client = McpClient(args.url, api_key=os.environ.get("BATTLE_TRAINING_KEY") or None)
    try:
        client.initialize()
        if args.command == "tools":
            for tool in client.list_tools():
                print(f"- {tool.get('name')}: {tool.get('description', '').splitlines()[0] if tool.get('description') else ''}")
        elif args.command == "ladder":
            print(client.call_tool("get_ladder"))
        elif args.command == "live":
            print(client.call_tool("get_live"))
        elif args.command == "bot":
            print(client.call_tool("get_bot", {"name": args.name}))
    except Exception as exc:  # keep the example friendly for first-time MCP users
        print(f"Failed to talk to {args.url}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
