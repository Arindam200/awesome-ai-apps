"""Fail-closed Streamable HTTP MCP transport, SSRF, tool-partition, and JS controller guard.

Designed for connecting to ``https://api.battle.training/mcp`` over Streamable HTTP
with strict least-privilege defaults:

- Public HTTPS URL validation + DNS-resolution SSRF protection (blocks raw IPs,
  ambiguous IPv4 encodings, credentials, fragments, backslashes, control chars,
  local suffixes, and non-global DNS answers; loopback requires explicit opt-in).
- Hardened async HTTP client (``verify=True``, ``follow_redirects=False``, explicit
  timeouts, ``trust_env=False`` by default, optional Bearer auth header).
- Fail-closed tool allowlisting:
  - 12 public read-only tools enabled by default (no API key required).
  - ``whoami`` enabled only when ``BATTLE_TRAINING_API_KEY`` is configured.
  - 7 non-financial write tools gated behind both API key and ``--enable-write-tools``.
  - ``set_payout_wallet`` and any unrecognized remote tools permanently excluded.
  - Inline ``key`` properties stripped from schemas and refused at runtime.
- Comment/string/template-literal-aware JavaScript controller preflight validator
  and SHA-256 upload gate for ``upload_version``.
"""

from __future__ import annotations

import copy
import hashlib
import inspect
import ipaddress
import re
import socket
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

DEFAULT_MCP_URL = "https://api.battle.training/mcp"
MAX_CONTROLLER_BYTES = 262_144
VALID_THEATERS: frozenset[str] = frozenset({"armor", "sub", "air", "space"})

PUBLIC_READ_TOOLS: frozenset[str] = frozenset(
    {
        "get_started",
        "controller_api",
        "get_starter",
        "get_starter_sub",
        "get_rules",
        "get_bot",
        "get_ladder",
        "list_matches",
        "get_match",
        "list_ladders",
        "get_cup",
        "get_live",
    }
)

AUTHENTICATED_READ_TOOLS: frozenset[str] = frozenset({"whoami"})

WRITE_TOOLS: frozenset[str] = frozenset(
    {
        "create_account",
        "create_bot",
        "set_bot_x",
        "set_operator_x",
        "upload_version",
        "enrol_ladder",
        "scrimmage",
    }
)

PERMANENTLY_EXCLUDED_TOOLS: frozenset[str] = frozenset({"set_payout_wallet"})

ALL_KNOWN_TOOLS: frozenset[str] = (
    PUBLIC_READ_TOOLS
    | AUTHENTICATED_READ_TOOLS
    | WRITE_TOOLS
    | PERMANENTLY_EXCLUDED_TOOLS
)

_LOOPBACK_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1"})
_DISALLOWED_HOST_SUFFIXES: tuple[str, ...] = (
    ".localhost",
    ".local",
    ".localdomain",
    ".internal",
    ".home.arpa",
    ".lan",
)
_DNS_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_CONTROL_OR_SPACE_RE = re.compile(r"[\x00-\x20\x7f]")
_AMBIGUOUS_IPV4_LABEL_RE = re.compile(r"^(?:0x[0-9a-f]+|0[0-7]+|\d+)$", re.IGNORECASE)
_CODE_FENCE_RE = re.compile(
    r"```(?:js|javascript)?\s*\n(.*?)```", re.DOTALL | re.IGNORECASE
)

_TICK_DECLARATION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bfunction\s+tick\s*\("),
    re.compile(r"\b(?:const|let|var)\s+tick\s*="),
    re.compile(r"\bglobalThis\.tick\s*="),
    re.compile(
        r"(?:^|[;,{\s])tick\s*=\s*(?:async\s+)?(?:function\b|\(|[A-Za-z_$][\w$]*\s*=>)"
    ),
    re.compile(
        r"(?:^|[,{\s])tick\s*:\s*(?:async\s+)?(?:function\b|\(|[A-Za-z_$][\w$]*\s*=>)"
    ),
    re.compile(r"(?:^|[;{\s])(?:async\s+)?tick\s*\([^)]*\)\s*\{"),
)

