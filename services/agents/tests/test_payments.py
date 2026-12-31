"""How the payment of an order stands: a cart from several shops that was paid at once, friends who split the bill, and somebody
who paid on a page that they had opened earlier. Yummy asks the payment provider, and never about somebody else's payment."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from gudmeal_api.ledger.tables import PaymentRecord
from sqlalchemy import update

from gudmeal_agents.agents import AGENTS
from gudmeal_agents.offline import render
from gudmeal_agents.tools.customer import lagos_time, naira
from test_group_and_later import does, pays, together
from test_reliable_orders import ask, chat, get, placed, why_not

PILLS = {"item_id": "cf-vitamin-c-20", "quantity": 2}


async def status(stack, order_id: str) -> dict[str, Any]:
    _, [said] = await ask(stack, "get_payment_status", {"order_id": order_id}, agent="payment")
    return said["data"]


def paid_unheard(stack, reference: str) -> None:
    """The customer pays on this page, and the provider's message about it gets lost on the way."""
    stack["container"].sandbox.complete(reference, success=True)


async def test_a_cart_from_several_shops_is_paid_at_once(stack):
    """Until the money is there, the payment belongs to none of the orders: only they know which one it is."""
    meal = await placed(stack, pay=False)
    pills = await placed(stack, PILLS, pay=False, restaurant_id="p-carefirst")
    assert (await status(stack, pills["id"]))["status"] == "no_payment"
    cart = await does(stack, "POST", "/v1/checkouts", {"order_ids": [meal["id"], pills["id"]]})
    waits = await status(stack, pills["id"])
    assert waits["status"] == "pending" and waits["reference"] == cart["reference"]
    # The sum is for both shops, and would be wrong for this order.
    assert "amount" not in waits and "all shops of the cart" in waits["paid_together"]

    paid_unheard(stack, cart["reference"])
    for order in (pills, meal):
        paid = await status(stack, order["id"])
        assert paid["status"] == "succeeded" and "paid_together" not in paid
        assert paid["amount"] == naira(order["breakdown"]["total_kobo"])
        assert (await get(stack, order["id"]))["status"] == "submitted_to_restaurant"


async def test_every_order_of_a_cart_is_told_of(offline_stack):
    """It makes one for each shop. The agent that says where an order is can't list the others itself."""
    stack = offline_stack
    meal = await placed(stack)
    pills = await placed(stack, PILLS, restaurant_id="p-carefirst")
    when = lagos_time(meal["estimated_delivery_at"])
    for message in ("where is my order?", "is my order ready?"):
        said = (await chat(stack, message))["reply"]
        assert said.index(pills["short_code"]) < said.index("Also going on:"), message
        assert said.endswith(
            f"• Order {meal['short_code']} from Jollof Junction: Sent to restaurant, about {when}."
        )
    await stack["container"].repos.orders.update(meal["id"], {"status": "completed"})
    assert "Also going on" not in (await chat(stack, "where is my order?"))["reply"]


async def a_new_page(stack, path: str) -> dict[str, Any]:
    """After a while a new page is made. The old one still takes money."""
    an_hour_ago = datetime.now(UTC) - timedelta(hours=1)
    async with stack["container"].db.transaction() as s:
        await s.execute(update(PaymentRecord).values(created_at=an_hour_ago))
    return await does(stack, "POST", path, {})


async def test_a_page_that_was_opened_earlier(stack):
    order = await placed(stack, pay=False)
    page = f"/v1/orders/{order['id']}/checkout"
    first = await does(stack, "POST", page, {})
    second = await a_new_page(stack, page)
    assert first["reference"] != second["reference"]
    assert (await status(stack, order["id"]))["status"] == "pending"

    paid_unheard(stack, first["reference"])
    paid = await status(stack, order["id"])
    assert (paid["status"], paid["reference"]) == ("succeeded", first["reference"])
    assert (await get(stack, order["id"]))["status"] == "submitted_to_restaurant"

    # They paid on the other page as well: that money goes back, and the first payment is still the one that counts.
    await stack["api"].post(f"/v1/dev/sandbox-checkout/{second['reference']}/complete?outcome=success")
    twice = await status(stack, order["id"])
    assert (twice["status"], twice["reference"]) == ("succeeded", first["reference"])
    assert [r["amount"] for r in twice["refunds"]] == [naira(order["breakdown"]["total_kobo"])]


