"""Yummy, the ten findings of the audit of 24 December 2026 (E1-E10)."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AIMessage

from conftest import LEKKI_ADDRESS, bearer, last_tool_data, tool_call
from gudmeal_agents import offline
from gudmeal_agents.agents import BASE_RULES, RouteDecision
from gudmeal_agents.api_client import ApiError
from gudmeal_agents.guardrails import check_input
from gudmeal_agents.offline import food_needs, render
from gudmeal_agents.tools.customer import lagos_time
from gudmeal_agents.tools.registry import RateLimiter

ENUGU = {
    "label": "Independence Layout",
    "line1": "12 Bisalla Road",
    "area": "Independence Layout",
    "city": "Enugu",
    "state": "Enugu",
    "location": {"lat": 6.4473, "lng": 7.5214},
}
#: What the website and the app send while the customer has only chosen an area on Home.
AREA_ONLY = {
    "label": "Lekki Phase 1",
    "line1": "Lekki Phase 1, Lagos",
    "area": "Lekki Phase 1",
    "city": "Lagos",
    "state": "Lagos",
    "location": {"lat": 6.4478, "lng": 3.4723},
}


async def say(
    stack, text: str, *, who: str = "customer", address: Any = None, thread: str | None = None
) -> dict:
    body = {"message": text, "delivery_address": address, "thread_id": thread}
    r = await stack["client"].post("/v1/chat", json=body, headers=bearer(who))
    assert r.status_code == 200, r.text
    return r.json()


async def use(
    stack, *calls: tuple[str, dict], who: str = "customer", address: Any = None, thread=None
) -> list[dict]:
    """Runs these tools in one turn, one after the other, and returns what each answered."""
    seen: list[dict] = []

    def step(name: str | None, args: dict | None, i: int):
        def run(messages):
            if i:
                seen.append(last_tool_data(messages))
            return tool_call(name, args, f"call-{len(seen)}-{name}") if name else AIMessage(content="Done.")

        return run

    stack["models"].steps = [step(name, args, i) for i, (name, args) in enumerate(calls)]
    stack["models"].steps.append(step(None, None, len(calls)))
    body = await say(stack, "hello", who=who, address=address, thread=thread)
    use.thread = body["thread_id"]
    return seen


async def a_dish(stack, *, city: str = "Lagos", having: str | None = None) -> Any:
    """A dish that needs no choices, at a restaurant in this city."""
    repos = stack["container"].repos
    shops = {
        r.menu_id
        for r in await repos.restaurants.find()
        if r.city.lower() == city.lower() and r.vertical == "food"
    }
    for item in await repos.items.find():
        if item.restaurant_id in shops and not item.option_group_ids and item.price_kobo >= 300_000:
            if having is None or having in item.allergens:
                return item
    raise AssertionError("no such dish")


def draft(item) -> tuple[str, dict]:
    return "create_order_draft", {"restaurant_id": item.restaurant_id, "items": [{"item_id": item.id}]}


# --- E1: a delivery needs a street and a number to call -------------------------------------------------------------
async def test_an_order_never_goes_to_just_an_area(stack):
    item = await a_dish(stack)
    [answer] = await use(stack, draft(item), address=AREA_ONLY)
    assert answer["error"]["code"] == "no_exact_address"
    assert "Home address" in answer["error"]["message"]
    assert (await stack["api"].get("/v1/orders", headers=bearer("customer"))).json() == []

    # Saved meanwhile: the order goes there, even if this message still came with the area.
    await stack["api"].post("/v1/me/addresses", json=LEKKI_ADDRESS, headers=bearer("customer"))
    [answer] = await use(stack, draft(item), address=AREA_ONLY)
    order = (
        await stack["api"].get(f"/v1/orders/{answer['data']['order_id']}", headers=bearer("customer"))
    ).json()
    assert order["delivery_address"]["line1"] == LEKKI_ADDRESS["line1"]


async def test_the_number_on_a_saved_address_goes_with_the_order(stack):
    """A customer who signed in with Google has no number on the account: the order was refused."""
    item = await a_dish(stack)
    pinned = {**LEKKI_ADDRESS, "label": "Work", "line1": "18 Admiralty Way"}
    [answer] = await use(stack, draft(item), who="customer3", address=pinned)
    assert answer["error"]["code"] == "phone_needed" and "Home address" in answer["error"]["message"]

    saved = {**LEKKI_ADDRESS, "contact_phone": "+2348031234567"}
    await stack["api"].post("/v1/me/addresses", json=saved, headers=bearer("customer3"))
    [first, again] = await use(stack, draft(item), ("get_order_status", {}), who="customer3", address=pinned)
    order_id = first["data"]["order_id"]
    order = (await stack["api"].get(f"/v1/orders/{order_id}", headers=bearer("customer3"))).json()
    assert order["delivery_address"]["line1"] == "18 Admiralty Way"
    assert order["delivery_address"]["contact_phone"] == "+2348031234567"
    assert again["data"]["order_id"] == order_id


async def test_who_collects_an_order_is_called_at_the_number_on_file_and_can_use_a_voucher(stack):
    """Only a delivery had a number, with its address, so a code for new customers was refused without a way on."""
    item = await a_dish(stack)
    name, args = draft(item)
    collected = name, {**args, "fulfillment": "pickup", "voucher_code": "WELCOME500"}
    [answer] = await use(stack, collected, who="customer3")
    assert answer["error"]["code"] == "voucher_invalid" and "phone number" in answer["error"]["message"]

    for label, phone in (("Work", None), ("Home", "+2348031234567")):
        at = {**LEKKI_ADDRESS, "label": label, "contact_phone": phone}
        await stack["api"].post("/v1/me/addresses", json=at, headers=bearer("customer3"))
    [made] = await use(stack, collected, who="customer3")
    order = await stack["container"].repos.orders.get(made["data"]["order_id"])
    assert order.customer_phone == "+2348031234567" and order.breakdown.voucher_code == "WELCOME500"


async def test_who_collects_an_order_is_called_at_their_own_number(stack):
    name, args = draft(await a_dish(stack))

    async def called_at(who: str, address: dict | None, **more: str) -> str | None:
        call = name, {**args, "fulfillment": "pickup", **more}
        [answer] = await use(stack, call, who=who, address=address)
        return (await stack["container"].repos.orders.get(answer["data"]["order_id"])).customer_phone

    # The number that came with the message is enough, also for a voucher: nothing has to be saved.
    assert await called_at("customer3", LEKKI_ADDRESS) is None
    at_mums = {**LEKKI_ADDRESS, "label": "Mum", "contact_phone": "+2348031234567"}
    assert await called_at("customer3", at_mums, voucher_code="WELCOME500") == "+2348031234567"
    # Who signed in with a number is called there, and not where the riders ring for an address of theirs.
    await stack["api"].post("/v1/me/addresses", json=at_mums, headers=bearer("customer"))
    for address in (None, at_mums):
        assert await called_at("customer", address) == "+2348030000001"


# --- E2: allergies and diets ----------------------------------------------------------------------------------------
async def test_what_a_dish_contains_is_told_and_an_allergy_is_never_ordered_past_the_customer(stack):
    api = stack["api"]
    await api.post("/v1/me/addresses", json=LEKKI_ADDRESS, headers=bearer("customer"))
    await api.patch("/v1/me/profile", json={"allergens": ["groundnuts"]}, headers=bearer("customer"))
    item = await a_dish(stack, having="peanuts")
    found, menu, made = await use(
        stack,
        ("search_food_items", {"query": item.name.split()[0], "service": "food"}),
        ("get_restaurant_menu", {"restaurant_id": item.restaurant_id}),
        draft(item),
    )
    [hit] = [i for i in found["data"]["items"] if i["item_id"] == item.id]
    assert hit["contains"] == ["peanuts"]
    [entry] = [i for s in menu["data"]["menu"] for i in s["items"] if i["item_id"] == item.id]
    assert entry["contains"] == ["peanuts"]
    warning = f"{item.name} may contain groundnuts"
    assert warning in made["data"]["allergy_warning"] and "allerg" in made["data"]["next_step"]

    # The approval is what the customer reads last, on every channel.
    stack["models"].steps = [
        tool_call("confirm_order", {"order_id": made["data"]["order_id"]}, "call-confirm")
    ]
    body = await say(stack, "go ahead", thread=use.thread)
    assert body["status"] == "approval_required" and warning in body["approval"]["preview"]["message"]


@pytest.mark.parametrize(
    ("text", "diets", "allergies"),
    [
        ("Dinner for two under 15k, I'm allergic to peanuts and milk", [], ["peanuts", "milk"]),
        ("I have ₦10,000 for lunch. My son has a groundnut allergy", [], ["groundnut"]),
        ("vegetarian dinner under ₦8,000 please", ["vegetarian"], []),
        ("halal food for 3, 20k, no shellfish or eggs", ["halal"], ["shellfish", "eggs"]),
        ("rice for 2 under 10k without crayfish", [], ["crayfish"]),
        ("I no dey chop fish, find me food 5k", [], ["fish"]),
        ("find me food for two, I have ₦10,000", [], []),
        ("food under 5k, no problem with time", [], []),
        ("no wahala, food for 5k", [], []),
        ("I don't eat much, 5k", [], []),
    ],
)
def test_the_rule_based_mode_reads_allergies_and_diets(text, diets, allergies):
    assert food_needs(text) == (diets, allergies)


async def test_the_rule_based_mode_plans_around_an_allergy_and_says_what_a_dish_contains(offline_stack):
    api, repos = offline_stack["api"], offline_stack["container"].repos
    await api.post("/v1/me/addresses", json=LEKKI_ADDRESS, headers=bearer("customer"))
    body = await say(offline_stack, "I have ₦20,000, find me suya for two. I'm allergic to groundnuts")
    names = " ".join(
        n for c in body["cards"] if c["type"] == "meal_plans" for p in c["plans"] for n in p["items"]
    )
    risky = [i.name for i in await repos.items.find() if "peanuts" in i.allergens]
    assert names and not any(name in names for name in risky)

    found = await say(offline_stack, "do you have kilishi?")
    assert "contains peanuts" in found["reply"]
    reply = render(
        "create_order_draft", {"allergy_warning": "Careful: Beef suya may contain groundnuts."}, "en"
    )
    assert "Beef suya may contain groundnuts" in reply


# --- E3: shops of the customer's own city ---------------------------------------------------------------------------
async def test_a_search_finds_what_can_reach_the_customer(stack):
    repos = stack["container"].repos
    city = {r.id: r.city.lower() for r in await repos.restaurants.find()}
    [there] = await use(stack, ("search_food_items", {"query": "rice"}), address=ENUGU)
    assert there["data"]["items"] and {city[i["restaurant_id"]] for i in there["data"]["items"]} == {"enugu"}

    # No place in the chat: the saved address counts, as for a meal plan. With neither, it still answers.
    [anywhere] = await use(stack, ("search_food_items", {"query": "rice"}), who="customer3")
    assert anywhere["data"]["items"]
    await stack["api"].post("/v1/me/addresses", json=ENUGU, headers=bearer("customer3"))
    [there] = await use(stack, ("search_food_items", {"query": "rice"}), who="customer3")
    assert {city[i["restaurant_id"]] for i in there["data"]["items"]} == {"enugu"}


# --- E4: one action uses one place of its limit ---------------------------------------------------------------------
async def test_an_approved_action_counts_once_and_a_declined_one_not_at_all(stack, monkeypatch):
    api, client = stack["api"], stack["client"]
    await api.post("/v1/me/addresses", json=LEKKI_ADDRESS, headers=bearer("customer"))
    used: list[str] = []
    check = RateLimiter.check

    def counted_check(self, key: str, per_minute: int, **kw: Any) -> None:
        check(self, key, per_minute, **kw)
        if kw.get("count", True):
            used.append(key)

    monkeypatch.setattr(RateLimiter, "check", counted_check)
    for approved, counted in ((False, 0), (True, 1)):
        stack["models"].steps = [
            tool_call("update_my_preferences", {"allergens": ["milk"]}, f"call-{approved}"),
            AIMessage(content="Done."),
        ]
        body = await say(stack, "remember I'm allergic to milk")
        await client.post(
            f"/v1/chat/{body['thread_id']}/approval",
            json={"approved": approved, "tool_call_id": f"call-{approved}"},
            headers=bearer("customer"),
        )
        assert used.count("cust-1:update_my_preferences") == counted


# --- E5 and E9: when, in Lagos --------------------------------------------------------------------------------------
def test_a_time_on_another_day_says_which_day():
    now = datetime(2026, 12, 24, 22, 30, tzinfo=UTC)  # 23:30 in Lagos
    assert lagos_time("2026-12-24T18:35:00Z", now) == "7:35 PM"
    assert lagos_time("2026-12-24T23:10:00Z", now) == "Fri 25 Dec, 12:10 AM"  # tomorrow already, in Lagos
    assert lagos_time("2026-12-02T08:05:00+00:00", now) == "Wed 2 Dec, 9:05 AM"
    assert lagos_time("2027-01-31T22:59:00Z", now) == "Sun 31 Jan 2027, 11:59 PM"
    assert lagos_time(None, now) is None


async def test_my_orders_are_listed_with_the_lagos_time(stack):
    item = await a_dish(stack)
    [made] = await use(stack, draft(item), address={**LEKKI_ADDRESS})
    order_id = made["data"]["order_id"]
    placed = datetime(2026, 12, 2, 23, 30, tzinfo=UTC)
    await stack["container"].repos.orders.update(order_id, {"created_at": placed})
    [mine] = await use(stack, ("list_my_orders", {}))
    assert mine["data"]["orders"][0]["placed"] == "Thu 3 Dec, 12:30 AM"


# --- E6: "my order" is the one on its way ---------------------------------------------------------------------------
async def test_my_order_is_the_one_on_its_way_not_an_old_one_of_this_chat(stack):
    api = stack["api"]
    item = await a_dish(stack)
    await use(stack, draft(item), address={**LEKKI_ADDRESS})
    thread = use.thread

    # Later the customer orders and pays in the app.
    body = {
        "restaurant_id": item.restaurant_id,
        "lines": [{"item_id": item.id, "quantity": 1}],
        "fulfillment": "pickup",
    }
    quote = (await api.post("/v1/quotes", json=body, headers=bearer("customer"))).json()
    keys = [{**bearer("customer"), "Idempotency-Key": f"audit-e6-{i}"} for i in range(2)]
    order = (await api.post("/v1/orders", json={"quote_id": quote["id"]}, headers=keys[0])).json()
    paid = (await api.post(f"/v1/orders/{order['id']}/checkout", json={}, headers=keys[1])).json()
    await api.post(f"/v1/dev/sandbox-checkout/{paid['reference']}/complete?outcome=success")

    status, where = await use(stack, ("get_order_status", {}), ("get_delivery_tracking", {}), thread=thread)
    assert status["data"]["order_id"] == where["data"]["order_id"] == order["id"]


# --- E7: yes, no and how to pay, in the rule-based mode ---------------------------------------------------------------
@pytest.mark.parametrize(
    ("answer", "asks"),
    [
        ("yes", True),
        ("oya, order it", True),
        ("pay now", True),
        ("yes, I'll pay with my card", True),
        ("can I pay on delivery?", False),
        ("ok, how can I pay?", False),
        ("ok, can I pay cash?", False),
        ("yes, cash on delivery", False),
        ("oya, I wan pay from my wallet", False),
        ("plan 1, can I pay the rider?", False),
        ("ok, can the rider collect money from my buyer?", False),
        ("biko cancel it", False),
        ("don't order it", False),
        ("no, order it later", False),
    ],
)
async def test_only_a_yes_goes_on_to_pay(offline_stack, answer, asks):
    await offline_stack["api"].post("/v1/me/addresses", json=LEKKI_ADDRESS, headers=bearer("customer"))
    plans = await say(offline_stack, "I have 15k, plan lunch for 3")
    body = await say(offline_stack, answer, thread=plans["thread_id"])
    ordered = body["status"] == "approval_required" or any(c["type"] == "order_draft" for c in body["cards"])
    assert ordered is asks, body


async def test_after_the_answer_on_paying_a_yes_goes_on_with_the_order(offline_stack):
    await offline_stack["api"].post("/v1/me/addresses", json=LEKKI_ADDRESS, headers=bearer("customer"))
    thread = (await say(offline_stack, "I have 15k, plan lunch for 3"))["thread_id"]
    asked = await say(offline_stack, "Can I pay cash when it arrives?", thread=thread)
    assert asked["status"] == "completed" and "card, bank transfer or USSD" in asked["reply"]
    body = await say(offline_stack, "ok, order it", thread=thread)
    assert body["status"] == "approval_required" and body["approval"]["tool"] == "confirm_order"


def test_plus_that_is_switched_off_is_not_offered():
    off = {
        "member": False,
        "available": False,
        "price": "₦1,500 every 30 days",
        "benefits": ["Free delivery"],
    }
    reply = render("get_plus_membership", off, "en")
    assert "₦1,500" not in reply and "isn't available" in reply


# --- E8: where a refund goes ----------------------------------------------------------------------------------------
async def test_the_refund_request_says_where_the_money_goes(stack):
    api = stack["api"]
    item = await a_dish(stack)
    [made] = await use(stack, draft(item), address={**LEKKI_ADDRESS})
    order_id = made["data"]["order_id"]
    key = {**bearer("customer"), "Idempotency-Key": "audit-e8-1"}
    paid = (await api.post(f"/v1/orders/{order_id}/checkout", json={}, headers=key)).json()
    await api.post(f"/v1/dev/sandbox-checkout/{paid['reference']}/complete?outcome=success")
    args = {"order_id": order_id, "reason": "The rice was missing"}
    stack["models"].routes = [RouteDecision(agent="support", intent="refund", confidence=1)]
    stack["models"].steps = [tool_call("request_refund_review", args, "call-refund")]
    body = await say(stack, "I want a refund, my rice was missing", thread=None)
    assert body["status"] == "approval_required", body
    assert body["approval"]["preview"]["message"] == (
        "Our team will review it. If it is approved, the money goes back the way you paid. "
        "They read: “The rice was missing”."
    )


# --- E10: a PIN however it is written -------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text",
    [
        "my pin is 1234",
        "PIN: 1234",
        "pin number 4321",
        "the otp na 123456",
        "cvv = 123",
        "1234 is my pin",
        "otp 12 34 56",
    ],
)
def test_a_pin_never_reaches_the_model_or_the_store(text):
    result = check_input(text, max_chars=500)
    assert not any(ch.isdigit() for ch in result.text) and "secret_removed" in result.warnings


@pytest.mark.parametrize(
    "text",
    [
        "drop a pin at 1004 Estate",
        "my pin location is 1004 Estate",
        "spin 1234",
        "deliver to 1234 Pinnacle Road",
    ],
)
def test_a_place_is_not_a_pin(text):
    assert check_input(text, max_chars=500).text == text


# --- What Yummy says it does ------------------------------------------------------------------------------------------
async def test_services_mention_interstate_only_while_it_can_be_booked(stack):
    [answer] = await use(stack, ("list_services", {}))
    [parcel] = [s for s in answer["data"]["services"] if s["service"] == "parcel"]
    open_now = (await stack["api"].get("/v1/config/public")).json()["waybills"]["bookable"]
    assert open_now is True and "interstate" in parcel["what_it_is"]


async def test_yummy_knows_what_is_switched_off(stack):
    """Until the licence is there, pharmacies wait (Command Centre → Config)."""
    [services] = await use(stack, ("list_services", {}))
    [pharmacy] = [s for s in services["data"]["services"] if s["service"] == "pharmacy"]
    assert pharmacy["available"] and "coming_soon" not in pharmacy

    await stack["container"].switches.set("pharmacies", False, "test")
    [services] = await use(stack, ("list_services", {}))
    [pharmacy] = [s for s in services["data"]["services"] if s["service"] == "pharmacy"]
    assert pharmacy["available"] is False and pharmacy["coming_soon"] == ["pharmacy"]
    said = render("list_services", services["data"], "en")
    assert "• Pharmacy" not in said and "Coming soon: pharmacies." in said

    # Whatever a model asks for them, it hears the same, and nobody gets a button to them.
    asked = (
        ("search_food_items", {"query": "paracetamol", "service": "pharmacy"}),
        ("search_restaurants", {"service": "pharmacy"}),
        ("find_nearby_restaurants", {"service": "pharmacy"}),
        ("open_screen", {"screen": "pharmacy"}),
    )
    for tool, args in asked:
        [answer] = await use(stack, (tool, args))
        told = dict(answer["data"])
        assert told.pop("coming_soon").startswith("Pharmacies are coming soon"), tool
        assert not any(told.values()), tool  # nothing to buy, no shop, no button
    [nothing] = await use(stack, ("search_food_items", {"query": "paracetamol"}))
    assert nothing["data"]["items"] == [] and "coming soon" in nothing["data"]["if_it_is_a_medicine"]
    [food] = await use(stack, ("search_food_items", {"query": "jollof"}))
    assert food["data"]["items"] and "if_it_is_a_medicine" not in food["data"]


async def test_who_needs_a_medicine_before_the_pharmacies_are_open(offline_stack):
    assert "Paracetamol" in (await say(offline_stack, "I need paracetamol"))["reply"]
    await offline_stack["container"].switches.set("pharmacies", False, "test")
    asked = (
        "I need paracetamol",
        "do you sell medicine?",
        "take me to the pharmacy",
        "Which pharmacies are open?",
        "I have a headache",
    )
    for message in asked:
        said = await say(offline_stack, message)
        assert said["reply"].endswith(offline.say("pharmacy_soon", "en")), message
        assert said["cards"] == [] and "₦" not in said["reply"], message
    said = await say(offline_stack, "Abeg I need paracetamol")
    assert said["reply"].endswith(offline.say("pharmacy_soon", "pcm"))
    [shown] = (await say(offline_stack, "What services do you offer?"))["cards"]
    assert "pharmacy" not in [s["id"] for s in shown["services"]] and len(shown["services"]) == 5


def test_no_fixed_text_offers_a_pharmacy():
    """The greeting, "I didn't quite get that" and all others are the same on the day before they open."""
    texts = {key: " ".join(text.values()).lower() for key, text in offline.T.items()}
    assert [key for key, words in texts.items() if re.search("pharmac|medicine", words)] == ["pharmacy_soon"]
    assert "list_services says which services are open" in " ".join(BASE_RULES.split())


async def test_the_help_article_on_fees_says_what_the_settings_charge(stack):
    """The rates were typed into the article: changing them in the Command Centre left Yummy telling the old ones."""
    from gudmeal_agents.tools.operations import HelpArgs, search_help_articles

    container = stack["container"]
    pricing = await container.repos.get_pricing_config()
    await container.repos.save_pricing_config(
        pricing.model_copy(update={"service_fee_bps": 400, "vat_bps": 0})
    )

    class Api:
        def __init__(self, answers: bool) -> None:
            self.answers = answers

        async def get(self, path: str, **params: Any) -> Any:
            if not self.answers:
                raise ApiError(503, "unavailable", "Try again")
            return (await stack["api"].get(path)).json()

    def ctx(answers: bool) -> Any:
        return SimpleNamespace(api=Api(answers))

    for answers in (True, False):
        out = await search_help_articles(HelpArgs(query="how are service fees calculated"), ctx(answers))
        [fees] = [a for a in out.data["articles"] if a["id"] == "fees"]
        assert (
            "5%" not in fees["body"]
            and "7.5%" not in fees["body"]
            and fees["body"].startswith("Delivery fees depend")
        )
        assert ("A 4% service fee" in fees["body"]) is answers  # without the settings: no numbers at all
