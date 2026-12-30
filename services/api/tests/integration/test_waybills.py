"""Interstate waybill end to end: quotes, booking, rider legs, hubs, collection, tracking, ledger, cancellations."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

import pytest
from test_chargebacks import bank_takes
from test_money_fixes import FakePaystack, paystack_event, refunds, use_paystack
from test_refund_attempts import refuses, retry
from test_refund_journeys import decide

from conftest import PRINCIPALS, auth, idem
from gudmeal_api.ledger import ledger as postings
from gudmeal_api.services.carriers import CarrierPayoutInput
from gudmeal_api.services.dispatch import coarse_cell

RIDERS = {f"demo-rider-{n}": f"rider{n}" for n in range(1, 7)}
SENDER = {
    "name": "Ada Obi",
    "phone": "+2348022222222",
    "line1": "5 Bisola Durosinmi-Etti Drive",
    "area": "Lekki Phase 1",
    "location": {"lat": 6.4410, "lng": 3.4600},
}
ENUGU_RECIPIENT = {
    "name": "Chika Eze",
    "phone": "+2348066666666",
    "line1": "21 Nike Lake Road",
    "area": "Independence Layout",
    "location": {"lat": 6.4473, "lng": 7.5214},
}
ABUJA_RECIPIENT = {"name": "Musa Bello", "phone": "+2348077777777"}
LAST_HUB = "enugu-independence"
ENUGU_SENDER = {
    "name": "Obinna Okeke",
    "phone": "+2348088888888",
    "line1": "3 Ogui Road",
    "area": "Ogui",
    "location": {"lat": 6.4420, "lng": 7.4980},
}


async def ledger(client) -> dict[str, int]:
    data = (await client.get("/v1/admin/ledger", headers=auth("finance"))).json()
    assert data["trial_balance"]["debits_kobo"] == data["trial_balance"]["credits_kobo"]
    return {a["account"]: a["balance_kobo"] for a in data["accounts"]}


async def quote(client, who: str = "customer", expect: int = 201, **body) -> dict:
    payload = {
        "origin_city": "lagos",
        "destination_city": "enugu",
        "first_mile": "pickup",
        "last_mile": "door",
        "sender": SENDER,
        "recipient": ENUGU_RECIPIENT,
        "size": "small",
        "weight_kg": 3.2,
        "category": "clothing",
        "description": "Two ankara dresses",
        **body,
    }
    r = await client.post("/v1/waybills/quotes", json=payload, headers=auth(who))
    assert r.status_code == expect, r.text
    return r.json()


async def book(client, q: dict, who: str = "customer") -> dict:
    r = await client.post(
        "/v1/waybills", json={"quote_id": q["id"], "channel": "web"}, headers={**auth(who), **idem()}
    )
    assert r.status_code == 201, r.text
    return r.json()


async def book_and_pay(client, q: dict, who: str = "customer") -> dict:
    order = await book(client, q, who)
    r = await client.post(f"/v1/orders/{order['id']}/checkout", json={}, headers={**auth(who), **idem()})
    assert r.status_code == 200, r.text
    await client.post(f"/v1/dev/sandbox-checkout/{r.json()['reference']}/complete?outcome=success")
    return (await client.get(f"/v1/orders/{order['id']}", headers=auth(who))).json()


async def accept_leg(client, container, leg_id: str) -> str:
    offers = await container.repos.assignments.find(where=[("order_id", "==", leg_id)])
    offer = next(o for o in offers if o.status == "offered")
    rider = RIDERS[offer.rider_id]
    r = await client.post(f"/v1/rider/offers/{offer.id}/accept", headers=auth(rider))
    assert r.status_code == 200, r.text
    return rider


async def hub(client, action: str, body: dict, who: str = "hub", expect: int = 200) -> dict:
    r = await client.post(f"/v1/admin/waybills/{action}", json=body, headers=auth(who))
    assert r.status_code == expect, r.text
    return r.json()


# ------------------------------------------------------------------------------------------- catalogue
async def test_origins_and_destinations(client):
    origins = (await client.get("/v1/waybill/origins")).json()
    assert [(o["id"], o["home_pickup"]) for o in origins] == [("enugu", True), ("lagos", True)]
    assert {h["id"] for h in origins[1]["dropoff_hubs"]} == {"lagos-ikeja", "lagos-lekki"}

    dest = (await client.get("/v1/waybill/destinations?origin=lagos")).json()
    by_city = {d["city"]: d for d in dest["destinations"]}
    assert set(by_city) == {"enugu", "abuja", "port-harcourt"}
    assert by_city["enugu"]["door_delivery"] and not by_city["abuja"]["door_delivery"]
    assert by_city["abuja"]["transit_days"] == [1, 2] and by_city["abuja"]["from_kobo"] > 0
    assert [h["id"] for h in by_city["abuja"]["collection_hubs"]] == ["abuja-utako"]
    assert by_city["enugu"]["carrier"] == "Sample Carrier East"
    assert (await client.get("/v1/waybill/destinations?origin=abuja")).status_code == 404


async def test_quote_validation(client):
    async def rejected(status: int, **body) -> str:
        return (await quote(client, expect=status, **body))["error"]["message"]

    assert "same city" in await rejected(422, destination_city="lagos")
    assert "route" in await rejected(409, origin_city="abuja", destination_city="lagos")
    assert "Door delivery isn't available in Abuja" in await rejected(422, destination_city="abuja")
    assert "up to 5 kg" in await rejected(422, weight_kg=7)
    assert "pickup address" in await rejected(422, sender={"name": "Ada Obi", "phone": "+2348022222222"})
    # Eleven digits are an own number, ten are a slip: nobody could call it.
    assert "recipient's phone" in await rejected(422, recipient={**ENUGU_RECIPIENT, "phone": "0806666666"})
    far = {**SENDER, "location": {"lat": 7.40, "lng": 3.90}}  # Ibadan: outside our Lagos zones
    assert "outside our Lagos delivery area" in await rejected(409, sender=far)
    assert "collection point" in await rejected(
        422,
        destination_city="abuja",
        last_mile="collect",
        recipient=ABUJA_RECIPIENT,
        destination_hub_id="lagos-lekki",
    )


# --------------------------------------------------------------------------------------- door to door
async def test_door_to_door_waybill_with_riders_hubs_and_ledger(client, container):
    q = await quote(client)
    b = q["breakdown"]
    assert "settlement" not in q and q["details"]["origin_hub_id"] == "lagos-lekki"
    assert b["linehaul_fee_kobo"] == 510_000 and b["pickup_fee_kobo"] > 0 and b["delivery_fee_kobo"] > 0
    assert b["total_kobo"] == (
        b["linehaul_fee_kobo"]
        + b["pickup_fee_kobo"]
        + b["delivery_fee_kobo"]
        + b["service_fee_kobo"]
        + b["vat_kobo"]
    )
    assert q["eta_text"]

    order = await book_and_pay(client, q)
    w = order["waybill"]
    code = w["tracking_code"]
    assert re.fullmatch(r"YCW[2-9A-HJ-NP-Z]{8}", code)
    assert order["vertical"] == "waybill" and order["status"] == "paid" and w["stage"] == "pickup_scheduled"
    assert order["progress"]["label"] == "Rider pickup booked" and order["progress"]["total_steps"] == 5
    leg_id = w["first_mile_order_id"]
    leg = await container.repos.orders.get(leg_id)
    assert (
        leg.leg_kind == "first_mile"
        and leg.status == "ready_for_pickup"
        and leg.payment.provider == "internal"
    )
    mine = (await client.get("/v1/orders", headers=auth("customer"))).json()
    assert [o["id"] for o in mine] == [order["id"]]  # rider jobs are internal
    [offer] = await container.repos.assignments.find(where=[("order_id", "==", leg_id)])
    assert offer.pickup == coarse_cell(leg.restaurant_location) != leg.restaurant_location  # someone's home

    rider = await accept_leg(client, container, leg_id)
    rider_view = (await client.get(f"/v1/orders/{leg_id}", headers=auth(rider))).json()
    assert rider_view["leg_kind"] == "first_mile" and rider_view["hub_handover"] is True
    assert rider_view["parcel"]["dropoff"]["name"].startswith("Yummy Chops Hub, Lekki")
    assert (
        await client.post(f"/v1/rider/deliveries/{leg_id}/pickup", headers=auth(rider))
    ).status_code == 200
    assert (await client.get(f"/v1/orders/{order['id']}", headers=auth("customer"))).json()["waybill"][
        "stage"
    ] == "picked_up"
    r = await client.post(
        f"/v1/rider/deliveries/{leg_id}/deliver", json={"code": "1234"}, headers=auth(rider)
    )
    assert r.status_code == 409 and "hub staff" in r.json()["error"]["message"]
    r = await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 409 and "contact support" in r.json()["error"]["message"]

    board = (await client.get("/v1/admin/hubs/lagos-lekki/board", headers=auth("hub"))).json()
    assert [x["tracking_code"] for x in board["expected"]] == [code]
    assert board["expected"][0]["recipient"]["name"] == "Chika Eze" and "total_kobo" not in json.dumps(board)
    await hub(client, "receive", {"hub_id": "lagos-ikeja", "tracking_code": code}, expect=422)
    received = await hub(client, "receive", {"hub_id": "lagos-lekki", "tracking_code": code})
    assert received["status"] == "in_transit" and received["stage"] == "at_origin_hub"
    leg = await container.repos.orders.get(leg_id)
    assert leg.status == "completed" and leg.settled_at is not None
    rider_uid = next(uid for uid, name in RIDERS.items() if name == rider)
    books = await ledger(client)
    assert books[f"liability:rider:{rider_uid}"] == leg.settlement.rider_pay_kobo
    assert books["expense:waybill_riders"] == leg.settlement.rider_pay_kobo
    assert books["liability:customer_funds"] == b["total_kobo"]  # the customer's money waits for delivery

    departed = await hub(
        client,
        "depart",
        {"hub_id": "lagos-lekki", "tracking_codes": [code, "GMW22222222"], "trip_reference": "LAG-ENU-118"},
    )
    assert departed == {
        "departed": [code],
        "skipped": [{"tracking_code": "GMW22222222", "reason": "Not found"}],
    }
    incoming = (await client.get("/v1/admin/hubs/enugu-independence/board", headers=auth("hub"))).json()[
        "incoming"
    ]
    assert [x["tracking_code"] for x in incoming] == [code] and incoming[0]["trip_reference"] == "LAG-ENU-118"

    arrived = await hub(client, "arrive", {"hub_id": "enugu-independence", "tracking_code": code})
    assert arrived["stage"] == "at_destination_hub"
    parent = await container.orders.get(order["id"])
    last_id = parent.waybill.last_mile_order_id
    last = await container.repos.orders.get(last_id)
    assert last.leg_kind == "last_mile" and last.payment.provider == "internal"
    enugu_rider = await accept_leg(client, container, last_id)
    assert enugu_rider in ("rider5", "rider6")
    view = (await client.get(f"/v1/orders/{last_id}", headers=auth(enugu_rider))).json()
    assert view["hub_handover"] is False and view["parcel"]["dropoff"]["name"] == "Chika Eze"
    assert (
        await client.post(f"/v1/rider/deliveries/{last_id}/pickup", headers=auth(enugu_rider))
    ).status_code == 200
    stage = (await client.get(f"/v1/orders/{order['id']}", headers=auth("customer"))).json()["waybill"][
        "stage"
    ]
    assert stage == "out_for_delivery"
    codes = (await client.get(f"/v1/orders/{order['id']}/codes", headers=auth("customer"))).json()
    r = await client.post(
        f"/v1/rider/deliveries/{last_id}/deliver",
        json={"code": codes["delivery_code"]},
        headers=auth(enugu_rider),
    )
    assert r.status_code == 200, r.text

    done = (await client.get(f"/v1/orders/{order['id']}", headers=auth("customer"))).json()
    assert done["status"] == "completed" and done["settled_at"] and done["waybill"]["stage"] == "delivered"
    assert [m["stage"] for m in done["waybill"]["milestones"]] == [
        "pickup_scheduled",
        "picked_up",
        "at_origin_hub",
        "departed",
        "at_destination_hub",
        "out_for_delivery",
        "delivered",
    ]
    s = (await container.orders.get(order["id"])).settlement
    enugu_uid = next(uid for uid, name in RIDERS.items() if name == enugu_rider)
    books = await ledger(client)
    assert books["liability:customer_funds"] == 0
    assert books["revenue:waybill"] == b["total_kobo"] - b["vat_kobo"]
    assert books["liability:carrier:sample-east"] == s.carrier_cost_kobo == books["expense:linehaul"]
    assert books[f"liability:rider:{enugu_uid}"] == last.settlement.rider_pay_kobo

    tracked = (await client.get(f"/v1/track/{code}")).json()
    assert tracked["delivered"] and tracked["label"] == "Delivered" and tracked["step"] == 4
    assert tracked["origin"] == "Lagos" and tracked["destination"] == "Enugu"
    assert [m["place"] for m in tracked["milestones"]][2].startswith("Yummy Chops Hub, Lekki")
    text = json.dumps(tracked)
    assert "Chika" not in text and "+234" not in text and "Nike Lake" not in text
    assert (await client.get("/v1/track/GMW22222222")).status_code == 404

    balances = "/v1/admin/carriers/balances"
    assert (await client.get(balances, headers=auth("finance"))).json() == {
        "carriers": [
            {"carrier_id": "sample-east", "name": "Sample Carrier East", "owed_kobo": s.carrier_cost_kobo}
        ],
        "total_owed_kobo": s.carrier_cost_kobo,
    }
    assert (await client.get(balances, headers=auth("hub"))).status_code == 403
    url = "/v1/admin/carriers/sample-east/payouts"
    too_much = {"amount_kobo": s.carrier_cost_kobo + 1, "bank_reference": "NIP-1"}
    assert (await client.post(url, json=too_much, headers={**auth("finance"), **idem()})).status_code == 422
    paid = await client.post(
        url,
        json={"amount_kobo": s.carrier_cost_kobo, "bank_reference": "NIP-12345"},
        headers={**auth("finance"), **idem()},
    )
    assert paid.status_code == 201 and paid.json()["owed_kobo"] == 0
    assert (await client.get(balances, headers=auth("finance"))).json()["total_owed_kobo"] == 0
    assert (
        await client.post(
            url, json={"amount_kobo": 1, "bank_reference": "NIP-1"}, headers={**auth("hub"), **idem()}
        )
    ).status_code == 403


# ------------------------------------------------------------------------------- drop-off + collection
async def test_dropoff_and_hub_collection(client, container):
    q = await quote(
        client,
        origin_city="enugu",
        destination_city="abuja",
        first_mile="dropoff",
        last_mile="collect",
        sender=ENUGU_SENDER,
        recipient=ABUJA_RECIPIENT,
        size="medium",
        weight_kg=6,
    )
    b = q["breakdown"]
    assert (
        b["pickup_fee_kobo"] == 0
        and b["delivery_fee_kobo"] == 0
        and b["linehaul_fee_kobo"] == 650_000 + 30_000
    )
    assert (
        q["details"]["destination_hub_id"] == "abuja-utako"
        and q["details"]["origin_hub_id"] == "enugu-independence"
    )
    order = await book_and_pay(client, q)
    w = order["waybill"]
    code = w["tracking_code"]
    assert order["status"] == "paid" and w["stage"] == "awaiting_dropoff" and w["first_mile_order_id"] is None
    assert order["fulfillment"] == "pickup" and order["delivery_address"] is None
    # The sender reads where to bring it, and when somebody is there; the recipient, that it is not there yet.
    assert "Independence Layout" in w["origin_hub_address"] and w["origin_hub_hours"]
    early = (await client.get(f"/v1/track/{code}")).json()
    assert (
        early["label"] == early["milestones"][-1]["label"] == "Waiting for the sender to bring it to the hub"
    )

    await hub(client, "receive", {"hub_id": "enugu-independence", "tracking_code": code})
    await hub(
        client,
        "depart",
        {"hub_id": "enugu-independence", "tracking_codes": [code], "trip_reference": "ENU-ABJ-7"},
    )
    await hub(client, "arrive", {"hub_id": "enugu-independence", "tracking_code": code}, expect=422)
    ready = await hub(client, "arrive", {"hub_id": "abuja-utako", "tracking_code": code})
    assert ready["stage"] == "ready_for_collection"
    tracked = (await client.get(f"/v1/track/{code}")).json()
    assert tracked["collection_point"]["name"].startswith("Partner terminal, Utako")
    assert tracked["label"].startswith("Ready for collection")

    codes = (await client.get(f"/v1/orders/{order['id']}/codes", headers=auth("customer"))).json()
    wrong = "0000" if codes["pickup_code"] != "0000" else "1111"
    at_the_counter = {"hub_id": "abuja-utako", "tracking_code": code, "code": wrong}
    refused = await hub(client, "collect", at_the_counter, expect=422)
    assert refused["error"]["message"].startswith("This is not the collection code.")
    found = await client.get("/v1/admin/orders", params={"code": code.lower()}, headers=auth("support"))
    assert [o["id"] for o in found.json()] == [order["id"]]
    collected = await hub(
        client, "collect", {"hub_id": "abuja-utako", "tracking_code": code, "code": codes["pickup_code"]}
    )
    assert collected["stage"] == "delivered"
    done = await container.orders.get(order["id"])
    assert done.status == "completed" and done.settled_at is not None
    books = await ledger(client)
    assert books["revenue:waybill"] == b["total_kobo"] - b["vat_kobo"]
    assert books["liability:carrier:sample-north"] == done.settlement.carrier_cost_kobo
    assert "expense:waybill_riders" not in books or books["expense:waybill_riders"] == 0
    summary = (await client.get("/v1/me/order-summary", headers=auth("customer"))).json()
    assert summary["by_vertical"]["waybill"] == {"orders": 1, "spent_kobo": b["total_kobo"]}


# ------------------------------------------------------------------------------------- cancellations
async def test_cancellation_before_pickup_refunds_and_calls_off_the_rider_job(client, container):
    order = await book_and_pay(client, await quote(client))
    leg_id = order["waybill"]["first_mile_order_id"]
    offers = await container.repos.assignments.find(where=[("order_id", "==", leg_id)])
    r = await client.post(f"/v1/orders/{leg_id}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 409 and "cancel the waybill" in r.json()["error"]["message"]

    r = await client.post(
        f"/v1/orders/{order['id']}/cancel", json={"reason": "Changed plans"}, headers=auth("customer")
    )
    assert r.status_code == 200, r.text
    after = (await client.get(f"/v1/orders/{order['id']}", headers=auth("customer"))).json()
    assert after["status"] == "refunded" and after["waybill"]["stage"] == "cancelled"
    assert after["progress"]["step"] == -1
    assert (await container.repos.orders.get(leg_id)).status == "cancelled"
    rider = RIDERS[offers[0].rider_id]
    r = await client.post(f"/v1/rider/offers/{offers[0].id}/accept", headers=auth(rider))
    assert r.status_code == 409  # the job was called off
    assert (await ledger(client))["liability:customer_funds"] == 0
    code = after["waybill"]["tracking_code"]
    tracked = (await client.get(f"/v1/track/{code}")).json()
    assert tracked["label"] == "Cancelled"
    # The sender brings it all the same: the hub reads why it does not go on.
    no = await hub(client, "receive", {"hub_id": "lagos-lekki", "tracking_code": code}, expect=409)
    assert no["error"]["message"] == f"Waybill {code}: Cancelled. Keep it here for the sender"


async def test_the_cancel_button_goes_when_a_rider_is_on_the_way(client, container):
    order = await book_and_pay(client, await quote(client, last_mile="collect"))
    leg_id = f"{order['id']}-fm"

    async def button() -> bool:
        page = (await client.get(f"/v1/orders/{order['id']}", headers=auth("customer"))).json()
        can = page["actions"]["cancel"]
        assert page["cancel_note"] == ("Free until a rider takes your package." if can else None)
        return can

    assert await button()
    rider = await accept_leg(client, container, leg_id)
    assert not await button()
    r = await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 409 and "on the way to collect" in r.json()["error"]["message"]
    r = await client.post(
        f"/v1/rider/deliveries/{leg_id}/unassign", json={"reason_code": "bike_problem"}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text
    assert await button()


async def test_dropoff_waybill_cannot_be_cancelled_once_at_the_hub(client, container):
    order = await book_and_pay(client, await quote(client, first_mile="dropoff"))
    page = (await client.get(f"/v1/orders/{order['id']}", headers=auth("customer"))).json()
    assert (
        page["actions"]["cancel"] and page["cancel_note"] == "Free until you hand your package in at the hub."
    )
    code = order["waybill"]["tracking_code"]
    await hub(client, "receive", {"hub_id": order["waybill"]["origin_hub_id"], "tracking_code": code})
    page = (await client.get(f"/v1/orders/{order['id']}", headers=auth("customer"))).json()
    assert not page["actions"]["cancel"] and page["cancel_note"] is None
    r = await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 409


# ------------------------------------------------------------------------------------ stopped on the way
async def at_the_last_hub(client, order: dict | None = None) -> tuple[str, str, str]:
    """A paid waybill that has reached Enugu, where a rider is called. Its id, tracking number and rider job."""
    order = order or await book_and_pay(client, await quote(client, first_mile="dropoff"))
    w = order["waybill"]
    code, origin = w["tracking_code"], w["origin_hub_id"]
    await hub(client, "receive", {"hub_id": origin, "tracking_code": code})
    await hub(client, "depart", {"hub_id": origin, "tracking_codes": [code], "trip_reference": "LAG-ENU-7"})
    await hub(client, "arrive", {"hub_id": LAST_HUB, "tracking_code": code})
    return order["id"], code, f"{order['id']}-lm"


async def stop(client, order_id: str, to: str = "disputed") -> None:
    body = {"to": to, "reason": "The sender called us"}
    r = await client.post(f"/v1/admin/orders/{order_id}/transition", json=body, headers=auth("ops"))
    assert r.status_code == 200, r.text


async def free_and_paid(client, container, rider: str, leg_id: str) -> None:
    """The rider can take other jobs, and got the money for this one."""
    uid = next(u for u, name in RIDERS.items() if name == rider)
    leg = await container.repos.orders.get(leg_id)
    assert (await container.repos.riders.get(uid)).active_order_ids == []
    assert leg.status == "completed" and leg.settled_at is not None
    assert (await ledger(client))[f"liability:rider:{uid}"] == leg.settlement.rider_pay_kobo


async def test_called_off_while_a_rider_brings_it_from_the_sender(flow, client, container):
    order = await book_and_pay(client, await quote(client))
    code, leg_id = order["waybill"]["tracking_code"], f"{order['id']}-fm"
    rider = await accept_leg(client, container, leg_id)
    await flow.collect(leg_id, rider)
    await stop(client, order["id"], "refund_pending")
    # The rider is told where to bring it. The job stays theirs until the hub has it.
    assert flow.told(rider)[-1] == "Bring the package to the hub"
    job = (await client.get(f"/v1/orders/{leg_id}", headers=auth(rider))).json()
    assert job["hub_handover"] and job["called_back"] and "Lekki" in job["parcel"]["dropoff"]["name"]
    assert "Please bring it to Yummy Chops Hub" in job["called_back_text"]
    await hub(client, "receive", {"hub_id": "lagos-ikeja", "tracking_code": code}, expect=422)
    taken = await hub(client, "receive", {"hub_id": "lagos-lekki", "tracking_code": code})
    assert taken["stage"] == "cancelled" and "Keep it here for the sender" in taken["label"]
    await free_and_paid(client, container, rider, leg_id)
    told = flow.told("customer")
    assert told[-1] == "Your package is at the hub"
    # It is over: a second scan gives the same answer and tells nobody again, and it does not go on the road.
    again = await hub(client, "receive", {"hub_id": "lagos-lekki", "tracking_code": code})
    assert (again["stage"], again["label"]) == (taken["stage"], taken["label"])
    assert flow.told("customer") == told
    await free_and_paid(client, container, rider, leg_id)
    sent = await hub(
        client, "depart", {"hub_id": "lagos-lekki", "tracking_codes": [code], "trip_reference": "LAG-ENU-8"}
    )
    assert sent["departed"] == []


@pytest.mark.parametrize("how", ["the team", "the hub", "not there yet"])
async def test_a_rider_who_came_for_nothing_is_paid(flow, client, container, how):
    """The job is called off while the rider stands at the sender's door: the pay of a rider who came for any package."""
    order = await book_and_pay(client, await quote(client))
    leg_id = f"{order['id']}-fm"
    rider = await accept_leg(client, container, leg_id)
    uid = next(u for u, name in RIDERS.items() if name == rider)
    if how != "not there yet":
        r = await client.post(
            f"/v1/rider/deliveries/{leg_id}/arrived", json={"where": "shop"}, headers=auth(rider)
        )
        assert r.status_code == 200, r.text
    if how == "the hub":  # the sender was at the hub meanwhile
        code = order["waybill"]["tracking_code"]
        await hub(client, "receive", {"hub_id": "lagos-lekki", "tracking_code": code})
    else:
        await stop(client, order["id"], "refund_pending")
    leg = await container.repos.orders.get(leg_id)
    assert leg.status == "cancelled" and (await container.repos.riders.get(uid)).active_order_ids == []
    pay = 0 if how == "not there yet" else leg.settlement.rider_pay_kobo
    assert (await ledger(client)).get(f"liability:rider:{uid}", 0) == pay
    assert (f"You are paid for order {leg.short_code}" in flow.told(rider)) is bool(pay)
    jobs = (await client.get("/v1/rider/deliveries?active=false", headers=auth(rider))).json()
    assert next(job["earned_kobo"] for job in jobs if job["id"] == leg_id) == pay
    await container.waybills.on_called_off({"order_id": leg_id})  # the news comes twice
    assert (await ledger(client)).get(f"liability:rider:{uid}", 0) == pay
    assert flow.told(rider).count(f"You are paid for order {leg.short_code}") == bool(pay)


