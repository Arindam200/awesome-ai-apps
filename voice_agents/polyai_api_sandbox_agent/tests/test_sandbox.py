"""The sandbox behaves like a real shop: data changes, and every rule gives a precise error."""

import asyncio
import hashlib
import hmac
import json
import time

from conftest import AUTH, TEST_WEBHOOK_SECRET

from sandbox_api import app as sandbox

CHECKOUT = {
    "cart": {"items": [{"product_id": "sku_mug", "quantity": 2}]},
    "payment": {"number": "4242424242424242", "exp_month": 12, "exp_year": 2030, "cvc": "123"},
    "shipping_address": {
        "name": "Ada Lovelace",
        "line1": "10 Market Street",
        "city": "London",
        "postal_code": "EC1A 1BB",
        "country": "GB",
    },
}


def checkout_body(items=None, **changes):
    body = json.loads(json.dumps(CHECKOUT))
    if items is not None:
        body["cart"]["items"] = items
    body.update(changes)
    return body


def stock(pid):
    return sandbox.store.products[pid]["stock"]


def signed(event, *, ts=None, secret=TEST_WEBHOOK_SECRET, raw=None):
    raw = raw if raw is not None else json.dumps(event).encode()
    ts = str(ts if ts is not None else int(time.time()))
    sig = (
        "sha256=" + hmac.new(secret.encode(), ts.encode() + b"." + raw, hashlib.sha256).hexdigest()
    )
    return raw, {"X-Signature": sig, "X-Timestamp": ts, "Content-Type": "application/json"}


async def post_webhook(api, event, **kw):
    raw, headers = signed(event, **kw)
    return await api.post("/api/webhooks/payment", content=raw, headers=headers)


def error_code(resp):
    return resp.json()["error"]["code"]


# --------------------------------------------------------------------------- seed data
async def test_seed_data(api):
    state = (await api.get("/sandbox/state")).json()
    assert state["products"] == 12 and state["orders"] == 5
    assert state["out_of_stock"] == 2  # cap and pens
    assert state["orders_by_status"] == {
        "pending_payment": 1,
        "paid": 2,
        "shipped": 1,
        "cancelled": 1,
    }


async def test_openapi_marks_the_sandbox_and_hides_controls(api):
    spec = (await api.get("/openapi.json")).json()
    assert spec["info"]["x-sandbox"] is True
    assert not any(p.startswith("/sandbox") for p in spec["paths"])
    assert {"get", "patch", "delete"} <= set(spec["paths"]["/api/products/{product_id}"])


# --------------------------------------------------------------------------- products
async def test_list_filters_and_paging(api):
    sold_out = (await api.get("/api/products", params={"in_stock": "false"})).json()
    assert {p["id"] for p in sold_out["products"]} == {"sku_cap", "sku_pens"}
    apparel = (await api.get("/api/products", params={"category": "apparel"})).json()
    assert apparel["total"] == 4
    page = (await api.get("/api/products", params={"limit": 5, "offset": 10})).json()
    assert page["total"] == 12 and len(page["products"]) == 2
    bad = await api.get("/api/products", params={"limit": 0})
    assert bad.status_code == 422 and error_code(bad) == "validation_failed"
    assert bad.json()["error"]["fields"] == ["limit"]


async def test_search_and_get(api):
    found = (await api.get("/api/products/search", params={"q": "MUG"})).json()
    assert [p["id"] for p in found["results"]] == ["sku_mug"]
    assert (await api.get("/api/products/sku_tee")).json()["name"] == "Logo T-Shirt"
    missing = await api.get("/api/products/sku_nope")
    assert missing.status_code == 404 and error_code(missing) == "product_not_found"


async def test_create_product(api):
    body = {"name": "Enamel Pin", "category": "Accessories", "price_cents": 800, "stock": 50}
    first = await api.post("/api/products", json=body, headers=AUTH)
    again = await api.post("/api/products", json=body, headers=AUTH)
    assert (first.status_code, first.json()["id"], first.json()["category"]) == (
        201,
        "sku_enamel_pin",
        "accessories",
    )
    assert again.json()["id"] == "sku_enamel_pin_2"  # generated ids never collide
    assert (await api.get("/sandbox/state")).json()["products"] == 14

    taken = await api.post("/api/products", json={**body, "id": "sku_mug"}, headers=AUTH)
    assert taken.status_code == 409 and error_code(taken) == "product_exists"
    no_auth = await api.post("/api/products", json=body)
    assert no_auth.status_code == 401
    bad = await api.post(
        "/api/products", json={**body, "price_cents": 0, "colour": "red"}, headers=AUTH
    )
    assert bad.status_code == 422 and set(bad.json()["error"]["fields"]) == {
        "price_cents",
        "colour",
    }


