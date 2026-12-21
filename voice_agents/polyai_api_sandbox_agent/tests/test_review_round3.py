"""Tests for the third round of review fixes (list edits, webhooks, card data, order ids)."""

import json

import httpx
import pytest
from conftest import make_tester

from tester.runner import Scenario, deep_merge, redact, remove_path
from tester.tools import describe_endpoint_text, run_test_plan_text, send_webhook_text


def _capturing_client(sent: list) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"ok": True})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# --------------------------------------------------------------------------- list edits
def test_an_indexed_edit_changes_one_list_item_and_keeps_the_list():
    base = {"cart": {"items": [{"product_id": "sku_mug", "quantity": 2}]}}
    out = deep_merge(base, {"cart.items.0.quantity": 3})
    assert out == {"cart": {"items": [{"product_id": "sku_mug", "quantity": 3}]}}
    assert base["cart"]["items"][0]["quantity"] == 2  # the example itself is untouched


def test_bracket_indexes_work_too():
    # Dialog-RSN-1 wrote this form in a live run
    base = {"cart": {"items": [{"product_id": "sku_mug", "quantity": 2}]}}
    out = deep_merge(base, {"cart.items[0].quantity": 3})
    assert out == {"cart": {"items": [{"product_id": "sku_mug", "quantity": 3}]}}
    body = {"cart": {"items": [{"product_id": "sku_mug", "quantity": 2}]}}
    remove_path(body, "cart.items[0].quantity")
    assert body == {"cart": {"items": [{"product_id": "sku_mug"}]}}


def test_replacing_a_whole_list_still_works():
    base = {"cart": {"items": [{"product_id": "sku_mug", "quantity": 2}]}}
    assert deep_merge(base, {"cart.items": []}) == {"cart": {"items": []}}


def test_a_list_position_that_does_not_exist_is_refused():
    base = {"cart": {"items": [{"product_id": "sku_mug", "quantity": 2}]}}
    for key in ("cart.items.5.quantity", "cart.items.first.quantity"):
        with pytest.raises(ValueError, match="nothing was sent"):
            deep_merge(base, {key: 3})


async def test_indexed_edit_reaches_the_api_as_a_list(tester):
    result = await run_test_plan_text(
        tester,
        "POST",
        "/api/checkout",
        [{"name": "three mugs", "body_changes": '{"cart.items.0.quantity": 3}'}],
    )
    assert "201" in result and "quantity=3" in result


async def test_a_bad_list_position_stops_the_plan_before_anything_is_sent():
    sent: list = []
    tester = make_tester()
    await tester._client.aclose()
    tester._client = _capturing_client(sent)
    result = await run_test_plan_text(
        tester,
        "POST",
        "/api/checkout",
        [
            {"name": "fine"},
            {"name": "bad", "body_changes": '{"cart.items.9.quantity": 3}'},
        ],
    )
    await tester.aclose()
    assert result.startswith("Tool problem:") and sent == []


# --------------------------------------------------------------------------- webhooks
async def test_stale_signature_is_refused_when_timestamps_are_not_signed():
    sent: list = []
    tester = make_tester(webhook_timestamp_header="")
    await tester._client.aclose()
    tester._client = _capturing_client(sent)
    result = await send_webhook_text(tester, "payment.succeeded", "stale", order_id="ord_1")
    assert result.startswith("Tool problem:") and "WEBHOOK_TIMESTAMP_HEADER" in result
    assert sent == []
    # body-only signing still works for a valid signature
    await send_webhook_text(tester, "payment.succeeded", "valid", order_id="ord_1")
    assert len(sent) == 1 and "X-Timestamp" not in sent[0].headers
    await tester.aclose()


async def test_numeric_order_ids_keep_their_form_outside_the_sandbox():
    sent: list = []
    tester = make_tester(sandbox_hosts={"localhost"})  # not a sandbox target
    await tester._client.aclose()
    tester._client = _capturing_client(sent)
    await send_webhook_text(tester, "payment.succeeded", order_id="1002")
    await tester.aclose()
    assert json.loads(sent[0].content)["order_id"] == "1002"


async def test_numeric_order_ids_still_get_the_prefix_on_the_sandbox(tester):
    result = await send_webhook_text(tester, "payment.succeeded", order_id="1002")
    assert "ord_1002" in result


# --------------------------------------------------------------------------- card data
def test_card_numbers_and_cvcs_are_hidden_but_last4_stays():
    body = {
        "payment": {"number": "4242424242424242", "exp_month": 12, "cvc": "123"},
        "card_last4": "4242",
        "cart": {"items": [{"number": 2}]},  # "number" outside a card is ordinary data
    }
    out = redact(body)
    assert out["payment"]["number"] == "(hidden)" and out["payment"]["cvc"] == "(hidden)"
    assert out["payment"]["exp_month"] == 12
    assert out["card_last4"] == "4242"
    assert out["cart"]["items"][0]["number"] == 2


async def test_the_web_page_never_receives_card_numbers(tester):
    published: list = []

    async def capture(event: dict) -> None:
        published.append(event)

    tester.publish_event = capture
    await tester.run_plan("POST", "/api/checkout", [Scenario(name="buy")])
    text = json.dumps(published)
    assert "4242424242424242" not in text and '"cvc": "123"' not in text


async def test_describe_endpoint_hides_card_data_from_the_model(tester):
    text = await describe_endpoint_text(tester, "POST", "/api/checkout")
    assert "4242424242424242" not in text and "(hidden)" in text
    # the request itself still uses the real example body
    assert tester.spec.endpoints["POST /api/checkout"].example_body["payment"]["cvc"] == "123"
