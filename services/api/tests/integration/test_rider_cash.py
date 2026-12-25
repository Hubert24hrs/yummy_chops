"""How much of the company's cash one rider can end up carrying (audit of 24 December 2026).

The limit used to look only at cash already in the rider's pocket: a rider at the limit less one naira could take any
number of further pay-on-delivery jobs, because what those jobs would bring in was not counted."""

from __future__ import annotations

import pytest

from conftest import PRINCIPALS, auth, idem

RIDER = "demo-rider-1"
PHARMACY = "p-carefirst"
PHARMACY_LINES = [{"item_id": "cf-vitamin-c-20", "quantity": 2}]


@pytest.fixture
async def one_rider(container):
    """Everyone may pay on delivery, and one rider is on the road."""
    container.cash.min_completed_orders = 0
    for r in await container.repos.riders.find():
        await container.repos.riders.update(r.uid, {"is_online": r.uid == RIDER})


async def cash_order(flow, client, who: str, **kw) -> dict:
    order = await flow.order(who, **kw)
    r = await client.post(
        f"/v1/orders/{order['id']}/checkout", json={"provider": "cash"}, headers={**auth(who), **idem()}
    )
    assert r.status_code == 200, r.text
    return order


async def accept(client, order: dict) -> None:
    r = await client.post(
        f"/v1/partner/restaurants/r-jollof-junction/orders/{order['id']}/accept",
        json={"prep_minutes": 10},
        headers=auth("kitchen"),
    )
    assert r.status_code == 200, r.text


async def offers_for(container, order: dict) -> list:
    found = await container.repos.assignments.find(where=[("order_id", "==", order["id"])])
    return [a for a in found if a.status == "offered"]


def rider_name(uid: str) -> str:
    return next(n for n, p in PRINCIPALS.items() if p.uid == uid)


async def test_cash_still_to_be_collected_counts_towards_the_limit(flow, client, container, one_rider):
    first = await cash_order(flow, client, "customer")
    second = await cash_order(flow, client, "customer3")
    one, two = first["breakdown"]["total_kobo"], second["breakdown"]["total_kobo"]
    container.dispatch.cash_limit = one + two - 1  # room for either, not for both

    await accept(client, first)
    [offer] = await offers_for(container, first)
    await accept(client, second)
    assert await offers_for(container, second) == []  # their open offer already promises them the first cash

    r = await client.post(f"/v1/rider/offers/{offer.id}/accept", headers=auth(rider_name(RIDER)))
    assert r.status_code == 200, r.text
    await container.dispatch.retry({"order_id": second["id"]})
    assert await offers_for(container, second) == []  # and now they are on their way to collect it

    # A job that is already paid brings no cash: it is offered as usual.
    paid = await flow.paid_order("customer3")
    await accept(client, paid)
    assert len(await offers_for(container, paid)) == 1

    container.dispatch.cash_limit = one + two
    await container.dispatch.handle_offer_timeout(
        {"assignment_id": (await offers_for(container, paid))[0].id}
    )
    await container.dispatch.retry({"order_id": second["id"]})
    assert len(await offers_for(container, second)) == 1


async def test_accepting_checks_the_limit_again(flow, client, container, one_rider):
    """Two offers can reach a rider before either is answered, or cash can be recorded in between."""
    first = await cash_order(flow, client, "customer")
    second = await cash_order(flow, client, "customer3")
    await accept(client, first)
    await accept(client, second)
    [a], [b] = await offers_for(container, first), await offers_for(container, second)
    container.dispatch.cash_limit = first["breakdown"]["total_kobo"] + second["breakdown"]["total_kobo"] - 1
    who = auth(rider_name(RIDER))
    assert (await client.post(f"/v1/rider/offers/{a.id}/accept", headers=who)).status_code == 200
    r = await client.post(f"/v1/rider/offers/{b.id}/accept", headers=who)
    assert r.status_code == 409, r.text
    assert "in cash" in r.json()["error"]["message"]
    assert (await container.repos.orders.get(second["id"])).rider_id is None


async def test_a_cart_no_rider_could_carry_is_not_sold_as_pay_on_delivery(flow, client, container, one_rider):
    """Each order passed the limit per order, but one rider brings the whole cart: it was cooked, and nobody could be
    offered it."""
    meal = await flow.order()
    pills = await flow.order(restaurant_id=PHARMACY, lines=PHARMACY_LINES)
    total = meal["breakdown"]["total_kobo"] + pills["breakdown"]["total_kobo"]
    container.cash.rider_cash_limit_kobo = total - 1
    body = {"order_ids": [meal["id"], pills["id"]], "provider": "cash"}
    r = await client.post("/v1/checkouts", json=body, headers={**auth("customer"), **idem()})
    assert r.status_code == 422, r.text
    assert "together" in r.json()["error"]["message"]
    for o in (meal, pills):
        assert (await flow.get(o["id"]))["status"] in ("draft", "pending_payment")

    container.cash.rider_cash_limit_kobo = total
    r = await client.post("/v1/checkouts", json=body, headers={**auth("customer"), **idem()})
    assert r.status_code == 200, r.text


async def test_a_single_order_above_the_riders_limit_is_not_sold_as_pay_on_delivery(
    flow, client, container, one_rider
):
    """RIDER_CASH_LIMIT_KOBO set below PAY_ON_DELIVERY_MAX_KOBO."""
    order = await flow.order()
    container.cash.rider_cash_limit_kobo = order["breakdown"]["total_kobo"] - 1
    r = await client.post(
        f"/v1/orders/{order['id']}/checkout",
        json={"provider": "cash"},
        headers={**auth("customer"), **idem()},
    )
    assert r.status_code == 422, r.text