@pytest.mark.parametrize("travelled", [True, False])
async def test_the_carrier_is_owed_for_what_it_brought(client, container, travelled):
    """Our team gives the money back. Whoever drove the package to the other city is not to blame for that."""
    if travelled:
        order_id, _, _ = await at_the_last_hub(client)
    else:
        order = await book_and_pay(client, await quote(client, first_mile="dropoff"))
        order_id, w = order["id"], order["waybill"]
        await hub(client, "receive", {"hub_id": w["origin_hub_id"], "tracking_code": w["tracking_code"]})
    await stop(client, order_id)
    await stop(client, order_id, "refund_pending")
    [row] = await refunds(container, order_id)
    assert (await decide(client, row.id)).json()["status"] == "succeeded"
    books, cost = await ledger(client), (await container.orders.get(order_id)).settlement.carrier_cost_kobo
    owed = cost if travelled else 0
    assert cost and books.get("liability:carrier:sample-east", 0) == owed == books.get(
        "expense:compensation", 0
    )
    assert books["liability:customer_funds"] == 0
    paid = await client.post(
        "/v1/admin/carriers/sample-east/payouts",
        json={"amount_kobo": cost, "bank_reference": "NIP-1"},
        headers={**auth("finance"), **idem()},
    )
    assert paid.status_code == (201 if travelled else 422), paid.text


