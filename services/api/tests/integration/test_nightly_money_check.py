"""The nightly look at the payment provider's own lists, and the alerts about refunds (ADR-0041). Whatever our books and the
provider say differently is put right or told, whichever way round it is, and an alert says what is true when it is read."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from test_money_fixes import (
    FakePaystack,
    make_older,
    paid_by_paystack,
    paystack_event,
    refund_event,
    refunds,
    use_paystack,
)
from test_refund_attempts import PART, Bank, another, half_paid_back, outcome, refuses, retry
from test_refund_journeys import ask, books, check, decide, mine, yesterday

from conftest import auth, idem
from gudmeal_api.domain.hours import LAGOS
from gudmeal_api.domain.models import utcnow
from gudmeal_api.domain.money import format_naira
from gudmeal_api.errors import ValidationFailed
from gudmeal_api.ledger.tables import CheckRun, PaymentEvent, PaymentRecord, RefundRecord
from gudmeal_api.payments.flutterwave import FlutterwaveProvider
from gudmeal_api.services import money_checks


class Lists(Bank):
    """Paystack with its lists of payments, too. `went_back`: those it calls reversed. `left_out`: it knows them, but they are
    on no list of these days. `a_page`: how many it gives at a time, whatever it was asked for."""

    def __init__(self) -> None:
        super().__init__()
        self.went_back: set[str] = set()
        self.left_out: set[str] = set()
        self.a_page = 100

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path != "/transaction":
            return super().__call__(request)
        wanted, page = request.url.params["status"], int(request.url.params["page"])
        rows = [
            {
                "reference": ref,
                "amount": kobo,
                "currency": "NGN",
                "fees": 1_000,
                "status": "reversed" if ref in self.went_back else "success",
                "paid_at": datetime.now(UTC).isoformat(),
            }
            for ref, kobo in self.amounts.items()
            if ref not in self.left_out and (ref in self.went_back) == (wanted == "reversed")
        ]
        pages = -(-len(rows) // self.a_page) or 1
        some = rows[(page - 1) * self.a_page : page * self.a_page]
        meta = {"total": len(rows), "page": page, "pageCount": pages}
        return httpx.Response(200, json={"status": True, "data": some, "meta": meta})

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
    assert wrong["order_code"] == mine["short_code"]
    [last, *_] = (await client.get("/v1/admin/checks", headers=auth("finance"))).json()
    assert last["details"] == run["details"]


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


class NoMoreThanThereIs(Lists):
    """It refuses a refund of more than the payment still has."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/refund" and request.method == "POST":
            asked = json.loads(request.content)
            [ref] = [r for r in self.amounts if str(self.number(r)) == str(asked["transaction"])]
            gone = [
                r["amount"]
                for r in self.made
                if r["transaction_reference"] == ref and r["status"] != "failed"
            ]
            if sum(gone) + int(asked["amount"]) > self.amounts[ref]:
                return httpx.Response(
                    400, json={"status": False, "message": "More than what is left of this payment"}
                )
        return super().__call__(request)


