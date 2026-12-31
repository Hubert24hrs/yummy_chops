"""A refund goes out once (ADR-0041): what the payment provider says counts, however late, lost or mixed up its messages
are, and whatever somebody tells us about it."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, text, update
from test_money_fixes import FakePaystack, paid_by_paystack, paystack_event, refund_event, refunds
from test_refund_journeys import BANK, ask, books, decide, dispute, mine

from conftest import auth
from gudmeal_api.domain.models import utcnow
from gudmeal_api.errors import PaymentProviderError
from gudmeal_api.ledger.db import locked
from gudmeal_api.ledger.tables import AuditEvent, PaymentRecord, RefundRecord
from gudmeal_api.payments.base import ProviderOutcomeUnknown

PART = 300_000


class Bank(FakePaystack):
    """Paystack with every refund it was asked for, each under its own number. `silent`: it makes them, but its answers get
    lost. `down`: it cannot be asked anything."""

    def __init__(self) -> None:
        super().__init__()
        self.made: list[dict] = []
        self.silent = self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, last = request.url.path, request.url.path.rsplit("/", 1)[1]
        if not path.startswith("/refund"):
            return super().__call__(request)
        if self.down:
            return httpx.Response(503, json={"status": False, "message": "try later"})
        if path == "/refund" and request.method == "POST":
            asked = json.loads(request.content)  # by its own number of the payment, and it answers with both
            [reference] = [r for r in self.amounts if str(self.number(r)) == str(asked["transaction"])]
            row = {
                "id": 100 + len(self.made),
                "amount": int(asked["amount"]),
                "transaction": self.number(reference),
                "transaction_reference": reference,
                "status": "pending",
                "createdAt": datetime.now(UTC).isoformat(),
            }
            self.made.append(row)
            if self.silent:
                raise httpx.ReadTimeout("no answer", request=request)
            return httpx.Response(200, json={"status": True, "data": {"id": row["id"], "status": "pending"}})
        if path == "/refund":
            since = datetime.fromisoformat(request.url.params["from"])
            rows = [r for r in self.made if datetime.fromisoformat(r["createdAt"]) >= since]
            return httpx.Response(200, json={"status": True, "data": rows})
        row = next((r for r in self.made if str(r["id"]) == last), None)
        if row is None:
            return httpx.Response(404, json={"status": False, "message": "Refund not found"})
        if request.method == "POST":  # /refund/retry_with_customer_details/{id}
            row["status"] = "processing"
            self.accounts.append(json.loads(request.content)["refund_account_details"])
        return httpx.Response(200, json={"status": True, "data": row})


async def half_paid_back(flow, client, container, fake: Bank) -> tuple[dict, str, RefundRecord]:
    """An order that arrived, and a refund of a part of it that is with Paystack."""
    order, ref = await paid_by_paystack(flow, client, container, fake)
    await flow.deliver(order["id"])
    assert (await ask(client, order["id"], refund_amount_kobo=PART)).status_code == 200
    [row] = await refunds(container, order["id"])
    assert (await decide(client, row.id)).json()["status"] == "processing"
    return order, ref, (await refunds(container, order["id"]))[0]


async def another(container, order_id: str, status: str = "processing") -> RefundRecord:
    """A second refund of the same amount, as when two things are sold out that cost the same."""
    made = await container.payments.create_refund(
        order_id=order_id,
        amount_kobo=PART,
        reason="The same amount again",
        liability="platform",
        stage="after_completion",
        requested_by="system",
        idempotency_key=f"test:{order_id}",
        auto_approve=True,
        reason_code="item_removed",
    )
    assert made["status"] == status, made
    return next(r for r in await refunds(container, order_id) if r.id == made["id"])


async def ago(container, fake: Bank, minutes: int) -> None:
    """Everything about refunds happened that long ago."""
    then = utcnow() - timedelta(minutes=minutes)
    async with container.db.transaction() as s:
        await s.execute(update(RefundRecord).values(created_at=then, decided_at=then, sent_at=then))
    for row in fake.made:
        row["createdAt"] = then.isoformat()


async def refuses(**_):
    raise PaymentProviderError("Transaction has been fully reversed")


def by_hand(fake: Bank, ref: str, status: str = "processed") -> str:
    """Somebody makes a refund on Paystack's own pages. The number it has there."""
    row = {
        "id": 900 + len(fake.made),
        "amount": PART,
        "transaction": fake.number(ref),
        "transaction_reference": ref,
        "status": status,
        "createdAt": datetime.now(UTC).isoformat(),
    }
    fake.made.append(row)
    return str(row["id"])


