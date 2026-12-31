"""Fixes from the money audit: split exposure, Paystack refund events, vouchers, refund repair, staff guards,
reconciliation and limits."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select, text, update
from test_settlements import connect_bank, owed

from conftest import PRINCIPALS, auth, idem
from gudmeal_api.errors import PaymentProviderError
from gudmeal_api.ledger.tables import PaymentRecord, RefundRecord
from gudmeal_api.payments.paystack import PaystackProvider
from gudmeal_api.services import orders as orders_mod

SK = "sk_test_unit_only"
SHOP = "r-jollof-junction"


async def refunds(container, order_id: str) -> list[RefundRecord]:
    async with container.db.session() as s:
        return list(
            (await s.execute(select(RefundRecord).where(RefundRecord.order_id == order_id))).scalars()
        )


async def staff_move(client, order_id: str, to: str, who: str = "ops", **extra):
    return await client.post(
        f"/v1/admin/orders/{order_id}/transition",
        json={"to": to, "reason": "Staff decision", **extra},
        headers=auth(who),
    )


# ------------------------------------------------------------------------------------------- split exposure
async def test_a_shop_past_its_limit_for_money_paid_ahead_is_not_split(flow, client, container):
    await connect_bank(client)
    first = await flow.paid_order()
    share = (await container.repos.orders.get(first["id"])).settlement.restaurant_earning_kobo
    container.payments.split_exposure_limit = share  # one unfinished split order is all this shop may have
    second = await flow.paid_order()
    async with container.db.session() as s:
        rows = {
            p.order_id: p.split_amount_kobo
            for p in (await s.execute(select(PaymentRecord))).scalars()
            if p.status == "succeeded"
        }
    assert rows[first["id"]] == share and rows[second["id"]] == 0


async def test_a_shop_that_owes_money_back_is_not_paid_ahead_until_it_is_even(flow, client, container):
    """Its share of an order that came to nothing is on its bank account. It comes out of what the shop earns next: a shop
    whose payments are all split has no weekly payout that it could come out of."""
    await connect_bank(client)

    async def split(order: dict) -> int:
        async with container.db.session() as s:
            row = await s.scalar(select(PaymentRecord).where(PaymentRecord.order_id == order["id"]))
        assert (await flow.doc(order["id"])).payment.split_to_business_kobo == row.split_amount_kobo
        return row.split_amount_kobo

    under_way, called_off = await flow.paid_order(), await flow.paid_order()
    share = (await flow.doc(under_way["id"])).settlement.restaurant_earning_kobo
    # An order that is still under way is no debt.
    assert (await split(under_way), await split(called_off)) == (share, share)
    r = await client.post(f"/v1/orders/{called_off['id']}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 200, r.text
    third = await flow.paid_order()
    assert await split(third) == 0
    assert (await flow.deliver(third["id"]))["status"] == "completed"
    assert await owed(container) == -share  # even: only the order under way was paid ahead
    fourth = await flow.paid_order()
    assert await split(fourth) == share
    for order in (under_way, fourth):
        assert (await flow.deliver(order["id"]))["status"] == "completed"
    assert await owed(container) == 0


# ------------------------------------------------------------------------------------------- Paystack refunds
class FakePaystack:
    """Paystack's HTTP contract, as far as a card payment and its refund need it."""

    def __init__(self) -> None:
        self.amounts: dict[str, int] = {}
        self.refund_times_out = False
        self.payment = "success"  # what Paystack says when asked about a payment
        self.refund = "pending"  # and about a refund
        self.arrived: int | None = None  # when it is not what was asked for
        self.refunds: list[dict] = []  # its own list of them
        self.accounts: list[dict] = []  # the bank accounts it was given for a refund

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/transaction/initialize":
            body = json.loads(request.content)
            self.amounts[body["reference"]] = int(body["amount"])
            data = {"authorization_url": "https://checkout.paystack.com/x", "reference": body["reference"]}
            return httpx.Response(200, json={"status": True, "data": data})
        if path.startswith("/transaction/verify/"):
            ref = path.rsplit("/", 1)[1]
            amount = self.amounts[ref] if self.arrived is None else self.arrived
            data = {"id": self.number(ref), "status": self.payment, "reference": ref, "amount": amount}
            return httpx.Response(200, json={"status": True, "data": {**data, "currency": "NGN"}})
        if path == "/refund" and request.method == "GET":
            return httpx.Response(200, json={"status": True, "data": self.refunds})
        if path == "/refund":
            if self.refund_times_out:
                raise httpx.ReadTimeout("no answer", request=request)
            return httpx.Response(200, json={"status": True, "data": {"id": 77, "status": "pending"}})
        if path == "/refund/77":
            return httpx.Response(200, json={"status": True, "data": {"id": 77, "status": self.refund}})
        if path == "/refund/retry_with_customer_details/77":
            self.accounts.append(json.loads(request.content)["refund_account_details"])
            return httpx.Response(200, json={"status": True, "data": {"id": 77, "status": "processing"}})
        return httpx.Response(404, json={"status": False, "message": "not found"})

    def number(self, ref: str) -> int:
        """Paystack's own number of a payment."""
        return 4099 + list(self.amounts).index(ref)

    def lists(self, ref: str, amount: int, number: int = 77) -> None:
        """Paystack did make the refund: it is on its list."""
        now = datetime.now(UTC).isoformat()
        self.refunds.append(
            {
                "id": number,
                "amount": amount,
                "transaction_reference": ref,
                "status": self.refund,
                "createdAt": now,
            }
        )


