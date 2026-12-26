"""Something of an order is sold out after the shop took it (ADR-0046): Yummy tells the customer first of all, in the API's
words, and gives their answer to the shop only after they approved it. Also without a model, in five languages."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from conftest import LEKKI_ADDRESS, bearer
from gudmeal_agents.agents import AGENTS, BASE_RULES
from gudmeal_agents.main import build_registry
from gudmeal_agents.offline import ANSWER_WORDS, chosen, detect_language, plain, question_text, render
from gudmeal_agents.tools.customer import lagos_time, open_questions, order_news
from test_reliable_orders import (
    JOLLOF,
    OLD_ANSWER,
    answer,
    approve,
    ask,
    chat,
    get,
    placed,
    preview,
    shop,
    why_not,
)

CHAPMAN = {"item_id": "r-jollof-junction-drink-0", "quantity": 2}
MALT = {"item_id": "r-jollof-junction-drink-3", "quantity": 1}
MOI_MOI = "jj-moimoi"


async def gone(
    stack, order: dict, item_id: str, *, instead: str | None = None, **more: Any
) -> dict[str, Any]:
    """The shop says that something of the order is sold out. The question as the customer's order shows it."""
    line, thing = next((i, ln) for i, ln in enumerate(order["lines"]) if ln["item_id"] == item_id)
    if instead:
        more["replacement"] = {"item_id": instead, "selections": []}
    change_id = uuid.uuid4().hex
    await shop(
        stack,
        order["id"],
        "changes",
        **{"id": change_id, "line": line, "item_id": item_id, "quantity": thing["quantity"], **more},
    )
    return next(c for c in (await get(stack, order["id"]))["changes"] if c["id"] == change_id)


async def accepted(stack, *lines: dict, **quote: Any) -> dict[str, Any]:
    order = await placed(stack, *lines, **quote)
    return await shop(stack, order["id"], "accept", prep_minutes=20)


async def allergic_to(stack, *what: str) -> None:
    r = await stack["api"].patch("/v1/me/profile", json={"allergens": list(what)}, headers=bearer("customer"))
    assert r.status_code == 200, r.text


async def nobody_answers(stack, order: dict, change: dict) -> None:
    """The time to answer is over, and the server's clock settles the question."""
    c = stack["container"]
    changes = [x.model_dump() for x in (await c.repos.orders.get(order["id"])).changes]
    await c.repos.orders.update(order["id"], {"changes": [x | {"answer_by": x["asked_at"]} for x in changes]})
    await c.changes.time_is_up({"order_id": order["id"], "change_id": change["id"]})


@pytest.fixture
async def asked(stack) -> dict[str, Any]:
    """Two Chapmans are finished, and the shop offers two Moi Moi, which are cheaper."""
    await allergic_to(stack, "egg")
    order = await accepted(stack, JOLLOF, CHAPMAN)
    return {
        "stack": stack,
        "order": order,
        "change": await gone(
            stack, order, CHAPMAN["item_id"], instead=MOI_MOI, note="The Chapman mix is finished"
        ),
    }


# --------------------------------------------------------------------------------------------- with a model
async def test_what_is_sold_out_comes_first_with_every_choice_and_what_it_gives_back(asked):
    stack, order, change = asked["stack"], asked["order"], asked["change"]
    for tool in ("get_order_status", "get_delivery_tracking"):
        for args in ({}, {"order_id": order["id"]}):
            _, [answered] = await ask(stack, tool, args)
            told = answered["data"]
            assert next(iter(told)) == "please_choose"
            [question] = told["please_choose"]
            assert question == {
                "change_id": change["id"],
                "text": "2 × Chapman is sold out at Jollof Junction. They offer 2 × Moi Moi instead.",
                "shop_says": "The Chapman mix is finished",
                "contains_or_may_contain": ["egg"],
                "sold_out": "2 × Chapman",
                "offered_instead": "2 × Moi Moi",
                "choices": [
                    {"answer": "accept", "means": "Take the Moi Moi", "money_back": "₦2,107.50"},
                    {"answer": "remove", "means": "Leave it out", "money_back": "₦5,268.75"},
                    {"answer": "cancel_order", "means": "Cancel the order", "money_back": "₦17,720"},
                ],
                "answer_by": lagos_time(change["answer_by"]),
                "without_an_answer": "it comes off the order and is refunded",
            }
            assert told["order_id"] == order["id"] and told["status_label"] == "Restaurant accepted"
            assert told["can_cancel"] is False
            assert told["cancel_note"] == "You can still cancel it when you answer about Chapman."


