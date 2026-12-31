"""What Yummy says about shops (ADR-0043, ADR-0044): one that paused is "not taking orders right now" and never "closed", what is
sold out is never offered, "Only 3 left" is said when the shop counts, and favourites and "the same again" work. Also
without a model."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from gudmeal_api.domain.hours import OpeningHours

from conftest import LEKKI_ADDRESS, bearer
from gudmeal_agents.agents import AGENTS, keyword_route
from gudmeal_agents.api_client import ApiError, GudMealApi
from gudmeal_agents.identity import Caller
from gudmeal_agents.offline import render
from gudmeal_agents.tools.customer import LAGOS, _few, lagos_time, not_now
from test_gudy import first_step
from test_reliable_orders import JOLLOF, OFADA, SHOP, ask, chat, placed, why_not
from test_sold_out import CHAPMAN

ADA = Caller(uid="cust-1", roles=frozenset({"customer"}))
HERE, NAME = "r-jollof-junction", "Jollof Junction"
PAUSED = "Not taking orders right now"


# --------------------------------------------------------------------------------------------------- helpers
async def does(stack, method: str, path: str, body: Any = None, who: str = "customer") -> Any:
    r = await stack["api"].request(method, path, json=body, headers=bearer(who))
    assert r.status_code < 300, r.text
    return r.json()


async def card(stack, shop_id: str = HERE) -> dict[str, Any]:
    """The shop as customers see it."""
    return (await does(stack, "GET", f"/v1/restaurants/{shop_id}"))["restaurant"]


async def pause(stack, minutes: int | None = 30) -> dict[str, Any]:
    """The shop takes no orders for a while, or until it goes on by itself."""
    body = {"accepting": False, **({"minutes": minutes} if minutes else {})}
    await does(stack, "PUT", f"{SHOP}/accepting", body, "owner")
    return await card(stack)


async def close(stack, shop_id: str = HERE) -> dict[str, Any]:
    """Outside its hours: it opens in an hour or two, for an hour."""
    opens = datetime.now(LAGOS) + timedelta(hours=2)
    hours = OpeningHours.every_day(f"{opens:%H}:00", f"{opens + timedelta(hours=1):%H}:00")
    await stack["container"].repos.restaurants.update(shop_id, {"opening_hours": hours.model_dump()})
    return await card(stack, shop_id)


async def sold_out(stack, item_id: str, until: str = "today") -> dict[str, Any]:
    body = {"available": False, "until": until}
    return await does(stack, "PATCH", f"{SHOP}/items/{item_id}/availability", body, "owner")


async def left(stack, item_id: str, how_many: int) -> None:
    await does(stack, "PUT", f"{SHOP}/items/{item_id}/stock", {"left": how_many}, "owner")


async def at_home(stack) -> None:
    await does(stack, "POST", "/v1/me/addresses", LEKKI_ADDRESS)


async def likes(stack, *shop_ids: str) -> None:
    for shop_id in shop_ids:
        await does(stack, "PUT", f"/v1/me/favourites/{shop_id}", {"favourite": True})


def rows(data: dict[str, Any], shop_id: str = HERE) -> list[dict[str, Any]]:
    """The rows about this shop, whichever tool answered."""
    listed = next((data[k] for k in ("restaurants", "comparison", "items") if k in data), [data])
    return [r for r in listed if r["restaurant_id"] == shop_id]


SHOP_TOOLS = (
    ("search_restaurants", {"query": NAME}),
    ("search_restaurants", {"query": NAME, "service": "all", "open_now": False}),
    ("find_nearby_restaurants", {"query": NAME}),
    ("compare_delivery_times", {"restaurants": [NAME, "Suya Lane"]}),
    ("search_food_items", {"query": "ofada"}),
    ("get_restaurant_menu", {"restaurant_id": HERE}),
)


# --------------------------------------------------------------------------------------------- with a model
async def test_a_shop_that_paused_is_never_called_closed(stack):
    await at_home(stack)
    back = lagos_time((await pause(stack))["paused_until"])
    for tool, args in SHOP_TOOLS:
        body, [said] = await ask(stack, tool, args)
        found = rows(said["data"])
        assert found, tool
        for row in found:
            assert row["no_orders_now"].startswith(f"{PAUSED}, back ") and back in row["no_orders_now"], tool
            assert "is_open" not in row
        assert "closed" not in json.dumps(said["data"]).lower(), tool
        for shown in (c for c in body["cards"] if c["type"] == "restaurants"):
            # Nobody knows how long a delivery takes from a shop that takes no orders.
            assert [r["eta_minutes"] for r in shown["items"] if r["restaurant_id"] == HERE] == [None], tool

    # Without an end nobody promises one.
    assert (await pause(stack, None))["paused_until"] is None
    _, [said] = await ask(stack, "search_restaurants", {"query": NAME})
    assert [r["no_orders_now"] for r in rows(said["data"])] == [PAUSED]

    # They go on: nothing is said about it any more.
    await does(stack, "PUT", f"{SHOP}/accepting", {"accepting": True}, "owner")
    for tool, args in SHOP_TOOLS:
        _, [said] = await ask(stack, tool, args)
        assert rows(said["data"]) and "no_orders_now" not in json.dumps(said["data"]), tool


async def test_a_shop_outside_its_hours_says_when_it_opens(stack):
    await at_home(stack)
    opens = lagos_time((await close(stack))["next_opening_at"])
    for tool, args in SHOP_TOOLS:
        _, [said] = await ask(stack, tool, args)
        assert {r["no_orders_now"] for r in rows(said["data"])} == {f"Closed, opens {opens}"}, tool
    # Only open ones are looked for, unless somebody asks for just this one.
    for tool in ("search_restaurants", "find_nearby_restaurants"):
        _, [said] = await ask(stack, tool, {})
        assert said["data"]["restaurants"] and rows(said["data"]) == [], tool


async def test_a_shop_that_takes_orders_comes_before_one_that_does_not(stack):
    await at_home(stack)
    nearby, compare = {"sort_by": "closest", "min_rating": 4.7}, {"restaurants": [NAME, "Suya Lane"]}
    _, [said] = await ask(stack, "find_nearby_restaurants", nearby)
    assert [r["name"] for r in said["data"]["restaurants"]] == [NAME, "Suya Lane"]
    _, [said] = await ask(stack, "compare_delivery_times", compare)
    assert said["data"]["fastest"] == NAME

    await pause(stack)
    _, [said] = await ask(stack, "find_nearby_restaurants", {**nearby, "open_now": False})
    assert [r["name"] for r in said["data"]["restaurants"]] == ["Suya Lane", NAME]

    # Somebody who is in a hurry is not sent to a shop that takes no orders.
    _, [soon] = await ask(stack, "find_nearby_restaurants", {"max_minutes": 180, "limit": 8})
    assert soon["data"]["restaurants"] and rows(soon["data"]) == []

    # The fastest is one that can start now, and nobody is when none can.
    _, [said] = await ask(stack, "compare_delivery_times", compare)
    assert said["data"]["fastest"] == "Suya Lane"
    assert [r["name"] for r in said["data"]["comparison"]] == ["Suya Lane", NAME]
    await close(stack, "r-suya-lane")
    _, [said] = await ask(stack, "compare_delivery_times", compare)
    assert said["data"]["fastest"] is None


async def test_an_order_at_a_paused_shop_is_refused_in_the_words_of_the_api(stack):
    await at_home(stack)
    await pause(stack)
    lines = [OFADA]
    r = await stack["api"].post(
        "/v1/quotes",
        json={"restaurant_id": HERE, "lines": lines, "delivery_address": LEKKI_ADDRESS},
        headers=bearer("customer"),
    )
    refused = r.json()["error"]["message"]
    assert refused.startswith(f"{NAME} is not taking orders right now. It takes them again ")
    body, said = await ask(stack, "create_order_draft", {"restaurant_id": HERE, "items": lines})
    assert why_not(body, said) == refused


async def test_what_is_sold_out_is_never_offered(stack):
    await at_home(stack)
    again = lagos_time((await sold_out(stack, CHAPMAN["item_id"]))["sold_out_until"])
    await sold_out(stack, "jj-dodo", "changed")
    # No protein is left, and the Party Jollof can't be ordered without one.
    protein = f"{HERE}-protein"
    groups = (await does(stack, "GET", f"/v1/restaurants/{HERE}"))["option_groups"]
    for choice in groups[protein]["choices"]:
        path = f"{SHOP}/option-groups/{protein}/choices/{choice['id']}"
        await does(stack, "PATCH", path, {"available": False}, "owner")

    _, [said] = await ask(stack, "get_restaurant_menu", {"restaurant_id": HERE})
    offered = {i["item_id"] for s in said["data"]["menu"] for i in s["items"]}
    gone = {i["item_id"]: i for i in said["data"]["sold_out"]}
    assert set(gone) >= {CHAPMAN["item_id"], "jj-dodo", "jj-party-jollof"} and not offered & set(gone)
    assert "jj-ofada" in offered  # what is chosen with it is no must
    assert gone[CHAPMAN["item_id"]] == {
        "item_id": CHAPMAN["item_id"],
        "name": "Chapman",
        "there_again": again,
    }
    assert "there_again" not in gone["jj-dodo"]  # nobody knows when
    assert list(said["data"]).index("sold_out") < list(said["data"]).index("menu")

    _, [said] = await ask(stack, "search_food_items", {"query": "Chapman", "service": "food"})
    assert CHAPMAN["item_id"] not in {i["item_id"] for i in said["data"]["items"]}
    assert f"Chapman at {NAME}" in said["data"]["sold_out"]


async def test_only_a_few_left_is_said_when_the_shop_counts(stack):
    async def told() -> tuple[Any, Any]:
        _, [found] = await ask(stack, "search_food_items", {"query": "ofada"})
        _, [menu] = await ask(stack, "get_restaurant_menu", {"restaurant_id": HERE})
        items = [i for s in menu["data"]["menu"] for i in s["items"]]
        in_menu = next((i for i in items if i["item_id"] == "jj-ofada"), {})
        in_search = next((i for i in found["data"]["items"] if i["item_id"] == "jj-ofada"), {})
        return in_search.get("stock"), in_menu.get("stock")

    assert await told() == (None, None)  # they don't count it
    await left(stack, "jj-ofada", 3)
    assert await told() == ("Only 3 left", "Only 3 left")
    await left(stack, "jj-ofada", 11)
    assert await told() == (None, None)  # enough
    await left(stack, "jj-ofada", 0)
    _, [found] = await ask(stack, "search_food_items", {"query": "ofada"})
    assert f"Ofada Rice & Ayamase at {NAME}" in found["data"]["sold_out"]
    assert "jj-ofada" not in {i["item_id"] for i in found["data"]["items"]}


async def test_their_favourite_shops(stack):
    await at_home(stack)
    body, [said] = await ask(stack, "search_restaurants", {"only_favourites": True})
    assert said["data"] == {
        "restaurants": [],
        "favourites": 0,
        "note": "No favourites yet: the heart on a shop's page saves it.",
    }
    assert body["cards"] == []

    # A pharmacy is one too; those that take no orders are still theirs.
    await likes(stack, HERE, "p-carefirst", "r-suya-lane")
    await pause(stack)
    await close(stack, "r-suya-lane")
    _, [said] = await ask(stack, "search_restaurants", {"only_favourites": True})
    told = said["data"]
    assert told["favourites"] == 3 and "note" not in told
    assert {r["restaurant_id"] for r in told["restaurants"]} == {HERE, "p-carefirst", "r-suya-lane"}
    assert told["restaurants"][0]["restaurant_id"] == "p-carefirst"  # the one that takes orders comes first
    _, [said] = await ask(stack, "search_restaurants", {"only_favourites": True, "service": "pharmacy"})
    assert [r["restaurant_id"] for r in said["data"]["restaurants"]] == ["p-carefirst"]


async def test_whoever_switched_personal_suggestions_off_gets_none(stack):
    url, mine = "/v1/me/profile", {"favourite_cuisines": ["Nigerian"], "allergens": ["peanuts"]}
    for on in (True, False):
        r = await stack["api"].patch(
            url, json={**mine, "personalisation_consent": on}, headers=bearer("customer")
        )
        assert r.status_code == 200, r.text
        _, [said] = await ask(stack, "get_my_preferences", {})
        told = said["data"]
        assert told["allergens"] == ["peanuts"]  # they always count
        assert told["personal_suggestions"] == ("on" if on else "off")
        assert ("favourite_cuisines" in told, "note" in told) == (on, not on)
    for name in ("customer", "growth"):
        assert "when personal suggestions are off" in AGENTS[name].instructions, name


async def test_favourites_in_another_city(stack):
    await at_home(stack)
    await likes(stack, "r-coal-city-kitchen")
    _, [said] = await ask(stack, "search_restaurants", {"only_favourites": True})
    assert said["data"]["restaurants"] == [] and said["data"]["favourites"] == 1
    assert said["data"]["note"] == "None of the customer's favourites is one of these near their address."


async def test_the_same_again_says_what_is_not_sold_any_more(stack):
    await at_home(stack)
    order = await placed(stack, JOLLOF, CHAPMAN)
    _, [said] = await ask(stack, "reorder", {"order_id": order["id"]})
    assert "not_sold_any_more" not in said["data"] and len(said["data"]["items"]) == 2

    await sold_out(stack, CHAPMAN["item_id"])
    _, [said] = await ask(stack, "reorder", {"order_id": order["id"]})
    assert said["data"]["not_sold_any_more"] == ["Chapman"]
    assert said["data"]["next_step"].startswith(
        "Say first that what is under not_sold_any_more is not in it."
    )
    assert [i for i in said["data"]["items"] if "Chapman" in i] == []

    await sold_out(stack, JOLLOF["item_id"])
    body, said = await ask(stack, "reorder", {"order_id": order["id"]})
    assert why_not(body, said) == "Nothing from this order is sold any more"


async def test_a_search_goes_on_when_the_state_of_the_shops_can_not_be_read(stack, monkeypatch):
    """Whether the shop takes orders is extra: an order that it can't take is refused with the reason."""
    read = GudMealApi.get

    async def no_shops(self, path: str, **params: Any) -> Any:
        if path == "/v1/restaurants" and params.get("ids"):
            raise ApiError(503, "api_unreachable", "Yummy Chops service is temporarily unreachable")
        return await read(self, path, **params)

    monkeypatch.setattr(GudMealApi, "get", no_shops)
    _, [said] = await ask(stack, "search_food_items", {"query": "ofada"})
    assert "jj-ofada" in {i["item_id"] for i in said["data"]["items"]}