def use_paystack(container, fake: FakePaystack) -> None:
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    container.payments.providers["paystack"] = PaystackProvider(SK, http=http)


async def make_older(container, table: type[PaymentRecord | RefundRecord], column: str, by: timedelta):
    """Move a time in every row of a table back."""
    async with container.db.transaction() as s:
        await s.execute(update(table).values({column: datetime.now(UTC) - by}))


async def paystack_event(client, event: str, data: dict):
    body = json.dumps({"event": event, "data": data}).encode()
    signature = hmac.new(SK.encode(), body, hashlib.sha512).hexdigest()
    return await client.post(
        "/v1/webhooks/paystack", content=body, headers={"x-paystack-signature": signature}
    )


async def paid_by_paystack(flow, client, container, fake: FakePaystack) -> tuple[dict, str]:
    use_paystack(container, fake)
    order = await flow.order()
    r = await client.post(
        f"/v1/orders/{order['id']}/checkout",
        json={"provider": "paystack"},
        headers={**auth("customer"), **idem()},
    )
    assert r.status_code == 200, r.text
    ref = r.json()["reference"]
    r = await paystack_event(client, "charge.success", {"id": fake.number(ref), "reference": ref})
    assert r.status_code == 200 and (await flow.get(order["id"]))["status"] == "submitted_to_restaurant"
    return order, ref


def refund_event(ref: str, amount: int, status: str) -> dict:
    """The shape Paystack sends: the payment's reference and the amount, no id of the refund."""
    return {
        "status": status,
        "transaction_reference": ref,
        "refund_reference": "132013318360" if status == "processed" else None,
        "amount": str(amount),
        "currency": "NGN",
        "processor": "mpgs_zen",
        "customer": {"first_name": "Ada", "last_name": "Obi", "email": "ada@example.com"},
        "integration": 463433,
        "domain": "test",
    }


async def test_paystack_refund_events_finish_the_refund(flow, client, container):
    order, ref = await paid_by_paystack(flow, client, container, FakePaystack())
    total = order["breakdown"]["total_kobo"]
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    assert [r.status for r in await refunds(container, order["id"])] == ["processing"]
    assert (
        await paystack_event(client, "refund.pending", refund_event(ref, total, "pending"))
    ).status_code == 200
    assert (await flow.get(order["id"]))["status"] == "refund_pending"
    wrong = await paystack_event(client, "refund.processed", refund_event(ref, total - 1, "processed"))
    assert wrong.status_code == 200 and (await flow.get(order["id"]))["status"] == "refund_pending"
    r = await paystack_event(
        client,
        "refund.processed",
        refund_event(ref, total, "processed") | {"refund_reference": "132013318361"},
    )
    assert r.status_code == 200
    final = await flow.get(order["id"])
    assert final["status"] == "refunded" and final["refund_total_kobo"] == total


async def test_a_refund_paystack_cannot_send_without_bank_details_is_shown_to_finance(
    flow, client, container
):
    """Paid by bank transfer, Paystack does not always know the account: it stops and asks for one. The customer is
    told nothing of a refund that has not happened, and the amount cannot be refunded a second time meanwhile."""
    order, ref = await paid_by_paystack(flow, client, container, FakePaystack())
    total = order["breakdown"]["total_kobo"]
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    stopped = refund_event(ref, total, "needs-attention")
    for _ in range(2):  # Paystack may say it twice
        assert (await paystack_event(client, "refund.needs-attention", stopped)).status_code == 200
    [row] = await refunds(container, order["id"])
    assert row.status == "needs_attention" and "bank details" in row.provider_note
    assert (await flow.get(order["id"]))["status"] == "refund_pending"
    assert not [n for n in container.notifier.sent if n.title == "Refund sent"]
    overview = (await client.get("/v1/admin/overview", headers=auth("finance"))).json()
    assert overview["failed_refunds"] == 1  # on finance's list of things to act on
    listed = (await client.get("/v1/admin/refunds?status=needs_attention", headers=auth("finance"))).json()
    assert [(r["order_id"], r["amount_kobo"]) for r in listed] == [(order["id"], total)]
    r = await client.post(f"/v1/admin/refunds/{row.id}/retry", json={}, headers=auth("finance"))
    assert r.status_code == 422, r.text  # Paystack still holds it: sending it again could pay twice

    # Somebody gives Paystack the account (on its dashboard, for now), and the money goes.
    done = await paystack_event(client, "refund.processed", refund_event(ref, total, "processed"))
    assert done.status_code == 200
    final = await flow.get(order["id"])
    assert final["status"] == "refunded" and final["refund_total_kobo"] == total
    [row] = await refunds(container, order["id"])
    assert (row.status, row.provider_note) == ("succeeded", None)  # nobody waits for bank details any more


