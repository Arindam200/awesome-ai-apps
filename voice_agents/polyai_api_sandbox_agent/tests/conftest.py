"""Shared fixtures. Everything runs in-process against the sandbox app: no keys, no network."""

import httpx
import pytest

from sandbox_api import app as sandbox
from tester.runner import ApiTester, Settings
from tester.spec import Spec

BASE = "http://sandbox.test"
AUTH = {"Authorization": "Bearer demo-valid-token"}
# The receiver and the test signers share this, whatever WEBHOOK_SECRET is in the shell.
TEST_WEBHOOK_SECRET = "whsec_demo_secret"


@pytest.fixture(autouse=True)
def fresh_data(monkeypatch):
    """Every test starts from the seeded data, with no artificial latency."""
    sandbox.store.reset()

    async def no_wait(low_ms, high_ms):
        return None

    monkeypatch.setattr(sandbox, "_jitter", no_wait)
    # The app read WEBHOOK_SECRET at import, so pin the module value, not the environment.
    monkeypatch.setattr(sandbox, "WEBHOOK_SECRET", TEST_WEBHOOK_SECRET)
    # The in-process client addresses the app as sandbox.test, so let that host through.
    monkeypatch.setattr(sandbox, "ALLOWED_HOSTS", sandbox.ALLOWED_HOSTS | {"sandbox.test"})
    yield
    sandbox.store.reset()


def asgi_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=sandbox.app, raise_app_exceptions=False),
        base_url=BASE,
    )


@pytest.fixture
async def api():
    async with asgi_client() as client:
        yield client


def make_tester(spec: Spec | None = None, **overrides) -> ApiTester:
    settings = Settings(
        base_url=BASE,
        spec_source="",
        valid_token="demo-valid-token",
        expired_token="demo-expired-token",
        allowed_hosts={"sandbox.test"},
        webhook_url=f"{BASE}/api/webhooks/payment",
        webhook_secret=TEST_WEBHOOK_SECRET,
        inspector_url="",
        **{"sandbox_hosts": {"sandbox.test"}, **overrides},
    )
    return ApiTester(settings, spec=spec or Spec(sandbox.app.openapi()))


@pytest.fixture
async def tester():
    t = make_tester()
    await t._client.aclose()
    t._client = asgi_client()  # route the runner's requests straight into the app
    yield t
    await t.aclose()