@pytest.mark.parametrize(
    ("shop", "said"),
    [
        ({}, None),  # an answer from before there were such fields
        ({"is_open": True, "is_accepting_orders": True}, None),
        ({"is_open": True, "is_accepting_orders": False}, PAUSED),
        ({"is_accepting_orders": False, "paused_until": None}, PAUSED),
        ({"is_open": False}, "Closed now"),
        # Closed by its hours counts first: a pause ends before it opens again.
        (
            {"is_open": False, "is_accepting_orders": False, "next_opening_at": "2030-01-05T07:00:00Z"},
            "Closed, opens Sat 5 Jan 2030, 8:00 AM",
        ),
    ],
)
def test_the_words_for_a_shop_that_takes_no_orders(shop, said):
    assert not_now(shop) == said


def test_when_it_is_back_today_and_on_another_day():
    now = datetime.now(UTC)
    paused = {"is_open": True, "is_accepting_orders": False}
    midday = now.astimezone(LAGOS).replace(hour=14, minute=30, second=0, microsecond=0)
    assert not_now({**paused, "paused_until": midday.isoformat()}) == f"{PAUSED}, back at 2:30 PM"
    other = midday + timedelta(days=1)
    told = not_now({**paused, "paused_until": other.isoformat()})
    assert told == f"{PAUSED}, back {lagos_time(other.isoformat())}" and " at " not in told


