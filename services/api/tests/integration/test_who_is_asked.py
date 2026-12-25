"""Which rider is asked for an order (ADR-0040): one who said no is not asked again, one who never got to answer is; a
rider with a delivery in hand only gets what goes with it; and a search that lost its timer goes on."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from conftest import ADDRESS, PRINCIPALS, auth, idem
from gudmeal_api.repositories import to_doc

JOLLOF = {"lat": 6.4478, "lng": 3.4723}
ONE, TWO = PRINCIPALS["rider1"].uid, PRINCIPALS["rider2"].uid
PHARMACY = "p-carefirst"
PILLS = [{"item_id": "cf-vitamin-c-20", "quantity": 2}]
DRINKS = [{"item_id": "r-jollof-junction-drink-0", "quantity": 6}]
IKEJA = {**ADDRESS, "line1": "12 Allen Avenue", "area": "Ikeja", "location": {"lat": 6.6018, "lng": 3.3515}}


async def online(container, *uids: str) -> None:
    """Only these riders are there, next to Jollof Junction."""
    now = datetime.now(UTC)
    for name, p in PRINCIPALS.items():
        if name.startswith("rider"):
            here = {"is_online": True, "last_location": JOLLOF, "last_location_at": now}
            await container.repos.riders.update(p.uid, here if p.uid in uids else {"is_online": False})


async def paid_to(client, who: str, address: dict, lines=None) -> str:
    """A paid order from Jollof Junction to another door than the usual one."""
    body = {
        "restaurant_id": "r-jollof-junction",
        "lines": lines or DRINKS,
        "fulfillment": "delivery",
        "delivery_address": address,
    }
    quote = await client.post("/v1/quotes", json=body, headers=auth(who))
    assert quote.status_code == 201, quote.text
    r = await client.post(
        "/v1/orders", json={"quote_id": quote.json()["id"], "channel": "web"}, headers={**auth(who), **idem()}
    )
    order_id = r.json()["id"]
    r = await client.post(f"/v1/orders/{order_id}/checkout", json={}, headers={**auth(who), **idem()})
    await client.post(f"/v1/dev/sandbox-checkout/{r.json()['reference']}/complete?outcome=success")
    return order_id


async def choose(client, order_id: str, uid: str, override: bool = False):
    return await client.post(
        f"/v1/admin/orders/{order_id}/assign-rider",
        json={"rider_uid": uid, "override": override},
        headers=auth("ops"),
    )


# ---- who said no ------------------------------------------------------------------------------------------------


async def test_an_offer_that_was_taken_back_is_not_a_no(flow, client, container):
    """The pharmacy of a mixed cart turns its order down while the rider is being asked for both."""
    await online(container, ONE)
    meal = await flow.order()
    pills = await flow.order(restaurant_id=PHARMACY, lines=PILLS)
    r = await client.post(
        "/v1/checkouts",
        json={"order_ids": [meal["id"], pills["id"]]},
        headers={**auth("customer"), **idem()},
    )
    await client.post(f"/v1/dev/sandbox-checkout/{r.json()['reference']}/complete?outcome=success")
    await flow.accept(meal["id"])
    first = await flow.offer(meal["id"])
    assert first.rider_id == ONE and pills["id"] in first.trip_order_ids

    r = await client.post(
        f"/v1/partner/restaurants/{PHARMACY}/orders/{pills['id']}/reject",
        json={"reason": "Closed today"},
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    assert (await container.repos.assignments.get(first.id)).status == "cancelled"
    again = await flow.offer(meal["id"])  # at once, for the meal alone
    assert again.rider_id == ONE and again.trip_order_ids == []
    assert await flow.take(meal["id"]) == "rider1"


async def test_a_rider_who_was_passed_over_is_asked_when_the_other_one_drops_out(flow, client, container):
    await online(container, ONE)
    order = await flow.paid_order()
    await flow.accept(order["id"])
    assert (await flow.offer(order["id"])).rider_id == ONE
    assert (await choose(client, order["id"], TWO, override=True)).status_code == 200
    r = await client.post(
        f"/v1/rider/deliveries/{order['id']}/unassign",
        json={"reason_code": "bike_problem"},
        headers=auth("rider2"),
    )
    assert r.status_code == 200, r.text
    assert (await flow.offer(order["id"])).rider_id == ONE  # not the one who gave it back


async def test_who_gives_a_job_back_or_says_no_is_not_asked_again(flow, client, container):
    await online(container, ONE)
    order = await flow.paid_order()
    await flow.accept(order["id"])
    await flow.take(order["id"])
    r = await client.post(
        f"/v1/rider/deliveries/{order['id']}/unassign",
        json={"reason_code": "too_far"},
        headers=auth("rider1"),
    )
    assert r.status_code == 200, r.text
    for _ in range(3):
        await flow.later(order["id"], minutes=6)
        await online(container, ONE)
        await flow.sweep()
    assert await flow.offer(order["id"]) is None

    await online(container, TWO)
    await flow.sweep()
    offer = await flow.offer(order["id"])
    r = await client.post(f"/v1/rider/offers/{offer.id}/decline", json={}, headers=auth("rider2"))
    assert r.status_code in (200, 204), r.text
    await flow.later(order["id"], minutes=6)
    await online(container, ONE, TWO)
    await flow.sweep()
    assert await flow.offer(order["id"]) is None


async def test_an_offer_whose_timer_was_lost_ends(flow, container):
    await online(container, ONE)
    order = await flow.paid_order()
    await flow.accept(order["id"])
    lost = await flow.offer(order["id"])
    now = datetime.now(UTC)
    await container.repos.assignments.update(
        lost.id, {"offered_at": now - timedelta(minutes=20), "expires_at": now - timedelta(minutes=19)}
    )
    await flow.sweep()
    ended = await container.repos.assignments.get(lost.id)
    assert ended.status == "expired" and ended.accepted_at is None
    again = await flow.offer(order["id"])
    assert again.id != lost.id and again.rider_id == ONE
    rider = await container.repos.riders.get(ONE)
    assert rider.acceptance_rate < 1 and rider.missed_offer_at is not None  # it counts as one they missed


# ---- next to a delivery in hand -----------------------------------------------------------------------------------


async def test_a_rider_with_food_on_the_bike_brings_that_first(flow, client, container):
    await online(container, ONE)
    first = await flow.paid_order()
    await flow.accept(first["id"])
    assert await flow.take(first["id"]) == "rider1"
    await flow.ready(first["id"])
    await flow.collect(first["id"], "rider1")
    second = await flow.paid_order("customer2")  # the same shop and the same door
    await flow.accept(second["id"])
    assert await flow.offer(second["id"]) is None

    r = await choose(client, second["id"], ONE)
    assert r.status_code == 409 and r.json()["error"]["details"]["problems"] == [
        "They have a delivery that goes another way, or is on their bike already"
    ]
    # With the first one brought, the second is theirs at once.
    r = await client.post(
        f"/v1/rider/deliveries/{first['id']}/deliver",
        json={"code": (await flow.codes(first["id"]))["delivery_code"]},
        headers=auth("rider1"),
    )
    assert r.status_code == 200, r.text
    assert (await flow.offer(second["id"])).rider_id == ONE


async def test_what_goes_the_same_way_is_brought_along(flow, client, container):
    await online(container, ONE)
    first, second = await flow.paid_order(), await flow.paid_order("customer2")
    await flow.accept(first["id"])
    await flow.take(first["id"])
    await flow.accept(second["id"], minutes=15)
    offer = await flow.offer(second["id"])
    assert offer.rider_id == ONE
    await flow.take(second["id"])
    assert set((await container.repos.riders.get(ONE)).active_order_ids) == {first["id"], second["id"]}
    third = await flow.paid_order("customer3")
    await flow.accept(third["id"])
    assert await flow.offer(third["id"]) is None  # two at a time


async def test_what_goes_another_way_or_is_ready_much_later_is_for_somebody_else(flow, client, container):
    await online(container, ONE)
    first = await flow.paid_order()
    await flow.accept(first["id"])
    await flow.take(first["id"])
    far = await paid_to(client, "customer2", IKEJA)
    await flow.accept(far)
    late = await flow.paid_order("customer3")
    await flow.accept(late["id"], minutes=45)
    assert await flow.offer(far) is None and await flow.offer(late["id"]) is None

    assert (await choose(client, far, ONE)).status_code == 409
    assert (await choose(client, far, ONE, override=True)).status_code == 200  # the team may know better
    await online(container, TWO)
    await flow.sweep()
    assert (await flow.offer(late["id"])).rider_id == TWO


async def test_one_question_at_a_time(flow, client, container):
    await online(container, ONE)
    first, second = await flow.paid_order(), await flow.paid_order("customer2")
    await flow.accept(first["id"])
    offer = await flow.offer(first["id"])
    await flow.accept(second["id"])
    waits = await flow.doc(second["id"])
    assert await flow.offer(second["id"]) is None and waits.dispatch_attempts == 0
    # Its next try comes as soon as the rider has answered, or has let the first one pass.
    assert timedelta(0) <= waits.dispatch_due_at - offer.expires_at <= timedelta(seconds=3)
    r = await client.post(f"/v1/rider/offers/{offer.id}/decline", json={}, headers=auth("rider1"))
    assert r.status_code in (200, 204), r.text
    await container.dispatch.retry({"order_id": second["id"], "due": waits.dispatch_due_at.isoformat()})
    assert (await flow.offer(second["id"])).rider_id == ONE


async def test_two_offers_in_the_same_moment(flow, client, container):
    """Two searches can ask the same rider at once. They take the one, and the other goes to somebody else: it was not
    theirs to turn down."""
    await online(container, ONE)
    first, far = await flow.paid_order(), await paid_to(client, "customer2", IKEJA)
    await flow.accept(first["id"])
    mine = await flow.offer(first["id"])
    await online(container, TWO)
    await flow.accept(far)
    other = await flow.offer(far)
    assert (mine.rider_id, other.rider_id) == (ONE, TWO)
    await container.repos.assignments.update(other.id, {"rider_id": ONE})
    await online(container, ONE, TWO)
    await flow.take(first["id"])
    before = await container.repos.riders.get(ONE)

    r = await client.post(f"/v1/rider/offers/{other.id}/accept", headers=auth("rider1"))
    assert r.status_code == 409 and "does not go with this one" in r.json()["error"]["message"]
    after = await container.repos.riders.get(ONE)
    assert after.active_order_ids == [first["id"]] and after.offers_received == before.offers_received - 1
    assert (await flow.offer(far)).rider_id == TWO


# ---- a search that goes on --------------------------------------------------------------------------------------


async def test_a_shop_past_its_time_does_not_end_the_search(flow, container):
    """Riders are called three minutes before; the food is not ready in time, and now somebody is free."""
    await flow.limits(riders={"call_lead_minutes": 3})
    await online(container)
    order = await flow.paid_order()
    await flow.accept(order["id"], minutes=10)
    await flow.later(order["id"], minutes=8)
    await container.dispatch.start(order["id"])
    since = (await flow.doc(order["id"])).search_since
    assert since is not None
    await flow.later(order["id"], minutes=12)
    await container.dispatch.start(order["id"])
    assert (await flow.doc(order["id"])).search_since == since - timedelta(minutes=12)
    await online(container, ONE)
    await flow.sweep()
    assert (await flow.offer(order["id"])).rider_id == ONE
    assert "no_rider" in await flow.alerts()


async def test_orders_that_need_no_rider_do_not_hide_one_that_does(flow, container):
    await online(container)
    counter = await flow.paid_order("customer2", fulfillment="pickup")
    await flow.accept(counter["id"])
    await flow.ready(counter["id"])
    old = to_doc(await flow.doc(counter["id"]))
    for n in range(120):
        await container.repos.store.set(f"orders/0000{n:04d}", {**old, "id": f"0000{n:04d}"})
    order = await flow.paid_order()
    await flow.accept(order["id"])
    await flow.later(order["id"], minutes=10)  # the timer of its next try was lost
    await online(container, ONE)
    assert await container.dispatch.sweep() == 1
    assert (await flow.offer(order["id"])).rider_id == ONE


@pytest.mark.parametrize("override", [False, True])
async def test_a_rider_who_cannot_be_chosen_leaves_the_search_running(
    flow, client, container, monkeypatch, override
):
    """The offer that was out is withdrawn for the team's choice; when that fails somebody has to be asked again."""
    await online(container, ONE)
    order = await flow.paid_order()
    await flow.accept(order["id"])
    first = await flow.offer(order["id"])
    await online(container, ONE, TWO)
    give = container.dispatch._give

    async def suspended_meanwhile(uid, *args, **kw):
        await container.repos.riders.update(uid, {"status": "suspended", "is_online": False})
        return await give(uid, *args, **kw)

    monkeypatch.setattr(container.dispatch, "_give", suspended_meanwhile)
    assert (await choose(client, order["id"], TWO, override)).status_code == 403
    again = await flow.offer(order["id"])
    assert again.id != first.id and again.rider_id == ONE
