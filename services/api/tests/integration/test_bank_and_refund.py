"""Money that can go back from two sides: from us, and from the customer's bank (ADR-0041). Neither asks the other first. Whoever
is faster, the books show all of it, an order is paid back once, and finance hears of what went back twice."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select
from test_chargebacks import FUNDS, arrives, bank_takes, rider_account
from test_group_refunds import all_end, back, bill, ends, page, paid, turned_down
from test_mixed_cart import pay_all, two_orders
from test_money_fixes import (
    make_older,
    paid_by_paystack,
    paystack_event,
    refund_event,
    refunds,
    use_paystack,
)
from test_order_changes import answered, reported
from test_refund_attempts import PART, Bank, half_paid_back
from test_refund_endings import by_payer
from test_refund_journeys import BANK, SHOP_ACCOUNT, ask, books, decide, proposal

from conftest import auth, idem
from gudmeal_api.domain.money import format_naira
from gudmeal_api.ledger.tables import RefundRecord

CASH = "cash:paystack"
EITHER = pytest.mark.parametrize("first", ["we", "the bank"])


async def both(client, first: str, made: dict, kobo: int) -> None:
    """Our refund goes through, and the bank takes this much of the same payment."""
    ref = made["transaction_reference"]
    if first == "we":
        await ends(client, made)
        await bank_takes(client, ref, kobo)
    else:
        await bank_takes(client, ref, kobo)
        await ends(client, made)


async def twice(client) -> list[str]:
    """What finance is told about money that went back twice."""
    alerts = (await client.get("/v1/admin/alerts", headers=auth("finance"))).json()["items"]
    return [a["text"] for a in alerts if "went back twice" in a["text"]]


async def cancelled(client, order_id: str) -> str:
    r = await client.post(f"/v1/orders/{order_id}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 200, r.text
    return r.json()["status"]


async def checkout(client, order_id: str) -> str:
    """The customer opens Paystack's page."""
    r = await client.post(
        f"/v1/orders/{order_id}/checkout",
        json={"provider": "paystack"},
        headers={**auth("customer"), **idem()},
    )
    assert r.status_code == 200, r.text
    return r.json()["reference"]


async def sent_by_the_sweep(flow, container) -> None:
    """A few minutes later: refunds that are agreed to and did not go out yet do."""
    await make_older(container, RefundRecord, "decided_at", timedelta(minutes=10))
    await flow.sweep()


# ------------------------------------------------------------------------------------------- both of them pay
@EITHER
async def test_an_order_that_was_cancelled(flow, client, container, first):
    bank = Bank()
    order, ref = await paid_by_paystack(flow, client, container, bank)
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    assert await cancelled(client, order_id) == "refund_pending"
    await both(client, first, bank.made[0], total)
    await flow.sweep()
    now, after = await flow.get(order_id), await books(client)
    assert (now["status"], now["refund_total_kobo"]) == ("refunded", total)
    assert (after[CASH], after[FUNDS], after["expense:refunds"]) == (-total, 0, total)
    [told] = await twice(client)
    assert format_naira(total) in told and ref in told and f"({bank.made[0]['id']})" in told


@EITHER
async def test_a_part_after_the_delivery(flow, client, container, first):
    """The accounts are the same, whoever was first."""
    bank = Bank()
    order, ref, _ = await half_paid_back(flow, client, container, bank)
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    await both(client, first, bank.made[0], total)
    doc, after = await flow.doc(order_id), await books(client)
    assert (after[CASH], after[FUNDS]) == (-PART, 0)
    assert (after["liability:vat"], after["revenue:service_fee"]) == (0, 0)
    assert after[SHOP_ACCOUNT] == doc.settlement.restaurant_earning_kobo
    assert (await flow.get(order_id))["refund_total_kobo"] == total
    assert (await proposal(client, order_id)).json()["left_kobo"] == 0
    [told] = await twice(client)
    assert "₦3,000 went back twice" in told and ref in told