async def test_update_product(api):
    resp = await api.patch(
        "/api/products/sku_cap", json={"stock": 15, "price_cents": 2000}, headers=AUTH
    )
    assert resp.status_code == 200
    assert (resp.json()["stock"], resp.json()["price_cents"], resp.json()["name"]) == (
        15,
        2000,
        "Baseball Cap",
    )
    empty = await api.patch("/api/products/sku_cap", json={}, headers=AUTH)
    assert empty.status_code == 422 and error_code(empty) == "no_changes"
    null = await api.patch("/api/products/sku_cap", json={"stock": None}, headers=AUTH)
    assert null.status_code == 422 and error_code(null) == "null_value"
    negative = await api.patch("/api/products/sku_cap", json={"stock": -1}, headers=AUTH)
    assert negative.status_code == 422 and negative.json()["error"]["fields"] == ["stock"]
    missing = await api.patch("/api/products/sku_nope", json={"stock": 1}, headers=AUTH)
    assert missing.status_code == 404
    expired = await api.patch(
        "/api/products/sku_cap",
        json={"stock": 1},
        headers={"Authorization": "Bearer demo-expired-token"},
    )
    assert expired.status_code == 401 and error_code(expired) == "token_expired"


async def test_delete_product_really_removes_it(api):
    resp = await api.delete("/api/products/sku_lamp", headers=AUTH)
    assert resp.status_code == 200 and resp.json() == {
        "deleted": True,
        "id": "sku_lamp",
        "name": "Desk Lamp",
    }
    assert (await api.get("/api/products/sku_lamp")).status_code == 404
    listed = (await api.get("/api/products")).json()
    assert listed["total"] == 11 and "sku_lamp" not in {p["id"] for p in listed["products"]}
    assert (await api.delete("/api/products/sku_lamp", headers=AUTH)).status_code == 404
    order = await api.post(
        "/api/checkout",
        json=checkout_body([{"product_id": "sku_lamp", "quantity": 1}]),
        headers=AUTH,
    )
    assert order.status_code == 404 and error_code(order) == "unknown_product"


# --------------------------------------------------------------------------- checkout
async def test_checkout_creates_a_pending_order_and_takes_stock(api):
    before = stock("sku_mug")
    resp = await api.post("/api/checkout", json=checkout_body(), headers=AUTH)
    order = resp.json()
    assert resp.status_code == 201
    assert (order["id"], order["status"], order["total_cents"]) == (
        "ord_1006",
        "pending_payment",
        2400,
    )
    assert order["items"][0] == {
        "product_id": "sku_mug",
        "name": "Ceramic Mug",
        "quantity": 2,
        "unit_price_cents": 1200,
    }
    assert stock("sku_mug") == before - 2
    assert (await api.get("/api/orders/ord_1006", headers=AUTH)).json()[
        "status"
    ] == "pending_payment"


async def test_checkout_stock_rules(api):
    sold_out = await api.post(
        "/api/checkout",
        json=checkout_body([{"product_id": "sku_cap", "quantity": 1}]),
        headers=AUTH,
    )
    assert sold_out.status_code == 409 and "sold out" in sold_out.json()["error"]["message"]
    too_many = await api.post(
        "/api/checkout",
        json=checkout_body([{"product_id": "sku_socks", "quantity": 4}]),
        headers=AUTH,
    )
    assert too_many.status_code == 409 and "only 3 left" in too_many.json()["error"]["message"]
    # The same product on two lines counts together.
    split = await api.post(
        "/api/checkout",
        json=checkout_body(
            [{"product_id": "sku_socks", "quantity": 2}, {"product_id": "sku_socks", "quantity": 2}]
        ),
        headers=AUTH,
    )
    assert split.status_code == 409 and stock("sku_socks") == 3


async def test_concurrent_checkouts_never_oversell(api):
    one_sock = checkout_body([{"product_id": "sku_socks", "quantity": 1}])
    results = await asyncio.gather(
        *(api.post("/api/checkout", json=one_sock, headers=AUTH) for _ in range(8))
    )
    assert sorted(r.status_code for r in results) == [201] * 3 + [409] * 5
    assert stock("sku_socks") == 0