async def test_a_refund_the_provider_did_not_answer_stays_processing(flow, client, container):
    fake = FakePaystack()
    order, ref = await paid_by_paystack(flow, client, container, fake)
    fake.refund_times_out = True
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    (refund,) = await refunds(container, order["id"])
    assert refund.status == "processing" and "no answer" in refund.provider_note
    failed = await paystack_event(
        client, "refund.failed", refund_event(ref, order["breakdown"]["total_kobo"], "failed")
    )
    assert failed.status_code == 200
    assert [r.status for r in await refunds(container, order["id"])] == ["failed"]


async def test_finance_can_try_a_failed_refund_again(flow, client, container, monkeypatch):
    order = await flow.paid_order()
    real = container.sandbox.refund

    async def refuse(**_):
        raise PaymentProviderError("Insufficient balance")

    monkeypatch.setattr(container.sandbox, "refund", refuse)
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    (refund,) = await refunds(container, order["id"])
    assert refund.status == "failed" and (await flow.get(order["id"]))["status"] == "refund_pending"
    monkeypatch.setattr(container.sandbox, "refund", real)
    again = await container.payments.retry_refund(PRINCIPALS["finance"], refund.id)
    assert again["status"] == "succeeded" and (await flow.get(order["id"]))["status"] == "refunded"
    try:
        await container.payments.retry_refund(PRINCIPALS["finance"], refund.id)
    except Exception as exc:
        assert "Only a refund that could not be made can be tried again" in str(exc)
    else:
        raise AssertionError("a refund that succeeded must not be sent again")


async def test_a_refund_rejected_before_delivery_goes_back_to_staff_not_into_a_dead_end(
    flow, client, container
):
    """Rejecting used to leave the order "refund in progress" for good: nothing could refund or complete it."""
    order = await flow.paid_order()
    assert (await staff_move(client, order["id"], "refund_pending")).status_code == 200
    (refund,) = await refunds(container, order["id"])
    decision = f"/v1/admin/refunds/{refund.id}/decision"
    r = await client.post(decision, json={"approve": False, "note": "Which order?"}, headers=auth("finance"))
    assert r.status_code == 200, r.text
    held = await flow.get(order["id"])
    assert held["status"] == "disputed" and held["progress"]["label"] == "Under review"
    told = [n for n in container.notifier.sent if n.recipient_uid == PRINCIPALS["customer"].uid]
    assert told[-1].title == "Under review"  # the last thing they heard was that a refund had started

    assert (await staff_move(client, order["id"], "refund_pending")).status_code == 200
    again = next(x for x in await refunds(container, order["id"]) if x.status == "requested")
    r = await client.post(
        f"/v1/admin/refunds/{again.id}/decision", json={"approve": True}, headers=auth("finance")
    )
    assert r.status_code == 200 and (await flow.get(order["id"]))["status"] == "refunded"


async def test_a_refund_rejected_after_delivery_completes_the_order_again_and_tells_the_customer(
    flow, client, container
):
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    r = await staff_move(client, order["id"], "refund_pending", refund_amount_kobo=50_000)
    assert r.status_code == 200, r.text
    (refund,) = await refunds(container, order["id"])
    r = await client.post(
        f"/v1/admin/refunds/{refund.id}/decision",
        json={"approve": False, "note": "Photo shows the item was in the bag"},
        headers=auth("finance"),
    )
    assert r.status_code == 200 and (await flow.get(order["id"]))["status"] == "completed"
    told = [n for n in container.notifier.sent if n.recipient_uid == PRINCIPALS["customer"].uid][-1]
    assert told.title == "Refund not approved" and "Photo" not in told.body  # the note is for the team


async def test_the_sweep_pays_out_an_approved_refund_that_was_interrupted(
    flow, client, container, monkeypatch
):
    order = await flow.paid_order()
    real = container.payments.process_refund

    async def interrupted(_refund_id: str):
        raise RuntimeError("the server stopped here")

    monkeypatch.setattr(container.payments, "process_refund", interrupted)
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    assert [x.status for x in await refunds(container, order["id"])] == ["approved"]
    monkeypatch.setattr(container.payments, "process_refund", real)

    sweep = {"url": "/internal/jobs/sweep", "headers": {"X-Internal-Token": "test-internal-secret"}}
    assert (await client.post(**sweep)).json()["refunds_resumed"] == 0  # it may still be on its way
    await make_older(container, RefundRecord, "decided_at", timedelta(minutes=10))
    assert (await client.post(**sweep)).json()["refunds_resumed"] == 1
    done = await flow.get(order["id"])
    assert done["status"] == "refunded" and done["refund_total_kobo"] == order["breakdown"]["total_kobo"]


