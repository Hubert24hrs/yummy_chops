"""What people read before they approve something: what will happen, to what and for whom, in words that fit a shop, a package
and an order that somebody collects. WhatsApp shows no more than the title and the message."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from conftest import bearer
from gudmeal_agents.offline import render
from gudmeal_agents.tools.customer import OrderIdArgs, naira, order_name, order_summary, preview_confirm
from test_addresses import a_package
from test_reliable_orders import SHOP, approve, ask, chat, placed, preview, why_not
from test_sold_out import CHAPMAN

ONLY_DRINKS = CHAPMAN | {"quantity": 1}


async def title(stack, tool: str, args: dict[str, Any], agent: str = "support") -> str:
    body, _ = await ask(stack, tool, args, agent=agent)
    return preview(body)["title"]


# ------------------------------------------------------------------------------------------------- the kitchen
async def test_the_kitchen_reads_what_is_marked_as_sold_out(stack):
    async def shown(item_id: str, available: bool) -> tuple[dict, list[dict]]:
        args = {"item_id": item_id, "available": available}
        return await ask(stack, "set_item_availability", args, who="owner", agent="restaurant")

    body, _ = await shown("jj-ofada", False)
    asked = preview(body)
    assert asked["title"] == "Mark Ofada Rice & Ayamase sold out?"
    assert asked["message"] == "Nobody can order it until somebody marks it available again."
    await approve(stack, body, who="owner")
    assert not (await stack["container"].repos.items.get("jj-ofada")).is_available
    asked = preview((await shown("jj-ofada", True))[0])
    assert (asked["title"], asked["message"]) == (
        "Mark Ofada Rice & Ayamase available?",
        "Customers can order it again.",
    )
    # What another shop sells is not asked about at all.
    assert why_not(*await shown("cf-vitamin-c-20", False)) == "This is not on the menu of the shop."


async def test_a_menu_that_branches_share(stack):
    """What is sold out in one is sold out in all of them."""
    shared = {"menu_restaurant_id": "r-mama-ayo"}
    await stack["container"].repos.restaurants.update("r-jollof-junction", shared)
    menu = (await stack["api"].get(f"{SHOP}/menu", headers=bearer("owner"))).json()
    dish = menu["items"][0]
    args = {"item_id": dish["id"], "available": False}
    body, _ = await ask(stack, "set_item_availability", args, who="owner", agent="restaurant")
    asked = preview(body)
    assert asked["title"] == f"Mark {dish['name']} sold out?"
    assert asked["message"].endswith(" That counts for every branch with this menu.")


# -------------------------------------------------------------------------------------------------- our team
async def test_our_team_reads_which_rider_gets_which_order(stack):
    order = await placed(stack)
    riders = (await stack["api"].get("/v1/admin/riders", headers=bearer("ops"))).json()
    name = next(r["name"] for r in riders if r["uid"] == "demo-rider-1")
    args = {"order_id": order["id"], "rider_uid": "demo-rider-1", "reason": "The closest one"}

    async def shown(**other: Any) -> tuple[dict, list[dict]]:
        return await ask(stack, "request_rider_assignment", args | other, who="ops", agent="delivery")

    asked = preview((await shown())[0])
    assert asked["title"] == f"Assign {name} to order {order['short_code']} from Jollof Junction?"
    assert asked["message"] == "Reason: “The closest one”."
    # Another rider has it already, with the rest of the trip.
    theirs = {"rider_id": "demo-rider-2", "rider_name": "Musa Bello", "trip_id": "T-1"}
    await stack["container"].repos.orders.update(order["id"], theirs)
    assert preview((await shown())[0])["message"] == (
        "It is taken off Musa Bello. The other orders of this trip that are still at their shops go to the same rider. "
        "Reason: “The closest one”."
    )
    assert "has this order already." in why_not(*await shown(rider_uid="demo-rider-2"))
    assert why_not(*await shown(rider_uid="nobody")) == "There is no such rider."


# ------------------------------------------------------------------------------------- packages and waybills
@pytest.mark.parametrize(
    ("place", "service", "name"),
    [
        ("Jollof Junction", "food", "order K7M2QX from Jollof Junction"),
        ("CareFirst Pharmacy", "pharmacy", "order K7M2QX from CareFirst Pharmacy"),
        ("Package from Ada Obi", "parcel", "package K7M2QX from Ada Obi"),
        ("Waybill to Port Harcourt", "waybill", "waybill K7M2QX to Port Harcourt"),
        # Older answers do not say what it is, or where it comes from.
        ("Package from Ada Obi", None, "order K7M2QX from Package from Ada Obi"),
        (None, "food", "order K7M2QX from Yummy Chops"),
    ],
)
def test_what_an_order_is_called(place, service, name):
    assert order_name("K7M2QX", place, service) == name
    said = {"short_code": "K7M2QX", "restaurant": place, "service": service, "status_label": "On the way"}
    assert render("get_order_status", said, "en") == f"{name[0].upper()}{name[1:]}: On the way."
    assert render("get_order_status", said, "pcm") == f"Your {name}: On the way."


async def test_a_package_is_not_called_an_order(stack):
    package = await a_package(stack)
    code, this = package["short_code"], {"order_id": package["id"]}
    assert order_summary(package)["service"] == "parcel"
    assert await title(stack, "cancel_order", this) == f"Cancel package {code} from Ada?"
    new = this | {"instructions": "Main gate, flat 2"}
    change = await title(stack, "change_delivery_instructions", new)
    assert change == f"Change the delivery instructions of package {code}?"
    review = this | {"reason": "The box was wet", "category": "damaged"}
    assert await title(stack, "request_refund_review", review) == f"Send a refund request for package {code}?"
    unpaid = {"status": "draft"}
    await stack["container"].repos.orders.update(package["id"], unpaid)
    assert await title(stack, "confirm_order", this, "customer") == f"Pay for package {code} from Ada?"


async def test_the_approval_of_a_waybill():
    """One that is handed out at a hub is a "pickup" as well, but it is not the sender who collects it there."""
    kobo = {
        "subtotal": 0,
        "delivery_fee": 350_000,
        "service_fee": 10_000,
        "small_order_fee": 0,
        "vat": 750,
        "discount": 0,
    }
    waybill = {
        **{
            "id": "w1",
            "short_code": "K7M2QX",
            "vertical": "waybill",
            "status": "draft",
            "fulfillment": "pickup",
        },
        **{
            "restaurant_name": "Waybill to Abuja",
            "restaurant_address": "Ikeja hub, Allen Avenue",
            "lines": [],
        },
        "breakdown": {f"{name}_kobo": amount for name, amount in kobo.items()} | {"total_kobo": 360_750},
    }

    async def order(path: str) -> dict[str, Any]:
        return waybill

    ctx = SimpleNamespace(api=SimpleNamespace(get=order), artifacts={"channel": "whatsapp"})
    asked = await preview_confirm(OrderIdArgs(order_id="w1"), ctx)
    assert asked["title"] == "Pay for waybill K7M2QX to Abuja?" and asked["deliver_to"] is None
    assert asked["message"].startswith("You'll pay ₦3,607.50 securely on the payment page.")


async def test_a_package_without_a_model(offline_stack):
    def stop(name: str, line1: str, lat: float, lng: float) -> dict[str, Any]:
        where = {"line1": line1, "location": {"lat": lat, "lng": lng}}
        return {"name": name, "phone": "+2348055555555", **where}

    stack, once = offline_stack, {**bearer("customer"), "Idempotency-Key": "a-package"}
    stops = {
        "pickup": stop("Ada", "5 Bisola Drive", 6.4410, 3.4600),
        "dropoff": stop("Ngozi", "4 Herbert Macaulay Way", 6.5095, 3.3711),
    }
    quote = await stack["api"].post("/v1/parcels/quotes", json=stops, headers=bearer("customer"))
    assert quote.status_code < 300, quote.text
    r = await stack["api"].post("/v1/parcels", json={"quote_id": quote.json()["id"]}, headers=once)
    assert r.status_code < 300, r.text
    code = r.json()["short_code"]
    said = (await chat(stack, "where is my package?"))["reply"]
    assert said.startswith(f"Package {code} from Ada: ")
    assert said.endswith("You can pay on the page of your order.")

    away = {"status": "in_transit", "arrived_at_door_at": datetime.now(UTC)}
    await stack["container"].repos.orders.update(r.json()["id"], away)
    said = (await chat(stack, "where is my package?"))["reply"]
    assert "The rider is at the drop-off. Whoever gets the package gives them the delivery code." in said
    # A newer order is on its way as well. It is not told of or cancelled in the place of what they name.
    meal = await placed(stack)
    said = (await chat(stack, "where is my package?"))["reply"]
    assert f"Package {code} from Ada: " in said and meal["short_code"] not in said
    waits = {"status": "paid", "arrived_at_door_at": None}
    await stack["container"].repos.orders.update(r.json()["id"], waits)
    asked = preview(await chat(stack, "cancel my package"))
    assert asked["title"] == f"Cancel package {code} from Ada?"
    asked = preview(await chat(stack, "cancel my order"))
    assert asked["title"] == f"Cancel order {meal['short_code']} from Jollof Junction?"
    assert "don't have any waybills" in (await chat(stack, "cancel my waybill"))["reply"]
    # What was wrong with it is sent to our team in the same words.
    done = {"status": "completed", "completed_at": datetime.now(UTC)}
    await stack["container"].repos.orders.update(r.json()["id"], done)
    said = (await chat(stack, "my package came damaged"))["reply"]
    assert f"Shall I send this to our team? It is about package {code} from Ada (" in said


# --------------------------------------------------------------------------------------------- a new order
async def test_an_order_that_the_customer_collects(stack):
    order = await placed(stack, pay=False, fulfillment="pickup")
    body, _ = await ask(stack, "confirm_order", {"order_id": order["id"]})
    asked = preview(body)
    assert asked["title"] == f"Place order {order['short_code']} from Jollof Junction?"
    assert asked["deliver_to"] is None and "Delivering to" not in asked["message"]
    where = f"You collect it yourself at Jollof Junction, {order['restaurant_address']}. You'll pay "
    assert order["restaurant_address"] and where in asked["message"]


async def test_a_small_order_fee_is_never_hidden_in_the_service_fee(stack):
    order = await placed(stack, ONLY_DRINKS, pay=False)
    price = order["breakdown"]
    small = naira(price["small_order_fee_kobo"])
    assert price["small_order_fee_kobo"] > 0
    body, seen = await ask(stack, "confirm_order", {"order_id": order["id"]})
    asked = preview(body)
    assert f" The service fee includes a small order fee of {small}." in asked["message"]
    # The rows of the card still make up the total.
    assert asked["order"]["service_fee"] == naira(price["service_fee_kobo"] + price["small_order_fee_kobo"])
    # Afterwards nothing says that only a restaurant is told.
    await approve(stack, body)
    assert "restaurant" not in seen[-1]["data"]["instruction"]

    draft = order_summary(order)
    assert f"service {draft['service_fee']} with a small order fee of {small}, VAT" in render(
        "create_order_draft", draft, "en"
    )
    usual = order_summary(await placed(stack, pay=False))
    assert usual["service_fee_includes"] is None
    assert f"service {usual['service_fee']}, VAT" in render("create_order_draft", usual, "en")
