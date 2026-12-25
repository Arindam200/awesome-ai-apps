"""Offline checks with TestModel, the real router and separate worker processes."""

import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from pydantic_ai import models
from pydantic_ai.models.test import TestModel

from main import Selection, agent, ask, client_for, main, observe, recover, resolve
from worker.jobs import REVISION, Jobs

HERE = Path(__file__).resolve().parents[1]


def run(*args):
    return subprocess.run(
        [sys.executable, *map(str, args)],
        cwd=HERE,
        capture_output=True,
        check=False,
        text=True,
        timeout=60,
    )


def queue(command, path):
    return run("-EBS", "-m", "worker", command, path)


class InvoiceChatTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(models.override_allow_model_requests(False))
        self.path = (
            Path(self.enterContext(tempfile.TemporaryDirectory())) / "jobs.sqlite"
        )
        self.selected = Selection(
            self.path, 987654321, "private-key", REVISION, (50, 75), 125
        )

    def rows(self):
        with Jobs(self.path).connect("ro") as db:
            return db.execute(
                "SELECT owner, request_id, payload FROM app_jobs"
            ).fetchall()

    def read(self, selected):
        """Recover with POST disabled and check that the file did not change."""
        before = self.path.read_bytes()
        with patch.object(TestClient, "post", side_effect=AssertionError("POST")):
            receipt = recover(client_for(selected), selected)
        self.assertEqual(self.path.read_bytes(), before)
        return receipt

    def test_chat_worker_and_reader_are_separate_processes(self):
        self.assertEqual(queue("init", self.path).returncode, 0)
        chat = run("-B", "main.py", "ask", self.path, "approve")
        self.assertEqual(chat.returncode, 0, chat.stderr)
        self.assertEqual(
            json.loads(chat.stdout), {"request_invoice_match": {"state": "pending"}}
        )

        def read():
            done = run("-B", "main.py", "read", self.path)
            self.assertEqual(done.returncode, 0, done.stderr)
            return json.loads(done.stdout)

        self.assertEqual(read(), {"state": "pending"})
        work = queue("work", self.path)
        self.assertEqual((work.returncode, work.stdout), (0, "Saved a result.\n"))
        saved = {"state": "succeeded", "result": {"minimumInvoices": 2}}
        self.assertEqual(read(), saved)
        self.assertIn("No pending jobs", queue("work", self.path).stdout)
        self.assertEqual(read(), saved)

    def test_overlap_preserves_the_first_answer(self):
        jobs = Jobs(self.path)
        jobs.init()
        batch = {"payment": 125, "invoices": [50, 75]}
        jobs.submit(1, "march", batch)

        def finish_elsewhere(payload):
            self.assertEqual(payload, batch)
            first = queue("work", self.path)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(first.stdout, "Saved a result.\n")
            return {"minimumInvoices": 2}

        with patch("worker.calculation.calculate", side_effect=finish_elsewhere):
            self.assertFalse(jobs.work_one())
        self.assertEqual(jobs.read(1, "march")["result"], {"minimumInvoices": 2})

    def test_overlap_with_a_different_result_still_fails(self):
        jobs = Jobs(self.path)
        jobs.init()
        jobs.submit(1, "march", {"payment": 125, "invoices": [50, 75]})

        def disagree(_):
            self.assertEqual(queue("work", self.path).returncode, 0)
            return {"minimumInvoices": 1}

        with (
            patch("worker.calculation.calculate", side_effect=disagree),
            self.assertRaisesRegex(RuntimeError, "Queue changed"),
        ):
            jobs.work_one()
        self.assertEqual(jobs.read(1, "march")["result"], {"minimumInvoices": 2})

    def test_decline_never_posts(self):
        Jobs(self.path).init()
        with patch.object(TestClient, "post", side_effect=AssertionError("POST")):
            state, chat = ask(self.selected, None, TestModel())
        self.assertEqual(state, "declined")
        self.assertEqual(
            json.loads(chat.output), {"request_invoice_match": {"state": "declined"}}
        )
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.read(self.selected), {"state": "missing"})

    def test_model_gets_no_arguments_or_private_values(self):
        Jobs(self.path).init()
        model = TestModel()
        ask(self.selected, self.selected, model)
        self.assertEqual(queue("work", self.path).returncode, 0)
        # Approve again, so the app now holds a completed result.
        state, chat = ask(self.selected, self.selected, model)
        self.assertEqual(state, "succeeded")
        self.assertEqual(len(self.rows()), 1)
        (tool,) = model.last_model_request_parameters.function_tools
        self.assertFalse(tool.parameters_json_schema.get("properties"))
        messages = chat.all_messages_json().decode()
        for private in (
            str(self.path),
            str(self.selected.owner),
            self.selected.key,
            REVISION,
            "inputSha256",
            "minimumInvoices",
            '"invoices"',
            '"payment"',
        ):
            self.assertNotIn(private, messages)

    def test_lost_reply_is_recovered_without_another_post(self):
        Jobs(self.path).init()
        original = TestClient.post

        def lose(client, *args, **kwargs):
            self.assertEqual(original(client, *args, **kwargs).status_code, 202)
            raise httpx.ReadTimeout("reply lost")

        with patch.object(TestClient, "post", autospec=True, side_effect=lose) as post:
            state, _ = ask(self.selected, self.selected, TestModel())
            self.assertEqual(post.call_count, 1)
        self.assertEqual(state, "unconfirmed")
        self.assertEqual(self.read(self.selected), {"state": "pending"})
        self.assertEqual(queue("work", self.path).returncode, 0)
        self.assertEqual(
            self.read(self.selected),
            {"state": "succeeded", "result": {"minimumInvoices": 2}},
        )
        self.assertEqual(len(self.rows()), 1)

    def test_reused_id_cannot_cross_batches_or_owners(self):
        Jobs(self.path).init()
        self.assertEqual(ask(self.selected, self.selected, TestModel())[0], "pending")
        first = self.rows()
        self.assertEqual(queue("work", self.path).returncode, 0)

        # Even an approved change cannot replace or read work under a used ID.
        changed = replace(self.selected, invoices=(50, 75, 125))
        self.assertEqual(ask(changed, changed, TestModel())[0], "conflict")
        self.assertEqual(self.read(changed), {"state": "conflict"})
        self.assertEqual(self.rows(), first)

        other = replace(changed, owner=2)
        self.assertEqual(self.read(other), {"state": "missing"})
        self.assertEqual(ask(other, other, TestModel())[0], "pending")
        self.assertEqual(self.read(other), {"state": "pending"})
        self.assertEqual(self.read(self.selected)["result"], {"minimumInvoices": 2})

    def test_approval_covers_the_exact_selection(self):
        Jobs(self.path).init()
        selected = self.selected
        pending = agent.run_sync("Match", deps=selected, model=TestModel()).output
        for change in (
            {"owner": 2},
            {"key": "other"},
            {"revision": "other"},
            {"invoices": (125,)},
            {"payment": 50},
        ):
            other = replace(selected, **change)
            with self.subTest(change):
                with self.assertRaises(ValueError):
                    resolve(pending, selected, other)
                with self.assertRaises(ValueError):
                    resolve(pending, other, other)
                # The router's policy also rejects a grant for something else.
                reply = client_for(selected, grant=other).post(
                    selected.url, json=selected.batch
                )
                self.assertEqual(reply.status_code, 403)
        stale = replace(selected, revision="old")
        self.assertEqual(ask(stale, stale, TestModel())[0], "refused")
        reply = client_for(selected).post(selected.url, json=selected.batch)
        self.assertEqual(reply.status_code, 403)
        self.assertEqual(self.rows(), [])

    def test_unusable_replies_do_not_confirm_a_save(self):
        for reply in (
            httpx.Response(503),
            httpx.Response(200, content=b"partial"),
            httpx.Response(202, json={"state": "pending"}),
            httpx.Response(307, headers={"Location": "/elsewhere"}),
        ):
            with self.subTest(reply=reply):
                self.assertEqual(
                    observe(self.selected, reply), {"state": "unconfirmed"}
                )

    def test_an_approval_for_another_queue_is_refused(self):
        Jobs(self.path).init()
        other = replace(self.selected, database=self.path.with_name("other.sqlite"))
        client = client_for(self.selected, grant=other)
        self.assertEqual(
            client.post(self.selected.url, json=self.selected.batch).status_code, 403
        )
        self.assertEqual(self.rows(), [])

    def test_missing_queue_is_never_created(self):
        for command in (["ask", str(self.path), "approve"], ["read", str(self.path)]):
            with self.assertRaisesRegex(SystemExit, "Queue not found"):
                main(command)
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