@pytest.mark.parametrize(
    ("says", "refund_is", "order_is"),
    [("processed", "succeeded", "refunded"), ("failed", "failed", "refund_pending")],
)
async def test_the_sweep_asks_about_a_refund_whose_message_never_came(
    flow, client, container, says, refund_is, order_is
):
    fake = FakePaystack()
    order, _ = await paid_by_paystack(flow, client, container, fake)
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    assert [x.status for x in await refunds(container, order["id"])] == ["processing"]
    fake.refund = says  # Paystack has settled it, but its message was lost
    assert await container.payments.resume_refunds() == 0  # the message may still come
    await make_older(container, RefundRecord, "sent_at", timedelta(hours=2))
    assert await container.payments.resume_refunds() == 1
    assert [x.status for x in await refunds(container, order["id"])] == [refund_is]
    assert (await flow.get(order["id"]))["status"] == order_is  # a failed one waits for finance to try again


async def test_a_refund_tried_again_is_not_judged_by_the_first_attempt(flow, client, container):
    """The second attempt got no answer. Asked about the first one, Paystack says "failed", and that is not about this one."""
    fake = FakePaystack()
    order, ref = await paid_by_paystack(flow, client, container, fake)
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    (refund,) = await refunds(container, order["id"])
    assert refund.provider_refund_id == "77"
    total = order["breakdown"]["total_kobo"]
    await paystack_event(client, "refund.failed", refund_event(ref, total, "failed"))
    fake.refund, fake.refund_times_out = "failed", True
    r = await client.post(f"/v1/admin/refunds/{refund.id}/retry", headers=auth("finance"))
    assert r.json()["status"] == "processing"
    await make_older(container, RefundRecord, "decided_at", timedelta(hours=2))
    await container.payments.resume_refunds()
    assert [x.status for x in await refunds(container, order["id"])] == ["processing"]
    await paystack_event(client, "refund.processed", refund_event(ref, total, "processed"))
    assert (await flow.get(order["id"]))["status"] == "refunded"


async def test_finance_settles_a_refund_the_provider_never_answered(flow, client, container):
    """Nobody's word is taken for it: Paystack is asked first, and what it says counts."""
    fake = FakePaystack()
    order, ref = await paid_by_paystack(flow, client, container, fake)
    fake.refund_times_out = True
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    (refund,) = await refunds(container, order["id"])
    url = f"/v1/admin/refunds/{refund.id}/outcome"

    async def outcome(
        made: bool, who: str = "finance", note: str = "Looked it up in the Paystack dashboard", **more
    ):
        return await client.post(url, json={"made": made, "note": note, **more}, headers=auth(who))

    assert (await outcome(False, who="support")).status_code == 403
    assert (await outcome(False, note=" ")).status_code == 422
    r = await outcome(False)  # Paystack may still be working on it
    assert r.status_code == 409 and r.json()["error"]["code"] == "still_running"
    await make_older(container, RefundRecord, "sent_at", timedelta(hours=2))
    r = await outcome(True)  # it knows of no such refund, so nobody can say that it was made
    assert r.status_code == 422 and r.json()["error"]["details"]["field"] == "provider_refund_id"
    r = await outcome(False)  # and so it can be sent again
    assert r.status_code == 200 and r.json()["status"] == "failed", r.text
    assert (await client.get("/v1/admin/overview", headers=auth("admin"))).json()["failed_refunds"] == 1
    r = await client.post(f"/v1/admin/refunds/{refund.id}/retry", headers=auth("finance"))
    assert r.json()["status"] == "processing"

    # This time Paystack did make it, but its answer was lost. It is on its list.
    r = await outcome(False)
    assert r.status_code == 409  # not finished at Paystack
    fake.refund = "processed"
    fake.lists(ref, order["breakdown"]["total_kobo"])
    r = await outcome(False)  # whatever is said here: Paystack paid it
    assert r.status_code == 200 and r.json()["status"] == "succeeded", r.text
    assert r.json()["provider_refund_id"] == "77"
    assert (await flow.get(order["id"]))["status"] == "refunded"
    assert (await outcome(True)).status_code == 422  # settled once


async def test_a_double_charge_is_refunded_even_if_its_event_is_lost_and_never_closes_another_refund(
    flow, client, container, monkeypatch
):
    use_paystack(container, FakePaystack())
    order = await flow.order()
    refs = {}
    for provider in ("local_sandbox", "paystack"):
        r = await client.post(
            f"/v1/orders/{order['id']}/checkout",
            json={"provider": provider},
            headers={**auth("customer"), **idem()},
        )
        refs[provider] = r.json()["reference"]
    await client.post(f"/v1/dev/sandbox-checkout/{refs['local_sandbox']}/complete?outcome=success")
    real = container.orders.emitter.emit

    async def lost(topic: str, payload: dict) -> None:
        if topic != "payment.orphaned":
            await real(topic, payload)

    monkeypatch.setattr(container.orders.emitter, "emit", lost)
    await paystack_event(client, "charge.success", {"id": 4099, "reference": refs["paystack"]})
    monkeypatch.setattr(container.orders.emitter, "emit", real)
    assert await refunds(container, order["id"]) == []  # charged twice, and nothing is giving it back

    now = timedelta(seconds=-60)
    assert (await container.orders.repair_lost_events(now))["late_payments_refunded"] == 1
    assert (await container.orders.repair_lost_events(now))["late_payments_refunded"] == 0
    (extra,) = await refunds(container, order["id"])
    total = order["breakdown"]["total_kobo"]
    assert (extra.status, extra.amount_kobo) == ("processing", total)

    # The next day support gives part of the order back. Paystack then finishes the double charge's refund: that
    # money is not this refund, so the order still waits for its own.
    assert (await flow.deliver(order["id"]))["status"] == "completed"
    r = await staff_move(client, order["id"], "refund_pending", refund_amount_kobo=300_000)
    assert r.status_code == 200, r.text
    await paystack_event(client, "refund.processed", refund_event(refs["paystack"], total, "processed"))
    waiting = await flow.get(order["id"])
    assert waiting["status"] == "refund_pending" and waiting["refund_total_kobo"] == 0
    part = next(x for x in await refunds(container, order["id"]) if x.status == "requested")
    await client.post(
        f"/v1/admin/refunds/{part.id}/decision", json={"approve": True}, headers=auth("finance")
    )
    done = await flow.get(order["id"])
    assert done["status"] == "partially_refunded" and done["refund_total_kobo"] == 300_000


