"""Where a rider is, and which orders are theirs (ADR-0040): a customer only sees the rider who comes, a job ends also when
its event was lost, and nobody is taken off while they collect the order."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from test_what_stopped import fails_once

from conftest import LEKKI, PRINCIPALS, auth, idem, who_is

JOLLOF = {"lat": 6.4478, "lng": 3.4723}
HALFWAY = {"lat": 6.4440, "lng": 3.4650}
PHARMACY = "p-carefirst"
PILLS = [{"item_id": "cf-vitamin-c-20", "quantity": 2}]


async def is_at(client, rider: str, place: dict, accuracy: float = 10) -> None:
    r = await client.post("/v1/rider/location", json={**place, "accuracy_m": accuracy}, headers=auth(rider))
    assert r.status_code == 204, r.text


async def passes(container, order_id: str, seconds: float) -> None:
    """So much time since the rider was first seen at the shop."""
    path = container.repos.tracking_path(order_id)
    doc = await container.repos.get_tracking(order_id)
    await container.repos.store.update(path, {"near_since": doc["near_since"] - timedelta(seconds=seconds)})


async def map_of(client, order_id: str, who: str = "customer") -> dict:
    return (await client.get(f"/v1/orders/{order_id}/tracking", headers=auth(who))).json()


async def taken(flow, minutes: int = 10) -> tuple[str, str]:
    order = await flow.paid_order()
    await flow.accept(order["id"], minutes=minutes)
    return order["id"], await flow.take(order["id"])


async def choose(client, order_id: str, uid: str, **more):
    return await client.post(
        f"/v1/admin/orders/{order_id}/assign-rider", json={"rider_uid": uid, **more}, headers=auth("ops")
    )


def other_than(rider: str) -> str:
    return "rider2" if rider == "rider1" else "rider1"


# ---- where they are -------------------------------------------------------------------------------------------------


async def test_a_position_of_the_former_rider_is_not_shown(flow, client, container):
    """The way is measured while the team takes the rider off."""
    order_id, first = await taken(flow)
    real, done = container.dispatch.arrivals.with_rider, []

    async def slow(orders, here, now, *, live=None):
        way = await real(orders, here, now, live=live)
        if live and not done:
            done.append(1)
            r = await client.post(
                f"/v1/admin/orders/{order_id}/unassign-rider",
                json={"reason": "No answer on the phone"},
                headers=auth("ops"),
            )
            assert r.status_code == 200, r.text
        return way

    container.dispatch.arrivals.with_rider = slow
    await is_at(client, first, HALFWAY)
    second = await flow.take(order_id)
    assert second != first
    seen = await map_of(client, order_id)
    assert (seen["rider_location"], seen["eta_minutes"], seen["phase"]) == (None, None, None)

    await is_at(client, second, JOLLOF)
    assert (await map_of(client, order_id))["rider_location"] == JOLLOF
    # The one before goes home. Their phone is late with one more position, and it changes nothing.
    await container.dispatch._show_place(
        await flow.doc(order_id), PRINCIPALS[first].uid, {"rider_location": HALFWAY}
    )
    await container.dispatch._stop_tracking(order_id, PRINCIPALS[first].uid)
    assert (await map_of(client, order_id))["rider_location"] == JOLLOF


async def test_who_rides_past_the_shop_is_not_there(flow, client, container):
    order_id, rider = await taken(flow)
    await is_at(client, rider, JOLLOF)
    assert (await flow.doc(order_id)).arrived_at_shop_at is None
    await is_at(client, rider, HALFWAY)  # and on
    assert (await container.repos.get_tracking(order_id))["near_since"] is None
    await is_at(client, rider, JOLLOF)
    await passes(container, order_id, 30)
    await is_at(client, rider, JOLLOF)
    assert (await flow.doc(order_id)).arrived_at_shop_at is None
    assert (await map_of(client, order_id))["phase"] == "to_shop"


async def test_who_stands_at_the_shop_has_been_there_since_they_came(flow, client, container):
    order_id, rider = await taken(flow)
    await is_at(client, rider, JOLLOF)
    came = (await container.repos.get_tracking(order_id))["near_since"]
    await passes(container, order_id, 60)
    await is_at(client, rider, {"lat": 6.4300, "lng": 3.4500}, accuracy=900)  # a guess of the phone, indoors
    assert (await flow.doc(order_id)).arrived_at_shop_at == came - timedelta(seconds=60)
    await is_at(client, rider, JOLLOF)
    assert (await map_of(client, order_id))["phase"] == "at_shop"
    assert flow.told("owner").count("The rider is here") == 1


async def test_almost_there_is_told_before_it_is_ticked_off(flow, client, container, monkeypatch):
    """It was ticked off first and told afterwards: when the server stopped in between, nobody was told any more."""
    order_id, rider = await taken(flow)
    await flow.ready(order_id)
    await flow.collect(order_id, rider)
    close = {"lat": LEKKI["lat"] + 0.001, "lng": LEKKI["lng"]}
    with monkeypatch.context() as m:
        fails_once(m, container.notifier, "notify_user")
        with pytest.raises(ConnectionError):
            await is_at(client, rider, close)
    assert (await flow.doc(order_id)).near_told_at is None
    for _ in range(2):
        await is_at(client, rider, close)
    assert (await flow.doc(order_id)).near_told_at is not None
    before = flow.told("customer")
    # It stopped after telling them, and before it was ticked off.
    await container.repos.orders.update(order_id, {"near_told_at": None})
    await is_at(client, rider, close)
    assert flow.told("customer") == before and before.count("Almost there") == 1


# ---- jobs that are over ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("to", ["disputed", "refund_pending"])
async def test_a_job_ends_also_when_its_event_was_lost(flow, client, container, monkeypatch, to):
    order_id, rider = await taken(flow)
    if to == "disputed":  # on the way to the customer; the other one before it was collected
        await flow.ready(order_id)
        await flow.collect(order_id, rider)
    uid = PRINCIPALS[rider].uid
    job_id = (await flow.doc(order_id)).assignment_id
    real = container.handlers.dispatch

    async def lost(topic, payload):
        if topic != f"order.{to}":
            await real(topic, payload)

    monkeypatch.setattr(container.handlers, "dispatch", lost)
    body = {"to": to, "reason": "The bag was open"} | (
        {} if to == "disputed" else {"reason_code": "not_delivered"}
    )
    r = await client.post(f"/v1/admin/orders/{order_id}/transition", json=body, headers=auth("ops"))
    assert r.status_code == 200, r.text
    monkeypatch.setattr(container.handlers, "dispatch", real)
    assert (await container.repos.riders.get(uid)).active_order_ids == [order_id]
    assert (await flow.sweep())["jobs_ended"] == 0  # its event may still be on the way

    await flow.later(order_id, minutes=6)
    # A refund's event is sent again by the same job; the one of a stopped delivery is not.
    assert (await flow.sweep())["jobs_ended"] == (1 if to == "disputed" else 0)
    assert (await container.repos.riders.get(uid)).active_order_ids == []
    assert (await container.repos.assignments.get(job_id)).status == "cancelled"
    assert flow.told(rider)[-1] == ("Delivery stopped" if to == "disputed" else "Delivery cancelled")
    assert (await flow.sweep())["jobs_ended"] == 0


async def test_a_delivery_whose_event_was_lost_counts(flow, client, container, monkeypatch):
    order_id, rider = await taken(flow)
    await flow.ready(order_id)
    await flow.collect(order_id, rider)
    uid = PRINCIPALS[rider].uid
    before = (await container.repos.riders.get(uid)).completed_deliveries

    async def lost(payload):
        raise RuntimeError("the server stopped")

    monkeypatch.setattr(container.dispatch, "on_order_delivered", lost)
    monkeypatch.setitem(container.handlers._handlers, "order.delivered", [])
    r = await client.post(
        f"/v1/rider/deliveries/{order_id}/deliver",
        json={"code": (await flow.codes(order_id))["delivery_code"]},
        headers=auth(rider),
    )
    assert r.status_code == 200, r.text
    await flow.later(order_id, minutes=6)
    assert (await flow.sweep())["jobs_ended"] == 1
    after = await container.repos.riders.get(uid)
    assert (after.active_order_ids, after.completed_deliveries) == ([], before + 1)
    assert (await flow.sweep())["jobs_ended"] == 0


async def test_an_order_that_is_not_theirs_leaves_the_list(flow, client, container):
    """A list from before both were written in one step."""
    order_id, rider = await taken(flow)
    other = PRINCIPALS[other_than(rider)].uid
    await container.repos.riders.update(other, {"active_order_ids": ["gone-long-ago", order_id]})
    await flow.later(order_id, minutes=6)
    assert await container.dispatch.end_lost_jobs() == 1
    assert (await container.repos.riders.get(other)).active_order_ids == []
    assert (await container.repos.riders.get(PRINCIPALS[rider].uid)).active_order_ids == [order_id]


# ---- taken off, and chosen --------------------------------------------------------------------------------------------


async def test_the_audit_log_says_who_lost_the_job(flow, client):
    order_id, first = await taken(flow)
    second = PRINCIPALS[other_than(first)].uid
    r = await choose(client, order_id, second, override=True, reason="Much closer")
    assert r.status_code == 200, r.text
    rows = (await client.get(f"/v1/admin/audit?resource_id={order_id}", headers=auth("admin"))).json()
    changes = {
        (row["action"], row["details"]["rider_id"])
        for row in rows
        if row["details"].get("reason") == "Much closer"
    }
    assert changes == {("order.rider_removed", PRINCIPALS[first].uid), ("order.rider_assigned", second)}


async def two_shops(flow, client) -> tuple[str, str]:
    meal = await flow.order()
    pills = await flow.order(restaurant_id=PHARMACY, lines=PILLS)
    r = await client.post(
        "/v1/checkouts", json={"order_ids": [meal["id"], pills["id"]]}, headers={**auth("customer"), **idem()}
    )
    await client.post(f"/v1/dev/sandbox-checkout/{r.json()['reference']}/complete?outcome=success")
    await flow.accept(meal["id"])
    await flow.accept(pills["id"], shop=PHARMACY, who="ops")
    return meal["id"], pills["id"]


async def test_nobody_is_taken_off_an_order_they_just_collected(flow, client, container, monkeypatch):
    meal, pills = await two_shops(flow, client)
    rider = await flow.take(meal)
    await flow.ready(meal)
    real = container.orders.trip_orders

    async def meanwhile(order):
        monkeypatch.setattr(container.orders, "trip_orders", real)
        await flow.collect(meal, rider)
        return await real(order)

    monkeypatch.setattr(container.orders, "trip_orders", meanwhile)
    r = await client.post(
        f"/v1/admin/orders/{meal}/unassign-rider", json={"reason": "No answer"}, headers=auth("ops")
    )
    assert r.status_code == 409, r.text
    uid = PRINCIPALS[rider].uid
    assert [(await flow.doc(i)).rider_id for i in (meal, pills)] == [
        uid,
        uid,
    ]  # the rest of the trip stays theirs


async def test_the_other_order_of_their_own_trip_goes_with_it(flow, client, container):
    """The pharmacy was closed, and the rider gave its order back. It has opened: the team gives it to the same rider."""
    meal, pills = await two_shops(flow, client)
    rider = await flow.take(meal)
    r = await client.post(
        f"/v1/rider/deliveries/{pills}/unassign", json={"reason_code": "shop_closed"}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text
    assert (await flow.doc(meal)).rider_id == PRINCIPALS[rider].uid
    r = await choose(client, pills, PRINCIPALS[rider].uid)
    assert r.status_code == 200, r.text
    assert (await flow.doc(pills)).rider_id == PRINCIPALS[rider].uid


async def test_how_far_is_unknown_when_nobody_knows_where_they_are(flow, client, container):
    order_id, rider = await taken(flow)
    other = PRINCIPALS[other_than(rider)].uid
    await container.repos.riders.update(other, {"last_location": None, "last_location_at": None})
    r = await choose(client, order_id, other)
    assert "We don't know where they are" in str(r.json()["error"]["details"]) or r.status_code == 409
    assert (await choose(client, order_id, other, override=True)).status_code == 200
    job = await container.repos.assignments.get((await flow.doc(order_id)).assignment_id)
    assert job.distance_to_restaurant_km is None
    offers = (await client.get(f"/v1/admin/orders/{order_id}", headers=auth("ops"))).json()["offers"]
    assert next(o for o in offers if o["rider_id"] == other)["distance_km"] is None
    assert who_is(other) != rider


async def test_a_phone_that_was_silent_is_heard_since_it_came_back(flow, client, container):
    order_id, rider = await taken(flow)
    uid = PRINCIPALS[rider].uid
    await is_at(client, rider, HALFWAY)
    first = (await container.repos.riders.get(uid)).heard_since
    await is_at(client, rider, JOLLOF)
    assert first is not None and (await container.repos.riders.get(uid)).heard_since == first
    long_ago = datetime.now(UTC) - timedelta(minutes=30)
    await container.repos.riders.update(uid, {"last_location_at": long_ago, "heard_since": long_ago})
    await is_at(client, rider, HALFWAY)
    assert (await container.repos.riders.get(uid)).heard_since > first
    assert order_id
