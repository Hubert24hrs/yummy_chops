"""A customer's allergies and diet, from the profile to the plan and the quote (audit of 24 December 2026)."""

from __future__ import annotations

from conftest import ADDRESS, auth


async def know(client, **profile) -> None:
    r = await client.patch("/v1/me/profile", json=profile, headers=auth("customer"))
    assert r.status_code == 200, r.text


async def plan(client, **more) -> dict:
    r = await client.post(
        "/v1/meal-plans",
        json={"budget_kobo": 3_000_000, "location": ADDRESS["location"], **more},
        headers=auth("customer"),
    )
    assert r.status_code == 200, r.text
    return r.json()


async def items_of(container, plans: dict) -> list:
    ids = [ln["item_id"] for p in plans["plans"] for ln in p["items"]]
    return list((await container.repos.items.get_many(ids)).values())


async def test_a_plan_never_has_what_the_customer_said_they_are_allergic_to(client, container):
    """The website promises it, whether or not the customer lets us personalise."""
    cuisines = {"cuisines": ["grills"]}
    assert any("peanuts" in i.allergens for i in await items_of(container, await plan(client, **cuisines)))
    await know(client, allergens=["groundnuts"], personalisation_consent=False)
    assert not any(
        "peanuts" in i.allergens for i in await items_of(container, await plan(client, **cuisines))
    )


async def test_a_plan_keeps_to_the_saved_diet_unless_told_otherwise(client, container):
    await know(client, dietary=["Vegetarian"])
    found = await items_of(container, await plan(client))
    assert found and all({"vegetarian", "vegan"} & set(i.dietary) for i in found)

    # Nothing is marked halal yet: say that, not that nobody delivers.
    none = await plan(client, dietary=["halal"])
    assert none["plans"] == [] and "halal" in " ".join(none["notes"])
    assert "Not every kitchen has marked its dishes" in none["notes"][0]


async def test_a_plan_is_cooked_by_kitchens(client, container):
    """Not from a store that sells rice by the sack."""
    shops = await container.repos.restaurants.find()
    kitchens = [s for s in shops if s.vertical == "food" and s.status == "active"]
    found = await plan(client, budget_kobo=10_000_000, max_options=5)
    assert found["restaurants_considered"] == len(kitchens) < len([s for s in shops if s.status == "active"])
    assert {p["restaurant_id"] for p in found["plans"]} <= {s.id for s in kitchens}


async def test_the_quote_warns_about_an_allergy(client, container):
    """Whatever way it got into the cart: from a shop's page, a reorder, or Yummy."""
    [item, *_] = [
        i for i in await container.repos.items.find() if "peanuts" in i.allergens and not i.option_group_ids
    ]
    body = {
        "restaurant_id": item.restaurant_id,
        "lines": [{"item_id": item.id, "quantity": 2}],
        "delivery_address": ADDRESS,
    }
    r = await client.post("/v1/quotes", json=body, headers=auth("customer"))
    assert r.status_code == 200 or r.status_code == 201, r.text
    assert r.json()["allergy_warnings"] == []
    await know(client, allergens=["groundnut", "milk"])
    r = await client.post("/v1/quotes", json=body, headers=auth("customer"))
    assert r.json()["allergy_warnings"] == [{"item": item.name, "allergies": ["groundnut"]}]
