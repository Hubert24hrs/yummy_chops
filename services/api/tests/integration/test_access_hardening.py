"""Who sees what, and what the API refuses outright (fixes from the November 2026 audit)."""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from conftest import PRINCIPALS, Flow, auth
from gudmeal_api.api.deps import client_ip
from gudmeal_api.api.serializers import order_view
from gudmeal_api.config import Settings
from gudmeal_api.errors import RateLimited
from gudmeal_api.main import create_app
from gudmeal_api.security.compare import same_secret
from gudmeal_api.security.rate_limit import RateLimiter
from gudmeal_api.security.rbac import Principal


async def test_the_shop_sees_progress_but_not_the_map(flow: Flow, client: httpx.AsyncClient) -> None:
    order = await flow.paid_order()
    for who, sees_map in (("customer", True), ("ops", True), ("kitchen", False), ("owner", False)):
        r = await client.get(f"/v1/orders/{order['id']}/tracking", headers=auth(who))
        assert r.status_code == 200, (who, r.text)
        body = r.json()
        assert body["status"] == order["status"]
        assert (body["dropoff_location"] is not None) is sees_map, who
        assert body["route_polyline"] is None or sees_map, who
        assert body["rider_location"] is None or sees_map, who
    r = await client.get(f"/v1/orders/{order['id']}/tracking", headers=auth("customer2"))
    assert r.status_code == 404  # someone else's order


async def test_only_riders_raise_rider_emergencies(client: httpx.AsyncClient) -> None:
    body = {"description": "My bike was hit at the junction"}
    assert (await client.post("/v1/rider/emergency", json=body, headers=auth("customer"))).status_code == 403
    assert (await client.post("/v1/rider/emergency", json=body, headers=auth("rider1"))).status_code == 201


#: The Command Centre's pages with what they read. The menu shows each page by one permission of the person signed in
#: (`NAV` in apps/admin/src/app/(console)/layout.tsx), so every call of a page must follow that permission.
PAGES = {
    "orders:read_all": ["overview", "orders"],
    "applications:review": ["applications"],
    "riders:manage": ["rider-kyc", "riders"],
    "restaurants:manage": ["restaurants", "businesses"],
    "refunds:request": ["refunds"],
    "payments:read": ["payments"],
    "ledger:read": ["ledger", "settlements", "payouts"],
    "payouts:approve": ["carriers/balances"],
    "hubs:operate": ["hubs"],
    "analytics:read": ["analytics", "growth", "config/growth", "config/pricing"],
    "promotions:manage": ["vouchers", "vouchers/shops"],
    "support:manage": ["support/tickets", "emergencies"],
    "config:read": ["flags", "config/pricing"],
    "audit:read": ["audit"],
}


@pytest.mark.parametrize("who", ["support", "ops", "finance", "marketing", "hub", "admin"])
async def test_each_role_can_open_every_page_its_menu_shows(client: httpx.AsyncClient, who: str) -> None:
    mine = (await client.get("/v1/me", headers=auth(who))).json()["permissions"]
    for needs, paths in PAGES.items():
        for path in paths:
            r = await client.get(f"/v1/admin/{path}", headers=auth(who))
            assert (r.status_code == 200) == (needs in mine), f"{who} on {path}: {r.status_code}"


@pytest.mark.parametrize(
    ("who", "somebody_else", "method", "path", "body"),
    [
        ("customer", "customer2", "POST", "/v1/orders/none/cancel", {}),
        ("customer", "customer2", "POST", "/v1/orders/none/dispute", {"reason": "It never came"}),
        ("customer", "customer2", "PATCH", "/v1/orders/none/instructions", {"gate": "Second gate"}),
        ("customer", "customer2", "POST", "/v1/orders/none/changes/none", {"answer": "remove"}),
        ("customer", "customer2", "POST", "/v1/orders/none/review", {"food_rating": 5}),
        ("rider1", "rider2", "POST", "/v1/rider/deliveries/none/unassign", {"reason_code": "bike_problem"}),
    ],
)
async def test_too_many_tries_have_to_wait(
    client: httpx.AsyncClient, who, somebody_else, method, path, body
) -> None:
    async def ask(uid: str) -> httpx.Response:
        return await client.request(method, path, json=body, headers=auth(uid))

    first = await ask(who)
    assert first.status_code == 404, first.text
    answers = [await ask(who) for _ in range(24)]
    assert answers[-1].status_code == 429
    error = answers[-1].json()["error"]
    assert error["code"] == "rate_limited" and error["details"]["retry_after_seconds"] >= 1
    assert (await ask(somebody_else)).status_code == 404, "nobody else is held up by it"