async def test_checkout_payment_and_coupon_rules(api):
    expired = await api.post(
        "/api/checkout",
        json=checkout_body(payment={**CHECKOUT["payment"], "exp_year": 2024}),
        headers=AUTH,
    )
    assert expired.status_code == 422 and error_code(expired) == "card_expired"
    declined = await api.post(
        "/api/checkout",
        json=checkout_body(payment={**CHECKOUT["payment"], "number": "4000000000000002"}),
        headers=AUTH,
    )
    assert declined.status_code == 402
    welcome = await api.post(
        "/api/checkout", json=checkout_body(coupon_code="WELCOME10"), headers=AUTH
    )
    assert (welcome.json()["discount_cents"], welcome.json()["total_cents"]) == (240, 2160)
    bogus = await api.post("/api/checkout", json=checkout_body(coupon_code="NOPE"), headers=AUTH)
    assert bogus.status_code == 422 and error_code(bogus) == "invalid_coupon"
    empty = await api.post("/api/checkout", json=checkout_body([]), headers=AUTH)
    assert empty.status_code == 422 and error_code(empty) == "empty_cart"


async def test_planted_spring25_bug_changes_nothing(api):
    before = (stock("sku_mug"), len(sandbox.store.orders))
    resp = await api.post("/api/checkout", json=checkout_body(coupon_code="SPRING25"), headers=AUTH)
    assert resp.status_code == 500 and error_code(resp) == "internal_error"
    assert (stock("sku_mug"), len(sandbox.store.orders)) == before


# --------------------------------------------------------------------------- orders
async def test_orders_list_get_and_cancel(api):
    listed = (await api.get("/api/orders", headers=AUTH)).json()
    assert listed["total"] == 5 and listed["orders"][0]["id"] == "ord_1005"  # newest first
    paid = (await api.get("/api/orders", params={"status": "paid"}, headers=AUTH)).json()
    assert {o["id"] for o in paid["orders"]} == {"ord_1001", "ord_1005"}
    bad = await api.get("/api/orders", params={"status": "lost"}, headers=AUTH)
    assert bad.status_code == 422 and error_code(bad) == "invalid_status"
    assert (await api.get("/api/orders", headers={})).status_code == 401

    assert (await api.get("/api/orders/1002", headers=AUTH)).json()["id"] == "ord_1002"
    missing = await api.get("/api/orders/1", headers=AUTH)  # the request from the bug report
    assert missing.status_code == 404 and error_code(missing) == "order_not_found"

    tee, tote = stock("sku_tee"), stock("sku_tote")
    cancelled = await api.post("/api/orders/ord_1002/cancel", headers=AUTH)
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert (stock("sku_tee"), stock("sku_tote")) == (tee + 1, tote + 1)
    again = await api.post("/api/orders/ord_1002/cancel", headers=AUTH)
    assert again.status_code == 409 and error_code(again) == "cannot_cancel"
    shipped = await api.post("/api/orders/ord_1003/cancel", headers=AUTH)
    assert shipped.status_code == 409 and "shipped" in shipped.json()["error"]["message"]


# --------------------------------------------------------------------------- webhooks
async def test_payment_succeeded_then_duplicate(api):
    event = {
        "id": "evt_1",
        "type": "payment.succeeded",
        "order_id": "ord_1002",
        "amount_cents": 4000,
    }
    first = await post_webhook(api, event)
    assert first.status_code == 200 and first.json()["order_status"] == "paid"
    assert sandbox.store.orders["ord_1002"]["status"] == "paid"
    dup = await post_webhook(api, event)
    assert dup.status_code == 409 and error_code(dup) == "duplicate_event"


async def test_signature_failures(api):
    event = {"id": "evt_2", "type": "payment.succeeded", "order_id": "ord_1002"}
    raw, headers = signed(event)
    cases = {
        "missing_signature": {k: v for k, v in headers.items() if k != "X-Signature"},
        "missing_timestamp": {k: v for k, v in headers.items() if k != "X-Timestamp"},
        "bad_signature": {**headers, "X-Signature": "sha256=" + "0" * 64},
    }
    for code, hdrs in cases.items():
        resp = await api.post("/api/webhooks/payment", content=raw, headers=hdrs)
        assert (resp.status_code, error_code(resp)) == (401, code)
    stale = await post_webhook(api, event, ts=int(time.time()) - 3600)
    assert (stale.status_code, error_code(stale)) == (401, "timestamp_too_old")
    wrong_secret = await post_webhook(api, event, secret="whsec_other")
    assert error_code(wrong_secret) == "bad_signature"
    assert sandbox.store.orders["ord_1002"]["status"] == "pending_payment"  # nothing applied


