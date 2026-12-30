"""Cartwheel Store sandbox: a small shop API with real, changing data for the voice agent to test,
plus the live request inspector page.

    uv run uvicorn sandbox_api.app:app --port 8000

API docs:   http://localhost:8000/docs
OpenAPI:    http://localhost:8000/openapi.json
Inspector:  http://localhost:8000/inspector

The data lives in memory and behaves like a real shop:
- 12 products and 5 orders to start with. Create, update and delete products.
- Checkout creates an order (pending payment) and takes the items out of stock.
- Payment, refund and shipping webhooks move orders between states. Cancelling an order,
  or a failed payment, puts the stock back.
- POST /sandbox/reset restores the starting data. POST /sandbox/shuffle makes a new random
  data set (new stock levels, prices and orders).

A few things are fixed on purpose so demos are repeatable:
- tokens: `demo-valid-token` works, `demo-expired-token` is expired, anything else is invalid
- the coupon SPRING25 crashes checkout with a 500 (a planted bug, see apply_coupon)
- `GET /api/products/search` is slow, so latency questions have a real answer
"""

import asyncio
import hashlib
import hmac
import json
import os
import random
import re
import time
import uuid
from collections import Counter, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi import Path as PathParam
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

VALID_TOKEN = "demo-valid-token"
EXPIRED_TOKEN = "demo-expired-token"
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "whsec_demo_secret")
WEBHOOK_TOLERANCE_S = 300  # webhooks signed more than 5 minutes ago are rejected
SLOW_SEARCH_MS = int(os.getenv("SANDBOX_SLOW_MS", "700"))

app = FastAPI(
    title="Cartwheel Store API (sandbox)",
    version="2.0.0",
    description="Demo e-commerce API used by the Dialog-RSN-1 voice API agent.",
)


def _openapi_with_sandbox_flag() -> dict:
    # `x-sandbox` tells the agent this API is the local sandbox, where writes are safe.
    schema = FastAPI.openapi(app)
    schema["info"]["x-sandbox"] = True
    return schema


app.openapi = _openapi_with_sandbox_flag

# The host names this server answers to. A website can point its own domain at 127.0.0.1
# (DNS rebinding) and then talk to this server as if it were the same site, reading the
# inspector, its LiveKit tokens and the data. Requests addressed to any other name are refused.
# Serving the sandbox under another name (a container, a LAN address)? Add it, comma-separated.
ALLOWED_HOSTS = {"localhost", "127.0.0.1", "::1"} | {
    h.strip().lower() for h in os.getenv("SANDBOX_ALLOWED_HOSTS", "").split(",") if h.strip()
}


def _hostname(host_header: str) -> str | None:
    """The host name in a Host header: no port, no IPv6 brackets, lowercase."""
    try:
        return urlsplit("//" + host_header).hostname
    except ValueError:  # malformed, such as "[::1"
        return None