@pytest.mark.parametrize("theirs", ["processed", "pending"])
@pytest.mark.parametrize("arrived", [False, True])
async def test_somebody_gave_a_part_back_on_the_providers_pages(flow, client, container, arrived, theirs):
    """All of it can't go back any more, but the rest can: finance names the part, and we send what is missing."""
    fake = NoMoreThanThereIs()
    order, ref = await paid_by_paystack(flow, client, container, fake)
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    if arrived:
        await flow.deliver(order_id)
    fake.by_hand(ref, PART)
    fake.made[0]["status"] = theirs
    if arrived:
        assert (await ask(client, order_id, refund_amount_kobo=total)).status_code == 200
        await decide(client, (await refunds(container, order_id))[0].id)
    else:
        await client.post(f"/v1/orders/{order_id}/cancel", json={}, headers=auth("customer"))
    [row] = await refunds(container, order_id)
    assert (row.status, row.amount_kobo) == ("failed", total)
    assert (await retry(client, row.id)).json()["status"] == "failed"

    r = await outcome(client, row.id, number="900")
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["amount_kobo"]) == ("processing", total - PART)  # what goes out now
    assert (await outcome(client, row.id, number="900")).status_code == 422  # a second press
    assert len(fake.made) == 2
    now = {x.amount_kobo: x for x in await refunds(container, order_id)}
    assert {kobo: x.status for kobo, x in now.items()} == {
        total: "called_off",
        PART: "succeeded" if theirs == "processed" else "processing",
        total - PART: "processing",
    }
    if whole := now[total].parts:
        part, rest = now[PART].parts, now[total - PART].parts
        assert {p: part.get(p, 0) + rest.get(p, 0) for p in whole} == whole and sum(part.values()) == PART

    for made in fake.made:
        made["status"] = "processed"
        await paystack_event(client, "refund.processed", refund_event(ref, made["amount"], "processed"))
    assert sorted((x["status"], x["amount_kobo"]) for x in await mine(client, order_id)) == [
        ("paid_back", PART),
        ("paid_back", total - PART),
    ]
    assert (await flow.get(order_id))["status"] == "refunded"
    assert (await books(client))["cash:paystack"] == 0
    assert found(await tonight(container)) == [] and await about_refunds(flow) is None
    paid = [n.body for n in container.notifier.sent if n.title == "Refund paid"]
    assert [body.split(" for ")[0] for body in paid] == [format_naira(PART), format_naira(total - PART)]


async def test_what_is_no_part_of_a_refund(flow, client, container):
    """A number of a refund that failed there, of one that is larger than ours, or of one that we have."""
    fake = Lists()
    order, ref, _ = await half_paid_back(flow, client, container, fake)  # its number is 100
    fake.by_hand(ref, PART - 1)
    fake.made[-1]["status"] = "failed"
    fake.by_hand(ref, PART + 1, 901)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(container.payments.provider("paystack"), "refund", refuses)
        row = await another(container, order["id"], "failed")
    for number, says in (("900", "this refund failed"), ("901", "is about"), ("100", "another refund")):
        r = await outcome(client, row.id, number=number)
        assert r.status_code == 422 and says in r.json()["error"]["message"], r.text
    assert sorted(r.status for r in await refunds(container, order["id"])) == ["failed", "processing"]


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


async def test_the_fee_of_a_payment_that_waits_for_finance(flow, client, container):
    """Another amount came than was asked for. Paystack took its fee for it, and this day is compared only tonight."""
    fake = Lists()
    use_paystack(container, fake)
    order = await flow.order()
    r = await client.post(
        f"/v1/orders/{order['id']}/checkout",
        json={"provider": "paystack"},
        headers={**auth("customer"), **idem()},
    )
    ref = r.json()["reference"]
    fake.arrived = fake.amounts[ref] = came = order["breakdown"]["total_kobo"] - 5_000
    await paystack_event(client, "charge.success", {"id": fake.number(ref), "reference": ref})

    async def fees() -> int:
        books = (await client.get("/v1/admin/ledger", headers=auth("finance"))).json()
        return {a["account"]: a["balance_kobo"] for a in books["accounts"]}["expense:provider_fees"]

    assert found(await tonight(container)) == [] and await fees() == 1_000
    [odd] = (await client.get("/v1/admin/payments?status=flagged", headers=auth("finance"))).json()
    r = await client.post(
        f"/v1/admin/payments/{odd['id']}/resolve",
        json={"action": "refund", "note": "They typed it wrong"},
        headers=auth("finance"),
    )
    assert r.status_code == 200, r.text
    [back] = await refunds(container, order["id"])
    assert back.amount_kobo == came
    assert found(await tonight(container)) == [] and await fees() == 1_000  # once