async def test_a_marketer_picks_a_shop_by_name_and_sees_nothing_else_of_it(client: httpx.AsyncClient) -> None:
    shops = (await client.get("/v1/admin/vouchers/shops", headers=auth("marketing"))).json()
    assert {"id": "r-jollof-junction", "name": "Jollof Junction", "area": "Lekki Phase 1"} in shops
    assert all(set(s) == {"id", "name", "area"} for s in shops)
    body = {"kind": "percent", "value": 1_000, "restaurant_id": "r-jollof-junction"}
    r = await client.put("/v1/admin/vouchers/LEKKI10", json=body, headers=auth("marketing"))
    assert r.status_code == 200, r.text


async def test_campaign_vouchers_only_and_their_counters_stay(client: httpx.AsyncClient, container) -> None:
    voucher = {
        "kind": "fixed",
        "value": 50_000,
        "per_customer_limit": 1,
        "used_count": 999,
        "customer_id": "x",
    }
    r = await client.put("/v1/admin/vouchers/SPRING500", json=voucher, headers=auth("admin"))
    assert r.status_code == 200, r.text
    saved = await container.repos.vouchers.get("SPRING500")
    assert saved.used_count == 0 and saved.customer_id is None and saved.source == "campaign"
    # A customer's own reward voucher cannot be overwritten from the Command Centre.
    personal = saved.model_copy(update={"code": "PTS-ADA-1", "customer_id": "cust-1", "source": "points"})
    await container.repos.vouchers.save(personal)
    r = await client.put("/v1/admin/vouchers/PTS-ADA-1", json=voucher, headers=auth("admin"))
    assert r.status_code == 409
    shop_paid = {"kind": "fixed", "value": 50_000, "funded_by": "restaurant"}
    r = await client.put("/v1/admin/vouchers/SHOPPAYS", json=shop_paid, headers=auth("admin"))
    assert r.status_code == 422


async def test_huge_bodies_are_refused_before_they_are_read(client: httpx.AsyncClient) -> None:
    r = await client.post(
        "/v1/webhooks/whatsapp", content=b"{}", headers={"content-length": str(64 * 1024 * 1024)}
    )
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "too_large"


async def test_our_websites_can_read_what_went_wrong(container, monkeypatch, caplog) -> None:
    """A browser shows an answer only when it says which website may read it; without that they'd blame the connection."""
    ours = container.settings.cors_origins[0]
    app = create_app(container.settings, container=container)

    async def breaks(**_filters):
        raise RuntimeError("nobody expected this")

    monkeypatch.setattr(container.catalog, "list_restaurants", breaks)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        for site, may in ((ours, ours), ("https://somebody.example", None)):
            failed = await http.get("/v1/restaurants", headers={"Origin": site, "X-Request-ID": "case-4711"})
            assert failed.status_code == 500 and failed.headers.get("access-control-allow-origin") == may
            error = failed.json()["error"]
            assert error["request_id"] == "case-4711"
            assert error["message"].endswith("tell our team this number: case-471")
            huge = {"Origin": site, "content-length": str(64 * 1024 * 1024)}
            refused = await http.post("/v1/orders", content=b"{}", headers=huge)
            assert refused.status_code == 413
            assert refused.headers.get("access-control-allow-origin") == may
    [first, _] = [r for r in caplog.records if r.message == "unhandled error"]
    assert first.extra_fields["request_id"] == "case-4711"  # what they tell our team is in the log


