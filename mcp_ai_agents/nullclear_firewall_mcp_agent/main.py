"""NullClear Pre-Sign Firewall MCP Agent.

Connects to NullClear's hosted Streamable HTTP MCP server (`https://api.nullclear.dev/mcp`)
to discover security tools, run deterministic fail-closed pre-sign checks across 7 EVM &
Solana chains, and optionally generate a concise LLM risk summary.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

try:
    from dotenv import load_dotenv
except ImportError:

    def load_dotenv() -> bool:
        return False


try:
    import httpx
except ImportError:
    httpx = None  # type: ignore[assignment]


DEFAULT_MCP_URL = "https://api.nullclear.dev/mcp"
DEFAULT_MODEL = "gpt-4o-mini"
DEFAULT_TIMEOUT_SECONDS = 25.0
MAX_SUMMARY_CONTEXT_CHARS = 6_000

SUPPORTED_CHAINS = frozenset(
    {"base", "eth", "arbitrum", "optimism", "polygon", "bsc", "solana"}
)
EVM_ADDRESS_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
HEX_DATA_RE = re.compile(r"^0x(?:[a-fA-F0-9]{2})*$")
SOLANA_ADDRESS_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")

SAFE_ACTIONS = frozenset({"EXECUTE_SAFE"})
WARN_ACTIONS = frozenset({"CAUTION_HIGH_RISK"})
BLOCK_ACTIONS = frozenset(
    {"ABORT_CRITICAL_TRAP", "ABORT_DRAINER_APPROVAL", "ABORT_WILL_REVERT"}
)

BASE_USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"


class FirewallMCPError(RuntimeError):
    """Raised when an MCP transport or protocol error occurs."""


@dataclass(frozen=True)
class FirewallVerdict:
    """Deterministic fail-closed verdict derived from NullClear tool output."""

    decision: str  # "ALLOW" | "WARN" | "BLOCK"
    recommended_action: str
    reason: str
    fail_closed: bool = False


@dataclass
class _HTTPResult:
    status_code: int
    headers: dict[str, str]
    text: str


def validate_chain(chain: str) -> str:
    """Validate and normalize a supported chain identifier."""
    normalized = chain.strip().lower()
    if normalized not in SUPPORTED_CHAINS:
        raise ValueError(
            f"Unsupported chain {chain!r}; expected one of: {', '.join(sorted(SUPPORTED_CHAINS))}"
        )
    return normalized


def validate_address(chain: str, address: str) -> str:
    """Validate an EVM 0x address or Solana base58 address."""
    normalized = validate_chain(chain)
    cleaned = address.strip()
    if normalized == "solana":
        if not SOLANA_ADDRESS_RE.match(cleaned):
            raise ValueError(f"Invalid Solana address: {address!r}")
        return cleaned
    if not EVM_ADDRESS_RE.match(cleaned):
        raise ValueError(f"Invalid EVM address for {normalized}: {address!r}")
    return cleaned


def validate_calldata(calldata: str) -> str:
    """Validate 0x-prefixed even-length hexadecimal calldata."""
    cleaned = calldata.strip()
    if not HEX_DATA_RE.match(cleaned):
        raise ValueError("Calldata must be 0x-prefixed even-length hex.")
    return cleaned


def enforce_firewall_policy(
    report: dict[str, Any] | None,
    *,
    allow_caution: bool = False,
) -> FirewallVerdict:
    """Apply fail-closed enforcement to NullClear's recommendedAgentAction."""
    if not isinstance(report, dict):
        return FirewallVerdict(
            decision="BLOCK",
            recommended_action="ABORT_MALFORMED_REPORT",
            reason="Missing or non-JSON firewall report (fail-closed).",
            fail_closed=True,
        )

    action = str(report.get("recommendedAgentAction") or "").strip()
    if action in SAFE_ACTIONS:
        return FirewallVerdict(
            decision="ALLOW",
            recommended_action=action,
            reason="Pre-sign checks passed with no detected trap, drainer, or revert.",
        )
    if action in WARN_ACTIONS:
        if allow_caution:
            return FirewallVerdict(
                decision="WARN",
                recommended_action=action,
                reason="Elevated risk flagged (CAUTION_HIGH_RISK); allowed by --allow-caution.",
            )
        return FirewallVerdict(
            decision="BLOCK",
            recommended_action=action,
            reason="Elevated risk flagged (CAUTION_HIGH_RISK); blocked fail-closed.",
        )
    if action in BLOCK_ACTIONS:
        return FirewallVerdict(
            decision="BLOCK",
            recommended_action=action,
            reason=f"Critical on-chain risk detected ({action}); transaction blocked.",
        )
    return FirewallVerdict(
        decision="BLOCK",
        recommended_action=action or "ABORT_UNKNOWN_VERDICT",
        reason=f"Unrecognized verdict {action!r}; blocked fail-closed.",
        fail_closed=True,
    )