async def test_an_order_that_waits_for_an_answer_is_the_one_they_ask_about(asked):
    stack, order = asked["stack"], asked["order"]
    newer = await placed(stack)
    _, [status] = await ask(stack, "get_order_status", {})
    assert status["data"]["order_id"] == order["id"]
    _, [listed] = await ask(stack, "list_my_orders", {})
    rows = {o["order_id"]: o for o in listed["data"]["orders"]}
    assert rows[order["id"]]["please_choose"] == [asked["change"]["text"]]
    assert "please_choose" not in rows[newer["id"]]


@pytest.mark.parametrize(
    ("choice", "title", "words", "state"),
    [
        (
            "accept",
            "Take 2 × Moi Moi instead of 2 × Chapman?",
            [
                "The shop says: “The Chapman mix is finished”.",
                "Contains or may contain: egg.",
                "₦2,107.50 goes back the way it was paid.",
            ],
            "accepted",
        ),
        (
            "remove",
            "Leave out 2 × Chapman?",
            ["The rest of the order stays as it is.", "₦5,268.75 goes back the way it was paid."],
            "removed",
        ),
        (
            "cancel_order",
            "Cancel order {code} from Jollof Junction?",
            ["The whole order is cancelled.", "₦17,720 goes back the way it was paid."],
            "order_cancelled",
        ),
    ],
)
async def test_the_answer_waits_for_a_yes_that_says_what_happens(asked, choice, title, words, state):
    stack, order, change = asked["stack"], asked["order"], asked["change"]
    args = {"order_id": order["id"], "change_id": change["id"], "answer": choice}
    body, said = await ask(stack, "answer_sold_out_question", args)
    shown = preview(body)
    assert shown["title"] == title.format(code=order["short_code"])
    assert shown["message"].startswith(change["text"])
    assert all(w in shown["message"] for w in words), shown["message"]
    # Nothing has happened yet.
    assert (await get(stack, order["id"]))["changes"][0]["state"] == "waiting"

    done = await approve(stack, body)
    now = await get(stack, order["id"])
    [settled] = now["changes"]
    assert settled["state"] == state and settled["answered_by"] == "customer"
    told = said[-1]["data"]
    # What was decided is said first, and once.
    assert next(iter(told)) == "decided" and told["decided"] == settled["text"]
    assert "please_choose" not in told and "changes" not in told
    assert told["short_code"] == order["short_code"] and told["status_label"]
    assert done["cards"] == [{"type": "order_status", "order": told}]
    # Afterwards the order still says what became of it.
    _, [status] = await ask(stack, "get_order_status", {"order_id": order["id"]})
    assert status["data"]["changes"] == [settled["text"]]


async def test_a_declined_answer_changes_nothing(asked):
    stack, order, change = asked["stack"], asked["order"], asked["change"]
    args = {"order_id": order["id"], "change_id": change["id"], "answer": "remove"}
    body, said = await ask(stack, "answer_sold_out_question", args)
    assert (await answer(stack, body, approved=False)).status_code == 200
    assert said[-1]["declined"] is True
    assert (await get(stack, order["id"]))["changes"][0]["state"] == "waiting"


