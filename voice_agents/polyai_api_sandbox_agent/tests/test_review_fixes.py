"""Edge cases found in code review, each pinned by a test."""

import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from conftest import AUTH, make_tester
from test_sandbox import error_code, post_webhook

from sandbox_api import app as sandbox
from tester.runner import Scenario, _query_dict, extract_error, redact, summarize_body
from tester.spec import Spec
from tester.tools import never_raises, run_test_plan_text, send_webhook_text


def _spec(paths: dict, components: dict | None = None) -> Spec:
    return Spec(
        {
            "openapi": "3.1.0",
            "info": {"title": "Test API"},
            "paths": paths,
            "components": components or {},
        }
    )


def _capturing_client(sent: list) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request.content)
        return httpx.Response(200, json={"ok": True})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# --------------------------------------------------------------------------- error shapes
@pytest.mark.parametrize(
    "body",
    [
        {"error": None},
        {"error": ["bad"]},
        {"error": 42},
        {"error": {"code": "x", "fields": "cvc"}},
        {"detail": ["not a dict", {"loc": "body", "msg": "odd"}]},
    ],
)
def test_extract_error_never_crashes_on_odd_shapes(body):
    code, message, fields = extract_error(body)
    assert isinstance(code, str) and isinstance(message, str) and isinstance(fields, list)


def test_extract_error_still_reads_the_normal_shapes():
    assert extract_error({"error": {"code": "empty_cart", "message": "m", "fields": ["a"]}}) == (
        "empty_cart",
        "m",
        ["a"],
    )
    pydantic = {"detail": [{"loc": ["body", "payment", "cvc"], "msg": "Field required"}]}
    assert extract_error(pydantic) == ("", "Field required", ["payment.cvc"])


async def test_a_tool_that_crashes_unexpectedly_still_answers():
    @never_raises
    async def broken() -> str:
        raise RuntimeError("boom")

    assert (await broken()).startswith("Tool problem:")


# --------------------------------------------------------------------------- secrets
def test_secret_fields_are_hidden_whole_even_when_nested():
    body = {
        "api_key": {"value": "sk-live-123", "created": "2026-01-01"},
        "user": {"name": "Ada", "password": "hunter2", "tokens": ["a"]},
        "items": [{"id": 1, "access_token": "abc"}],
        "token_type": "bearer",
    }
    clean = redact(body)
    text = str(clean)
    for secret in ("sk-live-123", "hunter2", "abc"):
        assert secret not in text
    assert clean["user"]["name"] == "Ada" and clean["items"][0]["id"] == 1
    assert clean["token_type"] == "bearer"  # describes the token, isn't one

    summary = summarize_body(body, budget=2000)
    assert "sk-live-123" not in summary and "hunter2" not in summary
    assert "Ada" in summary


async def test_the_web_page_never_receives_passwords_or_tokens(tester):
    events = []

    async def capture(event):
        events.append(event)

    tester.publish_event = capture
    ok = Scenario(name="login", body_patch={"password": "demo-password"})
    results = await tester.run_plan("POST", "/api/auth/token", [ok])
    assert results[0].status == 200
    assert results[0].response_body["access_token"]  # the runner itself still has it

    request = next(e for e in events if e.get("kind") == "request")
    assert request["request_body"]["password"] == "(hidden)"
    assert request["request_body"]["username"] == "demo@cartwheel.example"
    assert request["response_body"]["access_token"] == "(hidden)"
    assert request["response_body"]["token_type"] == "bearer"


# --------------------------------------------------------------------------- sandbox writes
def test_sandbox_writes_need_a_sandbox_host_not_just_the_spec_flag():
    local = make_tester()
    assert local.is_sandbox
    local.check_allowed("DELETE", "http://sandbox.test/api/products/sku_mug")

    elsewhere = make_tester(sandbox_hosts={"localhost"})  # same sandbox spec, other target
    assert not elsewhere.is_sandbox
    with pytest.raises(PermissionError):
        elsewhere.check_allowed("DELETE", "http://sandbox.test/api/products/sku_mug")


async def test_reset_is_refused_when_the_target_is_not_a_sandbox_host():
    tester = make_tester(sandbox_hosts={"localhost"})
    with pytest.raises(PermissionError):
        await tester.sandbox("reset")
    await tester.aclose()