def _is_jsonrpc_response(item: Any) -> bool:
    """Return True if item is a JSON-RPC response envelope (contains result or error)."""
    return isinstance(item, dict) and ("result" in item or "error" in item)


def _select_jsonrpc_message(
    parsed: Any,
    request_id: int | str | None = None,
) -> dict[str, Any] | None:
    """Select a matching JSON-RPC response object from a single object or batch array."""
    if isinstance(parsed, dict):
        if not _is_jsonrpc_response(parsed):
            return None
        if request_id is None or parsed.get("id") == request_id:
            return parsed
        return None
    if isinstance(parsed, list):
        if request_id is not None:
            for item in parsed:
                if _is_jsonrpc_response(item) and item.get("id") == request_id:
                    return item
            return None
        for item in parsed:
            if _is_jsonrpc_response(item):
                return item
    return None


def decode_mcp_response(
    content_type: str,
    body_text: str,
    *,
    request_id: int | str | None = None,
) -> dict[str, Any]:
    """Decode either direct JSON or text/event-stream MCP JSON-RPC responses."""
    if "text/event-stream" in (content_type or "").lower():
        latest: dict[str, Any] | None = None
        event_data: list[str] = []

        def _flush_event() -> None:
            nonlocal latest
            if not event_data:
                return
            raw = "\n".join(event_data).strip()
            event_data.clear()
            if not raw or raw == "[DONE]":
                return
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                return
            selected = _select_jsonrpc_message(parsed, request_id)
            if selected is not None:
                latest = selected

        for line in body_text.splitlines():
            if line == "":
                _flush_event()
                continue
            if line.startswith("data:"):
                value = line[len("data:") :]
                if value.startswith(" "):
                    value = value[1:]
                event_data.append(value)
        _flush_event()

        if latest is None:
            raise FirewallMCPError("SSE stream did not include a JSON-RPC payload.")
        return latest

    try:
        parsed = json.loads(body_text)
    except json.JSONDecodeError as exc:
        raise FirewallMCPError(f"Invalid JSON from MCP server: {exc}") from exc
    selected = _select_jsonrpc_message(parsed, request_id)
    if selected is None:
        raise FirewallMCPError("Expected JSON-RPC response object from MCP server.")
    return selected


