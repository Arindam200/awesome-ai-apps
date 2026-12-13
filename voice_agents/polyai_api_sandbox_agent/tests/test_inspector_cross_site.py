"""Other websites open in the browser can't post to the inspector, change the sandbox data,
or reach the server at all through a rebound domain name."""

import json

import pytest
from conftest import BASE
from test_sandbox import error_code

from sandbox_api import app as sandbox

EVIL = "https://evil.example"
SAME_SITE = BASE  # the page itself, served by this app
FORGED = {
    "kind": "sandbox",
    "state": {"orders_by_status": {"paid": "<img src=x onerror=alert(1)>"}, "products": 1},
}


@pytest.fixture(autouse=True)
def empty_history():
    sandbox._history.clear()
    yield
    sandbox._history.clear()


async def test_a_plain_text_post_from_another_site_is_refused(api):
    # The request any page can send without a CORS preflight.
    resp = await api.post(
        "/inspector/log",
        content=json.dumps({"kind": "message", "role": "user", "text": "hi"}),
        headers={"Origin": EVIL, "Content-Type": "text/plain"},
    )
    assert resp.status_code == 403 and error_code(resp) == "cross_site_request"
    assert not sandbox._history


async def test_a_text_body_is_refused_even_without_an_origin(api):
    resp = await api.post(
        "/inspector/log",
        content=json.dumps({"kind": "message"}),
        headers={"Content-Type": "text/plain"},
    )
    assert resp.status_code == 415 and error_code(resp) == "invalid_event"


@pytest.mark.parametrize("origin", [EVIL, "null", "http://sandbox.test.evil.example"])
@pytest.mark.parametrize("path", ["/inspector/clear", "/sandbox/reset", "/sandbox/shuffle"])
async def test_other_sites_cant_clear_the_page_or_change_the_data(api, path, origin):
    before = sandbox.store.summary()
    resp = await api.post(path, headers={"Origin": origin})
    assert resp.status_code == 403 and error_code(resp) == "cross_site_request"
    assert sandbox.store.summary() == before


@pytest.mark.parametrize("kind", ["sandbox", "clear"])
async def test_clients_cant_forge_events_only_the_sandbox_sends(api, kind):
    resp = await api.post("/inspector/log", json={**FORGED, "kind": kind})
    assert resp.status_code == 400 and error_code(resp) == "invalid_event"
    assert not any(e.get("kind") == kind for e in sandbox._history)


@pytest.mark.parametrize("event", [{}, {"kind": ["message"]}, {"kind": 1}])
async def test_an_event_needs_a_string_kind(api, event):
    resp = await api.post("/inspector/log", json=event)
    assert resp.status_code == 400 and error_code(resp) == "invalid_event"


async def test_the_page_and_the_agent_still_get_through(api):
    agent_event = {"kind": "message", "role": "assistant", "text": "Checkout returned a 500."}
    assert (await api.post("/inspector/log", json=agent_event)).status_code == 200  # no Origin
    page = {"Origin": SAME_SITE}
    assert (await api.post("/sandbox/shuffle", headers=page)).status_code == 200
    assert (await api.post("/sandbox/reset", headers=page)).status_code == 200
    assert (await api.post("/inspector/log", json=agent_event, headers=page)).status_code == 200
    assert (await api.post("/inspector/clear", headers=page)).status_code == 200


REBOUND = "rebind.evil.example:8000"  # the attacker's domain, now resolving to 127.0.0.1


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/inspector/token"),
        ("GET", "/inspector/events"),
        ("GET", "/inspector"),
        ("GET", "/sandbox/state"),
        ("GET", "/api/orders"),
        ("POST", "/inspector/log"),
        ("POST", "/sandbox/shuffle"),
    ],
)
async def test_a_rebound_domain_is_refused_on_every_route(api, method, path):
    # Rebinding makes Origin and Host agree, so the Host itself has to be checked.
    headers = {"Host": REBOUND, "Origin": f"http://{REBOUND}"}
    before = sandbox.store.summary()
    resp = await api.request(method, path, headers=headers, json={"kind": "message"})
    assert resp.status_code == 400 and error_code(resp) == "untrusted_host"
    assert sandbox.store.summary() == before and not sandbox._history


@pytest.mark.parametrize("host", ["", "[::1", "localhost.evil.example", "127.0.0.1.nip.io:8000"])
async def test_a_missing_or_lookalike_host_is_refused(api, host):
    resp = await api.get("/sandbox/state", headers={"Host": host})
    assert resp.status_code == 400 and error_code(resp) == "untrusted_host"


@pytest.mark.parametrize(
    "host", ["localhost:8000", "LOCALHOST:8000", "127.0.0.1:8000", "[::1]:8000"]
)
async def test_the_local_page_still_works_under_every_local_name(api, host):
    page = {"Host": host, "Origin": f"http://{host.lower()}"}
    assert (await api.get("/sandbox/state", headers={"Host": host})).status_code == 200
    assert (await api.post("/sandbox/shuffle", headers=page)).status_code == 200
    resp = await api.post("/inspector/log", json={"kind": "message"}, headers=page)
    assert resp.status_code == 200


async def test_another_local_port_is_still_a_different_site(api):
    page = {"Host": "localhost:8000", "Origin": "http://localhost:3000"}
    resp = await api.post("/sandbox/reset", headers=page)
    assert resp.status_code == 403 and error_code(resp) == "cross_site_request"
