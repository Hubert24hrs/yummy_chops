"""What the team can do with an order, always with a reason and on record (ADR-0040)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from conftest import PRINCIPALS, auth, who_is
from gudmeal_api.domain.models import Application
from gudmeal_api.ledger.tables import AuditEvent


async def rider_actions(client, order_id: str, who: str = "ops") -> tuple[bool, bool]:
    r = await client.get(f"/v1/admin/orders/{order_id}", headers=auth(who))
    can = r.json()["rider_actions"]
    return can["choose"], can["take_off"]


async def moves(client, order_id: str, who: str = "ops") -> dict[str, dict]:
    r = await client.get(f"/v1/admin/orders/{order_id}", headers=auth(who))
    assert r.status_code == 200, r.text
    return {m["to"]: m for m in r.json()["moves"]}


async def move(client, order_id: str, to: str, who: str = "ops", **extra):
    return await client.post(
        f"/v1/admin/orders/{order_id}/transition",
        json={"to": to, "reason": "Customer called us", **extra},
        headers=auth(who),
    )


async def on_record(container, order_id: str) -> dict[str, AuditEvent]:
    async with container.db.session() as s:
        rows = (await s.scalars(select(AuditEvent).where(AuditEvent.resource_id == order_id))).all()
    return {row.action: row for row in rows}


async def test_a_delayed_order_is_helped_along(flow, client, container):
    """The shop's tablet is broken: the team accepts for it, marks it ready, takes an unreachable rider off and chooses
    another one. Every step is on record with who did it and why."""
    order = await flow.paid_order()
    assert set(await moves(client, order["id"])) == {"restaurant_accepted", "refund_pending"}
    r = await move(client, order["id"], "restaurant_accepted")
    assert r.status_code == 200 and r.json()["status"] == "restaurant_accepted", r.text
    assert await rider_actions(client, order["id"]) == (True, False)
    first = await flow.take(order["id"])
    assert await rider_actions(client, order["id"]) == (True, True)
    assert await rider_actions(client, order["id"], "finance") == (False, False)
    r = await client.post(
        f"/v1/admin/orders/{order['id']}/unassign-rider",
        json={"reason": "Does not answer the phone"},
        headers=auth("ops"),
    )
    assert r.status_code == 200 and r.json()["rider_id"] is None, r.text
    assert flow.told(first)[-1] == "Delivery given to another rider"
    second = await flow.take(order["id"])
    assert second != first
    assert "ready_for_pickup" in await moves(client, order["id"])
    r = await move(client, order["id"], "ready_for_pickup")
    assert r.status_code == 200 and r.json()["ready_at"], r.text
    rows = await on_record(container, order["id"])
    assert rows["order.accepted_for_shop"].actor_id == "ops-1"
    assert rows["order.rider_removed"].details["reason"] == "Does not answer the phone"
    assert rows["order.moved"].details["to"] == "ready_for_pickup"
    assert rows["order.rider_assigned"].details["rider_id"]


async def test_nothing_is_delivered_without_a_confirmation(flow, client, container):
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    await flow.ready(order["id"])
    await flow.collect(order["id"], rider)
    assert (await moves(client, order["id"]))["delivered"]["needs_confirmation"] is True
    r = await move(client, order["id"], "delivered")
    assert r.status_code == 422 and "how you know" in r.json()["error"]["message"]
    r = await move(client, order["id"], "delivered", confirmation={"kind": "called_customer"})
    assert r.status_code == 422  # and what did they say?
    r = await move(client, order["id"], "delivered", confirmation={"kind": "code", "code": "0000"})
    code = (await flow.codes(order["id"]))["delivery_code"]
    assert r.status_code == 422 or code == "0000"
    r = await move(
        client,
        order["id"],
        "delivered",
        confirmation={"kind": "called_customer", "note": "Ada says she has it, the rider's phone died"},
    )
    assert r.status_code == 200, r.text
    assert (await flow.get(order["id"]))["status"] == "completed"
    details = (await on_record(container, order["id"]))["order.moved"].details
    assert details["confirmation"]["kind"] == "called_customer"


async def test_only_moves_that_make_sense(flow, client):
    order = await flow.paid_order()
    for wrong in ("delivered", "completed", "rider_assigned", "preparing", "paid"):
        r = await move(client, order["id"], wrong)
        assert r.status_code == 409, f"{wrong}: {r.text}"
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    await flow.ready(order["id"])
    await flow.collect(order["id"], rider)
    r = await move(client, order["id"], "refund_pending")
    assert r.status_code == 409  # the rider has it: stop it first and look into it


async def test_who_may_move_orders(flow, client):
    order = await flow.paid_order()
    for who in ("support", "finance", "customer", "owner", "rider1"):
        r = await move(client, order["id"], "restaurant_accepted", who)
        assert r.status_code == 403, who
        r = await client.post(
            f"/v1/admin/orders/{order['id']}/unassign-rider", json={"reason": "I want to"}, headers=auth(who)
        )
        assert r.status_code == 403, who
    assert await moves(client, order["id"], "support") == {}  # no buttons that do not work


async def test_everybody_hears_that_the_team_called_it_off(flow, client, container):
    """Whether from the order's page or from a support ticket: the customer, the kitchen and the rider."""
    for way in ("order page", "ticket"):
        order = await flow.paid_order()
        await flow.accept(order["id"])
        rider = await flow.take(order["id"])
        before = len(container.notifier.sent)
        if way == "order page":
            r = await move(client, order["id"], "refund_pending")
        else:
            r = await client.post(
                "/v1/support/tickets",
                json={
                    "order_id": order["id"],
                    "category": "late_delivery",
                    "description": "Too long, please stop",
                },
                headers=auth("customer"),
            )
            r = await client.patch(
                f"/v1/admin/support/tickets/{r.json()['id']}",
                json={"status": "resolved", "resolution": "Stopped it", "reason_code": "shop_cannot_fulfil"},
                headers=auth("ops"),
            )
        assert r.status_code == 200, r.text
        heard: dict[str, list[str]] = {}
        for n in list(container.notifier.sent)[before:]:
            heard.setdefault(n.recipient_uid, []).append(f"{n.title}: {n.body}")
        customer = [text for text in heard["cust-1"] if text.startswith("Order cancelled")]
        assert len(customer) == 1 and "We are checking your refund" in customer[0], heard["cust-1"]
        assert any("cancelled" in text for text in heard[PRINCIPALS["owner"].uid]), heard
        assert (await flow.get(order["id"]))["cancellation"]["text"]
        r = await client.post(f"/v1/rider/deliveries/{order['id']}/pickup", json={}, headers=auth(rider))
        assert r.status_code == 409 and "called off" in r.json()["error"]["message"], r.text