class LocalHostsOnly:
    """ASGI middleware: answer only requests whose Host is one of ALLOWED_HOSTS."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            host = dict(scope["headers"]).get(b"host", b"").decode("latin-1")
            if _hostname(host) not in ALLOWED_HOSTS:
                message = (
                    f"This sandbox only answers to {', '.join(sorted(ALLOWED_HOSTS))}. "
                    "Add other host names to SANDBOX_ALLOWED_HOSTS."
                )
                response = JSONResponse(_error_body("untrusted_host", message, []), status_code=400)
                return await response(scope, receive, send)
        await self.app(scope, receive, send)


app.add_middleware(LocalHostsOnly)


# --------------------------------------------------------------------------- errors
class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, fields: list[str] | None = None):
        self.status, self.code, self.message, self.fields = status, code, message, fields or []


def _error_body(code: str, message: str, fields: list[str]) -> dict:
    return {"error": {"code": code, "message": message, "fields": fields}}


@app.exception_handler(ApiError)
async def _api_error(_: Request, exc: ApiError):
    return JSONResponse(_error_body(exc.code, exc.message, exc.fields), status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def _validation_error(_: Request, exc: RequestValidationError):
    def where(err: dict) -> str:
        return ".".join(str(p) for p in err["loc"] if p not in ("body", "query", "path"))

    fields = [where(err) for err in exc.errors()]
    messages = "; ".join(f"{where(err)}: {err['msg']}" for err in exc.errors())
    return JSONResponse(_error_body("validation_failed", messages, fields), status_code=422)


@app.exception_handler(Exception)
async def _server_error(_: Request, exc: Exception):
    # Mimics an unhandled crash in a real service: generic message, nothing useful leaked.
    return JSONResponse(
        _error_body("internal_error", f"Internal server error ({type(exc).__name__})", []),
        status_code=500,
    )


# --------------------------------------------------------------------------- auth
def require_token(authorization: str | None) -> None:
    if not authorization:
        raise ApiError(401, "missing_token", "Authorization header is required")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise ApiError(401, "malformed_token", "Use 'Authorization: Bearer <token>'")
    if token == EXPIRED_TOKEN:
        raise ApiError(401, "token_expired", "Access token expired")
    if token != VALID_TOKEN:
        raise ApiError(401, "invalid_token", "Access token is not valid")


# --------------------------------------------------------------------------- data
# id, name, category, price_cents, stock
CATALOG = [
    ("sku_mug", "Ceramic Mug", "kitchen", 1200, 40),
    ("sku_tee", "Logo T-Shirt", "apparel", 2500, 12),
    ("sku_cap", "Baseball Cap", "apparel", 1800, 0),
    ("sku_hoodie", "Zip Hoodie", "apparel", 5400, 7),
    ("sku_bottle", "Steel Water Bottle", "kitchen", 2200, 25),
    ("sku_tote", "Canvas Tote Bag", "accessories", 1500, 30),
    ("sku_notebook", "Dotted Notebook", "stationery", 900, 60),
    ("sku_pens", "Gel Pen Set", "stationery", 650, 0),
    ("sku_stickers", "Sticker Pack", "stationery", 400, 120),
    ("sku_socks", "Crew Socks", "apparel", 1100, 3),
    ("sku_lamp", "Desk Lamp", "home", 4800, 5),
    ("sku_plant", "Mini Desk Plant", "home", 1900, 9),
]

# items, status, city, country, hours ago
SEED_ORDERS = [
    ([("sku_mug", 2)], "paid", "London", "GB", 50),
    ([("sku_tee", 1), ("sku_tote", 1)], "pending_payment", "Berlin", "DE", 30),
    ([("sku_hoodie", 1)], "shipped", "Austin", "US", 26),
    ([("sku_notebook", 3)], "cancelled", "Lyon", "FR", 8),
    ([("sku_bottle", 1), ("sku_stickers", 4)], "paid", "Toronto", "CA", 2),
]

ORDER_STATUSES = ("pending_payment", "paid", "shipped", "payment_failed", "cancelled", "refunded")
CITIES = [
    ("London", "GB"),
    ("Berlin", "DE"),
    ("Austin", "US"),
    ("Lyon", "FR"),
    ("Toronto", "CA"),
    ("Pune", "IN"),
    ("Sydney", "AU"),
    ("Madrid", "ES"),
]


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


class Store:
    """All sandbox data. Every endpoint reads and writes through this one object."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.products: dict[str, dict] = {}
        for pid, name, category, price, stock in CATALOG:
            self.products[pid] = _product(pid, name, category, price, stock)
        # The planted bug lives in this table: SPRING25 was entered as a string by mistake.
        self.coupons: dict[str, object] = {"WELCOME10": 10, "SPRING25": "25"}
        self.orders: dict[str, dict] = {}
        self.next_order = 1001
        self.seen_events: set[str] = set()
        self.deliveries: deque[dict] = deque(maxlen=100)
        self.next_delivery = 1
        for items, status, city, country, hours in SEED_ORDERS:
            self._add_order(items, status, city, country, _now() - timedelta(hours=hours))

    def shuffle(self, seed: int | None = None) -> None:
        """A fresh random data set: new stock levels, prices and orders. Product ids stay."""
        rng = random.Random(seed)
        self.reset()
        self.orders.clear()
        for product in self.products.values():
            roll = rng.random()
            product["stock"] = (
                0 if roll < 0.2 else rng.randint(1, 5) if roll < 0.45 else rng.randint(6, 90)
            )
            product["price_cents"] = max(
                100, round(product["price_cents"] * rng.uniform(0.8, 1.3) / 50) * 50
            )
        # Keep the documented example (2 mugs) checkout-able, so the default request still works.
        self.products["sku_mug"]["stock"] = max(self.products["sku_mug"]["stock"], 6)
        ids = list(self.products)
        for _ in range(rng.randint(4, 8)):
            items = [(pid, rng.randint(1, 3)) for pid in rng.sample(ids, rng.randint(1, 3))]
            city, country = rng.choice(CITIES)
            status = rng.choice(ORDER_STATUSES)
            self._add_order(
                items, status, city, country, _now() - timedelta(hours=rng.randint(1, 96))
            )

    def _add_order(
        self,
        items: list[tuple[str, int]],
        status: str,
        city: str,
        country: str,
        created: datetime,
        coupon: str | None = None,
        discount: int = 0,
        card: str = "4242424242424242",
    ) -> dict:
        lines = [
            {
                "product_id": pid,
                "name": self.products[pid]["name"],
                "quantity": qty,
                "unit_price_cents": self.products[pid]["price_cents"],
            }
            for pid, qty in items
        ]
        subtotal = sum(line["unit_price_cents"] * line["quantity"] for line in lines)
        order_id = f"ord_{self.next_order}"
        self.next_order += 1
        self.orders[order_id] = {
            "id": order_id,
            "status": status,
            "total_cents": subtotal - discount,
            "subtotal_cents": subtotal,
            "discount_cents": discount,
            "coupon_code": coupon,
            "items": lines,
            "ship_to": {"city": city, "country": country},
            "card_last4": card[-4:],
            "created_at": _iso(created),
            "updated_at": _iso(created),
        }
        return self.orders[order_id]

    def restock(self, order: dict) -> list[dict]:
        """Put an order's items back in stock. Returns what changed, for the response."""
        changed = []
        for line in order["items"]:
            product = self.products.get(line["product_id"])
            if product is None:  # the product was deleted since the order was placed
                continue
            before = product["stock"]
            product["stock"] += line["quantity"]
            changed.append(
                {
                    "product_id": product["id"],
                    "quantity": line["quantity"],
                    "stock_before": before,
                    "stock_now": product["stock"],
                }
            )
        return changed

    def set_status(self, order: dict, status: str) -> None:
        order["status"] = status
        order["updated_at"] = _iso(_now())

    def summary(self) -> dict:
        statuses = Counter(o["status"] for o in self.orders.values())
        return {
            "products": len(self.products),
            "in_stock": sum(1 for p in self.products.values() if p["stock"] > 0),
            "out_of_stock": sum(1 for p in self.products.values() if p["stock"] == 0),
            "units_in_stock": sum(p["stock"] for p in self.products.values()),
            "orders": len(self.orders),
            "orders_by_status": {s: statuses[s] for s in ORDER_STATUSES if statuses[s]},
            "webhook_deliveries": len(self.deliveries),
        }


