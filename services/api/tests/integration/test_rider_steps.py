"""A rider's delivery step by step, also with a bad connection (ADR-0040)."""

from datetime import UTC, datetime, timedelta

from test_order_changes import answered, reported
from test_services_and_parcels import paid_parcel

from conftest import PRINCIPALS, auth, who_is

SHOP = "/v1/partner/restaurants/r-jollof-junction/orders"


def at(minutes_ago: float) -> str:
    return (datetime.now(UTC) - timedelta(minutes=minutes_ago)).isoformat()


async def on_the_way(flow, client):
    """An order that its rider has taken. Returns the order's id, the rider and where their steps go."""
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    return order["id"], rider, f"/v1/rider/deliveries/{order['id']}"


async def test_an_order_is_collected_only_once_it_is_ready(flow, client):
    order_id, rider, path = await on_the_way(flow, client)
    r = await client.post(f"{path}/pickup", headers=auth(rider))
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_ready"
    assert "Ask them to press Ready" in r.json()["error"]["message"]
    job = (await client.get("/v1/rider/deliveries", headers=auth(rider))).json()[0]
    assert job["ready"] is False and job["ready_by"] and job["can_hand_back"] is True
    assert job["can_collect"] is False
    await flow.ready(order_id)
    job = (await client.get("/v1/rider/deliveries", headers=auth(rider))).json()[0]
    assert job["ready"] is job["can_collect"] is True
    r = await client.post(f"{path}/pickup", headers=auth(rider))
    assert r.status_code == 200 and r.json()["can_hand_back"] is False


async def test_the_team_can_let_riders_collect_without_it(flow, client):
    await flow.limits(riders={"pickup_needs_ready": False})
    order_id, rider, path = await on_the_way(flow, client)

    async def may_collect() -> tuple[bool, bool]:
        """What the page of the delivery and that of the trip say."""
        [job] = (await client.get("/v1/rider/deliveries", headers=auth(rider))).json()
        [trip] = (await client.get("/v1/rider/trip", headers=auth(rider))).json()["trips"]
        assert job["ready"] is trip["stops"][0]["ready"] is False  # nobody at the shop said so
        return job["can_collect"], trip["stops"][0]["can_collect"]

    assert await may_collect() == (True, True)
    question = await reported(client, order_id)
    assert await may_collect() == (False, False)  # the customer is asked about something that is sold out
    await answered(client, order_id, question["id"], "remove")
    assert await may_collect() == (True, True)
    r = await client.post(f"{path}/pickup", headers=auth(rider))
    assert r.status_code == 200 and r.json()["can_collect"] is False


async def test_every_answer_has_the_shops_number(flow, client):
    order = await flow.paid_order()
    await flow.accept(order["id"])
    offer = await flow.offer(order["id"])
    rider = who_is(offer.rider_id)
    r = await client.post(f"/v1/rider/offers/{offer.id}/accept", headers=auth(rider))
    number = r.json()["restaurant_phone"]
    assert r.status_code == 200 and number
    path = f"/v1/rider/deliveries/{order['id']}"
    r = await client.post(f"{path}/arrived", json={"where": "shop"}, headers=auth(rider))
    assert r.json()["restaurant_phone"] == number
    await flow.ready(order["id"])
    for step in ("pickup", "in-transit"):
        assert (await client.post(f"{path}/{step}", headers=auth(rider))).json()["restaurant_phone"] == number
    code = {"code": (await flow.codes(order["id"]))["delivery_code"]}
    r = await client.post(f"{path}/deliver", json=code, headers=auth(rider))
    assert r.status_code == 200 and r.json()["restaurant_phone"] is None  # not theirs to call any more


async def test_giving_a_job_back_twice(flow, client):
    """The answer to the first tap was lost: the app hears that the job is gone, not that they may not."""
    order_id, rider, path = await on_the_way(flow, client)
    reason = {"reason_code": "bike_problem"}
    assert (await client.post(f"{path}/unassign", json=reason, headers=auth(rider))).status_code == 200
    for another in (False, True):
        if another:
            await flow.take(order_id)
        r = await client.post(f"{path}/unassign", json=reason, headers=auth(rider))
        assert (r.status_code, r.json()["error"]["code"]) == (409, "not_your_delivery"), r.text
    r = await client.post(f"{path}/unassign", json=reason, headers=auth("rider5"))
    assert r.status_code == 404  # never theirs


