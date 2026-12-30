"""A shop runs out of something after it took the order (ADR-0046): the customer decides, gets back what they don't get, and
the books balance, whatever else happens to the order in the meantime."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import update
from test_group_orders import add, card, create, join, paid_up, pay, place, three_friends
from test_money_fixes import FakePaystack, paid_by_paystack, paystack_event, refund_event, refunds
from test_refund_journeys import SHOP_ACCOUNT, books, decide, mine, sent_to
from test_stock import count

from conftest import PRINCIPALS, auth, idem, join_plus, who_is
from gudmeal_api.domain.models import CustomerProfile
from gudmeal_api.domain.order_state import ActorType, OrderStatus
from gudmeal_api.errors import InvalidTransition
from gudmeal_api.ledger.tables import PaymentRecord
from gudmeal_api.services.changes import TASK_CHANGE_ANSWER, SoldOutInput

SHOP = "r-jollof-junction"
JOLLOF, CHAPMAN, MALT, DODO = "jj-party-jollof", f"{SHOP}-drink-0", f"{SHOP}-drink-3", "jj-dodo"
#: 2 × Party Jollof Rice (₦5,500 each) and 2 × Chapman (₦2,500 each): ₦17,720 with delivery, service and VAT.
TOTAL = 1_772_000
#: Without the two Chapman: their ₦5,000, and 5/16 of the service fee and of its VAT.
FOR_BOTH = 500_000 + 25_000 + 1_875
JUST_DRINKS = {"lines": [{"item_id": CHAPMAN, "quantity": 1}]}


async def sold_out(client, order_id: str, line: int = 1, item: str = CHAPMAN, who: str = "kitchen", **more):
    body = {"line": line, "item_id": item, "quantity": 2, **more}
    return await client.post(
        f"/v1/partner/restaurants/{SHOP}/orders/{order_id}/changes", json=body, headers=auth(who)
    )


async def reported(client, order_id: str, **more) -> dict:
    """The shop said so; the question as the shop sees it."""
    r = await sold_out(client, order_id, **more)
    assert r.status_code == 200, r.text
    return r.json()["changes"][-1]


async def answer(client, order_id: str, change_id: str, what: str, who: str = "customer"):
    return await client.post(
        f"/v1/orders/{order_id}/changes/{change_id}", json={"answer": what}, headers=auth(who)
    )


async def answered(client, order_id: str, change_id: str, what: str, who: str = "customer") -> dict:
    r = await answer(client, order_id, change_id, what, who)
    assert r.status_code == 200, r.text
    return r.json()


async def shop_page(client, order_id: str) -> dict:
    """The order as the kitchen sees it."""
    r = await client.get(f"/v1/partner/restaurants/{SHOP}/orders", headers=auth("kitchen"))
    return next(order for order in r.json() if order["id"] == order_id)


async def cooking(flow, who: str = "customer", **order) -> str:
    """A paid order that the shop has taken."""
    order_id = (await flow.paid_order(who, **order))["id"]
    await flow.accept(order_id)
    return order_id


async def finish(flow, client, order_id: str, who: str = "customer") -> dict:
    """The kitchen packs what is left, and the rider brings it."""
    if (await flow.doc(order_id)).rider_id is None:
        await flow.take(order_id)
    await flow.ready(order_id)
    rider = who_is((await flow.doc(order_id)).rider_id)
    await flow.collect(order_id, rider)
    code = (await flow.codes(order_id, who))["delivery_code"]
    r = await client.post(
        f"/v1/rider/deliveries/{order_id}/deliver", json={"code": code}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text
    return await flow.get(order_id, who)


async def even(client) -> dict[str, int]:
    """Debits and credits are the same, and we hold nobody's money any more."""
    accounts = await books(client)
    assert accounts["liability:customer_funds"] == 0
    return accounts


# ---------------------------------------------------------------------------------------------- the question
async def test_something_else_comes_instead(flow, client, container):
    """TEST.7 of the brief: sold out after the order. The shop offers Malt drink, the customer agrees, and gets the
    difference back; until then the order does not leave the shop."""
    order_id = await cooking(flow)
    rider = await flow.take(order_id)
    seen = await reported(client, order_id, replacement={"item_id": MALT}, note="Is Malt fine?")
    assert seen["state"] == "waiting" and seen["line"] == 1 and "choices" not in seen
    assert seen["text"].startswith("The customer can choose until ")

    [question] = (await flow.get(order_id))["changes"]
    assert (question["name"], question["quantity"], question["note"]) == ("Chapman", 2, "Is Malt fine?")
    assert question["replacement"]["name"] == "Malt drink"
    assert question["replacement"]["line_total_kobo"] == 200_000
    assert (
        question["text"] == "2 × Chapman is sold out at Jollof Junction. They offer 2 × Malt drink instead."
    )
    back = {c["answer"]: c["refund_kobo"] for c in question["choices"]}
    assert back == {"accept": 300_000 + 15_000 + 1_125, "remove": FOR_BOTH, "cancel_order": TOTAL}
    assert not {"asked_by", "member_uid", "refund_parts", "refund_id", "line"} & set(question)
    [note] = [n for n in sent_to(container, "customer") if n.title == "Chapman is sold out"]
    assert "Jollof Junction offers 2 × Malt drink instead" in note.body and "₦5,268.75" in note.body
    assert note.data["change_id"] == question["id"] and note.push_until == datetime.fromisoformat(
        question["answer_by"].replace("Z", "+00:00")
    )

    # Nothing leaves before they have chosen.
    actions = (await shop_page(client, order_id))["actions"]
    assert actions["ready"] is False and actions["change_items"] is True
    ready = await client.post(
        f"/v1/partner/restaurants/{SHOP}/orders/{order_id}/ready", headers=auth("kitchen")
    )
    assert ready.status_code == 409 and "has not chosen yet" in ready.json()["error"]["message"]
    assert "when you answer about Chapman" in (await flow.get(order_id))["cancel_note"]
    [job] = (await client.get("/v1/rider/deliveries", headers=auth(rider))).json()
    assert job["customer_is_choosing"] is True and job["ready"] is False
    r = await client.post(f"/v1/rider/deliveries/{order_id}/pickup", headers=auth(rider))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "not_ready")
    r = await client.post(
        f"/v1/admin/orders/{order_id}/transition",
        json={"to": "picked_up", "reason": "The rider says so"},
        headers=auth("ops"),
    )
    assert r.status_code == 409

    now = await answered(client, order_id, question["id"], "accept")
    assert [(x["name"], x["quantity"]) for x in now["lines"]] == [("Party Jollof Rice", 2), ("Malt drink", 2)]
    assert now["breakdown"]["total_kobo"] == TOTAL - back["accept"]
    [done] = now["changes"]
    assert done["state"] == "accepted" and done["choices"] == [] and done["refund_kobo"] == back["accept"]
    assert done["text"] == "You chose 2 × Malt drink instead of 2 × Chapman. ₦3,161.25 goes back to you."
    assert f"Order {now['short_code']}: 2 × Malt drink" in flow.told("owner")
    assert flow.told("customer")[-1] == "Refund paid"  # what they chose themselves they know
    [refund] = await refunds(container, order_id)
    assert (refund.amount_kobo, refund.reason_code, refund.status) == (
        back["accept"],
        "item_removed",
        "succeeded",
    )
    assert refund.parts == {"food": 300_000, "service": 15_000, "vat": 1_125}
    assert [r["amount_kobo"] for r in await mine(client, order_id)] == [back["accept"]]
    # The answer to their tap got lost, so they tap again; and once more, with another answer.
    assert (await answered(client, order_id, question["id"], "accept"))["breakdown"] == now["breakdown"]
    late = await answer(client, order_id, question["id"], "remove")
    assert (late.status_code, late.json()["error"]["code"]) == (409, "already_decided")
    assert len(await refunds(container, order_id)) == 1

    done = await finish(flow, client, order_id)
    assert done["status"] == "completed" and done["refund_total_kobo"] == 0
    accounts = await even(client)
    assert accounts[SHOP_ACCOUNT] == 1_300_000 * 85 // 100  # it is paid for what it sold


