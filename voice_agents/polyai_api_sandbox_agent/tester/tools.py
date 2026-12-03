"""Turn tool-call arguments into runner calls, and runner results into short text.

The text is what the voice model reads before it speaks, so it stays compact:
no raw JSON, no tokens, numbers already rounded. Dialog-RSN-1 caps a reply at
1,024 output tokens, so the model should never have to dig through a big payload.

No tool raises. Anything that goes wrong (an unknown path, bad JSON in an argument, a
blocked method, an unreachable API) comes back as a plain sentence the agent can say,
so the caller always hears what happened instead of a generic error.
"""

from __future__ import annotations

import functools
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Literal

import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator

from .runner import ApiTester, Scenario, redact


class ScenarioArgs(BaseModel):
    name: str = Field(description="Short label the user will hear, e.g. 'expired token'")
    auth: Literal["valid", "expired", "none", "malformed"] = Field(
        default="valid", description="Which credentials to send"
    )
    body_changes: str = Field(
        default="",
        description="JSON object of body fields to set; dotted paths allowed, and a number "
        'picks a list item. Example: {"cart.items": []}, {"cart.items.0.quantity": 3} '
        'or {"coupon_code": "SPRING25"}',
    )
    remove_fields: list[str] = Field(
        default_factory=list, description="Dotted body fields to delete, e.g. ['payment.cvc']"
    )
    query: str = Field(default="", description='JSON object of query params, e.g. {"q": "mug"}')
    path_params: str = Field(
        default="",
        description='JSON object of path parameters, e.g. {"order_id": "ord_1002"}. '
        "Not needed when the id is already in the path.",
    )
    expect_status: int = Field(
        default=0, description="Status code the user expects, or 0 if not stated"
    )

    @field_validator("body_changes", "query", "path_params", mode="before")
    @classmethod
    def _accept_objects(cls, value):
        # Models sometimes send an object where the schema asks for a JSON string.
        return json.dumps(value) if isinstance(value, (dict, list)) else (value or "")

    @field_validator("expect_status", mode="before")
    @classmethod
    def _accept_null(cls, value):
        return value or 0

    @field_validator("remove_fields", mode="before")
    @classmethod
    def _accept_one_field(cls, value):
        if value is None:
            return []
        return [value] if isinstance(value, str) else value


def run_test_plan_schema() -> dict:
    """Tool schema for run_test_plan with every $ref inlined.

    Pydantic emits nested models as `$defs` + `$ref`. Plain inline JSON Schema is the most
    portable shape across realtime providers, so we flatten it ourselves.
    """
    scenario = ScenarioArgs.model_json_schema()
    scenario.pop("title", None)
    for prop in scenario["properties"].values():
        prop.pop("title", None)
    return {
        "name": "run_test_plan",
        "description": (
            "Send real HTTP requests to one endpoint, one per scenario, and report status, "
            "latency, failing fields and a summary of what came back. Works for any method "
            "(GET, POST, PATCH, DELETE). Put EVERY scenario the user asked for in this one call."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "method": {"type": "string", "description": "HTTP method, e.g. POST"},
                "path": {
                    "type": "string",
                    "description": "Endpoint path. Ids can go straight in, e.g. "
                    "/api/checkout, /api/orders/ord_1002, /api/products/sku_mug",
                },
                "scenarios": {
                    "type": "array",
                    "items": scenario,
                    "maxItems": 6,
                    "description": "One entry per test case",
                },
            },
            "required": ["method", "path", "scenarios"],
        },
    }


def _json_object(text: str, what: str) -> dict:
    if not text or not text.strip():
        return {}
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        # The text itself isn't repeated: it could hold a password.
        raise ValueError(f"{what} is not valid JSON ({exc.msg} at character {exc.pos})") from None
    if not isinstance(value, dict):
        raise TypeError(f"{what} must be a JSON object, not a JSON {type(value).__name__}")
    return value


def to_scenario(args: ScenarioArgs) -> Scenario:
    return Scenario(
        name=args.name,
        auth=args.auth,
        body_patch=_json_object(args.body_changes, "body_changes"),
        remove_fields=list(args.remove_fields),
        query={k: _query_value(v) for k, v in _json_object(args.query, "query").items()},
        path_params={k: str(v) for k, v in _json_object(args.path_params, "path_params").items()},
        expect_status=args.expect_status or None,
    )


def _query_value(value):
    # JSON true/false must reach the API as "true"/"false", not Python's "True".
    return json.dumps(value) if isinstance(value, bool) else value


# --------------------------------------------------------------------------- errors as text
def _explain(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        problems = "; ".join(
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()[:3]
        )
        return f"The tool arguments were not valid ({problems}). Nothing was sent."
    if isinstance(exc, httpx.HTTPStatusError):
        return f"The API answered {exc.response.status_code} to the tool's own request."
    if isinstance(exc, httpx.HTTPError):
        return f"Could not reach the API ({type(exc).__name__}). Is it running?"
    return str(exc).strip("'\"") or type(exc).__name__


def never_raises(fn: Callable[..., Awaitable[str]]) -> Callable[..., Awaitable[str]]:
    """Turn any expected failure into a sentence for the agent, instead of a tool error."""

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs) -> str:
        try:
            return await fn(*args, **kwargs)
        except (LookupError, PermissionError, ValueError, TypeError, httpx.HTTPError) as exc:
            return (
                f"Tool problem: {_explain(exc)} Tell the user briefly, then fix the call if "
                "you can (list_endpoints shows every endpoint)."
            )
        except Exception as exc:  # last resort: the agent always gets a sentence back
            logging.getLogger(__name__).exception("tool %s failed", fn.__name__)
            return (
                f"Tool problem: something unexpected went wrong ({type(exc).__name__}). "
                "Tell the user briefly and offer to try again."
            )

    return wrapper


