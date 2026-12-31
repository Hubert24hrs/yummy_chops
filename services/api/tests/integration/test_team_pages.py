"""What the Command Centre's pages say about an order, its money and its requests, so that nobody has to look it up on
another page or guess: codes and names instead of ids, what else goes back, and what is different from before."""

from __future__ import annotations

from datetime import UTC, datetime

from test_refund_journeys import ask, decide, proposal
from test_services_and_parcels import paid_parcel
from test_support_tickets import answer, seen
from test_support_tickets import ask as request

from conftest import PRINCIPALS, auth, join_plus
from gudmeal_api.domain.refunds import IN_WORDS

DRINKS = [{"item_id": "r-jollof-junction-drink-0", "quantity": 3}]


async def read(client, path: str, who: str = "finance", **params):
    r = await client.get(f"/v1/admin/{path}", params=params, headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------------------------------- an order
async def test_an_order_is_found_by_what_somebody_reads_out(flow, client):
    first, second = await flow.paid_order(), await flow.paid_order("customer2")

    async def orders(**params) -> list[str]:
        return [o["id"] for o in await read(client, "orders", "support", **params)]

    for said in (first["short_code"], f" #{first['short_code'].lower()} ", first["id"]):
        assert await orders(code=said) == [first["id"]], said
    assert await orders(code=first["short_code"], status="completed") == [first["id"]], "whatever its status"
    for nothing in ("ZZZZZZ", "a/b", "nobody at all"):
        assert await orders(code=nothing) == [], nothing
    # Without one it is the newest first, page by page.
    assert await orders(code=" ") == [second["id"], first["id"]]
    assert await orders(limit=1) == [second["id"]]
    assert await orders(limit=1, before=second["created_at"]) == [first["id"]]
    assert await orders(before=first["created_at"]) == []


async def test_who_did_what_and_why(flow, client, container):
    container.identity.users |= {
        "ops-1": {"uid": "ops-1", "name": "Ngozi"},
        "staff-1": {"uid": "staff-1", "name": "Femi"},
    }
    order = await flow.paid_order()
    await flow.accept(order["id"])
    first = PRINCIPALS[await flow.take(order["id"])].uid
    second = next(uid for uid in ("demo-rider-1", "demo-rider-2") if uid != first)
    r = await client.post(
        f"/v1/admin/orders/{order['id']}/assign-rider",
        json={"rider_uid": second, "reason": "Closer to the shop", "override": True},
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        f"/v1/admin/orders/{order['id']}/transition",
        json={"to": "ready_for_pickup", "reason": "The shop's tablet is broken"},
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    page = await read(client, f"orders/{order['id']}", "ops")
    names = {(e["actor_type"], e["by_name"]) for e in page["events"]}
    assert {("restaurant", "Femi"), ("staff", "Ngozi"), ("system", None)} <= names
    why = [e["reason"] for e in page["events"] if e["actor_type"] == "staff"]
    assert why == [
        "Our team chose another rider: Closer to the shop",
        "Closer to the shop",
        "The shop's tablet is broken",
    ]
    jobs = {job["rider_id"]: job for job in page["offers"]}
    assert jobs[first]["reason"] == "Our team chose another rider: Closer to the shop"
    # The customer reads what happened, and not our reasons or names.
    history = await client.get(f"/v1/orders/{order['id']}/events", headers=auth("customer"))
    assert "tablet" not in history.text and "Ngozi" not in history.text and "Closer" not in history.text


async def test_what_people_wrote_about_an_order_stands_on_its_page(flow, client):
    order, other = await flow.paid_order(), await flow.paid_order()
    assert (await read(client, f"orders/{order['id']}", "ops"))["requests"] == []
    first = await request(client, order_id=order["id"])
    second = await request(client, category="late_delivery", description="Where is it?", order_id=order["id"])
    await request(client, order_id=other["id"])
    await answer(client, first, status="resolved", resolution="On its way to you")
    rows = (await read(client, f"orders/{order['id']}", "support"))["requests"]
    assert [(r["id"], r["reference"], r["category_label"], r["status"]) for r in rows] == [
        (second["id"], second["reference"], "It came late", "open"),
        (first["id"], first["reference"], "Something is missing", "resolved"),
    ]
    assert "requests" not in await read(client, f"orders/{order['id']}"), "finance does not answer them"


# ------------------------------------------------------------------------------------------- its money
async def test_every_payment_and_refund_names_its_order(flow, client):
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    r = await ask(client, order["id"], reason_code="missing_item", lines=[{"line": 1, "quantity": 1}])
    assert r.status_code == 200, r.text
    [missing] = await read(client, "refunds")
    assert (missing["order_code"], missing["others"]) == (order["short_code"], [])
    assert missing["things"] == [{"name": order["lines"][1]["name"], "quantity": 1}]
    assert (await decide(client, missing["id"])).status_code == 200
    assert (await ask(client, order["id"], reason_code="late_delivery")).status_code == 200
    late, missing = await read(client, "refunds")
    # Whoever agrees to the second one sees that there was a first.
    [other] = late["others"]
    assert other == {key: missing[key] for key in other} and other["status"] == "succeeded"
    assert set(other) == {"id", "amount_kobo", "status", "reason_label", "created_at", "things"}
    assert late["things"] == [] and [o["id"] for o in missing["others"]] == [late["id"]]
    assert (await decide(client, late["id"], False, note="It came in time")).status_code == 200
    late, missing = await read(client, "refunds")
    assert missing["others"] == [], "one that was refused gives nothing back"

    ref = await join_plus(client)
    paid = {p["reference"]: p["orders"] for p in await read(client, "payments")}
    assert paid == {order["payment_reference"]: [{"id": order["id"], "code": order["short_code"]}], ref: []}


async def test_what_of_a_request_still_has_to_go_back(flow, client):
    """Whatever went back for the order in another way, before they wrote or since."""
    order = await flow.paid_order(lines=DRINKS)
    await flow.deliver(order["id"])
    one = [{"line": 0, "quantity": 1}]

    async def on_the_orders_page() -> None:
        assert (await ask(client, order["id"], reason_code="missing_item", lines=one)).status_code == 200
        row = next(r for r in await read(client, "refunds") if r["status"] == "requested")
        assert (await decide(client, row["id"])).status_code == 200

    await on_the_orders_page()
    ticket = await request(client, order_id=order["id"], lines=[{"line": 0, "quantity": 3}])
    page = await seen(client, ticket, "support")
    assert page["still_missing"] == [{"line": 0, "quantity": 2}], "one of the three went back before"
    assert [r["things"] for r in page["order_refunds"]] == [
        [{"name": order["lines"][0]["name"], "quantity": 1}]
    ]
    await on_the_orders_page()
    assert (await seen(client, ticket, "support"))["still_missing"] == one
    team = await answer(
        client,
        ticket,
        status="resolved",
        resolution="We asked for your money back",
        reason_code="missing_item",
        lines=one,
    )
    assert team["still_missing"] == [] and len(team["order_refunds"]) == 3
    assert not {"still_missing", "order_refunds"} & set(await seen(client, ticket))


# ------------------------------------------------------------------------------------------- settings
async def test_the_audit_log_says_what_is_different(client):
    prices = await read(client, "config/pricing", "admin")
    late = prices["refunds"]["rules"]["late_delivery"]
    was = prices["small_order_fee_kobo"], late["food"], prices["zones"][0]["radius_km"]
    prices["small_order_fee_kobo"] = 45_000
    late["food"] = 25
    prices["zones"][0]["radius_km"] = 9.5
    r = await client.put("/v1/admin/config/pricing", json=prices, headers=auth("admin"))
    assert r.status_code == 200, r.text
    [row] = await read(client, "audit", "admin", resource_type="config")
    assert row["details"]["changes"] == [
        {"field": "small_order_fee_kobo", "before": was[0], "after": 45_000},
        {"field": "refunds.rules.late_delivery.food", "before": was[1], "after": 25},
        {"field": f"zones.{prices['zones'][0]['id']}.radius_km", "before": was[2], "after": 9.5},
    ]
    code = {"kind": "percent", "value": 1_000, "description": "Rainy days"}
    for value in (1_000, 1_500):
        r = await client.put("/v1/admin/vouchers/RAIN", json=code | {"value": value}, headers=auth("admin"))
        assert r.status_code == 200, r.text
    second, first = await read(client, "audit", "admin", resource_type="voucher")
    assert "changes" not in first["details"] and first["details"]["value"] == 1_000
    assert second["details"]["changes"] == [{"field": "value", "before": 1_000, "after": 1_500}]


async def test_the_reasons_for_calling_an_order_off_fit_it(flow, client):
    order = await flow.paid_order()
    plan = (await proposal(client, order["id"])).json()
    assert "Cancelled before the shop accepted" in [r["label"] for r in plan["reasons"]]


async def test_why_our_team_calls_a_package_off(client, container):
    """They read "Cancelled after it was prepared", and that no shop accepted it."""
    order = await paid_parcel(client)
    plan = (await proposal(client, order["id"])).json()
    assert plan["reason_code"] == "customer_cancelled"
    assert {r["code"]: r["label"] for r in plan["reasons"]} == {
        "customer_cancelled": "Cancelled before it was collected",
        "no_rider": IN_WORDS["no_rider"],
        "cancelled_after_preparation": "Cancelled when the rider had come for it",
        "not_delivered": IN_WORDS["not_delivered"],
    }
    assert (await ask(client, order["id"], reason_code="shop_cannot_fulfil")).status_code == 422
    # A rider who came for it is paid for coming.
    await container.repos.orders.update(order["id"], {"arrived_at_shop_at": datetime.now(UTC)})
    assert (await proposal(client, order["id"])).json()["reason_code"] == "cancelled_after_preparation"
    assert (await ask(client, order["id"])).status_code == 200
    [refund] = (await client.get("/v1/admin/refunds", headers=auth("finance"))).json()
    assert refund["reason_label"] == "Cancelled when the rider had come for it"
    assert refund["order_code"] == order["short_code"]
