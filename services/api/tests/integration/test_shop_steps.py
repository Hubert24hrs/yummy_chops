"""What a shop does with an order, and what its customer and rider hear of it (ADR-0040)."""

from datetime import UTC, datetime, timedelta

from test_money_fixes import staff_move

from conftest import PRINCIPALS, auth
from gudmeal_api.domain import wording

SHOP = "/v1/partner/restaurants/r-jollof-junction/orders"


def when(value: str) -> datetime:
    return datetime.fromisoformat(value)


async def test_the_shop_sees_how_long_it_has_to_answer(flow, client):
    order = await flow.paid_order()
    r = await client.get(f"{SHOP}?status=submitted_to_restaurant", headers=auth("kitchen"))
    card = next(o for o in r.json() if o["id"] == order["id"])
    assert 0 < card["accept_seconds_left"] <= 480
    assert card["actions"]["accept"] and card["actions"]["reject"] and not card["actions"]["ready"]
    assert card["pickup_code"] is None  # not switched on
    # Neither the customer's number nor the way the server runs the order is in it.
    for hidden in ("customer_phone", "settlement", "search_since", "cancellation_reason", "rider_phone"):
        assert hidden not in card
    assert set(card["delivery_address"]) == {"area", "city"}


async def test_accepting_promises_a_time_of_arrival(flow, client):
    order = await flow.paid_order()
    card = await flow.accept(order["id"], minutes=25)
    now = datetime.now(UTC)
    assert timedelta(minutes=24) < when(card["ready_by"]) - now < timedelta(minutes=26)
    seen = await flow.get(order["id"])
    assert when(seen["estimated_delivery_at"]) > when(card["ready_by"])
    assert seen["promised_delivery_at"] == seen["estimated_delivery_at"] and seen["late"] is False
    [notice] = [n for n in flow.c.notifier.sent if n.title == "Order accepted"]
    # "at about 2:20 PM", and in the hour before midnight "tomorrow at about 12:10 AM"
    assert f"It should arrive {wording.about(when(seen['estimated_delivery_at']), now)}" in notice.body


async def test_more_time_moves_the_arrival_and_tells_customer_and_rider(flow, client):
    order = await flow.paid_order()
    await flow.accept(order["id"], minutes=10)
    rider = await flow.take(order["id"])
    before = await flow.get(order["id"])
    r = await client.post(f"{SHOP}/{order['id']}/more-time", json={"minutes": 20}, headers=auth("kitchen"))
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["prep_minutes"] == 30 and card["prep_promised_minutes"] == 10
    after = await flow.get(order["id"])
    moved = when(after["estimated_delivery_at"]) - when(before["estimated_delivery_at"])
    assert timedelta(minutes=10) < moved <= timedelta(minutes=21)
    assert after["promised_delivery_at"] == before["promised_delivery_at"] and after["late"] is True
    assert "It takes longer" in flow.told("customer")
    assert "The shop needs more time" in flow.told(rider)
    events = (await client.get(f"/v1/orders/{order['id']}/events", headers=auth("customer"))).json()
    texts = [e["text"] for e in events]
    assert "Jollof Junction needs 20 more minutes" in texts
    assert any(t.startswith("It takes longer. New time: about ") for t in texts)


async def test_a_shop_cannot_put_an_order_off_for_ever(flow, client):
    order = await flow.paid_order()
    await flow.accept(order["id"], minutes=10)
    for minutes in (30, 30):
        r = await client.post(
            f"{SHOP}/{order['id']}/more-time", json={"minutes": minutes}, headers=auth("kitchen")
        )
        assert r.status_code == 200, r.text
    r = await client.post(f"{SHOP}/{order['id']}/more-time", json={"minutes": 5}, headers=auth("kitchen"))
    assert r.status_code == 422 and "at most 60 minutes" in r.json()["error"]["message"]
    await flow.ready(order["id"])
    r = await client.post(f"{SHOP}/{order['id']}/more-time", json={"minutes": 5}, headers=auth("kitchen"))
    assert r.status_code == 409  # it is ready: nothing to wait for