# --------------------------------------------------------------------------- text output
def list_endpoints_text(tester: ApiTester) -> str:
    spec = tester.spec
    eps = list(spec.endpoints.values())
    lines = [f"{spec.title}: {len(eps)} endpoints"]
    for ep in eps:
        access = "needs auth" if ep.requires_auth else "public"
        lines.append(f"- {ep.method} {ep.path} [{access}]: {ep.summary}")
    locked = [ep.key for ep in eps if ep.requires_auth]
    lines.append(f"Only these need a token: {', '.join(locked) or 'none'}.")
    if tester.is_sandbox:
        lines.append(
            "This is the local sandbox: its data is real and changes as you test, and "
            "PATCH and DELETE are allowed. The sandbox_data tool resets or shuffles it."
        )
    else:
        lines.append("Only GET and POST are sent unless the developer set ALLOW_WRITES=true.")
    return "\n".join(lines)


@never_raises
async def describe_endpoint_text(tester: ApiTester, method: str, path: str) -> str:
    ep = tester.require(method, path)
    lines = [
        f"{ep.method} {ep.path}: {ep.summary}",
        f"Needs auth: {'yes' if ep.requires_auth else 'no'}",
    ]
    if ep.required_fields:
        lines.append("Required body fields: " + ", ".join(ep.required_fields))
    if ep.query_params:
        lines.append("Query params: " + ", ".join(ep.query_params))
    if ep.path_params:
        lines.append("Path params: " + ", ".join(ep.path_params))
    if ep.example_body:
        sent = "PATCH sends only the fields you set" if ep.method == "PATCH" else "sent by default"
        lines.append(f"Example body ({sent}): " + json.dumps(redact(ep.example_body))[:600])
    if ep.responses:
        lines.append(
            "Documented responses: "
            + "; ".join(f"{code} {desc}".strip() for code, desc in ep.responses.items())
        )
    return "\n".join(lines)


@never_raises
async def run_test_plan_text(
    tester: ApiTester, method: str, path: str, scenarios: list[dict | ScenarioArgs]
) -> str:
    ep = tester.require(method, path)
    if not isinstance(scenarios, list):
        raise TypeError("scenarios must be a list of test cases")
    parsed = [
        s if isinstance(s, ScenarioArgs) else ScenarioArgs.model_validate(s) for s in scenarios
    ]
    plan = [to_scenario(s) for s in parsed] or [Scenario(name="happy path")]
    results = await tester.run_plan(method, path, plan)
    header = f"{ep.method} {ep.path}, {len(results)} scenario(s):"
    budget = 2200 if len(results) == 1 else 400  # a full list fits; several stay short
    body = [f"{i}. {r.spoken_line(budget)}" for i, r in enumerate(results, 1)]
    bugs = [r for r in results if r.status and r.status >= 500]
    if bugs:
        body.append(f"Server errors found: {len(bugs)}. Point these out first.")
    return "\n".join([header, *body])


@never_raises
async def measure_latency_text(
    tester: ApiTester, method: str, path: str, samples: int, query: str = ""
) -> str:
    query_params = {k: _query_value(v) for k, v in _json_object(query, "query").items()}
    stats = await tester.measure_latency(method, path, int(samples or 10), query_params)
    return (
        f"{stats['endpoint']} over {stats['samples']} requests: "
        f"median {stats['p50_ms']} ms, p95 {stats['p95_ms']} ms, "
        f"fastest {stats['min_ms']} ms, slowest {stats['max_ms']} ms, "
        f"errors {stats['errors']}"
    )


@never_raises
async def send_webhook_text(
    tester: ApiTester,
    event_type: str,
    signature: str = "valid",
    replay: bool = False,
    order_id: str = "",
    payload: str = "normal",
    amount_cents: int | None = None,
) -> str:
    note = ""
    order_id = order_id.strip()
    if order_id.isdigit() and tester.is_sandbox:
        order_id = f"ord_{order_id}"  # "order 1002" said out loud; other APIs keep their ids
    if not order_id and payload != "missing_fields" and tester.is_sandbox:
        order_id, note = await tester.pick_order_for(event_type)
    results = await tester.send_webhook(
        event_type,
        order_id=order_id,
        signature=signature,
        payload=payload,
        amount_cents=amount_cents,  # None leaves it out; 0 is sent as 0
        replay=replay,
    )
    lines = [f"{i}. {r.spoken_line(400)}" for i, r in enumerate(results, 1)]
    return "\n".join([note, *lines] if note else lines)


@never_raises
async def sandbox_data_text(tester: ApiTester, action: str) -> str:
    state = await tester.sandbox(action)
    statuses = ", ".join(
        f"{n} {s.replace('_', ' ')}" for s, n in state.get("orders_by_status", {}).items()
    )
    done = {"reset": "Data reset to the starting set. ", "shuffle": "Data shuffled. "}.get(
        action, ""
    )
    return (
        f"{done}{state['products']} products ({state['in_stock']} in stock, "
        f"{state['out_of_stock']} sold out), {state['orders']} orders"
        + (f" ({statuses})" if statuses else "")
        + f", {state['webhook_deliveries']} webhook deliveries logged."
    )