async def test_the_customer_does_not_want_anything_instead(flow, client, container):
    """TEST.8 of the brief: they reject the replacement. It comes off the order, and what it cost goes back; what was
    missing on top of that when it came is refunded from what was left."""
    order_id = await cooking(flow)
    question = await reported(client, order_id, replacement={"item_id": MALT})
    now = await answered(client, order_id, question["id"], "remove")
    assert [x["name"] for x in now["lines"]] == ["Party Jollof Rice"]
    assert now["breakdown"]["total_kobo"] == TOTAL - FOR_BOTH
    assert now["changes"][0]["refund_kobo"] == FOR_BOTH
    steps = (await client.get(f"/v1/orders/{order_id}/events", headers=auth("customer"))).json()
    assert [e["text"] for e in steps if "sold out" in (e["text"] or "")] == [
        "2 × Chapman is sold out. Jollof Junction offers 2 × Malt drink instead",
        "2 × Chapman was sold out and is off the order. ₦5,268.75 goes back to you",
    ]
    assert f"Order {now['short_code']}: leave out 2 × Chapman" in flow.told("owner")
    done = await finish(flow, client, order_id)
    assert done["status"] == "completed"
    await even(client)

    r = await client.post(
        f"/v1/admin/orders/{order_id}/transition",
        json={
            "to": "refund_pending",
            "reason": "One plate was missing",
            "reason_code": "missing_item",
            "lines": [{"line": 0, "quantity": 1}],
        },
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    second = (await refunds(container, order_id))[-1]
    assert second.parts["food"] == 550_000 and second.reason_code == "missing_item"
    r = await decide(client, second.id)
    assert r.status_code == 200, r.text
    after = await flow.get(order_id)
    assert after["status"] == "partially_refunded"
    assert after["refund_total_kobo"] == second.amount_kobo  # what the smaller order gave back
    await even(client)


async def test_nobody_answers(flow, client, container):
    order_id = await cooking(flow)
    question = await reported(client, order_id, replacement={"item_id": MALT})
    task = {"order_id": order_id, "change_id": question["id"]}
    assert (TASK_CHANGE_ANSWER, task) in [(path, body) for path, body, *_ in container.tasks.tasks]
    await container.changes.time_is_up(task)  # the clock of the queue is a little fast
    assert (await flow.get(order_id))["changes"][0]["state"] == "waiting"
    await flow.later(order_id, minutes=9)
    await container.changes.time_is_up(task)
    await container.changes.time_is_up(task)  # queues call twice
    now = await flow.get(order_id)
    [change] = now["changes"]
    # Never replaced without a yes: it is left out and paid back.
    assert change["state"] == "removed" and change["answered_by"] == "nobody"
    assert [x["name"] for x in now["lines"]] == ["Party Jollof Rice"]
    assert now["breakdown"]["total_kobo"] == TOTAL - FOR_BOTH
    assert "Chapman is off your order" in flow.told("customer")
    assert "We had no answer in time." in change["text"]
    [told] = [n for n in sent_to(container, "owner") if "leave out" in n.title]
    assert "did not answer in time" in told.body
    [refund] = await refunds(container, order_id)
    assert refund.amount_kobo == FOR_BOTH and refund.requested_by == "system"
    late = await answer(client, order_id, question["id"], "accept")
    assert late.status_code == 409 and late.json()["error"]["details"]["state"] == "removed"
    assert (await finish(flow, client, order_id))["status"] == "completed"
    await even(client)


@pytest.mark.parametrize("with_rider", [False, True])
@pytest.mark.parametrize("how", ["remove", "nobody", "cancel_order"])
async def test_the_last_thing_is_sold_out(flow, client, container, how, with_rider):
    """With nothing left there is no order: everything goes back, also the delivery, and the rider is free again."""
    order_id = await cooking(flow, **JUST_DRINKS)
    rider = await flow.take(order_id) if with_rider else None
    question = await reported(client, order_id, line=0, quantity=1, replacement={"item_id": MALT})
    [asked] = [n for n in sent_to(container, "customer") if n.title == "Chapman is sold out"]
    assert "we cancel your order, and you get all your money back" in asked.body
    choices = {c["answer"] for c in (await flow.get(order_id))["changes"][0]["choices"]}
    assert choices == {"accept", "cancel_order"}
    total = (await flow.get(order_id))["breakdown"]["total_kobo"]
    if how == "nobody":
        await flow.later(order_id, minutes=9)
        await container.changes.time_is_up({"order_id": order_id, "change_id": question["id"]})
        assert any(title.endswith("was cancelled") for title in flow.told("owner"))
    else:
        await answered(client, order_id, question["id"], how)
    now = await flow.get(order_id)
    assert now["status"] == "refunded" and now["refund_total_kobo"] == total
    assert now["changes"][0]["state"] == "order_cancelled"
    assert "sold out" in now["cancellation"]["text"]
    [refund] = await refunds(container, order_id)
    assert (refund.amount_kobo, refund.reason_code) == (total, "shop_cannot_fulfil")
    if rider:
        assert (await client.get("/v1/rider/trip", headers=auth(rider))).json()["trips"] == []
        profile = await container.repos.riders.get(PRINCIPALS[rider].uid)
        assert profile.active_order_ids == []
    await even(client)


async def test_they_would_rather_not_have_the_order(flow, client, container):
    """The rest is no use without it. It counts against the shop, not against the customer."""
    order_id = await cooking(flow)
    question = await reported(client, order_id)
    await answered(client, order_id, question["id"], "cancel_order")
    now = await flow.get(order_id)
    assert now["status"] == "refunded" and now["refund_total_kobo"] == TOTAL
    assert now["cancellation"] == {
        **now["cancellation"],
        "by": "customer",
        "text": "You cancelled this order because Chapman was sold out.",
    }
    assert (await answered(client, order_id, question["id"], "cancel_order"))["status"] == "refunded"
    await even(client)
    record = (await client.get(f"/v1/admin/restaurants/{SHOP}/record", headers=auth("ops"))).json()
    counted = record["figures"]["orders"]
    assert (counted["called_off"], counted["cancelled_by_customers"], counted["sold_out"]) == (1, 0, 1)
    assert record["counted"][0]["reason"] == "Something was sold out"
    customer = (await client.get("/v1/admin/customers/cust-1", headers=auth("support"))).json()
    assert customer["counts"]["called_off_by_customer"] == 0


# ---------------------------------------------------------------------------------- what they chose at checkout
async def test_they_said_so_at_checkout(flow, client, container):
    """'Remove it and refund me': nobody has to wait for an answer. The choice is there again the next time."""
    lines = {"lines": [{"item_id": CHAPMAN, "quantity": 2}, {"item_id": DODO, "quantity": 1}]}
    body = {"restaurant_id": SHOP, "fulfillment": "pickup", **lines}
    first = (await client.post("/v1/quotes", json=body, headers=auth("customer"))).json()
    assert first["if_unavailable"] == "ask"
    chosen = (
        await client.post("/v1/quotes", json={**body, "if_unavailable": "remove"}, headers=auth("customer"))
    ).json()
    assert chosen["if_unavailable"] == "remove"
    r = await client.post(
        "/v1/orders", json={"quote_id": chosen["id"]}, headers={**auth("customer"), **idem()}
    )
    assert r.status_code == 201 and r.json()["if_unavailable"] == "remove"
    again = (await client.post("/v1/quotes", json=body, headers=auth("customer"))).json()
    assert again["if_unavailable"] == "remove"
    assert (await client.post("/v1/quotes", json=body, headers=auth("customer2"))).json()[
        "if_unavailable"
    ] == "ask"

    profile = (await client.get("/v1/me/profile", headers=auth("customer"))).json()
    assert (profile["if_unavailable"], profile["display_name"]) == ("remove", "Ada Obi")

    order_id = await cooking(flow)  # they did not touch it this time
    assert (await shop_page(client, order_id))["if_unavailable"] == "remove"
    gone = await reported(client, order_id, replacement={"item_id": MALT})
    assert gone["state"] == "removed" and gone["answered_by"] == "rule" and gone["replacement"] is None
    assert (await flow.get(order_id))["breakdown"]["total_kobo"] == TOTAL - FOR_BOTH
    [note] = [n for n in sent_to(container, "customer") if n.title == "Chapman is off your order"]
    assert "You asked us to leave out what is sold out" in note.body and "₦5,268.75" in note.body
    assert (await finish(flow, client, order_id))["status"] == "completed"
    await even(client)


@pytest.mark.parametrize("choice, lines", [("cancel", {}), ("remove", JUST_DRINKS)])
async def test_the_order_is_called_off_at_once(flow, client, container, choice, lines):
    """'Cancel the order', or nothing is left once it is removed."""
    await container.repos.customers.save(CustomerProfile(uid="cust-1", if_unavailable=choice))
    order_id = await cooking(flow, **lines)
    total = (await flow.get(order_id))["breakdown"]["total_kobo"]
    at = {"line": 0, "quantity": 1} if lines else {}
    change = await reported(client, order_id, **at)
    assert change["state"] == "order_cancelled"
    now = await flow.get(order_id)
    assert now["status"] == "refunded" and now["refund_total_kobo"] == total
    assert now["cancellation"]["by"] == "shop" and "sold out" in now["cancellation"]["text"]
    assert not any("is sold out" in title for title in flow.told("customer"))  # nobody asks them
    await even(client)


# ------------------------------------------------------------------------------------ more than one, or not after all
async def test_two_things_at_once(flow, client, container):
    """Each has its own answer, and the second one still finds its line when the first is gone."""
    order_id = await cooking(flow)
    rice = await reported(client, order_id, line=0, item=JOLLOF)
    drink = await reported(client, order_id, quantity=1, replacement={"item_id": MALT})
    twice = await sold_out(client, order_id)
    assert twice.status_code == 409 and "choosing already" in twice.json()["error"]["message"]
    assert drink["text"].endswith("what to do about 1 of 2 × Chapman.")
    first = await answered(client, order_id, rice["id"], "remove")
    assert [x["name"] for x in first["lines"]] == ["Chapman"]
    states = {c["name"]: c["state"] for c in first["changes"]}
    assert states == {"Party Jollof Rice": "removed", "Chapman": "waiting"}
    # One Chapman is there, so with it gone the order goes on; with both it would not.
    assert {c["answer"] for c in first["changes"][1]["choices"]} == {"accept", "remove", "cancel_order"}
    r = await client.post(f"/v1/partner/restaurants/{SHOP}/orders/{order_id}/ready", headers=auth("kitchen"))
    assert r.status_code == 409  # one of them is still open
    second = await answered(client, order_id, drink["id"], "accept")
    assert [(x["name"], x["quantity"]) for x in second["lines"]] == [("Chapman", 1), ("Malt drink", 1)]
    assert second["changes"][1]["text"].startswith("You chose Malt drink instead of 1 of 2 × Chapman.")
    paid_back = [r.amount_kobo for r in await refunds(container, order_id)]
    assert len(paid_back) == 2 and sum(paid_back) == TOTAL - second["breakdown"]["total_kobo"]
    assert (await finish(flow, client, order_id))["status"] == "completed"
    accounts = await even(client)
    assert accounts[SHOP_ACCOUNT] == (250_000 + 100_000) * 85 // 100


async def test_the_other_answer_comes_while_the_first_one_is_paid_back(flow, client, container, monkeypatch):
    """A server has read the order, and then the drink is off it and paid back too. The order that it goes by does not say so:
    all of what the dish cost goes back all the same."""
    order_id = await cooking(flow)
    drink = await reported(client, order_id, quantity=1)
    dish = await reported(client, order_id, line=0, item=JOLLOF, quantity=1)
    refund, read = container.payments.refund_sold_out, []

    async def slower(order, change, **more):
        if not read:
            read.append(order)
            await answered(client, order_id, drink["id"], "remove")
        return await refund(read[0] if change.id == dish["id"] else order, change, **more)

    monkeypatch.setattr(container.payments, "refund_sold_out", slower)
    await answered(client, order_id, dish["id"], "remove")
    changes = (await flow.doc(order_id)).changes
    paid_back = {r.id: r.amount_kobo for r in await refunds(container, order_id)}
    assert paid_back == {c.refund_id: c.refund_kobo for c in changes} and len(paid_back) == 2
    assert (await finish(flow, client, order_id))["status"] == "completed"
    await even(client)


async def test_another_server_has_just_paid_it_back(flow, client, container, monkeypatch):
    """The news of the answer comes twice. That is no refund that could not be made, and nothing is left to do."""
    order_id = await cooking(flow)
    question = await reported(client, order_id)
    look, other = container.payments._shares, []

    async def in_between(order):
        if not other:
            other.append(order.id)
            await container.changes.pay_back({"order_id": order_id})
        return await look(order)

    monkeypatch.setattr(container.payments, "_shares", in_between)
    await answered(client, order_id, question["id"], "remove")
    [refund], doc = await refunds(container, order_id), await flow.doc(order_id)
    assert refund.amount_kobo == FOR_BOTH and [c.refund_id for c in doc.changes] == [refund.id]
    assert doc.change_due_at is None


async def test_the_kitchen_is_told_how_many_to_leave_out(flow, client, container):
    """The order still has one of them: "leave out Chapman" would take that one off as well."""
    order_id = await cooking(flow)
    question = await reported(client, order_id, quantity=1)
    now = await answered(client, order_id, question["id"], "remove")
    assert f"Order {now['short_code']}: leave out 1 of 2 × Chapman" in flow.told("owner")
    [change] = (await shop_page(client, order_id))["changes"]
    assert change["text"] == "1 of 2 × Chapman was sold out and is off the order."


async def test_what_was_found_is_back_on_the_menu(flow, client, container):
    """The report had taken it off the menu too: with it found, nobody would have ordered it any more."""
    items = container.repos.items
    order_id = await cooking(flow)
    for counted in (None, 7):
        await items.update(CHAPMAN, {"stock_left": counted})
        question = await reported(client, order_id, sold_out=True)
        assert (await items.get(CHAPMAN)).is_available is False
        assert "taken_off" not in question and "had_left" not in question
        url = f"/v1/partner/restaurants/{SHOP}/orders/{order_id}/changes/{question['id']}"
        r = await client.delete(url, headers=auth("kitchen"))
        assert r.json()["changes"][-1]["text"] == "You have 2 × Chapman after all. It is back on your menu."
        assert (await flow.get(order_id))["changes"][-1][
            "text"
        ] == "Jollof Junction has 2 × Chapman after all."
        found = await items.get(CHAPMAN)
        assert (found.is_available, found.stock_left) == (True, counted)

    # What the shop has set itself stays: off before the report, or off for today since then.
    await items.update(CHAPMAN, {"is_available": False, "stock_left": None})
    for until_today in (False, True):
        question = await reported(client, order_id, sold_out=True)
        if until_today:
            await client.patch(
                f"/v1/partner/restaurants/{SHOP}/items/{CHAPMAN}/availability",
                json={"available": False, "until": "today"},
                headers=auth("kitchen"),
            )
        url = f"/v1/partner/restaurants/{SHOP}/orders/{order_id}/changes/{question['id']}"
        assert (await client.delete(url, headers=auth("kitchen"))).status_code == 200
        assert (await items.get(CHAPMAN)).is_available is False
        await items.update(CHAPMAN, {"is_available": True})


async def test_the_shop_finds_it_after_all(flow, client, container):
    order_id = await cooking(flow)
    question = await reported(client, order_id)
    url = f"/v1/partner/restaurants/{SHOP}/orders/{order_id}/changes/{question['id']}"
    for _ in range(2):  # pressed twice
        r = await client.delete(url, headers=auth("kitchen"))
        assert r.status_code == 200, r.text
    [change] = (await flow.get(order_id))["changes"]
    assert (change["state"], change["text"]) == ("withdrawn", "Jollof Junction has 2 × Chapman after all.")
    assert flow.told("customer").count("Chapman is there after all") == 1
    assert (await answer(client, order_id, question["id"], "remove")).status_code == 409
    done = await finish(flow, client, order_id)
    assert done["status"] == "completed" and done["breakdown"]["total_kobo"] == TOTAL
    assert await refunds(container, order_id) == []
    record = (await client.get(f"/v1/admin/restaurants/{SHOP}/record", headers=auth("ops"))).json()
    assert record["figures"]["orders"]["sold_out"] == 0
    # Too late once they have decided.
    order_id = await cooking(flow)
    question = await reported(client, order_id)
    await answered(client, order_id, question["id"], "remove")
    r = await client.delete(
        f"/v1/partner/restaurants/{SHOP}/orders/{order_id}/changes/{question['id']}", headers=auth("kitchen")
    )
    assert (r.status_code, r.json()["error"]["code"]) == (409, "already_decided")


# ------------------------------------------------------------------------------------------------ what can be offered
async def test_a_dearer_thing_for_the_same_price(flow, client, container):
    """An order never gets dearer after it is paid: the shop gives the difference, or offers something else."""
    order_id = await cooking(flow, lines=[{"item_id": MALT, "quantity": 1}, {"item_id": DODO, "quantity": 1}])
    total = (await flow.get(order_id))["breakdown"]["total_kobo"]
    offer = {"item": MALT, "line": 0, "quantity": 1, "replacement": {"item_id": CHAPMAN}}
    r = await sold_out(client, order_id, **offer)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "dearer_replacement")
    assert r.json()["error"]["details"]["difference_kobo"] == 150_000
    question = await reported(client, order_id, **offer, same_price=True)
    assert question["replacement"]["line_total_kobo"] == 100_000
    now = await answered(client, order_id, question["id"], "accept")
    assert now["breakdown"]["total_kobo"] == total and now["changes"][0]["refund_kobo"] == 0
    assert now["changes"][0]["text"] == "You chose Chapman instead of Malt drink."
    assert await refunds(container, order_id) == []  # there is nothing to pay back
    assert (await finish(flow, client, order_id))["status"] == "completed"
    await even(client)


