"""Ordering with friends and for another day: who still has to pay, and until when; that Yummy never takes an order for tomorrow
as one for now; and the help articles. Also without a model."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from conftest import LEKKI_ADDRESS, bearer
from gudmeal_agents.agents import AGENTS, LATER, keyword_route
from gudmeal_agents.guardrails import CARD_WARNING, CODE_REMOVED, CODE_WARNING
from gudmeal_agents.identity import Caller
from gudmeal_agents.offline import render, say
from gudmeal_agents.tools.customer import LAGOS, lagos_time, naira
from gudmeal_agents.tools.operations import HELP_ARTICLES
from gudmeal_agents.tools.services import NoArgs, get_rewards
from test_addresses import saved
from test_agent_flows import dump_saver
from test_audit_fixes import use
from test_gudy import first_step
from test_reliable_orders import JOLLOF, approve, ask, chat, get, placed, preview
from test_sold_out import CHAPMAN

ADA = Caller(uid="cust-1", roles=frozenset({"customer"}))
OWED = {"still_to_pay", "pay_by", "not_paid_yet"}


# --------------------------------------------------------------------------------------------------- helpers
async def does(stack, method: str, path: str, body: Any = None, who: str = "customer") -> Any:
    headers = {**bearer(who), "Idempotency-Key": uuid.uuid4().hex}
    r = await stack["api"].request(method, path, json=body, headers=headers)
    assert r.status_code < 300, r.text
    return r.json()


async def together(stack, split_mode: str = "each") -> str:
    """Ada orders with Bayo, and the order waits for its money."""
    where = {"restaurant_id": "r-jollof-junction", "delivery_address": LEKKI_ADDRESS}
    group = await does(stack, "POST", "/v1/group-orders", {**where, "split_mode": split_mode})
    await does(stack, "POST", "/v1/group-orders/join", {"code": group["code"]}, "customer2")
    path = f"/v1/group-orders/{group['id']}"
    for who, line in (("customer", JOLLOF), ("customer2", CHAPMAN)):
        await does(stack, "PUT", f"{path}/lines", {"lines": [line]}, who)
    await does(stack, "POST", f"{path}/checkout", {})
    return path


async def pays(stack, path: str, who: str) -> None:
    payment = (await does(stack, "POST", f"{path}/pay", {}, who))["payment"]
    done = f"/v1/dev/sandbox-checkout/{payment['reference']}/complete?outcome=success"
    assert (await stack["api"].post(done)).status_code == 303


async def told(stack, who: str = "customer2") -> dict[str, Any]:
    """What Yummy knows of the only group order of this person."""
    body, [said] = await ask(stack, "get_group_orders", {}, who=who)
    [row] = said["data"]["group_orders"]
    [card] = body["cards"]
    assert card["groups"] == [row]
    return row


# ----------------------------------------------------------------------------------------- who pays what
async def test_who_still_has_to_pay(stack):
    path = await together(stack)
    seen = await does(stack, "GET", path, who="customer2")
    row = await told(stack)
    assert (row["status"], row["host"], row["you_are_host"]) == ("waiting for everyone to pay", "Ada", False)
    assert row["your_share"] == naira(seen["my_share"]["amount_kobo"])
    assert row["still_to_pay"] == naira(seen["total_kobo"]) and row["pay_by"] == lagos_time(seen["pay_by"])
    assert row["not_paid_yet"] == ["Ada", "you"]

    await pays(stack, path, "customer")
    row = await told(stack)
    assert row["not_paid_yet"] == ["you"] and row["still_to_pay"] == row["your_share"]
    assert (await told(stack, "customer"))["not_paid_yet"] == ["Bayo"]

    await pays(stack, path, "customer2")
    row = await told(stack)
    assert row["status"] == "Sent to restaurant" and row["your_share"].endswith(" (paid)")
    assert not OWED & set(row)


async def test_nobody_is_told_to_pay_for_an_order_that_is_over(stack):
    path = await together(stack)
    await pays(stack, path, "customer2")
    order_id = (await does(stack, "GET", path))["order"]["id"]
    await stack["container"].orders.expire_unpaid({"order_id": order_id})
    seen = await does(stack, "GET", path)
    # What was not paid is still counted there.
    assert seen["status"] == "cancelled" and seen["remaining_kobo"] > 0
    for who in ("customer", "customer2"):
        _, [said] = await ask(stack, "get_group_orders", {}, who=who)
        assert said["data"]["group_orders"] == []


async def test_the_refund_of_a_share_is_on_the_page_of_the_group(offline_stack):
    """The order is the host's, and a group that was called off is not in the friend's list any more."""
    stack = offline_stack
    path = await together(stack)
    await pays(stack, path, "customer2")
    order_id = (await does(stack, "GET", path))["order"]["id"]
    await stack["container"].orders.expire_unpaid({"order_id": order_id})
    assert await does(stack, "GET", f"/v1/orders/{order_id}/refunds", who="customer2")
    said = (await chat(stack, "where is the refund for my share", who="customer2"))["reply"]
    assert "I don't see a refund on your latest orders. If you paid a share of a group order" in said
    assert said.endswith("Our message under Notices opens it.") and "don't have any orders" not in said
    # Somebody who simply asks for their order hears that there is none.
    said = (await chat(stack, "where is my order", who="customer2"))["reply"]
    assert "You don't have any orders yet." in said


async def test_a_friend_asks_where_their_food_is(offline_stack):
    """The order of a group is on its host's list only."""
    stack = offline_stack
    path = await together(stack)
    said = (await chat(stack, "where is my order?", who="customer2"))["reply"]
    assert "Jollof Junction: waiting for everyone to pay, your share " in said
    for who in ("customer", "customer2"):
        await pays(stack, path, who)
    order = (await does(stack, "GET", path, who="customer2"))["order"]
    when = lagos_time(order["estimated_delivery_at"])
    line = f"• Jollof Junction: Sent to restaurant, about {when}, your share "
    for message in ("where is my order?", "when will my food arrive?", "my food never came"):
        said = await chat(stack, message, who="customer2")
        assert line in said["reply"] and "don't have any orders" not in said["reply"], message
        [card] = [c for c in said["cards"] if c["type"] == "group_orders"]  # it opens the page of the group
        assert card["groups"][0]["group_order_id"] == path.split("/")[-1]
    said = (await chat(stack, "where is my order?"))["reply"]
    assert order["short_code"] in said and "group orders" not in said  # the host has the order itself

    # An older one of their own is not the one they wait for, and is told of all the same.
    own = await placed(stack, who="customer2")
    said = (await chat(stack, "where is my order?", who="customer2"))["reply"]
    assert own["short_code"] in said and "group orders" not in said
    await stack["container"].repos.orders.update(own["id"], {"status": "completed"})
    said = (await chat(stack, "where is my order?", who="customer2"))["reply"]
    assert own["short_code"] in said and said.split("\n")[-1].startswith(line)


