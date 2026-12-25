"""The rider's side of a job (audit of 24 December 2026): what the trip screen costs in map requests, which view of an
order a rider gets who is also something else, nobody delivering to themselves, and shops that accept late."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

from test_maps_api import FakeGoogle, use_google
from test_rider_trips import PHARMACY, accept, paid_trip

from conftest import PRINCIPALS, auth

RIDER = "demo-rider-1"


async def only(container, *uids: str) -> None:
    for r in await container.repos.riders.find():
        await container.repos.riders.update(r.uid, {"is_online": r.uid in uids})


async def take(client, container, order: dict, who: str) -> None:
    offers = await container.repos.assignments.find(where=[("order_id", "==", order["id"])])
    offer = next(o for o in offers if o.status == "offered")
    r = await client.post(f"/v1/rider/offers/{offer.id}/accept", headers=auth(who))
    assert r.status_code == 200, r.text


async def test_the_trip_screen_does_not_pay_google_for_every_metre(flow, client, container):
    """The app asks for the trip every few seconds while the rider moves: each new position was a new, paid route."""
    await only(container, RIDER)
    order = await flow.paid_order()
    await accept(client, "r-jollof-junction", order["id"], "kitchen")
    await take(client, container, order, "rider1")
    shop = (await container.repos.orders.get(order["id"])).restaurant_location
    fake = use_google(container, FakeGoogle(route_m=6000, route_s=900))

    left = []
    for step in range(20):  # riding towards the shop from about 2.4 km away
        away = 0.022 * (1 - step / 20)
        await container.repos.riders.update(
            RIDER, {"last_location": {"lat": shop.lat + away, "lng": shop.lng}}
        )
        trip = (await client.get("/v1/rider/trip", headers=auth("rider1"))).json()["trips"][0]
        left.append((trip["stops"][0]["leg_km"], trip["stops"][0]["leg_minutes"]))
    assert fake.count("computeRoutes") <= 2, "one for the way to the shop, one for the way on"
    assert left[0] == (6.0, 15)
    assert left[-1][0] < 0.6 and left[-1][1] <= 2  # and it still counts down as they get closer
    assert [km for km, _ in left] == sorted((km for km, _ in left), reverse=True)


async def test_a_rider_with_another_job_here_still_sees_the_delivery_as_a_rider(flow, client, container):
    """A rider who also works at the shop got the kitchen's view: no address, no phone, no cash to collect. One on the
    staff got the staff's, with the commission in it."""
    await only(container, RIDER)
    was = PRINCIPALS["rider1"]
    principals = container.verifier._fallback.principals
    order = await flow.paid_order()
    try:
        principals["rider1"] = replace(
            was, roles=was.roles | {"restaurant_staff"}, restaurant_roles={"r-jollof-junction": "staff"}
        )
        await accept(client, "r-jollof-junction", order["id"], "kitchen")
        await take(client, container, order, "rider1")
        [job] = (await client.get("/v1/rider/deliveries", headers=auth("rider1"))).json()
        assert job["audience"] == "rider"
        assert job["delivery_address"]["line1"] and job["delivery_address"]["contact_phone"]
        principals["rider1"] = replace(was, roles=was.roles | {"support_agent"})
        [job] = (await client.get("/v1/rider/deliveries", headers=auth("rider1"))).json()
        assert job["audience"] == "rider" and "settlement" not in job
        await flow.ready(order["id"])
        r = await client.post(f"/v1/rider/deliveries/{order['id']}/pickup", headers=auth("rider1"))
        assert r.status_code == 200 and r.json()["audience"] == "rider"
    finally:
        principals["rider1"] = was


async def test_nobody_is_offered_their_own_order_to_deliver(flow, client, container):
    """They have the delivery code: they could mark it delivered from home and be paid for the ride."""
    await only(container, RIDER)
    order = await flow.paid_order("rider1")
    await accept(client, "r-jollof-junction", order["id"], "kitchen")
    assert not [
        a
        for a in await container.repos.assignments.find(where=[("order_id", "==", order["id"])])
        if a.status == "offered"
    ]
    r = await client.post(
        f"/v1/admin/orders/{order['id']}/assign-rider",
        json={"rider_uid": RIDER, "reason": "closest"},
        headers=auth("ops"),
    )
    assert r.status_code == 422 and "own order" in r.json()["error"]["message"], r.text


async def test_a_shop_that_accepts_late_does_not_turn_the_rider_back(flow, client, container):
    """The rider has collected everything there was and is on the way to the door: the late shop's order is offered on
    its own instead of being added behind their back."""
    await only(container, RIDER, "demo-rider-2")
    meal, pills = await paid_trip(flow, client)
    await accept(client, "r-jollof-junction", meal["id"], "kitchen")
    offers = [o for o in await container.repos.assignments.find() if o.status == "offered"]
    who = next(n for n, p in PRINCIPALS.items() if p.uid == offers[0].rider_id)
    assert (
        await client.post(f"/v1/rider/offers/{offers[0].id}/accept", headers=auth(who))
    ).status_code == 200
    await flow.ready(meal["id"])
    for step in ("pickup", "in-transit"):
        r = await client.post(f"/v1/rider/deliveries/{meal['id']}/{step}", headers=auth(who))
        assert r.status_code == 200, r.text

    await accept(client, PHARMACY, pills["id"], "ops")
    late = await container.repos.orders.get(pills["id"])
    assert late.rider_id is None
    [offer] = [o for o in await container.repos.assignments.find() if o.status == "offered"]
    assert offer.order_id == pills["id"]


async def test_old_offers_do_not_hide_a_new_one(container, flow, client):
    """The five first offers found were looked at, and the ones that had run out were dropped afterwards."""
    await only(container, RIDER)
    order = await flow.paid_order()
    await accept(client, "r-jollof-junction", order["id"], "kitchen")
    [live] = (await client.get("/v1/rider/offers", headers=auth("rider1"))).json()
    offer = await container.repos.assignments.get(live["id"])
    for n in range(8):  # not cleared yet (the clean-up runs a little later)
        old = offer.model_copy(
            update={"id": f"0-old-{n}", "expires_at": offer.offered_at - timedelta(minutes=5)}
        )
        await container.repos.assignments.create(old)
    await container.repos.assignments.delete(offer.id)
    await container.repos.assignments.create(offer)  # found last
    assert [o["id"] for o in (await client.get("/v1/rider/offers", headers=auth("rider1"))).json()] == [
        offer.id
    ]