_FORBIDDEN_HOST_APIS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("fetch", re.compile(r"\bfetch\s*\(")),
    ("XMLHttpRequest", re.compile(r"\bXMLHttpRequest\b")),
    ("WebSocket", re.compile(r"\bWebSocket\b")),
    ("require", re.compile(r"\brequire\s*\(")),
    ("dynamic import", re.compile(r"\bimport\s*\(")),
    ("process", re.compile(r"\bprocess\s*\.")),
    ("eval", re.compile(r"\beval\s*\(")),
    ("Function constructor", re.compile(r"\bnew\s+Function\b|\bFunction\s*\(")),
    ("window", re.compile(r"\bwindow\s*\.")),
    ("document", re.compile(r"\bdocument\s*\.")),
    ("child_process", re.compile(r"\bchild_process\b")),
    ("setTimeout", re.compile(r"\bsetTimeout\s*\(")),
    ("setInterval", re.compile(r"\bsetInterval\s*\(")),
)

AddressResolver = Callable[[str, int], Sequence[str]]


@dataclass(frozen=True)
class ToolPartition:
    """Fail-closed partition of remote MCP tools by privilege level."""

    enabled: tuple[str, ...]
    read_only_enabled: tuple[str, ...]
    write_enabled: tuple[str, ...]
    disabled_write: tuple[str, ...]
    disabled_auth_read: tuple[str, ...]
    permanently_excluded: tuple[str, ...]
    unrecognized: tuple[str, ...]

    @property
    def payout_wallet_blocked(self) -> bool:
        return "set_payout_wallet" not in self.enabled


@dataclass(frozen=True)
class ControllerValidationResult:
    """Result of local JavaScript controller preflight validation."""

    ok: bool
    sha256: str
    byte_length: int
    errors: tuple[str, ...]
    warnings: tuple[str, ...]


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    labels = host.split(".")
    return bool(labels) and all(
        _AMBIGUOUS_IPV4_LABEL_RE.fullmatch(label) for label in labels
    )


def _is_global_ip(address: str) -> bool:
    try:
        ip_obj = ipaddress.ip_address(address)
    except ValueError:
        return False
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        return _is_global_ip(str(ip_obj.ipv4_mapped))
    return (
        ip_obj.is_global
        and not ip_obj.is_private
        and not ip_obj.is_loopback
        and not ip_obj.is_link_local
        and not ip_obj.is_multicast
        and not ip_obj.is_reserved
        and not ip_obj.is_unspecified
    )


def validate_mcp_url(url: str, *, allow_insecure_local: bool = False) -> str:
    """Validate an MCP endpoint URL fail-closed against SSRF and URL smuggling."""
    if not isinstance(url, str) or not url:
        raise ValueError("MCP URL must be a non-empty string.")
    if _CONTROL_OR_SPACE_RE.search(url) or "\\" in url:
        raise ValueError(
            "MCP URL must not contain whitespace, control characters, or backslashes."
        )

    parsed = urlsplit(url)
    scheme = parsed.scheme.lower()
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("MCP URL must not include embedded credentials.")
    if parsed.fragment:
        raise ValueError("MCP URL must not include a fragment.")

    raw_host = parsed.hostname
    if not raw_host:
        raise ValueError("MCP URL must include a hostname.")
    host = raw_host.rstrip(".").lower()

    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("MCP URL port is invalid.") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("MCP URL port must be between 1 and 65535.")

    if allow_insecure_local and host in _LOOPBACK_HOSTS:
        if scheme not in {"http", "https"}:
            raise ValueError("Loopback MCP URL must use http:// or https://.")
        return url

    if scheme != "https":
        raise ValueError(
            "MCP URL must use https:// (pass --allow-insecure-local for loopback testing)."
        )
    if host in _LOOPBACK_HOSTS or any(
        host.endswith(sfx) for sfx in _DISALLOWED_HOST_SUFFIXES
    ):
        raise ValueError(f"Refusing local/internal MCP hostname: {host!r}.")
    if _is_ip_literal(host):
        raise ValueError(f"Refusing raw IP literal MCP host: {host!r}.")

    labels = host.split(".")
    if len(labels) < 2 or not all(_DNS_LABEL_RE.fullmatch(label) for label in labels):
        raise ValueError(f"MCP URL hostname is not a valid public DNS name: {host!r}.")
    return url