def test_stock_that_is_not_there_or_enough_is_not_mentioned():
    assert [_few(i) for i in ({}, {"stock_left": None}, {"stock_left": 0}, {"stock_left": 11})] == [{}] * 4
    assert _few({"stock_left": 10}) == {"stock": "Only 10 left"}


def test_the_rules_that_the_model_is_given():
    for name in ("customer", "growth"):
        said = AGENTS[name].instructions
        for word in ("no_orders_now", "sold_out", "Only 3 left", "only_favourites", "never call it that"):
            assert word in said, (name, word)


# ------------------------------------------------------------------------------------------ without a model
@pytest.mark.parametrize(
    ("message", "about"),
    [
        ("Is Jollof Junction open?", "jollof junction"),
        ("Abeg, Jollof Junction dey take orders?", "jollof junction"),
        ("Is Chicken Republic closed or open?", "chicken republic"),
        ("is Iya Basira's Kitchen taking orders right now?", "iya basira's kitchen"),
        ("Mama Put don close?", "mama put"),
    ],
)
async def test_is_that_shop_open(message, about):
    first = await first_step(message, keyword_route(message, ADA).agent)
    assert [(c["name"], c["args"]) for c in first.tool_calls] == [
        ("search_restaurants", {"query": about, "service": "all", "open_now": False, "limit": 3})
    ]