# ------------------------------------------------------------------------------- a shop's own commission
async def test_a_shop_can_have_its_own_commission_and_orders_already_made_keep_theirs(
    flow, client, container
):
    path = f"/v1/admin/restaurants/{SHOP}/commission"
    before = await flow.paid_order()
    for who in ("finance", "ops", "marketing", "owner"):  # prices are the super administrator's
        r = await client.put(path, json={"commission_bps": 0, "reason": "a favour"}, headers=auth(who))
        assert r.status_code == 403, who
    too_much = {"commission_bps": 9_000, "reason": "a typing mistake"}
    assert (await client.put(path, json=too_much, headers=auth("admin"))).status_code == 422
    agreed = {"commission_bps": 1_000, "reason": "Agreed for the first year"}
    assert (await client.put(path, json=agreed, headers=auth("admin"))).status_code == 204

    after = await flow.paid_order()
    old = (await container.repos.orders.get(before["id"])).settlement
    new = (await container.repos.orders.get(after["id"])).settlement
    assert old.commission_bps == 1_500 and new.commission_bps == 1_000
    assert new.commission_kobo == after["breakdown"]["subtotal_kobo"] // 10
    r = await client.get(f"/v1/admin/audit?resource_id={SHOP}", headers=auth("admin"))
    entry = next(e for e in r.json() if e["action"] == "restaurant.commission_changed")
    assert entry["details"]["to_bps"] == 1_000 and entry["details"]["reason"] == agreed["reason"]

    back = {"commission_bps": None, "reason": "The first year is over"}
    assert (await client.put(path, json=back, headers=auth("admin"))).status_code == 204
    again = await flow.paid_order()
    assert (await container.repos.orders.get(again["id"])).settlement.commission_bps == 1_500


async def test_a_businesss_commission_counts_in_all_its_branches(client, container):
    main = await container.repos.restaurants.get(SHOP)
    await container.repos.restaurants.update(SHOP, {"business_id": "YCB-TEST22"})
    branch = main.model_copy(update={"id": "r-jj-yaba", "slug": "jj-yaba", "business_id": "YCB-TEST22"})
    await container.repos.restaurants.create(branch)
    body = {"commission_bps": 800, "reason": "Agreed with the business"}
    r = await client.put("/v1/admin/restaurants/r-jj-yaba/commission", json=body, headers=auth("admin"))
    assert r.status_code == 204
    shops = {r.id: r.commission_bps for r in await container.repos.restaurants.find()}
    assert shops[SHOP] == shops["r-jj-yaba"] == 800
    assert shops["r-suya-lane"] is None
    assert (
        await client.put("/v1/admin/restaurants/r-nowhere/commission", json=body, headers=auth("admin"))
    ).status_code == 404


# ------------------------------------------------------------------------------------------- vouchers
@pytest.mark.parametrize(
    ("code", "change", "says"),
    [
        ("AB", {}, "3 to 40"),
        ("TWO WORDS", {}, "3 to 40"),
        ("BIG", {"kind": "percent", "value": 20_000}, "100%"),
        ("BACKWARDS", {"starts_at": "2027-02-01T00:00:00Z", "ends_at": "2027-01-01T00:00:00Z"}, "before"),
        ("NOSHOP", {"restaurant_id": "r-nowhere"}, "shop"),
        ("NOZONE", {"ends_at": "2027-01-01T00:00:00"}, "timezone"),
    ],
)
async def test_a_promo_code_that_could_never_work_is_refused_in_plain_words(client, code, change, says):
    body = {"kind": "fixed", "value": 50_000, **change}
    r = await client.put(f"/v1/admin/vouchers/{code}", json=body, headers=auth("admin"))
    assert r.status_code == 422, r.text
    assert says in r.text
    assert code not in [
        v["code"] for v in (await client.get("/v1/admin/vouchers", headers=auth("admin"))).json()
    ]