async def test_what_a_friend_ordered_never_came(offline_stack):
    """Without an order of their own they can't say so on its page."""
    stack = offline_stack
    path = await together(stack)
    order_id = (await does(stack, "GET", path))["order"]["id"]
    await stack["container"].repos.orders.update(order_id, {"status": "completed"})
    said = (await chat(stack, "my food never came", who="customer2"))["reply"]
    assert "Support tab" in said


async def test_the_host_pays_for_everybody(stack):
    path = await together(stack, "host")
    seen = await does(stack, "GET", path, who="customer2")
    row = await told(stack)
    assert row["status"] == "waiting for Ada to pay" and not OWED & set(row)
    assert row["your_share"] == naira(seen["my_share"]["amount_kobo"])


async def test_the_share_without_a_model(offline_stack):
    none = (await chat(offline_stack, "can we split the bill?", who="customer2"))["reply"]
    assert "not in any group orders" in none and "Everybody can pay their own share." in none
    path = await together(offline_stack)
    seen = await does(offline_stack, "GET", path, who="customer2")
    share, total = naira(seen["my_share"]["amount_kobo"]), naira(seen["total_kobo"])
    until = lagos_time(seen["pay_by"])
    for message in ("How much is my share?", "how do I pay my share"):
        said = (await chat(offline_stack, message, who="customer2"))["reply"]
        assert f"your share {share}, {total} to go by {until} (not paid yet: Ada, you)" in said, message
    said = (await chat(offline_stack, "abeg who never pay for our group order?", who="customer2"))["reply"]
    assert f"{total} remain, make una pay before {until} (wey never pay: Ada, you)" in said


@pytest.mark.parametrize(
    ("message", "tool"),
    [
        ("where is our food?", "get_delivery_tracking"),
        ("abeg where the food", "get_delivery_tracking"),
        ("is our order ready", "get_order_status"),
        ("our food never came", "get_order_status"),
        ("cancel our order", "get_order_status"),
        ("where is our group order?", "get_group_orders"),
    ],
)
async def test_those_who_order_together_say_our(message, tool):
    first = await first_step(message, keyword_route(message, ADA).agent)
    assert [c["name"] for c in first.tool_calls] == [tool]


