"""Choosing where to order: filters, search, favourites, ordering again, and addresses a rider finds."""

from __future__ import annotations

from datetime import datetime, timedelta

from conftest import ADDRESS, auth
from gudmeal_api.domain.search import WORDS_VERSION

SHOP = "r-jollof-junction"
DRINK = "r-jollof-junction-drink-0"
LEKKI = {"lat": 6.4478, "lng": 3.4723}
ENUGU = {"lat": 6.4584, "lng": 7.5464}


async def shops(client, **params) -> list[dict]:
    r = await client.get("/v1/restaurants", params={"limit": 100, **params})
    assert r.status_code == 200, r.text
    return r.json()


async def test_filters(client, container):
    everything = await shops(client, **LEKKI)
    assert len(everything) > 5
    by_id = {s["id"]: s for s in everything}
    some = everything[1]["id"], everything[2]["id"]
    await container.repos.restaurants.update(some[0], {"price_level": 4, "rating": 4.9, "rating_count": 12})
    await container.repos.restaurants.update(some[1], {"price_level": 1, "rating": 5.0, "rating_count": 0})

    rated = await shops(client, min_rating=4.8, **LEKKI)
    assert some[0] in [s["id"] for s in rated]
    assert all(s["rating"] >= 4.8 and s["rating_count"] for s in rated)  # nobody has rated the other one yet

    prices = await shops(client, price_level=[1, 4], **LEKKI)
    assert {*some} <= {s["id"] for s in prices} and {s["price_level"] for s in prices} == {1, 4}

    km = sorted(s["distance_km"] for s in everything)[len(everything) // 2]
    near = await shops(client, max_km=km, **LEKKI)
    assert near and all(s["distance_km"] <= km for s in near) and len(near) < len(everything)

    minutes = sorted(s["eta_minutes"] for s in everything)[len(everything) // 2]
    soon = await shops(client, max_minutes=minutes, sort="eta", **LEKKI)
    taking = [s["eta_minutes"] for s in soon if s["is_open"] and s["is_accepting_orders"]]
    assert taking == sorted(taking) and all(s["eta_minutes"] <= minutes for s in soon)

    # One that has paused takes no orders now, although it is open.
    was_open = {s["id"] for s in everything if s["is_open"]}
    assert some[0] in was_open
    await container.repos.restaurants.update(some[0], {"is_accepting_orders": False})
    assert {s["id"] for s in await shops(client, open_now=True, **LEKKI)} == was_open - {some[0]}

    # Without a location nobody knows how far it is: the two filters do not hide everything.
    assert await shops(client, max_km=1, max_minutes=5)
    for bad in ({"min_rating": 6}, {"price_level": 5}, {"max_km": 0}, {"max_minutes": 1}, {"sort": "luck"}):
        assert (await client.get("/v1/restaurants", params=bad)).status_code == 422, bad
    assert by_id  # the cards are as before


async def test_favourites_are_kept_with_the_account_and_listed(client):
    for shop, there in ((SHOP, True), ("r-suya-lane", True), ("r-nowhere", False)):
        r = await client.put(f"/v1/me/favourites/{shop}", json={"favourite": True}, headers=auth("customer"))
        assert r.status_code == (200 if there else 404), r.text
    profile = (await client.get("/v1/me/profile", headers=auth("customer"))).json()
    mine = profile["favourite_restaurant_ids"]
    assert set(mine) == {SHOP, "r-suya-lane"}
    listed = await shops(client, vertical="all", ids=",".join(mine))
    assert {s["id"] for s in listed} == set(mine)
    assert await shops(client, vertical="all", ids="") == []
    assert (
        await shops(client, vertical="all", ids=",".join(mine), **ENUGU) == []
    )  # nobody orders across the country


async def test_a_dish_from_another_city_is_not_found(client, container):
    lagos = (await client.get("/v1/search", params={"q": "jollof", **LEKKI})).json()["items"]
    assert lagos and all(hit["distance_km"] <= 60 for hit in lagos)
    for shop in await container.repos.restaurants.find():
        if shop.city == "lagos":
            await container.repos.restaurants.update(shop.id, {"is_accepting_orders": False})
    closed = (await client.get("/v1/search", params={"q": "jollof", **LEKKI})).json()["items"]
    assert all(hit["distance_km"] <= 60 for hit in closed)


async def test_a_shop_is_found_word_by_word(client):
    for typed in ("junction jollof", "jolof junction", "Jollof Junction Lekki"):
        found = (await client.get("/v1/search", params={"q": typed})).json()["restaurants"]
        assert SHOP in [s["id"] for s in found], typed


async def test_the_words_of_old_items_are_worked_out_again_once(client, container):
    await container.repos.items.update(DRINK, {"search_keywords": ["alpha", "beta"]})
    daily = {"X-Internal-Token": "test-internal-secret"}
    first = (await client.post("/internal/jobs/daily-check", headers=daily)).json()
    assert first["search_words"] >= 1
    item = await container.repos.items.get(DRINK)
    assert item.search_keywords and "alpha" not in item.search_keywords
    assert (await client.post("/internal/jobs/daily-check", headers=daily)).json()["search_words"] == 0
    done = await container.repos.store.get("platform_configuration/search_words")
    assert done["version"] == WORDS_VERSION


async def test_order_again(flow, client, container):
    old = await flow.paid_order()
    await flow.deliver(old["id"])
    url = f"/v1/orders/{old['id']}/reorder"

    r = await client.post(url, json={}, headers=auth("customer"))
    assert r.status_code == 201, r.text
    assert [ln["item_id"] for ln in r.json()["lines"]] == [ln["item_id"] for ln in old["lines"]]
    assert r.json()["missing"] == [] and r.json()["breakdown"]["total_kobo"] > 0

    await container.catalog.repos.items.update(DRINK, {"is_available": False})
    cart = (await client.post(url, json={"cart_only": True}, headers=auth("customer"))).json()
    assert [ln["item_id"] for ln in cart["lines"]] == ["jj-party-jollof"]
    assert cart["lines"][0]["selections"] == old["lines"][0]["selections"]
    assert cart["missing"] == [old["lines"][1]["name"]] and cart["restaurant_id"] == SHOP
    quote = (await client.post(url, json={}, headers=auth("customer"))).json()
    assert len(quote["lines"]) == 1 and quote["missing"] == cart["missing"]

    # The dish is there, but not with the meat they had.
    [meat] = old["lines"][0]["selections"]
    group = await container.repos.option_groups.get(meat["group_id"])
    left = [c.model_copy(update={"is_available": c.id not in meat["choice_ids"]}) for c in group.choices]
    await container.repos.option_groups.update(group.id, {"choices": [c.model_dump() for c in left]})
    cart = (await client.post(url, json={"cart_only": True}, headers=auth("customer"))).json()
    assert cart["missing"] == ["Party Jollof Rice as you had it", old["lines"][1]["name"]]

    await container.repos.items.update("jj-party-jollof", {"is_active": False})
    r = await client.post(url, json={}, headers=auth("customer"))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "item_unavailable")
    cart = (await client.post(url, json={"cart_only": True}, headers=auth("customer"))).json()
    assert cart["lines"] == [] and len(cart["missing"]) == 2
    assert (await client.post(url, json={}, headers=auth("customer2"))).status_code == 404


async def test_the_way_to_the_door(flow, client, container):
    """Estate, building and gate reach the rider, can be corrected on the way, and go with the account."""
    place = {**ADDRESS, "estate": "Palm Court", "building": "Block 4, flat 12", "gate": "Code 4471"}
    r = await client.post("/v1/me/addresses", json=place, headers=auth("customer"))
    assert r.status_code == 201 and r.json()["estate"] == "Palm Court"
    quote = await client.post(
        "/v1/quotes",
        json={
            "restaurant_id": SHOP,
            "lines": [{"item_id": DRINK, "quantity": 5}],
            "delivery_address": place,
        },
        headers=auth("customer"),
    )
    assert quote.status_code == 201, quote.text
    assert quote.json()["delivery_address"]["gate"] == "Code 4471"

    order = await flow.paid_order()
    r = await client.patch(
        f"/v1/orders/{order['id']}/instructions",
        json={"building": "Block 5", "gate": " Ask for Musa ", "estate": ""},
        headers=auth("customer"),
    )
    assert r.status_code == 200, r.text
    address = r.json()["delivery_address"]
    assert (address["building"], address["gate"], address["estate"]) == ("Block 5", "Ask for Musa", None)
    assert address["instructions"] == order["delivery_address"]["instructions"]
    await flow.accept(order["id"])
    rider = await flow.take(order["id"])
    [trip] = (await client.get("/v1/rider/trip", headers=auth(rider))).json()["trips"]
    door = trip["stops"][-1]
    assert (door["building"], door["gate"], door["estate"]) == ("Block 5", "Ask for Musa", None)
    await flow.ready(order["id"])
    await flow.collect(order["id"], rider)
    seen = await flow.get(order["id"])
    assert "already has it" in seen["cancel_note"] and not seen["actions"]["cancel"]
    over = {"params": {"active": False}, "headers": auth(rider)}
    assert (await client.get("/v1/rider/deliveries", **over)).json() == []  # it is still in hand
    code = (await flow.codes(order["id"]))["delivery_code"]
    r = await client.post(
        f"/v1/rider/deliveries/{order['id']}/deliver", json={"code": code}, headers=auth(rider)
    )
    assert r.status_code == 200, r.text
    [past] = (await client.get("/v1/rider/deliveries", **over)).json()
    door = past["delivery_address"]  # over: only the area is left
    assert (door["building"], door["gate"], door["instructions"]) == (None, None, None)
    assert (await flow.get(order["id"]))["estimated_delivery_at"] is None  # nothing is on its way any more

    assert (await client.delete("/v1/me", headers=auth("customer"))).status_code == 200
    kept = (await flow.doc(order["id"])).delivery_address
    assert (kept.building, kept.gate, kept.estate) == (None, None, None)


async def test_more_time_pressed_twice_counts_once(flow, client):
    order = await flow.paid_order()
    card = await flow.accept(order["id"], minutes=20)
    url = f"/v1/partner/restaurants/{SHOP}/orders/{order['id']}/more-time"
    ask = {"minutes": 10, "ready_by": card["ready_by"]}
    first = (await client.post(url, json=ask, headers=auth("kitchen"))).json()
    again = (await client.post(url, json=ask, headers=auth("kitchen"))).json()
    assert first["ready_by"] == again["ready_by"]
    moved = datetime.fromisoformat(first["ready_by"]) - datetime.fromisoformat(card["ready_by"])
    assert moved == timedelta(minutes=10)
    more = {"minutes": 5, "ready_by": again["ready_by"]}
    assert (await client.post(url, json=more, headers=auth("kitchen"))).json()["prep_minutes"] == 35
