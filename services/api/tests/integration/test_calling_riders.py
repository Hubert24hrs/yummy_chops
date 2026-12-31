"""When a rider is called, and that a job never goes to two of them (ADR-0040)."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from conftest import PRINCIPALS, auth, make_container, who_is
from gudmeal_api.domain.models import AssignmentStatus

SHOP = "/v1/partner/restaurants/r-jollof-junction/orders"
RETRY = "/internal/tasks/dispatch-retry"


class TestInTime:
    """With the server's own lead of 15 minutes, as in production."""

    @pytest.fixture
    async def container(self):
        c = await make_container(dispatch_call_lead_minutes=15)
        yield c
        await c.close()

    async def test_the_rider_is_called_shortly_before_the_food_is_ready(self, flow, container):
        order = await flow.paid_order()
        await flow.accept(order["id"], minutes=40)
        assert await flow.offer(order["id"]) is None  # 25 minutes too early
        doc = await flow.doc(order["id"])
        assert doc.search_since is None and doc.dispatch_due_at is not None
        wait = doc.dispatch_due_at - datetime.now(UTC)
        assert timedelta(minutes=24) < wait < timedelta(minutes=26)
        _, timer, delay = next(t for t in container.tasks.tasks if t[0] == RETRY)
        assert 24 * 60 < delay < 26 * 60 and timer["due"] == doc.dispatch_due_at.isoformat()
        await flow.later(order["id"], minutes=26)  # the timer rings
        due = (await flow.doc(order["id"])).dispatch_due_at
        await container.dispatch.retry({"order_id": order["id"], "due": due.isoformat()})
        assert await flow.offer(order["id"]) is not None
        assert (await flow.doc(order["id"])).search_since is not None

    async def test_ready_earlier_than_expected_calls_one_at_once(self, flow):
        order = await flow.paid_order()
        await flow.accept(order["id"], minutes=60)
        assert await flow.offer(order["id"]) is None
        await flow.ready(order["id"])
        assert await flow.offer(order["id"]) is not None

    async def test_more_time_calls_the_rider_later(self, flow, client):
        order = await flow.paid_order()
        await flow.accept(order["id"], minutes=30)
        first = (await flow.doc(order["id"])).dispatch_due_at
        r = await client.post(
            f"{SHOP}/{order['id']}/more-time", json={"minutes": 20}, headers=auth("kitchen")
        )
        assert r.status_code == 200, r.text
        assert (await flow.doc(order["id"])).dispatch_due_at - first > timedelta(minutes=19)

    async def test_the_sweep_does_not_call_one_too_early_and_finds_a_lost_timer(self, flow, container):
        order = await flow.paid_order()
        await flow.accept(order["id"], minutes=45)
        await container.dispatch.sweep()
        assert await flow.offer(order["id"]) is None
        await flow.later(order["id"], minutes=33)  # the timer should have rung three minutes ago
        await container.dispatch.sweep()
        assert await flow.offer(order["id"]) is not None


async def test_two_searches_at_once_make_one_offer(flow, container):
    """The order's event, a rider coming online and the sweep may all look for a rider in the same second."""
    order = await flow.paid_order()
    for uid in [p.uid for n, p in PRINCIPALS.items() if n.startswith("rider")]:
        await container.repos.riders.update(uid, {"is_online": False})
    await flow.accept(order["id"])
    assert await flow.offer(order["id"]) is None
    for uid in ("demo-rider-1", "demo-rider-2", "demo-rider-3"):
        await container.repos.riders.update(uid, {"is_online": True, "last_location_at": datetime.now(UTC)})
    await asyncio.gather(*(container.dispatch.start(order["id"]) for _ in range(5)))
    made = await container.repos.assignments.find(where=[("order_id", "==", order["id"])])
    assert len(made) == 1 and made[0].id == f"{order['id']}-1"


