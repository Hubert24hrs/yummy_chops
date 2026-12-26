"""Requests to our team (ADR-0042): Yummy sends one in the customer's own words, gives its number (HELP-...) and says when we
answer, and tells what became of it. For our own people: what still waits, also what is overdue or was passed on."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any, get_args

import pytest
from gudmeal_api.domain.models import REQUESTS

from conftest import bearer
from gudmeal_agents.agents import AGENTS, keyword_route
from gudmeal_agents.identity import Caller
from gudmeal_agents.offline import plain, problem, render
from gudmeal_agents.tools.customer import order_line
from gudmeal_agents.tools.operations import (
    CATEGORY_HELP,
    NEVER_CAME,
    Category,
    TicketArgs,
    without_contacts,
)
from test_gudy import first_step
from test_reliable_orders import JOLLOF, approve, ask, chat, get, placed, preview, why_not
from test_sold_out import CHAPMAN

ADA = Caller(uid="cust-1", roles=frozenset({"customer"}))
NUMBER = re.compile(r"HELP-[2-9A-Z]{6}")


async def delivered(stack, *lines: dict, **more: Any) -> dict[str, Any]:
    order = await placed(stack, *(lines or (JOLLOF, CHAPMAN)), **more)
    done = {"status": "completed", "completed_at": datetime.now(UTC)}
    await stack["container"].repos.orders.update(order["id"], done)
    return await get(stack, order["id"], more.get("who", "customer"))


async def ours(stack, **params: Any) -> list[dict[str, Any]]:
    """The requests as our team sees them."""
    r = await stack["api"].get("/v1/admin/support/tickets", params=params, headers=bearer("support"))
    assert r.status_code == 200, r.text
    return r.json()


async def by_our_team(stack, ticket_id: str, **what: Any) -> dict[str, Any]:
    url = f"/v1/admin/support/tickets/{ticket_id}"
    r = await stack["api"].patch(url, json=what, headers=bearer("support"))
    assert r.status_code == 200, r.text
    return r.json()


async def sent(stack, category: str, text: str, who: str = "customer", **more: Any) -> dict[str, Any]:
    body = {"category": category, "description": text, **more}
    r = await stack["api"].post("/v1/support/tickets", json=body, headers=bearer(who))
    assert r.status_code == 201, r.text
    return r.json()


# --------------------------------------------------------------------------------------------- with a model
async def test_a_request_has_a_number_and_says_when_we_answer(stack):
    order = await delivered(stack)
    args = {
        "category": "missing_item",
        "description": "The drinks were not in the bag",
        "order_id": order["id"],
        "things": [{"name": "chapman", "quantity": 1}],
    }
    body, [said] = await ask(stack, "create_support_ticket", args, agent="support")
    [ticket] = await ours(stack, status="active")
    assert said["data"] == {
        "reference": ticket["reference"],
        "about": "Something is missing",
        "things": ["1 × Chapman"],
        "order_code": order["short_code"],
        "sent": said["data"]["sent"],
        "status_label": "Waiting for our team",
        "when_we_answer": "We aim to answer within 24 hours.",
    }
    assert NUMBER.fullmatch(ticket["reference"])
    assert body["cards"] == [
        {"type": "support_ticket", "ticket_id": ticket["id"], "reference": ticket["reference"]}
    ]
    assert ticket["lines"] == [{"line": 1, "name": "Chapman", "quantity": 1}]
    assert ticket["description"] == "The drinks were not in the bag" and ticket["channel"] == "ai_agent"


def test_the_kinds_of_requests_are_those_of_the_server():
    # "ai_answer" is the thumb down under an answer of Yummy.
    assert set(get_args(Category)) == set(REQUESTS) - {"ai_answer"}
    assert all(category in CATEGORY_HELP for category in get_args(Category))


async def test_what_is_not_in_the_order_is_asked_about_and_never_guessed(stack):
    beef = {**JOLLOF, "selections": [{"group_id": "r-jollof-junction-protein", "choice_ids": ["beef"]}]}
    order = await delivered(stack, JOLLOF, beef, CHAPMAN)
    in_it = "2 × Party Jollof Rice (Choose your protein: Fried chicken)"

    async def about(name: str) -> dict[str, Any]:
        args = {
            "category": "damaged",
            "description": "All of it was spilled",
            "order_id": order["id"],
            "things": [{"name": name}],
        }
        return (await ask(stack, "create_support_ticket", args, agent="support"))[1][0]

    unknown = (await about("Fanta"))["error"]["message"]
    assert unknown.startswith(f"“Fanta” is not in order {order['short_code']}: ") and in_it in unknown
    assert "“Jollof rice” is more than one thing in" in (await about("Jollof rice"))["error"]["message"]
    assert await ours(stack, status="active") == []
    [beef_rice] = [x for x in order["lines"] if "beef" in str(x["selection_labels"]).lower()]
    said = await about(order_line(beef_rice).split(" × ", 1)[1])
    assert said["data"]["things"] == ["1 × Party Jollof Rice"]
    [ticket] = await ours(stack, status="active")
    assert [x["line"] for x in ticket["lines"]] == [order["lines"].index(beef_rice)]


async def test_an_order_that_never_came_is_reported_on_its_page(stack):
    """There it is put under review at once, which an ordinary request does not do."""
    order = await delivered(stack)
    _, [status] = await ask(stack, "get_order_status", {})
    assert status["data"]["can_report_not_received"] is True
    args = {"category": "not_received", "description": "Nobody came", "order_id": order["id"]}
    body, said = await ask(stack, "create_support_ticket", args, agent="support")
    assert why_not(body, said) == NEVER_CAME and said[-1]["error"]["code"] == "on_the_order_page"
    # The same when they want their money back: it is said before they are asked to approve anything.
    back = {"category": "not_received", "reason": "Nobody came", "order_id": order["id"]}
    body, said = await ask(stack, "request_refund_review", back, agent="support")
    assert why_not(body, said) == NEVER_CAME
    assert await ours(stack, status="active") == []
    # Later on the button is gone. Then our team is asked.
    long_ago = datetime.now(UTC) - timedelta(days=30)
    await stack["container"].repos.orders.update(order["id"], {"completed_at": long_ago})
    assert (await get(stack, order["id"]))["actions"]["not_received"] is False
    body, _ = await ask(stack, "request_refund_review", back, agent="support")
    assert preview(body)["title"] == f"Send a refund request for order {order['short_code']}?"
    await approve(stack, body)
    [ticket] = await ours(stack, status="active")
    assert (ticket["category"], ticket["description"]) == ("not_received", "Refund request: Nobody came")
    # While it is still on its way there is no such button.
    newer = await placed(stack)
    _, [status] = await ask(stack, "get_order_status", {"order_id": newer["id"]})
    assert "can_report_not_received" not in status["data"]


async def test_what_became_of_a_request(stack):
    _, [none] = await ask(stack, "get_my_requests", {})
    assert none["data"] == {"count": 0, "requests": []}

    order = await delivered(stack)
    first = await sent(stack, "damaged", "The soup was all over the bag", order_id=order["id"])
    second = await sent(stack, "other", "Do you deliver to Epe?")
    await by_our_team(stack, second["id"], status="resolved", resolution="Not yet, but soon.")
    await by_our_team(
        stack, first["id"], resolution="So sorry! We asked for a refund.", refund_amount_kobo=300_000
    )
    body, [said] = await ask(stack, "get_my_requests", {}, agent="support")
    assert said["data"]["count"] == 2
    one, other = said["data"]["requests"]  # what is not solved comes first, although it is older
    assert one["reference"] == first["reference"] and one["order_code"] == order["short_code"]
    assert one["our_last_answer"] == "So sorry! We asked for a refund."
    assert one["refund"] == {
        "amount": "₦3,000",
        "text": "We are checking this refund, and tell you as soon as it is decided.",
    }
    assert other["status_label"] == "Solved" and other["our_last_answer"] == "Not yet, but soon."
    assert "when_we_answer" not in other  # they had it
    assert [c["screen"] for c in body["cards"]] == ["support"]

    short = second["reference"].removeprefix("HELP-").lower()
    for number in (second["reference"], short):
        _, [said] = await ask(stack, "get_my_requests", {"reference": number}, agent="support")
        assert [r["reference"] for r in said["data"]["requests"]] == [second["reference"]]
    # Somebody else's request is none of their business.
    body, said = await ask(stack, "get_my_requests", {"reference": first["reference"]}, who="customer2")
    assert why_not(body, said) == f"There is no request {first['reference']} on this account."


async def test_a_refund_request_has_a_number_too(stack):
    order = await delivered(stack)
    args = {
        "order_id": order["id"],
        "reason": "The Chapman was open and half empty",
        "category": "damaged",
        "things": [{"name": "Chapman", "quantity": 2}],
    }
    wrong = args | {"things": [{"name": "Fanta"}]}
    body, said = await ask(stack, "request_refund_review", wrong, agent="support")
    assert why_not(body, said).startswith("“Fanta” is not in order")
    body, said = await ask(stack, "request_refund_review", args, agent="support")
    assert preview(body)["message"] == (
        "It is about 2 × Chapman. Our team will review it. If it is approved, the money goes back the way you paid. "
        "They read: “The Chapman was open and half empty”."
    )
    assert await ours(stack, status="active") == []
    await approve(stack, body)
    [ticket] = await ours(stack, status="active")
    told = said[-1]["data"]
    assert told["reference"] == ticket["reference"] and told["about"] == "It came damaged or spilled"
    assert told["when_we_answer"].startswith("We aim to answer within ")
    assert ticket["description"] == "Refund request: The Chapman was open and half empty"


async def test_a_request_of_a_shop_is_answered_in_the_partner_dashboard(stack):
    """Whoever works there asks as the shop, and Yummy tells customers of their own requests only."""
    as_the_shop = {"role": "shop", "restaurant_id": "r-jollof-junction"}
    theirs = await sent(stack, "other", "Our printer is broken", who="owner", **as_the_shop)
    _, [mine] = await ask(stack, "get_my_requests", {}, who="owner", agent="support")
    assert mine["data"]["count"] == 0

    async def by_number(who: str) -> str:
        asked = {"reference": theirs["reference"]}
        return why_not(*await ask(stack, "get_my_requests", asked, who=who, agent="support"))

    assert await by_number("owner") == (
        f"You sent {theirs['reference']} from the partner dashboard. The answer is there, under Help."
    )
    # Nobody else learns that there is one.
    assert await by_number("customer") == f"There is no request {theirs['reference']} on this account."


async def test_our_team_also_sees_what_is_overdue_and_what_was_passed_on(stack):
    order = await delivered(stack)
    late = await sent(stack, "wrong_order", "This is not my rice", order_id=order["id"])
    fresh = await sent(stack, "other", "Do you deliver to Epe?", who="customer2")
    taken = await sent(stack, "payment", "I was charged twice", who="customer2")
    long_ago = datetime.now(UTC) - timedelta(days=3)
    waits = {"waits_since": long_ago, "created_at": long_ago}
    await stack["container"].repos.tickets.update(late["id"], waits)
    why = {"reason": "Nobody answers. Call me on 0803 123 4567 or ada@example.com"}
    url = f"/v1/support/tickets/{late['id']}/escalate"
    assert (await stack["api"].post(url, json=why, headers=bearer("customer"))).status_code == 200
    await by_our_team(stack, taken["id"], assigned_to="me", status="in_progress")
    _, [said] = await ask(stack, "list_open_tickets", {}, who="support", agent="support")
    told = said["data"]
    assert (told["count"], told["overdue"], told["passed_on"], told["with_nobody"]) == (3, 1, 1, 2)
    first = told["requests"][0]  # the most urgent first
    assert first["reference"] == late["reference"] and first["order_code"] == order["short_code"]
    assert first["overdue"] is True and first["status"] == "escalated" and first["with"] == "nobody"
    assert first["passed_on_because"] == "Nobody answers. Call me on … or …"
    assert first["shop"] == "Jollof Junction" and first["about"] == "The wrong thing came"
    rows = {r["reference"]: r for r in told["requests"]}
    assert rows[taken["reference"]]["with"] == "Sade" and rows[taken["reference"]]["status"] == "in_progress"
    assert "overdue" not in rows[fresh["reference"]]
    # Whose they are and what they wrote is on the request's own page.
    assert "Ada" not in str(told) and "not my rice" not in str(told)

    # One of them by its number, also when it is solved.
    await by_our_team(stack, fresh["id"], status="resolved", resolution="Soon")
    args = {"number": fresh["reference"]}
    _, [said] = await ask(stack, "list_open_tickets", args, who="support", agent="support")
    assert [(r["reference"], r["status"]) for r in said["data"]["requests"]] == [
        (fresh["reference"], "resolved")
    ]


def test_phone_numbers_and_addresses_of_people_are_taken_out():
    assert without_contacts("Call +234 803 123 4567 at 5") == "Call … at 5"
    assert without_contacts("order 6YXXN3 of 2026") == "order 6YXXN3 of 2026"
    assert without_contacts(None) is None and len(without_contacts("so " * 200) or "") == 200


def test_who_takes_requests_and_who_tells_what_became_of_them():
    assert "create_support_ticket" in AGENTS["support"].tools
    for name in ("support", "payment", "customer"):
        assert "get_my_requests" in AGENTS[name].tools and "get_my_requests" in AGENTS[name].instructions, (
            name
        )
    assert "when_we_answer" in AGENTS["support"].instructions
    assert set(TicketArgs.model_fields) == {"category", "description", "order_id", "things"}


# ------------------------------------------------------------------------------------------ without a model
@pytest.mark.parametrize(
    ("said", "about"),
    [
        ("my rice was missing", "missing_item"),
        ("I paid for two and one is missing", "missing_item"),
        ("one chapman no dey inside", "missing_item"),
        ("they sent me the wrong drink", "wrong_order"),
        ("this is not what I ordered", "wrong_order"),
        ("the soup spilled all over the bag", "damaged"),
        ("my food arrived cold", "quality"),
        ("abeg the rice don spoil", "quality"),
        ("they replaced my Chapman with malt", "substitution"),
        ("my order came late", "late_delivery"),
        ("the rider was rude to me", "rider"),
        # None of these is about something that went wrong.
        ("make sure the Chapman is cold", None),
        ("I want a cold drink", None),
        ("a cream for damaged hair", None),
        ("5kg of broken rice", None),
        ("something that smells nice", None),
        ("where is my order?", None),
    ],
)
async def test_what_went_wrong_in_the_words_of_our_team(said, about):
    assert problem(plain(said)) == about
    if about:
        agent = keyword_route(said, ADA).agent
        assert agent == "support"
        first = await first_step(said, agent)
        assert [c["name"] for c in first.tool_calls] == ["list_my_orders"]


@pytest.mark.parametrize(
    ("said", "args"),
    [
        ("what about my request?", {}),
        ("did your team answer?", {}),
        ("wetin happen to my complaint", {}),
        ("HELP-7K2M9Q", {"reference": "HELP-7K2M9Q"}),
        ("any news about help-7k2m9q?", {"reference": "HELP-7K2M9Q"}),
        ("help 7k2m9q", {"reference": "HELP-7K2M9Q"}),
    ],
)
async def test_a_question_about_a_request(said, args):
    first = await first_step(said, keyword_route(said, ADA).agent)
    assert [(c["name"], c["args"]) for c in first.tool_calls] == [("get_my_requests", args)]


async def test_asking_for_help_is_no_number():
    assert (await first_step("help please")).content.startswith("Hi")


async def test_a_problem_is_sent_to_our_team_only_after_a_yes(offline_stack):
    stack = offline_stack
    order = await delivered(stack)
    await placed(stack)  # a newer one, that has not come yet: it can't be that one
    words = "My Chapman was missing, I want a refund"
    asked = await chat(stack, words)
    assert order["short_code"] in asked["reply"] and f"“{words}”" in asked["reply"]
    assert "Shall I send this to our team?" in asked["reply"]
    [button] = asked["cards"]
    assert button["screen"] == "order" and button["params"] == {"order_id": order["id"]}
    assert await ours(stack, status="active") == []

    no = await chat(stack, "no", thread=asked["thread_id"])
    assert no["reply"] == "No problem, I haven't done it." and await ours(stack, status="active") == []

    thread = (await chat(stack, words))["thread_id"]
    done = await chat(stack, "yes", thread=thread)
    [ticket] = await ours(stack, status="active")
    assert (ticket["category"], ticket["description"]) == ("missing_item", words)
    assert ticket["order_id"] == order["id"]
    assert done["reply"] == (
        f"Sent to our team. Your number is {ticket['reference']}. We aim to answer within 24 hours. You can follow it in the "
        "Support tab."
    )

    # What became of it, by its number and without.
    await by_our_team(stack, ticket["id"], resolution="So sorry! We are asking the shop.")
    for message in ("what about my request?", ticket["reference"].lower()):
        news = await chat(stack, message, thread=thread)
        assert news["reply"].startswith(
            f"{ticket['reference']}, Something is missing (order {order['short_code']}): Our team is on it. "
            "Our team wrote: “So sorry! We are asking the shop.”."
        ), news["reply"]
        assert [c["screen"] for c in news["cards"]] == ["support"]


async def test_the_order_that_the_message_names(offline_stack):
    """Without a code it is the last one that came. With one it is that order, however long ago it was."""
    stack = offline_stack
    first = await delivered(stack)
    for _ in range(5):
        last = await delivered(stack)
    asked = await chat(stack, "my Chapman was missing")
    assert f"It is about order {last['short_code']} from Jollof Junction (" in asked["reply"]
    asked = await chat(stack, f"my Chapman was missing from order {first['short_code'].lower()}")
    assert f"It is about order {first['short_code']} from Jollof Junction (" in asked["reply"]
    await chat(stack, "yes", thread=asked["thread_id"])
    [ticket] = await ours(stack, status="active")
    assert ticket["order_id"] == first["id"]


@pytest.mark.parametrize(
    ("message", "asked"),
    [
        ("I want a refund", True),
        ("How do I collect my money back? I want a refund", True),
        ("I have a complaint", True),
        ("abeg I get wahala with my order", True),
        # These say what it is, or ask for something else.
        ("my Chapman was missing, I want a refund", False),
        ("how do refunds work?", False),
        ("where is my refund?", False),
        ("where is my order?", False),
        ("how can I reach you?", False),
    ],
)
async def test_somebody_who_does_not_say_what_was_wrong_is_asked(offline_stack, message, asked):
    await delivered(offline_stack)
    said = (await chat(offline_stack, message))["reply"]
    ways_on = ("tell me what it was, and I can send it to our team", "tell me wetin happen, make I send am")
    assert any(words in said for words in ways_on) == asked, said


async def test_a_yes_to_something_else_sends_nothing(offline_stack):
    stack = offline_stack
    await delivered(stack)
    thread = (await chat(stack, "the food was cold"))["thread_id"]
    await chat(stack, "where is my order?", thread=thread)
    await chat(stack, "yes", thread=thread)
    assert await ours(stack, status="active") == []


async def test_nothing_was_ordered_yet(offline_stack):
    said = await chat(offline_stack, "the food was cold")
    assert "Support tab" in said["reply"] and said["status"] == "completed"
    assert (await chat(offline_stack, "what about my request?"))["reply"].startswith(
        "You haven't sent our team"
    )


async def test_it_never_came_without_a_model(offline_stack):
    stack = offline_stack
    order = await placed(stack)
    waiting = await chat(stack, "my food never came")
    assert order["short_code"] in waiting["reply"] and "It should arrive about" in waiting["reply"]
    assert "I did not receive this order" not in waiting["reply"]
    order = await delivered(stack)
    said = await chat(stack, "I did not receive my food", who="customer")
    # The one on its way is still the one they wait for.
    assert "I did not receive this order" not in said["reply"]
    for o in await stack["container"].repos.orders.find():
        await stack["container"].repos.orders.update(
            o.id, {"status": "completed", "completed_at": datetime.now(UTC)}
        )
    said = await chat(stack, "abeg my food never reach")
    assert "'I did not receive this order'" in said["reply"] and order["short_code"] in said["reply"]
    [button] = said["cards"][-1:]
    assert button["screen"] == "order" and button["params"] == {"order_id": order["id"]}


def test_a_request_in_pidgin():
    data = {
        "requests": [
            {
                "reference": "HELP-7K2M9Q",
                "about": "It came late",
                "status_label": "Waiting for our team",
                "when_we_answer": "We aim to answer within 2 hours.",
            }
        ]
    }
    assert render("get_my_requests", data, "pcm") == (
        "HELP-7K2M9Q, It came late: Waiting for our team. We aim to answer within 2 hours.\n"
        "If you wan answer us or add photo, open the Support tab."
    )