async def retry(client, refund_id: str):
    return await client.post(f"/v1/admin/refunds/{refund_id}/retry", json={}, headers=auth("finance"))


async def outcome(client, refund_id: str, *, made: bool = True, number: str | None = None):
    said = {"made": made, "note": "I looked on their pages", "provider_refund_id": number}
    return await client.post(f"/v1/admin/refunds/{refund_id}/outcome", json=said, headers=auth("finance"))


# ------------------------------------------------------------------------------------------- attempts and their messages
async def test_a_late_message_about_the_first_attempt_leaves_the_second_alone(flow, client, container):
    fake = Bank()
    order, ref, row = await half_paid_back(flow, client, container, fake)
    fake.made[0]["status"] = "failed"  # its message does not reach us; the sweep asks an hour later
    await ago(container, fake, 70)
    await flow.sweep()
    assert [r.status for r in await refunds(container, order["id"])] == ["failed"]
    assert (await retry(client, row.id)).json()["status"] == "processing"
    [again] = await refunds(container, order["id"])
    assert (again.provider_refund_id, again.former_numbers) == ("101", ["100"])

    late = refund_event(ref, PART, "failed")
    assert (await paystack_event(client, "refund.failed", late)).status_code == 200
    [now] = await refunds(container, order["id"])
    assert now.status == "processing"  # or finance would send it a third time
    fake.made[1]["status"] = "processed"
    await paystack_event(client, "refund.processed", refund_event(ref, PART, "processed"))
    [done] = await refunds(container, order["id"])
    assert done.status == "succeeded" and len(fake.made) == 2


async def test_a_second_attempt_whose_answer_got_lost_is_found_under_its_own_number(flow, client, container):
    fake = Bank()
    order, ref, row = await half_paid_back(flow, client, container, fake)
    fake.made[0]["status"] = "failed"
    await paystack_event(client, "refund.failed", refund_event(ref, PART, "failed"))
    fake.silent = True
    assert (await retry(client, row.id)).json()["status"] == "processing"
    fake.made[1]["status"] = "processed"
    await ago(container, fake, 70)
    await flow.sweep()
    [now] = await refunds(container, order["id"])
    assert (now.status, now.provider_refund_id) == ("succeeded", "101")


async def test_a_refund_that_was_made_after_all_is_not_sent_again(flow, client, container):
    fake = Bank()
    order, ref, row = await half_paid_back(flow, client, container, fake)
    fake.made[0]["status"] = "failed"
    await paystack_event(client, "refund.failed", refund_event(ref, PART, "failed"))

    fake.down = True  # while Paystack cannot be asked, nothing is sent
    assert (await retry(client, row.id)).status_code == 502
    assert [r.status for r in await refunds(container, order["id"])] == ["failed"]

    fake.down = False
    fake.made[0]["status"] = "processing"  # it works on the first one again
    assert (await retry(client, row.id)).json()["status"] == "processing"
    fake.made[0]["status"] = "failed"
    await ago(container, fake, 70)
    await flow.sweep()
    fake.made[0]["status"] = "processed"  # and in the end the customer has the money
    assert (await retry(client, row.id)).json()["status"] == "succeeded"
    assert len(fake.made) == 1 and (await flow.get(order["id"]))["refund_total_kobo"] == PART


async def test_two_refunds_of_the_same_amount_are_told_apart(flow, client, container):
    fake = Bank()
    order, ref, first = await half_paid_back(flow, client, container, fake)
    second = await another(container, order["id"])
    fake.made[1]["status"] = "processed"  # the message names the payment and the amount, not the refund
    await paystack_event(client, "refund.processed", refund_event(ref, PART, "processed"))
    assert {r.id: r.status for r in await refunds(container, order["id"])} == {
        first.id: "processing",
        second.id: "succeeded",
    }