def _product(pid: str, name: str, category: str, price: int, stock: int) -> dict:
    return {
        "id": pid,
        "name": name,
        "category": category,
        "price_cents": price,
        "stock": stock,
        "updated_at": _iso(_now()),
    }


store = Store()


def _order_id(raw: str) -> str:
    """Accept "ord_1001" or just "1001" (which is how people say it out loud)."""
    raw = raw.strip()
    return f"ord_{raw}" if raw.isdigit() else raw


def _get_order(order_id: str) -> dict:
    order = store.orders.get(_order_id(order_id))
    if not order:
        raise ApiError(404, "order_not_found", f"No order {order_id}", ["order_id"])
    return order


def _get_product(product_id: str) -> dict:
    product = store.products.get(product_id)
    if not product:
        raise ApiError(404, "product_not_found", f"No product {product_id}", ["product_id"])
    return product


# --------------------------------------------------------------------------- models
class TokenRequest(BaseModel):
    username: str = Field(examples=["demo@cartwheel.example"])
    password: str = Field(examples=["demo-password"])


class ProductCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80, examples=["Enamel Pin"])
    category: str = Field(min_length=1, max_length=40, examples=["accessories"])
    price_cents: int = Field(ge=1, examples=[800])
    stock: int = Field(ge=0, examples=[50])
    id: str | None = Field(
        default=None, pattern=r"^sku_[a-z0-9_]+$", description="Optional. Generated if omitted."
    )


class ProductUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=80, examples=["Large Mug"])
    category: str | None = Field(default=None, min_length=1, max_length=40)
    price_cents: int | None = Field(default=None, ge=1, examples=[1500])
    stock: int | None = Field(default=None, ge=0, examples=[25])


class CartItem(BaseModel):
    product_id: str = Field(examples=["sku_mug"])
    quantity: int = Field(ge=1, le=10, examples=[2])


class Cart(BaseModel):
    items: list[CartItem] = Field(examples=[[{"product_id": "sku_mug", "quantity": 2}]])


