"""What people read about their money is true: only what really goes back is called a refund, nobody who paid hears that they did
not, and everybody is told where to say what we need from them (ADR-0041)."""

from __future__ import annotations

import pytest
from test_group_orders import DRINK, JOLLOF, add, card, create, join, pay, place, three_friends
from test_mixed_cart import pay_all, two_orders
from test_money_fixes import paystack_event, refund_event, refunds, use_paystack
from test_paid_in_time import page
from test_refund_attempts import Bank
from test_refund_journeys import ask, decide, sent_to

from conftest import auth, idem

NOT_YET = "If you paid just now, your money goes back by itself."


def news(container, who: str) -> str:
    """The newest notice."""
    note = sent_to(container, who)[-1]
    return f"{note.title}: {note.body}"


# ------------------------------------------------------------------------------------------- a request and its refunds
async def a_request(client, order_id: str) -> str:
    body = {"order_id": order_id, "category": "missing_item", "description": "The drink is missing"}
    r = await client.post("/v1/support/tickets", json=body, headers=auth("customer"))
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def answered(client, container, order_id: str, ticket: str, kobo: int, agreed: bool | None) -> None:
    """Our team asks for this much, and finance agrees, refuses, or has not looked at it yet (None)."""
    body = {"resolution": "We looked into it", "refund_amount_kobo": kobo}
    r = await client.patch(f"/v1/admin/support/tickets/{ticket}", json=body, headers=auth("support"))
    assert r.status_code == 200, r.text
    if agreed is not None:
        [row] = [r for r in await refunds(container, order_id) if r.status == "requested"]
        assert (await decide(client, row.id, agreed, note="We looked at the photo")).status_code == 200


@pytest.mark.parametrize(
    ("asked", "seen"),
    [
        ([(50_000, True), (30_000, False)], ("paid_back", 50_000)),
        ([(50_000, False), (50_000, True)], ("paid_back", 50_000)),
        ([(50_000, False), (20_000, None)], ("reviewing", 20_000)),
        ([(50_000, True), (30_000, None)], ("reviewing", 30_000)),  # what is still to come
        ([(50_000, False), (20_000, False)], ("declined", 20_000)),
        ([(50_000, True), (30_000, True)], ("paid_back", 80_000)),
    ],
    ids=["one refused", "asked again", "waits again", "one more", "refused twice", "both paid"],
)
async def test_a_request_shows_the_money_that_goes_back(flow, client, container, asked, seen):
    order_id = (await flow.paid_order())["id"]
    await flow.deliver(order_id)
    ticket = await a_request(client, order_id)
    for kobo, agreed in asked:
        await answered(client, container, order_id, ticket, kobo, agreed)
    r = await client.get(f"/v1/support/tickets/{ticket}", headers=auth("customer"))
    assert (r.json()["refund"]["status"], r.json()["refund"]["amount_kobo"]) == seen


@pytest.mark.parametrize("arrived", [False, True])
async def test_whether_it_is_decided_that_the_money_goes_back(flow, client, container, arrived):
    """Our team called the order off: all of it goes back, and only the sum is looked at. After a delivery it is a question."""
    order_id = (await flow.paid_order())["id"]
    if arrived:
        await flow.deliver(order_id)
    else:
        await flow.accept(order_id)
    more = {"refund_amount_kobo": 50_000} if arrived else {"reason_code": "cancelled_after_preparation"}
    assert (await ask(client, order_id, **more)).status_code == 200
    [seen] = (await client.get(f"/v1/orders/{order_id}/refunds", headers=auth("customer"))).json()
    assert seen["status"] == "reviewing"
    assert seen["text"].startswith(
        "We are checking this refund" if arrived else "We check the amount before the money"
    )


async def test_a_refund_that_was_refused_is_no_refund_in_the_history(flow, client, container):
    order_id = (await flow.paid_order())["id"]
    await flow.deliver(order_id)
    for kobo, agreed in ((200_000, True), (100_000, False)):
        assert (await ask(client, order_id, refund_amount_kobo=kobo)).status_code == 200
        [row] = [r for r in await refunds(container, order_id) if r.status == "requested"]
        assert (await decide(client, row.id, agreed, note="It was all there")).status_code == 200
    lines = (await client.get(f"/v1/orders/{order_id}/events", headers=auth("customer"))).json()
    texts = [line["text"] for line in lines]
    assert texts.count("Part of your money was refunded") == 1
    assert texts[-1] == "This refund was not approved"