async def test_the_team_sees_its_own_promo_codes_and_changing_one_keeps_its_count(flow, client, container):
    body = {"kind": "fixed", "value": 50_000, "usage_limit": 100}
    assert (
        await client.put("/v1/admin/vouchers/opening1", json=body, headers=auth("admin"))
    ).status_code == 200
    await flow.paid_order(voucher="OPENING1")
    mine = await container.repos.vouchers.get("OPENING1")
    await container.repos.vouchers.save(
        mine.model_copy(update={"code": "PTS-ADA-2", "customer_id": "cust-1", "source": "points"})
    )
    r = await client.put(
        "/v1/admin/vouchers/OPENING1", json={**body, "is_active": False}, headers=auth("admin")
    )
    assert r.json()["used_count"] == 1 and r.json()["is_active"] is False
    listed = {v["code"]: v for v in (await client.get("/v1/admin/vouchers", headers=auth("admin"))).json()}
    assert listed["OPENING1"]["used_count"] == 1
    assert "PTS-ADA-2" not in listed  # a customer's own reward
    assert (await client.get("/v1/admin/vouchers", headers=auth("support"))).status_code == 403


async def test_a_voucher_is_counted_when_the_order_is_made_and_given_back_if_it_comes_to_nothing(
    flow, client, container
):
    r = await client.put(
        "/v1/admin/vouchers/ONCE10",
        json={"code": "ONCE10", "kind": "fixed", "value": 50_000, "usage_limit": 1, "per_customer_limit": 1},
        headers=auth("admin"),
    )
    assert r.status_code == 200, r.text
    held = await flow.order(voucher="ONCE10")
    assert held["breakdown"]["discount_kobo"] == 50_000

    async def quote_again(who: str = "customer"):
        body = {
            "restaurant_id": SHOP,
            "lines": [{"item_id": f"{SHOP}-drink-0", "quantity": 20}],
            "fulfillment": "pickup",
            "voucher_code": "ONCE10",
        }
        return await client.post("/v1/quotes", json=body, headers=auth(who))

    blocked = await quote_again()
    assert blocked.status_code == 422 and "not paid for yet" in blocked.json()["error"]["message"]
    assert (await quote_again("customer2")).status_code == 422  # used up for everyone while it is held

    await client.post(f"/v1/orders/{held['id']}/cancel", json={}, headers=auth("customer"))
    assert (await quote_again()).status_code == 201  # given back with the unpaid order

    paid = await flow.paid_order(voucher="ONCE10")
    assert (await quote_again()).status_code == 422
    await client.post(f"/v1/orders/{paid['id']}/cancel", json={}, headers=auth("customer"))
    assert (await flow.get(paid["id"]))["status"] == "refunded"
    assert (await quote_again()).status_code == 201  # refunded in full before it was completed

    used = await flow.paid_order(voucher="ONCE10")
    await container.tasks.run_all(orders_mod.TASK_UNPAID_EXPIRY)  # paid orders are left alone
    assert (await flow.deliver(used["id"]))["status"] == "completed"
    assert (await quote_again()).status_code == 422
    assert (await container.repos.vouchers.get("ONCE10")).used_count == 1


@pytest.mark.parametrize(("by", "again"), [("shop", False), ("shop", True), ("team", False)])
async def test_a_voucher_does_not_wait_for_the_money(flow, client, container, by, again):
    """The shop turns the order down, and the refund takes days. The customer can use the voucher for another order at once. A
    refund that our team asks for has to be agreed to first: until then the voucher stays with the order."""
    voucher = {"code": "ONCE10", "kind": "fixed", "value": 50_000, "per_customer_limit": 1}
    r = await client.put("/v1/admin/vouchers/ONCE10", json=voucher, headers=auth("admin"))
    assert r.status_code == 200, r.text
    use_paystack(container, FakePaystack())
    order = await flow.order(voucher="ONCE10")
    r = await client.post(
        f"/v1/orders/{order['id']}/checkout",
        json={"provider": "paystack"},
        headers={**auth("customer"), **idem()},
    )
    ref = r.json()["reference"]
    await paystack_event(client, "charge.success", {"id": 4099, "reference": ref})
    if by == "shop":
        path, body, who = (
            f"partner/restaurants/{SHOP}/orders/{order['id']}/reject",
            {"reason": "No rice"},
            "kitchen",
        )
    else:
        path, body, who = (
            f"admin/orders/{order['id']}/transition",
            {"to": "refund_pending", "reason": "Closed"},
            "ops",
        )
    r = await client.post(f"/v1/{path}", json=body, headers=auth(who))
    assert r.status_code == 200, r.text
    assert (await flow.get(order["id"]))["status"] == "refund_pending"

    async def used() -> int:
        return (await container.repos.vouchers.get("ONCE10")).used_count

    if by == "team":
        assert await used() == 1
        [asked] = await refunds(container, order["id"])
        decision = {"approve": True, "note": "Yes", "amount_kobo": asked.amount_kobo}
        r = await client.post(
            f"/v1/admin/refunds/{asked.id}/decision", json=decision, headers=auth("finance")
        )
        assert r.status_code == 200, r.text
    else:
        assert await used() == 0
        if again:
            assert (await flow.order(voucher="ONCE10"))["breakdown"]["discount_kobo"] == 50_000
    total = order["breakdown"]["total_kobo"]
    await paystack_event(client, "refund.processed", refund_event(ref, total, "processed"))
    assert (await flow.get(order["id"]))["status"] == "refunded"
    assert await used() == int(again)  # given back once