# --------------------------------------------------------------------------- list bodies
LIST_BODY = {
    "/items/bulk": {
        "post": {
            "summary": "Create many",
            "requestBody": {
                "content": {
                    "application/json": {
                        "schema": {
                            "type": "array",
                            "items": {"type": "integer"},
                            "example": [1, 2, 3],
                        }
                    }
                }
            },
            "responses": {"200": {"description": "ok"}},
        }
    }
}


async def test_a_json_list_body_is_sent_as_a_list():
    tester = make_tester(spec=_spec(LIST_BODY))
    await tester._client.aclose()
    sent: list = []
    tester._client = _capturing_client(sent)
    results = await tester.run_plan("POST", "/items/bulk", [Scenario(name="default")])
    assert results[0].status == 200
    assert sent == [b"[1,2,3]"]
    await tester.aclose()


async def test_field_changes_on_a_list_body_are_refused_before_sending():
    tester = make_tester(spec=_spec(LIST_BODY))
    await tester._client.aclose()
    sent: list = []
    tester._client = _capturing_client(sent)
    text = await run_test_plan_text(
        tester,
        "POST",
        "/items/bulk",
        [{"name": "ok"}, {"name": "edit", "body_changes": '{"name": "x"}'}],
    )
    assert text.startswith("Tool problem:") and "JSON list" in text
    assert sent == []  # nothing was sent, not even the valid first scenario
    await tester.aclose()


# --------------------------------------------------------------------------- tricky specs
def test_a_recursive_schema_loads_instead_of_looping_forever():
    spec = _spec(
        {
            "/categories": {
                "post": {
                    "requestBody": {
                        "content": {
                            "application/json": {"schema": {"$ref": "#/components/schemas/Node"}}
                        }
                    },
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Node"}
                                }
                            },
                        }
                    },
                }
            }
        },
        {
            "schemas": {
                "Node": {
                    "type": "object",
                    "required": ["name", "children"],
                    "properties": {
                        "name": {"type": "string", "example": "Shoes"},
                        "children": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/Node"},
                        },
                    },
                }
            }
        },
    )
    ep = spec.endpoints["POST /categories"]
    assert ep.example_body["name"] == "Shoes"
    assert isinstance(ep.example_body["children"], list)


def test_a_path_defined_by_reference_keeps_its_methods():
    spec = _spec(
        {"/items": {"$ref": "#/components/pathItems/Items"}},
        {
            "pathItems": {
                "Items": {
                    "get": {"summary": "List items", "responses": {"200": {"description": "ok"}}},
                    "post": {"summary": "Add item", "responses": {"201": {"description": "ok"}}},
                }
            }
        },
    )
    assert {"GET /items", "POST /items"} <= set(spec.endpoints)
    assert spec.endpoints["GET /items"].summary == "List items"


def test_a_reference_to_another_file_does_not_break_loading():
    spec = _spec(
        {
            "/things": {
                "get": {
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {"schema": {"$ref": "other.yaml#/Thing"}}
                            },
                        }
                    }
                }
            }
        }
    )
    assert "GET /things" in spec.endpoints


# =========================================================================== minor review fixes


def _get(path: str, **extra) -> dict:
    return {path: {"get": {"responses": {"200": {"description": "ok"}}, **extra}}}


def test_an_empty_security_option_means_no_token_is_needed():
    either = _spec(_get("/feed", security=[{}, {"bearerAuth": []}]))
    assert not either.endpoints["GET /feed"].requires_auth
    locked = _spec(_get("/feed", security=[{"bearerAuth": []}]))
    assert locked.endpoints["GET /feed"].requires_auth


def test_an_ambiguous_path_names_the_candidates():
    spec = _spec({**_get("/shop/items/{id}"), **_get("/warehouse/items/{id}")})
    assert spec.match("GET", "/items/42") is None
    text = spec.explain_miss("GET", "/items/42")
    assert "/shop/items/{id}" in text and "/warehouse/items/{id}" in text
    assert "no GET endpoint" not in text


def test_an_empty_spec_file_gives_a_clear_error(tmp_path):
    empty = tmp_path / "openapi.yaml"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        Spec.load(str(empty))