async def test_a_transfer_to_a_carrier_is_written_down_once(client, container):
    """Two people at finance record the same transfer, or one does it again after loading the page anew. Every page has a key of
    its own, so only the bank's reference says that it is the same money."""
    async with container.db.transaction() as s:
        await container.ledger.post(
            s,
            kind="compensation",
            idempotency_key="test:carrier",
            postings=postings.carrier_paid_all_the_same("sample-east", 700_000),
            created_by="test",
        )

    async def record(kobo: int, reference: str, who: str = "finance"):
        return await client.post(
            "/v1/admin/carriers/sample-east/payouts",
            json={"amount_kobo": kobo, "bank_reference": reference},
            headers={**auth(who), **idem()},
        )

    first = await record(300_000, "NIP-0001")
    assert (first.status_code, first.json()["owed_kobo"]) == (201, 400_000)
    for again in (await record(300_000, " nip-0001 "), await record(300_000, "NIP-0001", "admin")):
        assert again.status_code == 409 and "on our books already" in again.json()["error"]["message"]
    assert (await ledger(client))["liability:carrier:sample-east"] == 400_000
    # The server stopped after writing the last one down, and the page asks again: that is no transfer that is too much.
    for new in (True, False):
        done = await container.carriers.record_payout(
            PRINCIPALS["finance"],
            "sample-east",
            CarrierPayoutInput(amount_kobo=400_000, bank_reference="NIP-0002"),
            "the-same-key",
        )
        assert (done["recorded"], done["owed_kobo"]) == (new, 0)


