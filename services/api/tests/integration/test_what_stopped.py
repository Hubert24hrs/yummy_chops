"""A server can stop, or a service not answer, between any two steps. Then somebody goes on where it stopped: the event that
comes again, whoever tries again, or the sweep. One order that can't be helped keeps no other one waiting."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update
from test_group_orders import card, pay, place, three_friends, view
from test_money_fixes import refunds
from test_order_changes import CHAPMAN, cooking, reported, sold_out
from test_refund_journeys import ask, books, decide
from test_stock import DRINK, count
from test_waybills import accept_leg, book_and_pay, hub, quote

from conftest import PRINCIPALS, auth, idem
from gudmeal_api.domain.order_state import OrderStatus as S
from gudmeal_api.errors import PaymentProviderError
from gudmeal_api.ledger.tables import PaymentRecord

LAGOS_HUB, ENUGU_HUB = "lagos-lekki", "enugu-independence"


async def abandoned_checkout(flow, client) -> str:
    """Somebody went to the payment page and never came back; their time to pay is over."""
    order_id = (await flow.order("customer2"))["id"]
    r = await client.post(f"/v1/orders/{order_id}/checkout", json={}, headers={**auth("customer2"), **idem()})
    assert r.status_code == 200, r.text
    await flow.later(order_id, minutes=40)
    return order_id


async def lost_question(flow, client) -> str:
    """Something is sold out, nobody answered, and the timer got lost."""
    order_id = await cooking(flow)
    await reported(client, order_id)
    await flow.later(order_id, minutes=15)
    return order_id


async def older(container, order_id: str, **by) -> None:
    """Everything that happened to it happened this much earlier."""
    order = await container.repos.orders.get(order_id)
    back = timedelta(**by)
    await container.repos.orders.update(
        order_id, {k: v - back for k, v in order.model_dump().items() if isinstance(v, datetime)}
    )


def fails_once(monkeypatch, owner, name: str) -> list:
    """The first call of this step goes wrong, as when the database does not answer. Returns its calls."""
    real, calls = getattr(owner, name), []

    async def step(*args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            raise ConnectionError("503 unavailable")
        return await real(*args, **kwargs)

    monkeypatch.setattr(owner, name, step)
    return calls


# ============================================================================ the sweep


@pytest.mark.parametrize("trouble", ["does not answer", "is switched off"])
async def test_a_payment_company_in_trouble_keeps_nobody_waiting(
    flow, client, container, monkeypatch, trouble
):
    question, unpaid = await lost_question(flow, client), await abandoned_checkout(flow, client)
    if trouble == "does not answer":

        async def down(reference: str):
            raise PaymentProviderError("The payment company did not answer")

        monkeypatch.setattr(container.sandbox, "verify", down)
    else:
        async with container.db.transaction() as s:
            await s.execute(
                update(PaymentRecord).where(PaymentRecord.order_id == unpaid).values(provider="flutterwave")
            )
    assert (await flow.sweep())["steps_failed"] == 0
    assert (await flow.get(question))["changes"][0]["state"] == "removed"
    # Nobody can say whether they paid, so the order stays open for a day; then it ends without an answer.
    assert (await flow.get(unpaid, "customer2"))["status"] == "pending_payment"
    await flow.later(unpaid, hours=24)
    await flow.sweep()
    assert (await flow.get(unpaid, "customer2"))["status"] == "cancelled"


async def test_a_step_that_fails_is_on_the_log_and_the_others_are_done(
    flow, client, container, monkeypatch, caplog
):
    question = await lost_question(flow, client)
    fails_once(monkeypatch, container.orders, "repair_lost_events")
    done = await flow.sweep()
    assert done["steps_failed"] == 1 and done["changes_finished"] == 1
    assert "job step failed" in caplog.text
    assert (await flow.get(question))["changes"][0]["state"] == "removed"
    assert (await flow.sweep())["steps_failed"] == 0


async def test_an_unpaid_group_order_ends_although_its_timer_was_lost(flow, client, container):
    """One friend paid, the others never did: the order ends, and the friend gets it back."""
    g = await three_friends(client)
    order_id = (await place(client, g["id"]))["order"]["id"]
    await card(client, await pay(client, g["id"], "customer2"))
    await flow.later(order_id, hours=30)
    await flow.sweep()
    assert (await flow.get(order_id))["status"] == "cancelled"
    assert (await view(client, g["id"], "customer2"))["status"] == "cancelled"
    assert [r.status for r in await refunds(container, order_id)] == ["succeeded"]


@pytest.mark.parametrize("fulfillment", ["delivery", "pickup"])
async def test_a_paid_order_always_gets_its_codes(flow, client, container, monkeypatch, fulfillment):
    """Without them it could never be handed over."""
    order_id = (await flow.order(fulfillment=fulfillment))["id"]
    r = await client.post(f"/v1/orders/{order_id}/checkout", json={}, headers={**auth("customer"), **idem()})
    fails_once(monkeypatch, container.orders, "issue_codes")
    try:
        await client.post(f"/v1/dev/sandbox-checkout/{r.json()['reference']}/complete?outcome=success")
    except ConnectionError:
        pass
    await flow.later(order_id, minutes=6)
    await flow.sweep()
    assert (await flow.get(order_id))["status"] == "submitted_to_restaurant"
    codes = await flow.codes(order_id)
    assert codes["delivery_code"] and codes["pickup_code"]


# ============================================================================ packages between cities


async def on_the_road(client, **booking) -> tuple[str, str]:
    """A waybill on its way to the other city: its order and its tracking number."""
    order = await book_and_pay(client, await quote(client, **booking))
    code = order["waybill"]["tracking_code"]
    await hub(client, "receive", {"hub_id": LAGOS_HUB, "tracking_code": code})
    await hub(client, "depart", {"hub_id": LAGOS_HUB, "tracking_codes": [code], "trip_reference": "LE-1"})
    return order["id"], code


def loses(monkeypatch, container, topic: str) -> None:
    """The news of this step never arrives anywhere."""
    really = container.emitter.bus.publish

    async def publish(which, payload):
        if which != topic:
            await really(which, payload)

    monkeypatch.setattr(container.emitter.bus, "publish", publish)


async def test_the_count_of_the_shop_goes_down_although_the_news_got_lost(
    flow, client, container, monkeypatch
):
    assert (await count(client, 5)).status_code == 200
    with monkeypatch.context() as m:
        loses(m, container, "order.submitted_to_restaurant")
        order = await flow.paid_order(lines=[{"item_id": DRINK, "quantity": 2, "selections": []}])
    assert (await container.repos.items.get(DRINK)).stock_left == 5
    await flow.accept(order["id"])
    assert (await container.repos.items.get(DRINK)).stock_left == 3
    assert (await flow.doc(order["id"])).stock_taken == {DRINK: 2}


async def test_shop_and_rider_are_paid_although_everything_went_back(flow, client, container, monkeypatch):
    """`order.completed` got lost, and before the sweep the customer complained and got it all back. Who did the work is
    paid, and we bear it."""
    order = await flow.paid_order()
    with monkeypatch.context() as m:
        loses(m, container, "order.completed")
        await flow.deliver(order["id"])
    assert (await flow.doc(order["id"])).settled_at is None
    r = await ask(
        client, order["id"], reason_code="damaged", refund_amount_kobo=order["breakdown"]["total_kobo"]
    )
    assert r.status_code == 200, r.text
    [row] = await refunds(container, order["id"])
    assert (await decide(client, row.id)).json()["status"] == "succeeded"
    doc, now = await flow.doc(order["id"]), await books(client)
    assert (doc.status, doc.settled_at is None) == (S.REFUNDED, False)
    assert now.get("liability:customer_funds", 0) == 0
    assert now[f"liability:rider:{doc.rider_id}"] == doc.settlement.rider_pay_kobo > 0


# ------------------------------------------------------------------------------------------- an answer that got lost
async def test_a_second_tap_is_not_a_mistake(flow, client):
    """On a weak connection the step is done, its answer never comes, and people tap again."""
    shop = "/v1/partner/restaurants/r-jollof-junction/orders"

    async def twice(who: str, url: str, body: dict) -> None:
        first, second = [await client.post(url, json=body, headers=auth(who)) for _ in range(2)]
        assert (first.status_code, second.status_code) == (200, 200), second.text
        assert first.json()["id"] == second.json()["id"]

    one, two, three = [(await flow.paid_order())["id"] for _ in range(3)]
    await twice("kitchen", f"{shop}/{one}/accept", {"prep_minutes": 10})
    await twice("kitchen", f"{shop}/{two}/reject", {"reason": "We are too busy"})
    team = f"/v1/admin/orders/{three}/transition"
    await twice("ops", team, {"to": "refund_pending", "reason": "The customer called"})
    # Somebody else, or another reason, is another step.
    for who, url, body in (
        ("owner", f"{shop}/{one}/accept", {"prep_minutes": 20}),
        ("kitchen", f"{shop}/{two}/reject", {"reason": "No power"}),
        ("ops", team, {"to": "refund_pending", "reason": "They were charged twice"}),
    ):
        r = await client.post(url, json=body, headers=auth(who))
        assert r.status_code == 409, r.text


async def test_the_pickup_is_booked_although_the_first_try_failed(client, container, monkeypatch):
    calls = fails_once(monkeypatch, container.waybills, "_start_leg")
    order_id = (await book_and_pay(client, await quote(client)))["id"]
    assert len(calls) == 1 and await container.repos.orders.get(f"{order_id}-fm") is None
    await container.handlers.dispatch("waybill.paid", {"order_id": order_id})  # it is delivered again
    leg = await container.repos.orders.get(f"{order_id}-fm")
    assert leg is not None and leg.status == S.READY_FOR_PICKUP
    booked = [n for n in container.notifier.sent if n.title == "Pickup booked"]
    assert len(booked) == 1


@pytest.mark.parametrize("first_mile", ["pickup", "dropoff"])
async def test_a_paid_waybill_whose_event_was_lost_goes_on(flow, client, container, monkeypatch, first_mile):
    real = container.bus.publish

    async def loses(topic, payload):
        if topic == "waybill.paid":
            raise ConnectionError("deadline exceeded")
        await real(topic, payload)

    monkeypatch.setattr(container.bus, "publish", loses)
    order_id = (await book_and_pay(client, await quote(client, first_mile=first_mile)))["id"]
    monkeypatch.setattr(container.bus, "publish", real)
    assert (await container.orders.get(order_id)).waybill.stage is None
    await older(container, order_id, hours=1)
    assert (await flow.sweep())["waybills_moved_on"] == 1
    now = await container.orders.get(order_id)
    assert now.waybill.stage == ("pickup_scheduled" if first_mile == "pickup" else "awaiting_dropoff")
    assert (now.waybill.first_mile_order_id is not None) == (first_mile == "pickup")
    await older(container, order_id, hours=1)
    assert (await flow.sweep())["waybills_moved_on"] == 0


async def test_a_rider_job_that_was_made_and_not_sent_out_goes_on(flow, client, container, monkeypatch):
    """The server stopped between making the job and looking for a rider."""
    real = container.orders.transition

    async def stops(order_id, to, **kwargs):
        if order_id.endswith("-fm") and to == S.READY_FOR_PICKUP:
            raise ConnectionError("503 unavailable")
        return await real(order_id, to, **kwargs)

    monkeypatch.setattr(container.orders, "transition", stops)
    order_id = (await book_and_pay(client, await quote(client)))["id"]
    monkeypatch.setattr(container.orders, "transition", real)
    leg_id = f"{order_id}-fm"
    assert (await container.repos.orders.get(leg_id)).status == S.DRAFT
    await older(container, order_id, hours=1)
    await flow.sweep()
    assert (await container.repos.orders.get(leg_id)).status in (S.READY_FOR_PICKUP, S.RIDER_ASSIGNED)
    codes = [await container.repos.store.get(container.repos.codes_path(x)) for x in (order_id, leg_id)]
    assert codes[0]["delivery_code"] == codes[1]["delivery_code"]


@pytest.mark.parametrize("last_mile", ["door", "collect"])
async def test_the_hub_can_scan_again_after_an_error(client, container, monkeypatch, last_mile):
    order_id, code = await on_the_road(client, last_mile=last_mile)
    body = {"hub_id": ENUGU_HUB, "tracking_code": code}
    fails_once(monkeypatch, container.waybills, "_start_leg" if last_mile == "door" else "_ready_to_collect")
    with pytest.raises(ConnectionError):
        await client.post("/v1/admin/waybills/arrive", json=body, headers=auth("hub"))
    assert (await container.orders.get(order_id)).waybill.stage == "at_destination_hub"
    await hub(client, "arrive", body)
    w = (await container.orders.get(order_id)).waybill
    if last_mile == "door":
        assert w.last_mile_order_id == f"{order_id}-lm"
    else:
        assert w.stage == "ready_for_collection"
    r = await client.post("/v1/admin/waybills/arrive", json=body, headers=auth("hub"))
    assert r.status_code == 409, r.text  # nothing is left to do


async def out_for_delivery(client, container) -> tuple[str, str, str]:
    order_id, code = await on_the_road(client)
    await hub(client, "arrive", {"hub_id": ENUGU_HUB, "tracking_code": code})
    leg_id = f"{order_id}-lm"
    rider = await accept_leg(client, container, leg_id)
    r = await client.post(f"/v1/rider/deliveries/{leg_id}/pickup", headers=auth(rider))
    assert r.status_code == 200, r.text
    return order_id, leg_id, rider


async def bring(client, order_id: str, leg_id: str, rider: str, **more) -> None:
    codes = (await client.get(f"/v1/orders/{order_id}/codes", headers=auth("customer"))).json()
    r = await client.post(
        f"/v1/rider/deliveries/{leg_id}/deliver",
        json={"code": codes["delivery_code"], **more},
        headers=auth(rider),
    )
    assert r.status_code == 200, r.text


async def test_a_rider_is_free_after_bringing_a_waybill_the_team_looks_into(client, container):
    """They handed it over without a connection, and before it reached us the team stopped the waybill."""
    order_id, leg_id, rider = await out_for_delivery(client, container)
    at_the_door = datetime.now(UTC).isoformat()
    r = await client.post(
        f"/v1/admin/orders/{order_id}/transition",
        json={"to": "disputed", "reason": "The sender says it is the wrong package"},
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    await bring(client, order_id, leg_id, rider, at=at_the_door)
    leg, parent = await container.orders.get(leg_id), await container.orders.get(order_id)
    assert (leg.status, leg.settled_at is not None) == (S.COMPLETED, True)
    assert (await container.repos.riders.get(PRINCIPALS[rider].uid)).active_order_ids == []
    # The waybill stays with the team, and says that it has arrived.
    assert parent.status == S.DISPUTED and parent.waybill.stage == "delivered" and parent.delivered_at


async def test_a_delivery_that_is_told_twice_frees_the_rider(flow, client, container, monkeypatch):
    """The first time, the step after it went wrong."""
    order_id, leg_id, rider = await out_for_delivery(client, container)
    real, calls = container.dispatch.on_order_delivered, []

    async def freed(payload):
        calls.append(payload)
        if len(calls) == 1:
            raise ConnectionError("503 unavailable")
        await real(payload)

    handlers = container.handlers._handlers["order.delivered"]
    monkeypatch.setitem(
        container.handlers._handlers, "order.delivered", [freed if h == real else h for h in handlers]
    )
    await bring(client, order_id, leg_id, rider)
    for oid in (leg_id, order_id):
        await flow.later(oid, minutes=10)
    await flow.sweep()
    assert (await container.orders.get(leg_id)).status == S.COMPLETED
    assert (await container.orders.get(order_id)).status == S.COMPLETED
    assert (await container.repos.riders.get(PRINCIPALS[rider].uid)).active_order_ids == []


async def test_what_is_sold_out_leaves_the_menu_also_when_the_first_try_ended_before(
    flow, client, container, monkeypatch
):
    order_id = await cooking(flow)
    off = fails_once(monkeypatch, container.changes, "_off_the_menu")
    more = {"id": "0123456789abcdef", "sold_out": True}
    with pytest.raises(ConnectionError):
        await sold_out(client, order_id, **more)
    assert (await container.repos.items.get(CHAPMAN)).is_available
    r = await sold_out(client, order_id, **more)
    assert r.status_code == 200 and len(r.json()["changes"]) == 1 and len(off) == 2
    assert not (await container.repos.items.get(CHAPMAN)).is_available
    await container.repos.items.update(CHAPMAN, {"is_available": True, "sold_out_until": None})