# ------------------------------------------------------------------------------------------- the sweep
async def test_the_sweep_restarts_refunds_and_refunds_late_payments_whose_event_was_lost(
    flow, client, container, monkeypatch
):
    order = await flow.paid_order()
    late = await flow.order()
    r = await client.post(
        f"/v1/orders/{late['id']}/checkout", json={}, headers={**auth("customer"), **idem()}
    )
    late_ref = r.json()["reference"]
    await client.post(f"/v1/orders/{late['id']}/cancel", json={}, headers=auth("customer"))
    real = container.orders.emitter.emit

    async def lost(topic: str, payload: dict) -> None:
        if topic not in ("order.refund_pending", "payment.orphaned"):
            await real(topic, payload)

    monkeypatch.setattr(container.orders.emitter, "emit", lost)
    await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    await client.post(f"/v1/dev/sandbox-checkout/{late_ref}/complete?outcome=success")
    assert (await flow.get(order["id"]))["status"] == "refund_pending"
    assert await refunds(container, order["id"]) == [] and await refunds(container, late["id"]) == []

    monkeypatch.setattr(container.orders.emitter, "emit", real)
    assert await container.orders.repair_lost_events(timedelta(seconds=-60)) == {
        "refunds_restarted": 1,
        "refunds_finished": 0,
        "late_payments_refunded": 1,
    }
    assert (await flow.get(order["id"]))["status"] == "refunded"
    assert [x.status for x in await refunds(container, late["id"])] == ["succeeded"]
    assert await container.orders.repair_lost_events(timedelta(seconds=-60)) == {
        "refunds_restarted": 0,
        "refunds_finished": 0,
        "late_payments_refunded": 0,
    }


async def test_the_sweep_finds_completed_orders_that_were_not_settled(flow, client, container):
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    assert await container.orders.unsettled_completed(timedelta(seconds=-60)) == []
    await container.repos.orders.update(order["id"], {"settled_at": None})
    found = await container.orders.unsettled_completed(timedelta(seconds=-60))
    assert [o.id for o in found] == [order["id"]]


async def test_an_order_that_cannot_be_settled_stops_no_other_repair(flow, client, container):
    """The books refuse an order whose parts do not add up. Every run of the job stopped at it, and with it the repairs of
    everybody else's orders."""
    odd, fine = await flow.paid_order(), await flow.paid_order()
    stored = await container.repos.orders.get(odd["id"])
    parts = stored.breakdown.model_dump(mode="json")
    await container.repos.orders.update(
        odd["id"], {"breakdown": parts | {"vat_kobo": parts["vat_kobo"] - 100}}
    )
    long_ago = datetime.now(UTC) - timedelta(minutes=30)
    for order in (odd, fine):
        await flow.deliver(order["id"])
        await container.repos.orders.update(order["id"], {"settled_at": None, "completed_at": long_ago})
    r = await client.post("/internal/jobs/sweep", headers={"X-Internal-Token": "test-internal-secret"})
    assert r.status_code == 200, r.text
    assert (await container.repos.orders.get(fine["id"])).settled_at is not None
    assert (await container.repos.orders.get(odd["id"])).settled_at is None  # still to be looked at


# ------------------------------------------------------------------------------------------- staff guards
async def test_an_order_being_refunded_cannot_be_completed_or_settled(flow, client, container):
    order = await flow.paid_order()
    r = await staff_move(client, order["id"], "refund_pending", refund_amount_kobo=1_000)
    assert r.status_code == 422 and "refunded in full" in r.json()["error"]["message"]
    assert (await staff_move(client, order["id"], "refund_pending")).status_code == 200
    (refund,) = await refunds(container, order["id"])
    assert refund.status == "requested" and refund.amount_kobo == order["breakdown"]["total_kobo"]
    r = await staff_move(client, order["id"], "completed", who="admin")
    assert r.status_code == 409 and "the order is being refunded" in r.json()["error"]["message"]
    stored = await container.orders.get(order["id"])
    assert await container.payments.settle_completed_order(stored) is False


# ------------------------------------------------------------------------------------------- limits
async def test_checkouts_nobody_finished_are_given_up_after_a_day(flow, client, container):
    order = await flow.order()
    r = await client.post(
        f"/v1/orders/{order['id']}/checkout", json={}, headers={**auth("customer"), **idem()}
    )
    ref = r.json()["reference"]
    assert (await container.payments.reconcile_stale(timedelta(seconds=-60)))["abandoned"] == 0
    async with container.db.transaction() as s:
        await s.execute(
            text("UPDATE payment_records SET created_at = :old WHERE reference = :ref"),
            # PostgreSQL wants a real date; SQLite stores dates as this text.
            {
                "old": datetime(2020, 1, 1, tzinfo=UTC)
                if container.db.dialect == "postgresql"
                else "2020-01-01 00:00:00.000000",
                "ref": ref,
            },
        )
    nothing = {"checked": 0, "errors": 0, "unanswered": 0, "abandoned": 0}
    assert await container.payments.reconcile_stale() == nothing | {"checked": 1, "abandoned": 1}
    assert await container.payments.reconcile_stale() == nothing


