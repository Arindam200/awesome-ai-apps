"""Tests for the request runner and tool layer, run against the sandbox API in-process.

No API keys, no network and no voice: `uv run pytest`.
"""

import json

import pytest
from conftest import make_tester

from sandbox_api import app as sandbox
from sandbox_api.app import app
from tester.runner import Scenario, deep_merge, extract_error, summarize_body
from tester.spec import Spec
from tester.tools import (
    ScenarioArgs,
    describe_endpoint_text,
    list_endpoints_text,
    measure_latency_text,
    run_test_plan_schema,
    run_test_plan_text,
    sandbox_data_text,
    send_webhook_text,
)


# --------------------------------------------------------------------------- spec lookup
def test_spec_parses_checkout():
    spec = Spec(app.openapi())
    ep = spec.find("post", "/checkout")  # prefix-forgiving lookup
    assert ep and ep.path == "/api/checkout"
    assert ep.requires_auth
    assert {"cart", "cart.items", "payment.number", "shipping_address.country"} <= set(
        ep.required_fields
    )
    assert ep.example_body["cart"]["items"][0]["product_id"] == "sku_mug"
    assert spec.is_sandbox


@pytest.mark.parametrize(
    ("method", "path", "template", "params"),
    [
        ("GET", "/api/orders/1001", "/api/orders/{order_id}", {"order_id": "1001"}),
        ("get", "api/orders/ord_1002/", "/api/orders/{order_id}", {"order_id": "ord_1002"}),
        ("GET", "/orders/ord_1002", "/api/orders/{order_id}", {"order_id": "ord_1002"}),
        ("GET", "/api/orders/{order_id}", "/api/orders/{order_id}", {}),
        ("POST", "/api/orders/1003/cancel", "/api/orders/{order_id}/cancel", {"order_id": "1003"}),
        ("GET", "/api/products/search", "/api/products/search", {}),  # literal beats {param}
        ("GET", "/api/products/sku_mug", "/api/products/{product_id}", {"product_id": "sku_mug"}),
        ("DELETE", "/products/sku_cap", "/api/products/{product_id}", {"product_id": "sku_cap"}),
        ("GET", "/api/products", "/api/products", {}),
        ("GET", "/orders", "/api/orders", {}),
    ],
)
def test_concrete_paths_match_templates(method, path, template, params):
    ep, found = Spec(app.openapi()).match(method, path)
    assert (ep.path, found) == (template, params)


def test_misses_explain_themselves():
    spec = Spec(app.openapi())
    assert spec.match("GET", "/api/nothing") is None
    assert "supports POST" in spec.explain_miss("GET", "/api/checkout")
    assert "Closest: /api/orders" in spec.explain_miss("GET", "/api/order")
    assert spec.match("GET", "/sku_mug") is None  # too vague: no literal segment matched


# --------------------------------------------------------------------------- runner
async def test_happy_path(tester):
    [r] = await tester.run_plan("POST", "/api/checkout", [Scenario(name="happy path")])
    assert r.status == 201
    assert r.response_body["total_cents"] == 2400
    assert "status=pending_payment" in r.spoken_line()


async def test_expired_token_and_empty_cart(tester):
    expired, empty = await tester.run_plan(
        "POST",
        "/api/checkout",
        [
            Scenario(name="expired token", auth="expired"),
            Scenario(name="empty cart", body_patch={"cart.items": []}),
        ],
    )
    assert (expired.status, expired.error_code, expired.verdict) == (
        401,
        "token_expired",
        "as expected",
    )
    assert (empty.status, empty.error_code, empty.fields) == (422, "empty_cart", ["cart.items"])


async def test_planted_coupon_bug_is_reported_as_server_error(tester):
    [r] = await tester.run_plan(
        "POST",
        "/api/checkout",
        [Scenario(name="spring coupon", body_patch={"coupon_code": "SPRING25"})],
    )
    assert r.status == 500
    assert r.verdict == "server error, likely a bug"


async def test_removed_field_shows_up_as_failing_field(tester):
    [r] = await tester.run_plan(
        "POST", "/api/checkout", [Scenario(name="no cvc", remove_fields=["payment.cvc"])]
    )
    assert r.status == 422 and "payment.cvc" in r.fields


async def test_concrete_path_and_query_string(tester):
    [r] = await tester.run_plan("GET", "/api/orders/1002", [Scenario(name="get order")])
    assert r.status == 200 and r.response_body["id"] == "ord_1002"
    assert r.where == "/api/orders/1002"
    [r] = await tester.run_plan("GET", "/api/products?in_stock=false", [Scenario(name="sold out")])
    assert r.response_body["total"] == 2


async def test_patch_sends_only_the_named_fields(tester):
    [r] = await tester.run_plan(
        "PATCH", "/api/products/sku_cap", [Scenario(name="restock", body_patch={"stock": 9})]
    )
    assert r.status == 200 and r.request_body == {"stock": 9}
    assert sandbox.store.products["sku_cap"]["name"] == "Baseball Cap"


