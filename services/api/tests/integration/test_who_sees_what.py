"""What somebody reads about an order is theirs to read: the customer, the shop, the rider, the friends of a group and our
team each see their own part, on the pages and in the copy of their data."""

from __future__ import annotations

import json
from dataclasses import replace

from test_group_orders import DRINK, JOLLOF, add, card, create, join, paid_up, pay, place, view
from test_order_changes import answered, reported
from test_services_and_parcels import paid_parcel

from conftest import LEKKI, auth, who_is
from gudmeal_api.api.serializers import INTERNAL
from gudmeal_api.domain.models import CustomerProfile

COMPLAINT = "The rider shouted at me. I am alone at home, call me on 0803 123 4567"


async def copy_of(client, who: str = "customer") -> dict:
    r = await client.get("/v1/me/export", headers=auth(who))
    assert r.status_code == 200, r.text
    return r.json()


async def test_the_copy_of_their_data_shows_orders_as_they_see_them(flow, client, container):
    for rider in await container.repos.riders.find():
        await container.repos.riders.update(rider.uid, {"phone": "+2348099990001"})
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    r = await client.put(
        f"/v1/admin/orders/{order['id']}/score-exclusion",
        json={"excluded": True, "reason": "This customer always complains"},
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    await client.post(
        f"/v1/orders/{order['id']}/review",
        json={"food_rating": 5, "comment": "Nice"},
        headers=auth("customer"),
    )
    mine = await copy_of(client)
    [theirs] = mine["orders"]
    assert theirs == {**await flow.get(order["id"]), "actions": theirs["actions"]}
    assert not {*INTERNAL, "settlement"} & theirs.keys()
    text = json.dumps(mine)
    assert (await flow.doc(order["id"])).rider_phone == "+2348099990001"
    assert not [m for m in ("+2348099990001", "always complains", "ops-1", "rider_pay") if m in text]
    # And what else we keep about them.
    assert mine["reviews"][0]["comment"] == "Nice" and "rider_id" not in mine["reviews"][0]
    assert [n["title"] for n in mine["notices"]] == list(reversed(flow.told("customer")))
    assert mine["profile"]["uid"] == "cust-1" and mine["refunds"] == []


async def test_the_copy_has_every_order_and_every_refund(flow, client, container):
    first = await flow.paid_order()
    r = await client.post(f"/v1/orders/{first['id']}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 200, r.text
    second = await flow.paid_order()
    mine = await copy_of(client)
    assert [o["id"] for o in mine["orders"]] == [second["id"], first["id"]]
    [refund] = mine["refunds"]
    assert (refund["order_id"], refund["amount_kobo"]) == (first["id"], first["breakdown"]["total_kobo"])
    assert "reason" not in refund and "requested_by" not in refund


async def test_a_friends_copy_has_their_own_part_of_a_group(client):
    placed = await paid_up(client)
    group_id = placed["id"]
    mine = await copy_of(client, "customer2")
    [part] = mine["group_orders"]
    assert part["id"] == group_id and not part["is_host"]
    assert [ln["item_id"] for ln in part["lines"]] == [DRINK["item_id"]]
    assert part["share"]["status"] == "paid"
    assert "cust-1" not in json.dumps(part) and "cust-3" not in json.dumps(part)


async def test_the_shops_share_is_not_the_customers_business(flow, client, container):
    order = await flow.paid_order()
    payment = (await flow.doc(order["id"])).payment.model_copy(update={"split_to_business_kobo": 935_000})
    await container.repos.orders.update(order["id"], {"payment": payment.model_dump()})
    assert "split_to_business_kobo" not in (await flow.get(order["id"]))["payment"]
    shop = (await flow.get(order["id"], "kitchen"))["payment"]
    assert shop["split_to_business_kobo"] == 935_000


async def test_a_complaint_is_read_by_our_team_only(flow, client):
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    rider = who_is((await flow.doc(order["id"])).rider_id)
    r = await client.post(
        f"/v1/orders/{order['id']}/dispute", json={"reason": COMPLAINT}, headers=auth("customer")
    )
    assert r.status_code == 200, r.text

    async def reads(who: str) -> bool:
        r = await client.get(f"/v1/orders/{order['id']}/events", headers=auth(who))
        assert r.status_code == 200, r.text
        return COMPLAINT in r.text

    assert await reads("customer") and await reads("support")
    assert not await reads(rider) and not await reads("kitchen")


async def test_what_the_shop_wrote_is_read_by_the_shop_and_the_customer(flow, client):
    order = await flow.paid_order()
    shop = "/v1/partner/restaurants/r-jollof-junction/orders"
    r = await client.post(
        f"{shop}/{order['id']}/reject", json={"reason": "Our gas is finished"}, headers=auth("kitchen")
    )
    assert r.status_code == 200, r.text
    for who in ("customer", "kitchen"):
        r = await client.get(f"/v1/orders/{order['id']}/events", headers=auth(who))
        assert "Our gas is finished" in [e["reason"] for e in r.json()], who


async def test_a_rider_knows_the_door_only_until_the_job_is_done(flow, client):
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])

    async def door(who: str) -> dict | None:
        r = await client.get(f"/v1/orders/{order['id']}/tracking", headers=auth(who))
        assert r.status_code == 200, r.text
        return r.json()["dropoff_location"]

    assert await door(rider) == LEKKI
    await flow.ready(order["id"])
    await flow.collect(order["id"], rider)
    code = (await flow.codes(order["id"]))["delivery_code"]
    path = f"/v1/rider/deliveries/{order['id']}/deliver"
    assert (await client.post(path, json={"code": code}, headers=auth(rider))).status_code == 200
    assert await door(rider) is None
    assert await door("customer") == LEKKI and await door("support") == LEKKI