async def test_a_message_that_comes_twice_stops_nothing_else(flow, client, container):
    fake = Bank()
    order, ref, first = await half_paid_back(flow, client, container, fake)
    second = await another(container, order["id"])
    fake.made[0]["status"] = "failed"
    failed = refund_event(ref, PART, "failed")
    await paystack_event(client, "refund.failed", failed)
    await paystack_event(client, "refund.failed", failed | {"processor": "another"})
    assert {r.id: r.status for r in await refunds(container, order["id"])} == {
        first.id: "failed",
        second.id: "processing",
    }


@pytest.mark.parametrize("step", ["process_refund", "refund"])
async def test_an_old_answer_does_not_undo_a_new_attempt(flow, client, container, monkeypatch, step):
    """Paystack was asked about the first attempt, and answers when somebody has pressed "Try again": right before the second
    one goes out, or while it does. The second one's number was lost then, so a third one could go out."""
    fake = Bank()
    order, _, row = await half_paid_back(flow, client, container, fake)
    fake.made[0]["status"] = "failed"
    assert await container.payments.look_at_refund(row.id)
    where = container.payments if step == "process_refund" else container.payments.provider("paystack")
    goes_on = getattr(where, step)

    async def answered_first(*args, **more):
        assert not await container.payments._stands(row.id, "failed", number="100")
        return await goes_on(*args, **more)

    monkeypatch.setattr(where, step, answered_first)
    assert (await retry(client, row.id)).json()["status"] == "processing"
    [now] = await refunds(container, order["id"])
    assert (now.status, now.provider_refund_id, now.former_numbers) == ("processing", "101", ["100"])
    fake.made[1]["status"] = "processed"
    assert await container.payments.look_at_refund(row.id)
    [now] = await refunds(container, order["id"])
    assert (now.status, now.provider_refund_id, len(fake.made)) == ("succeeded", "101", 2)


async def test_two_people_close_two_requests_with_one_number(flow, client, container, monkeypatch):
    fake = Bank()
    order, ref = await paid_by_paystack(flow, client, container, fake)
    await flow.deliver(order["id"])
    assert (await ask(client, order["id"], refund_amount_kobo=PART)).status_code == 200
    made = await container.payments.create_refund(
        order_id=order["id"],
        amount_kobo=PART,
        reason="The same amount again",
        liability="platform",
        stage="after_completion",
        requested_by="staff-2",
        idempotency_key="test:second",
        auto_approve=False,
        reason_code="quality",
    )
    first = next(r for r in await refunds(container, order["id"]) if r.id != made["id"])
    number, look = by_hand(fake, ref), container.payments._made_elsewhere

    async def a_colleague_is_faster(refund_id, typed, **more):
        found = await look(refund_id, typed, **more)
        if refund_id == first.id:
            done = await decide(client, made["id"], provider_refund_id=number)
            assert done.status_code == 200 and done.json()["status"] == "succeeded", done.text
        return found

    monkeypatch.setattr(container.payments, "_made_elsewhere", a_colleague_is_faster)
    no = await decide(client, first.id, provider_refund_id=number)
    assert no.status_code == 422 and "another refund" in no.json()["error"]["message"], no.text
    assert {r.id: r.status for r in await refunds(container, order["id"])} == {
        first.id: "requested",
        made["id"]: "succeeded",
    }