async def test_what_can_not_be_offered(flow, client, container):
    order_id = await cooking(flow)

    async def refused(status: int, says: str, **more) -> None:
        r = await sold_out(client, order_id, **more)
        assert r.status_code == status and says in r.json()["error"]["message"], r.text

    await refused(409, "from your menu", replacement={"item_id": "r-suya-lane-drink-0"})
    await refused(409, "from your menu", replacement={"item_id": "nothing"})
    await refused(422, "That is what is sold out", replacement={"item_id": CHAPMAN})
    await refused(
        422, "please choose 1 for", replacement={"item_id": JOLLOF}, same_price=True
    )  # which protein?
    await container.repos.items.update(MALT, {"is_available": False})
    await refused(409, "not available", replacement={"item_id": MALT})
    await container.repos.items.update(MALT, {"is_available": True, "stock_left": 1})
    await refused(409, "only 1 of Malt drink", replacement={"item_id": MALT})
    await refused(409, "has changed", item=DODO)  # their page shows another order
    await refused(409, "has changed", line=7)
    await refused(409, "has changed", quantity=3)
    assert (await flow.doc(order_id)).changes == []
    # Another protein is something else: only that one is sold out.
    r = await sold_out(
        client,
        order_id,
        line=0,
        item=JOLLOF,
        quantity=1,
        replacement={
            "item_id": JOLLOF,
            "selections": [{"group_id": f"{SHOP}-protein", "choice_ids": ["turkey"]}],
        },
        same_price=True,
    )
    assert r.status_code == 200, r.text
    # And it warns of what this customer is allergic to.
    await container.repos.customers.save(CustomerProfile(uid="cust-1", allergens=["egg"]))
    question = await reported(client, order_id, replacement={"item_id": "jj-moimoi"})
    assert question["allergies"] == ["egg"] == (await flow.get(order_id))["changes"][1]["allergies"]