async def test_the_yes_that_comes_after_the_time_was_over_does_nothing(asked):
    """They look at the approval for ten minutes. By then the Chapman is off the order, and the yes to the Moi Moi must not
    be told as done."""
    stack, order, change = asked["stack"], asked["order"], asked["change"]
    args = {"order_id": order["id"], "change_id": change["id"], "answer": "accept"}
    body, said = await ask(stack, "answer_sold_out_question", args)
    await nobody_answers(stack, order, change)
    await approve(stack, body)
    now = (await get(stack, order["id"]))["changes"][0]
    assert now["state"] == "removed" and now["answered_by"] == "nobody"
    assert said[-1]["error"]["message"] == f"That is settled already. {now['text']}"
    assert "We had no answer in time" in now["text"]


async def test_somebody_was_faster_in_the_very_moment_of_the_yes(asked, monkeypatch):
    """The question is still open when the approval is read, and settled when the answer arrives (they pressed the button on
    the order's page as well)."""
    from gudmeal_agents.api_client import GudMealApi

    stack, order, change = asked["stack"], asked["order"], asked["change"]
    path, send = f"/v1/orders/{order['id']}/changes/{change['id']}", GudMealApi.post

    async def too_late(self, to: str, body: Any = None, **more: Any) -> Any:
        if to == path:
            r = await stack["api"].post(path, json={"answer": "remove"}, headers=bearer("customer"))
            assert r.status_code == 200
        return await send(self, to, body, **more)

    monkeypatch.setattr(GudMealApi, "post", too_late)
    args = {"order_id": order["id"], "change_id": change["id"], "answer": "accept"}
    body, said = await ask(stack, "answer_sold_out_question", args)
    await approve(stack, body)
    assert said[-1]["error"]["code"] == "already_decided"
    assert "2 × Chapman was sold out and is off your order" in said[-1]["error"]["message"]


async def test_the_same_answer_twice_counts_once(asked):
    stack, order, change = asked["stack"], asked["order"], asked["change"]
    args = {"order_id": order["id"], "change_id": change["id"], "answer": "remove"}
    body, _ = await ask(stack, "answer_sold_out_question", args)
    await approve(stack, body)
    assert (await answer(stack, body)).status_code == 409  # the approval is used up
    again, said = await ask(stack, "answer_sold_out_question", args)
    assert why_not(again, said).startswith("That is settled already. 2 × Chapman was sold out")
    r = await stack["api"].get(f"/v1/orders/{order['id']}/refunds", headers=bearer("customer"))
    assert [x["amount_kobo"] for x in r.json()] == [526_875]


async def test_only_a_choice_that_there_is(stack):
    """The Chapman is all they ordered and nothing is offered instead: the order can only be cancelled."""
    order = await accepted(stack, CHAPMAN)
    change = await gone(stack, order, CHAPMAN["item_id"])
    _, [status] = await ask(stack, "get_order_status", {})
    [question] = status["data"]["please_choose"]
    assert [c["answer"] for c in question["choices"]] == ["cancel_order"]
    assert question["without_an_answer"] == "the whole order is cancelled and refunded"
    assert not {"offered_instead", "shop_says", "contains_or_may_contain"} & set(question)
    for choice in ("accept", "remove"):
        args = {"order_id": order["id"], "change_id": change["id"], "answer": choice}
        body, said = await ask(stack, "answer_sold_out_question", args)
        assert why_not(body, said) == (
            "2 × Chapman is sold out at Jollof Junction. You can choose “Cancel the order”."
        )
    unknown = {"order_id": order["id"], "change_id": "no-such-question", "answer": "remove"}
    body, said = await ask(stack, "answer_sold_out_question", unknown)
    assert why_not(body, said) == "I can't find that question on this order."


async def test_nobody_else_can_choose_for_the_customer(asked):
    """Our team sees that something is sold out, and what the customer has not decided yet, but not the choices."""
    stack, order, change = asked["stack"], asked["order"], asked["change"]
    _, [status] = await ask(stack, "get_order_status", {"order_id": order["id"]}, who="ops", agent="support")
    told = status["data"]
    assert "please_choose" not in told and len(told["changes"]) == 1
    args = {"order_id": order["id"], "change_id": change["id"], "answer": "remove"}
    body, said = await ask(stack, "answer_sold_out_question", args, who="ops", agent="support")
    assert why_not(body, said) == "Only the customer who placed this order can choose."
    body, said = await ask(stack, "answer_sold_out_question", args, who="customer2")
    assert why_not(body, said) == "Order not found"
    assert (await get(stack, order["id"]))["changes"][0]["state"] == "waiting"