async def test_a_payment_that_went_back_is_still_a_payment(flow, client, container):
    """Paystack calls it "reversed" once it was refunded, and then it is not on the list of the successful ones."""
    fake = Lists()
    _, ref = await paid_by_paystack(flow, client, container, fake)
    fake.went_back.add(ref)
    fake.amounts["made-elsewhere"] = 90_000  # came and went on Paystack's own pages: never on our books
    fake.went_back.add("made-elsewhere")
    assert found(await tonight(container)) == []
    books = (await client.get("/v1/admin/ledger", headers=auth("finance"))).json()
    assert {a["account"]: a["balance_kobo"] for a in books["accounts"]}["expense:provider_fees"] == 1_000


async def test_all_pages_are_read_however_long_they_are(flow, client, container):
    fake = Lists()
    fake.a_page = 1
    paid = []
    for _ in range(3):
        _, ref = await paid_by_paystack(flow, client, container, fake)
        paid.append(ref)
    fake.amounts["unknown-1"] = 90_000
    run = await tonight(container)
    assert run["checked"] == len(paid) + 1 and found(run) == ["unknown_payment"]


async def test_a_payment_that_is_only_missing_on_the_list(flow, client, container):
    fake = Lists()
    _, ref = await paid_by_paystack(flow, client, container, fake)
    fake.left_out.add(ref)
    assert found(await tonight(container)) == []
    fake.payment = "failed"  # asked about this one, they say that nobody paid
    assert found(await tonight(container)) == ["missing_at_provider"]


async def test_the_books_balance_while_somebody_pays(flow, client, container, monkeypatch):
    """Both sides are added up in one question: between two, a payment that comes in would look like a mistake."""
    await flow.paid_order()
    really, asked = AsyncSession.execute, []

    async def execute(self, statement, *args, **kwargs):
        if "ledger_entries" in str(statement) and "sum" in str(statement).lower():
            asked.append(statement)
        return await really(self, statement, *args, **kwargs)

    monkeypatch.setattr(AsyncSession, "execute", execute)
    async with container.db.session() as s:
        books = await container.ledger.trial_balance(s)
    assert len(asked) == 1 and books["debits_kobo"] == books["credits_kobo"] > 0


# ------------------------------------------------------------------------------------------- while the provider is silent
async def test_the_sweep_does_not_wait_for_the_provider(flow, client, container, monkeypatch):
    """Every question may take 15 seconds. Orders that wait for a rider come first, and a round of refunds ends."""
    fake = Lists()
    for _ in range(3):
        await half_paid_back(flow, client, container, fake)
    await make_older(container, RefundRecord, "sent_at", timedelta(hours=2))
    clock, done = [0.0], []
    monkeypatch.setattr("gudmeal_api.services.payments.time.monotonic", lambda: clock[0])

    async def silent(rec, given=None):
        done.append(rec.id)
        clock[0] += 15
        raise httpx.ReadTimeout("no answer")

    async def riders():
        done.append("riders")
        return 0

    monkeypatch.setattr(container.payments, "_ask_about", silent)
    monkeypatch.setattr(container.dispatch, "sweep", riders)
    await flow.sweep()
    assert done[0] == "riders" and len(done) == 3  # two questions, 30 seconds: enough for this time
    await flow.sweep()
    asked = [d for d in done if d != "riders"]
    assert (
        len(asked) == 3 == len(set(asked))
    )  # the third one had its turn, and nobody is asked twice within the hour
    await make_older(container, RefundRecord, "asked_at", timedelta(hours=2))
    await flow.sweep()
    assert len(done) == 4 + 4