async def test_ready_keeps_what_was_ticked_and_can_be_pressed_twice(flow, client):
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    r = await client.post(
        f"{SHOP}/{order['id']}/ready", json={"checked_lines": [1, 0, 0, 9]}, headers=auth("kitchen")
    )
    assert r.status_code == 200, r.text
    assert r.json()["checked_lines"] == [0, 1] and r.json()["status"] == "rider_assigned"
    assert not r.json()["actions"]["ready"]
    first = r.json()["ready_at"]
    again = await client.post(f"{SHOP}/{order['id']}/ready", headers=auth("kitchen"))
    assert again.status_code == 200 and again.json()["ready_at"] == first
    assert flow.told(rider).count("Order ready") == 1
    seen = await flow.get(order["id"])
    assert "checked_lines" not in seen  # the shop's own list


async def test_the_shop_says_no_and_the_customer_hears_why(flow, client, container):
    order = await flow.paid_order()
    r = await client.post(
        f"{SHOP}/{order['id']}/reject", json={"reason": "The kitchen is closed"}, headers=auth("kitchen")
    )
    assert r.status_code == 200, r.text
    assert r.json()["cancellation"]["text"] == "You could not fulfil this order: the kitchen is closed."
    seen = await flow.get(order["id"])
    assert seen["cancellation"] == {
        "by": "shop",
        "text": "Jollof Junction could not take your order: the kitchen is closed.",
    }
    note = next(n for n in container.notifier.sent if n.title == "Order cancelled")
    assert note.recipient_uid == PRINCIPALS["customer"].uid
    assert note.body.endswith("the kitchen is closed. You get all your money back.")
    assert container.sandbox.refunds  # all of it went back


async def test_sold_out_after_accepting(flow, client, container):
    """The food runs out while the order is made: the customer gets everything back, the rider is free again, the dish is
    switched off, and nobody can order it a second later."""
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    r = await client.post(
        f"{SHOP}/{order['id']}/reject",
        json={
            "reason": "The jollof is sold out",
            "sold_out_item_ids": ["jj-party-jollof", "jj-dodo"],  # the second one is not in this order
        },
        headers=auth("kitchen"),
    )
    assert r.status_code == 200, r.text
    assert (await container.repos.items.get("jj-party-jollof")).is_available is False
    assert (await container.repos.items.get("jj-dodo")).is_available is True
    seen = await flow.get(order["id"])
    assert seen["cancellation"]["text"] == (
        "Jollof Junction could not finish your order: the jollof is sold out."
    )
    assert seen["status"] in ("refund_pending", "refunded")
    assert (await container.repos.riders.get(PRINCIPALS[rider].uid)).active_order_ids == []
    assert "Delivery cancelled" in flow.told(rider)
    r = await client.post(
        "/v1/quotes",
        headers=auth("customer"),
        json={
            "restaurant_id": "r-jollof-junction",
            "fulfillment": "pickup",
            "lines": [{"item_id": "jj-party-jollof", "quantity": 1}],
        },
    )
    assert r.status_code in (409, 422)


async def test_after_the_rider_has_it_the_shop_cannot_call_it_off(flow, client):
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    await flow.ready(order["id"])
    await flow.collect(order["id"], rider)
    r = await client.post(
        f"{SHOP}/{order['id']}/reject", json={"reason": "We made a mistake"}, headers=auth("kitchen")
    )
    assert r.status_code == 409


async def test_no_answer_in_time_gives_the_money_back(flow, client, container):
    order = await flow.paid_order()
    await container.tasks.run_all("/internal/tasks/restaurant-accept-timeout")
    seen = await flow.get(order["id"])
    assert seen["cancellation"] == {"by": "system", "text": "Jollof Junction did not answer in time."}
    assert container.sandbox.refunds
    assert "did not answer in time" in next(
        n.body for n in container.notifier.sent if n.title == "Order cancelled"
    )
    r = await client.get(SHOP, headers=auth("kitchen"))
    card = next(o for o in r.json() if o["id"] == order["id"])
    assert card["cancellation"]["text"] == "It was not accepted in time, so the customer gets a refund."