async def test_the_shop_found_it_after_all(asked):
    stack, order, change = asked["stack"], asked["order"], asked["change"]
    r = await stack["api"].delete(
        f"/v1/partner/restaurants/r-jollof-junction/orders/{order['id']}/changes/{change['id']}",
        headers=bearer("owner"),
    )
    assert r.status_code == 200, r.text
    _, [status] = await ask(stack, "get_order_status", {"order_id": order["id"]})
    assert "please_choose" not in status["data"]
    assert status["data"]["changes"] == ["Jollof Junction has 2 × Chapman after all."]
    args = {"order_id": order["id"], "change_id": change["id"], "answer": "remove"}
    body, said = await ask(stack, "answer_sold_out_question", args)
    assert why_not(body, said) == "That is settled already. Jollof Junction has 2 × Chapman after all."


def test_an_order_from_before_there_were_such_questions():
    assert open_questions(OLD_ANSWER) == [] and order_news(OLD_ANSWER) == {}


def test_who_can_give_the_answer_and_that_it_always_waits_for_a_yes():
    registry = build_registry()
    tool = registry.tools["answer_sold_out_question"]
    assert tool.requires_approval and tool.preview and tool.mutating
    for name, spec in AGENTS.items():
        # Whoever tells customers how an order is going can also take their answer.
        assert ("answer_sold_out_question" in spec.tools) == ("get_order_status" in spec.tools), name
    assert "please_choose" in BASE_RULES and "Never choose for them" in BASE_RULES


# ------------------------------------------------------------------------------------------ without a model
QUESTION = {
    "change_id": "c1",
    "text": "Fried rice is sold out at Jollof Junction. They offer Jollof rice instead.",
    "sold_out": "Fried rice",
    "offered_instead": "Jollof rice",
    "choices": [
        {"answer": "accept", "means": "Take the Jollof rice"},
        {"answer": "remove", "means": "Leave it out", "money_back": "₦3,000"},
        {"answer": "cancel_order", "means": "Cancel the order", "money_back": "₦9,000"},
    ],
    "answer_by": "6:03 PM",
}


@pytest.mark.parametrize(
    ("said", "means"),
    [
        ("take it", "accept"),
        ("I'll take the jollof rice", "accept"),
        ("give me the jollof", "accept"),
        ("Jollof rice please", "accept"),
        ("i go take am", "accept"),
        ("1", "accept"),
        ("option 1", "accept"),
        ("the first one", "accept"),
        ("leave it out", "remove"),
        ("take it out", "remove"),
        ("Take that off, abeg", "remove"),
        ("remove the fried rice", "remove"),
        ("I don't want it, just leave it out", "remove"),
        ("comot am", "remove"),
        ("2.", "remove"),
        ("cancel the order", "cancel_order"),
        ("No, cancel everything", "cancel_order"),
        ("3", "cancel_order"),
        # None of these says which choice they want.
        ("I don't want the jollof rice", None),
        ("no take am", None),
        ("no", None),
        ("I wanted fried rice", None),
        ("don't cancel my order", None),
        ("what is in the jollof rice?", None),
        ("how long does it take", None),
        ("4", None),
    ],
)
def test_which_choice_a_message_means(said, means):
    assert chosen(QUESTION, plain(said).strip()) == means


@pytest.mark.parametrize("lang", ["en", "pcm", "ig", "yo", "ha"])
def test_the_words_that_yummy_tells_are_understood_in_every_language(lang):
    shown = question_text(QUESTION, lang)
    for choice, words in ANSWER_WORDS[lang].items():
        assert f"'{words}'" in shown
        assert chosen(QUESTION, plain(words).strip()) == choice
        if words not in ANSWER_WORDS["en"].values():
            assert detect_language(words) == lang, words