class Card(BaseModel):
    number: str = Field(min_length=12, max_length=19, examples=["4242424242424242"])
    exp_month: int = Field(ge=1, le=12, examples=[12])
    exp_year: int = Field(examples=[2030])
    cvc: str = Field(min_length=3, max_length=4, examples=["123"])


class Address(BaseModel):
    name: str = Field(examples=["Ada Lovelace"])
    line1: str = Field(examples=["10 Market Street"])
    city: str = Field(examples=["London"])
    postal_code: str = Field(examples=["EC1A 1BB"])
    country: str = Field(min_length=2, max_length=2, examples=["GB"])


class CheckoutRequest(BaseModel):
    cart: Cart
    payment: Card
    shipping_address: Address
    coupon_code: str | None = Field(default=None, examples=["WELCOME10"])


class WebhookEvent(BaseModel):
    """Documents the webhook body. The handler parses it by hand to give precise errors."""

    id: str = Field(examples=["evt_123"])
    type: str = Field(
        examples=["payment.succeeded"],
        description="payment.succeeded, payment.failed, refund.created or order.shipped",
    )
    order_id: str = Field(examples=["ord_1002"])
    amount_cents: int | None = Field(default=None, examples=[3700])


ORDER_ID = PathParam(description="Order id, e.g. ord_1001", examples=["ord_1001"])
PRODUCT_ID = PathParam(description="Product id, e.g. sku_mug", examples=["sku_mug"])


# --------------------------------------------------------------------------- API
async def _jitter(low_ms: int, high_ms: int) -> None:
    await asyncio.sleep(random.uniform(low_ms, high_ms) / 1000)


@app.get("/api/health", tags=["system"], summary="Health check")
async def health():
    return {"status": "ok"}


@app.post("/api/auth/token", tags=["auth"], summary="Exchange credentials for an access token")
async def issue_token(body: TokenRequest):
    await _jitter(40, 90)
    if body.password != "demo-password":
        raise ApiError(401, "invalid_credentials", "Username or password is wrong", ["password"])
    return {"access_token": VALID_TOKEN, "token_type": "bearer", "expires_in": 3600}


# ---------------------------------------------------------------- products
@app.get("/api/products", tags=["catalog"], summary="List products (filter and page)")
async def list_products(
    category: str | None = Query(default=None, examples=["apparel"]),
    in_stock: bool | None = Query(default=None, description="true: only in stock, false: sold out"),
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
):
    await _jitter(20, 60)
    items = list(store.products.values())
    if category:
        items = [p for p in items if p["category"] == category.lower()]
    if in_stock is not None:
        items = [p for p in items if (p["stock"] > 0) == in_stock]
    return {
        "total": len(items),
        "limit": limit,
        "offset": offset,
        "products": items[offset : offset + limit],
    }


@app.get("/api/products/search", tags=["catalog"], summary="Search products by name")
async def search_products(q: str = Query(default="", examples=["mug"])):
    # Deliberately slow: no index, scans everything.
    await _jitter(SLOW_SEARCH_MS, SLOW_SEARCH_MS + 250)
    hits = [p for p in store.products.values() if q.lower() in p["name"].lower()]
    return {"query": q, "total": len(hits), "results": hits}


@app.get("/api/products/{product_id}", tags=["catalog"], summary="Get one product")
async def get_product(product_id: str = PRODUCT_ID):
    await _jitter(15, 40)
    return _get_product(product_id)


@app.post("/api/products", tags=["catalog"], summary="Create a product", status_code=201)
async def create_product(body: ProductCreate, authorization: str | None = Header(default=None)):
    await _jitter(40, 90)
    require_token(authorization)
    if body.id and body.id in store.products:
        raise ApiError(409, "product_exists", f"Product {body.id} already exists", ["id"])
    pid = body.id or _new_product_id(body.name)
    store.products[pid] = _product(
        pid, body.name, body.category.lower(), body.price_cents, body.stock
    )
    _changed()
    return store.products[pid]


def _new_product_id(name: str) -> str:
    base = "sku_" + (re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "item")
    pid, n = base, 2
    while pid in store.products:
        pid, n = f"{base}_{n}", n + 1
    return pid