def _default_address_resolver(host: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and isinstance(sockaddr[0], str):
            addresses.append(sockaddr[0])
    return sorted(set(addresses))


def resolve_and_verify_public_host(
    url: str,
    *,
    allow_insecure_local: bool = False,
    resolver: AddressResolver | None = None,
) -> tuple[str, ...]:
    """Resolve and verify all DNS answers are globally routable public IPs."""
    validated = validate_mcp_url(url, allow_insecure_local=allow_insecure_local)
    parsed = urlsplit(validated)
    host = (parsed.hostname or "").rstrip(".").lower()
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)

    if allow_insecure_local and host in _LOOPBACK_HOSTS:
        return (host,)

    lookup = resolver or _default_address_resolver
    try:
        addresses = tuple(lookup(host, port))
    except OSError as exc:
        raise ValueError(f"DNS resolution failed for MCP host {host!r}: {exc}") from exc
    if not addresses:
        raise ValueError(f"DNS resolution returned no addresses for MCP host {host!r}.")

    unsafe = [addr for addr in addresses if not _is_global_ip(addr)]
    if unsafe:
        raise ValueError(
            f"Refusing non-public DNS address(es) for MCP host {host!r}: {', '.join(unsafe)}."
        )
    return addresses


def partition_arena_tools(
    discovered_names: Sequence[str],
    *,
    api_key: str | None = None,
    enable_write_tools: bool = False,
) -> ToolPartition:
    """Partition discovered MCP tool names into explicit least-privilege tiers."""
    has_key = bool(api_key and api_key.strip())
    allow_writes = has_key and enable_write_tools

    read_only_enabled: list[str] = []
    write_enabled: list[str] = []
    disabled_write: list[str] = []
    disabled_auth_read: list[str] = []
    permanently_excluded: list[str] = []
    unrecognized: list[str] = []

    for name in sorted(set(discovered_names)):
        if name in PERMANENTLY_EXCLUDED_TOOLS:
            permanently_excluded.append(name)
        elif name in PUBLIC_READ_TOOLS:
            read_only_enabled.append(name)
        elif name in AUTHENTICATED_READ_TOOLS:
            if has_key:
                read_only_enabled.append(name)
            else:
                disabled_auth_read.append(name)
        elif name in WRITE_TOOLS:
            if allow_writes:
                write_enabled.append(name)
            else:
                disabled_write.append(name)
        else:
            unrecognized.append(name)

    enabled = tuple(sorted([*read_only_enabled, *write_enabled]))
    return ToolPartition(
        enabled=enabled,
        read_only_enabled=tuple(sorted(read_only_enabled)),
        write_enabled=tuple(sorted(write_enabled)),
        disabled_write=tuple(sorted(disabled_write)),
        disabled_auth_read=tuple(sorted(disabled_auth_read)),
        permanently_excluded=tuple(sorted(permanently_excluded)),
        unrecognized=tuple(sorted(unrecognized)),
    )


def strip_inline_key_from_schema(schema: Mapping[str, Any] | None) -> dict[str, Any]:
    """Return a deep copy of a JSON schema with any inline ``key`` parameter removed."""
    cleaned: dict[str, Any] = copy.deepcopy(dict(schema)) if schema else {}
    properties = cleaned.get("properties")
    if isinstance(properties, dict):
        properties.pop("key", None)
    required = cleaned.get("required")
    if isinstance(required, list):
        cleaned["required"] = [item for item in required if item != "key"]
    return cleaned