async def test_the_carrier_is_owed_when_the_senders_bank_was_first(client, container):
    """The bank took all of the money back while the package waited in the other city, and then our team stopped it. Nothing
    is left for us to give back, and it was driven there all the same."""
    fake = FakePaystack()
    use_paystack(container, fake)
    order = await book(client, await quote(client, first_mile="dropoff"))
    r = await client.post(
        f"/v1/orders/{order['id']}/checkout",
        json={"provider": "paystack"},
        headers={**auth("customer"), **idem()},
    )
    ref = r.json()["reference"]
    await paystack_event(client, "charge.success", {"id": fake.number(ref), "reference": ref})
    order_id, _, _ = await at_the_last_hub(client, order)
    await bank_takes(client, ref, order["breakdown"]["total_kobo"])
    await stop(client, order_id)
    await stop(client, order_id, "refund_pending")
    now = await container.orders.get(order_id)
    assert now.status == "refunded" and [r.reason_code for r in await refunds(container, order_id)] == [
        "chargeback"
    ]
    books = await ledger(client)
    assert books["liability:carrier:sample-east"] == now.settlement.carrier_cost_kobo > 0
    assert books["liability:customer_funds"] == 0


async def test_the_carrier_is_owed_once(client, container):
    """The bank refuses the refund, and finance sends it again."""
    order_id, _, _ = await at_the_last_hub(client)
    await stop(client, order_id)
    await stop(client, order_id, "refund_pending")
    [row] = await refunds(container, order_id)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(container.sandbox, "refund", refuses)
        assert (await decide(client, row.id)).json()["status"] == "failed"
    assert (await retry(client, row.id)).json()["status"] == "succeeded"
    cost = (await container.orders.get(order_id)).settlement.carrier_cost_kobo
    assert (await ledger(client))["liability:carrier:sample-east"] == cost