# ------------------------------------------------------------------------------------------- nights that were missed
async def test_somebody_is_told_when_nobody_checks(flow, client, container):
    """The job is started from outside. Without it nothing would be compared, and nothing would say so."""
    container.sandbox.started_at -= timedelta(days=9)
    await paid_by_paystack(flow, client, container, Lists())
    await flow.sweep()
    assert "books_differ" not in await flow.alerts("finance")  # the first night has not come yet
    async with container.db.transaction() as s:
        await s.execute(update(PaymentRecord).values(paid_at=utcnow() - timedelta(days=2)))
    await flow.sweep()
    alert = (await flow.alerts("finance"))["books_differ"]
    assert "Nobody compares" in alert["title"] and "No check has run yet" in alert["text"]
    await check(client)
    await flow.sweep()
    assert "books_differ" not in await flow.alerts("finance")
    await make_older(container, CheckRun, "started_at", timedelta(days=2))
    await flow.sweep()
    day = (utcnow() - timedelta(days=2)).astimezone(LAGOS)
    assert (
        f"The last check was on {day.day} {day:%B}" in (await flow.alerts("finance"))["books_differ"]["text"]
    )


async def test_the_provider_tells_us_of_nothing(flow, client, container):
    """Its messages go to an old address. Payments are asked about as well, so nobody notices, until a bank wants money back
    and only the provider says so."""

    for _ in range(3):
        await flow.paid_order()
    await yesterday(container)
    async with container.db.transaction() as s:
        await s.execute(delete(PaymentEvent).where(PaymentEvent.source == "webhook"))
    assert (await check(client))["steps_failed"] == 0
    alert = (await flow.alerts("finance"))["books_differ"]
    assert alert["title"] == "The payment provider's messages do not reach us"
    assert "took 3 payments" in alert["text"] and "webhook address" in alert["text"]
    await flow.paid_order()  # and this time it says so
    await check(client)
    assert "books_differ" not in await flow.alerts("finance")


async def test_a_provider_without_lists(flow, client, container, monkeypatch):
    """The backup's payments can't be compared. Finance hears of the day, once, and of every message that we don't read: it can
    be a customer's bank that wants an answer."""
    await flow.paid_order()
    monkeypatch.setitem(
        container.payments.providers, "flutterwave", FlutterwaveProvider("k", "hash", http=None)
    )
    async with container.db.transaction() as s:
        await s.execute(update(PaymentRecord).values(provider="flutterwave"))
    container.payments.providers["local_sandbox"].charges.clear()  # so it was never paid there
    [day] = [d for d in (await tonight(container))["details"] if d["what"] == "not_compared"]
    assert "Payments through Flutterwave: 1, together ₦17,720" in day["text"]
    alert = (await flow.alerts("finance"))["books_differ"]
    assert "Flutterwave: 1" in alert["text"] and alert["title"] == "Some payments have to be compared by hand"


async def test_a_message_that_nobody_reads(flow, client, container):
    container.payments.providers["flutterwave"] = FlutterwaveProvider("k", "hash", http=None)

    async def tells(event: str, **data) -> None:
        body = {"event": event, "data": {"id": 7, "tx_ref": "YC/7", "status": "new", **data}}
        r = await client.post("/v1/webhooks/flutterwave", json=body, headers={"verif-hash": "hash"})
        assert r.status_code == 200, r.text

    async def how_many() -> int:
        rows = (await client.get("/v1/admin/alerts", headers=auth("finance"))).json()["items"]
        return len([a for a in rows if a["rule"] == "books_differ"])

    await tells("chargeback.initiated")
    alert = (await flow.alerts("finance"))["books_differ"]
    assert alert["title"] == "Flutterwave tells us something that we don't read"
    assert '"chargeback.initiated" about the payment YC/7' in alert["text"]
    for _ in range(2):  # the same message, and another one about it
        await tells("chargeback.initiated")
    await tells("chargeback.lost")
    assert await how_many() == 2
    # Paystack says a lot that is none of our business.
    use_paystack(container, FakePaystack())
    assert (await paystack_event(client, "transfer.success", {"id": 1})).status_code == 200
    assert await how_many() == 2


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