HOW_IS_IT = {
    "en": "where is my order?",
    "pcm": "abeg wetin dey happen to my order",
    "ig": "biko, status order m?",
    "yo": "e jowo, my order nko?",
    "ha": "don allah, my order?",
}


@pytest.mark.parametrize("lang", ["en", "pcm", "ig", "yo", "ha"])
async def test_the_customer_is_asked_and_answers_in_their_own_language(offline_stack, lang):
    stack = offline_stack
    await allergic_to(stack, "egg")
    question = "2 × Chapman is sold out at Jollof Junction. They offer 2 × Moi Moi instead."
    for choice, state in (
        ("accept", "accepted"),
        ("remove", "removed"),
        ("cancel_order", "order_cancelled"),
    ):
        order = await accepted(stack, JOLLOF, CHAPMAN)
        await gone(stack, order, CHAPMAN["item_id"], instead=MOI_MOI, note="The mix is finished")
        told = await chat(stack, HOW_IS_IT[lang])
        reply = told["reply"]
        # First of all, before how the order is going.
        assert question in reply.split("\n")[0], reply
        assert reply.index(question) < reply.index(order["short_code"])
        for words in ("The mix is finished", "egg", "Take the Moi Moi", "₦2,107.50", "₦5,268.75", "₦17,720"):
            assert words in reply, reply
        assert f"'{ANSWER_WORDS[lang][choice]}'" in reply

        body = await chat(stack, ANSWER_WORDS[lang][choice], thread=told["thread_id"])
        assert body["approval"]["tool"] == "answer_sold_out_question", body
        assert (await get(stack, order["id"]))["changes"][0]["state"] == "waiting"
        done = await approve(stack, body)
        [settled] = (await get(stack, order["id"]))["changes"]
        assert settled["state"] == state
        assert settled["text"] in done["reply"]


@pytest.mark.parametrize(
    ("message", "title"),
    [
        ("leave it out", "Leave out 2 × Chapman?"),
        ("the chapman is sold out, take the moi moi", "Take 2 × Moi Moi instead of 2 × Chapman?"),
        ("take it", "Take 2 × Moi Moi instead of 2 × Chapman?"),
        ("cancel my order", "Cancel order"),
        ("abeg comot am", "Leave out 2 × Chapman?"),
    ],
)
async def test_somebody_who_was_told_by_a_notice_answers_at_once(offline_stack, message, title):
    stack = offline_stack
    order = await accepted(stack, JOLLOF, CHAPMAN)
    await gone(stack, order, CHAPMAN["item_id"], instead=MOI_MOI)
    assert preview(await chat(stack, message))["title"].startswith(title)


async def test_a_yes_a_no_and_a_no_to_the_approval(offline_stack):
    stack = offline_stack
    order = await accepted(stack, JOLLOF, CHAPMAN)
    await gone(stack, order, CHAPMAN["item_id"], instead=MOI_MOI)
    thread = (await chat(stack, "what should I choose?"))["thread_id"]
    # A plain no chooses nothing: Yummy says again what there is.
    body = await chat(stack, "no", thread=thread)
    assert body["status"] == "completed" and "2. Leave it out (₦5,268.75 back)" in body["reply"]
    body = await chat(stack, "yes", thread=thread)
    assert preview(body)["title"] == "Take 2 × Moi Moi instead of 2 × Chapman?"
    declined = (await answer(stack, body, approved=False)).json()["reply"]
    assert declined.startswith("No problem, I haven't done it. It still needs your answer.")
    assert "3. Cancel the order (₦17,720 back)" in declined
    body = await chat(stack, "2", thread=thread)
    assert preview(body)["title"] == "Leave out 2 × Chapman?"
    assert (await get(stack, order["id"]))["changes"][0]["state"] == "waiting"