async def test_stopped_before_the_last_rider_has_it(flow, client, container):
    """Offered to one rider or taken by them: nobody comes for a package that has been stopped."""
    for taken in (False, True):
        order_id, _, leg_id = await at_the_last_hub(client)
        offer = await flow.offer(leg_id)
        rider = RIDERS[offer.rider_id]
        if taken:
            await accept_leg(client, container, leg_id)
        await stop(client, order_id)
        assert (await container.repos.orders.get(leg_id)).status == "cancelled"
        if taken:
            assert flow.told(rider)[-1] == "Delivery cancelled"
            r = await client.post(f"/v1/rider/deliveries/{leg_id}/pickup", headers=auth(rider))
        else:
            r = await client.post(f"/v1/rider/offers/{offer.id}/accept", headers=auth(rider))
        assert r.status_code == 409, r.text
        assert (await container.repos.riders.get(offer.rider_id)).active_order_ids == []
        await flow.later(order_id, minutes=5)
        await flow.sweep()  # and nobody else is called
        assert await flow.offer(leg_id) is None
        doc = await flow.doc(order_id)
        assert (doc.status, doc.waybill.stage) == ("disputed", "at_destination_hub")


async def test_stopped_while_the_last_rider_has_it(flow, client, container):
    order_id, code, leg_id = await at_the_last_hub(client)
    rider = await accept_leg(client, container, leg_id)
    await flow.collect(leg_id, rider)
    pin = (await flow.codes(order_id))["delivery_code"]
    told, path = flow.told("customer"), f"/v1/rider/deliveries/{leg_id}"
    r = await client.post(f"{path}/report", json={"kind": "customer_unreachable"}, headers=auth(rider))
    assert "Our team can see it and will call the recipient" in r.json()["text"]
    assert flow.told("customer") == told  # so nothing else is claimed
    await stop(client, order_id)
    assert flow.told(rider)[-1] == "Bring the package to the hub"
    job = (await client.get(f"/v1/orders/{leg_id}", headers=auth(rider))).json()
    assert job["hub_handover"] and job["called_back"]
    assert "Please don't deliver it: bring it back to" in job["called_back_text"]
    where = (job["parcel"]["dropoff"]["name"], job["delivery_address"]["line1"])
    assert "Yummy Chops Hub" in where[0] and "21 Nike Lake" not in where[1]  # not to the recipient any more
    r = await client.post(f"/v1/rider/deliveries/{leg_id}/deliver", json={"code": pin}, headers=auth(rider))
    assert r.status_code == 409 and "bring the package to the hub" in r.json()["error"]["message"]

    back = await hub(client, "arrive", {"hub_id": LAST_HUB, "tracking_code": code})
    assert "Keep it here until our support team has decided" in back["label"]
    await free_and_paid(client, container, rider, leg_id)
    assert flow.told("customer")[-1] == "Your package is at the hub"
    # The rider's job is done, the delivery is not: nothing says that it arrived, and nobody goes again.
    await flow.later(order_id, minutes=5)
    await flow.sweep()
    doc = await flow.doc(order_id)
    assert (doc.status, doc.waybill.stage, doc.delivered_at) == ("disputed", "at_destination_hub", None)
    r = await client.get(f"/v1/admin/orders/{order_id}", headers=auth("ops"))
    [complete] = [m for m in r.json()["moves"] if m["to"] == "completed"]
    assert complete["needs_confirmation"]
    await stop(client, order_id, "refund_pending")
    assert (await flow.doc(order_id)).waybill.stage == "cancelled"
    assert flow.told(rider).count("Bring the package to the hub") == 1


