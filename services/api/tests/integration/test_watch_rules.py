"""The order watch and riders (ADR-0040): who waits for whom, when a job is given to somebody else, how a trip counts, and
orders that nobody comes for."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from test_order_watch import nobody_online
from test_riders_place import HALFWAY, JOLLOF, PHARMACY, is_at, taken, two_shops
from test_waybills import book_and_pay, quote

from conftest import PRINCIPALS, auth, who_is
from gudmeal_api.domain.models import WaybillMilestone, WaybillStage
from gudmeal_api.repositories import to_doc

FAR = {"lat": 6.4900, "lng": 3.4000}  # nine kilometres from the shop
CORNER = {"lat": 6.4510, "lng": 3.4723}  # 360 metres from it


async def stays(container, rider: str, place: dict = FAR, heard: float = 60) -> None:
    """Their phone says every minute that they are there, since so many minutes."""
    now = datetime.now(UTC)
    seen = {
        "last_location": place,
        "last_location_at": now,
        "heard_since": now - timedelta(minutes=heard),
    }
    await container.repos.riders.update(PRINCIPALS[rider].uid, seen)


async def goes_on(flow, ids: list[str], rider: str, *, minutes: float, place: dict = FAR) -> dict:
    """Time passes, the watch looks, and these are the alerts."""
    for order_id in ids:
        await flow.later(order_id, minutes=minutes)
    await stays(flow.c, rider, place)
    await flow.sweep()
    return await flow.alerts()


async def has(flow, order_id: str) -> str | None:
    uid = (await flow.doc(order_id)).rider_id
    return who_is(uid) if uid else None


# ---- the rider and the shop -------------------------------------------------------------------------------------------


async def test_a_rider_is_not_blamed_for_a_shop_that_needs_long(flow):
    """An hour to cook: the rider took it at once, and is asked only when it is nearly ready."""
    order_id, rider = await taken(flow, minutes=60)
    await flow.limits(riders={"call_lead_minutes": 15})  # (tests call riders at once)
    assert "rider_not_at_shop" not in await goes_on(flow, [order_id], rider, minutes=50)
    assert "Are you on the way?" not in flow.told(rider)
    # 75 minutes: the food should be ready, and the shop has not said that it is. Nobody is sent away from that.
    assert "rider_not_at_shop" in await goes_on(flow, [order_id], rider, minutes=25)
    assert flow.told(rider).count("Are you on the way?") == 1
    assert "rider_not_at_shop" in await goes_on(flow, [order_id], rider, minutes=40)
    assert await has(flow, order_id) == rider
    # It is ready: now they have the time that everybody has.
    await flow.ready(order_id)
    assert "rider_not_at_shop" not in await goes_on(flow, [order_id], rider, minutes=5)
    assert "rider_not_at_shop" in await goes_on(flow, [order_id], rider, minutes=8)
    assert await has(flow, order_id) == rider
    await goes_on(flow, [order_id], rider, minutes=10)
    assert await has(flow, order_id) != rider


async def test_more_time_for_the_shop_is_more_time_for_the_rider(flow, client):
    order_id, rider = await taken(flow, minutes=20)
    r = await client.post(
        f"/v1/partner/restaurants/r-jollof-junction/orders/{order_id}/more-time",
        json={"minutes": 40},
        headers=auth("kitchen"),
    )
    assert r.status_code == 200, r.text
    assert "rider_not_at_shop" not in await goes_on(flow, [order_id], rider, minutes=40)
    assert await has(flow, order_id) == rider


async def test_nobody_is_taken_off_around_the_corner(flow):
    order_id, rider = await taken(flow)
    await flow.ready(order_id)
    alerts = await goes_on(flow, [order_id], rider, minutes=60, place=CORNER)
    assert "rider_not_at_shop" in alerts and await has(flow, order_id) == rider
    await goes_on(flow, [order_id], rider, minutes=1)
    assert await has(flow, order_id) != rider


async def test_a_trip_is_looked_at_as_a_whole(flow, client, container):
    """They ride to the first shop, and so come no nearer to the second one."""
    ids = list(await two_shops(flow, client))
    rider = await flow.take(ids[0])
    assert [await has(flow, i) for i in ids] == [rider, rider]
    first, second = [(await flow.doc(i)).assignment_id for i in ids]
    await container.repos.assignments.update(first, {"distance_to_restaurant_km": 5.0})
    await container.repos.assignments.update(second, {"distance_to_restaurant_km": 1.0})
    for i, shop, who in ((ids[0], "r-jollof-junction", "owner"), (ids[1], PHARMACY, "ops")):
        r = await client.post(f"/v1/partner/restaurants/{shop}/orders/{i}/ready", headers=auth(who))
        assert r.status_code == 200, r.text
    # Halfway: 0.9 km from the first shop, further than before from the second.
    alerts = await goes_on(flow, ids, rider, minutes=60, place=HALFWAY)
    assert "rider_not_at_shop" in alerts and [await has(flow, i) for i in ids] == [rider, rider]
    await goes_on(flow, ids, rider, minutes=1)
    assert rider not in [await has(flow, i) for i in ids]


async def test_a_phone_that_is_heard_again_has_time_to_say_what_happened(flow, client, container):
    """Collected without a connection. The first thing that arrives is a position far from the shop."""
    order_id, rider = await taken(flow)
    await flow.ready(order_id)
    await flow.later(order_id, minutes=45)
    uid, long_ago = PRINCIPALS[rider].uid, datetime.now(UTC) - timedelta(minutes=30)
    await container.repos.riders.update(uid, {"last_location_at": long_ago, "heard_since": long_ago})
    await flow.sweep()
    assert "rider_silent" in await flow.alerts()
    await is_at(client, rider, FAR)
    await flow.sweep()
    assert await has(flow, order_id) == rider
    at = (datetime.now(UTC) - timedelta(minutes=20)).isoformat()
    r = await client.post(f"/v1/rider/deliveries/{order_id}/pickup", json={"at": at}, headers=auth(rider))
    assert r.status_code == 200, r.text
    await flow.sweep()
    assert not {"rider_silent", "rider_not_at_shop"} & set(await flow.alerts())


async def test_the_customer_is_not_sent_to_the_door_before_the_rider_has_the_food(flow, client):
    order_id, rider = await taken(flow)

    async def reports() -> str:
        r = await client.post(
            f"/v1/rider/deliveries/{order_id}/report",
            json={"kind": "customer_unreachable"},
            headers=auth(rider),
        )
        assert r.status_code == 200, r.text
        return r.json()["text"]

    assert "a few minutes at the door" not in await reports()
    assert flow.told("customer")[-1] == "Your rider is trying to call you"
    await flow.ready(order_id)
    await flow.collect(order_id, rider)
    await flow.later(order_id, minutes=30)
    await reports()
    assert flow.told("customer")[-1] != "Your rider is trying to call you"


# ---- how a trip counts ------------------------------------------------------------------------------------------------


async def test_a_trip_given_back_is_one_job(flow, client, container):
    await flow.limits(riders={"dropped_jobs_per_week": 2})
    for times in (1, 2):
        ids = await two_shops(flow, client)
        offer = await flow.offer(ids[0])
        await container.repos.assignments.update(offer.id, {"rider_id": PRINCIPALS["rider1"].uid})
        assert await flow.take(ids[0]) == "rider1"
        r = await client.post(
            f"/v1/rider/deliveries/{ids[0]}/unassign",
            json={"reason_code": "bike_problem"},
            headers=auth("rider1"),
        )
        assert r.status_code == 200, r.text
        assert [await has(flow, i) for i in ids] == [None, None]
        assert ("rider_drops" in await flow.alerts()) is (times == 2)
        for i in ids:  # the next one is for somebody new
            await container.repos.orders.update(i, {"status": "cancelled"})
    uid = PRINCIPALS["rider1"].uid
    record = (await client.get(f"/v1/admin/riders/{uid}/record", headers=auth("ops"))).json()
    assert (record["accepted"], record["handed_back"]) == (2, 2)
    assert record["reasons"] == [{"text": "A problem with the bike", "count": 2}]


async def test_an_alert_about_a_trip_goes_on_with_what_is_left(flow, client, container):
    """The order that it named is over; the other one still waits for the same rider."""
    await nobody_online(container)
    ids = list(await two_shops(flow, client))
    codes = [(await flow.doc(i)).short_code for i in ids]
    for i in ids:
        await flow.later(i, minutes=12)
    await flow.sweep()
    alert = (await flow.alerts())["no_rider"]
    assert alert["order_id"] == ids[0] and codes[0] in alert["text"]
    r = await client.post(
        f"/v1/admin/orders/{ids[0]}/transition",
        json={
            "to": "refund_pending",
            "reason": "The kitchen has closed",
            "reason_code": "shop_cannot_fulfil",
        },
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    await flow.sweep()
    now = (await flow.alerts())["no_rider"]
    assert now["id"] == alert["id"] and now["order_id"] == ids[1] and codes[1] in now["text"]


# ---- nobody comes for it ----------------------------------------------------------------------------------------------


async def test_the_customer_may_choose_before_the_team_is_called(flow, container):
    """Each has its own time, and the team may set the customer's to the shorter one."""
    await flow.limits(riders={"no_rider_minutes": 60}, delivery={"no_rider_choice_minutes": 10})
    await nobody_online(container)
    order = await flow.paid_order()
    await flow.accept(order["id"])
    await flow.later(order["id"], minutes=11)
    for _ in range(2):
        await flow.sweep()
    seen = await flow.get(order["id"])
    assert seen["actions"]["cancel"] and "cancel and get all your money back" in seen["waiting"]["text"]
    assert flow.told("customer").count("Still no rider") == 1
    assert "Still looking for a rider" not in flow.told("customer")
    assert "no_rider" not in await flow.alerts()