async def test_arriving_tells_the_shop_and_then_the_customer(flow, client):
    order_id, rider, path = await on_the_way(flow, client)
    r = await client.post(f"{path}/arrived", json={"where": "door"}, headers=auth(rider))
    assert r.status_code == 409  # they have not even collected it
    for _ in range(2):  # pressed twice: said once
        r = await client.post(f"{path}/arrived", json={"where": "shop"}, headers=auth(rider))
        assert r.status_code == 200 and r.json()["arrived_at_shop_at"]
    assert flow.told("owner").count("The rider is here") == 1
    card = next(o for o in (await client.get(SHOP, headers=auth("kitchen"))).json() if o["id"] == order_id)
    assert card["arrived_at_shop_at"]
    await flow.ready(order_id)
    await flow.collect(order_id, rider)
    for _ in range(2):
        r = await client.post(f"{path}/arrived", json={"where": "door"}, headers=auth(rider))
        assert r.status_code == 200, r.text
    assert flow.told("customer").count("Your rider is outside") == 1


async def test_a_second_rider_is_announced_too(flow, client):
    """The first one's bike broke down in front of the sender's door."""
    order = await paid_parcel(client)
    path = f"/v1/rider/deliveries/{order['id']}"
    for _ in range(2):
        rider = await flow.take(order["id"])
        r = await client.post(f"{path}/arrived", json={"where": "shop"}, headers=auth(rider))
        assert r.status_code == 200, r.text
        if flow.told("customer").count("Your rider is here") == 1:
            r = await client.post(
                f"{path}/unassign", json={"reason_code": "bike_problem"}, headers=auth(rider)
            )
            assert r.status_code == 200, r.text
    assert flow.told("customer").count("Your rider is here") == 2


async def test_standing_at_the_shop_counts_as_arriving(flow, client, container):
    """The phone of a rider who stands still says where it is every minute."""
    order_id, rider, _ = await on_the_way(flow, client)
    shop = (await flow.doc(order_id)).restaurant_location
    near = {"lat": shop.lat + 0.0005, "lng": shop.lng, "accuracy_m": 20}
    assert (await client.post("/v1/rider/location", json=near, headers=auth(rider))).status_code == 204
    assert (await flow.doc(order_id)).arrived_at_shop_at is None  # they could be riding past
    came = datetime.now(UTC) - timedelta(minutes=1)
    await container.repos.store.update(container.repos.tracking_path(order_id), {"near_since": came})
    assert (await client.post("/v1/rider/location", json=near, headers=auth(rider))).status_code == 204
    assert (await flow.doc(order_id)).arrived_at_shop_at == came
    live = (await client.get(f"/v1/orders/{order_id}/tracking", headers=auth("customer"))).json()
    assert live["phase"] == "at_shop" and live["rider"]["phone"]
    assert live["eta_minutes"] >= 1
    # Without news for some minutes nobody knows when they will be there.
    old = datetime.now(UTC) - timedelta(minutes=4)
    await container.repos.store.update(container.repos.tracking_path(order_id), {"updated_at": old})
    live = (await client.get(f"/v1/orders/{order_id}/tracking", headers=auth("customer"))).json()
    assert live["eta_minutes"] is None and live["rider_location"] and live["estimated_delivery_at"]


async def test_a_rough_position_does_not(flow, client):
    order_id, rider, _ = await on_the_way(flow, client)
    shop = (await flow.doc(order_id)).restaurant_location
    rough = {"lat": shop.lat, "lng": shop.lng, "accuracy_m": 900}
    assert (await client.post("/v1/rider/location", json=rough, headers=auth(rider))).status_code == 204
    assert (await flow.doc(order_id)).arrived_at_shop_at is None