@pytest.mark.parametrize(
    ("wrote", "told"),
    [("Allergies: peanuts", "peanuts"), ("I am allergic to peanuts", "I am allergic to peanuts")],
)
async def test_the_kitchen_still_reads_what_they_are_allergic_to(flow, client, wrote, told):
    """The apps write it on the first thing of the order. That one is sold out, and the rest is still to be cooked."""
    lines = [
        {"item_id": CHAPMAN, "quantity": 2, "notes": f"{wrote} · no ice"},
        {"item_id": DODO, "quantity": 3, "notes": "soft please"},
    ]
    order_id = await cooking(flow, lines=lines)
    question = await reported(client, order_id, line=0)
    assert (await shop_page(client, order_id))["allergy_notes"] == [told]
    await answered(client, order_id, question["id"], "remove")
    page = await shop_page(client, order_id)
    assert [(ln["item_id"], ln["notes"]) for ln in page["lines"]] == [(DODO, f"{wrote} · soft please")]
    assert page["allergy_notes"] == [told]
    team = (await client.get(f"/v1/admin/orders/{order_id}", headers=auth("support"))).json()
    assert team["order"]["allergy_notes"] == [told]


@pytest.mark.parametrize("accepted_first", [False, True])
async def test_the_allergy_is_still_told_when_two_things_are_sold_out(flow, client, accepted_first):
    """The note moves to what is left, and what is left gives way to what the shop had offered before that."""
    chicken = [{"group_id": f"{SHOP}-protein", "choice_ids": ["chicken"]}]
    lines = [
        {"item_id": CHAPMAN, "quantity": 2, "notes": "Allergies: peanuts"},
        {"item_id": DODO, "quantity": 2},
        {"item_id": JOLLOF, "quantity": 1, "selections": chicken},
    ]
    order_id = await cooking(flow, lines=lines)
    drinks = await reported(client, order_id, line=0)
    dodo = await reported(
        client, order_id, line=1, item=DODO, replacement={"item_id": "jj-moimoi"}, same_price=True
    )
    answers = [(drinks["id"], "remove"), (dodo["id"], "accept")]
    for change_id, what in reversed(answers) if accepted_first else answers:
        await answered(client, order_id, change_id, what)
        assert (await shop_page(client, order_id))["allergy_notes"] == ["peanuts"]


