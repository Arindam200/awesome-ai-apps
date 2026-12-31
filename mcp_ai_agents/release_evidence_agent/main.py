"""Turn an MCP observation into a bounded release handoff. Offline by default."""

import argparse
import asyncio
import json
import re
from datetime import UTC, datetime
from pathlib import Path

SAMPLE = Path(__file__).with_name("sample.json")
READ_AT = datetime(2026, 12, 26, 14, 35, tzinfo=UTC)
ENDPOINT = "https://safecli.org/mcp"
TOOL = "check_website"
RESERVED = (
    ".local",
    ".localhost",
    ".internal",
    ".test",
    ".invalid",
    ".example",
    ".arpa",
    ".home",
    ".lan",
    ".private",
    ".intranet",
    ".corp",
    ".onion",
)

# Local policy supplies every label, owner and question shown to the user.
STEPS = (
    ("Public DNS", "DNS owner", "Does this exact name resolve publicly?"),
    ("Website entry", "Web owner", "Does the hostname open the expected site?"),
    (
        "Published sign-in",
        "Sign-in service owner",
        "Can a test user follow the link to their own page?",
    ),
)
ACCOUNT = (
    "Account access",
    "Sign-in service owner",
    "Can a test account open its own dashboard?",
)


class EvidenceError(ValueError):
    """A fixed, locally written diagnostic safe to show on the command line."""


def instant(value: object, field: str = "--deployed-at") -> datetime:
    pattern = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:[0-5]\d)"
    if (
        isinstance(value, str)
        and re.fullmatch(pattern, value)
        and not value.endswith("-00:00")
    ):
        try:
            return datetime.fromisoformat(value).astimezone(UTC)
        except (ValueError, OverflowError):
            pass
    raise EvidenceError(f"{field} needs a timestamp with seconds and a UTC offset.")


def live_host(value: str) -> str:
    pattern = r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}"
    if len(value) > 253 or not re.fullmatch(pattern, value) or value.endswith(RESERVED):
        raise argparse.ArgumentTypeError(
            "Use a bare lowercase public DNS name you manage."
        )
    return value


def handoff(report: object, host: str, deployed: datetime, read_at: datetime) -> str:
    if not isinstance(report, dict) or report.get("host") != host:
        raise EvidenceError("No observation for the exact requested hostname.")
    checked = instant(report.get("checkedAt"), "The report field checkedAt")
    if max(checked, deployed) > read_at:
        raise EvidenceError("Observation or deployment is later than the review time.")

    # Deployment logs often show seconds while observations include milliseconds.
    if checked.replace(microsecond=0) == deployed.replace(microsecond=0):
        timing = "Times coincide to the second. Repeat the check after deployment."
    elif checked < deployed:
        timing = "Observation predates deployment. Repeat the check first."
    else:
        timing = "Observation follows deployment. The served build is still unknown."

    stages = report.get("stages")
    if not isinstance(stages, list) or len(stages) > len(STEPS):
        raise EvidenceError("Expected a list of up to three public stages.")
    labels = [s.get("label") if isinstance(s, dict) else None for s in stages]
    verified = []
    for (label, _, _), actual, stage in zip(STEPS, labels, stages):
        # Never jump across a gap, a duplicate or an out-of-order stage.
        if actual != label or labels.count(label) != 1:
            break
        if stage.get("state") != "verified":
            break
        verified.append(label)
    step, owner, question = (STEPS + (ACCOUNT,))[len(verified)]
    return "\n".join(
        [
            timing,
            f"Observed {checked.isoformat()}  |  Deployed {deployed.isoformat()}",
            f"Verified then — {' → '.join(verified) or 'none'}",
            f"First open step — {step}",
            f"{owner} — {question}",
        ]
    )


async def ask(session, host: str) -> dict | None:
    await session.initialize()
    catalog = await session.list_tools()
    if not any(tool.name == TOOL for tool in catalog.tools):
        return None
    result = await session.call_tool(TOOL, arguments={"target": host})
    if not result.is_error and isinstance(result.structured_content, dict):
        return result.structured_content
    return None


async def live_report(host: str) -> dict:
    try:
        from mcp import ClientSession, MCPError
        from mcp.client.streamable_http import streamable_http_client
    except ImportError:
        raise EvidenceError(
            "Live mode requires pip install -r requirements.txt."
        ) from None

    try:
        async with (
            asyncio.timeout(45),
            streamable_http_client(ENDPOINT) as (reader, writer),
            ClientSession(reader, writer) as session,
        ):
            report = await ask(session, host)
    except (MCPError, ExceptionGroup, OSError, RuntimeError, ValueError):
        # Transport and SDK errors may include remote text. Keep diagnostics local.
        raise EvidenceError("MCP request failed. No observation available.") from None
    if report is None:
        raise EvidenceError("Tool unavailable or missing usable structured content.")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--host",
        type=live_host,
        default="safecli.org",
        help="expected host for the offline sample",
    )
    source.add_argument(
        "--live",
        type=live_host,
        metavar="HOST",
        help="send a public hostname you manage to SafeCLI",
    )
    parser.add_argument("--deployed-at", help="deployment completion time with offset")
    args = parser.parse_args(argv)
    if args.live and args.deployed_at is None:
        parser.error("Live mode requires --deployed-at.")
    try:
        deployed = instant(
            args.deployed_at if args.deployed_at is not None else "2026-12-26T14:32:00Z"
        )
        if args.live is not None:
            host = args.live
            if deployed > datetime.now(UTC):
                parser.error("Deployment must already be complete.")
            report = asyncio.run(live_report(host))
            read_at = datetime.now(UTC)
        else:
            host = args.host
            read_at = READ_AT
            try:
                report = json.loads(SAMPLE.read_text(encoding="utf-8"))
            except (OSError, ValueError, RecursionError):
                parser.error("Cannot read sample.json as JSON.")
        note = handoff(report, host, deployed, read_at)
        source_label = "MCP response" if args.live is not None else "Offline sample"
        print(f"{source_label} — {host}\n{note}")
    except EvidenceError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
