from __future__ import annotations

import importlib
import socket
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

PROJECT_DIR = Path(__file__).resolve().parents[1]


def _load_project_modules() -> tuple[ModuleType, ModuleType]:
    if str(PROJECT_DIR) not in sys.path:
        sys.path.insert(0, str(PROJECT_DIR))
    return importlib.import_module("guard"), importlib.import_module("main")


guard, agent_main = _load_project_modules()


@pytest.fixture(autouse=True)
def _block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def _deny(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError(
            "Offline unit tests must not perform real DNS or socket I/O."
        )

    monkeypatch.setattr(socket, "getaddrinfo", _deny)
    monkeypatch.setattr(socket, "create_connection", _deny)


@pytest.mark.parametrize(
    ("url", "allow_local"),
    [
        ("https://api.battle.training/mcp", False),
        ("https://api.battle.training:443/mcp", False),
        ("http://127.0.0.1:8080/mcp", True),
        ("http://localhost:3000/mcp", True),
        ("https://[::1]:8443/mcp", True),
    ],
)
def test_validate_mcp_url_accepts_safe_urls(url: str, allow_local: bool) -> None:
    assert guard.validate_mcp_url(url, allow_insecure_local=allow_local) == url


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "http://api.battle.training/mcp",
        "ftp://api.battle.training/mcp",
        "https://user:pass@api.battle.training/mcp",
        "https://api.battle.training/mcp#frag",
        "https://api.battle.training/mcp\n",
        "https://api.battle.training\\mcp",
        "https://127.0.0.1/mcp",
        "https://169.254.169.254/latest/meta-data",
        "https://[::ffff:127.0.0.1]/mcp",
        "https://0x7f000001/mcp",
        "https://0177.0.0.1/mcp",
        "https://localhost/mcp",
        "https://service.internal/mcp",
        "https://printer.local/mcp",
        "https://intranet/mcp",
    ],
)
def test_validate_mcp_url_rejects_unsafe_urls(bad_url: str) -> None:
    with pytest.raises(ValueError):
        guard.validate_mcp_url(bad_url)


@pytest.mark.parametrize(
    "resolved_ips",
    [
        ["127.0.0.1"],
        ["10.0.0.5"],
        ["169.254.169.254"],
        ["192.168.1.1"],
        ["::1"],
        ["fc00::1"],
        ["::ffff:127.0.0.1"],
        ["93.184.216.34", "10.0.0.1"],
        [],
    ],
)
def test_resolve_and_verify_public_host_rejects_non_public_dns(
    resolved_ips: list[str],
) -> None:
    with pytest.raises(ValueError):
        guard.resolve_and_verify_public_host(
            "https://api.battle.training/mcp",
            resolver=lambda _h, _p: resolved_ips,
        )


def test_resolve_and_verify_public_host_accepts_global_ips() -> None:
    ips = guard.resolve_and_verify_public_host(
        "https://api.battle.training/mcp",
        resolver=lambda _h, _p: ["104.21.10.20", "2606:4700::1"],
    )
    assert ips == ("104.21.10.20", "2606:4700::1")


def test_partition_arena_tools_enforces_least_privilege() -> None:
    discovered = [*sorted(guard.ALL_KNOWN_TOOLS), "unexpected_remote_exec"]

    keyless = guard.partition_arena_tools(discovered)
    assert set(keyless.enabled) == guard.PUBLIC_READ_TOOLS
    assert keyless.disabled_auth_read == ("whoami",)
    assert set(keyless.disabled_write) == guard.WRITE_TOOLS
    assert keyless.permanently_excluded == ("set_payout_wallet",)
    assert keyless.unrecognized == ("unexpected_remote_exec",)
    assert keyless.payout_wallet_blocked is True

    keyed_ro = guard.partition_arena_tools(discovered, api_key="secret")
    assert set(keyed_ro.enabled) == guard.PUBLIC_READ_TOOLS | {"whoami"}
    assert keyed_ro.write_enabled == ()
    assert keyed_ro.payout_wallet_blocked is True

    keyed_rw = guard.partition_arena_tools(
        discovered, api_key="secret", enable_write_tools=True
    )
    assert set(keyed_rw.write_enabled) == guard.WRITE_TOOLS
    assert "set_payout_wallet" not in keyed_rw.enabled
    assert "unexpected_remote_exec" not in keyed_rw.enabled
    assert keyed_rw.payout_wallet_blocked is True

    no_key_rw = guard.partition_arena_tools(discovered, enable_write_tools=True)
    assert no_key_rw.write_enabled == ()


def test_strip_inline_key_from_schema_is_non_mutating() -> None:
    original = {
        "type": "object",
        "properties": {"key": {"type": "string"}, "theater": {"type": "string"}},
        "required": ["key", "theater"],
    }
    cleaned = guard.strip_inline_key_from_schema(original)
    assert "key" not in cleaned["properties"]
    assert cleaned["required"] == ["theater"]
    assert "key" in original["properties"]
    assert "key" in original["required"]