async def test_only_while_the_shop_works_on_it(flow, client):
    order_id = (await flow.paid_order())["id"]
    r = await sold_out(client, order_id)
    assert r.status_code == 409 and r.json()["error"]["message"] == "Accept the order first"
    await flow.accept(order_id)
    await flow.take(order_id)
    await flow.ready(order_id)
    r = await sold_out(client, order_id)
    assert r.status_code == 409 and "not being prepared" in r.json()["error"]["message"]


async def test_only_a_question_opens_these_steps(flow, client, container):
    """Without something sold out the server never ends an order the shop works on, nor a customer one with a rider."""
    order_id = await cooking(flow)

    async def end(actor: ActorType, uid: str) -> None:
        await container.orders.transition(
            order_id, OrderStatus.REFUND_PENDING, actor_type=actor, actor_id=uid, reason="No reason"
        )

    with pytest.raises(InvalidTransition):
        await end(ActorType.SYSTEM, "scheduler")
    await flow.take(order_id)
    for actor, uid in ((ActorType.SYSTEM, "scheduler"), (ActorType.CUSTOMER, "cust-1")):
        with pytest.raises(InvalidTransition):
            await end(actor, uid)
    assert (await flow.get(order_id))["actions"]["cancel"] is False
    assert (await finish(flow, client, order_id))["status"] == "completed"


async def test_the_answer_and_the_end_of_the_time_at_the_same_moment(flow, client, container):
    """One of them counts, and what goes back goes back once."""
    order_id = await cooking(flow)
    question = await reported(client, order_id, replacement={"item_id": MALT})
    await flow.later(order_id, minutes=11)
    late = {"order_id": order_id, "change_id": question["id"]}
    r, *_ = await asyncio.gather(
        answer(client, order_id, question["id"], "accept"),
        container.changes.time_is_up(late),
        container.changes.time_is_up(late),
    )
    [change] = (await flow.get(order_id))["changes"]
    assert (r.status_code, change["state"], change["answered_by"]) in (
        (200, "accepted", "customer"),
        (409, "removed", "nobody"),
    )
    [refund] = await refunds(container, order_id)
    assert refund.amount_kobo == change["refund_kobo"] > 0
    await finish(flow, client, order_id)
    await even(client)


async def test_a_request_from_before_still_names_the_right_things(flow, client):
    """The customer wrote about the third thing; the second was sold out afterwards, and the others moved up."""
    lines = [{"item_id": item, "quantity": 1} for item in (DODO, CHAPMAN, MALT)]
    order_id = await cooking(flow, lines=lines)
    about = {"category": "other", "description": "Without ice, please", "order_id": order_id}
    r = await client.post(
        "/v1/support/tickets",
        json={**about, "lines": [{"line": 1, "quantity": 1}, {"line": 2, "quantity": 1}]},
        headers=auth("customer"),
    )
    assert r.status_code == 201, r.text
    question = await reported(client, order_id, quantity=1)
    await answered(client, order_id, question["id"], "remove")
    r = await client.get(f"/v1/admin/support/tickets/{r.json()['id']}", headers=auth("support"))
    assert [(thing["line"], thing["name"]) for thing in r.json()["lines"]] == [
        (None, "Chapman"),
        (1, "Malt drink"),
    ]


async def test_who_may(flow, client, container):
    order_id = await cooking(flow)
    assert (await sold_out(client, order_id, who="customer")).status_code == 403
    r = await client.post(
        f"/v1/partner/restaurants/r-suya-lane/orders/{order_id}/changes",
        json={"line": 1, "item_id": CHAPMAN, "quantity": 2},
        headers=auth("other_owner"),
    )
    assert r.status_code == 404
    question = await reported(client, order_id, who="ops", note="The kitchen rang us")  # for the shop
    assert (await answer(client, order_id, question["id"], "remove", who="customer2")).status_code == 404
    assert (await answer(client, order_id, question["id"], "remove", who="kitchen")).status_code == 404
    assert (await answer(client, order_id, "another", "remove")).status_code == 404
    assert (await answer(client, order_id, question["id"], "maybe")).status_code == 422
    assert (await answer(client, order_id, question["id"], "accept")).status_code == 422  # nothing is offered
    log = (await client.get("/v1/admin/audit", headers=auth("admin"))).json()
    entries = log["items"] if isinstance(log, dict) else log
    [entry] = [e for e in entries if e["action"] == "order.sold_out_for_shop"]
    assert entry["resource_id"] == order_id and entry["actor_id"] == "ops-1"


async def test_the_team_sees_all_of_it(flow, client):
    order_id = await cooking(flow)
    question = await reported(client, order_id, replacement={"item_id": MALT})
    url = f"/v1/partner/restaurants/{SHOP}/orders/{order_id}/changes/{question['id']}"
    seen = (await client.get(f"/v1/admin/orders/{order_id}", headers=auth("support"))).json()
    [change] = seen["order"]["changes"]
    assert change["asked_by"] == "staff-1" and change["text"].startswith("The customer can choose until")
    assert (await client.delete(url, headers=auth("kitchen"))).status_code == 200
    seen = (await client.get(f"/v1/admin/orders/{order_id}", headers=auth("support"))).json()
    assert seen["order"]["changes"][0]["text"] == "Jollof Junction has 2 × Chapman after all."


