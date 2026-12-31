"""Money on its way back (ADR-0041): Yummy repeats what the API says about a refund word for word, sends people to the page
of their order when the bank needs an account, and never takes an account number in the chat."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

import pytest

from conftest import bearer
from gudmeal_agents.agents import AGENTS, BASE_RULES, keyword_route
from gudmeal_agents.api_client import ApiError, GudMealApi
from gudmeal_agents.guardrails import ACCOUNT_REMOVED, ACCOUNT_WARNING, CARD_WARNING, check_input
from gudmeal_agents.identity import Caller
from gudmeal_agents.offline import render, say
from gudmeal_agents.tools.customer import BANK_DETAILS_GO, naira
from test_agent_flows import dump_saver
from test_gudy import first_step
from test_reliable_orders import ask, chat, placed

ADA = Caller(uid="cust-1", roles=frozenset({"customer"}))


async def refunds(stack, order_id: str) -> list[dict[str, Any]]:
    r = await stack["api"].get(f"/v1/orders/{order_id}/refunds", headers=bearer("customer"))
    assert r.status_code == 200, r.text
    return r.json()


async def called_off(stack, *, channel: str = "card") -> dict[str, Any]:
    """An order that was paid and cancelled. After a bank transfer the provider can't tell which account the money came
    from, and the customer has to say where it goes."""
    api, order = stack["api"], await placed(stack, pay=False)
    once = {**bearer("customer"), "Idempotency-Key": f"checkout-{order['id']}"}
    reference = (await api.post(f"/v1/orders/{order['id']}/checkout", json={}, headers=once)).json()[
        "reference"
    ]
    await api.post(f"/v1/dev/sandbox-checkout/{reference}/complete?outcome=success&channel={channel}")
    r = await api.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=bearer("customer"))
    assert r.status_code == 200, r.text
    return r.json()


async def being_checked(stack) -> dict[str, Any]:
    """A delivered order whose refund our team has proposed and not decided yet."""
    api, order = stack["api"], await placed(stack)
    done = {"status": "completed", "completed_at": datetime.now(UTC)}
    await stack["container"].repos.orders.update(order["id"], done)
    said = {"order_id": order["id"], "category": "damaged", "description": "The soup was all over the bag"}
    ticket = (await api.post("/v1/support/tickets", json=said, headers=bearer("customer"))).json()
    r = await api.patch(
        f"/v1/admin/support/tickets/{ticket['id']}",
        json={"status": "resolved", "resolution": "So sorry", "refund_amount_kobo": 300_000},
        headers=bearer("support"),
    )
    assert r.status_code == 200, r.text
    return order


# --------------------------------------------------------------------------------------------- with a model
async def test_a_refund_is_told_in_its_own_words(stack):
    order = await called_off(stack)
    [row] = await refunds(stack, order["id"])
    told = [{"amount": naira(row["amount_kobo"]), "text": row["text"]}]
    assert row["text"].startswith("Paid back on ")
    _, [status] = await ask(stack, "get_order_status", {})
    assert status["data"]["refunds"] == told
    _, [payment] = await ask(stack, "get_payment_status", {"order_id": order["id"]}, agent="payment")
    assert payment["data"]["status"] == "succeeded" and payment["data"]["refunds"] == told

    # Only whoever paid can ask for the refunds of an order. For our team "none" would be wrong, so nothing is said.
    _, [seen] = await ask(stack, "get_order_status", {"order_id": order["id"]}, who="ops", agent="support")
    assert not {"refunds", "refunds_unread", "no_refund"} & set(seen["data"])


async def test_a_refund_that_is_being_checked_is_found_on_the_order_it_belongs_to(stack, monkeypatch):
    """A newer one is on its way."""
    order = await being_checked(stack)
    newer = await placed(stack)
    _, [status] = await ask(stack, "get_order_status", {"about_refund": True})
    assert status["data"]["order_id"] == order["id"]
    [refund] = status["data"]["refunds"]
    assert refund == {
        "amount": "₦3,000",
        "text": "We are checking this refund, and tell you as soon as it is decided.",
    }
    # "Where is my order?" is still about the one on its way, which has no refund.
    _, [status] = await ask(stack, "get_order_status", {})
    assert status["data"]["order_id"] == newer["id"] and "refunds" not in status["data"]

    # When the refunds can't be read, that is what they hear, and not that there is none.
    read = GudMealApi.get

    async def no_refunds(self, path: str, **params: Any) -> Any:
        if path.endswith("/refunds"):
            raise ApiError(503, "api_unreachable", "Yummy Chops service is temporarily unreachable")
        return await read(self, path, **params)

    monkeypatch.setattr(GudMealApi, "get", no_refunds)
    for args in ({"about_refund": True}, {"order_id": order["id"]}):
        _, [status] = await ask(stack, "get_order_status", args)
        assert "can't be read right now" in status["data"]["refunds_unread"]
        assert "no_refund" not in status["data"] and status["data"]["status_label"]


async def test_no_refund_on_any_order(stack):
    await placed(stack)
    _, [status] = await ask(stack, "get_order_status", {"about_refund": True})
    assert status["data"]["no_refund"].startswith("None of the customer's latest orders has a refund.")


async def test_the_bank_needs_an_account_and_yummy_never_asks_for_it(stack):
    order = await called_off(stack, channel="bank_transfer")
    [row] = await refunds(stack, order["id"])
    assert row["status"] == "needs_details"
    _, [status] = await ask(stack, "get_order_status", {"about_refund": True})
    [refund] = status["data"]["refunds"]
    assert refund["text"] == row["text"] and "Add your bank account" in refund["text"]
    assert refund["bank_details_missing"] == BANK_DETAILS_GO
    assert "open_screen('order')" in BANK_DETAILS_GO and "Never ask for an account number" in BANK_DETAILS_GO


def test_the_rules_for_refunds_and_bank_accounts():
    rules = " ".join(BASE_RULES.split())
    assert "repeat the `text` of refunds as it is" in rules
    assert "Never ask for, repeat or store card numbers, PINs, OTPs, passwords, bank account numbers" in rules
    assert "about_refund" in AGENTS["payment"].instructions
    for name, spec in AGENTS.items():  # whoever tells about a refund can open the page of the order
        if "get_order_status" in spec.tools:
            assert "open_screen" in spec.tools, name


# ------------------------------------------------------------------------------------------------ the guard
@pytest.mark.parametrize(
    "text",
    [
        "0123456789",
        "my account number is 0123456789",
        "send it to GTBank 0123456789, Ada Obi",
        "Acct: 8123456789 (Opay)",
        "use this account 812 345 6789",
        "account no 0123-456-789",
        "2041234567 zenith",
        "my OPay is 9012345678",
        "pay my refund into 3012345678 please",
        "account 8031234567, call me on 08031234567",
    ],
)
def test_an_account_number_never_reaches_the_model_or_the_store(text):
    result = check_input(text, max_chars=500)
    assert ACCOUNT_REMOVED in result.text and result.warnings == ["account_number_removed"], result.text
    numbers = [re.sub(r"\D", "", found) for found in re.findall(r"\d[\d -]*\d", result.text)]
    assert all(len(n) == 11 for n in numbers), result.text  # only a phone number is left


@pytest.mark.parametrize(
    "text",
    [
        "call me on 08012345678",
        "0801 234 5678",
        "+234 801 234 5678",
        "+2348012345678",
        "234 801 234 5678",
        "my number is 8012345678",
        "I deleted my account, call me on 801 234 5678",
        "I have ₦1000000000",
        "between 10000-20000 naira",
        "bring it on 2026-12-25 10:30",
        "deliver to 12 Bank Road, opposite 2011 Plaza",
        "my order HELP-6XMF9A",
        "tracking code YCW23456789",
    ],
)
def test_a_phone_number_a_date_or_an_amount_is_no_account(text):
    result = check_input(text, max_chars=500)
    assert result.text == text and result.warnings == []


def test_each_kind_of_number_has_its_own_warning():
    both = check_input("card 4111 1111 1111 1111, account 0123456789", max_chars=500)
    assert both.warnings == ["card_number_removed", "account_number_removed"]
    assert "4111" not in both.text and "0123456789" not in both.text


# ------------------------------------------------------------------------------------------ without a model
@pytest.mark.parametrize(
    "message",
    [
        "Where is my refund?",
        "when will I get my refund?",
        "I have not received my refund yet",
        "abeg my refund never reach",
        "refund status",
        "what about my refund",
        "when is my money back?",
        "where do I enter my account number for the refund?",
        "which bank account will my refund go to?",
        "send my refund to GTBank 0123456789",
        "0123456789",
    ],
)
async def test_a_question_about_a_refund_is_about_the_order_it_belongs_to(message):
    heard = check_input(message, max_chars=500).text  # as the graph gets it
    said = await first_step(heard, keyword_route(heard, ADA).agent)
    assert [(c["name"], c["args"]) for c in said.tool_calls] == [("get_order_status", {"about_refund": True})]


@pytest.mark.parametrize(
    "message", ["I want a refund", "I need my money back", "can I get a refund?", "give me my money back"]
)
async def test_asking_for_a_refund_is_something_else(message):
    said = await first_step(message, "support")
    assert all(c["args"] != {"about_refund": True} for c in said.tool_calls)


async def test_the_page_of_the_order_takes_the_bank_details_not_the_chat(offline_stack):
    stack = offline_stack
    order = await called_off(stack, channel="bank_transfer")
    [row] = await refunds(stack, order["id"])
    asked = await chat(stack, "where is my refund?")
    assert f"Refund of {naira(row['amount_kobo'])}: {row['text']}" in asked["reply"]
    assert "Please don't send your account number here" in asked["reply"]
    assert "up to 10 working days" not in asked["reply"]  # only what the API says
    [button] = [c for c in asked["cards"] if c["type"] == "navigate"]
    assert button["screen"] == "order" and button["params"] == {"order_id": order["id"]}

    # They send it all the same: it is taken out before anything is stored, and they hear why.
    sent = await chat(stack, "GTBank 0123456789", thread=asked["thread_id"])
    assert sent["reply"].startswith(ACCOUNT_WARNING) and CARD_WARNING not in sent["reply"]
    assert row["text"] in sent["reply"] and any(c["type"] == "navigate" for c in sent["cards"])
    assert b"0123456789" not in dump_saver(stack["saver"])
    r = await stack["client"].get(f"/v1/threads/{asked['thread_id']}/messages", headers=bearer("customer"))
    assert ACCOUNT_REMOVED in r.text and "0123456789" not in r.text


async def test_a_refund_without_a_model(offline_stack):
    stack = offline_stack
    nothing = await chat(stack, "where is my refund?")
    assert nothing["reply"] == say("refund_none", "en")
    await placed(stack)
    none = await chat(stack, "where is my refund?")
    assert none["reply"].endswith(say("refund_none", "en"))
    order = await being_checked(stack)
    checked = await chat(stack, "abeg where my refund?")
    assert order["short_code"] in checked["reply"] and checked["reply"].endswith(
        "Refund of ₦3,000: We are checking this refund, and tell you as soon as it is decided."
    )


async def test_money_that_does_not_fit_the_order(offline_stack):
    stack = offline_stack
    api, order = stack["api"], await placed(stack, pay=False)
    once = {**bearer("customer"), "Idempotency-Key": "checkout-odd"}
    reference = (await api.post(f"/v1/orders/{order['id']}/checkout", json={}, headers=once)).json()[
        "reference"
    ]
    stack["container"].sandbox.charges[reference].amount_kobo -= 100
    await api.post(f"/v1/dev/sandbox-checkout/{reference}/complete?outcome=success")
    said = await chat(stack, "I paid but my order is not confirmed")
    assert said["reply"] == (
        "We received a payment that does not match this order, so our team is looking at it. Please do not pay again."
    )


@pytest.mark.parametrize(
    ("data", "said"),
    [
        ({"status": "succeeded"}, "Your payment is confirmed."),
        ({"status": "pending"}, "Your payment is not confirmed yet."),
        ({"status": "failed"}, "That payment did not go through."),
        ({"status": "abandoned"}, "That payment did not go through."),
        (
            {"status": "succeeded", "refunds": [{"amount": "₦900", "text": "Sent on 25 December."}]},
            "Your payment of ₦5,000 came in. Refund of ₦900: Sent on 25 December.",
        ),
        (
            {"status": "flagged", "refunds": [{"amount": "₦900", "text": "Sent on 25 December."}]},
            "Refund of ₦900: Sent on 25 December.",
        ),
    ],
)
def test_how_a_payment_is_told(data, said):
    assert render("get_payment_status", {"amount": "₦5,000", **data}, "en").startswith(said)


def test_a_refund_that_can_not_be_read_without_a_model():
    order = {"short_code": "AB12CD", "restaurant": "Jollof Junction", "status_label": "Delivered"}
    unread = order | {"refunds_unread": "…"}
    assert render("get_order_status", unread, "en", "where is my refund?").endswith(
        "Please ask me again in a moment."
    )
    # Somebody who did not ask about a refund hears nothing of it.
    assert render("get_order_status", unread, "en", "where is my order?") == (
        "Order AB12CD from Jollof Junction: Delivered."
    )