async def test_lost_answers_do_not_hurt(flow, client, container):
    """The rider's phone loses the connection after each tap and sends everything again."""
    order_id, rider, path = await on_the_way(flow, client)
    await flow.ready(order_id)
    for step in ("pickup", "in-transit"):
        first = await client.post(f"{path}/{step}", headers=auth(rider))
        again = await client.post(f"{path}/{step}", headers=auth(rider))
        assert first.status_code == again.status_code == 200, again.text
    code = (await flow.codes(order_id))["delivery_code"]
    first = await client.post(f"{path}/deliver", json={"code": code}, headers=auth(rider))
    again = await client.post(f"{path}/deliver", json={"code": code}, headers=auth(rider))
    assert first.status_code == again.status_code == 200, again.text
    assert again.json()["status"] == "completed"
    mine = await container.repos.riders.get(PRINCIPALS[rider].uid)
    assert mine.completed_deliveries == 1 and mine.active_order_ids == []
    steps = [
        e.to_status.value
        for e in await container.repos.order_events.find(where=[("order_id", "==", order_id)])
    ]
    assert steps.count("picked_up") == steps.count("in_transit") == steps.count("delivered") == 1


async def test_a_tap_without_a_connection_keeps_its_time(flow, client):
    order_id, rider, path = await on_the_way(flow, client)
    await flow.ready(order_id)
    await flow.later(order_id, minutes=20)  # ready since 20 minutes
    r = await client.post(f"{path}/pickup", json={"at": at(12)}, headers=auth(rider))
    assert r.status_code == 200, r.text
    code = (await flow.codes(order_id))["delivery_code"]
    r = await client.post(f"{path}/deliver", json={"code": code, "at": at(3)}, headers=auth(rider))
    assert r.status_code == 200, r.text
    doc = await flow.doc(order_id)
    ago = lambda t: (datetime.now(UTC) - t).total_seconds() / 60  # noqa: E731
    assert 11 < ago(doc.picked_up_at) < 13 and 2 < ago(doc.delivered_at) < 4


async def test_a_phone_with_a_wrong_clock_does_not_rewrite_history(flow, client):
    order_id, rider, path = await on_the_way(flow, client)
    await flow.ready(order_id)
    r = await client.post(f"{path}/pickup", json={"at": at(60 * 24)}, headers=auth(rider))
    assert r.status_code == 200, r.text
    assert datetime.now(UTC) - (await flow.doc(order_id)).picked_up_at < timedelta(minutes=1)
    # In the future is no better.
    code = (await flow.codes(order_id))["delivery_code"]
    r = await client.post(f"{path}/deliver", json={"code": code, "at": at(-90)}, headers=auth(rider))
    assert r.status_code == 200, r.text
    assert (await flow.doc(order_id)).delivered_at <= datetime.now(UTC)


async def test_nobody_collects_food_before_they_have_the_job(flow, client, container):
    """Ready for 29 minutes when a rider takes it. A tap that says 28 minutes ago can't be right."""
    order_id, rider, path = await on_the_way(flow, client)
    await flow.ready(order_id)
    await flow.later(order_id, minutes=29)
    took = datetime.now(UTC) - timedelta(minutes=1)
    await container.repos.orders.update(order_id, {"rider_assigned_at": took})
    r = await client.post(f"{path}/pickup", json={"at": at(28)}, headers=auth(rider))
    assert r.status_code == 200, r.text
    code = (await flow.codes(order_id))["delivery_code"]
    r = await client.post(f"{path}/deliver", json={"code": code, "at": at(27)}, headers=auth(rider))
    assert r.status_code == 200, r.text
    doc = await flow.doc(order_id)
    assert took < doc.picked_up_at <= doc.delivered_at