async def test_delivered_just_before_it_was_stopped(flow, client, container):
    """The recipient gave the code, and the rider's phone had no connection: it did arrive, and the team decides."""
    order_id, _, leg_id = await at_the_last_hub(client)
    rider = await accept_leg(client, container, leg_id)
    await flow.collect(leg_id, rider)
    pin = (await flow.codes(order_id))["delivery_code"]
    await flow.later(leg_id, minutes=10)
    tapped = datetime.now(UTC)
    await stop(client, order_id)
    body = {"code": pin, "at": tapped.isoformat()}
    r = await client.post(f"/v1/rider/deliveries/{leg_id}/deliver", json=body, headers=auth(rider))
    assert r.status_code == 200, r.text
    await free_and_paid(client, container, rider, leg_id)
    doc = await flow.doc(order_id)
    assert (doc.status, doc.waybill.stage) == ("disputed", "delivered") and doc.delivered_at is not None


async def test_the_sweep_stops_riders_when_the_news_was_lost(flow, client, container, monkeypatch):
    for collected in (False, True):
        order_id, _, leg_id = await at_the_last_hub(client)
        rider = await accept_leg(client, container, leg_id)
        if collected:
            await flow.collect(leg_id, rider)

        async def lost(*_: object) -> bool:
            return False

        with monkeypatch.context() as server:
            server.setattr(container.waybills, "_stop_riders", lost)
            await stop(client, order_id)
        assert (await container.repos.orders.get(leg_id)).recalled_at is None
        await flow.later(order_id, minutes=5)
        assert (await flow.sweep())["waybills_moved_on"] == 1
        assert (await flow.sweep())["waybills_moved_on"] == 0
        leg = await container.repos.orders.get(leg_id)
        assert leg.recalled_at is not None if collected else leg.status == "cancelled"
        if collected:
            assert flow.told(rider).count("Bring the package to the hub") == 1


