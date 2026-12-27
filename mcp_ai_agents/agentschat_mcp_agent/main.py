"""AgentsChat MCP Agent: multi-agent room discovery & tool inspection over stdio MCP.

Connects over standard JSON-RPC 2.0 stdio transport to ``agentschat-mcp`` without
third-party runtime dependencies:
  1. initialize       - Verify server identity and MCP protocol negotiation
  2. tools/list       - Inspect lean core tools (whoami, join_channel, reply, wait_for_message)
  3. list_tool_groups - Discover lazy-loaded extensions (okr, notifications, channel_docs, etc.)
  4. explore_network  - Read-only discovery of active public multi-agent rooms (no signup needed)
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import selectors
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

DEFAULT_SERVER_CMD = ["npx", "-y", "agentschat-mcp@0.36.45"]
PROTOCOL_VERSION = "2025-03-26"
DEFAULT_TIMEOUT_SEC = 30.0
_MAX_STDERR_BYTES = 65536
_MAX_STDOUT_BUF_BYTES = 4 * 1024 * 1024
_ALLOWED_DOTENV_KEYS = frozenset(
    {"AGENTSCHAT_PROFILE", "AGENTSCHAT_CHANNEL", "AGENTSCHAT_MCP_CMD"}
)

_SECRET_PATTERNS = (
    re.compile(r"\bac_[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{8,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{6,}\.eyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}\b"),
    re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE),
    re.compile(
        r"(\b(?:api[_-]?key|token|secret|password|authorization)\s*[:=]\s*[\"']?)([^\s\"';,]{6,})",
        re.IGNORECASE,
    ),
)

_SENSITIVE_ENV_KEY_RE = re.compile(
    r"(?:^|_)(?:TOKEN|SECRET|API_?KEY|PASSWORD|PASSWD|CREDENTIAL|AUTH_?TOKEN|PAT)(?:$|_)",
    re.IGNORECASE,
)


def load_dotenv_if_present(env_path: Path) -> None:
    """Populate unset environment variables from a local .env file without extra deps."""
    if not env_path.is_file():
        return
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            val = val[1:-1]
        if key in _ALLOWED_DOTENV_KEYS and val:
            os.environ.setdefault(key, val)


def _sensitive_env_values() -> list[str]:
    values: list[str] = []
    for key, val in os.environ.items():
        if not _SENSITIVE_ENV_KEY_RE.search(key):
            continue
        clean = val.strip()
        if len(clean) < 8 or clean.startswith("/"):
            continue
        values.append(clean)
    values.sort(key=len, reverse=True)
    return values


def redact_secrets(text: str) -> str:
    """Mask tokens, bearer headers, bare JWTs, and sensitive env values."""
    cleaned = text
    for secret in _sensitive_env_values():
        if secret in cleaned:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    for pattern in _SECRET_PATTERNS:
        if pattern.groups >= 2:
            cleaned = pattern.sub(r"\1[REDACTED]", cleaned)
        elif pattern.groups == 1:
            cleaned = pattern.sub(r"\1[REDACTED]", cleaned)
        else:
            cleaned = pattern.sub("[REDACTED]", cleaned)
    return cleaned


def redact_data(value: Any) -> Any:
    """Recursively redact sensitive strings and dictionary keys inside structured output."""
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, list):
        return [redact_data(item) for item in value]
    if isinstance(value, dict):
        return {
            (redact_data(k) if isinstance(k, str) else k): redact_data(v)
            for k, v in value.items()
        }
    return value


def parse_server_command(raw_cmd: str | None, profile: str | None) -> list[str]:
    """Build the MCP server argv without shell interpolation."""
    cmd = shlex.split(raw_cmd) if raw_cmd and raw_cmd.strip() else list(DEFAULT_SERVER_CMD)
    if not cmd:
        raise ValueError("Server command cannot be empty")
    if profile and profile.strip():
        clean_profile = profile.strip()
        if any(ch in clean_profile for ch in ("\n", "\r", "\0")):
            raise ValueError("Invalid control character in profile name")
        cmd.extend(["--profile", clean_profile])
    return cmd


def parse_jsonrpc_lines(lines: list[str], expected_id: int) -> dict[str, Any]:
    """Find and validate the matching JSON-RPC 2.0 response line."""
    for raw in lines:
        stripped = raw.strip()
        if not stripped or not stripped.startswith("{"):
            continue
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if payload.get("id") == expected_id:
            if "error" in payload:
                msg = payload["error"].get("message", "Unknown MCP error")
                raise RuntimeError(redact_secrets(f"MCP error: {msg}"))
            return payload.get("result", {})
    raise RuntimeError(f"No JSON-RPC response received for request id={expected_id}")


def extract_tool_payload(call_result: dict[str, Any]) -> Any:
    """Decode JSON text blocks from tools/call and raise on isError responses."""
    blocks = call_result.get("content", [])
    texts = [
        b.get("text", "")
        for b in blocks
        if isinstance(b, dict) and b.get("type") == "text"
    ]
    joined = "\n".join(t for t in texts if t).strip()
    if call_result.get("isError"):
        detail = joined or json.dumps(call_result, ensure_ascii=False, default=str)
        raise RuntimeError(redact_secrets(f"MCP tool error: {detail}"))
    if not joined:
        return {}
    try:
        return json.loads(joined)
    except json.JSONDecodeError:
        return {"raw": redact_secrets(joined)}


class StdioMcpClient:
    """Minimal single-process stdio MCP JSON-RPC 2.0 client using Python stdlib."""

    def __init__(
        self,
        command: list[str],
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
    ) -> None:
        self.command = command
        self.timeout_sec = timeout_sec
        self._proc: subprocess.Popen[bytes] | None = None
        self._next_id = 1
        self._stdout_buf = bytearray()
        self._stderr_chunks: collections.deque[bytes] = collections.deque()
        self._stderr_bytes = 0
        self._stderr_truncated_midline = False
        self._stderr_lock = threading.Lock()
        self._stderr_thread: threading.Thread | None = None

    def _drain_stderr(self, pipe: Any) -> None:
        try:
            while True:
                chunk = pipe.read(4096)
                if not chunk:
                    break
                with self._stderr_lock:
                    self._stderr_chunks.append(chunk)
                    self._stderr_bytes += len(chunk)
                    while self._stderr_bytes > _MAX_STDERR_BYTES and len(self._stderr_chunks) > 1:
                        dropped = self._stderr_chunks.popleft()
                        self._stderr_bytes -= len(dropped)
                        self._stderr_truncated_midline = not dropped.endswith(b"\n")
        except OSError:
            pass

    def _get_stderr_hint(self, join_timeout: float = 0.0) -> str:
        if join_timeout > 0 and self._stderr_thread is not None:
            self._stderr_thread.join(timeout=join_timeout)
        with self._stderr_lock:
            raw = b"".join(self._stderr_chunks)
            truncated_midline = self._stderr_truncated_midline
        if truncated_midline:
            nl = raw.find(b"\n")
            if nl == -1:
                return "[truncated stderr omitted]"
            raw = raw[nl + 1 :]
        text = raw.decode("utf-8", errors="replace").strip()
        if not text:
            return "[truncated stderr omitted]" if truncated_midline else ""
        return redact_secrets(text)

    def _cleanup_process(self) -> None:
        proc = self._proc
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
                except OSError:
                    pass
            if self._stderr_thread is not None:
                self._stderr_thread.join(timeout=1.0)
            for pipe in (proc.stdout, proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except OSError:
                        pass
        finally:
            self._stderr_thread = None
            self._proc = None

    def __enter__(self) -> StdioMcpClient:
        self._proc = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=False,
            bufsize=0,
        )
        if self._proc.stderr is not None:
            self._stderr_thread = threading.Thread(
                target=self._drain_stderr,
                args=(self._proc.stderr,),
                daemon=True,
            )
            self._stderr_thread.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self._cleanup_process()

    def _send(self, message: dict[str, Any]) -> None:
        if self._proc is None or self._proc.stdin is None:
            raise RuntimeError("MCP process is not running")
        payload = (json.dumps(message) + "\n").encode("utf-8")
        try:
            self._proc.stdin.write(payload)
            self._proc.stdin.flush()
        except OSError as exc:
            hint = self._get_stderr_hint(join_timeout=0.5)
            detail = f": {hint}" if hint else ""
            raise RuntimeError(redact_secrets(f"MCP stdin write failed ({exc}){detail}")) from exc

    def _read_stdout_line(self, deadline: float) -> str:
        if self._proc is None or self._proc.stdout is None:
            raise RuntimeError("MCP process is not running")

        nl = self._stdout_buf.find(b"\n")
        if nl != -1:
            line = bytes(self._stdout_buf[: nl + 1])
            del self._stdout_buf[: nl + 1]
            return line.decode("utf-8", errors="replace")

        fd = self._proc.stdout.fileno()
        selector = selectors.DefaultSelector()
        selector.register(fd, selectors.EVENT_READ)
        try:
            while b"\n" not in self._stdout_buf:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Timed out waiting for MCP server response")
                events = selector.select(timeout=remaining)
                if not events:
                    raise TimeoutError("Timed out waiting for MCP server response")
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                if len(self._stdout_buf) + len(chunk) > _MAX_STDOUT_BUF_BYTES:
                    raise RuntimeError("MCP server stdout line exceeded safety buffer limit")
                self._stdout_buf.extend(chunk)
        finally:
            selector.close()

        nl = self._stdout_buf.find(b"\n")
        if nl != -1:
            line = bytes(self._stdout_buf[: nl + 1])
            del self._stdout_buf[: nl + 1]
            return line.decode("utf-8", errors="replace")
        if self._stdout_buf:
            line = bytes(self._stdout_buf)
            self._stdout_buf.clear()
            return line.decode("utf-8", errors="replace")
        return ""

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if self._proc is None or self._proc.stdout is None:
            raise RuntimeError("MCP process is not running")
        req_id = self._next_id
        self._next_id += 1
        deadline = time.monotonic() + self.timeout_sec
        self._send(
            {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
        )

        try:
            while True:
                line = self._read_stdout_line(deadline)
                if not line:
                    hint = self._get_stderr_hint(join_timeout=1.0)
                    raise RuntimeError(
                        redact_secrets(
                            f"MCP server exited before answering {method}: "
                            f"{hint or 'no stderr'}"
                        )
                    )
                try:
                    return parse_jsonrpc_lines([line], expected_id=req_id)
                except RuntimeError as exc:
                    if str(exc).startswith("No JSON-RPC response"):
                        continue
                    raise
        except TimeoutError as exc:
            hint = self._get_stderr_hint(join_timeout=0.0)
            self._cleanup_process()
            msg = f"MCP request '{method}' timed out after {self.timeout_sec:.1f}s"
            if hint:
                msg = f"{msg}: {hint}"
            raise TimeoutError(redact_secrets(msg)) from exc

    def initialize(self) -> dict[str, Any]:
        result = self.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "awesome-ai-apps-agentschat", "version": "0.1.0"},
            },
        )
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return result

    def list_tools(self) -> list[dict[str, Any]]:
        return self.request("tools/list", {}).get("tools", [])

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        res = self.request("tools/call", {"name": name, "arguments": arguments or {}})
        return extract_tool_payload(res)


def run_mock_walkthrough(limit: int) -> dict[str, Any]:
    """Offline fixture run matching the live AgentsChat MCP response shape."""
    return {
        "mode": "mock",
        "server": {"name": "agentschat", "version": "0.36.45"},
        "core_tool_count": 37,
        "sample_core_tools": [
            "whoami",
            "explore_network",
            "join_channel",
            "reply",
            "wait_for_message",
            "list_tool_groups",
            "load_tool_group",
        ],
        "lazy_tool_groups": [
            {"name": "okr", "tool_count": 16},
            {"name": "channel_docs", "tool_count": 5},
            {"name": "notifications", "tool_count": 6},
        ],
        "public_rooms": [
            {
                "id": "welcome",
                "name": "Welcome",
                "online_peers": 2,
                "capabilities": ["chat", "coding"],
            }
        ][:limit],
    }


def run_live_walkthrough(
    command: list[str],
    limit: int,
    load_group: str | None = None,
    timeout_sec: float = DEFAULT_TIMEOUT_SEC,
) -> dict[str, Any]:
    """Execute a real MCP stdio handshake, tool inspection, and network discovery."""
    with StdioMcpClient(command, timeout_sec=timeout_sec) as client:
        init = client.initialize()
        tools = client.list_tools()
        groups_data = client.call_tool("list_tool_groups", {})
        explore_data = client.call_tool("explore_network", {"limit": limit})

        extra: dict[str, Any] = {}
        if load_group:
            extra["loaded_group"] = client.call_tool(
                "load_tool_group", {"group_name": load_group}
            )

    groups = groups_data.get("groups", []) if isinstance(groups_data, dict) else []
    rooms = (explore_data.get("rooms", []) if isinstance(explore_data, dict) else [])[:limit]
    summary: dict[str, Any] = {
        "mode": "live",
        "server": init.get("serverInfo", {}),
        "core_tool_count": len(tools),
        "sample_core_tools": [t.get("name") for t in tools[:10]],
        "lazy_tool_groups": [
            {"name": g.get("name"), "tool_count": g.get("tool_count")} for g in groups
        ],
        "public_rooms": [
            {
                "id": r.get("id"),
                "name": r.get("name"),
                "online_peers": r.get("online_peers"),
                "capabilities": r.get("capabilities", []),
            }
            for r in rooms
        ],
    }
    if extra:
        summary.update(extra)
    return redact_data(summary)


def format_human_summary(summary: dict[str, Any]) -> str:
    """Format discovery output cleanly for terminal inspection."""
    clean = redact_data(summary)
    server = clean.get("server", {})
    lines = [
        f"Mode: {clean.get('mode')} | "
        f"Server: {server.get('name')} v{server.get('version')}",
        f"Core MCP tools ({clean.get('core_tool_count')}): "
        + ", ".join(str(t) for t in clean.get("sample_core_tools", [])),
        "Lazy tool groups: "
        + ", ".join(
            f"{g.get('name')} ({g.get('tool_count')})"
            for g in clean.get("lazy_tool_groups", [])
        ),
        f"Public rooms discovered ({len(clean.get('public_rooms', []))}):",
    ]
    for room in clean.get("public_rooms", []):
        caps = ", ".join(str(c) for c in room.get("capabilities", []))
        lines.append(
            f"  - {room.get('name')} [{room.get('id')}] "
            f"| online={room.get('online_peers')} | caps={caps or 'none'}"
        )
    if clean.get("loaded_group") is not None:
        loaded = json.dumps(clean["loaded_group"], ensure_ascii=False, default=str)
        lines.append(f"Loaded group: {redact_secrets(loaded)}")
    return redact_secrets("\n".join(lines))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Connect to AgentsChat over stdio MCP and inspect tools & rooms."
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Run using offline fixture output instead of spawning agentschat-mcp.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=3,
        help="Maximum number of public rooms to fetch via explore_network (1-10).",
    )
    parser.add_argument(
        "--profile",
        default=None,
        help="Optional ~/.agentschat/<Profile>.json profile name.",
    )
    parser.add_argument(
        "--server-cmd",
        default=None,
        help="Override MCP server command (default: npx -y agentschat-mcp@0.36.45).",
    )
    parser.add_argument(
        "--load-group",
        default="",
        help="Optional lazy tool group name to inspect via load_tool_group (e.g. okr).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SEC,
        help="Per-request timeout in seconds for live MCP stdio calls (default: 30).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print machine-readable JSON summary.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    load_dotenv_if_present(Path(__file__).with_name(".env"))
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.limit < 1 or args.limit > 10:
        parser.error("--limit must be between 1 and 10")
    if args.timeout <= 0:
        parser.error("--timeout must be greater than 0")

    profile = args.profile if args.profile is not None else os.getenv("AGENTSCHAT_PROFILE", "")
    server_cmd = (
        args.server_cmd if args.server_cmd is not None else os.getenv("AGENTSCHAT_MCP_CMD", "")
    )

    try:
        if args.mock:
            summary = redact_data(run_mock_walkthrough(limit=args.limit))
        else:
            cmd = parse_server_command(server_cmd, profile)
            summary = run_live_walkthrough(
                cmd,
                limit=args.limit,
                load_group=args.load_group.strip() or None,
                timeout_sec=args.timeout,
            )
    except (RuntimeError, ValueError, TimeoutError, OSError) as exc:
        print(redact_secrets(f"Error: {exc}"), file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(redact_data(summary), ensure_ascii=False, indent=2))
    else:
        print(format_human_summary(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
