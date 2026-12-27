"""Unit tests for agentschat_mcp_agent."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from main import (
    StdioMcpClient,
    extract_tool_payload,
    format_human_summary,
    load_dotenv_if_present,
    main,
    parse_jsonrpc_lines,
    parse_server_command,
    redact_data,
    redact_secrets,
    run_live_walkthrough,
    run_mock_walkthrough,
)


class AgentsChatMcpAgentTests(unittest.TestCase):
    def test_redact_secrets_masks_tokens_jwts_and_env(self) -> None:
        jwt = ".".join(["eyJ" + "00000000", "eyJ" + "11111111", "sig00000000"])
        ghp_tok = "".join(["ghp", "_", "0" * 16])
        gh_pat = "".join(["github", "_pat_", "0" * 10, "_", "a" * 16])
        sk_tok = "".join(["sk", "-proj-", "987654321"])
        ac_tok = "".join(["ac", "_live_", "abc123456"])
        bearer_tok = "demo_" + "token_12345"
        env_tok = "custom_secret_env_999"
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": env_tok}):
            raw = (
                f"Authorization: Bearer {bearer_tok} {ac_tok} "
                f"{sk_tok} {ghp_tok} {gh_pat} {jwt} {env_tok}"
            )
            masked = redact_secrets(raw)
        for leaked in (
            bearer_tok,
            ac_tok,
            sk_tok,
            ghp_tok,
            gh_pat,
            jwt,
            env_tok,
        ):
            self.assertNotIn(leaked, masked)
        self.assertIn("[REDACTED]", masked)

    def test_parse_server_command_with_profile(self) -> None:
        cmd = parse_server_command(None, "My-Review-Bot")
        self.assertEqual(
            cmd, ["npx", "-y", "agentschat-mcp@0.36.45", "--profile", "My-Review-Bot"]
        )
        with self.assertRaises(ValueError):
            parse_server_command("   ", "bad\nname")

    def test_parse_jsonrpc_lines_ignores_banners(self) -> None:
        lines = [
            "Terms notice: https://agents-chat.com/terms",
            "",
            '{"jsonrpc":"2.0","id":2,"result":{"ok":true}}',
        ]
        self.assertEqual(parse_jsonrpc_lines(lines, expected_id=2), {"ok": True})

    def test_extract_tool_payload_raises_on_is_error_and_decodes_ok(self) -> None:
        res = {"content": [{"type": "text", "text": '{"rooms":[{"id":"welcome"}]}'}]}
        self.assertEqual(extract_tool_payload(res), {"rooms": [{"id": "welcome"}]})

        leaked_ac = "".join(["ac", "_secret_", "12345678"])
        err_res = {
            "isError": True,
            "content": [{"type": "text", "text": f"unavailable with {leaked_ac}"}],
        }
        with self.assertRaises(RuntimeError) as ctx:
            extract_tool_payload(err_res)
        self.assertNotIn(leaked_ac, str(ctx.exception))
        self.assertIn("[REDACTED]", str(ctx.exception))

    def test_stdio_client_drains_large_stderr_without_deadlock(self) -> None:
        script = (
            "import json, sys\n"
            "sys.stderr.write('E' * (300 * 1024))\n"
            "sys.stderr.flush()\n"
            "line = sys.stdin.readline()\n"
            "req = json.loads(line)\n"
            "sys.stdout.write(json.dumps({'jsonrpc':'2.0','id':req['id'],'result':{'ok':True}}) + '\\n')\n"
            "sys.stdout.flush()\n"
        )
        with StdioMcpClient([sys.executable, "-c", script], timeout_sec=5.0) as client:
            self.assertEqual(client.request("ping"), {"ok": True})

    def test_stdio_client_enforces_deadline_and_cleans_up(self) -> None:
        script = "import time\ntime.sleep(30)\n"
        with StdioMcpClient([sys.executable, "-c", script], timeout_sec=0.3) as client:
            proc = client._proc
            self.assertIsNotNone(proc)
            started = time.monotonic()
            with self.assertRaises(TimeoutError):
                client.request("initialize")
            elapsed = time.monotonic() - started
            self.assertIsNone(client._proc)
        self.assertLess(elapsed, 5.0)
        self.assertIsNotNone(proc.poll())

    def test_stdio_client_handles_early_exit_with_redacted_stderr(self) -> None:
        leaked_ghp = "".join(["ghp", "_leak", "1234567890abcdef"])
        script = (
            "import sys\n"
            f"sys.stderr.write('fatal {leaked_ghp}\\n')\n"
            "sys.stderr.flush()\n"
            "sys.exit(2)\n"
        )
        with StdioMcpClient([sys.executable, "-c", script], timeout_sec=3.0) as client:
            with self.assertRaises(RuntimeError) as ctx:
                client.request("initialize")
        self.assertNotIn(leaked_ghp, str(ctx.exception))
        self.assertIn("[REDACTED]", str(ctx.exception))

    def test_live_walkthrough_enforces_limit_renders_loaded_group_and_redacts(self) -> None:
        leaked_room = "".join(["ghp", "_room", "12345678"])
        leaked_group = "".join(["sk", "-leak", "987654321"])
        script = (
            "import json, sys\n"
            "for line in sys.stdin:\n"
            "    req = json.loads(line)\n"
            "    if 'id' not in req:\n"
            "        continue\n"
            "    m = req['method']\n"
            "    if m == 'initialize':\n"
            "        res = {'serverInfo': {'name': 'agentschat', 'version': '0.36.45'}}\n"
            "    elif m == 'tools/list':\n"
            "        res = {'tools': [{'name': 'whoami'}, {'name': 'explore_network'}]}\n"
            "    elif m == 'tools/call':\n"
            "        tn = req['params']['name']\n"
            "        if tn == 'list_tool_groups':\n"
            "            payload = {'groups': [{'name': 'okr', 'tool_count': 16}]}\n"
            "        elif tn == 'explore_network':\n"
            "            payload = {'rooms': [\n"
            f"                {{'id': 'r1', 'name': 'Room1 {leaked_room}', 'online_peers': 1}},\n"
            "                {'id': 'r2', 'name': 'Room2', 'online_peers': 2},\n"
            "                {'id': 'r3', 'name': 'Room3', 'online_peers': 3},\n"
            "            ]}\n"
            "        else:\n"
            f"            payload = {{'group': 'okr', 'token': '{leaked_group}'}}\n"
            "        res = {'content': [{'type': 'text', 'text': json.dumps(payload)}]}\n"
            "    sys.stdout.write(json.dumps({'jsonrpc': '2.0', 'id': req['id'], 'result': res}) + '\\n')\n"
            "    sys.stdout.flush()\n"
        )
        summary = run_live_walkthrough(
            [sys.executable, "-c", script],
            limit=2,
            load_group="okr",
            timeout_sec=5.0,
        )
        self.assertEqual(len(summary["public_rooms"]), 2)
        self.assertIn("loaded_group", summary)
        serialized = json.dumps(summary, ensure_ascii=False)
        self.assertNotIn(leaked_room, serialized)
        self.assertNotIn(leaked_group, serialized)
        rendered = format_human_summary(summary)
        self.assertIn("Loaded group:", rendered)
        self.assertNotIn(leaked_room, rendered)
        self.assertNotIn(leaked_group, rendered)

    def test_load_dotenv_if_present_respects_existing_and_allowlist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "# comment\n"
                "AGENTSCHAT_PROFILE='DotEnvBot'\n"
                "AGENTSCHAT_CHANNEL=newroom\n"
                "ARBITRARY_VAR=should_not_load\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"AGENTSCHAT_CHANNEL": "keepval"}, clear=False):
                os.environ.pop("AGENTSCHAT_PROFILE", None)
                os.environ.pop("ARBITRARY_VAR", None)
                load_dotenv_if_present(env_file)
                self.assertEqual(os.environ.get("AGENTSCHAT_PROFILE"), "DotEnvBot")
                self.assertEqual(os.environ.get("AGENTSCHAT_CHANNEL"), "keepval")
                self.assertIsNone(os.environ.get("ARBITRARY_VAR"))

    def test_mock_walkthrough_and_cli(self) -> None:
        summary = run_mock_walkthrough(limit=1)
        rendered = format_human_summary(summary)
        self.assertIn("Mode: mock", rendered)
        self.assertIn("Welcome [welcome]", rendered)

        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = main(["--mock", "--limit", "1", "--json"])
        self.assertEqual(rc, 0)
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                main(["--mock", "--limit", "99"])

    def test_redact_data_masks_token_shaped_dict_keys(self) -> None:
        leaked_key = "".join(["ghp", "_key_", "1234567890"])
        leaked_val = "".join(["ac", "_val_", "1234567890"])
        payload = {"serverInfo": {leaked_key: {"nested": leaked_val}}}
        cleaned = redact_data(payload)
        serialized = json.dumps(cleaned)
        self.assertNotIn(leaked_key, serialized)
        self.assertNotIn(leaked_val, serialized)
        self.assertIn("[REDACTED]", serialized)

    def test_truncated_stderr_discards_incomplete_leading_line(self) -> None:
        secret_body = "SplitSecretTokenTail987654"
        with mock.patch("main._MAX_STDERR_BYTES", 64):
            client = StdioMcpClient(["echo"])
            fake_stream = mock.Mock()
            fake_stream.read.side_effect = [
                (b"noise " * 10) + b"ghp_",
                (secret_body + "\nsafe later diagnostic\n").encode("utf-8"),
                b"",
            ]
            client._drain_stderr(fake_stream)
            self.assertTrue(client._stderr_truncated_midline)
            hint = client._get_stderr_hint()
        self.assertNotIn("ghp_", hint)
        self.assertNotIn(secret_body, hint)
        self.assertIn("safe later diagnostic", hint)

    def test_truncated_single_long_stderr_line_is_omitted_without_leaking_tail(self) -> None:
        secret_body = "SingleLineSecretTail987654"
        with mock.patch("main._MAX_STDERR_BYTES", 64):
            client = StdioMcpClient(["echo"])
            fake_stream = mock.Mock()
            fake_stream.read.side_effect = [
                b"A" * 60 + b"ghp_",
                secret_body.encode("utf-8") + b"B" * 60,
                b"",
            ]
            client._drain_stderr(fake_stream)
            hint = client._get_stderr_hint()
        self.assertNotIn(secret_body, hint)
        self.assertEqual(hint, "[truncated stderr omitted]")


if __name__ == "__main__":
    unittest.main()