def test_the_callers_address_is_the_one_our_proxy_saw() -> None:
    def request(xff: str | None, hops: int) -> SimpleNamespace:
        headers = {"x-forwarded-for": xff} if xff is not None else {}
        settings = Settings(_env_file=None, trusted_proxy_hops=hops)
        return SimpleNamespace(
            headers=headers,
            client=SimpleNamespace(host="10.0.0.9"),
            app=SimpleNamespace(state=SimpleNamespace(container=SimpleNamespace(settings=settings))),
        )

    # Cloud Run appends the real address last; anything before it is whatever the caller typed.
    assert client_ip(request("6.6.6.6, 41.58.1.2", 1)) == "41.58.1.2"
    assert client_ip(request("41.58.1.2", 1)) == "41.58.1.2"
    assert client_ip(request("6.6.6.6, 41.58.1.2, 35.191.0.1", 2)) == "41.58.1.2"
    assert client_ip(request("6.6.6.6", 0)) == "10.0.0.9"  # no proxy in front: the header means nothing
    assert client_ip(request(None, 1)) == "10.0.0.9"


def test_the_rate_limiter_keeps_a_bounded_number_of_keys() -> None:
    limiter = RateLimiter(max_buckets=3)
    for key in ("a", "b", "c"):
        limiter.check(key, capacity=1, refill_per_second=0)
    limiter.check("d", capacity=1, refill_per_second=0)  # "a", the least recently used, is dropped
    assert list(limiter._buckets) == ["b", "c", "d"]


def test_secrets_compare_safely_whatever_the_caller_sends() -> None:
    assert same_secret("s3cret", "s3cret")
    assert not same_secret("s3cret", "S3cret")
    assert not same_secret("s3cret", None)
    assert not same_secret("s3cret", "sécret")  # text outside ASCII is simply wrong, not a server error


