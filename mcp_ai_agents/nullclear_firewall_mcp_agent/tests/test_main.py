"""Deterministic offline unit tests for NullClear Pre-Sign Firewall MCP Agent."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from main import (
    FirewallMCPError,
    NullClearMCPClient,
    decode_mcp_response,
    enforce_firewall_policy,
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

    def test_mcp_client_sse_and_tool_call(self) -> None:
        sse = 'event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{"ok":true}}\n\n'
        self.assertEqual(decode_mcp_response("text/event-stream", sse)["result"]["ok"], True)

        def fake_post(url: str, *, json: dict, headers: dict, timeout: float) -> _FakeResponse:
            method = json["method"]
            if method == "initialize":
                return _FakeResponse(
                    '{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-03-26"}}',
                    session_id="s-1",
                )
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