async def test_somebody_who_was_charged_twice_without_a_model(offline_stack):
    stack = offline_stack
    none = (await chat(stack, "I was charged twice"))["reply"]
    assert "Support tab" in none and "didn't quite get" not in none

    order = await placed(stack, pay=False)
    page = f"/v1/orders/{order['id']}/checkout"
    pages = [await does(stack, "POST", page, {}), await a_new_page(stack, page)]

    async def pays_on(number: int) -> None:
        done = f"/v1/dev/sandbox-checkout/{pages[number]['reference']}/complete?outcome=success"
        assert (await stack["api"].post(done)).status_code == 303

    await pays_on(0)
    once = f"I only see one payment for order {order['short_code']} from Jollof Junction."
    said = (await chat(stack, "I was charged twice"))["reply"]
    assert once in said and "Support tab" in said and "You don't need to pay again" in said
    assert "Na only one payment I see" in (await chat(stack, "Abeg una debit me two times"))["reply"]

    # The second payment goes back, in the words of the API.
    await pays_on(1)
    [back] = await does(stack, "GET", f"/v1/orders/{order['id']}/refunds")
    said = (await chat(stack, "I was charged twice"))["reply"]
    assert back["text"] in said and once not in said


async def test_friends_who_split_the_bill(stack):
    """The newest payment can be a friend's: nobody else may ask about it, and it says nothing about the customer's own."""
    path = await together(stack)
    group = await does(stack, "GET", path)
    order_id = group["order"]["id"]
    told = await status(stack, order_id)
    assert told["status"] == "paid_in_shares" and not {"amount", "reference"} & set(told)
    share = naira(group["my_share"]["amount_kobo"])
    assert told["group_order"]["your_share"] == share
    assert told["group_order"]["not_paid_yet"] == ["you", "Bayo"]
    assert told["group_order"]["pay_by"] == lagos_time(group["pay_by"])

    await pays(stack, path, "customer2")
    assert (await status(stack, order_id))["group_order"]["not_paid_yet"] == ["you"]
    await pays(stack, path, "customer")
    told = await status(stack, order_id)
    assert (
        told["group_order"]["your_share"] == f"{share} (paid)" and "still_to_pay" not in told["group_order"]
    )
    # Where the host pays for everybody, it is a payment like any other.
    host = (await does(stack, "GET", await together(stack, "host")))["order"]["id"]
    assert (await status(stack, host))["status"] == "no_payment"
    # Somebody who only joined can't open the order of the host, but asks here too.
    assert "get_group_orders" in AGENTS["payment"].tools


async def test_the_shares_without_a_model(offline_stack):
    stack = offline_stack
    group = await does(stack, "GET", await together(stack))
    said = (await chat(stack, "I paid but my order is not confirmed"))["reply"]
    assert said.startswith(
        "Everybody pays their own share, on the page of the group order.\n• Jollof Junction: "
    )
    assert f"to go by {lagos_time(group['pay_by'])} (not paid yet: you, Bayo)" in said


async def test_our_team_finds_the_payments_on_a_page_of_its_own(stack):
    """The API shows the payments of an order only to whoever placed it, and "Order not found" would be wrong."""
    order = await placed(stack)
    asked = {"order_id": order["id"]}
    body, said = await ask(stack, "get_payment_status", asked, who="support", agent="support")
    assert "on the Payments page of the Command Centre" in why_not(body, said)


def test_a_cart_that_was_paid_at_once_without_a_model():
    """Neither the amount of the whole cart nor a sentence without an amount."""
    cart = {"status": "succeeded", "paid_together": "One payment for all shops of the cart"}
    assert render("get_payment_status", cart, "en").startswith("Your payment is confirmed.")
    refund = {"refunds": [{"amount": "₦900", "text": "Sent on 25 December."}]}
    assert render("get_payment_status", cart | refund, "en") == "Refund of ₦900: Sent on 25 December."
