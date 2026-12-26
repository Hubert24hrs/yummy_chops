"""A waybill's step that ended half-way goes on where it stopped, and the customer hears of it once. One that our team stops
or completes leaves no rider busy for ever."""

from __future__ import annotations

import pytest
from test_customers_and_team import block
from test_services_and_parcels import PICKUP, parcel_quote
from test_waybills import ABUJA_RECIPIENT, SENDER, book_and_pay, hub, quote, stop
from test_what_stopped import ENUGU_HUB, LAGOS_HUB, fails_once, older, on_the_road, out_for_delivery

from conftest import PRINCIPALS, auth, idem
from gudmeal_api.domain.order_state import OrderStatus as S


async def scan(client, what: str, code: str, at: str = LAGOS_HUB):
    if what == "depart":
        body = {"hub_id": at, "tracking_codes": [code], "trip_reference": "LE-1"}
    else:
        body = {"hub_id": at, "tracking_code": code}
    return await client.post(f"/v1/admin/waybills/{what}", json=body, headers=auth("hub"))


# ------------------------------------------------------------------------------------------ our own steps
@pytest.mark.parametrize("stops_at", ["_notify", "_milestone"])
async def test_the_sender_hears_where_to_take_it(flow, client, container, monkeypatch, stops_at):
    with monkeypatch.context() as m:
        fails_once(m, container.waybills, stops_at)
        order = await book_and_pay(client, await quote(client, first_mile="dropoff"))
    assert (await flow.doc(order["id"])).waybill.stage is None
    for _ in range(2):  # the event comes again
        await container.handlers.dispatch("waybill.paid", {"order_id": order["id"]})
    assert (await flow.doc(order["id"])).waybill.stage == "awaiting_dropoff"
    assert flow.told("customer").count("Drop off your package") == 1


@pytest.mark.parametrize("stops_at", ["_notify", "network"])
async def test_the_recipient_can_collect_it(flow, client, container, monkeypatch, stops_at):
    _, code = await on_the_road(
        client, destination_city="abuja", last_mile="collect", recipient=ABUJA_RECIPIENT
    )
    with monkeypatch.context() as m:
        if stops_at == "network":  # it is read for the scan itself, and again for the news
            real, calls = container.waybills.network, []

            async def network():
                calls.append(1)
                if len(calls) == 2:
                    raise ConnectionError("503 unavailable")
                return await real()

            m.setattr(container.waybills, "network", network)
        else:
            fails_once(m, container.waybills, "_notify")
        with pytest.raises(ConnectionError):
            await scan(client, "arrive", code, "abuja-utako")
    r = await scan(client, "arrive", code, "abuja-utako")
    assert r.status_code == 200 and r.json()["stage"] == "ready_for_collection", r.text
    assert flow.told("customer").count("Ready for collection") == 1
    assert (await scan(client, "arrive", code, "abuja-utako")).status_code == 409  # nothing is left to do


# ------------------------------------------------------------------------------------------ the hub's steps
async def test_the_hub_scans_again_and_the_customer_hears_of_it(flow, client, container, monkeypatch):
    order = await book_and_pay(client, await quote(client, first_mile="dropoff"))
    code = order["waybill"]["tracking_code"]
    for what, news in (("receive", "At the hub"), ("depart", "On the way")):
        with monkeypatch.context() as m:
            fails_once(m, container.waybills, "_notify")
            with pytest.raises(ConnectionError):
                await scan(client, what, code)
        assert news not in flow.told("customer")
        for _ in range(2):
            r = await scan(client, what, code)
            if what == "receive":
                assert r.status_code == 409, r.text  # it is in already
            else:
                assert r.json()["departed"] == [] and len(r.json()["skipped"]) == 1, r.text
        assert flow.told("customer").count(news) == 1