async def test_a_deleted_account_takes_its_allergies_along(flow, client, container):
    await container.repos.customers.save(CustomerProfile(uid="cust-1", allergens=["egg"]))
    drink = {"item_id": CHAPMAN, "quantity": 1, "notes": "Allergies: egg"}
    order_id = await cooking(flow, lines=[{"item_id": DODO, "quantity": 1}, drink])
    question = await reported(
        client, order_id, quantity=1, note="For Ada?", replacement={"item_id": "jj-moimoi"}
    )
    await answered(client, order_id, question["id"], "accept")
    await finish(flow, client, order_id)
    before = await flow.doc(order_id)
    assert (before.lines[1].notes, before.changes[0].allergies) == ("Allergies: egg", ["egg"])
    r = await client.delete("/v1/me", headers=auth("customer"))
    assert r.status_code == 200, r.text
    after = await flow.doc(order_id)
    assert "egg" not in after.model_dump_json() and "Ada" not in after.model_dump_json()
    [change] = after.changes
    assert (change.state, change.refund_kobo) == ("accepted", before.changes[0].refund_kobo)  # the accounts
    assert after.breakdown == before.breakdown


async def test_pressed_twice_it_is_reported_once(flow, client):
    order_id = await cooking(flow)
    for _ in range(2):
        await reported(client, order_id, id="page-made-this-id")
    assert len((await flow.get(order_id))["changes"]) == 1
    assert flow.told("customer").count("Chapman is sold out") == 1


async def test_the_same_report_twice_at_the_same_moment(flow, client, container, monkeypatch):
    """The phone sends it again, and two servers are at it: one Chapman is gone, not two."""
    order_id = await cooking(flow)
    await container.repos.orders.update(order_id, {"if_unavailable": "remove"})
    paid = (await flow.doc(order_id)).breakdown.total_kobo
    report = SoldOutInput(id="press-0001", line=1, item_id=CHAPMAN, quantity=1)
    real = container.limits.get

    async def slow():  # while the first one still reads the limits, the second one is handled completely
        monkeypatch.setattr(container.limits, "get", real)
        await container.changes.report(PRINCIPALS["kitchen"], order_id, report)
        return await real()

    monkeypatch.setattr(container.limits, "get", slow)
    now = await container.changes.report(PRINCIPALS["kitchen"], order_id, report)
    assert [(line.item_id, line.quantity) for line in now.lines] == [(JOLLOF, 2), (CHAPMAN, 1)]
    assert [r.amount_kobo for r in await refunds(container, order_id)] == [paid - now.breakdown.total_kobo]
    await finish(flow, client, order_id)
    await even(client)


# ------------------------------------------------------------------------------------------------ what the shop counts
@pytest.mark.parametrize("how", ["the shop", "our team", "the customer"])
async def test_what_is_not_there_never_comes_back(flow, client, container, how):
    """The order ends while the customer is still asked: the shop has none, so the menu must not offer it again."""
    await count(client, 2, CHAPMAN)
    await flow.limits(cancellations={"free_minutes_after_accept": 10})
    order_id = await cooking(flow)  # with the last two
    await reported(client, order_id, quantity=1, sold_out=True)
    if how == "the shop":
        path, body, who = (
            f"partner/restaurants/{SHOP}/orders/{order_id}/reject",
            {"reason": "No gas"},
            "kitchen",
        )
    elif how == "our team":
        path, who = f"admin/orders/{order_id}/transition", "ops"
        body = {"to": "refund_pending", "reason": "The shop called: no power"}
    else:
        path, body, who = f"orders/{order_id}/cancel", {}, "customer"
    r = await client.post(f"/v1/{path}", json=body, headers=auth(who))
    assert r.status_code == 200, r.text
    item = await container.repos.items.get(CHAPMAN)
    assert item.stock_left == 1  # the other one was there


@pytest.mark.parametrize("counted", [5, 2])
async def test_another_choice_of_the_same_dish(flow, client, container, counted):
    """No chicken left, but turkey: the order has its two plates already, also when they were the last ones."""
    await count(client, counted, JOLLOF)
    order_id = await cooking(flow)
    before = (await container.repos.items.get(JOLLOF)).stock_left
    turkey = {"item_id": JOLLOF, "selections": [{"group_id": f"{SHOP}-protein", "choice_ids": ["turkey"]}]}
    question = await reported(client, order_id, line=0, item=JOLLOF, replacement=turkey, same_price=True)
    await answered(client, order_id, question["id"], "accept")
    assert (await container.repos.items.get(JOLLOF)).stock_left == before == counted - 2
    assert (await flow.doc(order_id)).stock_taken == {JOLLOF: 2}


async def test_the_count_follows(flow, client, container):
    """What was not there never goes back to the count, and what comes instead leaves it."""
    await container.repos.items.update(CHAPMAN, {"stock_left": 5})
    await container.repos.items.update(MALT, {"stock_left": 2})
    order_id = await cooking(flow)
    assert (await container.repos.items.get(CHAPMAN)).stock_left == 3
    question = await reported(client, order_id, replacement={"item_id": MALT}, sold_out=True)
    chapman = await container.repos.items.get(CHAPMAN)
    assert (chapman.stock_left, chapman.is_available) == (0, False)  # nobody else can order it either
    await container.repos.items.update(MALT, {"stock_left": 1})  # another customer bought one
    r = await answer(client, order_id, question["id"], "accept")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "item_unavailable")
    assert (await flow.get(order_id))["changes"][0]["state"] == "waiting"  # they can still choose
    await container.repos.items.update(MALT, {"stock_left": 2})
    await answered(client, order_id, question["id"], "accept")
    malt = await container.repos.items.get(MALT)
    assert (malt.stock_left, malt.is_available) == (0, False)
    # The shop calls the rest off: the Malt goes back, the Chapman that was never there does not.
    r = await client.post(
        f"/v1/partner/restaurants/{SHOP}/orders/{order_id}/reject",
        json={"reason": "The kitchen has no light"},
        headers=auth("kitchen"),
    )
    assert r.status_code == 200, r.text
    assert (await container.repos.items.get(MALT)).stock_left == 2
    assert (await container.repos.items.get(CHAPMAN)).stock_left == 0
    await even(client)


# ----------------------------------------------------------------------------------- the money, in any order of events
class Numbered(FakePaystack):
    """Gives every refund a number of its own, as Paystack does."""

    def __init__(self) -> None:
        super().__init__()
        self.made = 0

    def __call__(self, request):
        answer = super().__call__(request)
        if request.url.path == "/refund" and request.method == "POST":
            self.made += 1
            return httpx.Response(
                200, json={"status": True, "data": {"id": 700 + self.made, "status": "pending"}}
            )
        return answer


