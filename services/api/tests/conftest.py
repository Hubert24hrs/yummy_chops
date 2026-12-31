from __future__ import annotations

import functools
import json
import os
import ssl
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest

import firestore_rules
from gudmeal_api.config import DEFAULT_CHANNEL_TOKEN_SECRET, Settings
from gudmeal_api.container import Container, build_container
from gudmeal_api.domain.hours import OpeningHours
from gudmeal_api.domain.models import DeliveryAssignment, Order
from gudmeal_api.ledger.db import Database
from gudmeal_api.main import create_app
from gudmeal_api.repositories import MemoryDocumentStore
from gudmeal_api.security import channel_tokens
from gudmeal_api.security.auth import StaticTokenVerifier
from gudmeal_api.security.rbac import Principal
from gudmeal_api.seed import seed
from gudmeal_api.services.files import MemoryFileStore
from gudmeal_api.services.infra import MemoryIdentityAdmin, RecordingTaskQueue


def _p(uid: str, *roles: str, restaurants: dict[str, str] | None = None, **kw: Any) -> Principal:
    return Principal(uid=uid, roles=frozenset({"customer", *roles}), restaurant_roles=restaurants or {}, **kw)


PRINCIPALS: dict[str, Principal] = {
    "customer": _p("cust-1", email="ada@example.com", name="Ada Obi", phone="+2348011111111"),
    "customer2": _p("cust-2", name="Bayo"),
    "customer3": _p("cust-3", name="Chika", phone="+2348044444444"),
    "owner": _p("demo-owner-1", "restaurant_owner", restaurants={"r-jollof-junction": "owner"}),
    "kitchen": _p("staff-1", "restaurant_staff", restaurants={"r-jollof-junction": "staff"}),
    "other_owner": _p("owner-2", "restaurant_owner", restaurants={"r-suya-lane": "owner"}),
    "rider1": _p("demo-rider-1", "rider", name="Chidi Okafor"),
    "rider2": _p("demo-rider-2", "rider", name="Bola Adeyemi"),
    "rider3": _p("demo-rider-3", "rider"),
    "rider4": _p("demo-rider-4", "rider"),
    "rider5": _p("demo-rider-5", "rider", name="Ifeanyi Eze"),  # Enugu
    "rider6": _p("demo-rider-6", "rider", name="Ngozi Nwosu"),  # Enugu
    "hub": _p("hub-1", "hub_agent"),
    "support": _p("support-1", "support_agent"),
    "ops": _p("ops-1", "operations_manager"),
    "finance": _p("fin-1", "finance_manager"),
    "marketing": _p("marketing-1", "marketing_manager"),
    "admin": _p("admin-1", "super_admin"),
}

LEKKI = {"lat": 6.4410, "lng": 3.4600}
ADDRESS = {
    "label": "Home",
    "line1": "5 Bisola Durosinmi-Etti Drive",
    "area": "Lekki Phase 1",
    "location": LEKKI,
    "contact_phone": "+2348011111111",
}