async def test_a_checkout_paystack_calls_abandoned_is_asked_about_again(flow, client, container):
    """Paystack says "abandoned" while nobody has paid yet; a bank transfer can still arrive a while later."""
    fake = FakePaystack()
    use_paystack(container, fake)
    fake.payment = "abandoned"
    order = await flow.order()
    await client.post(
        f"/v1/orders/{order['id']}/checkout",
        json={"provider": "paystack"},
        headers={**auth("customer"), **idem()},
    )
    await make_older(container, PaymentRecord, "created_at", timedelta(minutes=12))
    assert (await container.payments.reconcile_stale())["checked"] == 1
    fake.payment = "success"  # paid by transfer, and Paystack's message about it was lost
    assert (await container.payments.reconcile_stale())["checked"] == 0  # not at every look
    await make_older(container, PaymentRecord, "updated_at", timedelta(hours=2))
    assert (await container.payments.reconcile_stale())["checked"] == 1
    assert (await flow.get(order["id"]))["status"] == "submitted_to_restaurant"
    # A day later nobody asks any more.
    other = await flow.order()
    fake.payment = "abandoned"
    await client.post(
        f"/v1/orders/{other['id']}/checkout",
        json={"provider": "paystack"},
        headers={**auth("customer"), **idem()},
    )
    await make_older(container, PaymentRecord, "created_at", timedelta(minutes=12))
    await container.payments.reconcile_stale()
    await make_older(container, PaymentRecord, "updated_at", timedelta(hours=2))
    await make_older(container, PaymentRecord, "created_at", timedelta(days=2))
    assert (await container.payments.reconcile_stale())["checked"] == 0


async def test_publishing_prices_from_a_stale_page_is_refused(client):
    cfg = (await client.get("/v1/admin/config/pricing", headers=auth("admin"))).json()
    first = await client.put("/v1/admin/config/pricing", json=cfg, headers=auth("admin"))
    assert first.status_code == 200 and first.json()["version"] == cfg["version"] + 1
    stale = await client.put("/v1/admin/config/pricing", json=cfg, headers=auth("admin"))
    assert stale.status_code == 409 and "Reload" in stale.json()["error"]["message"]


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (
            {"service_fee_min_kobo": 200_000},
            "The lowest service fee (₦2,000) is above the highest one (₦1,500)",
        ),
        ({"delivery": {"min_kobo": 500_000}}, "The lowest delivery fee (₦5,000) is above the highest one"),
        (
            {"parcel": {"max_kobo": 50_000}},
            "The lowest package price (₦1,000) is above the highest one (₦500)",
        ),
        ({"parcel": {"base_by_size_kobo": {"small": 100_000, "medium": 150_000}}}, "for large packages"),
        (
            {"parcel": {"rider_bonus_by_size_kobo": {"small": -1, "medium": 0, "large": 0}}},
            "for small packages",
        ),
    ],
)
async def test_prices_no_order_could_use_are_refused(flow, client, change, says):
    """Published, any of these would have failed every quote with an error until someone put it right."""
    cfg = (await client.get("/v1/admin/config/pricing", headers=auth("admin"))).json()
    changed = {k: {**cfg[k], **v} if isinstance(v, dict) else v for k, v in change.items()}
    r = await client.put("/v1/admin/config/pricing", json={**cfg, **changed}, headers=auth("admin"))
    assert r.status_code == 422 and says in r.json()["error"]["message"], r.text
    assert (await flow.quote())["breakdown"]["total_kobo"] > 0  # the prices from before still count


async def test_times_of_payments_say_they_are_utc(flow, client, container):
    """The local database forgets the time zone; the apps then showed a payment of 1:47 am as 12:47 am."""
    order = await flow.paid_order()
    here = datetime.now(timezone(timedelta(hours=1)))  # Lagos
    async with container.db.session() as s:
        found = select(PaymentRecord).where(
            PaymentRecord.order_id == order["id"],
            PaymentRecord.created_at > here - timedelta(minutes=5),
            PaymentRecord.created_at <= here + timedelta(minutes=5),
        )
        payment = (await s.execute(found)).scalar_one()
    assert payment.created_at.utcoffset() == timedelta(0)
    [listed] = [
        p
        for p in (await client.get("/v1/admin/payments", headers=auth("finance"))).json()
        if p["order_id"] == order["id"]
    ]
    assert abs(datetime.fromisoformat(listed["created_at"]) - here) < timedelta(minutes=5)


async def test_a_signature_that_is_not_plain_text_is_refused_not_an_error(client):
    r = await client.post(
        "/v1/webhooks/local_sandbox", content=b"{}", headers={"x-sandbox-signature": "café".encode("latin-1")}
    )
    assert r.status_code == 401
