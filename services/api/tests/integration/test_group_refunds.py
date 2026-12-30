"""Refunds of an order that friends paid for together (ADR-0041). Each of them has their own payment, and somebody can pay
twice, or for more than was open by then: what goes back, and what the order waits for, is worked out payment by payment."""

from __future__ import annotations

from datetime import timedelta

import pytest
from test_group_orders import card, pay, place, three_friends, view
from test_money_fixes import paystack_event, refund_event, refunds, use_paystack
from test_order_changes import answered, reported
from test_refund_attempts import Bank, retry
from test_refund_endings import by_payer
from test_refund_journeys import ask, books, decide

from conftest import auth

FUNDS = "liability:customer_funds"
BOTH = pytest.mark.parametrize("fails", [False, True])


async def page(client, gid: str, who: str, *, rest: bool = False) -> str:
    """Somebody opens Paystack's page for their share, or for all that is still open."""
    r = await pay(client, gid, who, "paystack", rest=rest)
    assert r.status_code == 200, r.text
    return r.json()["payment"]["reference"]


async def paid(client, bank: Bank, ref: str) -> None:
    r = await paystack_event(client, "charge.success", {"id": bank.number(ref), "reference": ref})
    assert r.status_code == 200, r.text


async def ends(client, made: dict, status: str = "processed") -> None:
    """Paystack is done with a refund that it made for us, and says so."""
    made["status"] = status
    said = refund_event(made["transaction_reference"], made["amount"], status)
    r = await paystack_event(client, f"refund.{status}", said | {"refund_reference": str(made["id"])})
    assert r.status_code == 200, r.text


async def all_end(client, bank: Bank) -> None:
    for made in bank.made:
        if made["status"] in ("pending", "processing"):
            await ends(client, made)


def back(bank: Bank) -> dict[str, int]:
    """What really went back of every payment."""
    return {
        ref: sum(
            m["amount"] for m in bank.made if m["transaction_reference"] == ref and m["status"] == "processed"
        )
        for ref in bank.amounts
    }


async def turned_down(client, order_id: str) -> None:
    r = await client.post(
        f"/v1/partner/restaurants/r-jollof-junction/orders/{order_id}/reject",
        json={"reason": "Out of rice"},
        headers=auth("kitchen"),
    )
    assert r.status_code == 200, r.text


async def bill(client, container) -> tuple[Bank, str, dict]:
    """Three friends placed an order, and nobody has paid yet."""
    bank = Bank()
    use_paystack(container, bank)
    group = await three_friends(client)
    return bank, group["id"], await place(client, group["id"])


async def everybody_has_everything(flow, client, bank: Bank, order_id: str, total: int) -> None:
    now = await flow.get(order_id)
    assert (now["status"], now["refund_total_kobo"]) == ("refunded", total)
    assert back(bank) == bank.amounts
    after = await books(client)
    assert (after[FUNDS], after["cash:paystack"]) == (0, 0)


@BOTH
async def test_something_was_sold_out_and_then_the_order_is_called_off(flow, client, container, fails):
    """The refund for the drinks did not go through at first. It is still owed next to the rest of the order."""
    bank, gid, placed = await bill(client, container)
    order_id = placed["order"]["id"]
    for who in ("customer2", "customer3", "customer"):
        await paid(client, bank, await page(client, gid, who))
    await flow.accept(order_id)
    lines = (await flow.doc(order_id)).lines
    question = await reported(client, order_id, line=[x.member_uid for x in lines].index("cust-2"))
    await answered(client, order_id, question["id"], "remove")
    await ends(client, bank.made[0], "failed" if fails else "processed")
    smaller = (await flow.get(order_id))["breakdown"]["total_kobo"]
    assert smaller == placed["total_kobo"] - bank.made[0]["amount"]
    await turned_down(client, order_id)
    await all_end(client, bank)
    if fails:
        [drinks] = [r for r in await refunds(container, order_id) if r.reason_code == "item_removed"]
        assert (await retry(client, drinks.id)).json()["status"] == "processing"
        await all_end(client, bank)
    await everybody_has_everything(flow, client, bank, order_id, smaller)


