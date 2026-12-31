"""Ask in chat, approve in the app, calculate in the existing separate worker.

Synthetic local demo. OWNER stands in for your sign-in and the word "approve" for
your review screen. TestModel makes no inference calls and no port is opened.
"""

import argparse
import hashlib
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError
from pydantic_ai import (
    Agent,
    CallDeferred,
    DeferredToolRequests,
    DeferredToolResults,
    RunContext,
    models,
)
from pydantic_ai.exceptions import AgentRunError, UserError
from pydantic_ai.models.test import TestModel

from worker.jobs import REVISION, encode
from worker.routes import Pending, Succeeded, reports

RECEIPT = TypeAdapter(Pending | Succeeded)
OWNER = 1
KEY = (
    "synthetic-march"  # Fixed before sending, so a later process can find the receipt.
)


@dataclass(frozen=True)
class Selection:
    """Trusted app state. The model never sees or chooses any of it."""

    database: Path
    owner: int | UUID
    key: str
    revision: str
    invoices: tuple[int, ...]
    payment: int

    @property
    def batch(self) -> dict:
        return {"invoices": list(self.invoices), "payment": self.payment}

    @property
    def url(self) -> str:
        return f"/api/reports/{self.key}"


def request_invoice_match(ctx: RunContext[Selection]) -> dict:
    """Ask the app to review its selected invoice batch. Never retry an unconfirmed request."""
    # Metadata stays in the app. It is not part of the model's messages.
    raise CallDeferred(metadata={"selected": ctx.deps})


agent = Agent(
    deps_type=Selection,
    tools=[request_invoice_match],
    output_type=[str, DeferredToolRequests],
)


def client_for(selected: Selection, grant: Selection | None = None) -> TestClient:
    """Mount the reports router for one owner. Without a grant, every POST gets a 403."""

    def approved(owner, key, revision, batch):
        return grant == selected and (owner, key, revision, batch) == (
            selected.owner,
            selected.key,
            selected.revision,
            selected.batch,
        )

    app = FastAPI()
    app.include_router(
        reports(selected.database, lambda: selected.owner, approved), prefix="/api"
    )
    return TestClient(app, raise_server_exceptions=False, follow_redirects=False)


def observe(selected: Selection, reply: httpx.Response) -> dict:
    """Accept a receipt only if its ID, revision and input hash match the selection."""
    code = reply.status_code
    if code not in (200, 202):
        states = {403: "refused", 404: "missing", 409: "conflict", 422: "refused"}
        return {"state": states.get(code, "unconfirmed")}
    try:
        receipt = RECEIPT.validate_json(reply.content, strict=True)
    except ValidationError:
        return {"state": "unconfirmed"}
    digest = hashlib.sha256(encode(selected.batch).encode()).hexdigest()
    if (receipt.id, receipt.revision, receipt.inputSha256) != (
        selected.key,
        selected.revision,
        digest,
    ):
        return {"state": "conflict"}
    return receipt.model_dump(include={"state", "result"})


def submit(client: TestClient, selected: Selection) -> dict:
    """POST once. After an unconfirmed reply, use recover instead of submitting again."""
    try:
        reply = client.post(selected.url, json=selected.batch)
    except httpx.TransportError:
        return {"state": "unconfirmed"}
    return observe(selected, reply)


def recover(client: TestClient, selected: Selection) -> dict:
    """GET the saved receipt. This never submits, approves or runs work."""
    try:
        reply = client.get(selected.url)
    except httpx.TransportError:
        return {"state": "unconfirmed"}
    return observe(selected, reply)


