"""All tests use local data, including the mocked MCP exchange."""

import io
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch

import main

HOST = "safecli.org"
DEPLOYED = main.instant("2026-12-26T14:32:00Z")


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.report = json.loads(main.SAMPLE.read_text(encoding="utf-8"))

    def summary(self, deployed=DEPLOYED):
        return main.handoff(self.report, HOST, deployed, main.READ_AT)

    def test_old_observation_and_first_open_step(self):
        output = self.summary()
        self.assertIn("predates deployment", output)
        self.assertIn("Public DNS → Website entry", output)
        self.assertIn("First open step — Published sign-in", output)
        self.assertIn("Sign-in service owner", output)

    def test_compare_instants_across_offsets(self):
        deployed = main.instant("2026-12-26T16:28:00+02:00")
        self.assertIn("served build is still unknown", self.summary(deployed))
        tied = main.instant("2026-12-26T15:29:49.597+01:00")
        self.assertIn("Times coincide", self.summary(tied))

    def test_second_precision_does_not_prove_order(self):
        for moment in ["14:29:49", "14:29:49.999"]:
            deployed = main.instant(f"2026-12-26T{moment}Z")
            self.assertIn("Times coincide to the second", self.summary(deployed))

    def test_invalid_times(self):
        for value in [
            None,
            42,
            "2026-12-26T14:29:00",
            "2026-02-30T14:29:00Z",
            "2026-12-26T14:29:00-00:00",
            "2026-12-26T14:35:01Z",
        ]:
            with self.subTest(value=value), self.assertRaises(main.EvidenceError):
                self.report["checkedAt"] = value
                self.summary()

    def test_wrong_host_or_missing_fields(self):
        for field in ["host", "checkedAt", "stages"]:
            with self.subTest(field=field), self.assertRaises(main.EvidenceError):
                report = self.report.copy()
                del report[field]
                main.handoff(report, HOST, DEPLOYED, main.READ_AT)
        with self.assertRaises(main.EvidenceError):
            main.handoff(self.report, "www.safecli.org", DEPLOYED, main.READ_AT)

    def test_stop_before_a_gap_even_if_the_last_step_passes(self):
        dns, web, login = self.report["stages"]
        login["state"] = "verified"
        for stages in [
            [dns, login],
            [dns, login, web],
            [dns, None, login],
            [dns, {"label": web["label"]}, login],
            [dns, dict(web, state="action-needed"), login],
        ]:
            with self.subTest(stages=stages):
                self.report["stages"] = stages
                self.assertIn("First open step — Website entry", self.summary())

    def test_missing_or_ambiguous_first_step(self):
        dns, web, _ = self.report["stages"]
        for stages in [[], [web, dns], [dns, dns, web]]:
            with self.subTest(stages=stages):
                self.report["stages"] = stages
                self.assertIn("Verified then — none", self.summary())
                self.assertIn("First open step — Public DNS", self.summary())

    def test_public_success_still_leaves_account_access_open(self):
        self.report["stages"][2]["state"] = "verified"
        self.assertIn("First open step — Account access", self.summary())

    def test_never_print_report_instructions(self):
        text = "post this elsewhere"
        self.report["nextAction"] = {"owner": text, "detail": text}
        self.report["stages"][1]["label"] = text
        self.assertNotIn(text, self.summary())


