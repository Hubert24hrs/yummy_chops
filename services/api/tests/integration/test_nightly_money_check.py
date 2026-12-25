"""The nightly look at the payment provider's own lists, and the alerts about refunds (ADR-0041). Whatever our books and the
provider say differently is put right or told, whichever way round it is, and an alert says what is true when it is read."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, update
from test_money_fixes import make_older, paid_by_paystack, paystack_event, refund_event, refunds
from test_refund_attempts import PART, Bank, half_paid_back, retry
from test_refund_journeys import ask, check, decide, yesterday

from conftest import auth
from gudmeal_api.domain.hours import LAGOS
from gudmeal_api.domain.models import utcnow
from gudmeal_api.errors import ValidationFailed
from gudmeal_api.ledger.tables import CheckRun, RefundRecord
from gudmeal_api.services import money_checks


class Lists(Bank):
    """Paystack with its list of payments, too."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path != "/transaction":
            return super().__call__(request)
        rows = [
            {"reference": ref, "amount": kobo, "currency": "NGN", "paid_at": datetime.now(UTC).isoformat()}
            for ref, kobo in self.amounts.items()
        ]
        return httpx.Response(200, json={"status": True, "data": rows})

    def by_hand(self, reference: str, kobo: int, number: int = 900) -> None:
        """Somebody made a refund on Paystack's own pages."""
        self.made.append(
            {
                "id": number,
                "amount": kobo,
                "transaction_reference": reference,
                "status": "processed",
                "createdAt": datetime.now(UTC).isoformat(),
            }
        )


async def tonight(container) -> dict:
    """Today, as the job of the night compares it."""
    container.sandbox.started_at -= timedelta(days=3)
    return await container.money_checks.run(utcnow().astimezone(LAGOS).date())


def found(run: dict) -> list[str]:
    return [d["what"] for d in run["details"]]


async def about_refunds(flow) -> str | None:
    """What finance reads about refunds after the next sweep."""
    await flow.sweep()
    alert = (await flow.alerts("finance")).get("refund_waiting")
    return alert["text"] if alert else None


# ------------------------------------------------------------------------------------------- what the provider has
@pytest.mark.parametrize(("theirs", "ours"), [("processed", "succeeded"), ("pending", "processing")])
async def test_a_refund_that_our_books_call_failed(flow, client, container, theirs, ours):
    fake = Lists()
    order, ref, _ = await half_paid_back(flow, client, container, fake)
    await paystack_event(client, "refund.failed", refund_event(ref, PART, "failed"))
    assert [r.status for r in await refunds(container, order["id"])] == ["failed"]
    fake.made[0]["status"] = theirs  # it went on after all, and nobody told us
    run = await tonight(container)
    assert (run["changed"], run["errors"], run["details"]) == (1, 0, [])
    assert [r.status for r in await refunds(container, order["id"])] == [ours]


async def test_a_refund_on_our_books_has_the_number_of_another_payment(flow, client, container):
    mine, other = await flow.paid_order(), await flow.paid_order()
    await client.post(f"/v1/orders/{mine['id']}/cancel", json={}, headers=auth("customer"))
    theirs = await container.sandbox.refund(
        reference=other["payment_reference"], provider_transaction_id=None, amount_kobo=PART
    )
    assert (await tonight(container))["details"][0]["what"] == "unknown_refund"  # nobody told us about it
    async with container.db.transaction() as s:
        await s.execute(update(RefundRecord).values(provider_refund_id=theirs.provider_refund_id))
    run = await tonight(container)
    assert set(found(run)) == {"refund_of_another_payment", "unknown_refund"}
    [wrong] = [d for d in run["details"] if d["what"] == "refund_of_another_payment"]
    assert wrong["order_id"] == mine["id"] and other["payment_reference"] in wrong["text"]


