"""The payment provider's messages about refunds (ADR-0041). They name the payment and the amount, not the refund, and they come
late, early or twice. The money of a dispute looks the same. So the provider is asked, and only what nothing else explains is
believed."""

from __future__ import annotations

import pytest
from test_chargebacks import FUNDS, bank_takes
from test_mixed_cart import pay_all, two_orders
from test_money_fixes import paid_by_paystack, paystack_event, refund_event, refunds, use_paystack
from test_nightly_money_check import Lists, found, tonight
from test_refund_attempts import PART, Bank, ago, another, half_paid_back, retry
from test_refund_journeys import ask, books, decide, dispute

from conftest import auth

STOPPED = {"needs-attention": "needs_attention", "failed": "failed"}


async def says(client, ref: str, kobo: int, what: str, **more) -> None:
    """Paystack sends a message about a refund."""
    r = await paystack_event(client, f"refund.{what}", refund_event(ref, kobo, what) | more)
    assert r.status_code == 200, r.text


async def bank_asks(client, ref: str, kobo: int, number: int = 2867) -> None:
    """The customer's bank wants the money back. Nobody has decided yet."""
    r = await paystack_event(client, "charge.dispute.create", dispute(ref, id=number, refund_amount=kobo))
    assert r.status_code == 200, r.text


async def states(container, order_id: str) -> dict[str, str]:
    return {r.id: r.status for r in await refunds(container, order_id)}


async def unknown_money(flow) -> str | None:
    """What finance reads about money that went back without us."""
    await flow.sweep()
    alert = (await flow.alerts("finance")).get("books_differ")
    return alert["text"] if alert else None


# ------------------------------------------------------------------------------------------- late, early, twice
@pytest.mark.parametrize("then", STOPPED)
async def test_a_late_message_about_a_refund_that_is_done(flow, client, container, then):
    """The sweep had found out that the first refund was made. Then the same amount goes back for something else, and the message
    about the first one gets through."""
    bank = Bank()
    order, ref, first = await half_paid_back(flow, client, container, bank)
    bank.made[0]["status"] = "processed"
    await ago(container, bank, 70)
    await flow.sweep()
    second = await another(container, order["id"])
    assert await states(container, order["id"]) == {first.id: "succeeded", second.id: "processing"}
    await says(client, ref, PART, "processed")
    assert (await states(container, order["id"]))[second.id] == "processing"
    bank.made[1]["status"] = then
    await says(client, ref, PART, then)
    assert (await states(container, order["id"]))[second.id] == STOPPED[then]
    assert await unknown_money(flow) is None


@pytest.mark.parametrize("stops", STOPPED)
async def test_a_message_that_is_faster_than_the_answer(flow, client, container, monkeypatch, stops):
    """Paystack stops at once and says so, while its answer to our request is still on the way."""
    bank = Bank()
    order, ref = await paid_by_paystack(flow, client, container, bank)
    provider, total = container.payments.providers["paystack"], order["breakdown"]["total_kobo"]
    real = provider.refund

    async def slow(**asked):
        answer = await real(**asked)
        bank.made[0]["status"] = stops
        await says(client, ref, total, stops)
        return answer

    monkeypatch.setattr(provider, "refund", slow)
    r = await client.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=auth("customer"))
    assert r.status_code == 200, r.text
    [row] = await refunds(container, order["id"])
    assert (row.status, row.provider_refund_id, row.former_numbers) == (STOPPED[stops], "100", None)


async def test_the_same_words_about_the_second_of_two(flow, client, container):
    """Two bottles of the same price are sold out, and both refunds stop. The messages are the same to the last letter."""
    bank = Bank()
    order, ref, first = await half_paid_back(flow, client, container, bank)
    second = await another(container, order["id"])
    bank.made[0]["status"] = "needs-attention"
    await says(client, ref, PART, "needs-attention")
    assert await states(container, order["id"]) == {first.id: "needs_attention", second.id: "processing"}
    bank.made[1]["status"] = "needs-attention"
    await says(client, ref, PART, "needs-attention")
    assert await states(container, order["id"]) == {
        first.id: "needs_attention",
        second.id: "needs_attention",
    }


async def test_a_message_that_is_sent_again_changes_nothing(flow, client, container):
    """The second attempt is on its way when the message about the first one comes a second time."""
    bank = Bank()
    order, ref, row = await half_paid_back(flow, client, container, bank)
    bank.made[0]["status"] = "failed"
    await says(client, ref, PART, "failed")
    assert (await retry(client, row.id)).json()["status"] == "processing"
    await says(client, ref, PART, "failed")
    assert await states(container, order["id"]) == {row.id: "processing"}


@pytest.mark.parametrize("known", [True, False])
async def test_paystacks_pages_are_not_as_far_as_its_message(flow, client, container, known):
    """It still shows the refund as on its way, or does not find it: nothing else can be meant, so it was made."""
    bank = Bank()
    order, ref, row = await half_paid_back(flow, client, container, bank)
    if not known:
        bank.made.clear()
    await says(client, ref, PART, "processed")
    assert await states(container, order["id"]) == {row.id: "succeeded"}


