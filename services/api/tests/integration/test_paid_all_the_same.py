"""An order ended early, and neither the shop that cooked it nor the rider who came was to blame: we pay them all the same
(ADR-0041). Once for the order, however often its refund is asked for, and whoever was first to give the money back."""

from __future__ import annotations

import pytest
from test_chargebacks import FUNDS, bank_takes, rider_account
from test_group_orders import paid_up
from test_money_fixes import paid_by_paystack, paystack_event, refund_event, refunds
from test_order_watch import nobody_online
from test_refund_attempts import Bank
from test_refund_journeys import SHOP_ACCOUNT, ask, books, decide
from test_settlements import connect_bank
from test_what_stopped import loses

from conftest import PRINCIPALS, auth, who_is
from gudmeal_api.domain.money import format_naira

WHY = "cancelled_after_preparation"


async def at_the_shop(flow, client, order_id: str) -> str:
    """The food is ready, and the rider is there."""
    await flow.accept(order_id)
    rider = await flow.take(order_id)
    await flow.ready(order_id)
    r = await client.post(
        f"/v1/rider/deliveries/{order_id}/arrived", json={"where": "shop"}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text
    return rider


async def called_off(client, container, order_id: str) -> list:
    """The team ends the order: its refunds, which finance has to agree to."""
    r = await ask(client, order_id, reason_code=WHY)
    assert r.status_code == 200, r.text
    return [row for row in await refunds(container, order_id) if row.status == "requested"]


async def paid_once(flow, client, order_id: str, rider: str) -> dict[str, int]:
    terms, after = (await flow.doc(order_id)).settlement, await books(client)
    assert after[SHOP_ACCOUNT] == terms.restaurant_earning_kobo
    assert after[rider_account(rider)] == terms.rider_pay_kobo
    earned = (await client.get("/v1/rider/earnings", headers=auth(rider))).json()
    assert earned["earned_last_7_days_kobo"] == earned["balance_kobo"] == terms.rider_pay_kobo
    if (await flow.doc(order_id)).settled_at is None:
        for who, kobo in (("owner", terms.restaurant_earning_kobo), (rider, terms.rider_pay_kobo)):
            [said] = news_of_pay(flow, who)
            assert format_naira(kobo) in said
    return after


async def on_their_list(client, rider: str, order_id: str) -> int:
    jobs = (await client.get("/v1/rider/deliveries?active=false", headers=auth(rider))).json()
    return next(job["earned_kobo"] for job in jobs if job["id"] == order_id)


def news_of_pay(flow, who: str) -> list[str]:
    uid = PRINCIPALS[who].uid
    return [n.body for n in flow.c.notifier.sent if n.recipient_uid == uid and "ou are paid" in n.title]


async def held_up(flow, client, container) -> tuple[str, str, str, int]:
    """Finance agreed, so shop and rider have their pay. The refund waits for the customer's bank account."""
    fake = Bank()
    order, ref = await paid_by_paystack(flow, client, container, fake)
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    rider = await at_the_shop(flow, client, order_id)
    [row] = await called_off(client, container, order_id)
    assert (await decide(client, row.id)).status_code == 200
    fake.made[0]["status"] = "needs-attention"
    await paystack_event(client, "refund.needs-attention", refund_event(ref, total, "needs-attention"))
    await paid_once(flow, client, order_id, rider)
    return order_id, ref, rider, total


async def test_a_friends_part_is_refused_and_asked_for_again(flow, client, container):
    order_id = (await paid_up(client))["order"]["id"]
    rider = await at_the_shop(flow, client, order_id)
    rows = await called_off(client, container, order_id)
    assert [bool(r.shop_kobo and r.rider_kobo) for r in rows] == [True, False, False]
    for row in rows:
        await decide(client, row.id, row is not rows[-1], note="Not this one")
    assert (await flow.get(order_id))["status"] == "disputed"
    await paid_once(flow, client, order_id, rider)
    [again] = await called_off(client, container, order_id)
    assert (again.shop_kobo, again.rider_kobo) == (rows[0].shop_kobo, rows[0].rider_kobo)
    assert (await decide(client, again.id)).status_code == 200
    assert (await flow.get(order_id))["status"] == "refunded"
    assert (await paid_once(flow, client, order_id, rider))[FUNDS] == 0


async def left_by_the_bank(container, order_id: str):
    """What the bank did not take of a refund that can't go out any more: finance looks at it again."""
    [rest] = [r for r in await refunds(container, order_id) if r.status == "requested"]
    return rest


async def test_the_bank_takes_a_part_and_finance_agrees_to_the_rest(flow, client, container):
    order_id, ref, rider, total = await held_up(flow, client, container)
    await bank_takes(client, ref, total * 40 // 100)
    rest = await left_by_the_bank(container, order_id)
    assert (rest.reason_code, rest.amount_kobo) == (WHY, total - total * 40 // 100)
    assert (await flow.get(order_id))["status"] == "refund_pending"  # the order waits for it
    assert (await decide(client, rest.id)).status_code == 200
    await paystack_event(client, "refund.processed", refund_event(ref, rest.amount_kobo, "processed"))
    assert (await flow.get(order_id))["status"] == "refunded"
    after = await paid_once(flow, client, order_id, rider)
    assert (after[FUNDS], after["cash:paystack"]) == (0, 0)


async def test_the_rider_sees_what_each_job_brought(flow, client, container):
    """An order that ended early stood in their list with its full pay, whether they had got it or not."""
    done, ended = [(await flow.paid_order())["id"] for _ in range(2)]
    await flow.deliver(done)
    order = await flow.doc(done)
    assert await on_their_list(client, who_is(order.rider_id), done) == order.settlement.rider_pay_kobo > 0
    rider = await at_the_shop(flow, client, ended)
    [row] = await called_off(client, container, ended)
    assert await on_their_list(client, rider, ended) == 0  # nobody has agreed to it yet
    assert (await decide(client, row.id)).status_code == 200
    assert await on_their_list(client, rider, ended) == (await flow.doc(ended)).settlement.rider_pay_kobo


async def test_it_did_arrive_after_all(flow, client, container):
    """Finance says no to the rest. The team completes the order, which pays the shop and the rider as usual: what they had
    before goes back."""
    order_id, ref, rider, total = await held_up(flow, client, container)
    taken = total * 40 // 100
    await bank_takes(client, ref, taken)
    rest = await left_by_the_bank(container, order_id)
    await decide(client, rest.id, False, note="The rider has a photo of it")
    assert (await flow.get(order_id))["status"] == "disputed"
    r = await client.post(
        f"/v1/admin/orders/{order_id}/transition",
        json={
            "to": "completed",
            "reason": "It did arrive",
            "confirmation": {"kind": "called_customer", "note": "She has eaten it"},
        },
        headers=auth("ops"),
    )
    assert r.status_code == 200, r.text
    await flow.later(order_id, hours=1)
    await flow.sweep()
    assert (await flow.doc(order_id)).settled_at is not None
    after = await paid_once(flow, client, order_id, rider)
    assert (after[FUNDS], after["cash:paystack"], after["expense:compensation"]) == (0, total - taken, 0)
    await flow.sweep()
    assert await books(client) == after


@pytest.mark.parametrize("agreed", [True, False])
async def test_the_bank_was_faster_than_finance(flow, client, container, agreed):
    """All of the money is back with the customer before finance looks at it. They still say whether the shop and the rider
    are paid for nothing."""
    order, ref = await paid_by_paystack(flow, client, container, Bank())
    rider = await at_the_shop(flow, client, order["id"])
    [row] = await called_off(client, container, order["id"])
    await bank_takes(client, ref, order["breakdown"]["total_kobo"])
    assert (await flow.get(order["id"]))["status"] == "refund_pending"
    assert (await decide(client, row.id, agreed, note="We saw it")).status_code == 200
    assert (await flow.get(order["id"]))["status"] == "refunded"
    if agreed:
        await paid_once(flow, client, order["id"], rider)
    else:
        assert not (await books(client)).get("expense:compensation")
        assert not news_of_pay(flow, "owner") and not news_of_pay(flow, rider)


@pytest.mark.parametrize("lost", [True, False])
@pytest.mark.parametrize("first", ["the bank", "the customer"])
async def test_the_bank_took_everything_and_the_news_got_lost(
    flow, client, container, monkeypatch, lost, first
):
    """No rider was found, and the customer calls the order off. Nobody has to agree, and nothing is left to give back."""
    await nobody_online(container)
    order, ref = await paid_by_paystack(flow, client, container, Bank())
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    await flow.accept(order_id)
    await flow.ready(order_id)
    if first == "the bank":
        await bank_takes(client, ref, total)
    await flow.sweep()
    await flow.later(order_id, minutes=31)
    await flow.sweep()
    with monkeypatch.context() as m:
        if lost:
            loses(m, container, "order.refund_pending")
        r = await client.post(f"/v1/orders/{order_id}/cancel", json={}, headers=auth("customer"))
        assert r.status_code == 200, r.text
    if first == "the customer":
        if not lost:
            await paystack_event(client, "refund.failed", refund_event(ref, total, "failed"))
        await bank_takes(client, ref, total)
    for _ in range(2):
        await flow.later(order_id, minutes=10)
        await flow.sweep()
    assert (await flow.get(order_id))["status"] == "refunded"
    after, earned = await books(client), (await flow.doc(order_id)).settlement.restaurant_earning_kobo
    assert after[SHOP_ACCOUNT] == after["expense:compensation"] == earned
    assert (after[FUNDS], after["cash:paystack"]) == (0, 0)


async def test_a_shop_that_was_paid_ahead_keeps_it(flow, client, container):
    """Paystack sent the shop its share when the customer paid: nothing more comes with its weekly payout."""
    await connect_bank(client)
    order_id = (await flow.paid_order())["id"]
    await at_the_shop(flow, client, order_id)
    [row] = await called_off(client, container, order_id)
    assert (await decide(client, row.id)).status_code == 200
    share = (await flow.doc(order_id)).payment.split_to_business_kobo
    assert share and not (await books(client)).get(SHOP_ACCOUNT)
    [said] = news_of_pay(flow, "owner")
    assert format_naira(share) in said and "Paystack sent it" in said and "weekly" not in said
