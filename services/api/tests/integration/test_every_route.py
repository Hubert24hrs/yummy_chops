"""Every route of the server, tried by everybody who must not get in. The list of routes comes from the server itself: a new one
that asks nobody who they are fails here, and so does a new page of the Command Centre until somebody has said whose it is."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from test_group_orders import three_friends
from test_order_changes import cooking, reported
from test_rider_records import as_upload, collected
from test_services_and_parcels import parcel_quote
from test_support_tickets import data_url
from test_waybills import quote as waybill_quote

from conftest import PRINCIPALS, auth, idem
from gudmeal_api.api.v1 import system
from gudmeal_api.main import create_app

SHOP = "r-jollof-junction"

#: What anybody may ask for without an account. The messages of payment, call and WhatsApp providers prove themselves by
#: their signature; what is wrongly signed gets the answer 404 or 401.
PUBLIC = {
    "GET /v1/cities",
    "GET /v1/config/public",
    "GET /v1/cuisines",
    "GET /v1/discover/dishes",
    "GET /v1/health",
    "GET /v1/media/{path}",
    "GET /v1/partner/menu-template.csv",
    "GET /v1/places/areas",
    "GET /v1/places/resolve",
    "GET /v1/ready",
    "GET /v1/restaurants",
    "GET /v1/restaurants/{restaurant_id}",
    "GET /v1/restaurants/{restaurant_id}/reviews",
    "GET /v1/search",
    "GET /v1/services",
    "GET /v1/services/{vertical}/categories",
    "GET /v1/track/{tracking_code}",
    "GET /v1/waybill/destinations",
    "GET /v1/waybill/origins",
    "GET /v1/webhooks/whatsapp",
    "POST /v1/webhooks/calls",
    "POST /v1/webhooks/whatsapp",
    "POST /v1/webhooks/{provider}",
}

#: Who of our team may use which part of the Command Centre. Administrators may use all of it; "" is for them alone.
TEAM = {
    "GET alerts": "support ops finance",
    "POST alerts/{alert_id}": "support ops",  # about an order; finance has those about money
    "POST incidents": "support ops",
    "GET emergencies": "support ops",
    "GET overview": "support ops finance",
    "GET analytics": "ops finance marketing",
    "GET growth": "ops finance marketing",
    "GET audit": "ops finance",
    "GET orders": "support ops finance",
    "GET orders/{order_id}": "support ops finance",
    "GET orders/{order_id}/photo": "support ops finance",
    "GET orders/{order_id}/refund-proposal": "support ops finance",
    "POST orders/{order_id}/transition": "ops",
    "POST orders/{order_id}/assign-rider": "ops",
    "POST orders/{order_id}/unassign-rider": "ops",
    "PUT orders/{order_id}/score-exclusion": "ops",
    "GET support/tickets": "support ops",
    "GET support/tickets/{ticket_id}": "support ops",
    "PATCH support/tickets/{ticket_id}": "support ops",
    "GET support/people": "support ops",
    "GET support/stats": "support ops",
    "POST customers/search": "support ops",
    "GET customers/{uid}": "support ops",
    "PUT customers/{uid}/blocked": "ops",
    "GET applications": "ops",
    "POST applications/{application_id}/decision": "ops",
    "GET restaurants": "ops",
    "GET restaurants/{restaurant_id}/record": "ops",
    "PUT restaurants/{restaurant_id}/status": "ops",
    "PUT restaurants/{restaurant_id}/commission": "",
    "GET businesses": "ops",
    "GET riders": "ops",
    "GET riders/live": "ops",
    "GET riders/{uid}/record": "ops",
    "PUT riders/{uid}/status": "ops",
    "GET rider-kyc": "ops",
    "GET rider-kyc/{uid}": "ops",
    "GET rider-kyc/{uid}/documents/{kind}": "ops",
    "POST rider-kyc/{uid}/decision": "ops",
    "GET refunds": "support ops finance",
    "POST refunds/{refund_id}/decision": "finance",
    "POST refunds/{refund_id}/retry": "finance",
    "POST refunds/{refund_id}/outcome": "finance",
    "POST refunds/{refund_id}/bank-details": "finance",
    "GET payments": "finance",
    "POST payments/{payment_id}/resolve": "finance",
    "POST payments/{payment_id}/refund": "support ops finance",
    "GET checks": "finance",
    "POST checks": "finance",
    "GET reports/money": "finance",
    "GET reports/transactions.csv": "finance",
    "GET ledger": "finance",
    "GET settlements": "finance",
    "POST settlements/generate": "finance",
    "POST settlements/{settlement_id}/paid": "finance",
    "POST settlements/{settlement_id}/returned": "finance",
    "GET payouts": "finance",
    "POST payouts/{payout_id}/decision": "finance",
    "POST payouts/{payout_id}/returned": "finance",
    "GET carriers/balances": "finance",
    "POST carriers/{carrier_id}/payouts": "finance",
    "GET hubs": "ops hub",
    "GET hubs/{hub_id}/board": "ops hub",
    "POST waybills/receive": "ops hub",
    "POST waybills/depart": "ops hub",
    "POST waybills/arrive": "ops hub",
    "POST waybills/collect": "ops hub",
    "GET maps/status": "ops finance marketing",
    "GET config/pricing": "ops finance marketing",
    "PUT config/pricing": "",
    "GET config/growth": "ops finance marketing",
    "PUT config/growth": "",
    "GET config/logistics": "ops finance marketing",
    "PUT config/logistics": "",
    "GET config/operations": "ops finance marketing",
    "PUT config/operations": "",
    "GET flags": "ops finance marketing",
    "PUT flags/{key}": "",
    "GET vouchers": "marketing",
    "GET vouchers/shops": "marketing",
    "PUT vouchers/{code}": "marketing",
    "GET team": "",
    "POST team/find": "",
    "PUT team/{uid}": "",
    "GET restaurants/{restaurant_id}/people": "",
    "PUT restaurants/{restaurant_id}/people/{uid}": "",
    "PUT users/{uid}/roles": "",
}

#: What somebody in a shop's kitchen may do. Prices, the menu itself, money and settings are the owner's and the managers'.
KITCHEN = {
    "GET menu",
    "GET orders",
    "GET complaints",
    "POST complaints/{ticket_id}/reply",
    "PUT accepting",
    "PATCH items/{item_id}/availability",
    "PUT items/{item_id}/stock",
    "PATCH option-groups/{group_id}/choices/{choice_id}",
    "POST orders/{order_id}/accept",
    "POST orders/{order_id}/reject",
    "POST orders/{order_id}/more-time",
    "POST orders/{order_id}/preparing",
    "POST orders/{order_id}/ready",
    "POST orders/{order_id}/handover",
    "POST orders/{order_id}/changes",
    "DELETE orders/{order_id}/changes/{change_id}",
}

BANK = {"bank_code": "058", "account_number": "0123456789"}
#: Input that the forms' own checks accept, where the smallest is not enough.
BODIES: dict[str, dict[str, Any]] = {
    "PUT /v1/admin/orders/{order_id}/score-exclusion": {"excluded": True, "reason": "It was our fault"},
    "POST /v1/admin/settlements/generate": {
        "period_start": "2026-12-01T00:00:00Z",
        "period_end": "2026-12-08T00:00:00Z",
    },
    "POST /v1/support/tickets": {"category": "other", "description": "I have a question"},
}
QUERIES = {
    "GET /v1/admin/reports/money": {"from": "2026-12-01", "to": "2026-12-02"},
    "GET /v1/admin/reports/transactions.csv": {"from": "2026-12-01", "to": "2026-12-02"},
}
BY_NAME = BANK | {
    "code": "1234",
    "day": "2026-12-01",
    "email": "somebody@example.com",
    "tracking_code": "YCW23456789",
    "phone": "+2348012345678",
    "origin_city": "lagos",
    "destination_city": "enugu",
}


def smallest(schema: dict[str, Any], defs: dict[str, Any]) -> Any:
    """The shortest input that a form accepts: then only the question who is asking is left."""
    if ref := schema.get("$ref"):
        return smallest(defs[ref.rsplit("/", 1)[-1]], defs)
    if schema.get("enum"):
        return schema["enum"][0]
    if several := schema.get("anyOf") or schema.get("oneOf"):
        return smallest(next(s for s in several if s.get("type") != "null"), defs)
    match schema.get("type"):
        case "object":
            fields = schema.get("properties", {})
            return {
                name: BY_NAME[name]
                if "pattern" in fields[name] or "format" in fields[name]
                else smallest(fields[name], defs)
                for name in schema.get("required", [])
            }
        case "array":
            return [smallest(schema["items"], defs) for _ in range(schema.get("minItems", 0))]
        case "integer" | "number":
            return (
                schema["exclusiveMinimum"] + 1 if "exclusiveMinimum" in schema else schema.get("minimum", 0)
            )
        case "boolean":
            return True
        case _:
            return "x" * max(1, schema.get("minLength", 1))


class Server:
    """All its routes, and somebody who tries them with ids of things that exist."""

    def __init__(self, client: httpx.AsyncClient, app: Any) -> None:
        spec = app.openapi()
        self.client = client
        self.defs = spec["components"]["schemas"]
        self.routes = {
            f"{m.upper()} {path}": what for path, ways in spec["paths"].items() for m, what in ways.items()
        }
        self.ids: dict[str, str] = {}

    def under(self, start: str) -> list[str]:
        return sorted(r for r in self.routes if r.partition(" ")[2].startswith(start))

    async def ask(self, route: str, who: str | None, **ids: str) -> httpx.Response:
        method, url = route.split(" ")
        for name in [part[1:-1] for part in url.split("/") if part.startswith("{")]:
            url = url.replace(
                "{" + name + "}", (self.ids | ids).get(name, "0" if name == "number" else "none")
            )
        form = (self.routes[route].get("requestBody") or {}).get("content", {}).get("application/json")
        body = {} if form is None else {"json": BODIES.get(route) or smallest(form["schema"], self.defs)}
        headers = idem() | (auth(who) if who else {})
        return await self.client.request(method, url, headers=headers, params=QUERIES.get(route), **body)


@pytest.fixture
def server(client, container) -> Server:
    return Server(client, create_app(container.settings, container=container))


@pytest.fixture
async def busy(server, flow, client, container) -> Server:
    """A customer, a shop and a rider in the middle of things: every id in a path is one of theirs."""
    order_id = await cooking(flow)
    question = await reported(client, order_id)
    rider = await flow.take(order_id)
    who = auth("customer")
    asked = {"category": "other", "description": "Where is my order?", "order_id": order_id}
    ticket = (await client.post("/v1/support/tickets", json=asked, headers=who)).json()
    left = await flow.paid_order()
    await client.post(f"/v1/orders/{left['id']}/cancel", json={}, headers=who)
    [refund] = (await client.get(f"/v1/orders/{left['id']}/refunds", headers=who)).json()
    [payment] = (await client.get(f"/v1/orders/{order_id}/payments", headers=who)).json()
    alert = {"title": "Rain in Lekki", "description": "Riders are slow today", "order_id": order_id}
    alert = (await client.post("/v1/admin/incidents", json=alert, headers=auth("support"))).json()
    menu = (await client.get(f"/v1/partner/restaurants/{SHOP}/menu", headers=auth("owner"))).json()
    options = next(g for g in menu["option_groups"] if g["choices"])
    business = await client.post("/v1/partner/business", json={"restaurant_id": SHOP}, headers=auth("owner"))
    server.rider = rider
    server.called_off = left["id"]
    server.friends = (await three_friends(client))["id"]
    server.ids = {
        "order_id": order_id,
        "change_id": question["id"],
        "ticket_id": ticket["id"],
        "refund_id": refund["id"],
        "payment_id": payment["id"],
        "alert_id": alert["id"],
        "quote_id": (await flow.quote())["id"],
        "restaurant_id": SHOP,
        "item_id": "jj-dodo",
        "group_id": options["id"],
        "choice_id": options["choices"][0]["id"],
        "business_id": business.json()["id"],
        "uid": PRINCIPALS["customer"].uid,
    }
    return server


async def test_nobody_gets_in_without_signing_in(server):
    open_to_all = {route for route in server.routes if (await server.ask(route, None)).status_code != 401}
    assert open_to_all == PUBLIC


async def test_the_servers_own_timers_need_the_servers_own_secret(client):
    timers = [(m, r.path) for r in system.internal.routes for m in r.methods]
    assert len(timers) >= 8
    for method, path in timers:
        for headers in ({}, {"X-Internal-Token": "guess"}, auth("admin"), auth("customer")):
            r = await client.request(method, path.replace("{name}", "sweep"), json={}, headers=headers)
            assert r.status_code in (401, 403), (method, path, headers, r.text)


async def test_the_command_centre_is_for_the_people_who_need_it(busy):
    pages = {r.replace("/v1/admin/", ""): r for r in busy.under("/v1/admin/")}
    assert set(pages) == set(TEAM), "say in TEAM whose the new pages are"
    for page, route in pages.items():
        for who in ("customer", "owner", "kitchen", busy.rider):
            r = await busy.ask(route, who)
            assert r.status_code == 403, (page, who, r.text)
        for who in ("support", "ops", "finance", "marketing", "hub"):
            if who not in TEAM[page].split():
                r = await busy.ask(route, who)
                assert r.status_code == 403, (page, who, r.text)
    for page, route in pages.items():
        for who in (*TEAM[page].split(), "admin"):
            r = await busy.ask(route, who)
            assert r.status_code not in (401, 403), (page, who, r.text)


async def test_a_shops_pages_are_for_its_own_people(busy):
    start = "/v1/partner/restaurants/{restaurant_id}/"
    pages = {r.replace(start, ""): r for r in busy.under(start)}
    assert set(pages) >= KITCHEN
    for page, route in pages.items():
        for who in (None, "customer", "other_owner", "rider1", "support", "marketing", "hub"):
            r = await busy.ask(route, who)
            assert r.status_code == 401 if who is None else r.status_code in (403, 404), (page, who, r.text)
        if page not in KITCHEN:
            r = await busy.ask(route, "kitchen")
            assert r.status_code == 403, (page, r.text)
    for route in busy.under("/v1/partner/business/{business_id}/"):
        for who in ("customer", "other_owner", "kitchen", "rider1", "support"):
            r = await busy.ask(route, who)
            assert r.status_code in (403, 404), (route, who, r.text)


async def test_a_delivery_belongs_to_one_rider(busy, container):
    before = await container.repos.orders.get(busy.ids["order_id"])
    another = next(r for r in ("rider1", "rider2", "rider3") if r != busy.rider)
    for route in busy.under("/v1/rider/"):
        for who in ("customer", "owner", "kitchen", "support", "ops", "admin"):
            r = await busy.ask(route, who)
            assert r.status_code == 403, (route, who, r.text)
        if "{order_id}" in route:
            r = await busy.ask(route, another)
            assert r.status_code in (403, 404, 409), (route, r.text)
    assert await container.repos.orders.get(busy.ids["order_id"]) == before, "nobody else changed anything"


async def test_what_belongs_to_one_customer_is_nobody_elses(busy, flow, client, container):
    """Everything under the customers' own routes that names an order, a refund, a ticket, a payment, a quote or a group."""
    photographed, rider = await collected(flow)
    url = f"/v1/rider/deliveries/{photographed['id']}/photo"
    assert (await client.post(url, json=as_upload(), headers=auth(rider))).status_code == 201
    url = f"/v1/support/tickets/{busy.ids['ticket_id']}/photos"
    assert (await client.post(url, json=data_url(), headers=auth("customer"))).status_code == 201
    # What the order in the middle of things does not have.
    special = {
        "/orders/{order_id}/photo": {"order_id": photographed["id"]},
        "/refunds/{refund_id}": {"order_id": busy.called_off},
        "/parcels/quotes/{quote_id}": {"quote_id": (await parcel_quote(client))["id"]},
        "/waybills/quotes/{quote_id}": {"quote_id": (await waybill_quote(client))["id"]},
        "/group-orders/": {"group_id": busy.friends},
    }

    def ids(route: str) -> dict[str, str]:
        return next((ids for part, ids in special.items() if part in route), {})

    before = await container.repos.orders.get(busy.ids["order_id"])
    names = ("{order_id}", "{ticket_id}", "{refund_id}", "{quote_id}", "{group_id}", "{change_id}")
    theirs = [
        r
        for r in busy.under("/v1/")
        if any(n in r for n in names)
        and not r.partition(" ")[2].startswith(("/v1/admin", "/v1/partner", "/v1/rider"))
    ]
    assert len(theirs) >= 35
    strangers = (
        "customer2",
        "other_owner",
        next(r for r in ("rider1", "rider2", "rider3") if r != busy.rider),
    )
    for route in theirs:
        for who in ("other_owner", strangers[2]) if "group-orders" in route else strangers:
            r = await busy.ask(route, who, **ids(route))
            assert r.status_code in (403, 404), (route, who, r.text)
    assert await container.repos.orders.get(busy.ids["order_id"]) == before, "nobody else changed anything"
    # The one whose things they are is let in: otherwise the refusals above would prove nothing.
    for route in theirs:
        r = await busy.ask(route, "customer", **ids(route))
        assert r.status_code not in (401, 403, 404), (route, r.text)