async def test_a_yes_takes_nothing_when_nothing_is_offered(offline_stack):
    stack = offline_stack
    order = await accepted(stack, JOLLOF, CHAPMAN)
    await gone(stack, order, CHAPMAN["item_id"])
    thread = (await chat(stack, "where is my order"))["thread_id"]
    for message in ("yes", "take it", "3"):
        body = await chat(stack, message, thread=thread)
        assert body["status"] == "completed" and "1. Leave it out" in body["reply"], message


async def test_two_things_are_sold_out_and_answered_one_after_the_other(offline_stack):
    stack = offline_stack
    order = await accepted(stack, JOLLOF, CHAPMAN, MALT)
    await gone(stack, order, CHAPMAN["item_id"])
    await gone(stack, order, MALT["item_id"])
    told = await chat(stack, "where is my order")
    assert told["reply"].startswith("Please choose. 2 × Chapman is sold out at Jollof Junction.")
    assert "After this there is more to choose: Malt drink is sold out at Jollof Junction." in told["reply"]
    # The one that they name comes first, whichever Yummy asked about.
    body = await chat(stack, "leave out the malt", thread=told["thread_id"])
    assert preview(body)["title"] == "Leave out Malt drink?"
    done = await approve(stack, body)
    assert done["reply"].startswith("Malt drink was sold out and is off your order.")
    assert "Please choose. 2 × Chapman is sold out" in done["reply"]
    # "Leave it out" was the answer to the malt. The next question needs its own.
    states = [c["state"] for c in (await get(stack, order["id"]))["changes"]]
    assert states == ["waiting", "removed"]
    body = await chat(stack, "leave it out", thread=told["thread_id"])
    assert preview(body)["title"] == "Leave out 2 × Chapman?"
    done = await approve(stack, body)
    assert "Please choose" not in done["reply"]
    assert [c["state"] for c in (await get(stack, order["id"]))["changes"]] == ["removed", "removed"]


async def test_a_newer_draft_is_what_a_yes_means(offline_stack):
    """After the question they ordered something else: "yes" is about that."""
    stack = offline_stack
    await stack["api"].post("/v1/me/addresses", json=LEKKI_ADDRESS, headers=bearer("customer"))
    order = await accepted(stack, JOLLOF, CHAPMAN)
    await gone(stack, order, CHAPMAN["item_id"], instead=MOI_MOI)
    thread = (await chat(stack, "where is my order"))["thread_id"]
    planned = await chat(stack, "I want food for two under 20k", thread=thread)
    assert "plan 1" in planned["reply"]
    body = await chat(stack, "yes", thread=thread)
    assert body["approval"]["tool"] == "confirm_order", body
    assert (await get(stack, order["id"]))["changes"][0]["state"] == "waiting"


async def test_an_answer_that_comes_too_late_is_told_in_the_words_of_the_api(offline_stack):
    stack = offline_stack
    order = await accepted(stack, JOLLOF, CHAPMAN)
    change = await gone(stack, order, CHAPMAN["item_id"], instead=MOI_MOI)
    thread = (await chat(stack, "where is my order"))["thread_id"]
    await nobody_answers(stack, order, change)
    body = await chat(stack, "take it", thread=thread)
    now = (await get(stack, order["id"]))["changes"][0]["text"]
    assert body["status"] == "completed" and body["reply"] == f"Sorry, that is settled already. {now}"
    # From then on the question is over: a yes is not one to it.
    again = await chat(stack, "ok", thread=thread)
    assert again["status"] == "completed" and "settled" not in again["reply"]


def test_what_became_of_it_is_part_of_how_the_order_is_going():
    told = {
        "short_code": "AB12CD",
        "restaurant": "Jollof Junction",
        "status_label": "Preparing your food",
        "changes": ["Chapman was sold out and is off your order. ₦2,634.37 goes back to you."],
    }
    assert render("get_order_status", told, "en") == (
        "Order AB12CD from Jollof Junction: Preparing your food. Chapman was sold out and is off your order. ₦2,634.37 goes "
        "back to you."
    )
