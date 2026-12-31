"""A rider without a connection goes on, and meanwhile the order is called off or put under review. What they did reaches us
later: it is refused, and our team hears of it, because somebody has an order that nobody waits for (ADR-0040)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from test_money_fixes import staff_move
from test_rider_steps import at, on_the_way
from test_services_and_parcels import paid_parcel
from test_waybills import accept_leg, book_and_pay, quote, stop
from test_what_stopped import older, out_for_delivery

from conftest import PRINCIPALS, auth


async def refused(client, rider: str, path: str, step: str, **body) -> str:
    """What the rider reads."""
    r = await client.post(f"{path}/{step}", json=body, headers=auth(rider))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "invalid_transition"), r.text
    return r.json()["error"]["message"]


async def heard(flow, client) -> dict:
    """What our team sees, also after the watch has looked again: the order is over, the trouble is not."""
    for _ in range(2):
        await flow.sweep()
    items = (await client.get("/v1/admin/alerts", headers=auth("support"))).json()["items"]
    [alert] = [a for a in items if a["rule"] == "rider_report"]
    return alert


async def with_the_rider(flow, client) -> tuple[str, str, str, str]:
    """An order that its rider has collected, with the customer's code."""
    order_id, rider, path = await on_the_way(flow, client)
    await flow.ready(order_id)
    await flow.collect(order_id, rider)
    return order_id, rider, path, (await flow.codes(order_id))["delivery_code"]


@pytest.mark.parametrize("what", ["food", "parcel"])
async def test_collected_before_it_was_called_off(flow, client, what):
    if what == "food":
        order_id, rider, path = await on_the_way(flow, client)
        await flow.ready(order_id)
    else:
        order_id = (await paid_parcel(client))["id"]
        rider, path = await flow.take(order_id), f"/v1/rider/deliveries/{order_id}"
    assert (await staff_move(client, order_id, "refund_pending")).status_code == 200
    says = await refused(client, rider, path, "pickup", at=at(1))
    assert says == "This order was called off. If you have it with you, keep it: our team will call you"
    alert = await heard(flow, client)
    assert (alert["title"], alert["priority"]) == ("A rider has an order that was stopped", "high")
    assert "says they collected order" in alert["text"] and "which was called off" in alert["text"]
    assert (alert["order_id"], alert["rider"]["id"]) == (order_id, PRINCIPALS[rider].uid)
    await refused(client, rider, path, "pickup", at=at(1))  # tapped again: still one alert
    alert = await heard(flow, client)
    r = await client.post(
        f"/v1/admin/alerts/{alert['id']}", json={"status": "resolved"}, headers=auth("support")
    )
    assert r.status_code == 200, r.text
    await flow.sweep()
    assert "rider_report" not in await flow.alerts()


@pytest.mark.parametrize("to", ["disputed", "refund_pending"])
async def test_delivered_before_it_was_stopped(flow, client, to):
    order_id, rider, path, code = await with_the_rider(flow, client)
    for step in (
        "disputed",
        "refund_pending",
    ):  # the team puts it under review, and then gives the money back
        assert (await staff_move(client, order_id, step)).status_code == 200
        if step == to:
            break
    wrong = f"{(int(code) + 1) % 10000:04d}"
    r = await client.post(f"{path}/deliver", json={"code": wrong, "at": at(1)}, headers=auth(rider))
    assert r.json()["error"]["code"] == "incorrect_code" and "rider_report" not in await flow.alerts()
    says = await refused(client, rider, path, "deliver", code=code, at=at(1))
    assert "Your code is right, and our team will call you" in says and "keep it" in says
    alert = await heard(flow, client)
    assert alert["title"] == "A rider gave the right code for an order that was stopped"
    state = "is under review" if to == "disputed" else "was called off"
    assert f", which {state}. Call them: the customer may have it already." in alert["text"]
    assert alert["priority"] == "urgent"
    assert (await flow.doc(order_id)).delivered_at is None  # our team decides