async def test_ones_own_shop_is_no_way_into_another(busy, container):
    """An owner names their own shop, and in it the order, the dish or the complaint of somebody else's."""
    [mine] = PRINCIPALS["other_owner"].restaurant_roles
    before = await container.repos.orders.get(busy.ids["order_id"])
    dish = await container.repos.items.get("jj-dodo")
    start = "/v1/partner/restaurants/{restaurant_id}/"
    inside = [r for r in busy.under(start) if "{" in r.partition(start)[2]]
    assert len(inside) >= 14
    for route in inside:
        r = await busy.ask(route, "other_owner", restaurant_id=mine)
        assert r.status_code == 404, (route, r.text)
    assert await container.repos.orders.get(busy.ids["order_id"]) == before
    assert await container.repos.items.get("jj-dodo") == dish


async def test_somebody_elses_things_named_in_a_form(busy, flow, client):
    reference = (await flow.order())["id"]
    r = await client.post(f"/v1/orders/{reference}/checkout", json={}, headers=auth("customer") | idem())
    named = {
        "/v1/orders": {"quote_id": busy.ids["quote_id"]},
        "/v1/checkouts": {"order_ids": [reference]},
        "/v1/payments/verify": {"reference": r.json()["reference"]},
        "/v1/support/tickets": {"category": "other", "description": "It is mine", "order_id": reference},
    }
    for path, body in named.items():
        for who in ("customer2", "other_owner"):
            r = await client.post(path, json=body, headers=auth(who) | idem())
            assert r.status_code in (403, 404), (path, who, r.text)


async def test_the_forms_are_really_asked(server):
    """A route that refuses the input would refuse everybody: then the tests above say nothing about who may use it."""
    unclear = []
    for route in server.under("/v1/admin/"):
        r = await server.ask(route, "customer")
        if r.status_code == 422:
            unclear.append((route, r.json()["error"]["message"]))
    assert unclear == []
