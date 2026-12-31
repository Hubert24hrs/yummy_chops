"""The time to pay for an order is over: one that was paid goes on, whatever happened to the message about it. Online the event of
a payment is handled in a later request (`pubsub`), so the timer can come first."""

from __future__ import annotations

import json
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select
from test_chargebacks import bank_takes
from test_group_orders import card, pay, place, three_friends
from test_mixed_cart import pay_all, two_orders
from test_money_fixes import FakePaystack, make_older, paystack_event, refunds, use_paystack

from conftest import auth, idem
from gudmeal_api.ledger.tables import PaymentRecord
from gudmeal_api.payments.flutterwave import FlutterwaveProvider
from gudmeal_api.services.orders import TASK_UNPAID_EXPIRY

GOES_ON = "submitted_to_restaurant"


@pytest.fixture
def paystack(container) -> FakePaystack:
    fake = FakePaystack()
    use_paystack(container, fake)
    return fake


async def page(client, order_id: str, provider: str = "paystack") -> str:
    r = await client.post(
        f"/v1/orders/{order_id}/checkout", json={"provider": provider}, headers={**auth("customer"), **idem()}
    )
    assert r.status_code == 200, r.text
    return r.json()["reference"]


async def time_is_up(container, pubsub, order_id: str) -> tuple[str, list[tuple[str | None, str]]]:
    """How the order stands then, and what went back."""
    await container.tasks.run_all(TASK_UNPAID_EXPIRY)
    await pubsub.deliver()
    order = await container.repos.orders.get(order_id)
    return order.status.value, [(r.reason_code, r.status) for r in await refunds(container, order_id)]


async def test_the_message_got_lost(flow, client, container, pubsub, paystack):
    order = await flow.order()
    await page(client, order["id"])
    assert await time_is_up(container, pubsub, order["id"]) == (GOES_ON, [])


async def test_a_transfer_after_the_page_was_given_up(flow, client, container, pubsub, paystack):
    order = await flow.order()
    await page(client, order["id"])
    paystack.payment = "abandoned"  # what Paystack says as long as nobody has paid
    await make_older(container, PaymentRecord, "created_at", timedelta(minutes=12))
    assert (await container.payments.reconcile_stale())["checked"] == 1
    paystack.payment = "success"
    assert await time_is_up(container, pubsub, order["id"]) == (GOES_ON, [])


async def test_the_message_came_and_its_event_is_on_the_way(flow, client, container, pubsub, paystack):
    order = await flow.order()
    ref = await page(client, order["id"])
    r = await paystack_event(client, "charge.success", {"id": paystack.number(ref), "reference": ref})
    assert r.status_code == 200 and (await flow.get(order["id"]))["status"] == "pending_payment"
    assert await time_is_up(container, pubsub, order["id"]) == (GOES_ON, [])


async def test_paid_on_the_page_that_was_opened_first(flow, client, container, pubsub, paystack):
    order = await flow.order()
    paid = await page(client, order["id"])
    await page(client, order["id"], "local_sandbox")
    assert await time_is_up(container, pubsub, order["id"]) == (GOES_ON, [])
    assert (await flow.get(order["id"]))["payment"]["reference"] == paid


async def test_paid_on_both_pages(flow, client, container, pubsub, paystack):
    """The order goes on, and the second payment goes back."""
    order = await flow.order()
    await page(client, order["id"])
    other = await page(client, order["id"], "local_sandbox")
    await client.post(f"/v1/dev/sandbox-checkout/{other}/complete?outcome=success")
    status, back = await time_is_up(container, pubsub, order["id"])
    assert (status, [reason for reason, _ in back]) == (GOES_ON, ["duplicate_payment"])


@pytest.mark.parametrize("last", [False, True], ids=["the first page first", "the last page first"])
@pytest.mark.parametrize("cart", [False, True], ids=["an order", "a cart"])
async def test_the_sweep_is_faster_than_the_news_of_two_payments(
    flow, client, container, pubsub, paystack, cart, last
):
    """Two pages were open and both were paid, and the news of it is late. One payment goes back, never both."""
    ids = [order["id"] for order in (await two_orders(flow) if cart else [await flow.order()])]
    pages = []
    for _ in range(2):
        whole = (await pay_all(client, ids, "paystack")).json() if cart else None
        pages.append(whole["reference"] if whole else await page(client, ids[0]))
        await make_older(
            container, PaymentRecord, "created_at", timedelta(hours=1)
        )  # or the page is the same one
    assert len(set(pages)) == 2
    for ref in pages:
        r = await paystack_event(client, "charge.success", {"id": paystack.number(ref), "reference": ref})
        assert r.status_code == 200, r.text
    if last:
        pubsub.waiting.reverse()
    for _ in range(3):
        await container.orders.repair_lost_events(timedelta(seconds=-60))
        await pubsub.deliver()
    for order_id in ids:
        order, back = await container.repos.orders.get(order_id), await refunds(container, order_id)
        async with container.db.session() as s:
            of_it = PaymentRecord.order_id == order_id, PaymentRecord.status == "succeeded"
            paid = {p.id: p.reference for p in await s.scalars(select(PaymentRecord).where(*of_it))}
        [second] = [r.payment_id for r in back]
        [kept] = [ref for payment_id, ref in paid.items() if payment_id != second]
        assert (order.status, order.payment.reference) == (GOES_ON, kept)