@pytest.mark.parametrize(
    "message",
    [
        "is it open?",
        "are you open?",
        "is my order closed?",
        "is the restaurant open?",
        "I want to close my account",
    ],
)
async def test_what_is_no_name_of_a_shop(message):
    first = await first_step(message, keyword_route(message, ADA).agent)
    assert "search_restaurants" not in [c["name"] for c in first.tool_calls]


@pytest.mark.parametrize(
    "message", ["show me my favourites", "my favourite shops abeg", "shops wey I don save"]
)
async def test_asking_for_favourites(message):
    first = await first_step(message, keyword_route(message, ADA).agent)
    assert [(c["name"], c["args"]) for c in first.tool_calls] == [
        ("search_restaurants", {"only_favourites": True})
    ]


async def test_a_paused_a_closed_and_an_open_shop_without_a_model(offline_stack):
    stack = offline_stack
    await at_home(stack)
    for message, takes_orders in (
        ("Is Jollof Junction open?", "taking orders now, about "),
        ("Abeg, Jollof Junction dey take orders?", "dey take order now, about "),
    ):
        reply = (await chat(stack, message))["reply"]
        assert f"• {NAME} (Lekki Phase 1): {takes_orders}" in reply

    back = not_now(await pause(stack))
    for message in ("Is Jollof Junction open?", "Abeg, Jollof Junction dey take orders?"):
        reply = (await chat(stack, message))["reply"]
        assert f"• {NAME} (Lekki Phase 1): {back}" in reply, reply
        assert "closed" not in reply.lower() and " min" not in reply

    opens = not_now(await close(stack))
    assert opens.startswith("Closed, opens ")
    assert opens in (await chat(stack, "Is Jollof Junction open?"))["reply"]
    unknown = (await chat(stack, "Is Chicken Republic closed or open?"))["reply"]
    assert unknown == "I couldn't find a shop with that name near you. Check the name and ask me again."