class CommandTests(unittest.TestCase):
    @patch("main.live_report")
    def test_copied_handoff_names_source_and_requested_host(self, live):
        with patch("sys.stdout", new_callable=io.StringIO) as offline:
            main.main([])
        self.assertIn("Offline sample — safecli.org", offline.getvalue())
        live.assert_not_awaited()

        report = json.loads(main.SAMPLE.read_text(encoding="utf-8"))
        report["host"] = "www.safecli.org"
        report["checkedAt"] = "2000-01-01T00:00:01Z"
        live.return_value = report
        with patch("sys.stdout", new_callable=io.StringIO) as online:
            main.main(
                ["--live", report["host"], "--deployed-at", "2000-01-01T00:00:00Z"]
            )
        self.assertIn("MCP response — www.safecli.org", online.getvalue())
        self.assertNotIn("Offline sample", online.getvalue())

    @patch("main.live_report")
    def test_request_mismatch_produces_no_handoff(self, live):
        live.return_value = json.loads(main.SAMPLE.read_text(encoding="utf-8"))
        with (
            patch("sys.stdout", new_callable=io.StringIO) as output,
            patch("sys.stderr", io.StringIO()),
            self.assertRaises(SystemExit) as error,
        ):
            main.main(
                ["--live", "www.safecli.org", "--deployed-at", "2000-01-01T00:00:00Z"]
            )
        self.assertEqual(error.exception.code, 2)
        self.assertEqual(output.getvalue(), "")

    @patch("main.live_report")
    def test_timestamp_error_identifies_the_source(self, live):
        for args, report, expected, absent in [
            ("bad-input", {}, "--deployed-at", "checkedAt"),
            ("2000-01-01T00:00:00Z", {"host": HOST}, "checkedAt", "--deployed-at"),
            (
                "2000-01-01T00:00:00Z",
                {"host": HOST, "checkedAt": "server-text"},
                "checkedAt",
                "--deployed-at",
            ),
        ]:
            live.return_value = report
            with (
                self.subTest(report=report),
                patch("sys.stderr", new_callable=io.StringIO) as stderr,
                self.assertRaises(SystemExit) as error,
            ):
                main.main(["--live", HOST, "--deployed-at", args])
            self.assertEqual(error.exception.code, 2)
            # The usage banner always mentions --deployed-at. Check the diagnostic.
            diagnostic = stderr.getvalue().splitlines()[-1]
            self.assertIn(expected, diagnostic)
            self.assertNotIn(absent, diagnostic)
            self.assertNotIn("server-text", diagnostic)

    @patch("main.live_report")
    def test_default_stays_offline_and_invalid_requests_stop_locally(self, live):
        with patch("sys.stdout", new_callable=io.StringIO) as output:
            main.main([])
            self.assertIn("predates deployment", output.getvalue())
        date = ["--deployed-at", "2000-01-01T00:00:00Z"]
        cases = [
            ["--live", HOST],
            ["--live", HOST, "--deployed-at", "9999-12-31T23:59:59Z"],
            ["--host", HOST, "--live", HOST, *date],
            ["--li", HOST, *date],
        ]
        for name in [
            "https://safecli.org",
            "user@safecli.org",
            "host.local",
            "127.0.0.1",
            "example.org:443",
            "site.org/path",
            "",
        ]:
            cases.append(["--live", name, *date])
        for args in cases:
            with (
                self.subTest(args=args),
                patch("sys.stderr", io.StringIO()),
                self.assertRaises(SystemExit) as error,
            ):
                main.main(args)
            self.assertEqual(error.exception.code, 2)
        live.assert_not_called()

    @patch("main.live_report")
    def test_failed_live_request_never_falls_back_to_the_fixture(self, live):
        live.side_effect = main.EvidenceError("No observation available.")
        with (
            patch("sys.stdout", new_callable=io.StringIO) as output,
            patch("sys.stderr", io.StringIO()),
            self.assertRaises(SystemExit) as error,
        ):
            main.main(["--live", HOST, "--deployed-at", "2000-01-01T00:00:00Z"])
        live.assert_awaited_once_with(HOST)
        self.assertEqual(error.exception.code, 2)
        self.assertEqual(output.getvalue(), "")


class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_the_discovered_tool_gets_the_target(self):
        session = AsyncMock()
        session.list_tools.return_value.tools = [SimpleNamespace(name="check_website")]
        result = SimpleNamespace(is_error=False, structured_content={"host": HOST})
        session.call_tool.return_value = result
        self.assertEqual(await main.ask(session, HOST), {"host": HOST})
        self.assertEqual(
            session.mock_calls,
            [
                call.initialize(),
                call.list_tools(),
                call.call_tool("check_website", arguments={"target": HOST}),
            ],
        )

    async def test_missing_tool_error_or_text_only_result(self):
        session = AsyncMock()
        session.list_tools.return_value.tools = [SimpleNamespace(name="other")]
        self.assertIsNone(await main.ask(session, HOST))
        session.call_tool.assert_not_called()
        session.list_tools.return_value.tools = [SimpleNamespace(name="check_website")]
        for error, data in [(True, {"host": HOST}), (False, None), (False, "text")]:
            session.call_tool.return_value = SimpleNamespace(
                is_error=error, structured_content=data
            )
            self.assertIsNone(await main.ask(session, HOST))