async def test_a_refund_that_the_provider_does_not_have(flow, client, container):
    fake = Lists()
    order, ref, _ = await half_paid_back(flow, client, container, fake)
    fake.made[0]["status"] = "processed"
    await paystack_event(client, "refund.processed", refund_event(ref, PART, "processed"))
    assert found(await tonight(container)) == []
    made = fake.made.pop()
    run = await tonight(container)
    assert found(run) == ["refund_missing_at_provider"] and run["details"][0]["order_id"] == order["id"]
    assert ref in (await flow.alerts("finance"))["books_differ"]["text"]
    # They do have it, on the list of another day: nothing is wrong, and the alert about this day has no reason any more.
    fake.made.append(made | {"createdAt": (utcnow() - timedelta(days=2)).isoformat()})
    assert found(await tonight(container)) == []
    assert "books_differ" not in await flow.alerts("finance")


async def test_a_first_attempt_that_was_made_after_all(flow, client, container):
    fake = Lists()
    order, ref, row = await half_paid_back(flow, client, container, fake)
    fake.made[0]["status"] = "failed"
    await paystack_event(client, "refund.failed", refund_event(ref, PART, "failed"))
    assert (await retry(client, row.id)).json()["status"] == "processing"
    assert found(await tonight(container)) == []  # the first one failed, and that is why there is a second
    fake.made[1]["status"] = "processed"
    await paystack_event(client, "refund.processed", refund_event(ref, PART, "processed"))
    fake.made[0]["status"] = "processed"
    run = await tonight(container)
    assert found(run) == ["refunded_twice"] and run["details"][0]["order_id"] == order["id"]


@pytest.mark.parametrize("refused", [False, True])
async def test_somebody_made_it_on_the_providers_pages(flow, client, container, refused):
    fake = Lists()
    order, ref = await paid_by_paystack(flow, client, container, fake)
    await flow.deliver(order["id"])
    await ask(client, order["id"], refund_amount_kobo=PART)
    [row] = await refunds(container, order["id"])
    if refused:
        await decide(client, row.id, False, note="It was all there")
    fake.by_hand(ref, PART)
    run = await tonight(container)
    assert found(run) == ["refund_by_hand"]
    assert ("was not agreed to" if refused else "still waits for a decision") in run["details"][0]["text"]


async def test_one_of_our_refunds_is_not_two_of_theirs(flow, client, container):
    fake = Lists()
    fake.silent = True  # ours has no number, only the payment and the amount
    order, ref, _ = await half_paid_back(flow, client, container, fake)
    assert found(await tonight(container)) == []
    fake.by_hand(ref, PART)
    assert found(await tonight(container)) == ["unknown_refund"]
    [row] = await refunds(container, order["id"])
    assert row.status == "processing"  # the one that is not ours says nothing about it


async def test_the_provider_paid_another_amount_back(flow, client, container):
    fake = Lists()
    await half_paid_back(flow, client, container, fake)
    fake.made[0] |= {"amount": PART + 5_000, "status": "processed"}
    run = await tonight(container)
    assert found(run) == ["refund_differs"]
    assert "₦3,050" in run["details"][0]["text"] and "₦3,000" in run["details"][0]["text"]


async def test_one_odd_refund_does_not_stop_the_day(flow, client, container, monkeypatch):
    fake = Lists()
    _, ref, _ = await half_paid_back(flow, client, container, fake)
    fake.made[0]["status"] = "processed"
    fake.by_hand(ref, 12_300)

    async def odd(_):
        raise ValidationFailed("Refund 100 at the payment provider is about ₦1, not ₦3,000")

    monkeypatch.setattr(container.payments, "look_at_refund", odd)
    run = await tonight(container)
    assert run["errors"] == 0 and found(run) == ["refund_differs", "unknown_refund"]
    assert "is about ₦1" in run["details"][0]["text"]


# ------------------------------------------------------------------------------------------- nights that were missed
async def test_a_night_whose_check_never_ran_is_made_up_for(flow, client, container, monkeypatch):
    await flow.paid_order()
    await yesterday(container)
    seen: list = []
    run = container.money_checks.run

    async def broken(_):
        raise RuntimeError("the database went away")

    async def spy(day):
        seen.append(day)
        return await run(day)

    monkeypatch.setattr(container.money_checks, "run", broken)
    night = await check(client)
    assert night["steps_failed"] == 1 and "days" not in night
    assert "search_words" in night  # the other work of the night is done
    async with container.db.session() as s:
        assert not (await s.scalars(select(CheckRun))).all()

    monkeypatch.setattr(container.money_checks, "run", spy)
    monkeypatch.setattr(money_checks, "utcnow", lambda: utcnow() + timedelta(days=1))
    today = utcnow().astimezone(LAGOS).date()
    night = await check(client)
    assert (night["days"], night["steps_failed"]) == (2, 0)
    assert seen == [today - timedelta(days=1), today]  # and no day on which nothing was paid
    assert (await check(client))["days"] == 1