@pytest.mark.parametrize(
    ("source", "theater", "expect_ok", "expect_warning"),
    [
        ("function tick(state) { return { throttle: 1 }; }", "armor", True, False),
        ("globalThis.tick = (state) => ({ throttle: 1 });", "space", True, False),
        (
            (
                '// fetch("https://evil.test")\nconst msg = "eval(1)";\n'
                "const tpl = `process.exit(1)`;\n"
                "function tick(state) { return {}; }"
            ),
            "air",
            True,
            False,
        ),
        (
            "function tick(state) { return { speed: state.terrainSpeed }; }",
            "armor",
            True,
            True,
        ),
        ("", "armor", False, False),
        ("const helper = () => 1;", "armor", False, False),
        (
            "function tick(s) { return fetch('https://evil.test'); }",
            "armor",
            False,
            False,
        ),
        ("function tick(s) { return eval('1+1'); }", "sub", False, False),
        (
            "function tick(s) { return new Function('return 1')(); }",
            "air",
            False,
            False,
        ),
        ("function tick(s) { " + "a" * 262_200 + " }", "armor", False, False),
    ],
)
def test_validate_controller_js(
    source: str,
    theater: str,
    expect_ok: bool,
    expect_warning: bool,
) -> None:
    res = guard.validate_controller_js(source, theater=theater)
    assert res.ok is expect_ok
    assert bool(res.warnings) is expect_warning


@pytest.mark.asyncio
async def test_guarded_arena_client_blocks_wallet_inline_key_and_unverified_uploads() -> (
    None
):
    calls: list[tuple[str, dict[str, Any]]] = []

    class FakeSession:
        async def list_tools(self) -> Any:
            tools = [
                SimpleNamespace(
                    name=name,
                    description=f"Tool {name}",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "key": {"type": "string"},
                            "code": {"type": "string"},
                        },
                        "required": ["key"],
                    },
                )
                for name in sorted(guard.ALL_KNOWN_TOOLS)
            ]
            return SimpleNamespace(tools=tools)

        async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
            calls.append((name, arguments))
            return SimpleNamespace(content=[SimpleNamespace(text="ok")])

    gate = guard.ControllerUploadGate()
    client = guard.GuardedArenaClient(
        FakeSession(),
        api_key="test-token",
        enable_write_tools=True,
        upload_gate=gate,
    )
    partition = await client.discover_tools()
    assert partition.payout_wallet_blocked is True
    assert all(
        "key" not in meta["inputSchema"]["properties"]
        for meta in client.sanitized_tools.values()
    )

    with pytest.raises(PermissionError):
        await client.call_tool("set_payout_wallet", {"wallet": "0x0"})

    with pytest.raises(PermissionError):
        await client.call_tool("get_started", {"key": "inline-secret"})

    valid_js = "function tick(state) { return { throttle: 1 }; }"
    with pytest.raises(PermissionError):
        await client.call_tool("upload_version", {"code": valid_js})

    gate.approve(valid_js, theater="armor")
    await client.call_tool("upload_version", {"code": valid_js})
    assert calls == [("upload_version", {"code": valid_js})]


@pytest.mark.asyncio
@pytest.mark.parametrize("theater", ["armor", "sub", "air", "space"])
async def test_probe_arena_offline_all_theaters(
    monkeypatch: pytest.MonkeyPatch, theater: str
) -> None:
    class FakeSession:
        async def list_tools(self) -> Any:
            return SimpleNamespace(
                tools=[
                    SimpleNamespace(
                        name=name,
                        description="",
                        inputSchema={
                            "type": "object",
                            "properties": {"key": {"type": "string"}},
                        },
                    )
                    for name in sorted(guard.ALL_KNOWN_TOOLS)
                ]
            )

        async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
            assert "key" not in arguments
            return SimpleNamespace(
                content=[
                    SimpleNamespace(
                        text=f"```js\n// starter {theater}\nfunction tick(s) {{ return {{}}; }}\n```"
                    )
                ]
            )

    @asynccontextmanager
    async def fake_open_mcp_session(**_kwargs: Any) -> AsyncGenerator[Any, None]:
        yield FakeSession()

    monkeypatch.setattr(agent_main, "open_mcp_session", fake_open_mcp_session)
    summary = await agent_main.probe_arena(validate_starter=theater)
    assert summary["total_tools"] == 21
    assert summary["enabled_count"] == 12
    assert summary["payout_wallet_blocked"] is True
    assert summary["key_param_exposed"] is False
    assert summary["unrecognized"] == []
    assert summary["starter_validation"]["ok"] is True


def test_summarize_with_llm_returns_none_without_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("NEBIUS_API_KEY", raising=False)
    assert agent_main.summarize_with_llm("rules text", theater="armor") is None