# ------------------------------------------------------------------------------------------- nobody's word is taken
async def test_two_equal_refunds_never_share_a_number(flow, client, container, monkeypatch):
    """Finance tries one again in the very moment in which Paystack makes the other: it is on the list already, and we don't
    know yet whose it is. Both have to go out."""
    fake = Bank()
    order, _ = await paid_by_paystack(flow, client, container, fake)
    await flow.deliver(order["id"])
    paystack = container.payments.provider("paystack")
    send = paystack.refund
    monkeypatch.setattr(paystack, "refund", refuses)
    assert (await ask(client, order["id"], refund_amount_kobo=PART)).status_code == 200
    [first] = await refunds(container, order["id"])
    assert (await decide(client, first.id)).json()["status"] == "failed"

    async def meanwhile(**asked):
        answer = await send(**asked)
        monkeypatch.setattr(paystack, "refund", send)
        assert (await retry(client, first.id)).status_code == 200
        return answer

    monkeypatch.setattr(paystack, "refund", meanwhile)
    second = await another(container, order["id"])
    [made] = fake.made
    made["status"] = "processed"
    await ago(container, fake, 70)
    await flow.sweep()
    now = {r.id: r for r in await refunds(container, order["id"])}
    assert [r.provider_refund_id for r in now.values() if r.provider_refund_id] == ["100"]
    assert sorted(r.status for r in now.values()) == ["processing", "succeeded"]
    # The other one never went out. Finance finds nothing at Paystack, and it is sent.
    [left] = [r for r in now.values() if r.status == "processing"]
    assert left.id in (first.id, second.id)
    assert (await outcome(client, left.id, made=False)).json()["status"] == "failed"
    assert (await retry(client, left.id)).json()["status"] == "processing"
    assert [r["id"] for r in fake.made] == [100, 101]


@pytest.mark.parametrize("overtaken", ["before it asks", "after it asked"])
async def test_a_slow_sweep_gives_a_refund_no_second_number(flow, client, container, monkeypatch, overtaken):
    """Both answers got lost. A sweep has read both refunds, and before it comes to the first one, somebody else finds out
    which number that has. What is left on the list belongs to the other."""
    fake = Bank()
    fake.silent = True
    order, _, first = await half_paid_back(flow, client, container, fake)
    second = await another(container, order["id"])
    await ago(container, fake, 70)
    asks, seen = container.payments._ask_about, []

    async def slowly(rec, given=None):
        if rec.id != first.id or seen:
            return await asks(rec, given)
        seen.append(rec.id)
        if overtaken == "before it asks":
            await container.payments.look_at_refund(first.id)
            return await asks(rec, given)
        answer = await asks(rec, given)
        fake.made[1]["status"] = "processed"  # so that is the one the other finds
        await container.payments.look_at_refund(first.id)
        return answer

    monkeypatch.setattr(container.payments, "_ask_about", slowly)
    await flow.sweep()
    assert seen
    now = {r.id: r for r in await refunds(container, order["id"])}
    assert {now[first.id].provider_refund_id, now[second.id].provider_refund_id} == {"100", "101"}
    assert [r.former_numbers for r in now.values()] == [None, None]


async def test_a_refund_made_on_paystacks_own_pages_gets_on_the_books(flow, client, container):
    fake = Bank()
    order, ref = await paid_by_paystack(flow, client, container, fake)
    await flow.deliver(order["id"])
    number = by_hand(fake, ref)
    await paystack_event(client, "refund.processed", refund_event(ref, PART, "processed"))
    assert "nothing is sent a second time" in (await flow.alerts("finance"))["books_differ"]["text"]

    assert (await ask(client, order["id"], refund_amount_kobo=PART)).status_code == 200
    [row] = await refunds(container, order["id"])
    unknown = await decide(client, row.id, provider_refund_id="123")
    assert unknown.status_code == 422
    assert unknown.json()["error"]["details"]["field"] == "provider_refund_id"
    assert [r.status for r in await refunds(container, order["id"])] == ["requested"]
    done = await decide(client, row.id, provider_refund_id=f" {number} ")
    assert done.json()["status"] == "succeeded", done.text
    assert len(fake.made) == 1 and (await flow.get(order["id"]))["refund_total_kobo"] == PART
    assert await books(client)

    assert (await ask(client, order["id"], refund_amount_kobo=PART)).status_code == 200
    second = next(r for r in await refunds(container, order["id"]) if r.id != row.id)
    no = await decide(client, second.id, provider_refund_id=number)  # one of theirs is not two of ours
    assert no.status_code == 422 and "belongs to another refund" in no.json()["error"]["message"]