# ------------------------------------------------------------------------------------------- inviting friends
async def test_an_invitation_is_told_with_its_limit(stack):
    """A month has a limit: "₦1,000 for each friend" would promise more than there is."""
    server = (await stack["api"].get("/v1/rewards", headers=bearer("customer"))).json()["referral"]
    body, [said] = await ask(stack, "get_rewards", {}, agent="growth")
    told = said["data"]
    assert told["invitation"] == server["terms"] and "for up to 10 friends a month" in server["terms"]
    assert told["referral_code"] == server["code"] == body["cards"][0]["referral_code"]
    for lang, words in (("en", "Your referral code is"), ("pcm", "Your referral code na")):
        assert f"{words} {server['code']}. {server['terms']}" in render("get_rewards", told, lang).split("\n")


async def test_an_older_answer_about_invitations_and_one_without_them():
    referral = {"code": "ADA7K2M", "friend_gets_kobo": 100_000, "you_get_kobo": 50_000, "friends_rewarded": 0}
    answer = {
        "points": 0,
        "points_value_kobo": 0,
        "redeem": {
            "step_points": 500,
            "step_value_kobo": 50_000,
            "min_subtotal_kobo": 200_000,
            "redeemable_points": 0,
            "points_to_next": 500,
        },
        "earn": {"points_per_100_naira": 1, "plus_multiplier": 1},
        "vouchers": [],
    }

    async def told(**more: Any) -> Any:
        async def get(path: str) -> dict[str, Any]:
            return answer | {"referral": referral | {"share_text": "Get ₦1,000 off"} | more}

        return await get_rewards(NoArgs(), SimpleNamespace(api=SimpleNamespace(get=get)))

    said = await told()
    both = "Friends get ₦1,000 off their first order; you get ₦500 off when it's delivered."
    assert render("get_rewards", said.data, "en").endswith(f"Your referral code is ADA7K2M. {both}")
    # Nothing is paid for inviting: the code alone.
    assert render("get_rewards", (await told(terms="")).data, "en").endswith("Your referral code is ADA7K2M.")
    # Our team has turned invitations off: no code to share, and the button to the points instead.
    off = await told(enabled=False, terms="Friends get ₦1,000 off their first order.")
    assert "ADA7K2M" not in str(off.data) and off.card["screen"] == "rewards"
    assert render("get_rewards", off.data, "en").endswith("Inviting friends brings no reward right now.")


def test_an_older_answer_about_a_group_order():
    group = {"store": "Mama Put", "status": "order preparing", "your_share": "₦3,000"}
    said = render("get_group_orders", {"group_orders": [group]}, "en")
    assert said.endswith("• Mama Put: order preparing, your share ₦3,000")


@pytest.mark.parametrize(
    ("message", "agent"),
    [
        ("what is my share?", "growth"),
        ("who has not paid in our group order", "growth"),
        ("has everybody paid?", "growth"),
        ("can we split the payment", "growth"),
        # These need an order or a payment, which the group order does not know.
        ("where is the refund for my share", "support"),
        ("I paid my share but the food was cold", "support"),
        ("I was charged twice", "payment"),
    ],
)
def test_who_answers_about_a_share(message, agent):
    assert keyword_route(message, ADA).agent == agent


# --------------------------------------------------------------------------------------------- another day
LATER_ONES = [
    "Can I schedule an order for tomorrow?",
    "I want my food tomorrow at 7pm",
    "plan lunch for 2 on Saturday, I have 15k",
    "how do I order for later",
    "do you deliver on Sunday?",
]


@pytest.mark.parametrize("message", LATER_ONES)
async def test_what_yummy_orders_is_for_now(message):
    first = await first_step(message, keyword_route(message, ADA).agent)
    assert not first.tool_calls and say("later", "en") in first.content


@pytest.mark.parametrize(
    ("message", "tool"),
    [
        ("where is my scheduled order", "get_delivery_tracking"),
        ("cancel my order for tomorrow", "get_order_status"),
        ("my order for tomorrow, can I change the address", "get_order_status"),
        ("send a package to Yaba tomorrow", "open_screen"),  # there they choose the time of the pickup
        ("is Jollof Junction open tomorrow", "search_food_items"),
        ("I have 15k, plan lunch for 2", "plan_meal_within_budget"),
    ],
)
async def test_what_is_not_about_a_new_order_for_later(message, tool):
    first = await first_step(message, keyword_route(message, ADA).agent)
    assert [c["name"] for c in first.tool_calls] == [tool]


