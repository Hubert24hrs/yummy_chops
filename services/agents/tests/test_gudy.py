"""Yummy: multi-service tools and the offline (no Gemini key) assistant, end to end against the real API."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from conftest import LEKKI_ADDRESS, bearer, last_tool_data, tool_call
from gudmeal_agents.agents import AGENTS, keyword_route
from gudmeal_agents.identity import Caller
from gudmeal_agents.main import build_registry
from gudmeal_agents.offline import OfflineModels, detect_language, parse_budget, parse_deadline, parse_party

LAGOS = ZoneInfo("Africa/Lagos")


# ------------------------------------------------------------------------------------------- parsing
@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("Find me jollof under 5k please", "en"),
        ("Abeg wetin una dey sell for Lekki?", "pcm"),
        ("Biko, achoro m nri", "ig"),
        ("Ẹ jọ̀wọ́, mo fẹ́ oúnjẹ", "yo"),
        ("Sannu, ina son abinci", "ha"),
    ],
)
def test_language_detection(text, lang):
    assert detect_language(text) == lang


def test_budget_party_and_deadline_parsing():
    assert parse_budget("I have ₦10,000 for food") == 10_000
    assert parse_budget("budget na 15k") == 15_000
    assert parse_budget("N5000 for lunch") == 5_000
    assert parse_budget("5,000 naira only") == 5_000
    assert parse_budget("no money talk here") is None
    assert parse_party("best meal for two people") == 2
    assert parse_party("food for 3") == 3
    assert parse_party("four people dey come") == 4
    assert parse_party("just me") == 1
    assert parse_deadline("deliver before 8pm") == "20:00"
    assert parse_deadline("by 7:30 pm") == "19:30"
    assert parse_deadline("before 8") == "20:00"
    assert parse_deadline("by 11am") == "11:00"
    assert parse_deadline("whenever") is None


# ------------------------------------------------------------------------------------------- offline Yummy
async def chat(client, message: str, who: str = "customer", thread: str | None = None) -> dict:
    body = {"message": message, **({"thread_id": thread} if thread else {})}
    r = await client.post("/v1/chat", json=body, headers=bearer(who))
    assert r.status_code == 200, r.text
    return r.json()


async def test_offline_gudy_greets_in_the_customers_language_and_lists_services(offline_stack):
    client = offline_stack["client"]
    health = (await client.get("/health")).json()
    assert health["ai_mode"] == "offline" and health["assistant"] == "Yummy" and not health["llm_configured"]

    hi = await chat(client, "How far, abeg wetin you fit do?")
    assert hi["status"] == "completed" and hi["reply"].startswith("How far Ada! Na me be Yummy")
    igbo = await chat(client, "Ndewo")
    assert igbo["reply"].startswith("Ndewo Ada! Abụ m Yummy.") and "English for now" in igbo["reply"]

    services = await chat(client, "What services do you offer?")
    assert "Beauty & Skin Care" in services["reply"] and "Package Delivery" in services["reply"]
    assert "interstate" in services["reply"].lower()
    card = next(c for c in services["cards"] if c["type"] == "services")
    # The owner's order (ADR-0025): Order Food, Pharmacy, Beauty & Skin Care, Shop & Groceries, Buy Foodstuff, Package
    # Delivery.
    assert [s["id"] for s in card["services"]] == [
        "food",
        "pharmacy",
        "beauty",
        "grocery",
        "market",
        "parcel",
    ]
    assert "Shop & Groceries" in services["reply"] and "Buy Foodstuff" in services["reply"]


async def test_offline_gudy_totals_beauty_search_parcels_and_support(offline_stack):
    client, api = offline_stack["client"], offline_stack["api"]
    none = await chat(client, "How much have I spent on Yummy Chops?")
    assert "haven't placed any orders" in none["reply"]

    # Pay for one order, then the totals come straight from the API (net of refunds).
    await api.post("/v1/me/addresses", json=LEKKI_ADDRESS, headers=bearer("customer"))
    quote = (
        await api.post(
            "/v1/quotes",
            json={
                "restaurant_id": "b-shea-harbour",
                "lines": [{"item_id": "sh-spf50", "quantity": 1}],
                "delivery_address": LEKKI_ADDRESS,
            },
            headers=bearer("customer"),
        )
    ).json()
    order = (
        await api.post(
            "/v1/orders",
            json={"quote_id": quote["id"]},
            headers={**bearer("customer"), "Idempotency-Key": "test-order-key-1"},
        )
    ).json()
    pay = (
        await api.post(
            f"/v1/orders/{order['id']}/checkout",
            json={},
            headers={**bearer("customer"), "Idempotency-Key": "test-checkout-key-1"},
        )
    ).json()
    await api.post(f"/v1/dev/sandbox-checkout/{pay['reference']}/complete?outcome=success")
    total = quote["breakdown"]["total_kobo"]
    naira = f"₦{total // 100:,}" + (f".{total % 100:02d}" if total % 100 else "")

    totals = await chat(client, "abeg how much i don spend?")
    assert f"total na {naira}" in totals["reply"] and "Beauty & Skin Care: 1 order," in totals["reply"]
    assert any(c["type"] == "order_totals" for c in totals["cards"])

    beauty = await chat(client, "I need a good sunscreen")
    assert "SPF 50" in beauty["reply"] and "₦11,000" in beauty["reply"]

    parcel = await chat(client, "I want to send a package to my sister in Yaba")
    nav = next(c for c in parcel["cards"] if c["type"] == "navigate")
    assert nav["screen"] == "parcel" and "pickup and drop-off" in parcel["reply"]

    support = await chat(client, "I want to talk to a human")
    assert "Support tab" in support["reply"]
    # Only the contact that exists is offered (the customer-care email), never a made-up WhatsApp or phone number.
    assert "by email at customercare@yummy247.com" in support["reply"] and "WhatsApp" not in support["reply"]
    contacts = next(c for c in support["cards"] if c["type"] == "support_contacts")
    assert contacts["email"] == "customercare@yummy247.com" and not {"whatsapp", "phone"} & contacts.keys()
    assert contacts["note"].startswith("Not set up yet: WhatsApp, phone.")

    track = await chat(client, "Where is my order?")
    assert order["short_code"] in track["reply"]

    invocations = await offline_stack["store"].recent_invocations()
    assert {i["tool"] for i in invocations} >= {
        "get_order_totals",
        "search_food_items",
        "open_screen",
        "get_support_contacts",
    }
    assert all(i["status"] == "ok" for i in invocations)


async def test_offline_gudy_vision_flow_ends_on_an_approval_screen(offline_stack):
    """The product vision works without an LLM: plan → draft → approval with the exact total → payment link."""
    client, api = offline_stack["client"], offline_stack["api"]
    await api.post("/v1/me/addresses", json=LEKKI_ADDRESS, headers=bearer("customer"))
    local = datetime.now(UTC).astimezone(LAGOS)
    when = " and have it delivered before 11:59pm" if local.hour < 22 else ""
    body = await chat(
        client, f"Yummy Chops, I have ₦10,000. Find me the best meal for two people, order it{when}."
    )
    assert body["status"] == "approval_required", body
    approval = body["approval"]
    assert approval["tool"] == "confirm_order"
    preview = approval["preview"]["order"]
    order = (await api.get(f"/v1/orders/{preview['order_id']}", headers=bearer("customer"))).json()
    assert (
        order["status"] == "draft" and preview["total_kobo"] == order["breakdown"]["total_kobo"] <= 1_000_000
    )
    assert {c["type"] for c in body["cards"]} >= {"meal_plans", "order_draft"}

    r = await client.post(
        f"/v1/chat/{body['thread_id']}/approval",
        json={"approved": True, "tool_call_id": approval["tool_call_id"]},
        headers=bearer("customer"),
    )
    done = r.json()
    assert done["status"] == "completed" and "secure payment link" in done["reply"]
    assert any(c["type"] == "payment_link" for c in done["cards"])


async def test_offline_gudy_plan_then_pick_and_decline(offline_stack):
    client, api = offline_stack["client"], offline_stack["api"]
    await api.post("/v1/me/addresses", json=LEKKI_ADDRESS, headers=bearer("customer"))
    plans = await chat(client, "I have 15k, plan lunch for 3")
    assert plans["status"] == "completed" and "Reply 'plan 1'" in plans["reply"]
    assert "1. " in plans["reply"] and "Total ₦" in plans["reply"]
    missing = await chat(client, "plan 9", thread=plans["thread_id"])
    assert missing["status"] == "completed" and "not one of the plans" in missing["reply"]
    pick = await chat(client, "plan 1", thread=plans["thread_id"])
    assert pick["status"] == "approval_required" and pick["approval"]["tool"] == "confirm_order"
    r = await client.post(
        f"/v1/chat/{plans['thread_id']}/approval",
        json={"approved": False, "tool_call_id": pick["approval"]["tool_call_id"]},
        headers=bearer("customer"),
    )
    # The order was made to be shown, and stands on their list: they read that they don't have to do anything about it.
    assert "nothing was charged" in r.json()["reply"] and "ends by itself" in r.json()["reply"]
    assert "order_draft" in {c["type"] for c in pick["cards"]} and r.json()["cards"] == [], "not shown again"
    [waits] = (await api.get("/v1/orders", headers=bearer("customer"))).json()
    assert waits["status"] == "draft"


# ------------------------------------------------------------------------------------------- Gemini-style tools
async def test_parcel_quote_and_booking_via_tools(stack):
    """With the LLM: Yummy prices a parcel from free-text addresses, then books it only after approval."""
    client, api, models = stack["client"], stack["api"], stack["models"]
    await api.post("/v1/me/addresses", json=LEKKI_ADDRESS, headers=bearer("customer"))
    models.steps = [
        tool_call(
            "get_parcel_quote",
            {
                "dropoff_address": "4 Herbert Macaulay Way, Yaba",
                "recipient_name": "Ngozi",
                "recipient_phone": "+2348055555555",
                "sender_phone": "+2348011111111",
                "size": "medium",
                "category": "clothing",
            },
            "call_quote",
        ),
        lambda msgs: tool_call(
            "book_parcel", {"quote_id": last_tool_data(msgs)["data"]["quote_id"]}, "call_book"
        ),
        lambda msgs: tool_call("open_screen", {"screen": "order"}, "call_open"),
        lambda msgs: __import__("langchain_core.messages", fromlist=["AIMessage"]).AIMessage(
            content="Booked!"
        ),
    ]
    body = await chat(client, "Send this dress to Ngozi in Yaba")
    assert body["status"] == "approval_required" and body["approval"]["tool"] == "book_parcel"
    preview = body["approval"]["preview"]
    assert preview["title"].startswith("Book a medium package delivery for ₦")
    quote_card = next(c for c in body["cards"] if c["type"] == "parcel_quote")["quote"]
    assert (
        quote_card["to"].startswith("4 Herbert Macaulay Way, Yaba (Ngozi")
        and quote_card["total"] == preview["parcel"]["total"]
    )

    done = (
        await client.post(
            f"/v1/chat/{body['thread_id']}/approval",
            json={"approved": True, "tool_call_id": body["approval"]["tool_call_id"]},
            headers=bearer("customer"),
        )
    ).json()
    assert done["reply"] == "Booked!"
    link = next(c for c in done["cards"] if c["type"] == "payment_link")
    nav = next(c for c in done["cards"] if c["type"] == "navigate")
    assert nav["params"]["order_id"] == link["order_id"]
    order = (await api.get(f"/v1/orders/{link['order_id']}", headers=bearer("customer"))).json()
    assert (
        order["vertical"] == "parcel"
        and order["channel"] == "ai_agent"
        and order["status"] == "pending_payment"
    )
    assert order["parcel"]["dropoff"]["name"] == "Ngozi" and order["parcel"]["size"] == "medium"


# ------------------------------------------------------------------------------------------- how to pay
HOW_ORDERS_ARE_PAID = {
    "en": "Orders are paid by card, bank transfer or USSD on a secure payment page. Yummy Chops starts your order as soon "
    "as the payment is verified.",
    "pcm": "You go pay for your order with card, bank transfer or USSD for one secure payment page. Once the payment "
    "land, we go start your order.",
}
THE_BUYER_PAYS = {
    "en": "Ask your buyer to pay you directly: the rider only carries the package. You pay for the delivery by card, bank "
    "transfer or USSD on a secure payment page.",
    "pcm": "Make your buyer pay you directly: na only the package rider dey carry. You go pay for the delivery with card, "
    "bank transfer or USSD for one secure payment page.",
}


async def first_step(message: str, agent: str = "customer", *, tools: set[str] | None = None) -> AIMessage:
    """What the rule-based mode does with a message: its answer, or the tool it calls first. With the tools that a customer
    is given, or with those of somebody else."""
    if tools is None:
        customer = Caller(uid="c", roles=frozenset({"customer"}))
        tools = {t.name for t in build_registry().available(list(AGENTS[agent].tools), customer)}
    model = OfflineModels().for_tools([{"function": {"name": name}} for name in tools])
    return await model.ainvoke([HumanMessage(content=message)])


@pytest.mark.parametrize(
    ("message", "lang"),
    [
        ("How can I pay?", "en"),
        ("What are the payment methods?", "en"),
        ("Do you take bank transfer?", "en"),
        ("Send me your account number", "en"),
        ("Can I pay on delivery?", "en"),
        ("Do you accept cash?", "en"),
        ("Can I pay the rider when he gets here?", "en"),
        ("How much is in my wallet?", "en"),
        ("open my wallet", "en"),
        ("How do I top up with 5k?", "en"),
        ("I haven't paid yet, how do I pay?", "en"),
        ("Good morning, can I pay with cash?", "en"),
        ("Can I pay on delivery for a waybill to Abuja?", "en"),
        ("Abeg I wan top up my wallet", "pcm"),
        ("Una dey do pay on delivery?", "pcm"),
        ("How far, una dey collect cash?", "pcm"),
        ("I fit pay when e reach?", "pcm"),
        ("How I go pay?", "pcm"),
        ("Una get POS?", "pcm"),
        ("Abeg na payment before delivery?", "pcm"),
    ],
)
async def test_offline_gudy_says_how_orders_are_paid(message, lang):
    for agent in ("customer", "support", "payment", "delivery", "growth"):
        said = await first_step(message, agent)
        assert said.content == HOW_ORDERS_ARE_PAID[lang] and not said.tool_calls, agent


@pytest.mark.parametrize(
    ("message", "answer"),
    [
        (
            "Will my refund go to my wallet?",
            "Refunds go back the way you paid. How fast depends on your bank: it can take up to 10 working days.",
        ),
        (
            "Abeg I fit collect my refund for cash?",
            "Refund dey go back the way you take pay. E depend on your bank: e fit take up to 10 working days.",
        ),
    ],
)
async def test_offline_gudy_says_where_a_refund_goes(message, answer):
    said = await first_step(message)
    assert said.content == answer and not said.tool_calls


@pytest.mark.parametrize(
    ("message", "tool", "args"),
    [
        ("Can the rider collect cash from my buyer?", "open_screen", {"screen": "parcel"}),
        ("Can the rider collect my money for me?", "open_screen", {"screen": "parcel"}),
        ("How much do I pay to send a package to Yaba?", "open_screen", {"screen": "parcel"}),
        ("My customer wants to pay on delivery", "open_screen", {"screen": "parcel"}),
        ("Send this to Abuja and collect the money from my buyer", "open_screen", {"screen": "parcel"}),
        ("I sell online, can you deliver for me?", "open_screen", {"screen": "parcel"}),
        ("Can I pay with my points?", "get_rewards", {}),
        ("How do I pay for Plus membership?", "get_plus_membership", {}),
        (
            "I have 5k cash, find me food for two",
            "plan_meal_within_budget",
            {"budget_naira": 5_000, "party_size": 2},
        ),
    ],
)
async def test_offline_gudy_knows_a_seller_points_plus_and_a_budget_from_how_to_pay(message, tool, args):
    said = await first_step(message)
    assert [(c["name"], c["args"]) for c in said.tool_calls] == [(tool, args)]


@pytest.mark.parametrize(
    ("message", "tool"),
    [
        ("I paid but my order is not confirmed, can I pay again?", "get_order_status"),
        ("I was charged twice, can I pay with another card?", "get_order_status"),
        ("I paid for order 55ZPQV but it is not confirmed", "get_order_status"),
        ("I don pay but una never confirm am, how I go pay again?", "get_order_status"),
        ("Payment failed but I was debited", "get_order_status"),
        ("I was charged twice", "get_order_status"),
        ("Abeg una debit me two times", "get_order_status"),
        ("There is a double charge on my card", "get_order_status"),
        ("I paid for my package but it is not confirmed", "get_order_status"),
        ("When is my money coming back?", "get_order_status"),
        ("Una don refund me?", "get_order_status"),
        ("My money never come back", "get_order_status"),
        ("I wan collect my money back", "get_support_contacts"),
        # How refunds go, and that Yummy can send our team what was wrong (test_requests.py).
        ("How do I collect my money back? I want a refund", "search_help_articles"),
        # How that order stands, with the button to say that it never came.
        ("The food never came, I want to collect my money", "get_order_status"),
        ("I want to collect my payment back, the food never came", "get_order_status"),
        # What its refund waits for, and the page where the account goes (test_refunds.py).
        ("Where do I enter my account number for the refund?", "get_order_status"),
        ("Which account number do you need for my refund?", "get_order_status"),
    ],
)
async def test_offline_gudy_does_not_ask_for_a_second_payment(message, tool):
    """Paying is not the answer for somebody who has paid already, or who waits for a refund."""
    agent = keyword_route(message, Caller(uid="c", roles=frozenset({"customer"}))).agent
    said = await first_step(message, agent)
    assert [c["name"] for c in said.tool_calls] == [tool]


async def test_offline_gudy_answers_questions_about_paying_in_the_chat(offline_stack):
    client = offline_stack["client"]
    asked = await chat(client, "Can I pay on delivery?")
    assert asked["status"] == "completed" and asked["cards"] == []
    assert asked["reply"] == HOW_ORDERS_ARE_PAID["en"]

    # The money for what is in a package is between the seller and the buyer; the button opens Package Delivery.
    for message, lang in (
        ("I sell online. Can the rider collect cash from my buyer?", "en"),
        ("Abeg make rider collect payment from my customer", "pcm"),
    ):
        seller = await chat(client, message)
        nav = next(c for c in seller["cards"] if c["type"] == "navigate")
        assert nav["screen"] == "parcel" and seller["reply"] == THE_BUYER_PAYS[lang]

    invocations = await offline_stack["store"].recent_invocations()
    assert {i["tool"] for i in invocations} == {"open_screen"}


@pytest.mark.parametrize(
    ("message", "tool", "args"),
    [
        ("I sent a complaint yesterday, any news?", "get_my_requests", {}),
        ("Nobody has replied me", "get_my_requests", {}),
        ("They brought the wrong soup", "list_my_orders", {"limit": 20}),
        ("My friend hasn't paid", "get_group_orders", {}),
        ("Add my friend to the order", "get_group_orders", {}),
        ("My promo code is not working", "get_support_contacts", {}),
        ("The food made me sick", "list_my_orders", {"limit": 20}),
        ("I think I got food poisoning", "list_my_orders", {"limit": 20}),
        ("There is hair in my rice", "list_my_orders", {"limit": 20}),
        ("I found a stone in my food", "list_my_orders", {"limit": 20}),
        ("The package was opened", "list_my_orders", {"limit": 20}),
        ("My package was stolen", "get_order_status", {}),
        ("Somebody stole my food", "get_order_status", {}),
        ("Can I send a glass in my package?", "open_screen", {"screen": "parcel"}),
        ("I have a headache", "open_screen", {"screen": "pharmacy"}),
        ("I need a receipt", "open_screen", {"screen": "orders"}),
        ("I paid for the goods, send a rider to pick my package", "open_screen", {"screen": "parcel"}),
        ("Change my phone number", "open_screen", {"screen": "profile"}),
        ("Delete my account", "open_screen", {"screen": "profile"}),
        ("I'm allergic to eggs", "open_screen", {"screen": "profile"}),
        ("I'm allergic to eggs, find me some rice", "open_screen", {"screen": "profile"}),
        (
            "Which supermarkets are open?",
            "find_nearby_restaurants",
            {"service": "grocery", "sort_by": "closest"},
        ),
        (
            "Which pharmacies are open?",
            "find_nearby_restaurants",
            {"service": "pharmacy", "sort_by": "closest"},
        ),
    ],
)
async def test_offline_gudy_knows_the_way_for_everyday_messages(message, tool, args):
    """Each of them ended in "I didn't quite get that", in a search for eggs or in a page to buy food from."""
    agent = keyword_route(message, Caller(uid="c", roles=frozenset({"customer"}))).agent
    said = await first_step(message, agent)
    assert [(c["name"], c["args"]) for c in said.tool_calls] == [(tool, args)]


def test_offline_gudy_says_what_allergies_in_the_profile_are_for():
    from gudmeal_agents.offline import render

    shown = {"shown_button": "Open my profile"}
    said = render("open_screen", shown, "en", "I'm allergic to eggs")
    assert "whatever I order for you is then checked against them" in said
    assert render("open_screen", shown, "en", "change my name") == "Tap the button below."


async def at_the_payment_page(api, key: str) -> tuple[dict, str]:
    """An order whose customer has opened the payment page, and the number of that payment."""
    lines = [{"item_id": "sh-spf50", "quantity": 1}]
    asked = {"restaurant_id": "b-shea-harbour", "lines": lines, "delivery_address": LEKKI_ADDRESS}
    quote = (await api.post("/v1/quotes", json=asked, headers=bearer("customer"))).json()
    once = {**bearer("customer"), "Idempotency-Key": f"test-order-{key}"}
    order = (await api.post("/v1/orders", json={"quote_id": quote["id"]}, headers=once)).json()
    once = {**bearer("customer"), "Idempotency-Key": f"test-checkout-{key}"}
    r = await api.post(f"/v1/orders/{order['id']}/checkout", json={}, headers=once)
    assert r.status_code == 200, r.text
    return order, r.json()["reference"]


@pytest.mark.parametrize(
    "message",
    [
        "I was debited but my order is not confirmed, can I pay again?",
        "I don pay but una never confirm am, how I go pay again?",
    ],
)
async def test_offline_gudy_checks_the_payment_of_the_new_order_not_an_old_one(offline_stack, message):
    """They heard "Refunded" about an earlier order, and would have paid once more."""
    client, api = offline_stack["client"], offline_stack["api"]
    old, reference = await at_the_payment_page(api, "old-order-1")
    await api.post(f"/v1/dev/sandbox-checkout/{reference}/complete?outcome=success")
    await api.post(f"/v1/orders/{old['id']}/cancel", json={}, headers=bearer("customer"))
    new, reference = await at_the_payment_page(api, "new-order-1")

    waiting = (await chat(client, message))["reply"]
    assert ("pay again" in waiting) and ("never confirm" in waiting or "not confirmed yet" in waiting)
    assert old["short_code"] not in waiting
    # The bank's money has reached the provider, whose message to us got lost: asking Yummy is enough.
    offline_stack["container"].sandbox.charges[reference].status = "success"
    confirmed = (await chat(client, message))["reply"]
    assert "Your payment is confirmed" in confirmed or "Your payment don enter" in confirmed
    now = (await api.get(f"/v1/orders/{new['id']}", headers=bearer("customer"))).json()
    assert now["status"] == "submitted_to_restaurant"


async def test_offline_gudy_gives_no_hour_for_a_refund(offline_stack):
    """The hour the food was expected read as the hour the money comes."""
    client, api = offline_stack["client"], offline_stack["api"]
    order, reference = await at_the_payment_page(api, "refund-1")
    await api.post(f"/v1/dev/sandbox-checkout/{reference}/complete?outcome=success")
    await api.post(f"/v1/orders/{order['id']}/cancel", json={}, headers=bearer("customer"))
    said = (await chat(client, "Where is my refund?"))["reply"]
    assert order["short_code"] in said and "up to 10 working days" in said
    assert "Expected around" not in said


async def test_offline_gudy_quotes_waybill_routes_and_tracks_a_waybill(offline_stack):
    client, api = offline_stack["client"], offline_stack["api"]
    routes = await chat(client, "Can you send a package to Abuja?")
    assert "Abuja: from ₦" in routes["reply"] and "collect at Partner terminal, Utako" in routes["reply"]
    card = next(c for c in routes["cards"] if c["type"] == "waybill_options")
    assert card["screen"] == "waybill" and [d["to"] for d in card["destinations"]] == ["Abuja"]
    all_routes = await chat(client, "I want to send something interstate")
    assert "Enugu" in all_routes["reply"] and "Port Harcourt" in all_routes["reply"]

    none = await chat(client, "where is my waybill?")
    assert "don't have any waybills" in none["reply"]

    sender = {**LEKKI_ADDRESS, "name": "Ada", "phone": "+2348011111111"}
    sender.pop("label")
    q = await api.post(
        "/v1/waybills/quotes",
        json={
            "origin_city": "lagos",
            "destination_city": "abuja",
            "first_mile": "pickup",
            "last_mile": "collect",
            "sender": sender,
            "recipient": {"name": "Musa Bello", "phone": "+2348077777777"},
            "size": "small",
            "weight_kg": 1,
        },
        headers=bearer("customer"),
    )
    assert q.status_code == 201, q.text
    order = await api.post(
        "/v1/waybills",
        json={"quote_id": q.json()["id"]},
        headers={**bearer("customer"), "Idempotency-Key": "test-waybill-1"},
    )
    pay = await api.post(
        f"/v1/orders/{order.json()['id']}/checkout",
        json={},
        headers={**bearer("customer"), "Idempotency-Key": "test-waybill-pay-1"},
    )
    await api.post(f"/v1/dev/sandbox-checkout/{pay.json()['reference']}/complete?outcome=success")
    code = order.json()["waybill"]["tracking_code"]

    tracked = await chat(client, f"track {code.lower()}")
    assert f"Waybill {code} (Lagos to Abuja): Rider pickup booked. Expected " in tracked["reply"]
    assert "Collect it at Partner terminal, Utako" in tracked["reply"]
    latest = await chat(client, "where is my waybill?")
    assert code in latest["reply"]
    totals = await chat(client, "How much have I spent on Yummy Chops?")
    assert "Interstate waybill: 1 order," in totals["reply"]
    asked = (await chat(client, "cancel my waybill"))["approval"]["preview"]
    assert asked["title"].startswith("Cancel waybill ") and asked["title"].endswith(" to Abuja?")
    assert asked["message"] == "Free until a rider takes your package."


def test_offline_waybill_reply_drops_the_eta_once_delivered():
    from gudmeal_agents.offline import render

    data = {
        "tracking_code": "GMW23456789",
        "route": "Lagos to Abuja",
        "status": "Delivered",
        "expected": "Tue 17 Nov",
        "delivered": True,
    }
    assert render("track_waybill", data, "en") == "Waybill GMW23456789 (Lagos to Abuja): Delivered."


async def test_yummy_says_interstate_waybills_are_coming_soon_while_every_route_is_sample_data():
    """Online, until real hubs and carriers are saved, the API books no interstate route: Yummy must not quote
    sample prices and open a booking screen that says "coming soon"."""
    from gudmeal_agents.identity import Caller
    from gudmeal_agents.offline import render
    from gudmeal_agents.tools.registry import ToolContext
    from gudmeal_agents.tools.services import WaybillOptionsArgs, get_waybill_options

    class Api:
        def __init__(self, bookable: bool | None) -> None:
            self.bookable = bookable

        async def get(self, path: str, **params: Any) -> dict[str, Any]:
            assert path == "/v1/waybill/destinations" and params == {"origin": "lagos"}
            route = {
                "city": "abuja",
                "name": "Abuja",
                "door_delivery": False,
                "transit_days": [2, 3],
                "from_kobo": 450_000,
                "collection_hubs": [{"name": "Partner terminal, Utako"}],
            }
            data = {"origin": {"id": "lagos", "name": "Lagos", "home_pickup": True}, "destinations": [route]}
            return data if self.bookable is None else {**data, "bookable": self.bookable}

    def ctx(bookable: bool | None) -> ToolContext:
        return ToolContext(
            api=Api(bookable),  # type: ignore[arg-type]
            caller=Caller(uid="c", roles=frozenset({"customer"})),
            thread_id="t_unit",
            tool_call_id="call_unit",
            artifacts={},
            now=datetime.now(UTC),
        )

    closed = await get_waybill_options(WaybillOptionsArgs(destination="Abuja"), ctx(False))
    assert closed.card is None and closed.data["available"] is False
    assert closed.data["message"].startswith("Interstate waybills are coming soon")
    assert render("get_waybill_options", closed.data, "en") == closed.data["message"]

    for bookable in (True, None):  # None: an API from before the flag, which booked every route it listed
        open_ = await get_waybill_options(WaybillOptionsArgs(destination="Abuja"), ctx(bookable))
        assert open_.card is not None and open_.card["screen"] == "waybill"
        assert [d["to"] for d in open_.data["destinations"]] == ["Abuja"]


async def join_plus(api) -> None:
    r = await api.post(
        "/v1/plus/subscribe", json={}, headers={**bearer("customer"), "Idempotency-Key": "gudy-plus-1"}
    )
    assert r.status_code == 201, r.text
    reference = r.json()["payment"]["reference"]
    await api.post(f"/v1/dev/sandbox-checkout/{reference}/complete?outcome=success")


async def test_the_model_is_told_that_plus_is_renewed_by_paying_again(stack):
    await join_plus(stack["api"])
    stack["models"].steps = [
        tool_call("get_plus_membership", {}, "call_plus"),
        lambda msgs: AIMessage(content=json.dumps(last_tool_data(msgs)["data"])),
    ]
    told = json.loads((await chat(stack["client"], "will my Plus renew?"))["reply"])
    assert told["member"] is True and told["price"] == "₦1,500 for 30 days (VAT included)"
    assert told["can_renew_now"] is False  # the Plus screen takes it in the last week
    assert "Nothing is charged by itself" in told["note"] and "renew by paying again" in told["note"]


async def test_offline_gudy_explains_plus_points_referrals_and_group_orders(offline_stack):
    client, api = offline_stack["client"], offline_stack["api"]
    pitch = await chat(client, "Is Yummy Chops Plus worth it? Am I a member?")
    assert "Yummy Chops Plus costs ₦1,500 for 30 days (VAT included)." in pitch["reply"]
    assert "You pay by card, bank transfer or USSD" in pitch["reply"]
    assert "Free delivery on restaurant and shop orders of ₦3,000 or more" in pitch["reply"]
    assert next(c for c in pitch["cards"] if c["type"] == "plus")["member"] is False

    await join_plus(api)
    member = await chat(client, "my plus membership")
    assert "You're a Yummy Chops Plus member until" in member["reply"]
    assert "To renew, you pay again by card, bank transfer or USSD." in member["reply"]
    pidgin = await chat(client, "abeg I fit renew my plus membership from my wallet?")
    assert "To renew, you go pay again with card, bank transfer or USSD." in pidgin["reply"]

    points = await chat(client, "How many points do I have?")
    assert "You have 0 Yummy points (worth ₦0)" in points["reply"]
    assert "Your referral code is ADA" in points["reply"] and "500 more points" in points["reply"]
    pidgin = await chat(client, "abeg wetin be my referral code?")
    assert "Your referral code na ADA" in pidgin["reply"]

    none = await chat(client, "I want to do a group order with my friends")
    assert "not in any group orders" in none["reply"]
    from conftest import LEKKI_ADDRESS

    g = await api.post(
        "/v1/group-orders",
        json={"restaurant_id": "r-jollof-junction", "delivery_address": LEKKI_ADDRESS},
        headers=bearer("customer"),
    )
    assert g.status_code == 201, g.text
    groups = await chat(client, "show my group orders")
    assert f"Jollof Junction: collecting everyone's orders, code {g.json()['code']}" in groups["reply"]
    assert (
        next(c for c in groups["cards"] if c["type"] == "group_orders")["groups"][0]["you_are_host"] is True
    )


async def test_offline_gudy_finds_shop_products_and_opens_the_new_services(offline_stack):
    """Shop & Groceries, Pharmacy and Buy Foodstuff (ADR-0018, ADR-0025)."""
    client = offline_stack["client"]
    para = await chat(client, "I need paracetamol")
    assert "Paracetamol 500 mg tablets" in para["reply"] and "₦300" in para["reply"]
    garri = await chat(client, "abeg I wan buy garri")
    assert "Ijebu garri" in garri["reply"]
    milk = await chat(client, "do you have milk?")
    assert "milk" in milk["reply"].lower() and "₦" in milk["reply"]

    # Words that name a whole service open it instead of searching for the word.
    for message, screen in (
        ("I want to buy groceries", "grocery"),
        ("do you sell medicine?", "pharmacy"),
        ("open market", "market"),
        ("take me to the pharmacy", "pharmacy"),
    ):
        reply = await chat(client, message)
        nav = next(c for c in reply["cards"] if c["type"] == "navigate")
        assert nav["screen"] == screen, message