async def test_payload_failures(api):
    malformed = await post_webhook(api, {}, raw=b'{"id": "evt_3", "type": ')
    assert (malformed.status_code, error_code(malformed)) == (400, "malformed_payload")
    missing = await post_webhook(api, {"id": "evt_4", "type": "payment.succeeded"})
    assert (missing.status_code, missing.json()["error"]["fields"]) == (422, ["order_id"])
    unknown = await post_webhook(
        api, {"id": "evt_5", "type": "customer.deleted", "order_id": "ord_1002"}
    )
    assert (unknown.status_code, error_code(unknown)) == (422, "unknown_event_type")
    no_order = await post_webhook(
        api, {"id": "evt_6", "type": "payment.succeeded", "order_id": "ord_9"}
    )
    assert (no_order.status_code, error_code(no_order)) == (404, "order_not_found")
    wrong_amount = await post_webhook(
        api, {"id": "evt_7", "type": "payment.succeeded", "order_id": "ord_1002", "amount_cents": 1}
    )
    assert (wrong_amount.status_code, error_code(wrong_amount)) == (422, "amount_mismatch")
    wrong_state = await post_webhook(
        api, {"id": "evt_8", "type": "order.shipped", "order_id": "ord_1004"}
    )
    assert (wrong_state.status_code, error_code(wrong_state)) == (409, "invalid_order_state")


async def test_webhook_effects_on_orders_and_stock(api):
    tee = stock("sku_tee")
    failed = await post_webhook(api, {"id": "e1", "type": "payment.failed", "order_id": "ord_1002"})
    assert failed.json()["order_status"] == "payment_failed" and stock("sku_tee") == tee + 1

    mug = stock("sku_mug")
    refund = await post_webhook(api, {"id": "e2", "type": "refund.created", "order_id": "ord_1001"})
    assert refund.json()["previous_status"] == "paid" and stock("sku_mug") == mug + 2

    hoodie = stock("sku_hoodie")
    shipped_refund = await post_webhook(
        api, {"id": "e3", "type": "refund.created", "order_id": "ord_1003"}
    )
    assert shipped_refund.json()["order_status"] == "refunded" and stock("sku_hoodie") == hoodie

    ship = await post_webhook(api, {"id": "e4", "type": "order.shipped", "order_id": "ord_1005"})
    assert ship.json()["order_status"] == "shipped"


async def test_delivery_log_records_every_attempt(api):
    await post_webhook(api, {"id": "e1", "type": "order.shipped", "order_id": "ord_1001"})
    await post_webhook(api, {"id": "e1", "type": "order.shipped", "order_id": "ord_1001"})
    await api.post("/api/webhooks/payment", content=b"{}")
    log = (await api.get("/api/webhooks/deliveries")).json()
    assert log["total"] == 3
    assert [(d["status"], d["outcome"]) for d in log["deliveries"]] == [
        (401, "missing_signature"),
        (409, "duplicate_event"),
        (200, "processed"),
    ]
    assert log["deliveries"][2]["event_id"] == "e1"


# --------------------------------------------------------------------------- reset and shuffle
async def test_reset_restores_everything(api):
    assert (await api.delete("/api/products/sku_mug", headers=AUTH)).status_code == 200
    first = await post_webhook(api, {"id": "e1", "type": "order.shipped", "order_id": "ord_1001"})
    # Make sure the setup really changed the data, so the checks below prove reset works.
    assert first.status_code == 200
    assert "sku_mug" not in sandbox.store.products
    assert sandbox.store.orders["ord_1001"]["status"] == "shipped"
    assert "e1" in sandbox.store.seen_events
    await api.post("/sandbox/reset")
    assert stock("sku_mug") == 40 and sandbox.store.orders["ord_1001"]["status"] == "paid"
    assert (
        await post_webhook(api, {"id": "e1", "type": "order.shipped", "order_id": "ord_1001"})
    ).status_code == 200


async def test_shuffle_makes_new_data_with_the_same_products(api):
    resp = (await api.post("/sandbox/shuffle")).json()
    assert resp["action"] == "shuffle" and resp["products"] == 12
    assert set(sandbox.store.products) == {row[0] for row in sandbox.CATALOG}
    assert stock("sku_mug") >= 6  # the documented example checkout keeps working
    assert 4 <= len(sandbox.store.orders) <= 8

    a, b = sandbox.Store(), sandbox.Store()
    a.shuffle(seed=7)
    b.shuffle(seed=7)
    assert [p["stock"] for p in a.products.values()] == [p["stock"] for p in b.products.values()]
    c = sandbox.Store()
    c.shuffle(seed=8)
    assert a.products != c.products


async def test_data_changes_are_pushed_to_the_inspector_page(api):
    queue = asyncio.Queue()
    sandbox._subscribers.add(queue)
    try:
        await api.delete("/api/products/sku_pens", headers=AUTH)
        event = queue.get_nowait()
        assert event["kind"] == "sandbox" and event["state"]["products"] == 11
    finally:
        sandbox._subscribers.discard(queue)