async def test_an_arrival_noted_later_than_the_tap_is_not_later(flow, client):
    """No connection inside the shop, nor at the door: the first thing that gets through is that they are there."""
    order_id, rider, path = await on_the_way(flow, client)
    await flow.ready(order_id)
    await flow.later(order_id, minutes=20)
    code = (await flow.codes(order_id))["delivery_code"]
    for where, step, tapped in (("shop", "pickup", at(12)), ("door", "deliver", at(3))):
        r = await client.post(f"{path}/arrived", json={"where": where}, headers=auth(rider))
        assert r.status_code == 200, r.text
        body = {"at": tapped} | ({"code": code} if step == "deliver" else {})
        r = await client.post(f"{path}/{step}", json=body, headers=auth(rider))
        assert r.status_code == 200, r.text
    doc = await flow.doc(order_id)
    ago = lambda t: round((datetime.now(UTC) - t).total_seconds() / 60)  # noqa: E731
    assert (ago(doc.arrived_at_shop_at), ago(doc.picked_up_at)) == (12, 12)
    assert (ago(doc.arrived_at_door_at), ago(doc.delivered_at)) == (3, 3)


async def test_no_code_is_not_a_wrong_code(flow, client, container):
    """An app that knows no pickup codes yet, or a rider who has not asked the shop: the tries stay for real codes."""
    await flow.limits(riders={"pickup_code": True})
    order_id, rider, path = await on_the_way(flow, client)
    await flow.ready(order_id)
    for _ in range(6):
        r = await client.post(f"{path}/pickup", headers=auth(rider))
        assert r.status_code == 422 and r.json()["error"]["code"] == "incorrect_code"
        assert "Ask the shop" in r.json()["error"]["message"]
    codes = await container.repos.store.get(container.repos.codes_path(order_id))
    r = await client.post(f"{path}/pickup", json={"code": codes["pickup_code"]}, headers=auth(rider))
    assert r.status_code == 200, r.text


async def test_a_code_typed_in_other_digits(flow, client, container):
    await flow.limits(riders={"pickup_code": True})
    order_id, rider, path = await on_the_way(flow, client)
    await flow.ready(order_id)
    codes = await container.repos.store.get(container.repos.codes_path(order_id))
    arabic = str.maketrans("0123456789", "\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669")
    r = await client.post(f"{path}/pickup", json={"code": "12\u00e94"}, headers=auth(rider))
    assert r.status_code == 422
    assert r.json()["error"]["message"] == "This is not the pickup code. Ask the shop to read it out again."
    for step, code in (("pickup", codes["pickup_code"]), ("deliver", codes["delivery_code"])):
        wrong = f"{(int(code) + 1) % 10000:04d}".translate(arabic)
        r = await client.post(f"{path}/{step}", json={"code": wrong}, headers=auth(rider))
        assert r.status_code == 422, r.text
        r = await client.post(f"{path}/{step}", json={"code": code.translate(arabic)}, headers=auth(rider))
        assert r.status_code == 200, r.text


async def test_an_order_without_a_code_is_not_confirmed_without_one(flow, client, container):
    """Nothing given is not the same as the nothing that is on record."""
    order_id, rider, _ = await on_the_way(flow, client)
    await flow.ready(order_id)
    await flow.collect(order_id, rider)
    await container.repos.store.update(container.repos.codes_path(order_id), {"delivery_code": ""})
    r = await client.post(
        f"/v1/admin/orders/{order_id}/transition",
        json={
            "to": "delivered",
            "reason": "The customer called",
            "confirmation": {"kind": "code", "code": ""},
        },
        headers=auth("ops"),
    )
    assert r.status_code in (409, 422) and "code" in r.json()["error"]["message"], r.text
    assert (await flow.doc(order_id)).delivered_at is None


