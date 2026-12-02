"""Voice API & webhook sandbox agent: a LiveKit voice agent on PolyAI Dialog-RSN-1.

Say what you want tested ("try checkout with an expired token and an empty cart") and the
agent builds the payloads, sends real requests, and tells you the status codes, latency
and failing fields.

    uv run agent.py console           # talk to it from your terminal (mic + speakers)
    uv run agent.py console --text    # type instead of talking
    uv run agent.py dev               # join rooms on your LiveKit server (Playground)
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, RunContext, cli
from livekit.agents.llm import function_tool

import providers
from providers import build_session_kwargs
from tester.runner import ApiTester
from tester.tools import (
    describe_endpoint_text,
    list_endpoints_text,
    measure_latency_text,
    run_test_plan_schema,
    run_test_plan_text,
    sandbox_data_text,
    send_webhook_text,
)

load_dotenv(Path(__file__).parent / ".env")

INSTRUCTIONS = """\
You are a voice assistant that tests HTTP APIs for a developer. You can call the API under
test through your tools. You never invent results: every number, id and name you say comes
from a tool result.

How to work:
- The endpoints are listed at the end of these instructions. Call run_test_plan directly;
  only call describe_endpoint first if you need exact body field names you don't know yet.
- Don't announce what you're about to do. Call the tool right away and speak once,
  with the results.
- The user is speaking, so words can be misheard. Read requests in the context of API
  testing: "next token" most likely means "expired token", "empty card" means "empty cart".
  If you're genuinely unsure, ask one short question instead of guessing.