async def test_a_lost_answer_timer_is_found_by_the_sweep(flow, container):
    order = await flow.paid_order()
    await flow.later(order["id"], minutes=11)  # the queue lost its timer: the ten minutes are over
    done = await flow.sweep()
    assert done["answers"] >= 1
    assert (await flow.get(order["id"]))["cancellation"]["by"] == "system"


async def test_the_shop_hears_that_an_order_was_called_off(flow, client):
    order = await flow.paid_order()
    r = await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 200, r.text
    note = next(n for n in flow.c.notifier.sent if n.title == f"Order {order['short_code']} was cancelled")
    assert note.recipient_uid == PRINCIPALS["owner"].uid
    assert note.body == "The customer cancelled this order."


async def test_allergies_stand_out_for_the_kitchen(flow, client):
    lines = [
        {"item_id": "jj-dodo", "quantity": 1, "notes": "Allergies: peanuts · less pepper"},
        {"item_id": "r-jollof-junction-drink-0", "quantity": 1, "notes": "Allergies: peanuts"},
    ]
    order = await flow.paid_order(lines=lines)
    r = await client.get(SHOP, headers=auth("kitchen"))
    card = next(o for o in r.json() if o["id"] == order["id"])
    assert card["allergy_notes"] == ["peanuts"]


async def test_the_shop_reads_the_rider_a_code_when_the_team_wants_that(flow, client, container):
    await flow.limits(riders={"pickup_code": True})
    order = await flow.paid_order()
    card = await flow.accept(order["id"])
    assert card["pickup_code"] and len(card["pickup_code"]) == 4
    rider = await flow.take(order["id"])
    await flow.ready(order["id"])
    jobs = (await client.get("/v1/rider/deliveries", headers=auth(rider))).json()
    assert jobs[0]["pickup_code_required"] is True and "pickup_code" not in jobs[0]
    path = f"/v1/rider/deliveries/{order['id']}/pickup"
    codes = container.repos.codes_path(order["id"])
    r = await client.post(path, headers=auth(rider))  # they have to ask for it; that is not a wrong try
    assert r.status_code == 422 and "Ask the shop" in r.json()["error"]["message"]
    assert not (await container.repos.store.get(codes)).get("pickup_attempts")
    wrong = f"{(int(card['pickup_code']) + 1) % 10_000:04d}"
    r = await client.post(path, json={"code": wrong}, headers=auth(rider))
    assert r.status_code == 422 and r.json()["error"]["code"] == "incorrect_code"
    assert (await container.repos.store.get(codes))["pickup_attempts"] == 1
    r = await client.post(path, json={"code": card["pickup_code"]}, headers=auth(rider))
    assert r.status_code == 200 and r.json()["status"] == "picked_up"
    cards = (await client.get(SHOP, headers=auth("kitchen"))).json()
    assert next(o for o in cards if o["id"] == order["id"])["pickup_code"] is None  # used


async def test_wrong_codes_at_the_counter_lock_nobodys_door(flow, client, container):
    await flow.limits(riders={"pickup_code": True})
    order = await flow.paid_order()
    card = await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    await flow.ready(order["id"])
    wrong = {"code": f"{(int(card['pickup_code']) + 1) % 10_000:04d}"}
    at_the_shop = f"/v1/rider/deliveries/{order['id']}/pickup"
    for _ in range(5):
        r = await client.post(at_the_shop, json=wrong, headers=auth(rider))
        assert r.status_code == 422, r.text
        container.rate_limiter.give_back(f"code:{PRINCIPALS[rider].uid}", capacity=5)  # they waited a while
    r = await client.post(at_the_shop, json={"code": card["pickup_code"]}, headers=auth(rider))
    assert r.status_code == 403 and "Too many incorrect codes" in r.text
    r = await staff_move(client, order["id"], "picked_up")  # the shop says that the rider has it
    assert r.status_code == 200, r.text
    code = (await flow.codes(order["id"]))["delivery_code"]
    at_the_door = f"/v1/rider/deliveries/{order['id']}/deliver"
    r = await client.post(at_the_door, json={"code": code}, headers=auth(rider))
    assert r.status_code == 200, r.text