async def test_post_without_a_body_sends_none(tester):
    [r] = await tester.run_plan("POST", "/api/orders/ord_1002/cancel", [Scenario(name="cancel")])
    assert r.status == 200 and r.request_body is None


async def test_latency_summary(tester):
    stats = await tester.measure_latency("GET", "/api/products/sku_mug", samples=3)
    assert stats["samples"] == 3 and stats["errors"] == 0
    assert stats["endpoint"] == "GET /api/products/sku_mug"
    assert stats["min_ms"] <= stats["p50_ms"] <= stats["max_ms"]


async def test_webhook_matrix(tester):
    good = await tester.send_webhook("payment.succeeded", "ord_1002", replay=True)
    assert [(r.status, r.verdict) for r in good] == [(200, "ok"), (409, "as expected")]
    cases = {
        ("invalid", "normal"): (401, "bad_signature"),
        ("missing", "normal"): (401, "missing_signature"),
        ("stale", "normal"): (401, "timestamp_too_old"),
        ("valid", "malformed"): (400, "malformed_payload"),
        ("valid", "missing_fields"): (422, "missing_fields"),
    }
    for (signature, payload), (status, code) in cases.items():
        [r] = await tester.send_webhook(
            "order.shipped", "ord_1001", signature=signature, payload=payload
        )
        assert (r.status, r.error_code, r.verdict) == (status, code, "as expected"), signature
    [unknown] = await tester.send_webhook("customer.deleted", "ord_1001")
    assert (unknown.status, unknown.error_code) == (422, "unknown_event_type")


async def test_writes_are_allowed_only_on_the_sandbox(tester):
    tester.check_allowed("DELETE", "http://sandbox.test/api/products/sku_mug")  # no error
    with pytest.raises(PermissionError):
        tester.check_allowed("GET", "https://example.com/api")

    other = dict(app.openapi())
    other["info"] = {"title": "Someone's real API"}
    real = make_tester(spec=Spec(other))
    with pytest.raises(PermissionError, match="ALLOW_WRITES"):
        real.check_allowed("DELETE", "http://sandbox.test/api/products/sku_mug")
    allowed = make_tester(spec=Spec(other), allow_writes=True)
    allowed.check_allowed("DELETE", "http://sandbox.test/api/products/sku_mug")
    await real.aclose()
    await allowed.aclose()


# --------------------------------------------------------------------------- body summaries
def test_summary_lists_records_and_hides_secrets():
    record = {"stock": 4, "id": "sku_a", "name": "A", "price_cents": 100}
    text = summarize_body({"products": [record] * 25, "total": 25}, budget=5000)
    assert "total=25" in text
    assert "products (25): [id=sku_a, name=A, price_cents=100, stock=4]" in text
    assert "and 5 more" in text
    secret = summarize_body({"access_token": "demo-valid-token", "expires_in": 3600})
    assert "demo-valid-token" not in secret and "access_token=(hidden)" in secret
    assert len(summarize_body({"x": "y" * 5000}, budget=200)) <= 200
    assert summarize_body(None) == "" and summarize_body({}) == ""


# --------------------------------------------------------------------------- tools
async def test_tool_text_is_short_and_has_no_secrets(tester):
    text = await run_test_plan_text(
        tester,
        "POST",
        "/api/checkout",
        [
            {"name": "expired token", "auth": "expired"},
            ScenarioArgs(name="empty cart", body_changes={"cart.items": []}),  # object, not string
        ],
    )
    assert "401" in text and "422" in text and "cart.items" in text
    assert "demo-valid-token" not in text and "{" not in text
    assert len(text) < 600


async def test_the_reported_order_lookup_now_answers(tester):
    """The bug report: `GET api/orders/1` raised LookupError and the agent heard nothing."""
    text = await run_test_plan_text(tester, "GET", "api/orders/1", [{"name": "order 1"}])
    assert "404" in text and "order_not_found" in text and "No order 1" in text
    text = await run_test_plan_text(tester, "GET", "/api/orders/1001", [{"name": "order 1001"}])
    assert "200" in text and "id=ord_1001" in text and "status=paid" in text


async def test_order_details_reach_the_agent(tester):
    text = await run_test_plan_text(
        tester,
        "GET",
        "/api/orders/{order_id}",
        [{"name": "one", "path_params": {"order_id": "ord_1003"}}],
    )
    assert "id=ord_1003" in text and "status=shipped" in text and "items (1)" in text
    assert "Zip Hoodie" in text and "total_cents=5400" in text


async def test_delete_then_get_through_tools(tester):
    deleted = await run_test_plan_text(
        tester, "DELETE", "/api/products/sku_tote", [{"name": "delete tote"}]
    )
    assert "200" in deleted and "deleted=true" in deleted
    gone = await run_test_plan_text(tester, "GET", "/api/products/sku_tote", [{"name": "get"}])
    assert "404" in gone and "product_not_found" in gone