async def test_a_rider_does_not_keep_the_senders_door_either(flow, client):
    parcel = await paid_parcel(client)
    rider = await flow.take(parcel["id"])
    path = f"/v1/orders/{parcel['id']}/tracking"
    there = (await client.get(path, headers=auth(rider))).json()["pickup_location"]
    await flow.collect(parcel["id"], rider)
    code = (await flow.codes(parcel["id"]))["delivery_code"]
    r = await client.post(
        f"/v1/rider/deliveries/{parcel['id']}/deliver", json={"code": code}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text
    after = (await client.get(path, headers=auth(rider))).json()
    assert after["dropoff_location"] is None
    assert after["pickup_location"] == {k: round(v, 2) for k, v in there.items()} != there
    assert (await client.get(path, headers=auth("customer"))).json()["pickup_location"] == there


async def test_why_a_group_order_is_off_in_words_for_everybody(client):
    for by_team in (True, False):
        g = await create(client)
        await join(client, g["code"], "customer2")
        await add(client, g["id"], "customer", JOLLOF)
        await add(client, g["id"], "customer2", DRINK)
        placed = await place(client, g["id"])
        order_id = placed["order"]["id"]
        if by_team:
            r = await client.post(
                f"/v1/admin/orders/{order_id}/transition",
                json={"to": "cancelled", "reason": "Ada is known for fraud, do not tell them"},
                headers=auth("ops"),
            )
        else:
            r = await client.post(
                f"/v1/orders/{order_id}/cancel",
                json={"reason": "I fell out with Bayo"},
                headers=auth("customer"),
            )
        assert r.status_code == 200, r.text
        why = "Our team cancelled this order" if by_team else "Cancelled by the host"
        for who in ("customer", "customer2"):
            assert (await view(client, g["id"], who))["cancel_reason"] == why


async def test_a_friends_allergy_is_not_told_to_the_host(flow, client, container):
    """It is only in the friend's profile. The kitchen has to know, and the friend is asked to speak up."""
    await container.repos.customers.save(
        CustomerProfile(uid="cust-2", display_name="Bayo", allergens=["egg"])
    )
    g = await create(client)
    await join(client, g["code"], "customer2")
    await add(client, g["id"], "customer", JOLLOF)
    await add(client, g["id"], "customer2", DRINK)
    placed = await place(client, g["id"])
    for who in ("customer2", "customer"):
        await card(client, await pay(client, g["id"], who))
    order_id = placed["order"]["id"]
    await flow.accept(order_id)
    lines = (await flow.doc(order_id)).lines
    at = next(i for i, line in enumerate(lines) if line.member_uid == "cust-2")
    offer = {"replacement": {"item_id": "jj-moimoi"}, "same_price": True}
    asked = await reported(client, order_id, line=at, item=lines[at].item_id, quantity=1, **offer)
    assert asked["allergies"] == ["egg"]  # what the kitchen reads
    host = await flow.get(order_id)
    assert host["changes"][0]["allergies"] == [] and "egg" not in json.dumps(host).lower()
    assert "ask them before you choose" in host["changes"][0]["text"]
    told = [n for n in container.notifier.sent if n.recipient_uid == "cust-2"][-1]
    assert told.kind == "group_order" and "It may contain egg. Tell Ada" in told.body
    await answered(client, order_id, asked["id"], "remove")


async def test_what_the_host_cant_eat_is_still_said_to_the_host(flow, client, container):
    await container.repos.customers.save(CustomerProfile(uid="cust-1", display_name="Ada", allergens=["egg"]))
    order = await flow.paid_order()
    await flow.accept(order["id"])
    offer = {"replacement": {"item_id": "jj-moimoi"}, "same_price": True}
    asked = await reported(client, order["id"], **offer)
    page = (await flow.get(order["id"]))["changes"][0]
    assert page["allergies"] == ["egg"] and "ask them" not in page["text"]
    await answered(client, order["id"], asked["id"], "remove")


async def test_a_rider_who_also_works_at_a_hub_reads_what_riders_read(flow, client, container):
    """The team's notes about a delivery are for those who may look into orders, not for everybody with a role."""
    order_id = (await flow.paid_order())["id"]
    await flow.accept(order_id)
    rider = await flow.take(order_id)
    await flow.ready(order_id)
    await flow.collect(order_id, rider)
    r = await client.post(
        f"/v1/admin/orders/{order_id}/transition",
        json={
            "to": "delivered",
            "reason": "Complaint about this rider",
            "confirmation": {"kind": "called_customer", "note": "Ada Obi on 0801 111 1111 has it"},
        },
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    url, known = f"/v1/orders/{order_id}/events", container.verifier._fallback.principals
    as_a_rider = (await client.get(url, headers=auth(rider))).json()
    known[rider] = replace(known[rider], roles=frozenset({*known[rider].roles, "hub_agent"}))
    both = (await client.get(url, headers=auth(rider))).json()
    assert both == as_a_rider and "Complaint" not in str(both) and "Ada" not in str(both)
    assert "Complaint about this rider" in (await client.get(url, headers=auth("ops"))).text
