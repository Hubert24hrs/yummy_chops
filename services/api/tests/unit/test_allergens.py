"""What a customer must not eat, matched with what is in a dish (audit of 24 December 2026).

Only the exact same word counted: "groundnuts" did not match a dish that lists "peanuts", and a dish whose shop listed
nothing was always fine, whatever its name."""

import pytest

from gudmeal_api.domain.allergens import found_in, suits, told_in
from gudmeal_api.domain.models import MenuItem


def dish(name: str, *, allergens=(), dietary=(), description: str = "", tags=()) -> MenuItem:
    return MenuItem(
        id="i",
        restaurant_id="r",
        category_id="c",
        name=name,
        price_kobo=100,
        allergens=list(allergens),
        dietary=list(dietary),
        description=description,
        tags=list(tags),
    )


@pytest.mark.parametrize(
    ("customer", "item"),
    [
        ("groundnuts", dish("Rice bowl", allergens=["peanuts"])),
        ("Peanut allergy", dish("Rice bowl", allergens=["Groundnut"])),
        ("nuts", dish("Rice bowl", allergens=["peanuts"])),
        ("peanuts", dish("Rice bowl", allergens=["nuts"])),  # the shop did not say which: warn
        ("milk", dish("Pancakes", allergens=["dairy"])),
        ("lactose", dish("Pancakes", allergens=["dairy"])),
        ("eggs", dish("Pancakes", allergens=["egg"])),
        ("wheat", dish("Pancakes", allergens=["gluten"])),
        ("prawns", dish("Party rice", allergens=["shellfish"])),
        ("seafood", dish("Party rice", allergens=["fish"])),
        ("peanuts", dish("Groundnut soup")),  # the shop listed nothing, the name says it
        ("peanuts", dish("Beef suya")),  # suya spice is made with groundnuts
        ("crayfish", dish("Native rice", description="With smoked fish and crayfish")),
        ("okra", dish("Okra soup")),  # a word this file does not know
        ("okra", dish("Mixed vegetables", allergens=["okra"])),
        ("peanuts and okra", dish("Okra soup")),
    ],
)
def test_says_when_a_dish_has_it(customer, item):
    assert found_in([customer], item)


@pytest.mark.parametrize(
    ("customer", "item"),
    [
        ("milk", dish("Coconut rice", description="Rice cooked in coconut milk")),
        ("nuts", dish("Coconut candy")),
        ("nuts", dish("Tiger nut drink")),
        ("egg", dish("Garden egg sauce")),  # an aubergine
        ("gluten", dish("Gluten-free bread", dietary=["gluten_free"])),
        ("milk", dish("Vegan burger with cheese", dietary=["vegan"])),
        ("peanuts", dish("Jollof rice", allergens=["gluten"])),
        ("peanuts", dish("Jollof rice", description="Made without groundnut oil")),
        ("none", dish("Jollof rice", description="Second to none")),
        ("", dish("Jollof rice")),
    ],
)
def test_and_does_not_cry_wolf(customer, item):
    assert found_in([customer], item) == []


@pytest.mark.parametrize(
    ("note", "told"),
    [
        ("Allergies: peanuts · less pepper", ["peanuts"]),
        ("less pepper · Allergies: peanuts, egg", ["peanuts, egg"]),
        ("I am allergic to peanuts", ["I am allergic to peanuts"]),
        ("No crayfish please, I have an ALLERGY", ["No crayfish please, I have an ALLERGY"]),
        ("allergy : milk", ["milk"]),
        ("Allergies: ", []),
        ("Allergies: None", []),
        ("Allergies: no. · less pepper", []),
        ("Allergies: N/A", []),
        ("No allergies", []),
        ("I have no known allergies at all!", []),
        ("not allergic to anything", []),
        ("Allergies: no nuts", ["no nuts"]),
        ("No allergies except peanuts", ["No allergies except peanuts"]),
        ("Not allergic to fish, only to crayfish", ["Not allergic to fish, only to crayfish"]),
        ("less pepper, no onions", []),
        (None, []),
    ],
)
def test_what_a_customer_says_about_their_allergies(note, told):
    assert told_in(note) == told


def test_names_what_it_found_in_the_customers_own_words():
    item = dish("Beef suya", allergens=["peanuts"])
    assert found_in(["Groundnuts", "shellfish", "milk"], item) == ["Groundnuts"]


def test_products_are_judged_by_what_the_shop_listed_only():
    cream = dish("Shea butter hand cream", allergens=[])
    assert found_in(["milk"], cream, read_text=False) == []


def test_which_dishes_suit_a_diet():
    vegan = dish("Bean salad", dietary=["vegan"])
    assert suits(["vegetarian"], vegan) and suits(["Vegan"], vegan)
    assert suits(["gluten free"], dish("Rice", dietary=["gluten_free"]))
    assert not suits(["halal"], vegan) and not suits(["vegetarian", "halal"], vegan)
    assert suits([], dish("Goat meat"))