async def test_only_one_of_two_riders_gets_the_job(flow, client, container):
    """The team gives the order to somebody while the asked rider presses Accept: one of them has it, never both."""
    order = await flow.paid_order()
    await flow.accept(order["id"])
    offer = await flow.offer(order["id"])
    other = next(u for u in ("demo-rider-1", "demo-rider-2", "demo-rider-3") if u != offer.rider_id)
    asked = who_is(offer.rider_id)
    given, taken = await asyncio.gather(
        client.post(
            f"/v1/admin/orders/{order['id']}/assign-rider",
            json={"rider_uid": other, "override": True},
            headers=auth("ops"),
        ),
        client.post(f"/v1/rider/offers/{offer.id}/accept", headers=auth(asked)),
    )
    doc = await flow.doc(order["id"])
    has = {
        uid
        for uid in (offer.rider_id, other)
        if order["id"] in (await container.repos.riders.get(uid)).active_order_ids
    }
    assert has == {doc.rider_id}
    live = await container.repos.assignments.find(
        where=[("order_id", "==", order["id"]), ("status", "==", AssignmentStatus.ACCEPTED.value)]
    )
    assert [a.rider_id for a in live] == [doc.rider_id] and live[0].id == doc.assignment_id
    assert given.status_code == 200 or taken.status_code == 200


async def test_a_finished_delivery_counts_once(flow, container):
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    uid = (await flow.doc(order["id"])).rider_id
    before = (await container.repos.riders.get(uid)).completed_deliveries
    delivered = next(p for t, p in container.emitter.bus.published if t == "order.delivered")
    await container.dispatch.on_order_delivered(delivered)  # the event arrives a second time
    assert (await container.repos.riders.get(uid)).completed_deliveries == before


async def test_a_job_handed_back_goes_to_another_rider(flow, client, container):
    """The rider takes it, then their bike breaks down: the next one is asked at once, the customer knows, and the first
    one is not asked again."""
    order = await flow.paid_order()
    await flow.accept(order["id"])
    first = await flow.take(order["id"])
    r = await client.post(
        f"/v1/rider/deliveries/{order['id']}/unassign",
        json={"reason_code": "bike_problem", "reason": "flat tyre"},
        headers=auth(first),
    )
    assert r.status_code == 200, r.text
    seen = await flow.get(order["id"])
    assert seen["rider"] is None and seen["status"] == "preparing"
    assert seen["progress"]["label"] == "Finding a rider" and seen["progress"]["step"] == 2
    assert seen["waiting"]["text"] == "We are still looking for a rider."
    assert flow.told("customer").count("Finding another rider") == 1
    offer = await flow.offer(order["id"])
    assert offer is not None and who_is(offer.rider_id) != first
    second = await flow.take(order["id"])
    seen = await flow.get(order["id"])
    assert seen["rider"]["name"] == (await container.repos.riders.get(PRINCIPALS[second].uid)).name
    assert seen["waiting"] is None and flow.told("customer")[-1] == "New rider"
    # The team can read who had it and why they gave it back.
    detail = (await client.get(f"/v1/admin/orders/{order['id']}", headers=auth("ops"))).json()
    gone = next(o for o in detail["offers"] if o["rider_id"] == PRINCIPALS[first].uid)
    assert (gone["status"], gone["by"]) == ("cancelled", "rider")
    assert gone["reason"] == "A problem with the bike: flat tyre"
    events = (await client.get(f"/v1/orders/{order['id']}/events", headers=auth("customer"))).json()
    line = next(e for e in events if e["text"].endswith("We looked for another rider"))
    assert line["reason"] is None  # the rider's reason is for the team
    assert (await container.repos.riders.get(PRINCIPALS[first].uid)).active_order_ids == []


async def test_a_declined_offer_keeps_its_reason(flow, client, container):
    order = await flow.paid_order()
    await flow.accept(order["id"])
    offer = await flow.offer(order["id"])
    r = await client.post(
        f"/v1/rider/offers/{offer.id}/decline",
        json={"reason_code": "too_far"},
        headers=auth(who_is(offer.rider_id)),
    )
    assert r.status_code == 204, r.text
    old = await container.repos.assignments.get(offer.id)
    assert (old.reason_code, old.decline_reason) == ("too_far", "Too far away")
    following = await flow.offer(order["id"])
    assert following.rider_id != offer.rider_id and following.id == f"{order['id']}-2"


async def test_a_rider_app_from_before_still_works(flow, client):
    """The app on riders' phones today sends no reason code and no body."""
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    r = await client.post(
        f"/v1/rider/deliveries/{order['id']}/unassign", json={"reason": None}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text