async def test_support_refunds_stay_within_what_was_paid(flow: Flow, client: httpx.AsyncClient) -> None:
    order = await flow.paid_order()
    r = await client.post(
        "/v1/support/tickets",
        json={"order_id": order["id"], "category": "late_delivery", "description": "Where is my food?"},
        headers=auth("customer"),
    )
    assert r.status_code == 201, r.text
    ticket = r.json()["id"]
    total = order["breakdown"]["total_kobo"]

    async def resolve(who: str, amount: int) -> httpx.Response:
        body = {"status": "resolved", "resolution": "Sorry", "refund_amount_kobo": amount}
        return await client.patch(f"/v1/admin/support/tickets/{ticket}", json=body, headers=auth(who))

    # The order is still under way: refunding it stops it, which is for operations, and only in full.
    assert (await resolve("support", total)).status_code == 403
    assert (await resolve("ops", total // 2)).status_code == 422
    assert (await resolve("ops", total + 1)).status_code == 422
    assert (await resolve("ops", total)).status_code == 200


async def test_profile_and_address_edits(client: httpx.AsyncClient) -> None:
    r = await client.patch(
        "/v1/me/profile", json={"allergens": None, "marketing_consent": None}, headers=auth("customer")
    )
    assert r.status_code == 200, r.text
    address = {
        "label": "Home",
        "line1": "5 Bisola Durosinmi-Etti Drive",
        "area": "Lekki Phase 1",
        "location": {"lat": 6.441, "lng": 3.46},
    }
    for _ in range(20):
        assert (
            await client.post("/v1/me/addresses", json=address, headers=auth("customer2"))
        ).status_code == 201
    r = await client.put("/v1/me/addresses/brand-new-id", json=address, headers=auth("customer2"))
    assert r.status_code == 422  # the limit holds for a new id sent with PUT too
    first = (await client.get("/v1/me/addresses", headers=auth("customer2"))).json()[0]["id"]
    assert (
        await client.put(f"/v1/me/addresses/{first}", json=address, headers=auth("customer2"))
    ).status_code == 200


def test_checking_a_payment_every_two_seconds_is_never_refused(monkeypatch) -> None:
    """The app and the website poll /v1/payments/verify every 2 s while the payment page is open (~10 min)."""
    from gudmeal_api.security import rate_limit

    now = [1000.0]
    monkeypatch.setattr(rate_limit.time, "monotonic", lambda: now[0])
    capacity, refill = rate_limit.LIMITS["payment_verify"]
    limiter = RateLimiter()
    for _ in range(300):  # 10 minutes
        limiter.check("payment_verify:cust-1", capacity=capacity, refill_per_second=refill)
        now[0] += 2.0
    for _ in range(capacity):  # a burst still runs out
        limiter.check("payment_verify:cust-1", capacity=capacity, refill_per_second=refill)
    with pytest.raises(RateLimited):
        limiter.check("payment_verify:cust-1", capacity=capacity, refill_per_second=refill)


# --------------------------------------------------------------------------------- fixes from the 24 December audit
async def test_an_owner_whose_role_was_taken_away_loses_the_business_and_a_new_owner_gets_it(
    flow: Flow, client: httpx.AsyncClient, container
) -> None:
    shop = "r-jollof-junction"
    business = (
        await client.post("/v1/partner/business", json={"restaurant_id": shop}, headers=auth("owner"))
    ).json()
    bank = {"bank_code": "058", "account_number": "0123456789"}
    branch = {"address": "12 Admiralty Way", "area": "Lekki", "location": {"lat": 6.4478, "lng": 3.4723}}

    async def tries(who: str) -> list[int]:
        base = f"/v1/partner/business/{business['id']}"
        return [
            (await client.put(f"{base}/bank", json=bank, headers=auth(who))).status_code,
            (await client.post(f"{base}/branches", json=branch, headers=auth(who))).status_code,
        ]

    r = await client.put(
        f"/v1/admin/users/{PRINCIPALS['owner'].uid}/roles",
        json={"roles": ["customer"], "restaurant_roles": {}},
        headers=auth("admin"),
    )
    assert r.status_code == 200, r.text
    container.verifier._fallback.principals["ex_owner"] = Principal(
        uid=PRINCIPALS["owner"].uid, roles=frozenset({"customer"})
    )
    assert await tries("ex_owner") == [403, 403]
    mine = await client.get("/v1/partner/business", headers=auth("ex_owner"))
    assert mine.json()["businesses"] == []
    r = await client.post("/v1/partner/business", json={"restaurant_id": shop}, headers=auth("ex_owner"))
    assert r.status_code == 403  # not "already belongs to a business": this shop is not theirs any more
    heard = len([n for n in container.notifier.sent if n.recipient_uid == PRINCIPALS["owner"].uid])
    await flow.paid_order()
    assert len([n for n in container.notifier.sent if n.recipient_uid == PRINCIPALS["owner"].uid]) == heard

    # The team gives the shop to someone else: its order alerts and its business (the bank account) go with it.
    r = await client.put(
        "/v1/admin/users/new-owner/roles",
        json={"roles": ["customer", "restaurant_owner"], "restaurant_roles": {shop: "owner"}},
        headers=auth("admin"),
    )
    assert r.status_code == 200, r.text
    container.verifier._fallback.principals["new_owner"] = Principal(
        uid="new-owner", roles=frozenset({"customer", "restaurant_owner"}), restaurant_roles={shop: "owner"}
    )
    assert await tries("new_owner") == [200, 201]
    await flow.paid_order()
    assert any(n.recipient_uid == "new-owner" for n in container.notifier.sent)


async def test_a_second_owner_does_not_push_the_first_one_out(client: httpx.AsyncClient, container) -> None:
    shop = "r-jollof-junction"
    await client.post("/v1/partner/business", json={"restaurant_id": shop}, headers=auth("owner"))
    await client.put(
        "/v1/admin/users/partner-2/roles",
        json={"roles": ["customer", "restaurant_owner"], "restaurant_roles": {shop: "owner"}},
        headers=auth("admin"),
    )
    assert (await container.repos.restaurants.get(shop)).owner_uid == PRINCIPALS["owner"].uid
    mine = (await client.get("/v1/partner/business", headers=auth("owner"))).json()
    assert len(mine["businesses"]) == 1


async def test_a_shop_whose_new_owner_was_added_before_the_old_one_went(
    client: httpx.AsyncClient, container
) -> None:
    """Our team does it in this order or in the other one. The money of the shop must not go on to who left."""
    shop = "r-jollof-junction"
    r = await client.post("/v1/partner/business", json={"restaurant_id": shop}, headers=auth("owner"))
    business = r.json()["id"]

    async def owns(uid: str, yes: bool) -> None:
        body = {
            "roles": ["customer", *(["restaurant_owner"] if yes else [])],
            "restaurant_roles": {shop: "owner"} if yes else {},
        }
        r = await client.put(f"/v1/admin/users/{uid}/roles", json=body, headers=auth("admin"))
        assert r.status_code == 200, r.text

    await owns("new-owner", True)
    await owns(PRINCIPALS["owner"].uid, False)
    assert (await container.repos.restaurants.get(shop)).owner_uid == "new-owner"
    container.verifier._fallback.principals["new_owner"] = Principal(
        uid="new-owner", roles=frozenset({"customer", "restaurant_owner"}), restaurant_roles={shop: "owner"}
    )
    mine = (await client.get("/v1/partner/business", headers=auth("new_owner"))).json()["businesses"]
    assert [b["id"] for b in mine] == [business]
    bank = {"bank_code": "058", "account_number": "0123456789"}
    r = await client.put(f"/v1/partner/business/{business}/bank", json=bank, headers=auth("new_owner"))
    assert r.status_code == 200, r.text

    # Nobody is left: the shop has no owner on record until there is one again.
    await owns("new-owner", False)
    assert (await container.repos.restaurants.get(shop)).owner_uid is None


async def test_a_finished_job_shows_the_rider_where_it_was_not_who_lives_there(
    flow: Flow, client: httpx.AsyncClient, container
) -> None:
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    rider = (await container.orders.get(order["id"])).rider_id
    who = next(name for name, p in PRINCIPALS.items() if p.uid == rider)
    jobs = await client.get("/v1/rider/deliveries", params={"active": False}, headers=auth(who))
    job = next(j for j in jobs.json() if j["id"] == order["id"])
    address = job["delivery_address"]
    assert address["area"] == "Lekki Phase 1" and address["contact_phone"] is None
    assert "Durosinmi" not in str(job)  # the street
    assert address["location"] == {"lat": 6.44, "lng": 3.46}  # about a kilometre, not the door
    assert job["customer_name"] == "Ada"


async def test_a_finished_package_job_forgets_both_people(client: httpx.AsyncClient, container) -> None:
    from test_services_and_parcels import paid_parcel

    order = await paid_parcel(client)
    orders = container.repos.orders
    stored = await orders.get(order["id"])
    await orders.update(order["id"], {"rider_id": "demo-rider-1", "status": "completed"})
    view = order_view(await orders.get(order["id"]), PRINCIPALS["rider1"])
    for end in ("pickup", "dropoff"):
        person = getattr(stored.parcel, end)
        assert (
            person.name not in str(view) and person.phone not in str(view) and person.line1 not in str(view)
        )
        assert view["parcel"][end]["area"] == person.area
    await orders.update(order["id"], {"status": "picked_up"})  # still on the job: everything they need
    view = order_view(await orders.get(order["id"]), PRINCIPALS["rider1"])
    assert view["parcel"]["dropoff"]["phone"] == stored.parcel.dropoff.phone


async def test_switching_online_again_and_again_is_slowed_down(client: httpx.AsyncClient) -> None:
    async def switch(online: bool) -> int:
        r = await client.put("/v1/rider/availability", json={"online": online}, headers=auth("rider1"))
        return r.status_code

    seen = [await switch(n % 2 == 0) for n in range(25)]
    assert seen[:6] == [200] * 6 and 429 in seen


async def test_assigning_a_rider_by_hand_keeps_a_job_that_arrives_at_the_same_moment(
    flow: Flow, client: httpx.AsyncClient, container, monkeypatch
) -> None:
    order = await flow.paid_order()
    await client.post(
        f"/v1/partner/restaurants/r-jollof-junction/orders/{order['id']}/accept",
        json={"prep_minutes": 10},
        headers=auth("kitchen"),
    )
    real = container.dispatch._give

    async def meanwhile(rider_uid: str, order_ids, **kw):
        # After the rider was looked up, and before the order is theirs.
        await container.repos.riders.update("demo-rider-2", {"active_order_ids": ["another-job"]})
        return await real(rider_uid, order_ids, **kw)

    monkeypatch.setattr(container.dispatch, "_give", meanwhile)
    r = await client.post(
        f"/v1/admin/orders/{order['id']}/assign-rider",
        json={"rider_uid": "demo-rider-2", "reason": "Closest by"},
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    rider = await container.repos.riders.get("demo-rider-2")
    assert rider.active_order_ids == ["another-job", order["id"]]