def extract_tool_result(result: dict[str, Any]) -> Any:
    """Extract structuredContent or decoded JSON text from an MCP tools/call result."""
    if result.get("structuredContent") is not None:
        return result["structuredContent"]
    content = result.get("content")
    if isinstance(content, list):
        chunks = [
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        joined = "\n".join(c for c in chunks if c).strip()
        if joined:
            try:
                return json.loads(joined)
            except json.JSONDecodeError:
                return joined
    return result


def _stdlib_post(
    url: str,
    *,
    payload: dict[str, Any],
    headers: dict[str, str],
    timeout: float,
) -> _HTTPResult:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return _HTTPResult(
                status_code=resp.status,
                headers={k.lower(): v for k, v in resp.headers.items()},
                text=resp.read().decode("utf-8", errors="replace"),
            )
    except urllib.error.HTTPError as exc:
        return _HTTPResult(
            status_code=exc.code,
            headers={k.lower(): v for k, v in exc.headers.items()},
            text=exc.read().decode("utf-8", errors="replace"),
        )
    except urllib.error.URLError as exc:
        raise FirewallMCPError(f"Network error contacting {url}: {exc}") from exc


class NullClearMCPClient:
    """Streamable HTTP JSON-RPC 2.0 client for NullClear's MCP server."""

    def __init__(
        self,
        server_url: str = DEFAULT_MCP_URL,
        *,
        api_key: str | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        post_fn: Callable[..., Any] | None = None,
    ) -> None:
        self.server_url = server_url
        self.api_key = (api_key or "").strip() or None
        self.timeout_seconds = timeout_seconds
        self._post_fn = post_fn
        self._req_id = 0
        self._session_id: str | None = None

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "nullclear-firewall-mcp-agent/0.1.0",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _post(self, payload: dict[str, Any]) -> Any:
        if self._post_fn is not None:
            return self._post_fn(
                self.server_url,
                json=payload,
                headers=self._headers(),
                timeout=self.timeout_seconds,
            )
        if httpx is not None:
            try:
                with httpx.Client(timeout=self.timeout_seconds) as client:
                    return client.post(
                        self.server_url, json=payload, headers=self._headers()
                    )
            except httpx.HTTPError as exc:
                raise FirewallMCPError(
                    f"Network error contacting {self.server_url}: {exc}"
                ) from exc
        return _stdlib_post(
            self.server_url,
            payload=payload,
            headers=self._headers(),
            timeout=self.timeout_seconds,
        )

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        """Send an ID-less JSON-RPC 2.0 notification (accepts HTTP 202 empty body)."""
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params

        resp = self._post(payload)
        if resp.status_code >= 400:
            raise FirewallMCPError(
                f"MCP HTTP {resp.status_code} on notification {method}: {resp.text[:300]}"
            )
        sid = resp.headers.get("mcp-session-id") or resp.headers.get("Mcp-Session-Id")
        if sid:
            self._session_id = sid

    def rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Send one JSON-RPC 2.0 request to the remote MCP endpoint."""
        self._req_id += 1
        req_id = self._req_id
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            payload["params"] = params

        resp = self._post(payload)

        if resp.status_code >= 400:
            raise FirewallMCPError(
                f"MCP HTTP {resp.status_code} on {method}: {resp.text[:300]}"
            )

        sid = resp.headers.get("mcp-session-id") or resp.headers.get("Mcp-Session-Id")
        if sid:
            self._session_id = sid

        decoded = decode_mcp_response(
            resp.headers.get("content-type", ""),
            resp.text,
            request_id=req_id,
        )
        if decoded.get("error"):
            raise FirewallMCPError(f"MCP error on {method}: {decoded['error']}")
        result = decoded.get("result")
        if not isinstance(result, dict):
            raise FirewallMCPError(f"Missing result payload on {method}.")
        return result

    def initialize(self) -> dict[str, Any]:
        """Run the MCP initialize handshake and send notifications/initialized."""
        result = self.rpc(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "nullclear-firewall-mcp-agent", "version": "0.1.0"},
            },
        )
        self.notify("notifications/initialized")
        return result

    def list_tools(self) -> list[dict[str, Any]]:
        """Discover all advertised MCP tools."""
        tools: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(20):
            result = self.rpc("tools/list", {"cursor": cursor} if cursor else {})
            batch = result.get("tools") or []
            if isinstance(batch, list):
                tools.extend(item for item in batch if isinstance(item, dict))
            cursor = result.get("nextCursor")
            if not cursor:
                break
        return tools

    def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        """Invoke a named MCP tool and return its decoded payload."""
        result = self.rpc("tools/call", {"name": name, "arguments": arguments})
        if result.get("isError"):
            raise FirewallMCPError(f"Tool {name!r} failed: {result}")
        return extract_tool_result(result)


def summarize_with_llm(
    verdict: FirewallVerdict,
    report: Any,
    *,
    openai_client: Any,
    model: str = DEFAULT_MODEL,
) -> str:
    """Use an OpenAI-compatible model to explain an already-enforced firewall verdict."""
    serialized = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)
    if len(serialized) > MAX_SUMMARY_CONTEXT_CHARS:
        serialized = serialized[:MAX_SUMMARY_CONTEXT_CHARS] + "\n... [truncated]"

    response = openai_client.chat.completions.create(
        model=model,
        messages=[
            {
                "role": "system",
                "content": (
                    "Summarize the deterministic Web3 firewall verdict below in 3 concise bullet "
                    "points. Never override or soften a BLOCK verdict."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Deterministic decision: {verdict.decision} "
                    f"({verdict.recommended_action}) — {verdict.reason}\n\n"
                    f"Raw MCP tool report:\n{serialized}"
                ),
            },
        ],
    )
    return (response.choices[0].message.content or "").strip()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="NullClear 7-chain Web3 pre-sign firewall agent over remote Streamable HTTP MCP."
    )
    parser.add_argument(
        "--server-url",
        default=os.getenv("NULLCLEAR_MCP_URL", DEFAULT_MCP_URL),
        help="Remote Streamable HTTP MCP endpoint URL.",
    )
    parser.add_argument(
        "--allow-caution",
        action="store_true",
        help="Treat CAUTION_HIGH_RISK as WARN instead of BLOCK.",
    )
    parser.add_argument(
        "--explain",
        action="store_true",
        help="Use OPENAI_API_KEY + OPENAI_MODEL to generate a concise natural-language summary.",
    )

    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--list-tools",
        action="store_true",
        help="Discover all advertised NullClear MCP tools (zero API keys required).",
    )
    mode.add_argument(
        "--scan-token",
        nargs=2,
        metavar=("CHAIN", "ADDRESS"),
        help="Scan a token on base|eth|arbitrum|optimism|polygon|bsc|solana.",
    )
    mode.add_argument(
        "--guard",
        metavar="CHAIN",
        help="Run 1-call pre-sign guard on calldata (requires --to and --data).",
    )
    mode.add_argument(
        "--walkthrough",
        action="store_true",
        help="Run a live zero-key MCP discovery + Base USDC token scan walkthrough.",
    )

    parser.add_argument("--to", help="Target contract address for --guard.")
    parser.add_argument("--data", help="0x-prefixed hex calldata for --guard.")
    parser.add_argument("--from-addr", dest="from_addr", help="Optional sender address for --guard.")
    parser.add_argument("--value", default="0", help="Optional wei value for --guard.")
    return parser


def format_tool_summary(tool: dict[str, Any]) -> str:
    """Return the first line of an MCP tool description, or an empty fallback."""
    lines = str(tool.get("description") or "").splitlines()
    return lines[0] if lines else ""


def _maybe_explain(verdict: FirewallVerdict, report: Any) -> None:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        print("\n[explain skipped: set OPENAI_API_KEY to enable LLM risk summaries]")
        return
    try:
        from openai import OpenAI

        base_url = os.getenv("OPENAI_BASE_URL", "").strip() or None
        model = os.getenv("OPENAI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
        client = OpenAI(api_key=api_key, base_url=base_url)
        summary = summarize_with_llm(verdict, report, openai_client=client, model=model)
    except Exception as exc:
        print(
            f"\n[explain warning: failed to generate LLM risk summary ({type(exc).__name__}): {exc}]",
            file=sys.stderr,
        )
        return
    print("\n--- LLM Risk Briefing ---")
    print(summary)


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = build_parser().parse_args(argv)
    client = NullClearMCPClient(
        args.server_url,
        api_key=os.getenv("NULLCLEAR_API_KEY"),
    )

    try:
        if args.list_tools:
            client.initialize()
            for tool in client.list_tools():
                summary = format_tool_summary(tool)
                if summary:
                    print(f"- {tool.get('name')}: {summary}")
                else:
                    print(f"- {tool.get('name')}")
            return 0

        if args.walkthrough or (not args.scan_token and not args.guard):
            client.initialize()
            tools = client.list_tools()
            print(f"[1/3] Discovered {len(tools)} live MCP tools from {args.server_url}")
            print(f"[2/3] Scanning Base USDC ({BASE_USDC}) via nullclear_scan_token...")
            report = client.call_tool(
                "nullclear_scan_token", {"chain": "base", "address": BASE_USDC}
            )
            verdict = enforce_firewall_policy(
                report if isinstance(report, dict) else None,
                allow_caution=args.allow_caution,
            )
            print(
                f"[3/3] Policy verdict: {verdict.decision} "
                f"({verdict.recommended_action}) — {verdict.reason}"
            )
            if args.explain:
                _maybe_explain(verdict, report)
            return 0 if verdict.decision != "BLOCK" else 2

        if args.scan_token:
            chain = validate_chain(args.scan_token[0])
            address = validate_address(chain, args.scan_token[1])
            client.initialize()
            report = client.call_tool(
                "nullclear_scan_token", {"chain": chain, "address": address}
            )
            verdict = enforce_firewall_policy(
                report if isinstance(report, dict) else None,
                allow_caution=args.allow_caution,
            )
            print(json.dumps({"verdict": verdict.__dict__, "report": report}, indent=2))
            if args.explain:
                _maybe_explain(verdict, report)
            return 0 if verdict.decision != "BLOCK" else 2

        if args.guard:
            if not args.to or not args.data:
                print("Error: --guard requires --to and --data.", file=sys.stderr)
                return 1
            chain = validate_chain(args.guard)
            payload: dict[str, Any] = {
                "chain": chain,
                "to": validate_address(chain, args.to),
                "data": validate_calldata(args.data),
                "value": args.value,
            }
            if args.from_addr:
                payload["from"] = validate_address(chain, args.from_addr)
            client.initialize()
            report = client.call_tool("nullclear_preflight_guard", payload)
            verdict = enforce_firewall_policy(
                report if isinstance(report, dict) else None,
                allow_caution=args.allow_caution,
            )
            print(json.dumps({"verdict": verdict.__dict__, "report": report}, indent=2))
            if args.explain:
                _maybe_explain(verdict, report)
            return 0 if verdict.decision != "BLOCK" else 2

        return 0
    except (ValueError, FirewallMCPError) as exc:
        print(f"Firewall error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