async def test_the_bank_was_faster_than_the_news(flow, client, container, pubsub, paystack):
    """A payment that went back pays for nothing any more. The customer can pay again."""
    order = await flow.order()
    for taken in (True, False):
        ref = await page(client, order["id"])
        await paystack_event(client, "charge.success", {"id": paystack.number(ref), "reference": ref})
        if taken:
            await bank_takes(client, ref, order["breakdown"]["total_kobo"])
        await pubsub.deliver()
        now = await flow.get(order["id"])
        assert now["status"] == ("pending_payment" if taken else GOES_ON)
    assert now["payment"]["reference"] == ref


async def test_a_cart_of_two_shops(flow, client, container, pubsub, paystack):
    """The time of the first order finds the payment of both."""
    ids = [order["id"] for order in await two_orders(flow)]
    r = await pay_all(client, ids, "paystack")
    assert r.status_code == 200, r.text
    for order_id in ids:
        assert await time_is_up(container, pubsub, order_id) == (GOES_ON, [])


@pytest.mark.parametrize("status", [400, 404])
async def test_nobody_used_flutterwaves_page(flow, client, container, pubsub, status):
    """It answers with an error for a page that nobody has used. That is an answer: the order does not wait for a day."""

    def says(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/payments"):
            return httpx.Response(200, json={"status": "success", "data": {"link": "https://flw.test/pay"}})
        nothing = {"status": "error", "message": "No transaction was found for this id", "data": None}
        return httpx.Response(status, json=nothing)

    http = httpx.AsyncClient(transport=httpx.MockTransport(says))
    container.payments.providers["flutterwave"] = FlutterwaveProvider("FLWSECK_TEST-unit", "hash", http=http)
    order = await flow.order()
    await page(client, order["id"], "flutterwave")
    assert await time_is_up(container, pubsub, order["id"]) == ("cancelled", [])


async def test_flutterwaves_page_brings_the_money_twice(flow, client, container):
    """Our books have the first payment. The other one is the customer's, and our team hears of it."""
    asked: list[str] = []

    def says(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/payments"):
            asked.append(json.loads(request.content)["amount"])
            return httpx.Response(200, json={"status": "success", "data": {"link": "https://flw.test/pay"}})
        data = {"id": 1, "tx_ref": ref, "status": "successful", "amount": asked[0], "currency": "NGN"}
        return httpx.Response(200, json={"status": "success", "data": data})

    async def tells(number: int) -> None:
        data = {"id": number, "tx_ref": ref, "status": "successful"}
        r = await client.post(
            "/v1/webhooks/flutterwave",
            json={"event": "charge.completed", "data": data},
            headers={"verif-hash": "hash"},
        )
        assert r.status_code == 200, r.text

    http = httpx.AsyncClient(transport=httpx.MockTransport(says))
    container.payments.providers["flutterwave"] = FlutterwaveProvider("FLWSECK_TEST-unit", "hash", http=http)
    order = await flow.order()
    ref = await page(client, order["id"], "flutterwave")
    await tells(1)
    assert (await flow.get(order["id"]))["status"] == GOES_ON
    await tells(1)
    assert "books_differ" not in await flow.alerts("finance")
    await tells(2)
    alert = (await flow.alerts("finance"))["books_differ"]
    assert alert["title"] == "A customer paid twice" and "with the number 2" in alert["text"]


async def test_the_last_friend_pays_in_the_last_moment(client, container, pubsub):
    g = await three_friends(client)
    order_id = (await place(client, g["id"]))["order"]["id"]
    for who in ("customer2", "customer3"):
        await card(client, await pay(client, g["id"], who))
    await pubsub.deliver()
    await card(client, await pay(client, g["id"], "customer"))
    assert await time_is_up(container, pubsub, order_id) == (GOES_ON, [])


async def test_a_friend_who_did_not_pay(client, container, pubsub):
    """Then the others get their money back."""
    g = await three_friends(client)
    order_id = (await place(client, g["id"]))["order"]["id"]
    await card(client, await pay(client, g["id"], "customer2"))
    await pay(client, g["id"], "customer3")  # opens the page, and leaves it
    assert await time_is_up(container, pubsub, order_id) == ("cancelled", [("late_payment", "succeeded")])


@pytest.mark.parametrize(
    ("answer", "status"),
    [
        (httpx.Response(200, json={"status": True, "data": {"status": "abandoned"}}), "cancelled"),
        (
            httpx.Response(400, json={"status": False, "message": "Transaction reference not found."}),
            "cancelled",
        ),
        (httpx.Response(503, json={"status": False, "message": "try later"}), "pending_payment"),
    ],
    ids=["nobody paid", "nobody used the page", "no answer"],
)
async def test_what_the_provider_says(flow, client, container, pubsub, paystack, monkeypatch, answer, status):
    """Without an answer we ask again, and nobody loses an order they paid for."""
    order = await flow.order()
    await page(client, order["id"])
    says = FakePaystack.__call__
    monkeypatch.setattr(
        FakePaystack, "__call__", lambda self, r: answer if "/verify/" in r.url.path else says(self, r)
    )
    if status == "cancelled":
        assert await time_is_up(container, pubsub, order["id"]) == (status, [])
        return
    await flow.later(order["id"], hours=2)
    await flow.sweep()
    assert (await flow.get(order["id"]))["status"] == status
    await flow.later(order["id"], hours=23)  # for one day
    await flow.sweep()
    assert (await flow.get(order["id"]))["status"] == "cancelled"


async def test_no_answer_about_one_page_and_paid_on_the_other(flow, client, container, pubsub, paystack):
    order = await flow.order()
    await page(client, order["id"])
    other = await page(client, order["id"], "local_sandbox")
    await client.post(f"/v1/dev/sandbox-checkout/{other}/complete?outcome=success")
    container.payments.providers.pop("paystack")  # we no longer use them
    assert await time_is_up(container, pubsub, order["id"]) == (GOES_ON, [])
