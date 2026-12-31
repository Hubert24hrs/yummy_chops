"""Two servers do the same thing with somebody's money at the same moment. Whoever comes first, it happens once, the books say
what really happened, and nobody waits for the other for ever (run with TEST_DATABASE_URL: only PostgreSQL locks rows)."""

from __future__ import annotations

import asyncio
import os
from collections import Counter
from collections.abc import Awaitable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from test_chargebacks import FUNDS, bank_takes
from test_group_orders import card, pay, place, three_friends
from test_group_refunds import page as share_page
from test_group_refunds import paid
from test_mixed_cart import pay_all, two_orders
from test_money_fixes import (
    SK,
    make_older,
    paid_by_paystack,
    paystack_event,
    refund_event,
    refunds,
    use_paystack,
)
from test_order_changes import cooking, sold_out
from test_paid_in_time import GOES_ON, page
from test_refund_attempts import PART, Bank, ago, another, half_paid_back, retry
from test_refund_journeys import SHOP_ACCOUNT, ask, books, check, decide, yesterday
from test_settlements import generate, owed, statements

from conftest import PRINCIPALS, auth, idem
from gudmeal_api.ledger.outbox import add_outbox_event
from gudmeal_api.ledger.tables import FinancialTransaction, PaymentRecord
from gudmeal_api.payments.paystack import PaystackProvider
from gudmeal_api.services.orders import TASK_UNPAID_EXPIRY

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL", "").startswith("postgresql"), reason="requires PostgreSQL"
)

GONE = ("processing", "needs_attention", "succeeded")  # money that left us, or is on its way


async def at_once(*calls: Awaitable[Any]) -> list[Any]:
    """An error that no caller expects, such as two that wait for each other, ends the test."""
    async with asyncio.timeout(60):
        return await asyncio.gather(*calls)