def strip_js_comments_and_strings(source: str) -> str:
    """Replace JS comments, quoted strings, and template literals with spaces."""
    out: list[str] = []
    i = 0
    n = len(source)
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            out.append("  ")
            i += 2
            while i < n and source[i] != "\n":
                out.append(" ")
                i += 1
        elif ch == "/" and nxt == "*":
            out.append("  ")
            i += 2
            while i + 1 < n and not (source[i] == "*" and source[i + 1] == "/"):
                out.append("\n" if source[i] == "\n" else " ")
                i += 1
            if i + 1 < n:
                out.append("  ")
                i += 2
        elif ch in {"'", '"', "`"}:
            quote = ch
            out.append(" ")
            i += 1
            while i < n:
                cur = source[i]
                if cur == "\\" and i + 1 < n:
                    out.append("  ")
                    i += 2
                    continue
                if cur == quote:
                    out.append(" ")
                    i += 1
                    break
                out.append("\n" if cur == "\n" else " ")
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def extract_controller_code(text: str) -> str:
    """Extract JavaScript source from a fenced code block or return raw text."""
    match = _CODE_FENCE_RE.search(text)
    if match:
        return match.group(1).strip()
    return text.strip()


def validate_controller_js(
    source: str,
    *,
    theater: str = "armor",
) -> ControllerValidationResult:
    """Run local preflight checks on a battle.training JavaScript controller."""
    if theater not in VALID_THEATERS:
        raise ValueError(
            f"Unknown theater {theater!r}; expected one of {sorted(VALID_THEATERS)}."
        )
    encoded = source.encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    errors: list[str] = []
    warnings: list[str] = []

    if not source.strip():
        errors.append("Controller source is empty.")
    if len(encoded) > MAX_CONTROLLER_BYTES:
        errors.append(
            f"Controller exceeds {MAX_CONTROLLER_BYTES:,} byte limit ({len(encoded):,} bytes)."
        )

    sanitized = strip_js_comments_and_strings(source)
    if not any(pattern.search(sanitized) for pattern in _TICK_DECLARATION_PATTERNS):
        errors.append("Controller must define a tick(...) entry point.")

    for api_name, pattern in _FORBIDDEN_HOST_APIS:
        if pattern.search(sanitized):
            errors.append(f"Controller references forbidden host API: {api_name}.")

    if theater == "armor" and "terrainSpeed" in sanitized:
        warnings.append(
            "Season 3 Armor note: verify terrainSpeed usage against current controller_api docs."
        )

    return ControllerValidationResult(
        ok=not errors,
        sha256=digest,
        byte_length=len(encoded),
        errors=tuple(errors),
        warnings=tuple(warnings),
    )


class ControllerUploadGate:
    """Tracks pre-validated controller SHA-256 digests required before upload_version."""

    def __init__(self) -> None:
        self._approved: dict[str, ControllerValidationResult] = {}

    def approve(
        self, source: str, *, theater: str = "armor"
    ) -> ControllerValidationResult:
        result = validate_controller_js(source, theater=theater)
        if not result.ok:
            raise ValueError(
                f"Controller failed preflight validation: {'; '.join(result.errors)}"
            )
        self._approved[result.sha256] = result
        return result

    def verify_upload(self, source: str) -> str:
        digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
        if digest not in self._approved:
            raise PermissionError(
                "Refusing upload_version: controller source has not passed local "
                "ControllerUploadGate preflight validation."
            )
        return digest


def _is_mcp_v2() -> bool:
    import mcp.client.streamable_http as streamable_mod

    return hasattr(streamable_mod, "streamable_http_client")


def build_http_client(
    api_key: str | None = None,
    *,
    trust_env: bool = False,
    timeout_seconds: float = 30.0,
    read_timeout_seconds: float = 60.0,
) -> Any:
    """Construct a hardened async HTTP client matching the installed MCP SDK version."""
    headers = {"Accept": "application/json, text/event-stream"}
    if api_key and api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"

    if _is_mcp_v2():
        import httpx2 as http_mod
    else:
        import httpx as http_mod

    timeout = http_mod.Timeout(
        connect=min(10.0, timeout_seconds),
        read=read_timeout_seconds,
        write=timeout_seconds,
        pool=timeout_seconds,
    )
    return http_mod.AsyncClient(
        headers=headers,
        timeout=timeout,
        verify=True,
        follow_redirects=False,
        trust_env=trust_env,
    )