def resolve(
    pending: DeferredToolRequests, selected: Selection, reviewed: Selection | None
) -> DeferredToolResults:
    """App code only. Pass None to decline or the exact selection the owner reviewed."""
    if pending.approvals or len(pending.calls) != 1:
        raise ValueError("Expected one deferred request")
    call = pending.calls[0]
    if (
        call.tool_name != "request_invoice_match"
        or call.args_as_dict()
        or pending.metadata.get(call.tool_call_id) != {"selected": selected}
    ):
        raise ValueError("Expected a request for the selected batch")
    state = "declined"
    if reviewed is not None:
        if reviewed != selected:
            raise ValueError("Review the selected batch again")
        state = submit(client_for(selected, grant=reviewed), selected)["state"]
    # The model gets the state only, even if the result is already saved.
    return pending.build_results(calls={call.tool_call_id: {"state": state}})


def ask(selected: Selection, reviewed: Selection | None, model):
    """Run the chat up to the request, apply the decision, then resume the same chat."""
    proposal = agent.run_sync(
        "Match the selected payment to its invoices. Call request_invoice_match once "
        "without arguments, then report only the state the app returns.",
        deps=selected,
        model=model,
    )
    if not isinstance(proposal.output, DeferredToolRequests):
        return "not_requested", proposal
    results = resolve(proposal.output, selected, reviewed)
    (outcome,) = results.calls.values()
    resumed = agent.run_sync(
        message_history=proposal.all_messages(),
        deferred_tool_results=results,
        deps=selected,
        model=model,
    )
    return outcome["state"], resumed


def ask_nebius(selected: Selection, reviewed: Selection | None) -> str:
    """Only the explicit ask --nebius path needs the optional client or a key."""
    key = os.environ.get("NEBIUS_API_KEY", "").strip()
    if not key:
        raise SystemExit("Set NEBIUS_API_KEY to use --nebius.")
    try:
        from openai import OpenAIError
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.nebius import NebiusProvider
    except ImportError:
        raise SystemExit(
            "Install the optional client with uv sync --extra nebius."
        ) from None

    try:
        model = OpenAIChatModel(
            "Qwen/Qwen3-30B-A3B-Instruct-2507",
            provider=NebiusProvider(
                api_key=key, base_url="https://api.tokenfactory.nebius.com/v1"
            ),
        )
        state, _ = ask(selected, reviewed, model)
    except (OpenAIError, AgentRunError, UserError, ValueError):
        # Never print provider errors. The app may have saved before chat resumed.
        raise SystemExit(
            "Nebius chat did not finish. Keep the queue and use read before any new ask."
        ) from None
    return state


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    asking = commands.add_parser(
        "ask", help="request the batch in chat and decide on it"
    )
    asking.add_argument("database", type=Path)
    asking.add_argument("decision", choices=("approve", "reject"))
    asking.add_argument(
        "--nebius",
        action="store_true",
        help="use Nebius Token Factory (may incur charges)",
    )
    reading = commands.add_parser("read", help="GET the saved receipt, nothing else")
    reading.add_argument("database", type=Path)
    args = parser.parse_args(argv)
    if not args.database.is_absolute() or not args.database.is_file():
        raise SystemExit(
            "Queue not found. Use its original absolute path. For a new queue only, "
            "first run: python -EBS -m worker init ABSOLUTE_DB"
        )

    selected = Selection(args.database, OWNER, KEY, REVISION, (50, 75), 125)
    if args.command == "read":
        receipt = recover(client_for(selected), selected)
        state = receipt["state"]
        print(json.dumps(receipt))
    else:
        print(
            f"Demo decision {args.decision} for {selected.payment} cents "
            f"from invoices {list(selected.invoices)}",
            file=sys.stderr,
        )
        reviewed = selected if args.decision == "approve" else None
        if args.nebius:
            state = ask_nebius(selected, reviewed)
        else:
            with models.override_allow_model_requests(False):
                state, _ = ask(selected, reviewed, TestModel())
        print(json.dumps({"request_invoice_match": {"state": state}}))
    if state not in ("pending", "succeeded", "declined"):
        raise SystemExit(f"State: {state}. Keep the queue and check it with read.")


if __name__ == "__main__":
    main()