@pytest.mark.parametrize(
    ("method", "path", "scenarios", "expected"),
    [
        ("GET", "/api/nothing", [{"name": "x"}], "No endpoint matches GET /api/nothing"),
        ("GET", "/api/checkout", [{"name": "x"}], "supports POST"),
        ("", "", [], "Both method and path are needed"),
        ("POST", "/api/checkout", [{"name": "x", "body_changes": "{oops"}], "not valid JSON"),
        ("POST", "/api/checkout", [{"name": "x", "query": "[1]"}], "must be a JSON object"),
        ("POST", "/api/checkout", [{"auth": "expired"}], "tool arguments were not valid"),
        ("POST", "/api/checkout", [{"name": "x", "auth": "admin"}], "arguments were not valid"),
        ("POST", "/api/checkout", "expired token", "scenarios must be a list"),
    ],
)
async def test_bad_calls_come_back_as_sentences(tester, method, path, scenarios, expected):
    text = await run_test_plan_text(tester, method, path, scenarios)
    assert text.startswith("Tool problem:") and expected in text


async def test_missing_path_param_without_example_is_explained():
    raw = {
        "openapi": "3.0.0",
        "info": {"title": "Bare"},
        "paths": {"/things/{thing_id}": {"get": {"summary": "One thing"}}},
    }
    t = make_tester(spec=Spec(raw))
    text = await run_test_plan_text(t, "GET", "/things/{thing_id}", [{"name": "x"}])
    assert "needs a value for thing_id" in text and "nothing was sent" in text
    await t.aclose()


async def test_webhook_tool_picks_a_fitting_order(tester):
    text = await send_webhook_text(tester, "payment.succeeded")
    assert "Used order ord_1002, which was pending payment" in text and "200" in text
    assert sandbox.store.orders["ord_1002"]["status"] == "paid"
    # No pending order is left, so the next payment event is refused, and the tool says why.
    text = await send_webhook_text(tester, "payment.succeeded")
    assert "No order is pending payment" in text and "409" in text
    text = await send_webhook_text(tester, "refund.created", order_id="1001", replay=True)
    assert "200" in text and "409" in text and "duplicate_event" in text
    text = await send_webhook_text(tester, "payment.succeeded", signature="nope")
    assert text.startswith("Tool problem:")


async def test_sandbox_data_tool(tester):
    await run_test_plan_text(tester, "DELETE", "/api/products/sku_mug", [{"name": "x"}])
    text = await sandbox_data_text(tester, "reset")
    assert text.startswith("Data reset") and "12 products (10 in stock, 2 sold out)" in text
    assert "sku_mug" in sandbox.store.products
    assert (await sandbox_data_text(tester, "shuffle")).startswith("Data shuffled")
    assert "orders" in await sandbox_data_text(tester, "status")

    other = dict(app.openapi())
    other["info"] = {"title": "Real API"}
    real = make_tester(spec=Spec(other))
    assert "only work on the bundled sandbox" in await sandbox_data_text(real, "reset")
    await real.aclose()


async def test_other_tools(tester):
    assert "Tool problem" in await describe_endpoint_text(tester, "GET", "/api/missing")
    described = await describe_endpoint_text(tester, "PATCH", "/api/products/sku_mug")
    assert "PATCH sends only the fields you set" in described
    latency = await measure_latency_text(tester, "GET", "/api/products", 2, '{"in_stock": false}')
    assert "GET /api/products over 2 requests" in latency and "errors 0" in latency
    assert "Tool problem" in await measure_latency_text(tester, "GET", "/nope/x", 2)
    listing = list_endpoints_text(tester)
    assert "DELETE /api/products/{product_id}" in listing
    assert "PATCH and DELETE are allowed" in listing


def test_tool_schema_has_no_refs():
    schema = json.dumps(run_test_plan_schema())
    assert "$ref" not in schema and "$defs" not in schema
    assert "path_params" in schema


def test_helpers():
    assert deep_merge({"a": {"b": 1, "c": 2}}, {"a.b": 5}) == {"a": {"b": 5, "c": 2}}
    assert extract_error({"detail": [{"loc": ["body", "x"], "msg": "required"}]})[2] == ["x"]


def test_only_real_secrets_are_hidden():
    text = summarize_body({"refresh_token": "abc", "token_type": "bearer", "api_key": "k", "n": 1})
    assert "refresh_token=(hidden)" in text and "api_key=(hidden)" in text
    assert "token_type=bearer" in text


async def test_the_whole_catalog_reaches_the_agent(tester):
    """A list the agent can't see the end of makes it say "there are no socks"."""
    text = await run_test_plan_text(tester, "GET", "/api/products", [{"name": "all"}])
    assert all(p["name"] in text for p in sandbox.store.products.values())
    assert "more" not in text and "cut short" not in text


async def test_cancel_says_what_went_back_in_stock(tester):
    """A voice call answered "the stock hasn't changed" after a cancel: it had no before value."""
    text = await run_test_plan_text(tester, "POST", "/api/orders/1002/cancel", [{"name": "cancel"}])
    assert "status=cancelled" in text
    assert "restocked (2): [product_id=sku_tee, quantity=1, stock_before=12, stock_now=13]" in text