@BOTH
async def test_a_share_that_was_paid_twice(flow, client, container, fails):
    """The second payment goes back at once, or has to be tried again after the order was called off."""
    bank, gid, placed = await bill(client, container)
    order_id = placed["order"]["id"]
    for ref in [await page(client, gid, "customer2") for _ in range(2)]:
        await paid(client, bank, ref)
    [twice] = bank.made
    await ends(client, twice, "failed" if fails else "processed")
    for who in ("customer3", "customer"):
        await paid(client, bank, await page(client, gid, who))
    assert (await flow.get(order_id))["status"] == "submitted_to_restaurant"
    await turned_down(client, order_id)
    await all_end(client, bank)
    if fails:
        [second] = [r for r in await refunds(container, order_id) if r.reason_code == "duplicate_payment"]
        assert (await retry(client, second.id)).json()["status"] == "processing"
        await all_end(client, bank)
    await everybody_has_everything(flow, client, bank, order_id, placed["total_kobo"])


@pytest.mark.parametrize("lost", [False, True], ids=["both are written", "the sweep finds the rest"])
async def test_two_refunds_of_a_payment_in_the_same_moment(flow, client, container, monkeypatch, lost):
    """The host paid for everybody, and Bayo had paid too. Bayo's part of the host's money goes back, and in that moment the
    host calls the order off: neither of the two refunds knows of the other, and together they are all of the money."""
    gid = (await three_friends(client))["id"]
    order_id = (await place(client, gid))["order"]["id"]
    whole = await pay(client, gid, "customer", rest=True)
    await card(client, await pay(client, gid, "customer2"))
    groups, payments = container.groups, container.payments
    refund, listed, first = groups._refund_payment, payments.group_share_payments, []

    async def at_once(oid, pid, kobo, **more):
        if ":excess:" in more["key"] and not first:
            first.append(lambda: refund(oid, pid, kobo, **more))
            r = await client.post(f"/v1/group-orders/{gid}/cancel", headers=auth("customer"))
            assert r.status_code == 200, r.text
        if not (lost and ":cancelled:" in more["key"]):
            await refund(oid, pid, kobo, **more)

    async def read(oid):
        rows = await listed(oid)
        if len(first) == 1:
            first.append(None)
            await first[0]()  # written down after the cancellation has read what is left
        return rows

    async def stopped(payload):
        """The server stops before the order hears that everybody has paid (it would give the money back as well)."""

    monkeypatch.setattr(groups, "_refund_payment", at_once)
    monkeypatch.setattr(payments, "group_share_payments", read)
    if lost:
        monkeypatch.setattr(container.orders, "on_payment_succeeded", stopped)
    await card(client, whole)
    assert (await flow.doc(order_id)).status == "cancelled" and len(first) == 2
    now = timedelta(seconds=-60)
    assert (await container.orders.repair_lost_events(now))["late_payments_refunded"] == (2 if lost else 0)
    rows = await listed(order_id)
    assert len(rows) == 2 and all(r["refunded_kobo"] == r["amount_kobo"] for r in rows)
    assert (await books(client))[FUNDS] == 0
    assert (await container.orders.repair_lost_events(now))["late_payments_refunded"] == 0
    assert "Everyone has paid" not in flow.told("customer2")


async def test_two_servers_give_the_money_of_an_order_back(flow, client, container, monkeypatch):
    """The news that it is over comes twice. One server writes the first friend's part down just while the other one counts what
    is left to give back: everybody still gets all of theirs."""
    bank, gid, placed = await bill(client, container)
    order_id = placed["order"]["id"]
    for who in ("customer2", "customer3", "customer"):
        await paid(client, bank, await page(client, gid, who))
    payments = container.payments
    give, count, asked, first = payments.give_back, payments._room, [], []

    async def heard(wanted, kobo, key, **more):
        asked.append((wanted, key))
        return await give(wanted, kobo, key, **more)

    async def counted(s, order, shares):
        if asked and not first:
            first.append(shares[0].id)
            wanted, key = asked[0]
            await payments._create_refund(
                wanted,
                shares[0].amount_kobo,
                f"{key}:{shares[0].id}",
                approved=True,
                payment_id=shares[0].id,
                process=False,
            )
        return await count(s, order, shares)

    monkeypatch.setattr(payments, "give_back", heard)
    monkeypatch.setattr(payments, "_room", counted)
    await turned_down(client, order_id)
    assert first and len(await refunds(container, order_id)) == 3
    await all_end(client, bank)
    await everybody_has_everything(flow, client, bank, order_id, placed["total_kobo"])


async def test_the_news_of_the_second_payment_comes_after_the_order_ended(flow, client, container, pubsub):
    bank, gid, placed = await bill(client, container)
    order_id = placed["order"]["id"]
    first, second = await page(client, gid, "customer2"), await page(client, gid, "customer2")
    await paid(client, bank, first)
    await pubsub.deliver()
    await paid(client, bank, second)
    [late], pubsub.waiting = pubsub.waiting, []
    for who in ("customer3", "customer"):
        await paid(client, bank, await page(client, gid, who))
        await pubsub.deliver()
    await turned_down(client, order_id)
    await pubsub.deliver()
    pubsub.waiting.append(late)
    await pubsub.deliver()
    await all_end(client, bank)
    await pubsub.deliver()
    await everybody_has_everything(flow, client, bank, order_id, placed["total_kobo"])