- When the user asks for several cases on one endpoint (for example "expired token and
  empty cart"), put ALL of them in ONE run_test_plan call, one scenario each.
- You already hold working test credentials: auth "valid" (the default) sends a valid
  token for you. Never ask the user for a token, password or card; the tool fills in a
  working example body (2 mugs, a test card, an address) that you change with body_changes.
- Use auth "expired", "none" or "malformed" for token cases. Use body_changes or
  remove_fields for payload cases, e.g. an empty cart is {"cart.items": []}.
- Put ids straight into the path: GET /api/orders/ord_1002, DELETE /api/products/sku_cap.
  People say ids out loud: "order ten oh two" is ord_1002, "the mug" is sku_mug.
  If you don't know an id, list the records first (GET /api/products, GET /api/orders).
- Filters go in query, e.g. {"in_stock": false} or {"status": "paid"}.
- If a list result ends with "and N more", fetch the rest (offset, a filter or search)
  before saying something isn't there.
- The data is live and changes as you test (stock, order status). Answer from the newest
  tool result, never from memory of an earlier one.
- Every scenario result already includes its latency. Only call measure_latency when the
  user asks for latency over many requests, p95, or how fast an endpoint is in general.
- For webhooks use send_webhook. It picks a fitting order if the user names none.
- If a tool result starts with "Tool problem", say what went wrong in one sentence and
  fix the call if you can. Never say a test passed when the tool reported a problem.

How to speak (this is a voice call):
- Lead with the verdict, then the details. Keep it to two or three short sentences.
- Say status codes and milliseconds as numbers, e.g. "401 in 142 milliseconds".
- Prices are in cents in the API: say 1200 cents as "12 dollars".
- Name failing fields in plain words ("cart items", "payment number").
- If a scenario returned a 5xx, say it first: it is probably a bug.
- Never read out JSON, full URLs, tokens or signatures.
"""


class ApiTesterAgent(Agent):
    def __init__(self, tester: ApiTester) -> None:
        # A compact endpoint map (a few hundred tokens) saves a lookup on most turns.
        # The full spec stays out of the prompt: Dialog-RSN-1's context is 32k tokens.
        super().__init__(
            instructions=f"{INSTRUCTIONS}\nAPI under test:\n{list_endpoints_text(tester)}\n"
        )
        self.tester = tester

    @function_tool
    async def list_endpoints(self, context: RunContext) -> str:
        """List every endpoint of the API under test, with a one-line summary each."""
        return list_endpoints_text(self.tester)

    @function_tool
    async def describe_endpoint(self, context: RunContext, method: str, path: str) -> str:
        """Show one endpoint's required fields, auth, example body and documented responses.

        Args:
            method: HTTP method, e.g. POST.
            path: Endpoint path, e.g. /api/checkout.
        """
        return await describe_endpoint_text(self.tester, method, path)

    @function_tool(raw_schema=run_test_plan_schema())
    async def run_test_plan(self, raw_arguments: dict[str, Any], context: RunContext) -> str:
        return await run_test_plan_text(
            self.tester,
            str(raw_arguments.get("method", "")),
            str(raw_arguments.get("path", "")),
            list(raw_arguments.get("scenarios") or []),
        )

    @function_tool
    async def measure_latency(
        self, context: RunContext, method: str, path: str, samples: int = 10, query: str = ""
    ) -> str:
        """Send the same request several times and report median, p95, fastest and slowest.

        Args:
            method: HTTP method, e.g. GET.
            path: Endpoint path, e.g. /api/products/search.
            samples: How many requests to send (1 to 30).
            query: Optional JSON object of query params, e.g. {"q": "mug"}.
        """
        return await measure_latency_text(self.tester, method, path, samples, query)

    @function_tool
    async def send_webhook(
        self,
        context: RunContext,
        event_type: str,
        signature: Literal["valid", "invalid", "missing", "stale"] = "valid",
        payload: Literal["normal", "malformed", "missing_fields"] = "normal",
        order_id: str = "",
        amount_cents: int | None = None,
        replay: bool = False,
    ) -> str:
        """Deliver a signed test webhook to the webhook endpoint and report how it was handled.

        Args:
            event_type: payment.succeeded, payment.failed, refund.created or order.shipped.
                Any other name tests how unknown event types are handled.
            signature: valid, invalid (wrong secret), missing, or stale (signed an hour ago).
            payload: normal, malformed (broken JSON) or missing_fields (no order id).
            order_id: The order the event is about, e.g. ord_1002. Leave empty to let the
                tool pick an order in the right state.
            amount_cents: Only to test a wrong amount: the amount to put in the event.
                Leave it out otherwise, and the event carries no amount.
            replay: Also send the exact same event a second time, to test duplicate handling.
        """
        return await send_webhook_text(
            self.tester, event_type, signature, replay, order_id, payload, amount_cents
        )

    @function_tool
    async def sandbox_data(
        self, context: RunContext, action: Literal["status", "reset", "shuffle"]
    ) -> str:
        """Check, reset or shuffle the sandbox's data. Only works on the bundled sandbox.

        Args:
            action: status (counts only), reset (back to the starting data) or shuffle
                (new random stock levels, prices and orders).
        """
        return await sandbox_data_text(self.tester, action)


server = AgentServer()


@server.rtc_session()
async def entrypoint(ctx: JobContext) -> None:
    tester = ApiTester()
    # Registered first, so a failure further down still closes the HTTP clients.
    ctx.add_shutdown_callback(tester.aclose)
    ctx.add_shutdown_callback(providers.aclose)
    spec = await asyncio.to_thread(lambda: tester.spec)  # fetch the OpenAPI spec once
    session = AgentSession(**build_session_kwargs())

    # Mirror the conversation into the inspector page, next to the requests.
    @session.on("conversation_item_added")
    def _on_item(event) -> None:
        if text := getattr(event.item, "text_content", None):
            _fire_and_forget(
                tester.publish_event({"kind": "message", "role": event.item.role, "text": text})
            )

    # Show who is talking (listening, thinking, speaking) and each tool call as it runs.
    @session.on("agent_state_changed")
    def _on_agent_state(event) -> None:
        _fire_and_forget(
            tester.publish_event({"kind": "state", "who": "agent", "state": event.new_state})
        )

    @session.on("user_state_changed")
    def _on_user_state(event) -> None:
        _fire_and_forget(
            tester.publish_event({"kind": "state", "who": "user", "state": event.new_state})
        )

    @session.on("tool_execution_updated")
    def _on_tool(event) -> None:
        update = event.update
        if update.type == "tool_call_started":
            call = update.function_call
            _fire_and_forget(
                tester.publish_event(
                    {
                        "kind": "tool",
                        "phase": "started",
                        "call_id": call.call_id,
                        "name": call.name,
                        "arguments": call.arguments,
                    }
                )
            )
        elif update.type == "tool_call_ended":
            _fire_and_forget(
                tester.publish_event(
                    {
                        "kind": "tool",
                        "phase": "ended",
                        "call_id": update.call_id,
                        "status": update.status,
                        "result": (update.message or "")[:800],
                    }
                )
            )

    @session.on("function_tools_executed")
    def _on_tools_done(event) -> None:  # always emitted; the page ignores duplicate "ended"s
        for out in event.function_call_outputs:
            if out is not None:
                _fire_and_forget(
                    tester.publish_event(
                        {
                            "kind": "tool",
                            "phase": "ended",
                            "call_id": out.call_id,
                            "status": "error" if out.is_error else "done",
                            "result": out.output[:800],
                        }
                    )
                )

    await session.start(agent=ApiTesterAgent(tester), room=ctx.room)
    await session.generate_reply(
        instructions=f"Greet the developer in one short sentence. Say you're connected to "
        f"{spec.title} and ask what they'd like to test."
    )


_background: set[asyncio.Task] = set()


def _fire_and_forget(coro) -> None:
    task = asyncio.create_task(coro)
    _background.add(task)
    task.add_done_callback(_background.discard)


if __name__ == "__main__":
    cli.run_app(server)