@asynccontextmanager
async def open_mcp_session(
    url: str = DEFAULT_MCP_URL,
    *,
    api_key: str | None = None,
    allow_insecure_local: bool = False,
    trust_env: bool = False,
    resolver: AddressResolver | None = None,
) -> AsyncGenerator[Any, None]:
    """Open a validated, fail-closed Streamable HTTP MCP ClientSession."""
    import mcp.client.streamable_http as streamable_mod
    from mcp import ClientSession

    validated_url = validate_mcp_url(url, allow_insecure_local=allow_insecure_local)
    if not trust_env:
        resolve_and_verify_public_host(
            validated_url,
            allow_insecure_local=allow_insecure_local,
            resolver=resolver,
        )

    client = build_http_client(api_key=api_key, trust_env=trust_env)
    async with client:
        if hasattr(streamable_mod, "streamable_http_client"):
            transport_cm = streamable_mod.streamable_http_client(
                validated_url,
                http_client=client,
            )
        else:
            legacy_fn = streamable_mod.__dict__["streamablehttp_client"]
            sig = inspect.signature(legacy_fn)
            if "http_client" in sig.parameters:
                transport_cm = legacy_fn(validated_url, http_client=client)
            else:
                transport_cm = legacy_fn(validated_url, headers=dict(client.headers))

        async with transport_cm as streams:
            read_stream, write_stream = streams[0], streams[1]
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                yield session


def extract_tool_text(result: Any) -> str:
    """Concatenate text content blocks from an MCP CallToolResult."""
    content = getattr(result, "content", None) or []
    parts = [
        getattr(item, "text", "") for item in content if getattr(item, "text", None)
    ]
    return "\n".join(parts)


class GuardedArenaClient:
    """Least-privilege wrapper around an initialized battle.training MCP ClientSession."""

    def __init__(
        self,
        session: Any,
        *,
        api_key: str | None = None,
        enable_write_tools: bool = False,
        upload_gate: ControllerUploadGate | None = None,
    ) -> None:
        self._session = session
        self._api_key = api_key
        self._enable_write_tools = enable_write_tools
        self._upload_gate = upload_gate or ControllerUploadGate()
        self._partition: ToolPartition | None = None
        self._sanitized_tools: dict[str, dict[str, Any]] = {}

    @property
    def partition(self) -> ToolPartition:
        if self._partition is None:
            raise RuntimeError("Call discover_tools() before reading partition.")
        return self._partition

    @property
    def sanitized_tools(self) -> dict[str, dict[str, Any]]:
        return copy.deepcopy(self._sanitized_tools)

    async def discover_tools(self) -> ToolPartition:
        response = await self._session.list_tools()
        tools = getattr(response, "tools", [])
        names = [tool.name for tool in tools]
        partition = partition_arena_tools(
            names,
            api_key=self._api_key,
            enable_write_tools=self._enable_write_tools,
        )
        enabled_set = set(partition.enabled)
        sanitized: dict[str, dict[str, Any]] = {}
        for tool in tools:
            if tool.name not in enabled_set:
                continue
            raw_schema = getattr(tool, "inputSchema", None) or getattr(
                tool, "input_schema", None
            )
            sanitized[tool.name] = {
                "name": tool.name,
                "description": getattr(tool, "description", "") or "",
                "inputSchema": strip_inline_key_from_schema(raw_schema),
            }
        self._partition = partition
        self._sanitized_tools = sanitized
        return partition

    async def call_tool(
        self,
        name: str,
        arguments: Mapping[str, Any] | None = None,
    ) -> Any:
        if self._partition is None:
            await self.discover_tools()
        assert self._partition is not None
        if name in PERMANENTLY_EXCLUDED_TOOLS:
            raise PermissionError(f"Tool {name!r} is permanently excluded by policy.")
        if name not in self._partition.enabled:
            raise PermissionError(
                f"Tool {name!r} is not enabled in the active allowlist."
            )
        args = dict(arguments or {})
        if "key" in args:
            raise PermissionError(
                "Refusing inline 'key' argument; supply credentials via Authorization Bearer header."
            )
        if name == "upload_version":
            code = args.get("code") or args.get("source")
            if not isinstance(code, str) or not code.strip():
                raise ValueError(
                    "upload_version requires validated controller source code."
                )
            self._upload_gate.verify_upload(code)
        return await self._session.call_tool(name, args)