@app.patch("/api/products/{product_id}", tags=["catalog"], summary="Update a product")
async def update_product(
    body: ProductUpdate,
    product_id: str = PRODUCT_ID,
    authorization: str | None = Header(default=None),
):
    await _jitter(30, 70)
    require_token(authorization)
    product = _get_product(product_id)
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise ApiError(422, "no_changes", "Send at least one of name, category, price_cents, stock")
    if None in changes.values():
        nulls = [k for k, v in changes.items() if v is None]
        raise ApiError(422, "null_value", f"{', '.join(nulls)} cannot be null", nulls)
    if "category" in changes:
        changes["category"] = changes["category"].lower()
    product.update(changes, updated_at=_iso(_now()))
    _changed()
    return product


@app.delete("/api/products/{product_id}", tags=["catalog"], summary="Delete a product")
async def delete_product(
    product_id: str = PRODUCT_ID, authorization: str | None = Header(default=None)
):
    await _jitter(30, 70)
    require_token(authorization)
    product = _get_product(product_id)
    del store.products[product_id]
    _changed()
    return {"deleted": True, "id": product_id, "name": product["name"]}


# ---------------------------------------------------------------- checkout and orders
def apply_coupon(subtotal_cents: int, code: str | None) -> int:
    if not code:
        return 0
    if code not in store.coupons:
        raise ApiError(422, "invalid_coupon", f"Coupon {code} does not exist", ["coupon_code"])
    percent = store.coupons[code]
    return subtotal_cents * percent // 100  # TypeError for SPRING25: '25' is a string


@app.post(
    "/api/checkout",
    tags=["orders"],
    summary="Place an order from a cart (creates an order awaiting payment)",
    status_code=201,
    responses={
        401: {"description": "Missing, invalid or expired token"},
        402: {"description": "Card declined"},
        404: {"description": "Unknown product"},
        409: {"description": "Not enough stock"},
        422: {"description": "Validation failed"},
    },
)
async def checkout(body: CheckoutRequest, authorization: str | None = Header(default=None)):
    await _jitter(120, 260)
    require_token(authorization)

    if not body.cart.items:
        raise ApiError(422, "empty_cart", "Cart must contain at least one item", ["cart.items"])

    wanted: Counter[str] = Counter()
    first_index: dict[str, int] = {}
    for i, item in enumerate(body.cart.items):
        if item.product_id not in store.products:
            raise ApiError(
                404,
                "unknown_product",
                f"No product {item.product_id}",
                [f"cart.items.{i}.product_id"],
            )
        wanted[item.product_id] += item.quantity
        first_index.setdefault(item.product_id, i)
    for pid, qty in wanted.items():
        product = store.products[pid]
        if product["stock"] < qty:
            left = f"only {product['stock']} left" if product["stock"] else "sold out"
            raise ApiError(
                409,
                "out_of_stock",
                f"{product['name']} is {left}, {qty} requested",
                [f"cart.items.{first_index[pid]}.quantity"],
            )

    today = _now()
    if (body.payment.exp_year, body.payment.exp_month) < (today.year, today.month):
        raise ApiError(422, "card_expired", "Card has expired", ["payment.exp_year"])
    if body.payment.number.endswith("0002"):
        raise ApiError(402, "card_declined", "Card was declined by the issuer", ["payment.number"])

    subtotal = sum(store.products[pid]["price_cents"] * qty for pid, qty in wanted.items())
    discount = apply_coupon(subtotal, body.coupon_code)  # may crash: nothing changed yet

    for pid, qty in wanted.items():
        store.products[pid]["stock"] -= qty
    order = store._add_order(
        list(wanted.items()),
        "pending_payment",
        body.shipping_address.city,
        body.shipping_address.country.upper(),
        _now(),
        coupon=body.coupon_code,
        discount=discount,
        card=body.payment.number,
    )
    _changed()
    return order


@app.get("/api/orders", tags=["orders"], summary="List orders, newest first")
async def list_orders(
    status: str | None = Query(default=None, description=", ".join(ORDER_STATUSES)),
    limit: int = Query(default=20, ge=1, le=50),
    authorization: str | None = Header(default=None),
):
    await _jitter(30, 80)
    require_token(authorization)
    if status and status not in ORDER_STATUSES:
        raise ApiError(
            422, "invalid_status", f"status must be one of {', '.join(ORDER_STATUSES)}", ["status"]
        )
    orders = sorted(
        store.orders.values(),
        key=lambda o: (o["created_at"], int(o["id"].removeprefix("ord_"))),
        reverse=True,
    )
    if status:
        orders = [o for o in orders if o["status"] == status]
    return {"total": len(orders), "orders": orders[:limit]}


@app.get("/api/orders/{order_id}", tags=["orders"], summary="Get an order")
async def get_order(order_id: str = ORDER_ID, authorization: str | None = Header(default=None)):
    await _jitter(30, 80)
    require_token(authorization)
    return _get_order(order_id)