def slowly(container, fake: Bank, seconds: float = 0.15) -> None:
    """From now on Paystack takes a moment for each answer, so that the others get in between."""

    async def answer(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(seconds)
        return fake(request)

    http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    container.payments.providers["paystack"] = PaystackProvider(SK, http=http)


async def booked(container, order_id: str | None = None) -> Counter[str]:
    """How many times each kind of booking was made."""
    kinds = select(FinancialTransaction.kind)
    if order_id:
        kinds = kinds.where(FinancialTransaction.order_id == order_id)
    async with container.db.session() as s:
        return Counter(await s.scalars(kinds))


def went_through(answers: list[httpx.Response]) -> list[int]:
    return sorted(r.status_code for r in answers)


def only_one(answers: list[httpx.Response]) -> bool:
    """One of them did it, and the other one hears that it is done."""
    return went_through(answers) in ([200, 409], [200, 422])


# ------------------------------------------------------------------------------------------- payments
async def test_one_payment_told_twice_and_asked_about(flow, client, container):
    fake = Bank()
    slowly(container, fake)
    order = await flow.order()
    ref = await page(client, order["id"])
    await make_older(container, PaymentRecord, "created_at", timedelta(minutes=12))
    said = {"id": fake.number(ref), "reference": ref}
    *told, asked, _ = await at_once(
        paystack_event(client, "charge.success", said),
        paystack_event(client, "charge.success", said),
        client.post("/v1/payments/verify", json={"reference": ref}, headers=auth("customer")),
        container.payments.reconcile_stale(),
    )
    assert went_through(told) == [200, 200] and asked.json()["status"] == "succeeded"
    doc = await flow.doc(order["id"])
    assert doc.status == GOES_ON
    history = await container.orders.events(PRINCIPALS["customer"], order["id"])
    steps = Counter(step.to_status for step in history)
    assert max(steps.values()) == 1, steps
    assert (await booked(container))["payment_captured"] == 1
    assert (await books(client))["cash:paystack"] == doc.breakdown.total_kobo
    assert await refunds(container, order["id"]) == []


async def test_paid_when_the_time_is_up(flow, client, container):
    """The timer has just heard that nobody paid. It goes on, or the money goes back: never neither."""
    fake = Bank()
    order = await flow.order()
    slowly(container, fake)
    ref = await page(client, order["id"])
    await flow.later(order["id"], minutes=31)
    fake.payment = "abandoned"

    async def pays() -> None:
        await asyncio.sleep(0.16)  # the timer has its answer
        fake.payment = "success"
        r = await paystack_event(client, "charge.success", {"id": fake.number(ref), "reference": ref})
        assert r.status_code == 200, r.text

    await at_once(container.tasks.run_all(TASK_UNPAID_EXPIRY), pays())
    await flow.sweep()
    doc, rows = await flow.doc(order["id"]), await refunds(container, order["id"])
    total = doc.breakdown.total_kobo
    back = sum(r.amount_kobo for r in rows if r.status in GONE)
    assert (doc.status, back) in ((GOES_ON, 0), ("cancelled", total)), rows
    assert (await books(client))["cash:paystack"] == total  # it is there until Paystack has sent it back


async def test_the_last_two_friends_pay_together(client, container):
    """Neither sees the other's money at first; the order still goes to the shop."""
    g = await three_friends(client)
    order_id = (await place(client, g["id"]))["order"]["id"]
    await card(client, await pay(client, g["id"], "customer"))
    pages = [await pay(client, g["id"], who) for who in ("customer2", "customer3")]
    await at_once(*(card(client, r) for r in pages))
    assert (await container.repos.orders.get(order_id)).status == GOES_ON
    assert (await booked(container))["payment_captured"] == 3
    assert await refunds(container, order_id) == []


async def test_a_cart_of_two_shops_told_twice(flow, client, container):
    fake = Bank()
    slowly(container, fake)
    ids = [order["id"] for order in await two_orders(flow)]
    r = await pay_all(client, ids, "paystack")
    assert r.status_code == 200, r.text
    [ref] = fake.amounts
    said = {"id": fake.number(ref), "reference": ref}
    await at_once(*(paystack_event(client, "charge.success", said) for _ in range(3)))
    assert [(await flow.doc(order_id)).status for order_id in ids] == [GOES_ON, GOES_ON]
    assert (await books(client))["cash:paystack"] == fake.amounts[ref]
    assert [await refunds(container, order_id) for order_id in ids] == [[], []]


async def test_one_press_on_order_arrives_twice(flow, client, container):
    quote, key = await flow.quote(), idem()
    body = {"quote_id": quote["id"], "channel": "web"}
    answers = await at_once(
        *(client.post("/v1/orders", json=body, headers={**auth("customer"), **key}) for _ in range(3))
    )
    assert set(went_through(answers)) <= {201, 409}  # "still being processed": the app asks again
    assert len({r.json()["id"] for r in answers if r.status_code == 201}) == 1
    again = await client.post("/v1/orders", json=body, headers={**auth("customer"), **key})
    assert again.status_code == 201
    mine = (await client.get("/v1/orders", headers=auth("customer"))).json()
    assert [o["id"] for o in mine] == [again.json()["id"]]


# ------------------------------------------------------------------------------------------- refunds
async def asked_for_a_refund(flow, client, container, fake: Bank, **more) -> tuple[dict, str, str]:
    """An order that arrived; somebody of the team asked for money back, and finance has not looked at it yet."""
    order, ref = await paid_by_paystack(flow, client, container, fake)
    await flow.deliver(order["id"])
    r = await ask(client, order["id"], **more)
    assert r.status_code == 200, r.text
    [row] = await refunds(container, order["id"])
    assert row.status == "requested"
    slowly(container, fake)
    return order, ref, row.id


async def test_two_people_agree_to_one_refund(flow, client, container):
    fake = Bank()
    order, _, refund = await asked_for_a_refund(flow, client, container, fake, refund_amount_kobo=PART)
    answers = await at_once(decide(client, refund), decide(client, refund, who="admin"))
    assert only_one(answers), [r.text for r in answers]
    assert [made["amount"] for made in fake.made] == [PART]
    assert [r.status for r in await refunds(container, order["id"])] == ["processing"]


async def test_one_agrees_and_one_refuses(flow, client, container):
    fake = Bank()
    order, _, refund = await asked_for_a_refund(flow, client, container, fake, refund_amount_kobo=PART)
    no = decide(client, refund, False, who="admin", note="They were given a new meal")
    answers = await at_once(decide(client, refund), no)
    assert only_one(answers), [r.text for r in answers]
    [row] = await refunds(container, order["id"])
    assert (row.status, len(fake.made)) in (("processing", 1), ("rejected", 0))


async def test_two_people_try_a_failed_refund_again(flow, client, container):
    fake = Bank()
    order, ref, row = await half_paid_back(flow, client, container, fake)
    fake.made[0]["status"] = "failed"
    await paystack_event(client, "refund.failed", refund_event(ref, PART, "failed"))
    slowly(container, fake)
    second = client.post(f"/v1/admin/refunds/{row.id}/retry", json={}, headers=auth("admin"))
    answers = await at_once(retry(client, row.id), second)
    assert only_one(answers), [r.text for r in answers]
    assert len(fake.made) == 2  # the one that failed, and one more
    assert [r.status for r in await refunds(container, order["id"])] == ["processing"]


async def test_a_refund_is_told_while_we_ask_about_it(flow, client, container):
    fake = Bank()
    order, ref, row = await half_paid_back(flow, client, container, fake)
    before = (await books(client))["cash:paystack"]
    fake.made[0]["status"] = "processed"
    await ago(container, fake, 70)
    slowly(container, fake)
    done = refund_event(ref, PART, "processed")
    await at_once(
        paystack_event(client, "refund.processed", done),
        paystack_event(client, "refund.processed", done),
        container.payments.resume_refunds(),
        container.payments.look_at_refund(row.id),
    )
    [now] = await refunds(container, order["id"])
    assert (now.status, (await booked(container))["refund"]) == ("succeeded", 1)
    assert (await books(client))["cash:paystack"] == before - PART
    doc = await flow.doc(order["id"])
    assert (doc.status, doc.refund_total_kobo) == ("partially_refunded", PART)


@pytest.mark.parametrize("bank_first", [True, False])
async def test_the_bank_takes_the_money_while_finance_agrees_to_a_refund(flow, client, container, bank_first):
    """What we have sent already cannot be called back. Everything else is not paid twice, and the books know all of it."""
    fake = Bank()
    order, ref, refund = await asked_for_a_refund(flow, client, container, fake, reason_code="not_delivered")
    total = order["breakdown"]["total_kobo"]
    calls = [bank_takes(client, ref, total), decide(client, refund)]
    await at_once(*(calls if bank_first else reversed(calls)))
    for made in fake.made:
        made["status"] = "processed"
        await paystack_event(client, "refund.processed", refund_event(ref, made["amount"], "processed"))
    await flow.sweep()
    rows = await refunds(container, order["id"])
    left = total + sum(
        made["amount"] for made in fake.made
    )  # the bank's part, and ours if it was on its way already
    assert sum(r.amount_kobo for r in rows if r.status in GONE) == left, [
        (r.status, r.amount_kobo) for r in rows
    ]
    assert (await books(client))["cash:paystack"] == total - left


async def test_a_refund_fails_just_when_the_bank_takes_the_money(flow, client, container, monkeypatch):
    """Paystack can't send it any more, as the bank has the money. Then nobody waits for that refund, or is asked for an
    account."""
    fake = Bank()
    order, ref, row = await half_paid_back(flow, client, container, fake)
    fits, stops = container.payments._fits, asyncio.Event()

    async def takes_a_moment(*args: Any) -> bool:
        there = await fits(*args)
        if not stops.is_set():
            stops.set()
            await asyncio.sleep(0.3)  # not on record yet, and the bank's decision arrives
        return there

    async def bank() -> None:
        await stops.wait()
        await bank_takes(client, ref, order["breakdown"]["total_kobo"])

    monkeypatch.setattr(container.payments, "_fits", takes_a_moment)
    fake.made[0]["status"] = "failed"
    await at_once(paystack_event(client, "refund.failed", refund_event(ref, PART, "failed")), bank())
    now = {r.reason_code: r.status for r in await refunds(container, order["id"])}
    assert now == {row.reason_code: "called_off", "chargeback": "succeeded"}
    after = await books(client)
    assert (after["cash:paystack"], after[FUNDS]) == (0, 0)


async def test_the_banks_of_all_friends_take_their_money(flow, client, container, monkeypatch):
    """The order had arrived. VAT and our fee are off the books, and go off them once, whichever bank is first."""
    bank = Bank()
    use_paystack(container, bank)
    g = await three_friends(client)
    order_id = (await place(client, g["id"]))["order"]["id"]
    for who in ("customer2", "customer3", "customer"):
        await paid(client, bank, await share_page(client, g["id"], who))
    assert (await flow.deliver(order_id))["status"] == "completed"
    taken = container.payments._taken

    async def takes_a_moment(*args: Any, **kwargs: Any) -> Any:
        found = await taken(*args, **kwargs)
        await asyncio.sleep(0.3)  # what this one takes is not on record yet
        return found

    monkeypatch.setattr(container.payments, "_taken", takes_a_moment)
    await at_once(*(bank_takes(client, ref, kobo, n) for n, (ref, kobo) in enumerate(bank.amounts.items())))
    after = await books(client)
    assert not any(after[a] for a in ("cash:paystack", FUNDS, "liability:vat", "revenue:service_fee"))


async def test_two_refunds_of_one_cart_look_for_their_numbers(flow, client, container):
    """Paystack made both, of the same amount, and its answers got lost. Each order of the cart has a payment of its own."""
    fake = Bank()
    slowly(container, fake)
    ids = [order["id"] for order in await two_orders(flow)]
    assert (await pay_all(client, ids, "paystack")).status_code == 200
    [ref] = fake.amounts
    await paystack_event(client, "charge.success", {"id": fake.number(ref), "reference": ref})
    fake.silent = True
    rows = [(await another(container, order_id)).id for order_id in ids]
    await ago(container, fake, 70)

    async def numbers() -> list[str]:
        await at_once(*(container.payments.look_at_refund(row) for row in rows))
        found = [r.provider_refund_id for order_id in ids for r in await refunds(container, order_id)]
        return sorted(n for n in found if n)

    assert (await numbers()) in (
        ["100"],
        ["100", "101"],
    )  # both see the same one first: only one of them takes it
    assert (await numbers()) == ["100", "101"]


async def test_two_things_sold_out_together(flow, client, container):
    """The customer leaves both out at the same moment: each is paid back once, and together never more than was paid."""
    order_id = await cooking(flow)
    paid = (await flow.doc(order_id)).breakdown.total_kobo
    for line, item in enumerate(line.item_id for line in (await flow.doc(order_id)).lines):
        r = await sold_out(client, order_id, line=line, item=item, quantity=1)
        assert r.status_code == 200, r.text
    changes = [change.id for change in (await flow.doc(order_id)).changes]
    answers = await at_once(
        *(
            client.post(
                f"/v1/orders/{order_id}/changes/{change}", json={"answer": "remove"}, headers=auth("customer")
            )
            for change in changes
        )
    )
    assert went_through(answers) == [200, 200], [r.text for r in answers]
    doc, rows = await flow.doc(order_id), await refunds(container, order_id)
    assert [line.quantity for line in doc.lines] == [1, 1]
    assert len(rows) == 2 and sum(r.amount_kobo for r in rows) == paid - doc.breakdown.total_kobo


async def test_a_refund_that_the_other_one_has_just_written_down(flow, container, monkeypatch):
    """Both saw none yet, and one of them waited for the payment. It finds the other's refund then, instead of failing."""
    order_id = await cooking(flow)
    write = container.payments._add_refund

    async def takes_a_moment(*args: Any, **kwargs: Any) -> Any:
        refund = await write(*args, **kwargs)
        await asyncio.sleep(0.3)  # the payment is still locked, and nobody else sees this refund yet
        return refund

    monkeypatch.setattr(container.payments, "_add_refund", takes_a_moment)

    def back() -> Awaitable[dict[str, Any]]:
        return container.payments.create_refund(
            order_id=order_id,
            amount_kobo=50_000,
            reason="Sold out",
            liability="platform",
            stage="before_completion",
            requested_by="system",
            idempotency_key=f"order:{order_id}:refund:once",
            auto_approve=True,
        )

    one, other = await at_once(back(), back())
    assert one["id"] == other["id"]
    assert [r.id for r in await refunds(container, order_id)] == [one["id"]]


# ------------------------------------------------------------------------------------------- shops, riders, the books
@pytest.mark.parametrize("percent", [0, 40, 100])
async def test_settled_twice_while_the_bank_takes_the_money(flow, client, container, monkeypatch, percent):
    """The shop and the rider get theirs once, and what the bank took is our loss, once."""
    order, ref = await paid_by_paystack(flow, client, container, Bank())
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    settle = container.payments.settle_completed_order

    async def later(_order) -> bool:
        return False  # the server stopped before it came to that

    monkeypatch.setattr(container.payments, "settle_completed_order", later)
    await flow.deliver(order_id)
    monkeypatch.undo()
    doc = await flow.doc(order_id)
    assert doc.status == "completed" and doc.settled_at is None
    taken = total * percent // 100
    await at_once(settle(doc), settle(doc), *([bank_takes(client, ref, taken)] if taken else []))
    await flow.sweep()
    after = await books(client)
    assert (await booked(container, order_id))["order_settlement"] == 1
    assert after[SHOP_ACCOUNT] == doc.settlement.restaurant_earning_kobo
    assert (after["cash:paystack"], after[FUNDS]) == (total - taken, 0)


async def test_a_shops_statement_is_paid_twice(flow, client, container):
    start = datetime.now(UTC) - timedelta(hours=1)
    await flow.deliver((await flow.paid_order())["id"])
    [statement] = await generate(client, start, datetime.now(UTC))
    assert statement["net_kobo"] == await owed(container) > 0
    answers = await at_once(
        *(
            client.post(
                f"/v1/admin/settlements/{statement['id']}/paid",
                json={"bank_reference": f"BANK-{who}"},
                headers=auth(who),
            )
            for who in ("finance", "admin")
        )
    )
    # Whoever was slower hears that the money is sent, and with which reference.
    assert went_through(answers) == [200, 409], [r.text for r in answers]
    assert ((await booked(container))["restaurant_payout"], await owed(container)) == (1, 0)


async def test_two_people_make_the_shops_statements(flow, client, container, monkeypatch):
    """For different last days, and in the same moment: no day of a shop is on two statements, and nobody sees an error."""
    order = await flow.paid_order()
    assert (await flow.deliver(order["id"]))["status"] == "completed"
    earned, now = await owed(container), datetime.now(UTC)
    balance = container.ledger.balance

    async def takes_a_moment(*args: Any) -> int:
        kobo = await balance(*args)
        await asyncio.sleep(0.3)  # the statement is not there yet, and the next one looks for it
        return kobo

    monkeypatch.setattr(container.ledger, "balance", takes_a_moment)
    earlier = now - timedelta(milliseconds=1)
    await at_once(*(generate(client, None, end) for end in (now, earlier, now)))
    assert [row["net_kobo"] for row in await statements(client)] == [earned]


async def test_the_nightly_check_starts_twice(flow, client, container):
    paid = await flow.paid_order()
    await yesterday(container)
    for done in await at_once(check(client), check(client)):
        assert (done["errors"], done["differences"]) == (0, 0)
    fee = container.sandbox.charges[paid["payment_reference"]].fee_kobo
    assert (await books(client))["expense:provider_fees"] == fee > 0


async def test_an_event_is_handed_on_once(container, pubsub):
    async with container.db.transaction() as s:
        for number in range(20):
            add_outbox_event(s, "test.happened", {"number": number})
    await at_once(*(container.relay.relay_pending() for _ in range(4)))
    numbers = [payload["number"] for topic, payload in pubsub.waiting if topic == "test.happened"]
    assert sorted(numbers) == list(range(20))


async def test_everything_at_once_about_one_order(flow, client, container):
    """Nobody waits for the other for ever, and afterwards the books are right."""
    fake = Bank()
    order, ref, first = await half_paid_back(flow, client, container, fake)
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    fake.made[0]["status"] = "processed"
    await ago(container, fake, 70)
    slowly(container, fake)
    asked = await container.payments.create_refund(
        order_id=order_id,
        amount_kobo=PART,
        reason="A second thing was wrong",
        liability="platform",
        stage="after_completion",
        requested_by="somebody",
        idempotency_key=f"test:{order_id}",
        auto_approve=False,
        reason_code="item_removed",
    )
    await at_once(
        decide(client, asked["id"]),
        bank_takes(client, ref, total // 2),
        paystack_event(client, "refund.processed", refund_event(ref, PART, "processed")),
        container.payments.look_at_refund(first.id),
        container.payments.settle_completed_order(await flow.doc(order_id)),
        flow.sweep(),
        decide(client, asked["id"], who="admin"),
    )
    for made in fake.made:
        made["status"] = "processed"
    await ago(container, fake, 70)
    await flow.sweep()
    rows = await refunds(container, order_id)
    left = total // 2 + sum(made["amount"] for made in fake.made)
    assert sum(r.amount_kobo for r in rows if r.status in GONE) == left, [
        (r.status, r.amount_kobo) for r in rows
    ]
    after = await books(client)
    assert (after["cash:paystack"], after.get(FUNDS, 0)) == (total - left, 0)
    assert (await booked(container, order_id))["order_settlement"] == 1