@EITHER
async def test_a_shop_at_fault_pays_for_it_once(flow, client, container, first):
    """The bottle that was missing is the shop's to bear, as finance had agreed. The rest that the bank took is not."""
    bank = Bank()
    order, _ = await paid_by_paystack(flow, client, container, bank)
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    await flow.deliver(order_id)
    earned = (await books(client))[SHOP_ACCOUNT]
    r = await ask(client, order_id, reason_code="missing_item", lines=[{"line": 1, "quantity": 1}])
    assert r.status_code == 200, r.text
    [row] = await refunds(container, order_id)
    assert row.liability == "restaurant" and (await decide(client, row.id)).status_code == 200
    await both(client, first, bank.made[0], total)
    after, one = await books(client), row.amount_kobo
    assert earned - after[SHOP_ACCOUNT] == one - one * 15 // 100  # without our commission
    assert (after[CASH], after[FUNDS], after["liability:vat"]) == (-one, 0, 0)


async def test_a_payment_for_plus_that_its_bank_took_twice(flow, client, container):
    use_paystack(container, Bank())
    container.payments.default_provider = "paystack"
    r = await client.post("/v1/plus/subscribe", json={}, headers={**auth("customer"), **idem()})
    ref = r.json()["payment"]["reference"]
    await paystack_event(client, "charge.success", {"id": 4099, "reference": ref})
    cost = (await books(client))[CASH]
    for number in (2867, 2868):
        await bank_takes(client, ref, cost, number=number)
    after = await books(client)
    assert [after.get(a, 0) for a in (FUNDS, "liability:vat", "revenue:plus")] == [0, 0, 0]
    assert (after[CASH], after["expense:refunds"]) == (-cost, cost)
    assert len(await twice(client)) == 1