async def test_a_rider_who_does_not_fit_needs_a_second_yes(flow, client, container):
    order = await flow.paid_order()
    await flow.accept(order["id"])
    offer = await flow.offer(order["id"])
    other = next(u for u in ("demo-rider-1", "demo-rider-2", "demo-rider-3") if u != offer.rider_id)
    await container.repos.riders.update(other, {"is_online": False})
    url = f"/v1/admin/orders/{order['id']}/assign-rider"
    r = await client.post(url, json={"rider_uid": other}, headers=auth("ops"))
    assert r.status_code == 409 and r.json()["error"]["code"] == "rider_not_suitable"
    assert any("offline" in p.lower() for p in r.json()["error"]["details"]["problems"])
    assert (await container.repos.assignments.get(offer.id)).status == "offered"  # nothing has changed
    r = await client.post(url, json={"rider_uid": other, "override": True}, headers=auth("ops"))
    assert r.status_code == 200 and r.json()["rider_id"] == other, r.text
    assert (await container.repos.assignments.get(offer.id)).status == "cancelled"
    assert flow.told(who_is(other))[-1] == "Delivery assigned"
    # Suspended riders and the customer themself: never, whatever is ticked.
    await container.repos.riders.update("demo-rider-3", {"status": "suspended"})
    r = await client.post(url, json={"rider_uid": "demo-rider-3", "override": True}, headers=auth("ops"))
    assert r.status_code == 422


async def test_changing_the_rider_in_one_step(flow, client, container):
    order = await flow.paid_order()
    await flow.accept(order["id"])
    first = await flow.take(order["id"])
    other = next(u for u in ("demo-rider-1", "demo-rider-2", "demo-rider-3") if u != PRINCIPALS[first].uid)
    r = await client.post(
        f"/v1/admin/orders/{order['id']}/assign-rider",
        json={"rider_uid": other, "reason": "Closer to the shop", "override": True},
        headers=auth("ops"),
    )
    assert r.status_code == 200 and r.json()["rider_id"] == other, r.text
    assert (await container.repos.riders.get(PRINCIPALS[first].uid)).active_order_ids == []
    assert (await container.repos.riders.get(other)).active_order_ids == [order["id"]]
    assert flow.told(first)[-1] == "Delivery given to another rider"
    assert flow.told("customer")[-1] == "New rider"
    assert "Finding another rider" not in flow.told("customer")  # there was one at once
    jobs = await container.repos.assignments.find(where=[("order_id", "==", order["id"])])
    assert sorted(a.status.value for a in jobs) == ["accepted", "cancelled"]
    # Collected: now the rider can no longer be changed.
    await flow.ready(order["id"])
    await flow.collect(order["id"], who_is(other))
    r = await client.post(
        f"/v1/admin/orders/{order['id']}/assign-rider",
        json={"rider_uid": PRINCIPALS[first].uid, "override": True},
        headers=auth("ops"),
    )
    assert r.status_code == 409