async def test_paystack_refuses_what_somebody_made_there_by_hand(flow, client, container, monkeypatch):
    fake = Bank()
    order, ref = await paid_by_paystack(flow, client, container, fake)
    await flow.deliver(order["id"])
    failed, number = by_hand(fake, ref, "failed"), by_hand(fake, ref, "pending")
    monkeypatch.setattr(container.payments.provider("paystack"), "refund", refuses)
    assert (await ask(client, order["id"], refund_amount_kobo=PART)).status_code == 200
    [row] = await refunds(container, order["id"])
    assert (await decide(client, row.id)).json()["status"] == "failed"

    assert (await outcome(client, row.id, made=False)).status_code == 422
    for wrong in (None, "123", failed):
        no = await outcome(client, row.id, number=wrong)
        assert no.status_code == 422, no.text
        assert no.json()["error"]["details"]["field"] == "provider_refund_id"
    assert (await outcome(client, row.id, number=number)).status_code == 409  # still on its way there
    assert [r.status for r in await refunds(container, order["id"])] == ["processing"]
    fake.made[1]["status"] = "processed"
    assert (await outcome(client, row.id)).json()["status"] == "succeeded"
    assert (await flow.get(order["id"]))["refund_total_kobo"] == PART


async def test_the_number_of_another_payments_refund_proves_nothing(flow, client, container, monkeypatch):
    ours, other = await flow.paid_order(), await flow.paid_order()
    total = ours["breakdown"]["total_kobo"]
    # Somebody gave the other payment back on the provider's own pages.
    theirs = await container.sandbox.refund(
        reference=other["payment_reference"], provider_transaction_id=None, amount_kobo=total
    )

    async def silent(**_):
        raise ProviderOutcomeUnknown("no answer")

    with monkeypatch.context() as m:
        m.setattr(container.sandbox, "refund", silent)
        await client.post(f"/v1/orders/{ours['id']}/cancel", json={}, headers=auth("customer"))
    [row] = await refunds(container, ours["id"])
    r = await outcome(client, row.id, number=theirs.provider_refund_id)
    assert r.status_code == 422 and "another payment" in r.json()["error"]["message"]
    assert [x["status"] for x in await mine(client, ours["id"])] == ["on_the_way"]


async def test_a_number_the_provider_does_not_have_proves_nothing(flow, client, container):
    fake = Bank()
    order, _ = await paid_by_paystack(flow, client, container, fake)
    fake.silent = True
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    fake.made.clear()  # it never got there
    [row] = await refunds(container, order["id"])
    r = await outcome(client, row.id, number="999")
    assert r.status_code == 422 and "no refund with that number" in r.json()["error"]["message"]
    assert [r.status for r in await refunds(container, order["id"])] == ["processing"]


async def test_where_we_cannot_look_only_a_number_is_an_answer(flow, client, container, monkeypatch):
    """Flutterwave's refunds can't be listed: that we don't see one does not mean that it was not made."""
    fake = Bank()
    order, _ = await paid_by_paystack(flow, client, container, fake)
    monkeypatch.setattr(container.payments.providers["paystack"], "supports_lists", False)
    fake.silent = True
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    await ago(container, fake, 70)
    [row] = await refunds(container, order["id"])
    for made in (True, False):
        r = await outcome(client, row.id, made=made)
        assert r.status_code == 422 and "own pages" in r.json()["error"]["message"], r.text
    fake.made[0]["status"] = "processed"
    r = await outcome(client, row.id, number="100")
    assert r.status_code == 200 and r.json()["status"] == "succeeded", r.text


# ------------------------------------------------------------------------------------------- the customer's account
async def test_bank_details_reach_a_refund_whose_number_got_lost(flow, client, container):
    fake = Bank()
    order, ref = await paid_by_paystack(flow, client, container, fake)
    total = order["breakdown"]["total_kobo"]
    fake.silent = True
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    fake.made[0]["status"] = "needs-attention"
    await paystack_event(client, "refund.needs-attention", refund_event(ref, total, "needs-attention"))
    [row] = await mine(client, order["id"])
    assert row["status"] == "needs_details"
    await ago(container, fake, 20)  # the customer answers twenty minutes later
    url = f"/v1/orders/{order['id']}/refunds/{row['id']}/bank-details"
    r = await client.post(url, json=BANK | {"confirm": True}, headers=auth("customer"))
    assert r.status_code == 200 and r.json()["refund"]["status"] == "on_the_way", r.text
    assert [a["account_number"] for a in fake.accounts] == [BANK["account_number"]]