# ------------------------------------------------------------------------------------------- a payment of another amount
@pytest.mark.parametrize("what", ["plus", "cart"])
async def test_where_to_say_the_account_when_there_is_no_order(flow, client, container, what):
    """A payment for no single order has no page with a form: they tell our team, and finance enters it."""
    fake = Bank()
    use_paystack(container, fake)
    ids = [order["id"] for order in await two_orders(flow)] if what == "cart" else []
    if what == "plus":
        r = await client.post(
            "/v1/plus/subscribe", json={"provider": "paystack"}, headers={**auth("customer"), **idem()}
        )
    else:
        r = await pay_all(client, ids, "paystack")
    assert r.status_code < 300, r.text
    [ref] = fake.amounts
    fake.arrived = came = fake.amounts[ref] - 5_000
    await paystack_event(client, "charge.success", {"id": fake.number(ref), "reference": ref})
    [odd] = (await client.get("/v1/admin/payments?status=flagged", headers=auth("finance"))).json()
    r = await client.post(
        f"/v1/admin/payments/{odd['id']}/resolve",
        json={"action": "refund", "note": "They typed it wrong"},
        headers=auth("finance"),
    )
    assert r.status_code == 200, r.text
    assert ("and you can pay again" in news(container, "customer")) == (what == "plus")
    fake.made[0]["status"] = "needs-attention"
    await paystack_event(client, "refund.needs-attention", refund_event(ref, came, "needs-attention"))
    assert "Tell us your bank account under Help" in news(container, "customer")
    for order_id in ids:  # an order that can still be paid is in the way as well
        r = await client.post(f"/v1/orders/{order_id}/cancel", json={}, headers=auth("customer"))
        assert r.status_code == 200, r.text
    r = await client.delete("/v1/me", headers=auth("customer"))
    assert r.status_code == 409 and "tell us your bank account under Help" in r.json()["error"]["message"]
    await flow.sweep()
    text = (await flow.alerts("finance"))["refund_waiting"]["text"]
    assert "for a payment without an order waits for the customer's bank details" in text


async def test_they_can_only_pay_again_what_is_still_open(flow, client, container):
    fake = Bank()
    use_paystack(container, fake)
    for still_open in (True, False):
        order_id = (await flow.order())["id"]
        ref = await page(client, order_id)
        fake.arrived = fake.amounts[ref] - 5_000
        await paystack_event(client, "charge.success", {"id": fake.number(ref), "reference": ref})
        if not still_open:
            r = await client.post(f"/v1/orders/{order_id}/cancel", json={}, headers=auth("customer"))
            assert r.status_code == 200, r.text
        odd = (await client.get("/v1/admin/payments?status=flagged", headers=auth("finance"))).json()
        r = await client.post(
            f"/v1/admin/payments/{odd[0]['id']}/resolve",
            json={"action": "refund", "note": "They typed it wrong"},
            headers=auth("finance"),
        )
        assert r.status_code == 200, r.text
        assert ("you can pay again" in news(container, "customer")) == still_open


# ------------------------------------------------------------------------------------------- friends who split a bill
async def two_friends(client) -> tuple[str, str, dict[str, int]]:
    g = await create(client)
    await join(client, g["code"], "customer2")
    await add(client, g["id"], "customer", JOLLOF)
    await add(client, g["id"], "customer2", DRINK)
    placed = await place(client, g["id"])
    return g["id"], placed["order"]["id"], {s["name"]: s["amount_kobo"] for s in placed["shares"]}


async def test_a_friend_who_paid_when_the_host_cancelled(client, container):
    group, _, _ = await two_friends(client)
    r = await pay(client, group, "customer2")
    container.sandbox.complete(r.json()["payment"]["reference"], success=True)  # its message is on the way
    r = await client.post(f"/v1/group-orders/{group}/cancel", headers=auth("customer"))
    assert r.status_code == 200, r.text
    assert NOT_YET in news(container, "customer2")


async def test_a_friend_whose_money_came_when_the_time_was_up(client, container, pubsub):
    """The timer asks the provider and finds it. The news that the order ended is faster than the news of the money."""
    group, order_id, _ = await two_friends(client)
    r = await pay(client, group, "customer2")
    container.sandbox.complete(r.json()["payment"]["reference"], success=True)
    await container.orders.expire_unpaid({"order_id": order_id})
    await pubsub.deliver("order.cancelled")
    assert "Your money is being refunded." in news(container, "customer2")
    assert NOT_YET in news(container, "customer")
    await pubsub.deliver()
    [row] = await refunds(container, order_id)
    assert row.status == "succeeded"


async def test_a_friend_who_pays_after_the_host_paid_the_rest(client, container):
    """They paid once. It goes back, and nobody tells them that they paid twice."""
    g = await three_friends(client)
    await place(client, g["id"])
    theirs = await pay(client, g["id"], "customer2")
    await card(client, await pay(client, g["id"], "customer", rest=True))
    await card(client, theirs)
    heard = [note.title for note in sent_to(container, "customer2")]
    assert "This was paid already" in heard and "You paid twice" not in heard


async def test_everybody_has_spent_their_own_share(flow, client):
    group, order_id, shares = await two_friends(client)
    for who in ("customer", "customer2"):
        await card(client, await pay(client, group, who))
    await flow.deliver(order_id)
    alone = (await flow.paid_order("customer2"))["breakdown"]["total_kobo"]
    spent = {}
    for who, name in (("customer", "Ada"), ("customer2", "Bayo")):
        said = (await client.get("/v1/me/order-summary", headers=auth(who))).json()
        spent[name] = (said["orders_count"], said["total_spent_kobo"])
    assert spent == {"Ada": (1, shares["Ada"]), "Bayo": (2, shares["Bayo"] + alone)}