async def test_a_suspended_rider_loses_the_jobs_they_have_not_collected(flow, client, container):
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    uid = PRINCIPALS[rider].uid
    r = await client.put(
        f"/v1/admin/riders/{uid}/status",
        json={"status": "suspended", "reason": "Complaints"},
        headers=auth("ops"),
    )
    assert r.status_code == 204, r.text
    doc = await flow.doc(order["id"])
    assert doc.rider_id is None
    assert (await container.repos.riders.get(uid)).active_order_ids == []
    offer = await flow.offer(order["id"])
    assert offer is not None and offer.rider_id != uid
    assert "rider_suspended" not in await flow.alerts()  # nothing of ours is in their hands
    assert flow.told(rider)[-1] == "Your rider account is suspended"


async def test_a_suspended_shop_hears_of_it_and_when_it_is_over(flow, client, container):
    async def set_to(status: str) -> str:
        r = await client.put(
            "/v1/admin/restaurants/r-jollof-junction/status",
            json={"status": status, "reason": "Called them on the phone"},
            headers=auth("ops"),
        )
        assert r.status_code == 204, r.text
        return flow.told("owner")[-1]

    assert await set_to("suspended") == "Jollof Junction is suspended"
    [note] = [n for n in container.notifier.sent if n.title == "Jollof Junction is suspended"]
    assert "Called them" not in note.body and note.data["restaurant_id"] == "r-jollof-junction"
    assert await set_to("suspended") == "Jollof Junction is suspended"
    assert flow.told("owner").count("Jollof Junction is suspended") == 1  # nothing changed
    assert await set_to("active") == "Jollof Junction can take orders again"


async def test_where_a_suspended_rider_was_is_not_kept(flow, client, container):
    async def suspend(name: str):
        uid = PRINCIPALS[name].uid
        body = {"status": "suspended", "reason": "Complaints"}
        r = await client.put(f"/v1/admin/riders/{uid}/status", json=body, headers=auth("ops"))
        assert r.status_code == 204, r.text
        return await container.repos.riders.get(uid)

    nowhere = (None, None, None)
    order = await flow.paid_order()
    await flow.accept(order["id"])
    busy = await flow.take(order["id"])
    idle = "rider2" if busy == "rider1" else "rider1"
    assert (await container.repos.riders.get(PRINCIPALS[idle].uid)).last_location is not None
    was = await suspend(idle)
    assert (was.last_location, was.last_location_at, was.geohash) == nowhere
    # One with food in the bag is still seen until it has arrived.
    await flow.ready(order["id"])
    await flow.collect(order["id"], busy)
    assert (await suspend(busy)).last_location is not None


async def test_a_rider_who_works_does_not_sign_up_again(flow, client, container):
    form = {"full_name": "Tunde Bakare", "phone": "+2348033333333", "vehicle": "motorcycle"}
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    r = await client.post("/v1/applications/rider", json=form, headers=auth(rider))
    assert r.status_code == 409 and "You are a rider already" in r.json()["error"]["message"]
    # An application from before they worked is still open. Turning it down does not stop them.
    uid = PRINCIPALS[rider].uid
    old = Application(id="old", type="rider", applicant_uid=uid, data=form, submitted_at=datetime.now(UTC))
    await container.repos.applications.create(old)
    r = await client.post(
        "/v1/admin/applications/old/decision",
        json={"approve": False, "reason": "You are a rider already"},
        headers=auth("ops"),
    )
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    profile = await container.repos.riders.get(uid)
    assert (profile.status, profile.is_online, profile.active_order_ids) == ("active", True, [order["id"]])


async def test_a_suspended_rider_with_an_order_in_their_hands(flow, client):
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    await flow.ready(order["id"])
    await flow.collect(order["id"], rider)
    r = await client.put(
        f"/v1/admin/riders/{PRINCIPALS[rider].uid}/status",
        json={"status": "suspended", "reason": "Complaints"},
        headers=auth("ops"),
    )
    assert r.status_code == 204, r.text
    alert = (await flow.alerts())["rider_suspended"]
    assert alert["order_id"] == order["id"] and alert["priority"] == "high"


async def test_the_order_page_shows_what_the_customer_was_told(flow, client):
    order = await flow.paid_order()
    await flow.accept(order["id"])
    detail = (await client.get(f"/v1/admin/orders/{order['id']}", headers=auth("ops"))).json()
    titles = [n["title"] for n in detail["notices"]]
    assert "Order accepted" in titles and detail["offers"][0]["status"] == "offered"
    assert detail["order"]["ready_by"]


async def test_the_averages_of_today(flow, client, container):
    now = datetime.now(UTC)
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    await container.repos.orders.update(
        order["id"],
        {
            "submitted_at": now - timedelta(minutes=40),
            "accepted_at": now - timedelta(minutes=36),
            "ready_at": now - timedelta(minutes=16),
            "search_since": now - timedelta(minutes=30),
            "rider_assigned_at": now - timedelta(minutes=28),
            "delivered_at": now,
        },
    )
    overview = (await client.get("/v1/admin/overview", headers=auth("ops"))).json()
    assert overview["averages_today"] == {
        "accept_minutes": 4.0,
        "prep_minutes": 20.0,
        "find_rider_minutes": 2.0,
        "delivery_minutes": 40.0,
    }