@pytest.mark.parametrize("said", ["processing", "pending"])
async def test_a_late_message_does_not_close_the_form(flow, client, container, said):
    fake = Bank()
    order, ref = await paid_by_paystack(flow, client, container, fake)
    total = order["breakdown"]["total_kobo"]
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    fake.made[0]["status"] = "needs-attention"
    await paystack_event(client, "refund.needs-attention", refund_event(ref, total, "needs-attention"))
    await paystack_event(client, f"refund.{said}", refund_event(ref, total, said))  # sent first, comes second
    assert [x["status"] for x in await mine(client, order["id"])] == ["needs_details"]


async def test_the_account_is_not_asked_for_again(flow, client, container, monkeypatch):
    """The customer names their account while the hourly question is on its way: its answer is older than that."""
    fake = Bank()
    order, ref = await paid_by_paystack(flow, client, container, fake)
    total = order["breakdown"]["total_kobo"]
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    fake.made[0]["status"] = "needs-attention"
    await paystack_event(client, "refund.needs-attention", refund_event(ref, total, "needs-attention"))
    [row] = await mine(client, order["id"])
    look, told = container.payments._look_up, flow.told("customer")

    async def named_meanwhile(rec, number, **more):
        answer = await look(rec, number, **more)
        monkeypatch.setattr(container.payments, "_look_up", look)
        url = f"/v1/orders/{order['id']}/refunds/{row['id']}/bank-details"
        r = await client.post(url, json=BANK | {"confirm": True}, headers=auth("customer"))
        assert r.status_code == 200, r.text
        return answer

    monkeypatch.setattr(container.payments, "_look_up", named_meanwhile)
    assert not await container.payments.look_at_refund(row["id"])
    assert [x["status"] for x in await mine(client, order["id"])] == ["on_the_way"]
    assert flow.told("customer").count(told[-1]) == told.count(told[-1])  # "We need your bank details", once


# ------------------------------------------------------------------------------------------- the money is gone already
async def test_a_refund_is_not_paid_on_top_of_what_the_bank_took_back(flow, client, container):
    fake = Bank()
    order, ref = await paid_by_paystack(flow, client, container, fake)
    total = order["breakdown"]["total_kobo"]
    await flow.deliver(order["id"])
    await ask(client, order["id"], refund_amount_kobo=PART)
    [row] = await refunds(container, order["id"])
    end = dispute(ref, status="resolved", resolution="merchant-accepted", refund_amount=total)
    assert (await paystack_event(client, "charge.dispute.resolve", end)).status_code == 200
    r = await decide(client, row.id)
    assert r.status_code == 200 and r.json()["status"] == "called_off", r.text
    assert fake.made == [] and "another way" in r.json()["provider_note"]
    # The customer sees what their bank did, and is not told that something was refused.
    assert [(x["status"], x["amount_kobo"]) for x in await mine(client, order["id"])] == [
        ("paid_back", total)
    ]
    assert "Refund not approved" not in flow.told("customer")
    async with container.db.session() as s:
        noted = await s.scalars(select(AuditEvent.action).where(AuditEvent.resource_id == row.id))
        payment = await s.scalar(select(PaymentRecord).where(PaymentRecord.reference == ref))
    assert "refund.called_off" in list(noted) and payment.refunded_kobo == payment.amount_kobo == total
    assert (await books(client))["cash:paystack"] == 0


async def test_a_row_is_read_again_when_it_is_locked(flow, container):
    await flow.paid_order()
    async with container.db.transaction() as s:
        payment = await s.scalar(select(PaymentRecord))
        await s.execute(text("UPDATE payment_records SET refunded_kobo = 500000"))  # another worker's refund
        assert payment.refunded_kobo == 0
        assert (await locked(s, PaymentRecord, payment.id)).refunded_kobo == 500_000