async def host_paid_too_much(client, bank: Bank, gid: str, friends: tuple[str, ...]) -> dict[str, str]:
    """The host pays all that is open. While that page is open, these friends pay their own shares after all: what the host
    paid for them goes back at once."""
    refs = {"customer": await page(client, gid, "customer", rest=True)}
    for who in friends:
        refs[who] = await page(client, gid, who)
        await paid(client, bank, refs[who])
    await paid(client, bank, refs["customer"])
    await all_end(client, bank)
    return refs


@pytest.mark.parametrize("friends", [(), ("customer2",), ("customer2", "customer3")])
async def test_an_order_waits_for_the_hosts_part_too(flow, client, container, friends):
    """What the host got back before had nothing to do with it."""
    bank, gid, placed = await bill(client, container)
    order_id, total = placed["order"]["id"], placed["total_kobo"]
    refs = await host_paid_too_much(client, bank, gid, friends)
    assert (await flow.get(order_id))["status"] == "submitted_to_restaurant"
    before = len(bank.made)
    await turned_down(client, order_id)
    theirs = {m["transaction_reference"]: m for m in bank.made[before:]}
    assert set(theirs) == set(refs.values())
    for who in friends:
        await ends(client, theirs[refs[who]])
    await ends(client, theirs[refs["customer"]], "failed")
    now = await flow.get(order_id)
    assert (now["status"], now["refund_total_kobo"]) == ("refund_pending", 0)
    [row] = [r for r in await refunds(container, order_id) if r.status == "failed"]
    assert (await retry(client, row.id)).status_code == 200
    await all_end(client, bank)
    await everybody_has_everything(flow, client, bank, order_id, total)


async def test_an_order_waits_until_finance_has_decided_about_the_hosts_part(flow, client, container):
    bank, gid, placed = await bill(client, container)
    order_id = placed["order"]["id"]
    await host_paid_too_much(client, bank, gid, ("customer2", "customer3"))
    await flow.deliver(order_id)
    assert (await ask(client, order_id, refund_amount_kobo=300_000)).status_code == 200
    open_ones = {who: rid for who, rid in (await by_payer(container, order_id)).items()}
    for who in ("customer2", "customer3"):
        assert (await decide(client, open_ones[who])).status_code == 200
    await all_end(client, bank)
    assert (await flow.get(order_id))["status"] == "refund_pending"
    [last] = [r for r in await refunds(container, order_id) if r.status == "requested"]
    assert (await decide(client, last.id)).status_code == 200
    await all_end(client, bank)
    now = await flow.get(order_id)
    assert (now["status"], now["refund_total_kobo"]) == ("partially_refunded", 300_000)


@pytest.mark.parametrize(("who", "name"), [("customer2", "Bayo"), ("customer", "Ada")])
async def test_nobody_pays_for_somebody_else_by_mistake(client, container, who, name):
    """They had paid their share, and the app still showed the button: the second payment goes back, the host's as well."""
    group = await three_friends(client)
    placed = await place(client, group["id"])
    share = next(s["amount_kobo"] for s in placed["shares"] if s["name"] == name)
    for response in [await pay(client, group["id"], who) for _ in range(2)]:
        await card(client, response)
    rows = await refunds(container, placed["order"]["id"])
    assert [(r.reason_code, r.amount_kobo) for r in rows] == [("duplicate_payment", share)]
    now = await view(client, group["id"])
    assert [s["name"] for s in now["shares"] if s["status"] == "paid"] == [name]


async def test_finance_says_no_and_our_team_asks_again(flow, client, container):
    """For the friends nothing has changed: the order is not coming, and they heard so."""
    group = await three_friends(client)
    order_id = (await place(client, group["id"]))["order"]["id"]
    for who in ("customer", "customer2", "customer3"):
        await card(client, await pay(client, group["id"], who))
    for reason in ("The shop is closed", "It really is closed"):
        r = await ask(client, order_id, reason=reason)
        assert r.status_code == 200, r.text
        for row in await refunds(container, order_id):
            if row.status == "requested":
                r = await decide(client, row.id, approve=False, note="Ask the shop first")
                assert r.status_code == 200, r.text
    assert flow.told("customer2").count("Group order called off") == 1