def auth(name: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {name}"}


def idem() -> dict[str, str]:
    return {"Idempotency-Key": f"test-{uuid.uuid4().hex}"}


async def join_plus(client: httpx.AsyncClient, who: str = "customer") -> str:
    """Join Yummy Chops Plus, or renew it, and pay for it. Returns the payment's reference."""
    r = await client.post("/v1/plus/subscribe", json={}, headers={**auth(who), **idem()})
    assert r.status_code == 201, r.text
    ref = r.json()["payment"]["reference"]
    paid = await client.post(f"/v1/dev/sandbox-checkout/{ref}/complete?outcome=success")
    assert paid.status_code == 303, paid.text
    return ref


@functools.cache
def _certificates() -> ssl.SSLContext:
    """Reading them takes longer than many a test: once is enough for all."""
    return httpx.create_ssl_context()


async def make_container(
    database_url: str = "sqlite+aiosqlite:///:memory:",
    db: Database | None = None,
    demo: bool = True,
    **overrides: Any,
) -> Container:
    """`demo=False`: an empty database, as production starts."""
    options: dict[str, Any] = {
        "environment": "test",
        "database_url": database_url,
        "seed_demo_data": False,
        "internal_shared_secret": "test-internal-secret",
        "public_base_url": "http://test",
        "payment_callback_url": "http://web.test/checkout/callback",
        "file_store": "memory",
        # Riders are called at once; tests/integration/test_calling_riders.py checks when they are called really.
        "dispatch_call_lead_minutes": 999,
    }
    settings = Settings(**(options | overrides))
    if db is not None:
        await db.create_all()
    c = await build_container(
        settings,
        store=MemoryDocumentStore(),
        db=db,
        http=httpx.AsyncClient(timeout=settings.payment_http_timeout_seconds, verify=_certificates()),
        verifier=StaticTokenVerifier(PRINCIPALS),
        identity=MemoryIdentityAdmin(),
        task_queue=RecordingTaskQueue,
        files=MemoryFileStore(),  # tests never reach a real bucket, whatever FILE_STORE says
    )
    c.whatsapp.agents = NoYummy()
    if not demo:
        return c
    await seed(c.repos)
    for r in await c.repos.restaurants.find():  # deterministic tests: open around the clock
        await c.repos.restaurants.update(
            r.id, {"opening_hours": OpeningHours.every_day("00:00", "24:00").model_dump()}
        )
    return c


@pytest.fixture(autouse=True)
def as_firestore_would(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """What Firestore would refuse fails the test, also in handlers of events, which only log their errors."""
    refused: list[str] = []
    ask, apply = MemoryDocumentStore.query, MemoryDocumentStore._apply

    async def query(self, collection, *, where=(), order_by=(), limit=None):
        where, order_by = list(where), list(order_by)
        if why := firestore_rules.problem(collection, where, order_by):
            refused.append(why)
        return await ask(self, collection, where=where, order_by=order_by, limit=limit)

    def write(self, kind, path, data, merge):
        if why := firestore_rules.bad_write(kind, path, data):
            refused.append(why)
        return apply(self, kind, path, data, merge)

    monkeypatch.setattr(MemoryDocumentStore, "query", query)
    monkeypatch.setattr(MemoryDocumentStore, "_apply", write)
    yield
    assert not refused, f"Firestore would refuse this: {sorted(set(refused))}"


@pytest.fixture
async def container() -> AsyncIterator[Container]:
    db = None
    url = os.environ.get("TEST_DATABASE_URL")
    if url:  # CI runs the same suite against PostgreSQL
        db = Database(url)
        from gudmeal_api.ledger.tables import Base

        async with db.engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
    c = await make_container(url or "sqlite+aiosqlite:///:memory:", db=db)
    yield c
    await c.close()


class NoYummy:
    """In place of the assistant's own service, which no test reaches. It only erases the chats of a deleted account."""

    def __init__(self) -> None:
        self.forgotten: list[str] = []

    async def forget(self, token: str) -> None:
        self.forgotten.append(channel_tokens.verify(DEFAULT_CHANNEL_TOKEN_SECRET, token)["uid"])


class PubSub:
    """The event bus as it is online: publishing only hands an event over, and its handlers run later, in another request. The
    tests' own bus runs them inside publish(), which hides what goes wrong in between."""

    def __init__(self, container: Container) -> None:
        self.c = container
        self.waiting: list[tuple[str, dict[str, Any]]] = []
        self.lost: set[str] = set()  # topics whose events never arrive

    async def publish(self, topic: str, payload: dict[str, Any]) -> None:
        if topic not in self.lost:
            self.waiting.append((topic, json.loads(json.dumps(payload, default=str))))

    async def deliver(self, *only: str) -> int:
        """Brings what is waiting (of these topics, when some are named), and what that leads to."""
        done = 0
        while (
            at := next((i for i, (t, _) in enumerate(self.waiting) if not only or t in only), None)
        ) is not None:
            await self.c.handlers.dispatch(*self.waiting.pop(at))
            done += 1
        return done


@pytest.fixture
def pubsub(container: Container, monkeypatch: pytest.MonkeyPatch) -> PubSub:
    bus = PubSub(container)
    monkeypatch.setattr(container.bus, "publish", bus.publish)
    return bus


@pytest.fixture
async def client(container: Container) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(container.settings, container=container)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


class Flow:
    """Helpers that drive the API like the real clients do."""

    def __init__(self, client: httpx.AsyncClient, container: Container) -> None:
        self.client = client
        self.c = container

    async def quote(
        self,
        who: str = "customer",
        *,
        restaurant_id: str = "r-jollof-junction",
        lines: list | None = None,
        fulfillment: str = "delivery",
        voucher: str | None = None,
        scheduled_for: datetime | None = None,
    ) -> dict[str, Any]:
        lines = lines or [
            {
                "item_id": "jj-party-jollof",
                "quantity": 2,
                "selections": [{"group_id": "r-jollof-junction-protein", "choice_ids": ["chicken"]}],
            },
            {"item_id": "r-jollof-junction-drink-0", "quantity": 2},
        ]
        body: dict[str, Any] = {"restaurant_id": restaurant_id, "lines": lines, "fulfillment": fulfillment}
        if fulfillment == "delivery":
            body["delivery_address"] = ADDRESS
        if voucher:
            body["voucher_code"] = voucher
        if scheduled_for:
            body["scheduled_for"] = scheduled_for.isoformat()
        r = await self.client.post("/v1/quotes", json=body, headers=auth(who))
        assert r.status_code == 201, r.text
        return r.json()

    async def order(self, who: str = "customer", **kw: Any) -> dict[str, Any]:
        quote = await self.quote(who, **kw)
        r = await self.client.post(
            "/v1/orders", json={"quote_id": quote["id"], "channel": "web"}, headers={**auth(who), **idem()}
        )
        assert r.status_code == 201, r.text
        return r.json()

    async def paid_order(self, who: str = "customer", **kw: Any) -> dict[str, Any]:
        order = await self.order(who, **kw)
        r = await self.client.post(
            f"/v1/orders/{order['id']}/checkout", json={}, headers={**auth(who), **idem()}
        )
        assert r.status_code == 200, r.text
        ref = r.json()["reference"]
        r = await self.client.post(f"/v1/dev/sandbox-checkout/{ref}/complete?outcome=success")
        assert r.status_code == 303, r.text
        return await self.get(order["id"], who) | {"payment_reference": ref}

    async def get(self, order_id: str, who: str = "customer") -> dict[str, Any]:
        r = await self.client.get(f"/v1/orders/{order_id}", headers=auth(who))
        assert r.status_code == 200, r.text
        return r.json()

    async def ready(self, order_id: str, shop: str = "r-jollof-junction", who: str = "kitchen") -> None:
        """The shop has packed it: from now on a rider can collect it."""
        r = await self.client.post(
            f"/v1/partner/restaurants/{shop}/orders/{order_id}/ready", headers=auth(who)
        )
        assert r.status_code == 200, r.text

    async def deliver(self, order_id: str, who: str = "customer") -> dict[str, Any]:
        """The kitchen accepts a paid Jollof Junction order, the offered rider picks it up and delivers it with
        the customer's code; the order is then completed and settled."""
        await self.accept(order_id)
        rider = await self.take(order_id)
        await self.ready(order_id)
        await self.collect(order_id, rider)
        r = await self.client.post(
            f"/v1/rider/deliveries/{order_id}/deliver",
            json={"code": (await self.codes(order_id, who))["delivery_code"]},
            headers=auth(rider),
        )
        assert r.status_code == 200, r.text
        return await self.get(order_id, who)

    async def accept(
        self, order_id: str, minutes: int = 10, shop: str = "r-jollof-junction", who: str = "kitchen"
    ) -> dict[str, Any]:
        r = await self.client.post(
            f"/v1/partner/restaurants/{shop}/orders/{order_id}/accept",
            json={"prep_minutes": minutes},
            headers=auth(who),
        )
        assert r.status_code == 200, r.text
        return r.json()

    async def offer(self, order_id: str) -> DeliveryAssignment | None:
        """The offer that is out for this order, or for its trip."""
        found = await self.c.repos.assignments.find(where=[("status", "==", "offered")])
        return next((a for a in found if order_id in (a.order_id, *a.trip_order_ids)), None)

    async def take(self, order_id: str) -> str:
        """The rider who was asked says yes. Their name in PRINCIPALS."""
        offer = await self.offer(order_id)
        assert offer is not None
        rider = who_is(offer.rider_id)
        r = await self.client.post(f"/v1/rider/offers/{offer.id}/accept", headers=auth(rider))
        assert r.status_code == 200, r.text
        return rider

    async def collect(self, order_id: str, rider: str) -> None:
        r = await self.client.post(f"/v1/rider/deliveries/{order_id}/pickup", headers=auth(rider))
        assert r.status_code == 200, r.text

    async def codes(self, order_id: str, who: str = "customer") -> dict[str, str]:
        return (await self.client.get(f"/v1/orders/{order_id}/codes", headers=auth(who))).json()

    async def doc(self, order_id: str) -> Order:
        """The order as it is stored."""
        order = await self.c.repos.orders.get(order_id)
        assert order is not None
        return order

    async def later(self, order_id: str, **by: float) -> None:
        """Time passes for this order: everything that happened to it happened this much earlier."""
        back = timedelta(**by)
        order = await self.doc(order_id)
        moved: dict[str, Any] = {
            k: v - back for k, v in order.model_dump().items() if isinstance(v, datetime)
        }
        if order.changes:
            moved["changes"] = [
                {k: v - back if isinstance(v, datetime) else v for k, v in change.model_dump().items()}
                for change in order.changes
            ]
        await self.c.repos.orders.update(order_id, moved)
        for alert in await self.c.repos.tickets.find(where=[("order_id", "==", order_id)]):
            if alert.category != "operations":
                continue
            earlier: dict[str, Any] = {
                "created_at": alert.created_at - back,
                "updated_at": alert.updated_at - back,
                "notes": [n | {"at": n["at"] - back} for n in alert.notes],
            }
            if since := alert.facts.get("since"):
                since = (datetime.fromisoformat(since) - back).isoformat()
                earlier["facts"] = alert.facts | {"since": since}
            await self.c.repos.tickets.update(alert.id, earlier)

    async def sweep(self) -> dict[str, int]:
        r = await self.client.post(
            "/internal/jobs/sweep", headers={"X-Internal-Token": "test-internal-secret"}
        )
        assert r.status_code == 200, r.text
        return r.json()

    async def alerts(self, who: str = "support") -> dict[str, dict[str, Any]]:
        """The open alerts that this person of the team sees, by rule."""
        r = await self.client.get("/v1/admin/alerts", headers=auth(who))
        assert r.status_code == 200, r.text
        return {a["rule"]: a for a in r.json()["items"]}

    async def limits(self, **parts: dict[str, Any]) -> None:
        """The team changes its limits: `limits(riders={"pickup_code": True})`."""
        url = "/v1/admin/config/operations"
        doc = (await self.client.get(url, headers=auth("admin"))).json()
        for part, values in parts.items():
            doc[part] |= values
        r = await self.client.put(url, json=doc, headers=auth("admin"))
        assert r.status_code == 200, r.text

    def told(self, who: str) -> list[str]:
        """Titles of the notices this person got, the newest last."""
        return [n.title for n in self.c.notifier.sent if n.recipient_uid == PRINCIPALS[who].uid]


def who_is(uid: str) -> str:
    return next(name for name, p in PRINCIPALS.items() if p.uid == uid)


@pytest.fixture
def flow(client: httpx.AsyncClient, container: Container) -> Flow:
    return Flow(client, container)