@pytest.mark.parametrize(
    "answer", ["order it tomorrow", "yes, tomorrow", "plan 1 for Saturday", "oya, make e be tomorrow"]
)
async def test_tomorrow_is_no_yes_to_an_order_for_now(offline_stack, answer):
    await does(offline_stack, "POST", "/v1/me/addresses", LEKKI_ADDRESS)
    plans = await chat(offline_stack, "I have 15k, plan lunch for 2")
    body = await chat(offline_stack, answer, thread=plans["thread_id"])
    assert body["status"] == "completed" and "'Schedule'" in body["reply"]
    assert not any(c["type"] == "order_draft" for c in body["cards"])
    # What was offered is still there for a real yes.
    body = await chat(offline_stack, "ok, order it now", thread=plans["thread_id"])
    assert body["status"] == "approval_required" and body["approval"]["tool"] == "confirm_order"


def test_the_model_never_promises_another_time():
    for name in ("customer", "growth"):  # everybody who can make a new order
        assert LATER in AGENTS[name].instructions
    assert "'Schedule' at checkout" in LATER and "never say that it is scheduled" in LATER
    drafts = {name for name, agent in AGENTS.items() if {"create_order_draft", "reorder"} & set(agent.tools)}
    assert drafts == {"customer", "growth"}


async def test_a_package_is_booked_for_later(stack):
    await saved(stack)
    at = datetime.now(LAGOS).replace(second=0, microsecond=0) + timedelta(hours=3)
    while not 7 <= at.hour < 21:  # packages are picked up from 7am to 9pm, and tests run at night too
        at += timedelta(hours=1)
    package = {
        "dropoff_address": "4 Herbert Macaulay Way, Yaba",
        "recipient_name": "Ngozi",
        "recipient_phone": "+2348055555555",
        "pickup_time": f"{at:%H:%M}",
    }
    [quote] = await use(stack, ("get_parcel_quote", package))
    when = lagos_time(at.isoformat())
    assert quote["data"]["pickup"] == f"Scheduled for {when}"
    body, seen = await ask(stack, "book_parcel", {"quote_id": quote["data"]["quote_id"]})
    # Nobody comes for it right after the payment.
    message = preview(body)["message"]
    assert message.endswith(f"Pickup: {when}.") and "assigned after payment" not in message
    await approve(stack, body)
    order = await get(stack, seen[0]["data"]["order_id"])
    assert lagos_time(order["scheduled_for"]) == when


# ------------------------------------------------------------------------------------------- help articles
async def test_the_fees_without_a_model(offline_stack):
    settings = (await offline_stack["api"].get("/v1/config/public")).json()
    for message in (
        "How much is the delivery fee?",
        "why is there a service fee",
        "how are your fees calculated",
    ):
        said = (await chat(offline_stack, message))["reply"]
        assert settings["fees_text"] in said, message


@pytest.mark.parametrize(
    "message",
    ["What is the delivery code?", "the rider is asking for a code", "should I give the driver my PIN"],
)
async def test_the_delivery_code_without_a_model(offline_stack, message):
    said = (await chat(offline_stack, message))["reply"]
    assert "Never share it before delivery." in said


async def test_a_code_in_the_chat_is_taken_out_before_anything_is_stored(offline_stack):
    """Whoever has it can say that the order was delivered."""
    stack = offline_stack
    asked = await chat(stack, "my delivery code is 4821, do I give it to the rider now?")
    assert asked["reply"].startswith(CODE_WARNING) and CARD_WARNING not in asked["reply"]
    assert "Never share it before delivery." in asked["reply"]
    assert b"code is 4821" not in dump_saver(stack["saver"])
    r = await stack["client"].get(f"/v1/threads/{asked['thread_id']}/messages", headers=bearer("customer"))
    assert f"code is {CODE_REMOVED}" in r.text and "code is 4821" not in r.text


def test_the_articles_also_speak_to_those_who_ordered_no_food():
    body = {article["id"]: article["body"] for article in HELP_ARTICLES}
    assert "show the shop your pickup code" in body["delivery-code"]
    assert "send the delivery code to the person who receives it" in body["delivery-code"]
    assert "food" not in body["delivery-code"] and "restaurant or shop turns" in body["refunds"]


async def test_how_refunds_work_without_a_model(offline_stack):
    said = (await chat(offline_stack, "how do refunds work?"))["reply"]
    assert "We never ask for them in chat." in said


def test_no_article_was_found():
    assert render("search_help_articles", {"articles": []}, "en") == say("unknown", "en")
