"""Run the real Nebius client against an in-memory HTTP transport."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

import httpx2
from pydantic_ai import models

from main import KEY, OWNER, main
from worker.jobs import REVISION, Jobs


class NebiusTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "jobs.db"
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.jobs = Jobs(self.path)
        self.jobs.init()
        self.requests = []

    def command(self, command, *args):
        out, err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                main([command, str(self.path), *args])
        finally:
            self.assertNotIn("fixture-only", out.getvalue() + err.getvalue())
            self.assertNotIn("Traceback", err.getvalue())
        return json.loads(out.getvalue())

    def test_key_alone_never_enables_nebius(self):
        with self.assertRaisesRegex(SystemExit, "NEBIUS_API_KEY"):
            self.command("ask", "approve", "--nebius")
        os.environ["NEBIUS_API_KEY"] = "fixture-only"
        with models.override_allow_model_requests(False):
            result = self.command("ask", "reject")
        self.assertEqual(result["request_invoice_match"], {"state": "declined"})
        self.assertIsNone(self.jobs.read(OWNER, KEY))

    def mock_chat(self, *, fail_resume=False):
        if not find_spec("openai"):
            self.skipTest("uv sync --extra nebius")
        os.environ["NEBIUS_API_KEY"] = "fixture-only"

        def reply(request):
            self.requests.append(request)
            if len(self.requests) == 1:
                fn = {"name": "request_invoice_match", "arguments": "{}"}
                call = {"id": "call_1", "type": "function", "function": fn}
                message = {"role": "assistant", "tool_calls": [call]}
                reason = "tool_calls"
            elif fail_resume:
                return httpx2.Response(400, json={"error": {"message": "fixture-only"}})
            else:
                message = {"role": "assistant", "content": "fixture-only"}
                reason = "stop"
            choice = {"index": 0, "message": message, "finish_reason": reason}
            return httpx2.Response(
                200,
                json={
                    "id": "chatcmpl-demo",
                    "object": "chat.completion",
                    "created": 1,
                    "model": json.loads(request.content)["model"],
                    "choices": [choice],
                },
            )

        transport = httpx2.MockTransport(reply)
        self.enterContext(
            patch.object(
                httpx2.AsyncHTTPTransport,
                "handle_async_request",
                transport.handle_async_request,
            )
        )

    def check_chat(self, state):
        proposal, resume = [json.loads(r.content) for r in self.requests]
        for request in self.requests:
            self.assertEqual(request.method, "POST")
            self.assertEqual(
                str(request.url),
                "https://api.tokenfactory.nebius.com/v1/chat/completions",
            )
            self.assertEqual(request.headers["authorization"], "Bearer fixture-only")
            body = json.loads(request.content)
            self.assertEqual(body["model"], "Qwen/Qwen3-30B-A3B-Instruct-2507")
            sent = json.dumps([body["messages"], body["tools"]])
            for private in (
                str(self.path),
                KEY,
                REVISION,
                "fixture-only",
                "inputSha256",
            ):
                self.assertNotIn(private, sent)
        (tool,) = proposal["tools"]
        self.assertEqual(tool["function"]["name"], "request_invoice_match")
        self.assertEqual(tool["function"]["parameters"]["properties"], {})
        (prompt,) = proposal["messages"]
        self.assertNotRegex(prompt["content"], r"\b(?:50|75|125)\b")
        final = resume["messages"][-1]
        self.assertEqual(final["role"], "tool")
        self.assertEqual(json.loads(final["content"]), {"state": state})

    def test_decline_sends_only_the_state(self):
        self.mock_chat()
        result = self.command("ask", "reject", "--nebius")
        self.assertEqual(result["request_invoice_match"], {"state": "declined"})
        self.assertIsNone(self.jobs.read(OWNER, KEY))
        self.check_chat("declined")

    def test_lost_model_reply_after_approval_needs_only_a_local_read(self):
        self.mock_chat(fail_resume=True)
        with self.assertRaisesRegex(SystemExit, "use read") as failure:
            self.command("ask", "approve", "--nebius")
        self.assertNotIn("fixture-only", str(failure.exception))
        del os.environ["NEBIUS_API_KEY"]
        self.assertEqual(self.command("read"), {"state": "pending"})
        self.jobs.work_one()
        saved = {"state": "succeeded", "result": {"minimumInvoices": 2}}
        self.assertEqual(self.command("read"), saved)
        self.check_chat("pending")