async def test_nobody_delivers_what_is_not_theirs_any_more(flow, client, container):
    """The order went to another rider while this one had no connection: they are told, and so is the team."""
    order_id, first, path = await on_the_way(flow, client)
    other = next(u for u in ("demo-rider-1", "demo-rider-2", "demo-rider-3") if u != PRINCIPALS[first].uid)
    r = await client.post(
        f"/v1/admin/orders/{order_id}/assign-rider",
        json={"rider_uid": other, "reason": "The first rider does not answer", "override": True},
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    await flow.ready(order_id)
    r = await client.post(f"{path}/pickup", headers=auth(first))
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_your_delivery"
    assert "our team will call you" in r.json()["error"]["message"]
    alert = (await flow.alerts())["rider_report"]
    assert alert["title"] == "A rider has an order that is not theirs" and alert["priority"] == "high"
    assert alert["rider"]["id"] == PRINCIPALS[first].uid
    # Somebody who never had it learns nothing about it.
    stranger = next(n for n in ("rider5", "rider6") if n != who_is(other))
    r = await client.post(f"{path}/pickup", headers=auth(stranger))
    assert r.status_code == 404


async def test_a_report_tells_the_team_and_the_customer(flow, client):
    order_id, rider, path = await on_the_way(flow, client)
    await flow.ready(order_id)
    await flow.collect(order_id, rider)
    r = await client.post(
        f"{path}/report",
        json={"kind": "customer_unreachable", "note": "I called three times"},
        headers=auth(rider),
    )
    assert r.status_code == 200, r.text
    assert "wait at least 10 minutes" in r.json()["text"]
    assert flow.told("customer")[-1] == "Your rider is outside"
    alert = (await flow.alerts())["rider_report"]
    assert "I called three times" in alert["text"] and alert["order_id"] == order_id
    # Reported again a moment later: the same alert, and the customer is not told twice.
    await client.post(f"{path}/report", json={"kind": "customer_unreachable"}, headers=auth(rider))
    assert flow.told("customer").count("Your rider is outside") == 1
    r = await client.get("/v1/admin/alerts", headers=auth("support"))
    assert len(r.json()["items"]) == 1
    r = await client.post(f"{path}/report", json={"kind": "customer_unreachable"}, headers=auth("rider5"))
    assert r.status_code == 404


async def test_nobody_opens_for_a_package(flow, client):
    """The sender is our customer, and the person at the door is somebody else."""
    order = await paid_parcel(client)
    rider = await flow.take(order["id"])
    path = f"/v1/rider/deliveries/{order['id']}"

    async def report(kind: str) -> tuple[str, str]:
        r = await client.post(f"{path}/report", json={"kind": kind}, headers=auth(rider))
        assert r.status_code == 200, r.text
        return r.json()["text"], (await flow.alerts())["rider_report"]["title"]

    told, seen = await report("customer_unreachable")
    assert "We asked the sender to answer their phone" in told and "the sender" in seen
    assert flow.told("customer")[-1] == "Your rider is trying to call you"
    await flow.collect(order["id"], rider)
    told, seen = await report("customer_unreachable")
    assert "We asked the sender to help" in told and "the recipient" in seen
    assert flow.told("customer")[-1] == "Your rider can't reach the recipient"
    code = (await flow.codes(order["id"]))["delivery_code"]
    wrong = {"code": f"{(int(code) + 1) % 10000:04d}"}
    r = await client.post(f"{path}/deliver", json=wrong, headers=auth(rider))
    assert "Ask the person who receives it" in r.json()["error"]["message"]


async def test_waiting_at_the_shop_reminds_the_shop(flow, client):
    _, rider, path = await on_the_way(flow, client)
    r = await client.post(f"{path}/report", json={"kind": "shop_not_ready"}, headers=auth(rider))
    assert r.status_code == 200, r.text
    assert flow.told("owner")[-1] == "Your rider is waiting"
    assert "Your rider is waiting" not in flow.told("customer")
    await client.post(f"{path}/report", json={"kind": "shop_not_ready"}, headers=auth(rider))
    assert flow.told("owner").count("Your rider is waiting") == 1  # not with every tap


async def test_the_trip_shows_where_things_stand(flow, client):
    _, rider, path = await on_the_way(flow, client)
    await client.post(f"{path}/arrived", json={"where": "shop"}, headers=auth(rider))
    trips = (await client.get("/v1/rider/trip", headers=auth(rider))).json()["trips"]
    stop = trips[0]["stops"][0]
    assert stop["arrived"] is True and stop["ready"] is False and stop["ready_by"]