async def test_a_refund_that_was_refused_is_made_only_when_paystack_says_so(flow, client, container):
    """Somebody gave the money back on Paystack's own pages: our refund did not come to life by that."""
    bank = Bank()
    order, ref, row = await half_paid_back(flow, client, container, bank)
    bank.made[0]["status"] = "failed"
    await says(client, ref, PART, "failed")
    await says(client, ref, PART, "processed")
    assert await states(container, order["id"]) == {row.id: "failed"}
    text = await unknown_money(flow)
    assert text is not None and ref in text and "₦3,000" in text
    bank.made[0]["status"] = "processed"  # or it did
    await says(client, ref, PART, "processed", refund_reference="2")
    assert await states(container, order["id"]) == {row.id: "succeeded"}


# ------------------------------------------------------------------------------------------- the money of a dispute
async def test_the_banks_money_is_not_taken_for_our_refund(flow, client, container):
    """The bank takes as much as our refund is about, and Paystack tells us of the money before it tells us of the decision."""
    bank = Bank()
    order, ref, row = await half_paid_back(flow, client, container, bank)
    order_id = order["id"]
    await bank_asks(client, ref, PART)
    await says(client, ref, PART, "processed")
    assert await states(container, order_id) == {row.id: "processing"}
    assert await unknown_money(flow) is None  # it is known that a bank wants money back
    await bank_takes(client, ref, PART)
    await says(client, ref, PART, "processed", refund_reference="2")
    assert (await states(container, order_id))[row.id] == "processing"
    assert (await books(client))["expense:refunds"] == PART
    bank.made[0]["status"] = "processed"
    await says(client, ref, PART, "processed", refund_reference="3")
    assert (await states(container, order_id))[row.id] == "succeeded"
    assert (await flow.get(order_id))["refund_total_kobo"] == 2 * PART
    assert (await books(client))[FUNDS] == 0


async def test_an_alert_ends_when_it_was_the_banks_money(flow, client, container):
    bank = Bank()
    order, ref = await paid_by_paystack(flow, client, container, bank)
    total = order["breakdown"]["total_kobo"]
    await flow.deliver(order["id"])
    await says(client, ref, total, "processed")
    assert ref in (await unknown_money(flow) or "")
    await bank_takes(client, ref, total)
    assert await unknown_money(flow) is None


async def test_a_dispute_that_we_won_explains_nothing_any_more(flow, client, container):
    """The bank left us the money. When it goes back all the same, finance has to know."""
    bank = Bank()
    order, ref = await paid_by_paystack(flow, client, container, bank)
    total = order["breakdown"]["total_kobo"]
    await flow.deliver(order["id"])
    await bank_asks(client, ref, total)
    won = dispute(ref, status="resolved", resolution="declined", refund_amount=total)
    await paystack_event(client, "charge.dispute.resolve", won)
    await says(client, ref, total, "processed")
    assert ref in (await unknown_money(flow) or "")


# ------------------------------------------------------------------------------------------- the check of the night
@pytest.mark.parametrize("cart", [False, True])
async def test_the_banks_money_is_on_the_list_of_refunds(flow, client, container, cart):
    """It does not say there that it was a bank. A second one of that amount is something else."""
    bank = Lists()
    if cart:
        use_paystack(container, bank)
        meal, pills = await two_orders(flow)
        r = await pay_all(client, [meal["id"], pills["id"]], "paystack")
        assert r.status_code == 200, r.text
        ref, total = r.json()["reference"], r.json()["amount_kobo"]
        await paystack_event(client, "charge.success", {"id": bank.number(ref), "reference": ref})
        assert (await flow.get(pills["id"]))["status"] == "submitted_to_restaurant"
    else:
        order, ref = await paid_by_paystack(flow, client, container, bank)
        total = order["breakdown"]["total_kobo"]
    await bank_takes(client, ref, total)
    bank.by_hand(ref, total)
    assert found(await tonight(container)) == []
    bank.by_hand(ref, total, 901)
    assert found(await tonight(container)) == ["unknown_refund"]


async def test_a_refund_that_stopped_and_was_called_off(flow, client, container):
    """The bank had given the customer the money. Nobody made our refund by hand, and it matters when it goes through after
    all."""
    bank = Lists()
    order, ref = await paid_by_paystack(flow, client, container, bank)
    order_id, total = order["id"], order["breakdown"]["total_kobo"]
    await flow.deliver(order_id)
    assert (await ask(client, order_id)).status_code == 200
    [row] = await refunds(container, order_id)
    await decide(client, row.id)
    bank.made[0]["status"] = "needs-attention"
    await says(client, ref, total, "needs-attention")
    await bank_takes(client, ref, total)
    assert (await states(container, order_id))[row.id] == "called_off"
    assert found(await tonight(container)) == []
    bank.made[0]["status"] = "processed"
    assert found(await tonight(container)) == ["refunded_twice"]