# ------------------------------------------------------------------------------------------- ours does not go through
@pytest.mark.parametrize(
    ("percent", "stands"), [(100, "needs-attention"), (40, "failed"), (40, "needs-attention")]
)
async def test_the_bank_was_first_and_ours_does_not_go_through(flow, client, container, percent, stands):
    """It is not sent any more. What the bank left is still the customer's: finance decides about that again."""
    bank = Bank()
    order, ref = await paid_by_paystack(flow, client, container, bank)
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    await cancelled(client, order_id)
    await bank_takes(client, ref, total * percent // 100)
    await ends(client, bank.made[0], stands)
    rows = await refunds(container, order_id)
    assert [r.status for r in rows if r.provider_refund_id] == ["called_off"]
    if percent < 100:
        assert (await flow.get(order_id))["status"] == "refund_pending"
        [rest] = [r for r in rows if r.status == "requested"]
        assert (rest.reason_code, rest.amount_kobo) == ("customer_cancelled", total - total * percent // 100)
        assert (await decide(client, rest.id)).json()["status"] == "processing"
        await ends(client, bank.made[1])
    now, after = await flow.get(order_id), await books(client)
    assert (now["status"], now["refund_total_kobo"]) == ("refunded", total)
    assert (after[CASH], after[FUNDS]) == (0, 0) and not await twice(client)


# ------------------------------------------------------------------------------------------- money that no order needs
@pytest.mark.parametrize("percent", [100, 40])
async def test_a_payment_that_came_too_late(flow, client, container, percent):
    """What the bank left of it goes back by itself."""
    bank = Bank()
    use_paystack(container, bank)
    order = await flow.order()
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    ref = await checkout(client, order_id)
    assert await cancelled(client, order_id) == "cancelled"
    await paid(client, bank, ref)
    await ends(client, bank.made[0], "needs-attention")
    taken = total * percent // 100
    await bank_takes(client, ref, taken)
    await sent_by_the_sweep(flow, container)
    assert [made["amount"] for made in bank.made[1:]] == ([total - taken] if percent < 100 else [])
    await all_end(client, bank)
    after = await books(client)
    assert (after[CASH], after[FUNDS]) == (0, 0) and not await twice(client)
    assert (await flow.get(order_id))["status"] == "cancelled"


@pytest.mark.parametrize("percent", [100, 40])
async def test_a_payment_that_finance_had_not_decided_about(flow, client, container, percent):
    """Another amount came than we had asked for. It never paid for the order, and that can still be paid."""
    bank = Bank()
    use_paystack(container, bank)
    order = await flow.order()
    order_id, came = order["id"], order["breakdown"]["total_kobo"] - 5_000
    bank.arrived = came
    ref = await checkout(client, order_id)
    await paid(client, bank, ref)
    taken = came * percent // 100
    await bank_takes(client, ref, taken)
    after = await books(client)
    assert after.get(CASH, 0) == after.get(FUNDS, 0) == came - taken
    flagged = await client.get("/v1/admin/payments?status=flagged", headers=auth("finance"))
    assert flagged.json() == []  # nothing is left to decide about it
    rest = [(r.reason_code, r.status, r.amount_kobo) for r in await refunds(container, order_id)]
    assert rest == ([("payment_mismatch", "requested", came - taken)] if percent < 100 else [])
    if rest:
        await decide(client, (await refunds(container, order_id))[0].id)
        await ends(client, bank.made[0])
    bank.arrived = None
    again = await checkout(client, order_id)
    await paid(client, bank, again)
    assert (await flow.get(order_id))["status"] == "submitted_to_restaurant"
    await flow.deliver(order_id)
    await flow.later(order_id, hours=1)
    await flow.sweep()
    after = await books(client)
    assert (after[CASH], after[FUNDS]) == (order["breakdown"]["total_kobo"], 0)
    assert len(bank.made) == len(rest) and not (await flow.get(order_id))["refund_total_kobo"]


@pytest.mark.parametrize("arrived", [True, False])
@pytest.mark.parametrize("more", [-100_000, 0, 200_000])
async def test_a_host_who_had_paid_too_much(flow, client, container, more, arrived):
    """A friend paid their own share after all, and the host's money for it had not gone back yet. What the bank takes is that
    first, and only then the price of the order."""
    bank, gid, placed = await bill(client, container)
    order_id, total = placed["order"]["id"], placed["total_kobo"]
    hosts = await page(client, gid, "customer", rest=True)
    await paid(client, bank, await page(client, gid, "customer2"))
    await paid(client, bank, hosts)
    [extra] = bank.made
    await ends(client, extra, "failed")
    await bank_takes(client, hosts, extra["amount"] + more)
    await sent_by_the_sweep(flow, container)
    assert [made["amount"] for made in bank.made[1:]] == ([-more] if more < 0 else [])
    await all_end(client, bank)
    if arrived:
        await flow.accept(order_id)
        rider = await arrives(flow, client, order_id)
        terms, after = (await flow.doc(order_id)).settlement, await books(client)
        assert after[SHOP_ACCOUNT] == terms.restaurant_earning_kobo
        assert after[rider_account(rider)] == terms.rider_pay_kobo
        assert (after[CASH], after[FUNDS]) == (total - max(0, more), 0)
    else:
        await turned_down(client, order_id)
        await all_end(client, bank)
        now, after = await flow.get(order_id), await books(client)
        assert (now["status"], now["refund_total_kobo"]) == ("refunded", total)
        assert (after[CASH], after[FUNDS]) == (0, 0)
    assert not await twice(client)


# ------------------------------------------------------------------------------------------- something is sold out
@pytest.mark.parametrize("percent", [100, 40, 1])
async def test_something_is_sold_out_after_the_bank_took_money(flow, client, container, percent):
    """The customer has the price of it back already, or a part of that. We send what is missing, and ask no more."""
    bank = Bank()
    order, ref = await paid_by_paystack(flow, client, container, bank)
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    await flow.accept(order_id)
    taken = total * percent // 100
    await bank_takes(client, ref, taken)
    question = await reported(client, order_id)
    await answered(client, order_id, question["id"], "remove")
    doc = await flow.doc(order_id)
    [gone] = doc.changes
    assert gone.refund_id is not None and doc.change_due_at is None
    ours = max(0, gone.refund_kobo - taken)
    assert [made["amount"] for made in bank.made] == ([ours] if ours else [])
    await all_end(client, bank)
    await arrives(flow, client, order_id)
    doc, after = await flow.doc(order_id), await books(client)
    assert after[SHOP_ACCOUNT] == doc.settlement.restaurant_earning_kobo
    assert (after[CASH], after[FUNDS]) == (total - taken - ours, 0)


# ------------------------------------------------------------------------------------------- friends who split the bill
async def split(client, container) -> tuple[Bank, str, dict[str, str], int]:
    """Three friends placed an order, and each of them paid their own share."""
    bank, gid, placed = await bill(client, container)
    refs = {}
    for who in ("customer2", "customer3", "customer"):
        refs[who] = await page(client, gid, who)
        await paid(client, bank, refs[who])
    return bank, placed["order"]["id"], refs, placed["total_kobo"]


async def test_a_friend_who_got_it_twice_does_not_shorten_the_others(flow, client, container):
    """The order is called off, and the bank of one of them pays as well."""
    bank, order_id, refs, total = await split(client, container)
    share = bank.amounts[refs["customer2"]]
    await turned_down(client, order_id)
    await bank_takes(client, refs["customer2"], share)
    await all_end(client, bank)
    assert back(bank) == bank.amounts  # from us, each of them has everything
    now, after = await flow.get(order_id), await books(client)
    assert (now["status"], now["refund_total_kobo"]) == ("refunded", total)
    assert (after[CASH], after[FUNDS], after["expense:refunds"]) == (-share, 0, share)
    [told] = await twice(client)
    assert format_naira(share) in told and refs["customer2"] in told


async def test_what_is_left_for_the_others(flow, client, container):
    """One of them has all of their share back, and a part of it twice. That is off the order once."""
    bank, order_id, refs, total = await split(client, container)
    share = bank.amounts[refs["customer2"]]
    await flow.deliver(order_id)
    assert (await ask(client, order_id, refund_amount_kobo=PART)).status_code == 200
    rows = await by_payer(container, order_id)
    assert (await decide(client, rows["customer2"])).status_code == 200
    await bank_takes(client, refs["customer2"], share)
    await all_end(client, bank)
    asked = sum(r.amount_kobo for r in await refunds(container, order_id) if r.status == "requested")
    assert 0 < asked < PART and (await books(client))[CASH] == total - share - (PART - asked)
    waits = (
        await proposal(client, order_id)
    ).json()  # nobody can ask for more while the others are decided about
    assert "not finished yet" in waits["why_not"] and waits["left_kobo"] == 0
    for who in ("customer", "customer3"):
        assert (await decide(client, rows[who])).status_code == 200
    await all_end(client, bank)
    now = (await proposal(client, order_id)).json()
    assert now["why_not"] is None and now["left_kobo"] == total - share - asked
    assert (await books(client))[CASH] == total - share - PART


# ------------------------------------------------------------------------------------------- one payment for several shops
@pytest.mark.parametrize("percent", [100, 70, 30])
async def test_a_cart_that_was_paid_with_one_payment(flow, client, container, percent):
    """A bank takes money of the payment, not of an order: over the orders it adds up."""
    bank = Bank()
    use_paystack(container, bank)
    orders = await two_orders(flow)
    r = await pay_all(client, [o["id"] for o in orders], provider="paystack")
    ref, total = r.json()["reference"], r.json()["amount_kobo"]
    await paid(client, bank, ref)
    taken = total * percent // 100
    await bank_takes(client, ref, taken)
    gone = [(await flow.get(o["id"]))["refund_total_kobo"] or 0 for o in orders]
    assert sum(gone) == taken
    assert all(kobo <= o["breakdown"]["total_kobo"] for kobo, o in zip(gone, orders, strict=True))
    after = await books(client)
    assert after.get(CASH, 0) == after.get(FUNDS, 0) == total - taken and not await twice(client)


async def test_a_cart_of_which_one_order_was_paid_back_before(flow, client, container):
    bank = Bank()
    use_paystack(container, bank)
    meal, pills = await two_orders(flow)
    r = await pay_all(client, [meal["id"], pills["id"]], provider="paystack")
    ref, total = r.json()["reference"], r.json()["amount_kobo"]
    await paid(client, bank, ref)
    await cancelled(client, meal["id"])
    await all_end(client, bank)
    assert (await flow.get(meal["id"]))["status"] == "refunded"
    await bank_takes(client, ref, total)
    one, other = meal["breakdown"]["total_kobo"], pills["breakdown"]["total_kobo"]
    assert (await flow.get(meal["id"]))["refund_total_kobo"] == one
    assert (await flow.get(pills["id"]))["refund_total_kobo"] == other
    after = await books(client)
    assert (after[CASH], after[FUNDS], after["expense:refunds"]) == (-one, 0, one)
    [told] = await twice(client)
    assert format_naira(one) in told


@pytest.mark.parametrize("more", [False, True])
async def test_a_cart_of_which_one_order_is_on_its_way_back(flow, client, container, more):
    """The refund of one order is with Paystack, which does not have that money any more: the bank takes what the other order
    paid. When that is refunded too, only what is left of it goes out, or Paystack would refuse it."""
    bank = Bank()
    use_paystack(container, bank)
    meal, pills = await two_orders(flow)
    r = await pay_all(client, [meal["id"], pills["id"]], provider="paystack")
    one, other = meal["breakdown"]["total_kobo"], pills["breakdown"]["total_kobo"]
    await paid(client, bank, r.json()["reference"])
    await cancelled(client, meal["id"])
    twofold = 100_000 if more else 0
    taken = other + twofold if more else other * 60 // 100
    await bank_takes(client, r.json()["reference"], taken)
    assert (await flow.get(pills["id"]))["refund_total_kobo"] == min(taken, other)
    await cancelled(client, pills["id"])
    assert [made["amount"] for made in bank.made] == ([one] if more else [one, other - taken])
    await all_end(client, bank)
    for order_id, kobo in ((meal["id"], one), (pills["id"], other)):
        now = await flow.get(order_id)
        assert (now["status"], now["refund_total_kobo"]) == ("refunded", kobo)
    after = await books(client)
    assert (after[CASH], after[FUNDS]) == (-twofold, 0)
    assert len(await twice(client)) == int(more)  # more than the other order had paid: that went back twice


async def test_a_cart_whose_payment_did_not_fit(flow, client, container):
    """No order was paid with it. Finance gave it back, and the bank was faster than the form for the account."""
    bank = Bank()
    use_paystack(container, bank)
    meal, pills = await two_orders(flow)
    r = await pay_all(client, [meal["id"], pills["id"]], provider="paystack")
    ref, came = r.json()["reference"], r.json()["amount_kobo"] - 5_000
    bank.arrived = came
    await paid(client, bank, ref)
    [odd] = (await client.get("/v1/admin/payments?status=flagged", headers=auth("finance"))).json()
    r = await client.post(
        f"/v1/admin/payments/{odd['id']}/resolve",
        json={"action": "refund", "note": "They typed it wrong"},
        headers=auth("finance"),
    )
    assert r.status_code == 200, r.text
    [made] = bank.made
    made["status"] = "needs-attention"
    await paystack_event(client, "refund.needs-attention", refund_event(ref, came, "needs-attention"))
    async with container.db.session() as s:
        [row] = await s.scalars(select(RefundRecord))
    assert (row.status, row.order_id, row.amount_kobo) == ("needs_attention", None, came)
    await bank_takes(client, ref, came)
    r = await client.post(
        f"/v1/admin/refunds/{row.id}/bank-details", json=BANK | {"confirm": True}, headers=auth("finance")
    )
    assert r.status_code == 422 and bank.accounts == [], r.text
    after = await books(client)
    assert (after[CASH], after[FUNDS]) == (0, 0)