@pytest.mark.parametrize("first", ["the item's", "the order's"])
async def test_called_off_after_something_was_paid_back(flow, client, container, first):
    """Two refunds are on their way at Paystack. The order is refunded once its own has arrived, whichever comes first."""
    order, ref = await paid_by_paystack(flow, client, container, Numbered())
    order_id = order["id"]
    await flow.accept(order_id)
    question = await reported(client, order_id)
    await answered(client, order_id, question["id"], "remove")
    r = await client.post(
        f"/v1/partner/restaurants/{SHOP}/orders/{order_id}/reject",
        json={"reason": "No light"},
        headers=auth("kitchen"),
    )
    assert r.status_code == 200, r.text
    item, rest = await refunds(container, order_id)
    assert (item.reason_code, rest.reason_code) == ("item_removed", "shop_cannot_fulfil")
    assert (item.amount_kobo, rest.amount_kobo) == (FOR_BOTH, TOTAL - FOR_BOTH)
    assert item.status == rest.status == "processing"
    for refund in (item, rest) if first == "the item's" else (rest, item):
        status = (await flow.get(order_id))["status"]
        event = refund_event(ref, refund.amount_kobo, "processed")
        await paystack_event(
            client, "refund.processed", {**event, "refund_reference": refund.id}
        )  # each has its own
        now = await flow.get(order_id)
        if refund.id == item.id:
            assert now["status"] == status  # it changes nothing about the order
            assert "for what was sold out in" in sent_to(container, "customer")[-1].body
        else:
            assert now["status"] == "refunded" and now["refund_total_kobo"] == TOTAL - FOR_BOTH
    await even(client)


async def test_the_refund_still_comes_when_its_event_was_lost(flow, client, container, monkeypatch):
    """The server was replaced at the wrong moment. The order is completed and settled before anybody notices."""
    order_id = await cooking(flow)
    question = await reported(client, order_id)

    async def lost(payload):
        return None

    monkeypatch.setitem(container.handlers._handlers, "order.item_changed", [lost])
    await answered(client, order_id, question["id"], "remove")
    assert await refunds(container, order_id) == []
    monkeypatch.undo()
    done = await finish(flow, client, order_id)
    assert done["status"] == "completed"
    assert (await books(client))["liability:customer_funds"] == FOR_BOTH  # still theirs
    assert (await flow.sweep())["changes_finished"] == 0  # give the event a moment
    await flow.later(order_id, minutes=5)
    assert (await flow.sweep())["changes_finished"] == 1
    [refund] = await refunds(container, order_id)
    assert (refund.amount_kobo, refund.status) == (FOR_BOTH, "succeeded")
    now = await flow.get(order_id)
    assert now["status"] == "completed" and now["refund_total_kobo"] == 0
    assert (await flow.doc(order_id)).change_due_at is None
    assert (await flow.sweep())["changes_finished"] == 0
    await even(client)


async def test_the_sweep_answers_for_a_lost_timer(flow, client, container):
    order_id = await cooking(flow)
    await reported(client, order_id)
    assert (await flow.sweep())["changes_finished"] == 0
    await flow.later(order_id, minutes=11)
    assert (await flow.sweep())["changes_finished"] == 1
    now = await flow.get(order_id)
    assert now["changes"][0]["state"] == "removed" and now["breakdown"]["total_kobo"] == TOTAL - FOR_BOTH
    assert len(await refunds(container, order_id)) == 1


async def test_the_sweep_goes_on(flow, client, container, monkeypatch):
    """One order can't be finished, another has nothing left to do: neither keeps the third waiting."""
    odd, stale, usual = [await cooking(flow) for _ in range(3)]
    for order_id in (odd, usual):
        await reported(client, order_id)
    for order_id in (odd, stale, usual):
        await flow.later(order_id, minutes=11)
    await container.repos.orders.update(stale, {"change_due_at": datetime.now(UTC) - timedelta(hours=1)})
    real = container.changes.time_is_up

    async def breaks(payload):
        if payload["order_id"] == odd:
            raise RuntimeError("no light")
        await real(payload)

    monkeypatch.setattr(container.changes, "time_is_up", breaks)
    assert (await flow.sweep())["changes_finished"] == 2
    assert (await flow.get(usual))["changes"][0]["state"] == "removed"
    assert (await flow.doc(stale)).change_due_at is None
    monkeypatch.undo()
    assert (await flow.sweep())["changes_finished"] == 1
    assert (await flow.get(odd))["changes"][0]["state"] == "removed"


async def test_the_bank_took_the_payment_back(flow, client, container):
    """There is nothing left to refund: it is tried again later, and does not stop anything else."""
    order_id = await cooking(flow)
    question = await reported(client, order_id)
    async with container.db.transaction() as s:
        await s.execute(update(PaymentRecord).values(refunded_kobo=TOTAL))
    now = await answered(client, order_id, question["id"], "remove")
    assert now["breakdown"]["total_kobo"] == TOTAL - FOR_BOTH
    assert await refunds(container, order_id) == []
    due = (await flow.doc(order_id)).change_due_at
    assert due is not None and due > datetime.now(UTC) + timedelta(hours=5)


async def test_it_is_called_off_while_they_choose(flow, client, container):
    """Nobody has to answer any more, and the old question can't be answered."""
    order_id = await cooking(flow)
    question = await reported(client, order_id)
    r = await client.post(
        f"/v1/partner/restaurants/{SHOP}/orders/{order_id}/reject",
        json={"reason": "No light"},
        headers=auth("kitchen"),
    )
    assert r.status_code == 200, r.text
    now = await flow.get(order_id)
    assert now["status"] == "refunded" and now["refund_total_kobo"] == TOTAL
    assert now["changes"][0]["state"] == "withdrawn" and now["changes"][0]["choices"] == []
    assert (await flow.doc(order_id)).change_due_at is None
    assert (await answer(client, order_id, question["id"], "remove")).status_code == 409
    await flow.later(order_id, minutes=11)
    await container.changes.time_is_up({"order_id": order_id, "change_id": question["id"]})
    assert len(await refunds(container, order_id)) == 1
    await even(client)