async def test_favourites_without_a_model(offline_stack):
    stack = offline_stack
    await at_home(stack)
    none = (await chat(stack, "show me my favourites"))["reply"]
    assert none.startswith("You haven't saved a favourite shop yet. Tap the heart on a shop's page")
    await likes(stack, HERE, "p-carefirst")
    back = not_now(await pause(stack))
    first, *shops = (await chat(stack, "show me my favourites"))["reply"].split("\n")
    assert first == "Your favourite shops:" and len(shops) == 2
    assert shops[1] == f"• {NAME} (Lekki Phase 1): {back}"
    assert "taking orders now" in shops[0]


async def test_things_that_are_sold_out_or_nearly_without_a_model(offline_stack):
    stack = offline_stack
    await at_home(stack)
    await left(stack, "jj-ofada", 3)
    found = (await chat(stack, "I want ofada"))["reply"]
    assert f"Ofada Rice & Ayamase: ₦6,500 at {NAME} (Only 3 left)" in found
    await pause(stack)
    found = (await chat(stack, "I want ofada"))["reply"]
    assert f"Ofada Rice & Ayamase: ₦6,500 at {NAME} (Only 3 left). {PAUSED}, back " in found

    data = {"items": [], "sold_out": ["Suya at Suya Lane", "Beef Suya at Oniru Grill House"]}
    assert render("search_food_items", data, "en") == (
        "Sold out right now: Suya at Suya Lane, Beef Suya at Oniru Grill House. Tell me what else you would like, and I'll "
        "look for it."
    )
    assert render("search_food_items", data, "pcm").startswith("E don finish for now: Suya at Suya Lane, ")


async def test_the_same_again_without_a_model(offline_stack):
    stack = offline_stack
    await at_home(stack)
    # There is nothing to order again yet.
    assert (await chat(stack, "order the same again"))["reply"] == "You don't have any orders yet."
    await placed(stack, JOLLOF, CHAPMAN)
    await sold_out(stack, CHAPMAN["item_id"])
    drafted = await chat(stack, "order the same again")
    told, order = drafted["reply"].split("\n", 1)
    assert told == "Not sold any more: Chapman."
    assert order.startswith("Order ") and "2 × Party Jollof Rice" in order and "Chapman" not in order
    asked = await chat(stack, "yes", thread=drafted["thread_id"])
    assert asked["status"] == "approval_required" and asked["approval"]["tool"] == "confirm_order"
    # The one that they name, and not the last one.
    ofada = await placed(stack, OFADA)
    await placed(stack, JOLLOF)
    named = (await chat(stack, f"reorder {ofada['short_code']}"))["reply"]
    assert "Ofada Rice & Ayamase" in named and "Jollof Rice" not in named