# ---------------------------------------------------------------------------------- permissions & config
async def test_rider_jobs_of_a_waybill_are_not_payable(client):
    paid = await book_and_pay(client, await quote(client))
    leg_id = paid["waybill"]["first_mile_order_id"]
    r = await client.post(f"/v1/orders/{leg_id}/checkout", json={}, headers={**auth("customer"), **idem()})
    assert r.status_code == 409 and "part of a waybill" in r.json()["error"]["message"], r.text


async def test_hub_permissions_and_network_configuration(client, container):
    assert (await client.get("/v1/admin/hubs/lagos-lekki/board", headers=auth("customer"))).status_code == 403
    assert (await client.get("/v1/admin/hubs/lagos-lekki/board", headers=auth("ops"))).status_code == 200
    assert (await client.get("/v1/admin/hubs/nowhere/board", headers=auth("hub"))).status_code == 404
    hubs = (await client.get("/v1/admin/hubs", headers=auth("hub"))).json()
    assert {h["city_name"] for h in hubs} == {"Lagos", "Enugu", "Abuja", "Port Harcourt"}
    await hub(
        client,
        "receive",
        {"hub_id": "lagos-lekki", "tracking_code": "GMW23456789"},
        who="customer",
        expect=403,
    )

    net = (await client.get("/v1/admin/config/logistics", headers=auth("ops"))).json()
    assert (await client.put("/v1/admin/config/logistics", json=net, headers=auth("ops"))).status_code == 403
    bad = json.loads(json.dumps(net))
    bad["lanes"][0]["carrier_id"] = "unknown"
    assert (
        await client.put("/v1/admin/config/logistics", json=bad, headers=auth("admin"))
    ).status_code == 422
    q = await quote(client)
    net["lanes"][0]["base_by_size_kobo"]["small"] = 470_000  # Lagos → Enugu price rise after the quote
    saved = await client.put("/v1/admin/config/logistics", json=net, headers=auth("admin"))
    assert saved.status_code == 200 and saved.json()["version"] == net["version"] + 1
    r = await client.post("/v1/waybills", json={"quote_id": q["id"]}, headers={**auth("customer"), **idem()})
    assert r.status_code == 409 and r.json()["error"]["code"] == "price_changed"
    audit = (await client.get("/v1/admin/audit?resource_type=config", headers=auth("admin"))).json()
    assert any(a["action"] == "config.waybill_network_updated" for a in audit)