@app.post("/api/orders/{order_id}/cancel", tags=["orders"], summary="Cancel an order")
async def cancel_order(order_id: str = ORDER_ID, authorization: str | None = Header(default=None)):
    await _jitter(60, 140)
    require_token(authorization)
    order = _get_order(order_id)
    if order["status"] not in ("pending_payment", "paid"):
        raise ApiError(
            409,
            "cannot_cancel",
            f"Order {order['id']} is {order['status'].replace('_', ' ')} and can't be cancelled",
            ["order_id"],
        )
    restocked = store.restock(order)
    store.set_status(order, "cancelled")
    _changed()
    return {**order, "restocked": restocked}


# ---------------------------------------------------------------- webhooks
# event type -> (order statuses it applies to, new status)
WEBHOOK_TRANSITIONS = {
    "payment.succeeded": ({"pending_payment"}, "paid"),
    "payment.failed": ({"pending_payment"}, "payment_failed"),
    "refund.created": ({"paid", "shipped"}, "refunded"),
    "order.shipped": ({"paid"}, "shipped"),
}


@app.post(
    "/api/webhooks/payment",
    tags=["webhooks"],
    summary="Receive a payment or order webhook (HMAC signed)",
    description=(
        "Headers: X-Timestamp (unix seconds) and X-Signature: "
        "sha256=HMAC_SHA256(secret, '<timestamp>.<raw body>'). "
        "Events older than 5 minutes are rejected. Each event id is processed once."
    ),
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": WebhookEvent.model_json_schema()}},
        }
    },
    responses={
        400: {"description": "Body is not valid JSON"},
        401: {"description": "Missing, wrong or expired signature"},
        404: {"description": "Unknown order"},
        409: {"description": "Duplicate event, or order in the wrong state"},
        422: {"description": "Missing fields, unknown event type or wrong amount"},
    },
)
async def payment_webhook(
    request: Request,
    x_signature: str | None = Header(default=None),
    x_timestamp: str | None = Header(default=None),
):
    raw = await request.body()
    await _jitter(20, 50)
    delivery = {
        "id": f"dlv_{store.next_delivery}",
        "received_at": _iso(_now()),
        "event_id": None,
        "type": None,
        "order_id": None,
    }
    store.next_delivery += 1
    try:
        result = _handle_webhook(raw, x_signature, x_timestamp, delivery)
    except ApiError as exc:
        delivery.update(status=exc.status, outcome=exc.code)
        store.deliveries.appendleft(delivery)
        _changed()
        raise
    delivery.update(status=200, outcome="processed")
    store.deliveries.appendleft(delivery)
    _changed()
    return result


