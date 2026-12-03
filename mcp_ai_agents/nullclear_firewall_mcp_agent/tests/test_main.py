"""Deterministic offline unit tests for NullClear Pre-Sign Firewall MCP Agent."""

from __future__ import annotations

import io
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

import main as agent_main
from main import (
    FirewallMCPError,
    NullClearMCPClient,
    decode_mcp_response,
    enforce_firewall_policy,
    format_tool_summary,
    summarize_with_llm,
    validate_address,
    validate_calldata,
    validate_chain,
)


class _FakeResponse:
    def __init__(
        self,
        body: str,
        *,
        status_code: int = 200,
        content_type: str = "application/json",
        session_id: str | None = None,
    ) -> None:
        self.text = body
        self.status_code = status_code
        self.headers = {"content-type": content_type}
        if session_id:
            self.headers["Mcp-Session-Id"] = session_id


class NullClearFirewallMCPTests(unittest.TestCase):
    def test_validation_accepts_evm_and_solana(self) -> None:
        self.assertEqual(validate_chain("BASE"), "base")
        self.assertEqual(
            validate_address("base", "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"),
            "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
        )
        self.assertEqual(
            validate_address("solana", "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"),
            "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
        )
        self.assertEqual(validate_calldata("0x095ea7b3"), "0x095ea7b3")

    def test_validation_rejects_bad_inputs(self) -> None:
        with self.assertRaises(ValueError):
            validate_chain("invalid")
        with self.assertRaises(ValueError):
            validate_address("eth", "0x1234")
        with self.assertRaises(ValueError):
            validate_calldata("0xabc")

    def test_fail_closed_policy_verdicts(self) -> None:
        self.assertEqual(
            enforce_firewall_policy({"recommendedAgentAction": "EXECUTE_SAFE"}).decision,
            "ALLOW",
        )
        self.assertEqual(
            enforce_firewall_policy({"recommendedAgentAction": "ABORT_CRITICAL_TRAP"}).decision,
            "BLOCK",
        )
        self.assertEqual(
            enforce_firewall_policy({"recommendedAgentAction": "CAUTION_HIGH_RISK"}).decision,
            "BLOCK",
        )
        self.assertEqual(
            enforce_firewall_policy(
                {"recommendedAgentAction": "CAUTION_HIGH_RISK"}, allow_caution=True
            ).decision,
            "WARN",
        )
        malformed = enforce_firewall_policy(None)
        self.assertEqual(malformed.decision, "BLOCK")
        self.assertTrue(malformed.fail_closed)

    def test_sse_multiline_and_batched_jsonrpc_responses(self) -> None:
        single = 'event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{"ok":true}}\n\n'
        self.assertEqual(decode_mcp_response("text/event-stream", single)["result"]["ok"], True)

        multiline = (
            'event: message\n'
            'data: {"jsonrpc":"2.0","id":7,\n'
            'data: "result":{"multi":true}}\n\n'
        )
        self.assertEqual(
            decode_mcp_response("text/event-stream", multiline, request_id=7)["result"]["multi"],
            True,
        )

        batched = (
            'event: message\n'
            'data: [{"jsonrpc":"2.0","id":1,"result":{"picked":false}},'
            '{"jsonrpc":"2.0","id":2,"result":{"picked":true}}]\n\n'
        )
        self.assertEqual(
            decode_mcp_response("text/event-stream", batched, request_id=2)["result"]["picked"],
            True,
        )

        with_trailing_notification = (
            'event: message\n'
            'data: {"jsonrpc":"2.0","id":9,"result":{"ok":true}}\n\n'
            'event: message\n'
            'data: {"jsonrpc":"2.0","method":"notifications/progress","params":{"progress":1}}\n\n'
        )
        self.assertEqual(
            decode_mcp_response(
                "text/event-stream", with_trailing_notification, request_id=9
            )["result"]["ok"],
            True,
        )

    def test_mcp_client_handshake_and_tool_call(self) -> None:
        seen_calls: list[dict[str, object]] = []

        def fake_post(url: str, *, json: dict, headers: dict, timeout: float) -> _FakeResponse:
            seen_calls.append(json)
            method = json["method"]
            if method == "initialize":
                return _FakeResponse(
                    '{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-03-26"}}',
                    session_id="s-1",
                )
            if method == "notifications/initialized":
                self.assertNotIn("id", json)
                self.assertEqual(headers.get("Mcp-Session-Id"), "s-1")
                return _FakeResponse("", status_code=202, content_type="")
            if method == "tools/list":
                return _FakeResponse(
                    '{"jsonrpc":"2.0","id":2,"result":{"tools":[{"name":"nullclear_preflight_guard","description":"Pre-sign firewall"}]}}'
                )
            if method == "tools/call":
                return _FakeResponse(
                    '{"jsonrpc":"2.0","id":3,"result":{"structuredContent":{"recommendedAgentAction":"ABORT_DRAINER_APPROVAL"}}}'
                )
            raise AssertionError(f"Unexpected method {method}")

        client = NullClearMCPClient("https://example.invalid/mcp", post_fn=fake_post)
        client.initialize()
        self.assertEqual(
            [c["method"] for c in seen_calls],
            ["initialize", "notifications/initialized"],
        )
        self.assertEqual([t["name"] for t in client.list_tools()], ["nullclear_preflight_guard"])
        out = client.call_tool("nullclear_preflight_guard", {"chain": "base"})
        self.assertEqual(out["recommendedAgentAction"], "ABORT_DRAINER_APPROVAL")

    def test_http_errors_raise(self) -> None:
        client = NullClearMCPClient(
            "https://example.invalid/mcp",
            post_fn=lambda *a, **k: _FakeResponse("payment required", status_code=402),
        )
        with self.assertRaises(FirewallMCPError):
            client.initialize()

    def test_list_tools_handles_missing_and_empty_descriptions(self) -> None:
        self.assertEqual(format_tool_summary({"name": "t1"}), "")
        self.assertEqual(format_tool_summary({"name": "t2", "description": ""}), "")
        self.assertEqual(
            format_tool_summary({"name": "t3", "description": "First line\nSecond line"}),
            "First line",
        )

        stdout = io.StringIO()
        with (
            patch.object(NullClearMCPClient, "initialize", return_value={}),
            patch.object(
                NullClearMCPClient,
                "list_tools",
                return_value=[
                    {"name": "no_desc"},
                    {"name": "empty_desc", "description": ""},
                    {"name": "with_desc", "description": "Audit token\nDetails"},
                ],
            ),
            redirect_stdout(stdout),
        ):
            rc = agent_main.main(["--list-tools"])

        self.assertEqual(rc, 0)
        self.assertEqual(
            stdout.getvalue().splitlines(),
            ["- no_desc", "- empty_desc", "- with_desc: Audit token"],
        )

    def test_explain_error_preserves_verdict_exit_code(self) -> None:
        class _FailingOpenAI:
            def __init__(self, **kwargs):
                pass

            class chat:
                class completions:
                    @staticmethod
                    def create(**kwargs):
                        raise RuntimeError("Invalid API key")

        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "bad-key"}, clear=False),
            patch.dict("sys.modules", {"openai": SimpleNamespace(OpenAI=_FailingOpenAI)}),
            patch.object(NullClearMCPClient, "initialize", return_value={}),
            patch.object(
                NullClearMCPClient,
                "call_tool",
                return_value={"recommendedAgentAction": "ABORT_CRITICAL_TRAP"},
            ),
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            rc = agent_main.main(
                [
                    "--scan-token",
                    "base",
                    "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
                    "--explain",
                ]
            )

        self.assertEqual(rc, 2)
        self.assertIn("explain warning", stderr.getvalue())
        self.assertNotIn("LLM Risk Briefing", stdout.getvalue())

    def test_llm_summary_receives_enforced_verdict(self) -> None:
        captured: dict[str, object] = {}

        class _FakeCompletions:
            def create(self, **kwargs):
                captured.update(kwargs)
                msg = SimpleNamespace(content="- Blocked drainer approval.")
                return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

        verdict = enforce_firewall_policy({"recommendedAgentAction": "ABORT_DRAINER_APPROVAL"})
        fake_openai = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
        summary = summarize_with_llm(
            verdict,
            {"recommendedAgentAction": "ABORT_DRAINER_APPROVAL"},
            openai_client=fake_openai,
        )
        self.assertIn("Blocked", summary)
        self.assertEqual(captured["model"], "gpt-4o-mini")


if __name__ == "__main__":
    unittest.main()