async def test_an_order_that_its_customer_does_not_collect(flow, client):
    order = await flow.paid_order(fulfillment="pickup")
    await flow.accept(order["id"])
    await flow.ready(order["id"])
    await flow.later(order["id"], minutes=50)
    await flow.sweep()
    assert "not_collected" not in await flow.alerts()
    await flow.later(order["id"], minutes=45)
    for _ in range(2):
        await flow.sweep()
    alert = (await flow.alerts())["not_collected"]
    assert alert["priority"] == "normal" and "Jollof Junction" in alert["text"]  # it does not press
    assert flow.told("customer").count("Your order is waiting for you") == 1
    r = await client.post(
        f"/v1/partner/restaurants/r-jollof-junction/orders/{order['id']}/handover",
        json={"code": (await flow.codes(order["id"]))["pickup_code"]},
        headers=auth("owner"),
    )
    assert r.status_code == 200, r.text
    await flow.sweep()
    assert "not_collected" not in await flow.alerts()
    detail = (await client.get(f"/v1/admin/orders/{order['id']}", headers=auth("support"))).json()
    assert detail["alerts"][0]["resolution"] == "Ended by itself: the customer has it"


async def test_a_waybill_past_its_day(flow, client, container):
    booked = await book_and_pay(client, await quote(client, first_mile="dropoff", last_mile="collect"))
    order_id = booked["id"]
    await flow.sweep()
    assert await flow.alerts() == {}
    yesterday = date.today() - timedelta(days=2)
    await container.repos.orders.update(order_id, {"waybill.eta_to": yesterday.isoformat()})
    await flow.sweep()
    alert = (await flow.alerts())["waybill_late"]
    assert alert["priority"] == "high" and "has not been brought to" in alert["text"]
    await container.watch.check({"order_id": order_id})  # a paid waybill is looked at like the others
    assert "waybill_late" in await flow.alerts()

    # It went on its way, and got stuck there.
    code = booked["waybill"]["tracking_code"]
    r = await client.post(
        "/v1/admin/waybills/receive",
        json={"hub_id": booked["waybill"]["origin_hub_id"], "tracking_code": code},
        headers=auth("hub"),
    )
    assert r.status_code == 200, r.text
    await flow.sweep()
    assert "is still at" in (await flow.alerts())["waybill_late"]["text"]

    # It has arrived, and nobody collects it.
    here = WaybillMilestone(stage=WaybillStage.READY_FOR_COLLECTION, at=datetime.now(UTC))
    w = (await flow.doc(order_id)).waybill
    there = {"waybill.stage": here.stage.value, "waybill.milestones": to_doc([*w.milestones, here])}
    await container.repos.orders.update(order_id, there)
    await flow.sweep()
    assert "waybill_late" not in await flow.alerts()
    here = here.model_copy(update={"at": here.at - timedelta(days=3)})
    await container.repos.orders.update(order_id, {"waybill.milestones": to_doc([*w.milestones, here])})
    for _ in range(2):
        await flow.sweep()
    assert "nobody has collected it" in (await flow.alerts())["waybill_late"]["text"]
    assert flow.told("customer").count("Your package is waiting") == 1


async def test_a_riders_job_for_a_waybill_has_a_time_too(flow, client, container):
    booked = await book_and_pay(client, await quote(client))
    leg_id = f"{booked['id']}-fm"
    leg = await flow.doc(leg_id)
    assert leg.promised_delivery_at is not None and leg.promised_delivery_at > leg.created_at
    rider = await flow.take(leg_id)
    await flow.collect(leg_id, rider)
    assert "delivery_late" in await goes_on(flow, [leg_id], rider, minutes=240, place=JOLLOF)
    assert "It takes longer" not in flow.told("customer")  # a waybill tells its customer itself


async def test_what_a_rider_said_gets_more_urgent(flow, client):
    order_id, rider = await taken(flow)
    r = await client.post(
        f"/v1/rider/deliveries/{order_id}/report", json={"kind": "shop_not_ready"}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text
    assert (await flow.alerts())["rider_report"]["priority"] == "high"
    await flow.later(order_id, minutes=21)
    await flow.sweep()
    assert (await flow.alerts())["rider_report"]["priority"] == "urgent"