async def test_the_alert_gets_more_urgent_when_they_deliver_it(flow, client):
    order_id, rider, path = await on_the_way(flow, client)
    await flow.ready(order_id)
    code = (await flow.codes(order_id))["delivery_code"]
    assert (await staff_move(client, order_id, "refund_pending")).status_code == 200
    await refused(client, rider, path, "pickup", at=at(1))
    assert (await heard(flow, client))["priority"] == "high"
    await refused(client, rider, path, "deliver", code=code)
    assert (await heard(flow, client))["priority"] == "urgent"
    await refused(client, rider, path, "pickup", at=at(1))
    assert (await heard(flow, client))["priority"] == "urgent"  # and never less


@pytest.mark.parametrize("step", ["pickup", "in-transit", "deliver"])
async def test_stopped_in_the_same_moment(flow, client, container, monkeypatch, step):
    """Between the look at the order and the step."""
    order_id, rider, path = await on_the_way(flow, client)
    await flow.ready(order_id)
    body = {"code": (await flow.codes(order_id))["delivery_code"]} if step == "deliver" else {}
    if step != "pickup":
        await flow.collect(order_id, rider)
        # `collect` says "on the way" too, which is the step to be tried here
        await container.repos.orders.update(order_id, {"status": "picked_up"})
    real, to = container.orders.transition, "refund_pending" if step == "pickup" else "disputed"

    async def transition(oid, wanted, **more):
        if more["actor_type"] == "rider":
            monkeypatch.setattr(container.orders, "transition", real)
            assert (await staff_move(client, order_id, to)).status_code == 200
        return await real(oid, wanted, **more)

    monkeypatch.setattr(container.orders, "transition", transition)
    says = await refused(client, rider, path, step, **body)
    assert "keep it" in says and "our team will call you" in says
    alert = await heard(flow, client)
    assert alert["priority"] == ("urgent" if step == "deliver" else "high")
    assert str((await flow.doc(order_id)).status) == to


# ------------------------------------------------------------------------------------------ packages between cities


@pytest.mark.parametrize("tapped", ["before", "after"])
async def test_a_package_that_the_recipient_has_when_its_waybill_is_stopped(flow, client, container, tapped):
    order_id, leg_id, rider = await out_for_delivery(client, container)
    path = f"/v1/rider/deliveries/{leg_id}"
    code = (await flow.codes(order_id))["delivery_code"]
    number = (await flow.doc(order_id)).waybill.tracking_code
    await older(container, leg_id, minutes=20)
    if tapped == "before":
        await stop(client, order_id)
        r = await client.post(f"{path}/deliver", json={"code": code, "at": at(1)}, headers=auth(rider))
        assert r.status_code == 200, r.text  # with the right code it is true
        assert (await flow.doc(leg_id)).delivered_at is not None
    else:
        await stop(client, order_id)
        says = await refused(client, rider, path, "deliver", code=f"{(int(code) + 1) % 10000:04d}")
        assert says == "This delivery was stopped. Please bring the package to the hub"
        assert "rider_report" not in await flow.alerts()
        says = await refused(client, rider, path, "deliver", code=code, at=datetime.now(UTC).isoformat())
        assert says.endswith("bring the package to the hub. If they have it already, our team will call you")
    alert = await heard(flow, client)
    assert alert["title"] == "A rider gave the right code for an order that was stopped"
    assert f"the delivery code of waybill {number}, which is under review" in alert["text"]
    assert str((await flow.doc(order_id)).status) == "disputed"


async def test_a_package_that_was_collected_when_its_waybill_was_called_off(flow, client, container):
    order = await book_and_pay(client, await quote(client))
    leg_id = f"{order['id']}-fm"
    rider = await accept_leg(client, container, leg_id)
    await stop(client, order["id"], "refund_pending")
    r = await client.post(f"/v1/rider/deliveries/{leg_id}/pickup", json={"at": at(1)}, headers=auth(rider))
    assert r.status_code == 409 and "our team will call you" in r.json()["error"]["message"], r.text
    alert = await heard(flow, client)
    assert f"collected waybill {order['waybill']['tracking_code']}, which was called off" in alert["text"]
    assert alert["rider"]["id"] == PRINCIPALS[rider].uid