def _handle_webhook(
    raw: bytes, signature: str | None, timestamp: str | None, delivery: dict
) -> dict:
    if not signature:
        raise ApiError(401, "missing_signature", "X-Signature header is required")
    if not timestamp or not timestamp.strip().isdigit():
        raise ApiError(401, "missing_timestamp", "X-Timestamp header (unix seconds) is required")
    age = time.time() - int(timestamp)
    if abs(age) > WEBHOOK_TOLERANCE_S:
        raise ApiError(
            401, "timestamp_too_old", f"Event was signed {round(age)} seconds ago, limit is 300"
        )
    signed = timestamp.strip().encode() + b"." + raw
    expected = "sha256=" + hmac.new(WEBHOOK_SECRET.encode(), signed, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise ApiError(401, "bad_signature", "Signature does not match the payload")

    try:
        event = json.loads(raw)
    except ValueError:
        raise ApiError(400, "malformed_payload", "Body is not valid JSON") from None
    if not isinstance(event, dict):
        raise ApiError(400, "malformed_payload", "Body must be a JSON object")
    delivery.update(
        event_id=event.get("id"), type=event.get("type"), order_id=event.get("order_id")
    )
    missing = [f for f in ("id", "type", "order_id") if not event.get(f)]
    if missing:
        raise ApiError(422, "missing_fields", f"Missing {', '.join(missing)}", missing)
    wrong = [f for f in ("id", "type", "order_id") if not isinstance(event[f], str)]
    if isinstance(event["order_id"], int) and not isinstance(event["order_id"], bool):
        wrong = [f for f in wrong if f != "order_id"]  # 1002 works as well as "ord_1002"
    if wrong:
        raise ApiError(422, "invalid_fields", f"{', '.join(wrong)} must be text", wrong)

    if event["id"] in store.seen_events:
        raise ApiError(409, "duplicate_event", f"Event {event['id']} was already processed", ["id"])
    if event["type"] not in WEBHOOK_TRANSITIONS:
        raise ApiError(
            422,
            "unknown_event_type",
            f"Event type {event['type']} is not handled. Handled: {', '.join(WEBHOOK_TRANSITIONS)}",
            ["type"],
        )
    order = _get_order(str(event["order_id"]))
    allowed, new_status = WEBHOOK_TRANSITIONS[event["type"]]
    if order["status"] not in allowed:
        raise ApiError(
            409,
            "invalid_order_state",
            f"{event['type']} can't apply: order {order['id']} is {order['status'].replace('_', ' ')}",
            ["order_id"],
        )
    amount = event.get("amount_cents")
    if amount is not None:
        if not isinstance(amount, int) or isinstance(amount, bool):
            raise ApiError(
                422, "invalid_amount", "amount_cents must be an integer", ["amount_cents"]
            )
        if amount < 0:
            raise ApiError(
                422, "invalid_amount", "amount_cents can't be negative", ["amount_cents"]
            )
        if event["type"].startswith("payment.") and amount != order["total_cents"]:
            raise ApiError(
                422,
                "amount_mismatch",
                f"amount_cents {amount} does not match the order total {order['total_cents']}",
                ["amount_cents"],
            )
        if event["type"] == "refund.created" and amount > order["total_cents"]:
            raise ApiError(
                422,
                "refund_too_large",
                f"Refund {amount} is more than the order total {order['total_cents']}",
                ["amount_cents"],
            )

    previous = order["status"]
    restocked = []
    if new_status == "payment_failed" or (new_status == "refunded" and previous == "paid"):
        restocked = store.restock(order)  # nothing was shipped, so the items go back
    store.set_status(order, new_status)
    store.seen_events.add(event["id"])
    return {
        "received": True,
        "event_id": event["id"],
        "order_id": order["id"],
        "previous_status": previous,
        "order_status": new_status,
        "restocked": restocked,
    }


@app.get("/api/webhooks/deliveries", tags=["webhooks"], summary="Recent webhook deliveries")
async def webhook_deliveries(limit: int = Query(default=10, ge=1, le=100)):
    items = list(store.deliveries)
    return {"total": len(items), "deliveries": items[:limit]}


# --------------------------------------------------------------------------- sandbox controls
def same_site_only(request: Request) -> None:
    """Refuse browser requests that come from another website.

    Any page open in your browser can POST to localhost. Browsers mark those requests with an
    Origin header, so a request whose Origin isn't this server is refused. The agent and other
    tools send no Origin and are unaffected. An Origin of "null" (sandboxed frames, local files)
    is refused too.
    """
    origin = request.headers.get("origin")
    host = (request.headers.get("host") or "").lower()
    if origin is not None and urlsplit(origin).netloc.lower() != host:
        raise ApiError(403, "cross_site_request", "Requests from other websites are refused")


# Not part of the API under test (hidden from the OpenAPI spec). The page's Reset and Shuffle
# buttons and the agent's sandbox_data tool call these.
@app.get("/sandbox/state", include_in_schema=False)
async def sandbox_state():
    return store.summary()


@app.post("/sandbox/reset", include_in_schema=False, dependencies=[Depends(same_site_only)])
async def sandbox_reset():
    store.reset()
    _changed()
    return {"action": "reset", **store.summary()}


@app.post("/sandbox/shuffle", include_in_schema=False, dependencies=[Depends(same_site_only)])
async def sandbox_shuffle():
    store.shuffle()
    _changed()
    return {"action": "shuffle", **store.summary()}


# --------------------------------------------------------------------------- inspector
# The agent POSTs every request it makes (and the conversation) here; the page streams it.
INSPECTOR_HTML = Path(__file__).with_name("inspector.html")
_history: deque[dict] = deque(maxlen=300)
# Only the sandbox itself sends these. The page renders "sandbox" data, so clients can't forge it.
SERVER_ONLY_KINDS = {"sandbox", "clear"}
_subscribers: set[asyncio.Queue] = set()


SUBSCRIBER_QUEUE_SIZE = 500  # events waiting for one page; a page this far behind is dropped


def _broadcast(event: dict) -> None:
    """Send an event to every open inspector page without ever blocking or failing a request.

    A page that stops reading is disconnected (its queue gets a None). The browser then
    reconnects and reloads the history, so nothing piles up in memory.
    """
    for queue in list(_subscribers):
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            _subscribers.discard(queue)
            while not queue.empty():
                queue.get_nowait()
            queue.put_nowait(None)


def _changed() -> None:
    """Push the new data counts to open inspector pages (live, not kept in history)."""
    _broadcast({"kind": "sandbox", "state": store.summary(), "ts": time.time()})


@app.get("/", include_in_schema=False)
@app.get("/inspector", include_in_schema=False)
async def inspector_page():
    return HTMLResponse(INSPECTOR_HTML.read_text(encoding="utf-8"))


@app.get("/inspector/api", include_in_schema=False)
async def inspector_api():
    """The API under test and its endpoints, loaded exactly the way the agent loads them
    (TARGET_BASE_URL and OPENAPI_SPEC from .env, defaulting to this sandbox)."""
    import httpx
    import yaml
    from dotenv import load_dotenv

    from tester.runner import Settings
    from tester.spec import Spec

    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    settings = Settings.from_env()
    try:
        # In a thread: the spec URL may point at this same server.
        spec = await asyncio.to_thread(Spec.load, settings.spec_source)
    except (
        httpx.HTTPError,
        OSError,
        ValueError,
        KeyError,
        yaml.YAMLError,
    ) as exc:  # show it on the page
        return {
            "title": None,
            "base_url": settings.base_url,
            "error": f"{type(exc).__name__}: {exc}",
        }
    return {
        "title": spec.title,
        "base_url": settings.base_url,
        "sandbox": spec.is_sandbox,
        "endpoints": [
            {"method": e.method, "path": e.path, "summary": e.summary, "auth": e.requires_auth}
            for e in spec.endpoints.values()
        ],
    }


@app.get("/inspector/token", include_in_schema=False)
async def inspector_token():
    """A LiveKit room token, so the page can call the agent from the browser.

    Needs LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET (read from the project's .env).
    The agent joins automatically when `uv run agent.py dev` is running."""
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    url, key, secret = (
        os.getenv(k) for k in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")
    )
    if not (url and key and secret):
        return JSONResponse(
            {
                "error": "Calling from the browser needs LIVEKIT_URL, LIVEKIT_API_KEY and "
                "LIVEKIT_API_SECRET in .env. You can still talk from the terminal: `uv run agent.py console`."
            },
            status_code=503,
        )
    from livekit import api

    room = f"api-sandbox-web-{uuid.uuid4().hex[:8]}"
    token = (
        api.AccessToken(key, secret)
        .with_identity(f"developer-{uuid.uuid4().hex[:6]}")
        .with_name("You")
        .with_grants(api.VideoGrants(room_join=True, room=room))
        .to_jwt()
    )
    return {"url": url, "token": token, "room": room}


@app.post("/inspector/log", include_in_schema=False, dependencies=[Depends(same_site_only)])
async def inspector_log(request: Request):
    # A JSON content type makes a browser ask first (a CORS preflight, which this server never
    # grants), so another website can't post events with a plain form or text body.
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise ApiError(415, "invalid_event", "Send events as Content-Type: application/json")
    try:
        event = await request.json()
    except ValueError:
        raise ApiError(400, "invalid_event", "Body is not valid JSON") from None
    if not isinstance(event, dict):
        raise ApiError(400, "invalid_event", "An event must be a JSON object")
    kind = event.get("kind")
    if not isinstance(kind, str) or kind in SERVER_ONLY_KINDS:
        raise ApiError(400, "invalid_event", "An event needs a kind, and not one the sandbox sends")
    event.setdefault("ts", time.time())
    _history.append(event)
    _broadcast(event)
    return {"ok": True}


@app.post("/inspector/clear", include_in_schema=False, dependencies=[Depends(same_site_only)])
async def inspector_clear():
    _history.clear()
    _broadcast({"kind": "clear"})
    return {"ok": True}


@app.get("/inspector/events", include_in_schema=False)
async def inspector_events():
    queue: asyncio.Queue = asyncio.Queue(maxsize=SUBSCRIBER_QUEUE_SIZE)
    _subscribers.add(queue)

    async def stream():
        try:
            for event in list(_history):
                yield f"data: {json.dumps(event)}\n\n"
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                    if event is None:  # fell too far behind: end, the browser reconnects
                        return
                    yield f"data: {json.dumps(event)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            _subscribers.discard(queue)

    return StreamingResponse(stream(), media_type="text/event-stream")
