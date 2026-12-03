"""Send real HTTP requests for test scenarios, time them, and summarize the results.

Everything here is plain Python with no voice or LiveKit code, so it can be unit tested
and reused with any voice framework.
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import hmac
import json
import os
import re
import statistics
import time
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, quote, urlparse

import httpx

from .spec import Endpoint, Spec

AUTH_MODES = ("valid", "expired", "none", "malformed")
# Blocked on real APIs unless ALLOW_WRITES=true. Always allowed on the bundled sandbox.
BLOCKED_METHODS = {"PUT", "PATCH", "DELETE"}
MAX_SCENARIOS = 6
MAX_LATENCY_SAMPLES = 30
WEBHOOK_SIGNATURES = ("valid", "invalid", "missing", "stale")
WEBHOOK_PAYLOADS = ("normal", "malformed", "missing_fields")
# Which order state each sandbox event needs, so a webhook test can pick a fitting order.
EVENT_NEEDS_STATUS = {
    "payment.succeeded": "pending_payment",
    "payment.failed": "pending_payment",
    "refund.created": "paid",
    "order.shipped": "paid",
}


@dataclass
class Settings:
    base_url: str
    spec_source: str
    valid_token: str
    expired_token: str
    allowed_hosts: set[str]
    allow_writes: bool = False
    timeout_s: float = 15.0
    webhook_url: str = ""
    webhook_secret: str = ""
    webhook_header: str = "X-Signature"
    webhook_timestamp_header: str = "X-Timestamp"
    inspector_url: str = ""
    # Hosts where the bundled sandbox may run. Its writes, reset and shuffle are only
    # allowed when the request target is one of these, not just because the spec says so.
    sandbox_hosts: set[str] = field(default_factory=lambda: {"localhost", "127.0.0.1", "::1"})

    @classmethod
    def from_env(cls) -> Settings:
        base = os.getenv("TARGET_BASE_URL", "http://localhost:8000").rstrip("/")
        hosts = {urlparse(base).hostname or ""}
        hosts |= {h.strip() for h in os.getenv("ALLOWED_HOSTS", "").split(",") if h.strip()}
        return cls(
            base_url=base,
            spec_source=os.getenv("OPENAPI_SPEC", f"{base}/openapi.json"),
            valid_token=os.getenv("TEST_TOKEN_VALID", "demo-valid-token"),
            expired_token=os.getenv("TEST_TOKEN_EXPIRED", "demo-expired-token"),
            allowed_hosts=hosts,
            allow_writes=os.getenv("ALLOW_WRITES", "false").lower() == "true",
            webhook_url=os.getenv("WEBHOOK_URL", f"{base}/api/webhooks/payment"),
            webhook_secret=os.getenv("WEBHOOK_SECRET", "whsec_demo_secret"),
            webhook_header=os.getenv("WEBHOOK_SIGNATURE_HEADER", "X-Signature"),
            # Empty means "sign the body only" (no timestamp header).
            webhook_timestamp_header=os.getenv("WEBHOOK_TIMESTAMP_HEADER", "X-Timestamp"),
            inspector_url=os.getenv("INSPECTOR_URL", "http://localhost:8000").rstrip("/"),
        )


@dataclass
class Scenario:
    name: str
    auth: str = "valid"
    body_patch: dict = field(default_factory=dict)
    remove_fields: list[str] = field(default_factory=list)
    query: dict = field(default_factory=dict)
    path_params: dict = field(default_factory=dict)
    expect_status: int | None = None


@dataclass
class Result:
    scenario: str
    method: str
    url: str
    status: int | None
    ms: float
    error_code: str = ""
    error_message: str = ""
    fields: list[str] = field(default_factory=list)
    expected: int | None = None
    request_body: Any = None
    response_body: Any = None
    where: str = ""  # the concrete path, when the endpoint has path parameters

    @property
    def path(self) -> str:
        return urlparse(self.url).path

    @property
    def verdict(self) -> str:
        if self.status is None:
            return "no response"
        if self.status >= 500:
            return "server error, likely a bug"
        if self.expected is None:
            return "ok" if self.status < 400 else "rejected"
        if self.status == self.expected or (
            self.expected < 100 and self.status // 100 == self.expected
        ):
            return "as expected"
        return f"unexpected, wanted {self.expected}"

    def spoken_line(self, body_budget: int = 600) -> str:
        label = f"{self.scenario} ({self.method} {self.where})" if self.where else self.scenario
        if self.status is None:
            return f"{label}: no response ({self.error_message})"
        line = f"{label}: {self.status} in {round(self.ms)} ms, {self.verdict}"
        if self.error_code or self.error_message:
            line += f". Error {self.error_code}: {self.error_message}".rstrip(": ")
        if self.fields:
            line += f". Failing fields: {', '.join(self.fields)}"
        if self.status < 400 and body_budget > 0:
            summary = summarize_body(self.response_body, body_budget)
            if summary:
                line += f". Response: {summary}"
        return line


# --------------------------------------------------------------------------- body summaries
SECRET_WORDS = ("secret", "password", "signature", "authorization", "api_key", "apikey")
# Fields that usually identify a record, said first so the model sees them even when cut.
KEY_FIELDS = (
    "id",
    "name",
    "status",
    "outcome",
    "type",
    "order_status",
    "previous_status",
    "total",
    "total_cents",
    "price_cents",
    "stock",
    "category",
    "product_id",
    "quantity",
)
MAX_LIST_ITEMS = 20


CARD_WORDS = ("cvc", "cvv", "card_number", "cardnumber", "pan")
CARD_PARENTS = ("payment", "card", "payment_method", "source")


def _is_secret(key: Any, parent: Any = "") -> bool:
    lowered = str(key).lower()
    if lowered in CARD_WORDS or (lowered == "number" and str(parent).lower() in CARD_PARENTS):
        return True
    return lowered.endswith("token") or any(word in lowered for word in SECRET_WORDS)


def redact(value: Any, parent: Any = "") -> Any:
    """A copy with the value of every secret-looking field hidden, at any depth.

    A secret field is hidden whole, even when it holds an object or a list. Card numbers
    and CVCs count as secrets; card_last4 stays visible.
    """
    if isinstance(value, dict):
        return {
            k: "(hidden)" if _is_secret(k, parent) and v not in (None, "", [], {}) else redact(v, k)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(v, parent) for v in value]
    return value


def _scalar(key: str, value: Any) -> str:
    if value and _is_secret(key):
        return "(hidden)"
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    text = str(value)
    return text if len(text) <= 60 else text[:57] + "..."


def _ordered(obj: dict) -> list[str]:
    keys = list(obj)
    return sorted(
        keys, key=lambda k: (KEY_FIELDS.index(k) if k in KEY_FIELDS else 99, keys.index(k))
    )


def _record(obj: dict, max_fields: int) -> str:
    parts = []
    for key in _ordered(obj)[:max_fields]:
        value = obj[key]
        if isinstance(value, dict):
            inner = ", ".join(
                f"{k}={_scalar(k, v)}" for k, v in value.items() if not isinstance(v, (dict, list))
            )
            parts.append(f"{key} ({inner})")
        elif isinstance(value, list):
            parts.append(f"{key}: {len(value)} item{'s' if len(value) != 1 else ''}")
        else:
            parts.append(f"{key}={_scalar(key, value)}")
    return ", ".join(parts)


def _listing(key: str, items: list) -> str:
    if not items:
        return f"{key}: none"
    shown = items[:MAX_LIST_ITEMS]
    if all(isinstance(i, dict) for i in shown):
        text = "; ".join(f"[{_record(i, 5)}]" for i in shown)
    else:
        text = ", ".join(_scalar(key, i) for i in shown)
    more = f"; and {len(items) - len(shown)} more" if len(items) > len(shown) else ""
    return f"{key} ({len(items)}): {text}{more}"


def summarize_body(body: Any, budget: int = 600) -> str:
    """A short, readable digest of a JSON response, so the agent knows what came back.

    Secrets are hidden, long lists are cut to the first few records, and each record's
    identifying fields (id, name, status, totals) come first.
    """
    if body is None or body == "" or body == {}:
        return ""
    body = redact(body)
    if isinstance(body, dict):
        parts = []
        for key in _ordered(body):
            value = body[key]
            if isinstance(value, list):
                parts.append(_listing(key, value))
            elif isinstance(value, dict):
                parts.append(f"{key}: {_record(value, 8)}")
            else:
                parts.append(f"{key}={_scalar(key, value)}")
        text = ", ".join(parts)
    elif isinstance(body, list):
        text = _listing("items", body)
    else:
        text = " ".join(str(body).split())
    return text if len(text) <= budget else text[: budget - 12].rstrip(" ,;") + " (cut short)"


# --------------------------------------------------------------------------- helpers
def deep_merge(base: Any, patch: dict) -> Any:
    """Merge `patch` into a copy of `base`. Dotted keys ("payment.cvc") reach nested fields.

    A number steps into an existing list ("cart.items.0.quantity" or "cart.items[0].quantity"),
    so lists stay lists.
    """
    out = copy.deepcopy(base) if isinstance(base, dict) else {}
    for key, value in patch.items():
        target, parts = out, split_path(key)
        for part in parts[:-1]:
            if isinstance(target, list):
                target = target[_list_index(target, part, key)]
                continue
            if not isinstance(target.get(part), (dict, list)):
                target[part] = {}
            target = target[part]
        last = parts[-1]
        if isinstance(target, list):
            target[_list_index(target, last, key)] = value
        elif isinstance(value, dict) and isinstance(target.get(last), dict):
            target[last] = deep_merge(target[last], value)
        else:
            target[last] = value
    return out


def split_path(dotted: str) -> list[str]:
    """ "cart.items[0].quantity" and "cart.items.0.quantity" both give the same parts."""
    return re.sub(r"\[(\d+)\]", lambda m: "." + m.group(1), dotted).split(".")


def _list_index(items: list, part: str, key: str) -> int:
    if not part.isdigit() or int(part) >= len(items):
        raise ValueError(
            f"{key}: {part!r} is not a position in a list of {len(items)}, nothing was sent"
        )
    return int(part)


def remove_path(body: Any, dotted: str) -> None:
    parts, target = split_path(dotted), body
    for part in parts[:-1]:
        if isinstance(target, dict):
            target = target.get(part)
        elif isinstance(target, list) and part.isdigit() and int(part) < len(target):
            target = target[int(part)]
        else:
            return
    if isinstance(target, dict):
        target.pop(parts[-1], None)


def extract_error(body: Any) -> tuple[str, str, list[str]]:
    """Pull a code, message and failing fields out of the most common error shapes."""
    if not isinstance(body, dict):
        return "", str(body)[:120] if body else "", []
    err = body.get("error", body)
    if isinstance(err, str):
        return "", err[:160], []
    if not isinstance(err, dict):  # {"error": null}, a list, a number...
        err = {}
    code = str(err.get("code") or err.get("type") or "")
    message = str(err.get("message") or err.get("detail") or err.get("title") or "")
    raw_fields = err.get("fields")
    fields = [str(f) for f in raw_fields] if isinstance(raw_fields, list) else []
    detail = body.get("detail")
    if isinstance(detail, list):  # FastAPI / pydantic default 422 shape
        items = [d for d in detail if isinstance(d, dict)]
        fields = [
            ".".join(str(p) for p in d.get("loc") or [] if p != "body")
            for d in items
            if isinstance(d.get("loc") or [], list)
        ]
        message = "; ".join(str(d.get("msg", "")) for d in items)
    errors = body.get("errors")
    if isinstance(errors, dict):  # Rails / Laravel style {"errors": {"field": [...]}}
        fields = list(errors)
    return code, message[:160], fields


def _query_dict(query: str) -> dict:
    """Query string to a dict. A repeated key (id=a&id=b) keeps all its values, as a list."""
    values: dict[str, list[str]] = {}
    for key, value in parse_qsl(query):
        values.setdefault(key, []).append(value)
    return {k: v[0] if len(v) == 1 else v for k, v in values.items()}


def default_expectation(ep: Endpoint, scenario: Scenario) -> int | None:
    if scenario.expect_status:
        return scenario.expect_status
    if ep.requires_auth and scenario.auth != "valid":
        return 401
    return None


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(pct / 100 * (len(ordered) - 1))))
    return ordered[index]


# --------------------------------------------------------------------------- runner
class ApiTester:
    def __init__(self, settings: Settings | None = None, spec: Spec | None = None):
        self.settings = settings or Settings.from_env()
        self._spec = spec
        self._client = httpx.AsyncClient(timeout=self.settings.timeout_s)

    @property
    def spec(self) -> Spec:
        if self._spec is None:
            self._spec = Spec.load(self.settings.spec_source)
        return self._spec

    @property
    def is_sandbox(self) -> bool:
        host = urlparse(self.settings.base_url).hostname or ""
        return self.spec.is_sandbox and host in self.settings.sandbox_hosts

    async def aclose(self) -> None:
        await self._client.aclose()

    # ---------------------------------------------------------------- safety
    def check_allowed(self, method: str, url: str) -> None:
        host = urlparse(url).hostname or ""
        if host not in self.settings.allowed_hosts:
            raise PermissionError(f"{host} is not in the allowed hosts list")
        if method in BLOCKED_METHODS and not (self.settings.allow_writes or self.is_sandbox):
            raise PermissionError(
                f"{method} requests are blocked on this API, nothing was sent. "
                "The developer can set ALLOW_WRITES=true in .env to enable them"
            )

    @staticmethod
    def check_body_changes(ep: Endpoint, scenario: Scenario) -> None:
        """Field changes only make sense for a JSON object body. Refuse them before sending."""
        if not scenario.body_patch or ep.method == "PATCH":
            return
        base = ep.example_body
        if base is not None and not isinstance(base, dict):
            kind = "list" if isinstance(base, list) else type(base).__name__
            raise ValueError(
                f"{ep.key} takes a JSON {kind}, not an object, so field changes like "
                f"{', '.join(scenario.body_patch)} can't be applied. Nothing was sent"
            )
        deep_merge(base or {}, scenario.body_patch)  # a bad list position fails before sending

    def _headers(self, auth: str) -> dict:
        token = {
            "valid": self.settings.valid_token,
            "expired": self.settings.expired_token,
            "malformed": "not-a-real-token",
        }.get(auth)
        if auth == "malformed":
            return {"Authorization": f"Token {token}"}
        return {"Authorization": f"Bearer {token}"} if token else {}

    def _url(self, ep: Endpoint, path_params: dict) -> str:
        path = ep.path
        for name in re.findall(r"{([^}]+)}", ep.path):
            value = path_params.get(name)
            if value in (None, ""):
                value = ep.example_path_params.get(name)
            if value in (None, ""):
                example = ep.path.replace("{" + name + "}", "<" + name + ">")
                raise ValueError(
                    f"{ep.key} needs a value for {name}, nothing was sent. "
                    f"Put it in the path, e.g. {example}"
                )
            path = path.replace("{" + name + "}", quote(str(value), safe=""))
        return self.settings.base_url + path

    # ---------------------------------------------------------------- core
    async def send(self, ep: Endpoint, scenario: Scenario) -> Result:
        url = self._url(ep, scenario.path_params)
        self.check_allowed(ep.method, url)
        body = None
        has_changes = bool(scenario.body_patch or scenario.remove_fields)
        if ep.method in ("POST", "PUT", "PATCH") and (ep.example_body is not None or has_changes):
            self.check_body_changes(ep, scenario)
            # PATCH starts empty, so only the fields the user named are changed.
            base = {} if ep.method == "PATCH" else ep.example_body
            if base is None or isinstance(base, dict):
                body = deep_merge(base or {}, scenario.body_patch)
            else:  # a JSON list or a single value: send it as the spec gives it
                body = copy.deepcopy(base)
            for dotted in scenario.remove_fields:
                remove_path(body, dotted)
        where = urlparse(url).path if "{" in ep.path else ""

        start = time.perf_counter()
        try:
            resp = await self._client.request(
                ep.method,
                url,
                json=body,
                params=scenario.query or None,
                headers=self._headers(scenario.auth),
            )
        except httpx.HTTPError as exc:
            result = Result(
                scenario.name,
                ep.method,
                url,
                None,
                (time.perf_counter() - start) * 1000,
                error_message=type(exc).__name__,
                request_body=body,
                where=where,
            )
            await self.publish(result)
            return result
        ms = (time.perf_counter() - start) * 1000
        try:
            payload = resp.json()
        except ValueError:
            payload = resp.text[:500]
        code, message, fields = extract_error(payload) if resp.status_code >= 400 else ("", "", [])
        result = Result(
            scenario.name,
            ep.method,
            url,
            resp.status_code,
            ms,
            code,
            message,
            fields,
            default_expectation(ep, scenario),
            body,
            payload,
            where,
        )
        await self.publish(result)
        return result

    async def run_plan(self, method: str, path: str, scenarios: list[Scenario]) -> list[Result]:
        ep, path_params, query = self.resolve(method, path)
        plan = [
            dataclasses.replace(
                s, path_params={**path_params, **s.path_params}, query={**query, **s.query}
            )
            for s in (scenarios[:MAX_SCENARIOS] or [Scenario(name="happy path")])
        ]
        for s in plan:  # check every scenario before sending anything
            self.check_allowed(ep.method, self._url(ep, s.path_params))
            self.check_body_changes(ep, s)
        return [await self.send(ep, s) for s in plan]

    async def measure_latency(
        self,
        method: str,
        path: str,
        samples: int = 10,
        query: dict | None = None,
        path_params: dict | None = None,
    ) -> dict:
        ep, found_params, found_query = self.resolve(method, path)
        params = {**found_params, **(path_params or {})}
        query = {**found_query, **(query or {})}
        url = self._url(ep, params)
        self.check_allowed(ep.method, url)
        samples = max(1, min(samples, MAX_LATENCY_SAMPLES))
        timings, statuses = [], []
        for i in range(samples):
            r = await self.send(
                ep, Scenario(name=f"latency #{i + 1}", query=query, path_params=params)
            )
            timings.append(r.ms)
            statuses.append(r.status)
        return {
            "endpoint": f"{ep.method} {urlparse(url).path}",
            "samples": samples,
            "p50_ms": round(statistics.median(timings)),
            "p95_ms": round(percentile(timings, 95)),
            "min_ms": round(min(timings)),
            "max_ms": round(max(timings)),
            "errors": sum(1 for s in statuses if s is None or s >= 400),
        }

    async def send_webhook(
        self,
        event_type: str,
        order_id: str = "",
        signature: str = "valid",
        payload: str = "normal",
        amount_cents: int | None = None,
        replay: bool = False,
        event_id: str = "",
    ) -> list[Result]:
        """Deliver one test webhook (and optionally the same one again) and report each try.

        signature: valid, invalid (wrong secret), missing, or stale (signed an hour ago).
        payload: normal, malformed (cut-off JSON) or missing_fields (no order_id).
        """
        if signature not in WEBHOOK_SIGNATURES:
            raise ValueError(f"signature must be one of {', '.join(WEBHOOK_SIGNATURES)}")
        if payload not in WEBHOOK_PAYLOADS:
            raise ValueError(f"payload must be one of {', '.join(WEBHOOK_PAYLOADS)}")
        if not event_type:
            raise ValueError("event_type is needed, e.g. payment.succeeded")
        if signature == "stale" and not self.settings.webhook_timestamp_header:
            raise ValueError(
                "A stale signature can't be tested: WEBHOOK_TIMESTAMP_HEADER is empty, so "
                "webhooks are signed without a timestamp. Nothing was sent"
            )
        url = self.settings.webhook_url
        self.check_allowed("POST", url)
        event: dict[str, Any] = {
            "id": event_id or f"evt_{uuid.uuid4().hex[:10]}",
            "type": event_type,
            "order_id": order_id or "ord_test",
        }
        if amount_cents is not None:
            event["amount_cents"] = amount_cents
        if payload == "missing_fields":
            event.pop("order_id")
        raw = json.dumps(event).encode()
        if payload == "malformed":
            raw = raw[: len(raw) // 2]  # cut off mid-way, like a truncated delivery

        timestamp = str(int(time.time()) - (3600 if signature == "stale" else 0))
        ts_header = self.settings.webhook_timestamp_header
        signed = (timestamp.encode() + b"." + raw) if ts_header else raw
        good = (
            "sha256="
            + hmac.new(self.settings.webhook_secret.encode(), signed, hashlib.sha256).hexdigest()
        )
        headers = {"Content-Type": "application/json"}
        if ts_header:
            headers[ts_header] = timestamp
        if signature in ("valid", "stale"):
            headers[self.settings.webhook_header] = good
        elif signature == "invalid":
            headers[self.settings.webhook_header] = "sha256=" + "0" * 64

        expected = None
        if signature != "valid":
            expected = 401
        elif payload == "malformed":
            expected = 400
        elif payload == "missing_fields":
            expected = 422

        label = f"{event_type} for {event.get('order_id', 'no order')}, {signature} signature"
        if payload != "normal":
            label += f", {payload.replace('_', ' ')} payload"
        results: list[Result] = []
        for attempt in ["first delivery", "replay"] if replay else ["delivery"]:
            if attempt == "replay":
                first = results[0]
                expected = 409 if first.status and first.status < 300 else first.expected
            start = time.perf_counter()
            try:
                resp = await self._client.post(url, content=raw, headers=headers)
            except httpx.HTTPError as exc:
                result = Result(
                    f"{label}, {attempt}",
                    "POST",
                    url,
                    None,
                    (time.perf_counter() - start) * 1000,
                    error_message=type(exc).__name__,
                    request_body=event,
                )
                await self.publish(result)
                results.append(result)
                continue
            ms = (time.perf_counter() - start) * 1000
            try:
                body = resp.json()
            except ValueError:
                body = resp.text[:500]
            code, message, fields = extract_error(body) if resp.status_code >= 400 else ("", "", [])
            result = Result(
                f"{label}, {attempt}",
                "POST",
                url,
                resp.status_code,
                ms,
                code,
                message,
                fields,
                expected,
                event,
                body,
            )
            await self.publish(result)
            results.append(result)
        return results

    async def pick_order_for(self, event_type: str) -> tuple[str, str]:
        """On the sandbox, find an order a webhook event can apply to.

        Returns (order id, note). When no order is in the right state, the newest order is
        used and the note says so (the API is then expected to refuse the event).
        """
        wanted = EVENT_NEEDS_STATUS.get(event_type, "paid")
        url = f"{self.settings.base_url}/api/orders"
        headers = self._headers("valid")
        # A refund also applies to a shipped order, so try that before giving up.
        states = [wanted, "shipped"] if event_type == "refund.created" else [wanted]
        for state in states:
            resp = await self._client.get(
                url, params={"status": state, "limit": 1}, headers=headers
            )
            orders = resp.json().get("orders", []) if resp.status_code == 200 else []
            if orders:
                spoken = state.replace("_", " ")
                return orders[0]["id"], f"Used order {orders[0]['id']}, which was {spoken}."
        resp = await self._client.get(url, params={"limit": 1}, headers=headers)
        orders = resp.json().get("orders", []) if resp.status_code == 200 else []
        if not orders:
            return "", "There are no orders in the sandbox, so the event names no real order."
        newest = orders[0]
        return newest["id"], (
            f"No order is {wanted.replace('_', ' ')}, so used the newest order {newest['id']}, "
            f"which is {newest['status'].replace('_', ' ')}."
        )

    async def sandbox(self, action: str) -> dict:
        """Reset, shuffle or read the bundled sandbox's data. Refuses on any other API."""
        if action not in ("reset", "shuffle", "status"):
            raise ValueError("action must be reset, shuffle or status")
        if not self.is_sandbox:
            raise PermissionError(
                f"Reset and shuffle only work on the bundled sandbox, not on {self.spec.title}"
            )
        url = f"{self.settings.base_url}/sandbox/{'state' if action == 'status' else action}"
        self.check_allowed("POST", url)
        resp = await (self._client.get(url) if action == "status" else self._client.post(url))
        resp.raise_for_status()
        return resp.json()

    def resolve(self, method: str, path: str) -> tuple[Endpoint, dict, dict]:
        """Find the endpoint for a method and path. Returns (endpoint, path params, query).

        `path` may be the template, a concrete path ("/api/orders/ord_1001"), or carry a
        query string ("/api/products?category=apparel").
        """
        if not method or not path:
            raise ValueError("Both method and path are needed, e.g. GET /api/products")
        path_only, _, query = path.strip().partition("?")
        found = self.spec.match(method, path_only)
        if not found:
            raise LookupError(self.spec.explain_miss(method, path_only))
        ep, params = found
        return ep, params, _query_dict(query)

    def require(self, method: str, path: str) -> Endpoint:
        return self.resolve(method, path)[0]

    # ---------------------------------------------------------------- inspector
    async def publish(self, result: Result) -> None:
        await self.publish_event(
            {
                "kind": "request",
                "scenario": result.scenario,
                "method": result.method,
                "url": result.url,
                "status": result.status,
                "ms": round(result.ms),
                "verdict": result.verdict,
                "error_code": result.error_code,
                "error_message": result.error_message,
                "fields": result.fields,
                "request_body": redact(result.request_body),
                "response_body": redact(result.response_body),
            }
        )

    async def publish_event(self, event: dict) -> None:
        if not self.settings.inspector_url:
            return
        try:
            await self._client.post(
                f"{self.settings.inspector_url}/inspector/log", json=event, timeout=2
            )
        except httpx.HTTPError:
            pass  # the inspector is optional; never fail a test because it's not running