async def test_newest_order_wins_when_two_share_a_timestamp(tester, api, monkeypatch):
    moment = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=1)  # after seeds
    monkeypatch.setattr(sandbox, "_now", lambda: moment)
    first, second = await tester.run_plan(
        "POST", "/api/checkout", [Scenario(name="a"), Scenario(name="b")]
    )
    assert first.response_body["created_at"] == second.response_body["created_at"]
    newest = (await api.get("/api/orders", params={"limit": 1}, headers=AUTH)).json()
    assert newest["orders"][0]["id"] == second.response_body["id"]


@pytest.mark.parametrize("body", [b"[1, 2]", b"{not json", b'"text"'])
async def test_a_bad_inspector_event_is_a_400_not_a_crash(api, body):
    resp = await api.post(
        "/inspector/log", content=body, headers={"Content-Type": "application/json"}
    )
    assert resp.status_code == 400 and error_code(resp) == "invalid_event"
    assert (await api.post("/inspector/log", json={"kind": "note"})).status_code == 200


def test_a_page_that_stops_reading_is_dropped_not_buffered_forever():
    slow: asyncio.Queue = asyncio.Queue(maxsize=2)
    sandbox._subscribers.add(slow)
    try:
        for n in range(5):
            sandbox._broadcast({"kind": "note", "n": n})  # never raises
        assert slow not in sandbox._subscribers
        assert slow.qsize() == 1 and slow.get_nowait() is None  # "reconnect" signal
    finally:
        sandbox._subscribers.discard(slow)


@pytest.mark.parametrize(
    ("field", "value"), [("id", ["evt"]), ("type", {"x": 1}), ("order_id", ["ord_1002"])]
)
async def test_webhook_fields_of_the_wrong_type_are_a_422(api, field, value):
    event = {"id": "evt_t", "type": "payment.succeeded", "order_id": "ord_1002", field: value}
    resp = await post_webhook(api, event)
    assert resp.status_code == 422 and error_code(resp) == "invalid_fields"
    assert resp.json()["error"]["fields"] == [field]
    log = (await api.get("/api/webhooks/deliveries")).json()["deliveries"]
    assert log[0]["outcome"] == "invalid_fields"  # the rejected delivery is still logged


async def test_a_numeric_order_id_still_works(api):
    resp = await post_webhook(api, {"id": "evt_n", "type": "payment.succeeded", "order_id": 1002})
    assert resp.status_code == 200


async def test_a_negative_refund_is_refused_and_changes_nothing(api):
    stock_before = sandbox.store.products["sku_mug"]["stock"]
    event = {"id": "evt_r", "type": "refund.created", "order_id": "ord_1001", "amount_cents": -1}
    resp = await post_webhook(api, event)
    assert resp.status_code == 422 and error_code(resp) == "invalid_amount"
    assert sandbox.store.orders["ord_1001"]["status"] == "paid"
    assert sandbox.store.products["sku_mug"]["stock"] == stock_before


async def test_a_zero_webhook_amount_is_sent_not_dropped(tester):
    zero = await send_webhook_text(tester, "payment.succeeded", order_id="1002", amount_cents=0)
    assert "422" in zero and "amount_mismatch" in zero
    omitted = await send_webhook_text(tester, "payment.succeeded", order_id="1002")
    assert "200" in omitted


async def test_bad_json_arguments_are_not_repeated_back(tester):
    text = await run_test_plan_text(
        tester,
        "POST",
        "/api/checkout",
        [{"name": "x", "body_changes": '{"password": "hunter2"'}],
    )
    assert text.startswith("Tool problem:") and "hunter2" not in text


def test_repeated_query_values_are_all_kept(tester):
    assert _query_dict("id=a&id=b&x=1") == {"id": ["a", "b"], "x": "1"}
    _, _, query = tester.resolve("GET", "/api/products?category=apparel&category=home")
    assert query == {"category": ["apparel", "home"]}


async def test_a_refund_falls_back_to_a_shipped_order(tester):
    for order in sandbox.store.orders.values():
        if order["status"] == "paid":
            order["status"] = "cancelled"
    order_id, note = await tester.pick_order_for("refund.created")
    assert order_id == "ord_1003" and "shipped" in note