async def test_our_team_calls_it_off_while_they_answer(flow, client, container, monkeypatch):
    """The same moment, two servers: what goes back is worked out for the order as it is then, not as it was read."""
    order_id = await cooking(flow)
    question = await reported(client, order_id)
    real = container.payments.taken

    async def taken(order):
        found = await real(order)
        if (await flow.doc(order_id)).changes[0].state == "waiting":
            await answered(client, order_id, question["id"], "remove")
        return found

    monkeypatch.setattr(container.payments, "taken", taken)
    r = await client.post(
        f"/v1/admin/orders/{order_id}/transition",
        json={"to": "refund_pending", "reason": "The shop called: no power"},
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    amounts = [r.amount_kobo for r in await refunds(container, order_id)]
    assert sorted(amounts) == [FOR_BOTH, TOTAL - FOR_BOTH]


@pytest.mark.parametrize("voucher", ["JOLLOF20", "YUMMYLUNCH", "FREEDELIVERY", "WELCOME500"])
async def test_a_discount_shrinks_with_the_food(flow, client, container, voucher):
    order_id = await cooking(flow, voucher=voucher)
    before = (await flow.get(order_id))["breakdown"]
    question = await reported(client, order_id)
    after = (await answered(client, order_id, question["id"], "remove"))["breakdown"]
    assert after["discount_kobo"] < before["discount_kobo"] or voucher == "FREEDELIVERY"
    [refund] = await refunds(container, order_id)
    assert refund.amount_kobo == before["total_kobo"] - after["total_kobo"]
    assert (await finish(flow, client, order_id))["status"] == "completed"
    accounts = await even(client)
    terms = (await flow.doc(order_id)).settlement
    assert accounts[SHOP_ACCOUNT] == terms.restaurant_earning_kobo


async def test_a_member_of_plus(flow, client, container):
    await join_plus(client)
    order_id = await cooking(flow)
    before = (await flow.get(order_id))["breakdown"]
    assert before["delivery_fee_kobo"] == 0
    question = await reported(client, order_id, line=0, item=JOLLOF)
    after = (await answered(client, order_id, question["id"], "remove"))["breakdown"]
    assert after["delivery_fee_kobo"] == 0  # free for the order they made, also when the shop has less of it
    assert (await finish(flow, client, order_id))["status"] == "completed"
    await even(client)


async def test_receipts_and_points_are_about_what_they_got(flow, client, container):
    order_id = await cooking(flow)
    printed = (await client.post(f"/v1/orders/{order_id}/receipt", headers=auth("customer"))).json()
    assert printed["total_kobo"] == TOTAL and printed["summary"] == []
    question = await reported(client, order_id)
    await answered(client, order_id, question["id"], "remove")
    receipt = (await client.get(f"/v1/orders/{order_id}/receipt", headers=auth("customer"))).json()
    assert receipt["total_kobo"] == TOTAL - FOR_BOTH and [x["name"] for x in receipt["lines"]] == [
        "Party Jollof Rice"
    ]
    assert receipt["summary"] == ["2 × Chapman: sold out, ₦5,268.75 goes back to you separately"]
    assert receipt["refunded_kobo"] == 0
    assert (receipt["print_count"], receipt["issued_at"]) == (1, printed["issued_at"])
    kept = (await client.get("/v1/receipts", headers=auth("customer"))).json()
    assert [x["total_kobo"] for x in kept] == [TOTAL - FOR_BOTH]
    await finish(flow, client, order_id)
    rewards = (await client.get("/v1/rewards", headers=auth("customer"))).json()
    [earned] = [entry for entry in rewards["history"] if entry["order_id"] == order_id]
    assert earned["points"] == (TOTAL - FOR_BOTH) // 10_000  # one for every ₦100


# -------------------------------------------------------------------------------------------------- a group of friends
async def test_everybody_paid_their_own_share(flow, client, container):
    """What Bayo ordered is sold out: the host answers, Bayo's own payment gets it back, and Bayo hears of it."""
    placed = await paid_up(client)
    order_id = placed["order"]["id"]
    await flow.accept(order_id)
    order = await flow.doc(order_id)
    at = next(i for i, line in enumerate(order.lines) if line.member_uid == "cust-2")
    assert "member_uid" not in str(await flow.get(order_id))
    question = await reported(client, order_id, line=at, replacement={"item_id": MALT})
    assert (await answer(client, order_id, question["id"], "remove", who="customer2")).status_code == 404
    before = {p["reference"]: p for p in await container.payments.group_share_payments(order_id)}
    now = await answered(client, order_id, question["id"], "remove")
    back = now["changes"][0]["refund_kobo"]
    assert back > 0
    group = await container.repos.group_orders.get(placed["id"])
    theirs = group.share("cust-2").payment_reference
    after = {p["reference"]: p for p in await container.payments.group_share_payments(order_id)}
    assert {ref: p["refunded_kobo"] for ref, p in after.items()} == dict.fromkeys(before, 0) | {theirs: back}
    titles = [n.title for n in container.notifier.sent if n.recipient_uid == "cust-2"]
    assert "Chapman is off the group order" in titles and "Refund paid" in titles
    await finish(flow, client, order_id)
    await even(client)
    rewards = (await client.get("/v1/rewards", headers=auth("customer2"))).json()
    [earned] = [entry for entry in rewards["history"] if entry["order_id"] == order_id]
    assert earned["points"] == (before[theirs]["amount_kobo"] - back) // 10_000  # for what they really spent


async def test_the_host_is_not_promised_a_friends_money(flow, client, container):
    g = await create(client)
    await join(client, g["code"], "customer2")
    meal = {"item_id": "jj-ofada", "quantity": 1}
    await add(client, g["id"], "customer", meal)
    await add(client, g["id"], "customer2", {"item_id": CHAPMAN, "quantity": 2})
    order_id = (await place(client, g["id"]))["order"]["id"]
    for who in ("customer2", "customer"):
        await card(client, await pay(client, g["id"], who))
    await flow.accept(order_id)
    at = next(i for i, x in enumerate((await flow.doc(order_id)).lines) if x.member_uid == "cust-2")
    question = await reported(client, order_id, line=at)
    asked = [n.body for n in container.notifier.sent if n.recipient_uid == "cust-1"][-1]
    assert "whoever paid for it gets" in asked
    now = await answered(client, order_id, question["id"], "remove")
    assert "goes back to whoever paid for it" in now["changes"][0]["text"]
    r = await client.get(f"/v1/orders/{order_id}/events", headers=auth("customer"))
    told = [e["text"] for e in r.json()]
    assert any("goes back to whoever paid for it" in text for text in told), told


async def test_a_group_order_that_is_called_off_later(flow, client, container):
    """One refund went to one friend already: everybody gets the rest of theirs, and the order is refunded."""
    placed = await paid_up(client)
    order_id = placed["order"]["id"]
    await flow.accept(order_id)
    order = await flow.doc(order_id)
    at = next(i for i, line in enumerate(order.lines) if line.member_uid == "cust-2")
    question = await reported(client, order_id, line=at)
    await answered(client, order_id, question["id"], "remove")
    r = await client.post(
        f"/v1/partner/restaurants/{SHOP}/orders/{order_id}/reject",
        json={"reason": "No light"},
        headers=auth("kitchen"),
    )
    assert r.status_code == 200, r.text
    payments = await container.payments.group_share_payments(order_id)
    assert all(p["refunded_kobo"] == p["amount_kobo"] for p in payments)
    now = await flow.get(order_id)
    assert now["status"] == "refunded"
    assert now["refund_total_kobo"] == now["breakdown"]["total_kobo"]
    await even(client)


async def test_one_of_them_paid_for_everybody_else(flow, client, container):
    """The host covered the rest: what comes back for Bayo's drinks goes to the host's payment."""
    g = await three_friends(client)
    placed = await place(client, g["id"])
    await card(client, await pay(client, g["id"], "customer3"))
    await card(client, await pay(client, g["id"], "customer", rest=True))
    order_id = placed["order"]["id"]
    await flow.accept(order_id)
    order = await flow.doc(order_id)
    at = next(i for i, line in enumerate(order.lines) if line.member_uid == "cust-2")
    question = await reported(client, order_id, line=at)
    now = await answered(client, order_id, question["id"], "remove")
    payments = await container.payments.group_share_payments(order_id)
    paid_back = {p["customer_id"]: p["refunded_kobo"] for p in payments}
    assert paid_back == {"cust-3": 0, "cust-1": now["changes"][0]["refund_kobo"]}
    await finish(flow, client, order_id)
    await even(client)
