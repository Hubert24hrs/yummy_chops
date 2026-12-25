"""A server can stop, or a service not answer, between any two steps. Then somebody goes on where it stopped: the event that
comes again, whoever tries again, or the sweep. One order that can't be helped keeps no other one waiting."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import update
from test_group_orders import card, pay, place, three_friends, view
from test_money_fixes import refunds
from test_order_changes import cooking, reported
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
    assert "sweep step failed" in caplog.text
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


async def bring(client, order_id: str, leg_id: str, rider: str) -> None:
    codes = (await client.get(f"/v1/orders/{order_id}/codes", headers=auth("customer"))).json()
    r = await client.post(
        f"/v1/rider/deliveries/{leg_id}/deliver", json={"code": codes["delivery_code"]}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text


async def test_a_rider_is_free_after_bringing_a_waybill_the_team_looks_into(client, container):
    order_id, leg_id, rider = await out_for_delivery(client, container)
    r = await client.post(
        f"/v1/admin/orders/{order_id}/transition",
        json={"to": "disputed", "reason": "The sender says it is the wrong package"},
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    await bring(client, order_id, leg_id, rider)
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
