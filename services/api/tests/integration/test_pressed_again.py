"""A step was saved, and the server stopped before all that follows from it. Whoever presses again, or the sweep, brings the
rest; nobody hears of anything twice."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from test_group_orders import card, pay, place, three_friends, view
from test_money_fixes import refunds, staff_move
from test_order_changes import CHAPMAN, cooking, sold_out
from test_rider_steps import on_the_way
from test_what_stopped import fails_once, loses

from conftest import PRINCIPALS, auth

SHOP = "/v1/partner/restaurants/r-jollof-junction/orders"


async def press(client, order_id: str, what: str, who: str = "kitchen", **body):
    return await client.post(f"{SHOP}/{order_id}/{what}", json=body, headers=auth(who))


# ------------------------------------------------------------------------------------------ being prepared
@pytest.mark.parametrize("who", ["kitchen", "ops"])
async def test_the_shop_starts_after_a_rider_was_found(flow, client, who):
    """ "Being prepared" takes no rider off the order."""
    order_id, rider, path = await on_the_way(flow, client)
    r = await press(client, order_id, "preparing", who)
    assert r.status_code == 200 and r.json()["status"] == "rider_assigned", r.text
    await flow.ready(order_id)
    assert (await press(client, order_id, "preparing", who)).status_code == 200
    r = await client.post(f"{path}/pickup", headers=auth(rider))
    assert r.status_code == 200, r.text
    r = await press(client, order_id, "preparing", who)
    assert r.status_code == 409, r.text  # it has left the shop


@pytest.mark.parametrize("who", ["kitchen", "ops"])
async def test_the_shop_starts_while_a_rider_says_yes(flow, client, container, monkeypatch, who):
    order_id = await cooking(flow)
    real, found = container.orders.transition, []

    async def transition(oid, to, **more):
        if not found:
            found.append(None)
            found[0] = await flow.take(order_id)
        return await real(oid, to, **more)

    monkeypatch.setattr(container.orders, "transition", transition)
    if who == "ops":
        r = await staff_move(client, order_id, "preparing")
    else:
        r = await press(client, order_id, "preparing")
    assert r.status_code == 200, r.text
    doc = await flow.doc(order_id)
    assert (str(doc.status), doc.rider_id) == ("rider_assigned", PRINCIPALS[found[0]].uid)


# ------------------------------------------------------------------------------------------ ready
async def test_the_rider_hears_that_it_is_ready_once(flow, client, container, monkeypatch):
    order_id, rider, _ = await on_the_way(flow, client)
    with monkeypatch.context() as m:
        fails_once(m, container.notifier, "notify_user")
        with pytest.raises(ConnectionError):
            await press(client, order_id, "ready")
    assert "Order ready" not in flow.told(rider)
    for _ in range(2):
        assert (await press(client, order_id, "ready")).status_code == 200
    assert flow.told(rider).count("Order ready") == 1


async def test_a_rider_who_took_it_when_it_was_ready_knows_that(flow, client):
    order_id = await cooking(flow)
    await flow.ready(order_id)
    rider = await flow.take(order_id)
    assert (await press(client, order_id, "ready")).status_code == 200
    assert "Order ready" not in flow.told(rider)


# ------------------------------------------------------------------------------------------ sold out
async def test_what_is_gone_leaves_the_menu_when_the_shop_says_no_again(flow, client, container, monkeypatch):
    order_id = (await flow.paid_order())["id"]
    body = {"reason": "No more Chapman", "sold_out_item_ids": [CHAPMAN]}
    with monkeypatch.context() as m:
        fails_once(m, container.repos.items, "update")
        with pytest.raises(ConnectionError):
            await press(client, order_id, "reject", **body)
    assert (await container.repos.items.get(CHAPMAN)).is_available
    assert (await press(client, order_id, "reject", **body)).status_code == 200
    assert not (await container.repos.items.get(CHAPMAN)).is_available


@pytest.mark.parametrize("stops_at", ["timer", "notice"])
async def test_the_customer_is_asked_when_the_shop_reports_it_again(
    flow, client, container, monkeypatch, stops_at
):
    order_id, report = await cooking(flow), {"id": "0123456789abcdef"}
    with monkeypatch.context() as m:
        where = (container.tasks, "enqueue") if stops_at == "timer" else (container.notifier, "notify_user")
        fails_once(m, *where)
        with pytest.raises(ConnectionError):
            await sold_out(client, order_id, **report)
    assert "Chapman is sold out" not in flow.told("customer")
    await flow.later(order_id, minutes=4)
    timers = []
    real = container.tasks.enqueue

    async def enqueue(path, payload, *, delay_seconds=0):
        if "change" in path:
            timers.append(delay_seconds)
        return await real(path, payload, delay_seconds=delay_seconds)

    monkeypatch.setattr(container.tasks, "enqueue", enqueue)
    for _ in range(2):
        assert (await sold_out(client, order_id, **report)).status_code == 200
    assert flow.told("customer").count("Chapman is sold out") == 1
    [change] = (await flow.doc(order_id)).changes
    left = (change.answer_by - datetime.now(UTC)).total_seconds()
    assert change.state == "waiting" and all(abs(t - left) < 5 for t in timers) and len(timers) == 2
    # Their time counts from the first report.
    assert left < (change.answer_by - change.asked_at).total_seconds() - 200


# ------------------------------------------------------------------------------------------ called off
async def no_answer(container, order_id: str) -> None:
    await container.orders.restaurant_timeout({"order_id": order_id})


def heard(container, who: str, order_id: str) -> list[str]:
    uid = PRINCIPALS[who].uid
    return [
        n.title
        for n in container.notifier.sent
        if n.recipient_uid == uid and n.data.get("order_id") == order_id
    ]


@pytest.mark.parametrize("stops_at", ["the notice", "all that follows"])
async def test_everybody_hears_that_it_is_off(flow, client, container, monkeypatch, stops_at):
    order_id = (await flow.paid_order())["id"]
    with monkeypatch.context() as m:
        if stops_at == "the notice":  # its event still gets out
            fails_once(m, container.notifier, "notify_restaurant")
        else:
            fails_once(m, container.orders, "after_transition")
        with pytest.raises(ConnectionError):
            await no_answer(container, order_id)
    for _ in range(2):
        await container.orders.repair_lost_events(timedelta(seconds=-60))
    assert heard(container, "customer", order_id).count("Order cancelled") == 1
    code = (await flow.doc(order_id)).short_code
    assert heard(container, "owner", order_id).count(f"Order {code} was cancelled") == 1
    assert str((await flow.doc(order_id)).status) == "refunded"


async def test_an_event_that_comes_twice_tells_nobody_twice(flow, client, container, monkeypatch):
    order_id, said = (await flow.paid_order())["id"], []
    real = container.bus.publish

    async def publish(topic, payload):
        said.append((topic, payload))
        await real(topic, payload)

    monkeypatch.setattr(container.bus, "publish", publish)
    await no_answer(container, order_id)
    before = (heard(container, "customer", order_id), heard(container, "owner", order_id))
    [again] = [payload for topic, payload in said if topic == "order.refund_pending"]
    await container.handlers.dispatch("order.refund_pending", again)
    assert (heard(container, "customer", order_id), heard(container, "owner", order_id)) == before


# ------------------------------------------------------------------------------------------ completed
async def test_points_also_when_the_news_got_lost(flow, client, container, monkeypatch):
    order = await flow.paid_order()
    with monkeypatch.context() as m:
        loses(m, container, "order.completed")
        await flow.deliver(order["id"])
    assert (await client.get("/v1/rewards", headers=auth("customer"))).json()["points"] == 0
    for _ in range(2):
        await flow.later(order["id"], minutes=10)
        await flow.sweep()
    assert (await flow.doc(order["id"])).settled_at is not None
    assert (await client.get("/v1/rewards", headers=auth("customer"))).json()["points"] > 0


# ------------------------------------------------------------------------------------------ a group order cancelled
async def test_the_friends_hear_that_the_group_order_is_cancelled(flow, client, container, monkeypatch):
    g = await three_friends(client)
    order_id = (await place(client, g["id"]))["order"]["id"]
    await card(client, await pay(client, g["id"], "customer2"))
    with monkeypatch.context() as m:
        loses(m, container, "order.cancelled")
        r = await client.post(f"/v1/orders/{order_id}/cancel", json={}, headers=auth("customer"))
        assert r.status_code == 200, r.text
    assert (await view(client, g["id"], "customer2"))["status"] != "cancelled"
    for _ in range(3):
        await flow.later(order_id, minutes=10)
        await flow.sweep()
    assert (await view(client, g["id"], "customer2"))["status"] == "cancelled"
    for friend in ("customer2", "customer3"):
        assert flow.told(friend).count("Group order cancelled") == 1
    [back] = await refunds(container, order_id)
    assert back.status == "succeeded"


# ------------------------------------------------------------------------------------------ news that could not be saved
@pytest.mark.parametrize("times", [1, 2])
async def test_news_that_could_not_be_saved_is_saved_again(flow, client, container, monkeypatch, times):
    """The step is done and is not taken again, so nobody would come back to tell of it."""
    order_id = await cooking(flow)
    monkeypatch.setattr("gudmeal_api.services.notices.SAVE_AGAIN", (0, 0))
    real, left = container.repos.notifications.create, [times]

    async def create(note):
        if left[0]:
            left[0] -= 1
            raise ConnectionError("503 unavailable")
        return await real(note)

    monkeypatch.setattr(container.repos.notifications, "create", create)
    await flow.ready(order_id)
    assert left == [0]
    assert flow.told("customer").count("Ready") == 1