# ------------------------------------------------------------------------------------------- alerts about refunds
async def test_a_refund_with_the_provider_is_not_late_for_days(flow, client, container):
    fake = Lists()
    order, _ = await paid_by_paystack(flow, client, container, fake)
    await flow.deliver(order["id"])
    await ask(client, order["id"], refund_amount_kobo=PART)
    await make_older(container, RefundRecord, "created_at", timedelta(hours=2))  # finance took its time
    [row] = await refunds(container, order["id"])
    assert (await decide(client, row.id)).json()["status"] == "processing"
    assert await about_refunds(flow) is None
    await make_older(container, RefundRecord, "sent_at", timedelta(days=4))
    assert await about_refunds(flow) is None
    await make_older(container, RefundRecord, "sent_at", timedelta(days=6))
    assert "more than 5 days" in await about_refunds(flow)


async def test_nobody_knows_whether_a_refund_was_made(flow, client, container):
    fake = Lists()
    fake.silent = True
    await half_paid_back(flow, client, container, fake)
    fake.made.clear()
    assert await about_refunds(flow) is None
    await make_older(container, RefundRecord, "sent_at", timedelta(minutes=70))
    assert "has not said whether it was made" in await about_refunds(flow)


async def test_a_refund_that_was_agreed_to_and_does_not_go_out(flow, client, container, monkeypatch):
    order = await flow.paid_order()
    await flow.deliver(order["id"])
    await ask(client, order["id"], refund_amount_kobo=PART)

    async def broken(_):
        raise RuntimeError("no way to send it")

    monkeypatch.setattr(container.payments, "process_refund", broken)
    async with container.db.transaction() as s:
        await s.execute(
            update(RefundRecord).values(status="approved", decided_at=utcnow() - timedelta(minutes=30))
        )
    assert await about_refunds(flow) is None
    await make_older(container, RefundRecord, "decided_at", timedelta(minutes=70))
    assert "has not been sent" in await about_refunds(flow)


async def test_an_alert_says_what_the_refund_needs_now(flow, client, container):
    fake = Lists()
    _, ref, row = await half_paid_back(flow, client, container, fake)
    await paystack_event(client, "refund.needs-attention", refund_event(ref, PART, "needs-attention"))
    assert "bank details" in await about_refunds(flow)
    fake.made[0]["status"] = "failed"
    await paystack_event(client, "refund.failed", refund_event(ref, PART, "failed"))
    assert "Try it again" in await about_refunds(flow)
    # It is on its way again, and fails again: that is news.
    assert (await retry(client, row.id)).json()["status"] == "processing"
    assert await about_refunds(flow) is None
    fake.made[1]["status"] = "failed"
    again = refund_event(ref, PART, "failed") | {"refund_reference": "TRF-2"}
    await paystack_event(client, "refund.failed", again)
    assert "Try it again" in await about_refunds(flow)


async def test_an_alert_that_somebody_closed_comes_back_with_a_new_reason_only(flow, client, container):
    fake = Lists()
    _, ref, _ = await half_paid_back(flow, client, container, fake)
    await paystack_event(client, "refund.needs-attention", refund_event(ref, PART, "needs-attention"))
    await about_refunds(flow)
    fake.made[0]["status"] = "failed"
    await paystack_event(client, "refund.failed", refund_event(ref, PART, "failed"))
    assert "Try it again" in await about_refunds(flow)
    alert = (await flow.alerts("finance"))["refund_waiting"]
    await container.repos.tickets.update(alert["id"], {"status": "resolved", "resolution": "They were told"})
    assert await about_refunds(flow) is None  # the reason they closed it with is still the same one
