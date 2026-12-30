"""The customer's bank takes the money of a payment back (ADR-0041). It is ours to bear: shops and riders are paid for what
they did, the books say where the money went, and nothing is paid back a second time."""

from __future__ import annotations

import pytest
from sqlalchemy import select, update
from test_group_orders import JOLLOF, add, card, create, join, pay, place, three_friends
from test_money_fixes import (
    FakePaystack,
    paid_by_paystack,
    paystack_event,
    refund_event,
    refunds,
    use_paystack,
)
from test_order_changes import answered, reported
from test_refund_journeys import BANK, SHOP_ACCOUNT, ask, books, decide, dispute, proposal

from conftest import PRINCIPALS, auth, idem
from gudmeal_api.ledger.tables import PaymentRecord, RefundRecord

FUNDS = "liability:customer_funds"


async def bank_takes(client, ref: str, kobo: int, number: int = 2867) -> None:
    """The bank decided for the customer."""
    lost = dispute(ref, id=number, status="resolved", resolution="merchant-accepted", refund_amount=kobo)
    r = await paystack_event(client, "charge.dispute.resolve", lost)
    assert r.status_code == 200, r.text


def rider_account(name: str) -> str:
    return f"liability:rider:{PRINCIPALS[name].uid}"


async def arrives(flow, client, order_id: str) -> str:
    """The rest of the way of an order that the shop has accepted."""
    rider = await flow.take(order_id)
    await flow.ready(order_id)
    await flow.collect(order_id, rider)
    code = (await flow.codes(order_id))["delivery_code"]
    r = await client.post(
        f"/v1/rider/deliveries/{order_id}/deliver", json={"code": code}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text
    await flow.later(order_id, hours=1)
    await flow.sweep()
    return rider


async def test_the_rest_of_an_order_that_was_partly_refunded(flow, client, container):
    """The delivery had been paid back. Afterwards nothing of the order is ours, and there is nothing left to give back."""
    order, ref = await paid_by_paystack(flow, client, container, FakePaystack())
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    await flow.deliver(order_id)
    assert (await ask(client, order_id, reason_code="late_delivery")).status_code == 200
    [row] = await refunds(container, order_id)
    await decide(client, row.id)
    await paystack_event(client, "refund.processed", refund_event(ref, row.amount_kobo, "processed"))
    await bank_takes(client, ref, total - row.amount_kobo)
    taken = next(r for r in await refunds(container, order_id) if r.reason_code == "chargeback")
    assert "delivery" in row.parts and "delivery" not in taken.parts
    assert sum(taken.parts.values()) == taken.amount_kobo == total - row.amount_kobo
    after = await books(client)
    assert not any(after[a] for a in ("cash:paystack", FUNDS, "liability:vat", "revenue:service_fee"))
    now = await flow.get(order_id)
    assert (now["status"], now["refund_total_kobo"]) == ("partially_refunded", total)
    assert (await proposal(client, order_id)).json()["left_kobo"] == 0
    assert (await ask(client, order_id, refund_amount_kobo=1)).status_code == 422
    assert (await flow.get(order_id))["status"] == "partially_refunded"  # it waits for nothing


@pytest.mark.parametrize("percent", [100, 40])
async def test_while_the_order_is_on_its_way(flow, client, container, percent):
    """It arrives all the same: the shop and the rider are paid, and what is missing is our loss."""
    order, ref = await paid_by_paystack(flow, client, container, FakePaystack())
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    taken = total * percent // 100
    await flow.accept(order_id)
    await bank_takes(client, ref, taken)
    now = await flow.get(order_id)
    assert (now["status"], now["refund_total_kobo"]) == ("restaurant_accepted", taken)  # it goes on
    rider = await arrives(flow, client, order_id)
    doc, after = await flow.doc(order_id), await books(client)
    assert doc.status == "completed" and doc.settled_at is not None
    assert after[SHOP_ACCOUNT] == doc.settlement.restaurant_earning_kobo
    assert after[rider_account(rider)] == doc.settlement.rider_pay_kobo
    assert (after["cash:paystack"], after[FUNDS]) == (total - taken, 0)
    [row] = await refunds(container, order_id)
    vat = order["breakdown"]["vat_kobo"]
    assert after["liability:vat"] == vat - row.parts.get("vat", 0)  # no VAT on what nobody paid
    await flow.sweep()
    assert await books(client) == after  # once


async def test_with_something_sold_out_on_the_same_order(flow, client, container):
    """The bank takes all that was paid, also what we still owed for the drinks. Their refund does not go out any more."""
    fake = FakePaystack()
    order, ref = await paid_by_paystack(flow, client, container, fake)
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    await flow.accept(order_id)
    fake.refund = "failed"
    change = await reported(client, order_id)
    await answered(client, order_id, change["id"], "remove")
    [drinks] = await refunds(container, order_id)
    await paystack_event(client, "refund.failed", refund_event(ref, drinks.amount_kobo, "failed"))
    assert (await refunds(container, order_id))[0].status == "failed"
    await arrives(flow, client, order_id)
    await bank_takes(client, ref, total)
    rows = {r.reason_code: r for r in await refunds(container, order_id)}
    assert rows["item_removed"].status == "called_off" and rows["chargeback"].amount_kobo == total
    smaller = (await flow.doc(order_id)).breakdown.total_kobo
    assert sum(rows["chargeback"].parts.values()) == smaller == total - drinks.amount_kobo
    after = await books(client)
    assert not any(after[a] for a in ("cash:paystack", FUNDS, "liability:vat", "revenue:service_fee"))


async def test_something_is_sold_out_after_the_bank_took_everything(flow, client, container):
    """The order says how much of its price went back. It costs less now, and never says that more than that went back."""
    order, ref = await paid_by_paystack(flow, client, container, FakePaystack())
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    await flow.accept(order_id)
    await bank_takes(client, ref, total)
    assert (await flow.doc(order_id)).refund_total_kobo == total
    change = await reported(client, order_id)
    await answered(client, order_id, change["id"], "remove")
    now = await flow.doc(order_id)
    assert now.refund_total_kobo == now.breakdown.total_kobo < total
    assert [r.reason_code for r in await refunds(container, order_id)] == ["chargeback"]


async def test_the_second_payment_of_an_order(flow, client, container):
    """It had nothing to do with the order: that one is paid, and stays so."""
    fake = FakePaystack()
    use_paystack(container, fake)
    order = await flow.order()
    order_id, total, refs = order["id"], order["breakdown"]["total_kobo"], {}
    for provider in ("local_sandbox", "paystack"):
        r = await client.post(
            f"/v1/orders/{order_id}/checkout",
            json={"provider": provider},
            headers={**auth("customer"), **idem()},
        )
        refs[provider] = r.json()["reference"]
    await client.post(f"/v1/dev/sandbox-checkout/{refs['local_sandbox']}/complete?outcome=success")
    fake.refund_times_out = True
    await paystack_event(client, "charge.success", {"id": 4099, "reference": refs["paystack"]})
    fake.refund = "failed"
    await paystack_event(client, "refund.failed", refund_event(refs["paystack"], total, "failed"))
    [back] = await refunds(container, order_id)
    assert (back.reason_code, back.status) == ("duplicate_payment", "failed")
    await flow.accept(order_id)
    await bank_takes(client, refs["paystack"], total)
    rows = {r.reason_code: r for r in await refunds(container, order_id)}
    assert rows["duplicate_payment"].status == "called_off" and rows["chargeback"].parts is None
    assert not (await flow.get(order_id))["refund_total_kobo"]
    assert (await proposal(client, order_id)).json()["left_kobo"] == total
    await arrives(flow, client, order_id)
    doc, after = await flow.doc(order_id), await books(client)
    assert after[SHOP_ACCOUNT] == doc.settlement.restaurant_earning_kobo
    assert (after[FUNDS], after["cash:paystack"], after["cash:local_sandbox"]) == (0, 0, total)


async def test_the_points_of_an_order_go_with_its_money(flow, client, container):
    """As with a refund of ours: in proportion, and once however often the bank's news comes."""

    async def points() -> int:
        return (await client.get("/v1/rewards", headers=auth("customer"))).json()["points"]

    order, ref = await paid_by_paystack(flow, client, container, FakePaystack())
    total = order["breakdown"]["total_kobo"]
    await flow.deliver(order["id"])
    earned = await points()
    assert earned == total // 10_000
    await bank_takes(client, ref, total // 2)
    assert await points() == earned - earned * (total // 2) // total
    await bank_takes(client, ref, total // 2)  # the same news again
    assert await points() == earned - earned * (total // 2) // total
    await bank_takes(client, ref, total - total // 2, number=2868)
    assert await points() == 0


async def points_of(client, *people: str) -> dict[str, int]:
    return {who: (await client.get("/v1/rewards", headers=auth(who))).json()["points"] for who in people}


async def test_only_the_friend_whose_bank_took_the_money_loses_points(flow, client, container):
    """The others paid their own shares, and nobody gave those back."""
    friends = ("customer", "customer2", "customer3")
    g = await three_friends(client)
    placed, refs = await place(client, g["id"]), {}
    for who in friends:
        r = await pay(client, g["id"], who)
        await card(client, r)
        refs[who] = r.json()["payment"]["reference"]
    assert (await flow.deliver(placed["order"]["id"]))["status"] == "completed"
    before = await points_of(client, *friends)
    assert all(before.values())
    use_paystack(container, FakePaystack())
    chikas = next(s["amount_kobo"] for s in placed["shares"] if s["name"] == "Chika")
    await bank_takes(client, refs["customer3"], chikas)
    assert await points_of(client, *friends) == {**before, "customer3": 0}


async def test_the_points_of_a_friend_who_was_the_only_one_to_pay(flow, client, container):
    """The host only made the group. What goes back to the one who paid is not found under the host's name."""
    g = await create(client)
    await join(client, g["code"], "customer2")
    await add(client, g["id"], "customer2", {**JOLLOF, "quantity": 2})
    placed = await place(client, g["id"])
    paid = await pay(client, g["id"], "customer2")
    await card(client, paid)
    await flow.deliver(placed["order"]["id"])
    assert (await points_of(client, "customer2"))["customer2"] > 0
    use_paystack(container, FakePaystack())
    [share] = placed["shares"]
    await bank_takes(client, paid.json()["payment"]["reference"], share["amount_kobo"])
    assert await points_of(client, "customer", "customer2") == {"customer": 0, "customer2": 0}


async def test_a_bank_that_was_faster_than_the_rider(flow, client, container):
    """The order arrives, and would bring points for money that nobody paid."""
    order, ref = await paid_by_paystack(flow, client, container, FakePaystack())
    await flow.accept(order["id"])
    await bank_takes(client, ref, order["breakdown"]["total_kobo"])
    await arrives(flow, client, order["id"])
    assert (await flow.doc(order["id"])).status == "completed"
    assert await points_of(client, "customer") == {"customer": 0}


async def test_a_bank_that_takes_it_while_our_team_looks_into_the_order(flow, client, container):
    order, ref = await paid_by_paystack(flow, client, container, FakePaystack())
    await flow.deliver(order["id"])
    earned = (await points_of(client, "customer"))["customer"]
    assert earned > 0

    async def moves(to: str, reason: str) -> None:
        r = await client.post(
            f"/v1/admin/orders/{order['id']}/transition",
            json={"to": to, "reason": reason},
            headers=auth("ops"),
        )
        assert r.status_code == 200, r.text

    await moves("disputed", "The customer says that it was cold")
    await bank_takes(client, ref, order["breakdown"]["total_kobo"])
    await moves("completed", "The photo shows that it was in order")
    await flow.sweep()
    assert await points_of(client, "customer") == {"customer": 0}


async def test_a_payment_for_plus(flow, client, container):
    """In two steps: afterwards nothing of it is ours, whatever the rate of the VAT was."""
    use_paystack(container, FakePaystack())
    container.payments.default_provider = "paystack"
    r = await client.post("/v1/plus/subscribe", json={}, headers={**auth("customer"), **idem()})
    ref = r.json()["payment"]["reference"]
    await paystack_event(client, "charge.success", {"id": 4099, "reference": ref})
    paid = (before := await books(client))["cash:paystack"]
    third = paid // 3
    await bank_takes(client, ref, third)
    between = await books(client)
    assert between["cash:paystack"] == paid - third and between.get(FUNDS, 0) == 0
    assert 0 < between["liability:vat"] < before["liability:vat"]
    assert between["revenue:plus"] + between["liability:vat"] == paid - third
    await bank_takes(client, ref, paid - third, number=2868)
    after = await books(client)
    assert [after.get(a, 0) for a in ("cash:paystack", FUNDS, "liability:vat", "revenue:plus")] == [0] * 4


async def test_a_refund_that_waits_for_a_bank_account_does_not_go_out_any_more(flow, client, container):
    fake = FakePaystack()
    order, ref = await paid_by_paystack(flow, client, container, fake)
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    r = await client.post(f"/v1/orders/{order_id}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 200, r.text
    fake.refund = "needs-attention"
    await paystack_event(client, "refund.needs-attention", refund_event(ref, total, "needs-attention"))
    [row] = await refunds(container, order_id)
    assert row.status == "needs_attention"
    await bank_takes(client, ref, total)
    states = {r.reason_code: r.status for r in await refunds(container, order_id)}
    assert states == {"customer_cancelled": "called_off", "chargeback": "succeeded"}
    now = await flow.get(order_id)
    assert (now["status"], now["refund_total_kobo"]) == ("refunded", total)  # it has the money
    r = await client.post(
        f"/v1/orders/{order_id}/refunds/{row.id}/bank-details",
        json={**BANK, "confirm": True},
        headers=auth("customer"),
    )
    assert r.status_code == 422 and fake.accounts == []
    assert (await books(client))["cash:paystack"] == 0


async def test_the_bank_was_faster_than_the_form(flow, client, container):
    """The same, seen a moment later: the account is known, and the money is gone when it should be sent."""
    fake = FakePaystack()
    order, ref = await paid_by_paystack(flow, client, container, fake)
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    await client.post(f"/v1/orders/{order_id}/cancel", json={}, headers=auth("customer"))
    fake.refund = "needs-attention"
    await paystack_event(client, "refund.needs-attention", refund_event(ref, total, "needs-attention"))
    [row] = await refunds(container, order_id)
    async with container.db.transaction() as s:
        await s.execute(update(PaymentRecord).values(refunded_kobo=total))
        taken = {"reason_code": "chargeback", "status": "succeeded", "stage": "before_completion"}
        s.add(
            RefundRecord(
                payment_id=row.payment_id,
                order_id=order_id,
                amount_kobo=total,
                reason="The customer's bank took it back",
                liability="platform",
                requested_by="provider",
                idempotency_key="dispute:2867",
                **taken,
            )
        )
    r = await client.post(
        f"/v1/orders/{order_id}/refunds/{row.id}/bank-details",
        json={**BANK, "confirm": True},
        headers=auth("customer"),
    )
    assert r.status_code == 200 and fake.accounts == [], r.text
    assert "another way already" in r.json()["refund"]["text"]
    states = {r.reason_code: r.status for r in await refunds(container, order_id)}
    assert states == {"customer_cancelled": "called_off", "chargeback": "succeeded"}
    assert (await flow.get(order_id))["status"] == "refunded"


@pytest.mark.parametrize("percent", [100, 40])
async def test_just_when_an_order_is_called_off(flow, client, container, monkeypatch, percent):
    """The bank takes money after the order ended and before its refund is written down: only the rest goes back from us,
    and the order does not wait for more. The shop had cooked it, and is paid in any case."""
    fake = FakePaystack()
    fake.refund = "processed"
    order, ref = await paid_by_paystack(flow, client, container, fake)
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    taken = total * percent // 100
    await flow.accept(order_id)
    await flow.ready(order_id)
    await flow.sweep()
    await flow.later(order_id, minutes=31)
    await flow.sweep()
    real, late = container.orders.emitter.emit, []

    async def held(topic: str, payload: dict) -> None:
        if topic == "order.refund_pending":
            late.append(payload)
        else:
            await real(topic, payload)

    monkeypatch.setattr(container.orders.emitter, "emit", held)
    r = await client.post(f"/v1/orders/{order_id}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 200, r.text
    await bank_takes(client, ref, taken)
    waits = "refund_pending" if percent < 100 else "refunded"  # for the rest, which nobody wrote down yet
    assert (await flow.get(order_id))["status"] == waits and len(late) == 1
    for _ in range(2):  # events come at least once
        await container.handlers.dispatch("order.refund_pending", late[0])
    ours = [r for r in await refunds(container, order_id) if r.reason_code == "no_rider"]
    assert [r.amount_kobo for r in ours] == ([total - taken] if percent < 100 else [])
    if ours:
        await paystack_event(client, "refund.processed", refund_event(ref, total - taken, "processed"))
    now = await flow.get(order_id)
    assert (now["status"], now["refund_total_kobo"]) == ("refunded", total)
    after, earned = await books(client), (await flow.doc(order_id)).settlement.restaurant_earning_kobo
    assert (after["cash:paystack"], after[FUNDS]) == (0, 0)
    assert after[SHOP_ACCOUNT] == after["expense:compensation"] == earned


async def test_more_than_the_payment_still_had(flow, client, container):
    """We had paid a part back, and then the bank took all of it: a part went back twice. That is our loss, the books show all
    that the bank took, and finance is told."""
    order, ref = await paid_by_paystack(flow, client, container, FakePaystack())
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    await flow.deliver(order_id)
    await ask(client, order_id, refund_amount_kobo=300_000)
    [row] = await refunds(container, order_id)
    await decide(client, row.id)
    await paystack_event(client, "refund.processed", refund_event(ref, 300_000, "processed"))
    await bank_takes(client, ref, total)
    taken = next(r for r in await refunds(container, order_id) if r.reason_code == "chargeback")
    assert (taken.amount_kobo, sum(taken.parts.values())) == (total, total - 300_000)
    alert = (await flow.alerts("finance"))["books_differ"]
    assert "₦3,000 went back twice" in alert["text"] and ref in alert["text"]
    async with container.db.session() as s:
        payment = await s.scalar(select(PaymentRecord))
    assert payment.refunded_kobo == payment.amount_kobo
    after = await books(client)
    assert (after["cash:paystack"], after[FUNDS], after["liability:vat"]) == (-300_000, 0, 0)
    assert (await flow.get(order_id))["refund_total_kobo"] == total


async def test_a_shop_that_bears_the_refund_is_not_paid_for_the_order(flow, client, container):
    """The team decides that an order that was called off is the shop's to bear. The rider had come for nothing."""
    order = await flow.paid_order()
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    await flow.ready(order["id"])
    r = await client.post(
        f"/v1/rider/deliveries/{order['id']}/arrived", json={"where": "shop"}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text
    r = await ask(client, order["id"], reason_code="cancelled_after_preparation", liability="restaurant")
    assert r.status_code == 200, r.text
    [row] = await refunds(container, order["id"])
    pay = (await flow.doc(order["id"])).settlement.rider_pay_kobo
    assert (row.liability, row.shop_kobo, row.rider_kobo) == ("restaurant", 0, pay)
    await decide(client, row.id)
    after = await books(client)
    assert after.get(SHOP_ACCOUNT, 0) == 0 and after[rider_account(rider)] == pay
