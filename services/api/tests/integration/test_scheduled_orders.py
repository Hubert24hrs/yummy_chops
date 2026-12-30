"""Shop orders for later: the customer picks when they want the order, so the shop gets it just in time for that, not
when it is paid (it was sent, and delivered or timed out, straight away). Audit of 24 December 2026."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from conftest import ADDRESS, auth, idem
from gudmeal_api.domain.hours import LAGOS, OpeningHours
from gudmeal_api.services import orders as orders_mod

SHOP = "r-jollof-junction"
INTERNAL = {"X-Internal-Token": "test-internal-secret"}


def tomorrow(hour: int) -> datetime:
    day = datetime.now(LAGOS) + timedelta(days=1)
    return day.replace(hour=hour, minute=0, second=0, microsecond=0).astimezone(UTC)


def queued(container, task: str, order_id: str) -> list:
    return [t for t in container.tasks.tasks if t[0] == task and t[1]["order_id"] == order_id]


def told_the_shop(container, order_id: str) -> list:
    return [
        n for n in container.notifier.sent if n.data.get("order_id") == order_id and "Order " in n.body[:6]
    ]


async def shop_hours(container, open_: str, close: str) -> None:
    hours = OpeningHours.every_day(open_, close).model_dump()
    await container.repos.restaurants.update(SHOP, {"opening_hours": hours})


async def test_a_scheduled_order_reaches_the_shop_in_time_for_the_chosen_time(flow, client, container):
    when = tomorrow(13)
    quote = await flow.quote(scheduled_for=when)
    # The chosen time is when the customer wants it, so that is the estimate (not that time plus the wait).
    assert datetime.fromisoformat(quote["estimated_delivery_at"]) == when

    order = await flow.paid_order(scheduled_for=when)
    assert order["status"] == "paid" and order["progress"]["label"] == "Scheduled"
    assert not told_the_shop(container, order["id"])
    assert not queued(container, orders_mod.TASK_RESTAURANT_TIMEOUT, order["id"])
    release = queued(container, orders_mod.TASK_SCHEDULED_RELEASE, order["id"])
    assert len(release) == 1
    start = when - timedelta(minutes=quote["eta_minutes"])
    assert abs(release[0][2] - (start - datetime.now(UTC)).total_seconds()) < 60

    for _ in range(2):  # a task can be delivered twice
        r = await client.post(
            "/internal/tasks/scheduled-order-release", json={"order_id": order["id"]}, headers=INTERNAL
        )
        assert r.status_code in (200, 204), r.text
    assert (await flow.get(order["id"]))["status"] == "submitted_to_restaurant"
    assert len(queued(container, orders_mod.TASK_RESTAURANT_TIMEOUT, order["id"])) == 1
    notes = told_the_shop(container, order["id"])
    assert len(notes) == 1 and "for 1:00 PM" in notes[0].body
    # Their money arrived once: when it goes to the shop they are not told of it again.
    [paid] = [n for n in container.notifier.sent if n.title == "Payment received" and n.kind == "order"]
    assert paid.body.startswith("We send your order to Jollof Junction tomorrow at ")
    assert (await flow.deliver(order["id"]))["status"] == "completed"


async def test_an_order_for_opening_time_goes_to_the_shop_when_it_opens(flow, container):
    await shop_hours(container, "13:00", "20:00")
    when = tomorrow(13)
    quote = await flow.quote(scheduled_for=when)
    # The shop cannot start before it opens, and the customer is told so.
    ready = when + timedelta(minutes=quote["eta_minutes"])
    assert datetime.fromisoformat(quote["estimated_delivery_at"]) == ready
    order = await flow.paid_order(scheduled_for=when)
    release = queued(container, orders_mod.TASK_SCHEDULED_RELEASE, order["id"])
    assert order["status"] == "paid" and len(release) == 1
    assert abs(release[0][2] - (when - datetime.now(UTC)).total_seconds()) < 60


async def test_a_shop_that_paused_takes_orders_for_after_its_pause(flow, client, container):
    """Closed for tonight's rush: that said no to tomorrow's lunch as well."""
    now = datetime.now(UTC)
    over = now + timedelta(hours=2)
    await container.repos.restaurants.update(SHOP, {"is_accepting_orders": False, "paused_until": over})

    async def quoted(at: datetime | None) -> int:
        chosen = [{"group_id": "r-jollof-junction-protein", "choice_ids": ["chicken"]}]
        body = {
            "restaurant_id": SHOP,
            "lines": [{"item_id": "jj-party-jollof", "quantity": 2, "selections": chosen}],
            "delivery_address": ADDRESS,
            "scheduled_for": at.isoformat() if at else None,
        }
        return (await client.post("/v1/quotes", json=body, headers=auth("customer"))).status_code

    assert await quoted(None) == 409  # now
    assert await quoted(over + timedelta(minutes=20)) == 409  # they have no time to prepare it
    assert await quoted(tomorrow(13)) == 201
    # It is not sent to them before the pause is over.
    order = await flow.paid_order(scheduled_for=over + timedelta(minutes=31))
    [release] = queued(container, orders_mod.TASK_SCHEDULED_RELEASE, order["id"])
    assert release[2] >= (over - datetime.now(UTC)).total_seconds() - 60
    assert order["status"] == "paid"

    # Nobody knows when a pause without an end is over.
    await container.repos.restaurants.update(SHOP, {"paused_until": None})
    assert await quoted(tomorrow(13)) == 409


async def test_a_scheduled_order_that_needs_starting_now_goes_straight_to_the_shop(flow, container):
    await container.repos.restaurants.update(SHOP, {"avg_prep_minutes": 60})
    order = await flow.paid_order(scheduled_for=datetime.now(UTC) + timedelta(minutes=35))
    assert order["status"] == "submitted_to_restaurant"
    assert not queued(container, orders_mod.TASK_SCHEDULED_RELEASE, order["id"])
    assert len(told_the_shop(container, order["id"])) == 1


async def test_it_can_be_paid_just_before_the_shop_opens(flow, client, container):
    """Wanted soon after opening time, and paid less than half an hour before: the shop is open by then."""
    now = datetime.now(UTC)
    opens, closes = (now + timedelta(minutes=m) for m in (20, 240))
    await shop_hours(container, *(at.astimezone(LAGOS).strftime("%H:%M") for at in (opens, closes)))
    for wanted, status in ((now + timedelta(minutes=28), 200), (now + timedelta(minutes=12), 409)):
        order_id = (await flow.order(scheduled_for=now + timedelta(minutes=35)))["id"]
        await container.repos.orders.update(order_id, {"scheduled_for": wanted})
        r = await client.post(
            f"/v1/orders/{order_id}/checkout", json={}, headers={**auth("customer"), **idem()}
        )
        assert r.status_code == status, r.text


async def test_a_waiting_order_can_be_cancelled_for_a_full_refund(flow, client, container):
    order = await flow.paid_order(scheduled_for=tomorrow(13))
    r = await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 200, r.text
    done = await flow.get(order["id"])
    assert done["status"] == "refunded" and done["refund_total_kobo"] == order["breakdown"]["total_kobo"]
    await container.orders.release_scheduled({"order_id": order["id"]})  # its timer fires later: no effect
    assert (await flow.get(order["id"]))["status"] == "refunded"


async def test_the_sweep_sends_on_paid_orders_whose_timer_was_lost(flow, client, container):
    waiting = await flow.paid_order(scheduled_for=tomorrow(13))
    late = await flow.paid_order(scheduled_for=tomorrow(13))
    past = datetime.now(UTC) - timedelta(minutes=10)
    await container.repos.orders.update(late["id"], {"release_at": past, "updated_at": past})
    r = await client.post("/internal/jobs/sweep", headers=INTERNAL)
    assert r.status_code == 200 and r.json()["orders_sent_on"] == 1, r.text
    assert (await flow.get(late["id"]))["status"] == "submitted_to_restaurant"
    assert (await flow.get(waiting["id"]))["status"] == "paid"