async def test_a_package_that_is_stopped_while_it_is_loaded(flow, client, container, monkeypatch):
    order = await book_and_pay(client, await quote(client, first_mile="dropoff"))
    code = order["waybill"]["tracking_code"]
    assert (await scan(client, "receive", code)).status_code == 200
    real = container.waybills._milestone

    async def milestone(order_id, stage, **more):
        if stage == "departed":
            await stop(client, order_id)
        return await real(order_id, stage, **more)

    monkeypatch.setattr(container.waybills, "_milestone", milestone)
    r = (await scan(client, "depart", code)).json()
    assert r["departed"] == []
    assert r["skipped"] == [
        {"tracking_code": code, "reason": "Stopped. Keep it here until our support team has decided"}
    ]
    assert (await flow.doc(order["id"])).waybill.stage == "at_origin_hub"
    assert "On the way" not in flow.told("customer")


async def test_a_package_that_comes_back_is_scanned_again(flow, client, container, monkeypatch):
    order_id, leg_id, _ = await out_for_delivery(client, container)
    code = (await flow.doc(order_id)).waybill.tracking_code
    await stop(client, order_id)
    with monkeypatch.context() as m:
        fails_once(m, container.waybills, "_milestone")
        with pytest.raises(ConnectionError):
            await scan(client, "arrive", code, ENUGU_HUB)
    assert (await flow.doc(leg_id)).back_at_hub
    for _ in range(2):
        r = await scan(client, "arrive", code, ENUGU_HUB)
        assert r.status_code == 200 and "Keep it here" in r.json()["label"], r.text
    assert (await flow.doc(order_id)).waybill.stage == "at_destination_hub"
    assert flow.told("customer").count("Your package is at the hub") == 1


# ------------------------------------------------------------------------------------------ our team completes it
async def test_a_rider_whose_stopped_waybill_is_completed_is_free_again(flow, client, container):
    order_id, leg_id, rider = await out_for_delivery(client, container)
    code = (await flow.doc(order_id)).waybill.tracking_code
    await stop(client, order_id)
    r = await client.post(
        f"/v1/admin/orders/{order_id}/transition",
        json={
            "to": "completed",
            "reason": "They have it now",
            "confirmation": {"kind": "called_customer", "note": "The recipient has the package"},
        },
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    leg = await flow.doc(leg_id)
    assert leg.delivered_at is not None and leg.status in (S.DELIVERED, S.COMPLETED)
    assert (await container.repos.riders.get(PRINCIPALS[rider].uid)).active_order_ids == []
    seen = (await client.get(f"/v1/track/{code}")).json()
    assert (seen["stage"], seen["delivered"]) == ("delivered", True)
    await older(container, leg_id, minutes=10)
    await flow.sweep()
    leg = await flow.doc(leg_id)
    assert leg.status == S.COMPLETED and leg.settled_at is not None  # and the ride is paid
    assert [m.stage for m in (await flow.doc(order_id)).waybill.milestones].count("delivered") == 1


async def test_a_package_at_the_hub_that_our_team_completes(flow, client, container):
    order_id, code = await on_the_road(
        client, destination_city="abuja", last_mile="collect", recipient=ABUJA_RECIPIENT
    )
    await hub(client, "arrive", {"hub_id": "abuja-utako", "tracking_code": code})
    await stop(client, order_id)
    r = await client.post(
        f"/v1/admin/orders/{order_id}/transition",
        json={
            "to": "completed",
            "reason": "Collected with an ID card",
            "confirmation": {"kind": "called_customer", "note": "She has it"},
        },
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    assert (await client.get(f"/v1/track/{code}")).json()["stage"] == "delivered"


# ------------------------------------------------------------------------------------------ who may send
@pytest.mark.parametrize("who", ["customer2", "customer3"])
@pytest.mark.parametrize("what", ["parcels", "waybills"])
async def test_the_number_of_a_blocked_sender(flow, client, who, what):
    """Also from an account that has a number of its own (customer3)."""
    await flow.order()
    assert (await block(client, PRINCIPALS["customer"].uid, True)).status_code == 200
    number = {"phone": "08011111111"}
    if what == "parcels":
        asked = await parcel_quote(client, who, pickup={**PICKUP, **number})
    else:
        asked = await quote(client, who=who, sender={**SENDER, **number})
    r = await client.post(f"/v1/{what}", json={"quote_id": asked["id"]}, headers={**auth(who), **idem()})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "account_blocked"), r.text
