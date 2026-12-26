"""Yummy and the last metres to the customer (contract 4.2): the estate, the house and the gate of an address go with an
order that Yummy places, can be changed afterwards, and tell the rider where a package is collected."""

from __future__ import annotations

import json
from typing import Any

import pytest
from gudmeal_api.domain.models import DeliveryAddress
from sqlalchemy import select

from conftest import LEKKI_ADDRESS, bearer
from gudmeal_agents.main import ChatAddress
from gudmeal_agents.store import ToolInvocation
from gudmeal_agents.tools.customer import deliver_to, way_to_the_door
from test_audit_fixes import a_dish, draft, say, use
from test_reliable_orders import approve, ask, get, placed, preview, why_not

DOOR = {"estate": "Friends Colony Estate", "building": "Block C, flat 4", "gate": "Second gate, code 4411"}
AT_HOME = {**LEKKI_ADDRESS, **DOOR, "instructions": "Call me first", "contact_phone": "+2348031234567"}
WHERE = "Block C, flat 4, 5 Bisola Durosinmi-Etti Drive, Friends Colony Estate, Lekki Phase 1, Lagos"
CHANGE = "change_delivery_instructions"


async def saved(stack, address: dict[str, Any] = AT_HOME) -> None:
    r = await stack["api"].post("/v1/me/addresses", json=address, headers=bearer("customer"))
    assert r.status_code == 201, r.text


def told_the_rider(order: dict[str, Any]) -> dict[str, Any]:
    keys = ("line1", "estate", "building", "gate", "instructions", "contact_phone")
    return {k: order["delivery_address"].get(k) for k in keys}


EVERYTHING = {k: AT_HOME[k] for k in ("line1", "estate", "building", "gate", "instructions", "contact_phone")}


def test_an_address_of_the_chat_is_an_address_of_the_server():
    """What the chat does not know gets lost on the way: the website and the app send the whole saved address."""
    ours, theirs = ChatAddress.model_json_schema(), DeliveryAddress.model_json_schema()
    limits = [
        {
            name: json.dumps(field.get("anyOf", field.get("maxLength")))
            for name, field in s["properties"].items()
        }
        for s in (ours, theirs)
    ]
    assert limits[0] == limits[1]
    assert set(ours["required"]) == set(theirs["required"])


# ------------------------------------------------------------------------------------ an order that Yummy places
@pytest.mark.parametrize("sent", [True, False], ids=["the address of the chat", "a saved address"])
async def test_an_order_keeps_the_estate_the_house_and_the_gate(stack, sent):
    if not sent:
        await saved(stack)
    [made] = await use(stack, draft(await a_dish(stack)), address=AT_HOME if sent else None)
    order = await get(stack, made["data"]["order_id"])
    assert told_the_rider(order) == EVERYTHING
    # The approval names the house and the estate; how to pass the gate is between the customer and the rider.
    body, _ = await ask(stack, "confirm_order", {"order_id": order["id"]})
    asked = preview(body)
    assert asked["deliver_to"] == WHERE and f"Delivering to {WHERE}. " in asked["message"]
    assert "4411" not in json.dumps(asked)
    # The model reads none of it.
    for secret in (*DOOR.values(), LEKKI_ADDRESS["line1"]):
        assert secret not in json.dumps(made)


@pytest.mark.parametrize("sent", [True, False], ids=["the address of the chat", "a saved address"])
async def test_the_rule_based_mode_orders_to_the_same_door(offline_stack, sent):
    if not sent:
        await saved(offline_stack)
    address = AT_HOME if sent else None
    plans = await say(offline_stack, "I have 15k, plan lunch for 3", address=address)
    assert "plan 1" in plans["reply"]
    body = await say(offline_stack, "the first one", address=address, thread=plans["thread_id"])
    assert preview(body)["deliver_to"] == WHERE
    order = await get(offline_stack, body["approval"]["preview"]["order"]["order_id"])
    assert told_the_rider(order) == EVERYTHING
    done = await approve(offline_stack, body)
    assert any(card["type"] == "payment_link" for card in done["cards"])


def test_where_an_order_goes_is_said_once():
    def where(**address: Any) -> str | None:
        return deliver_to({"fulfillment": "delivery", "delivery_address": address})

    # An older order knows only the street, and one from the search has its area in it.
    assert where(line1="12 Bisalla Road", area="Independence Layout", city="Enugu") == (
        "12 Bisalla Road, Independence Layout, Enugu"
    )
    assert where(line1="12 Bisalla Road, Independence Layout", area="Independence layout", city="Enugu") == (
        "12 Bisalla Road, Independence Layout, Enugu"
    )
    assert where(line1="Friends Colony Estate, Lekki", estate="Friends Colony Estate", building="4B") == (
        "4B, Friends Colony Estate, Lekki"
    )
    assert deliver_to({"fulfillment": "pickup", "delivery_address": AT_HOME}) is None


# ------------------------------------------------------------------------------------------- changing it afterwards
async def test_a_new_house_and_gate_are_approved_next_to_the_old_ones(stack):
    order = await placed(stack, delivery_address=AT_HOME)
    args = {"order_id": order["id"], "building": "Block D, flat 1", "gate": "Main gate"}
    body, _ = await ask(stack, CHANGE, args)
    assert preview(body)["message"] == (
        "House or flat: “Block D, flat 1”. Until now: “Block C, flat 4”. "
        "Gate: “Main gate”. Until now: “Second gate, code 4411”."
    )
    await approve(stack, body)
    now = told_the_rider(await get(stack, order["id"]))
    assert now == EVERYTHING | {"building": "Block D, flat 1", "gate": "Main gate"}
    # The audit does not say where anybody lives.
    async with stack["store"].sessions() as s:
        [kept] = (await s.execute(select(ToolInvocation))).scalars()
    assert {kept.args[k] for k in ("estate", "building", "gate", "instructions")} == {"[redacted]"}


async def test_an_empty_text_takes_a_part_of_the_address_away(stack):
    order = await placed(stack, delivery_address=AT_HOME)
    body, _ = await ask(stack, CHANGE, {"order_id": order["id"], "estate": "", "instructions": "Ring twice"})
    assert preview(body)["message"] == (
        "The estate will be removed. Until now: “Friends Colony Estate”. "
        "For the rider: “Ring twice”. Until now: “Call me first”."
    )
    await approve(stack, body)
    now = told_the_rider(await get(stack, order["id"]))
    assert now == EVERYTHING | {"estate": None, "instructions": "Ring twice"}


# ------------------------------------------------------------------------------------------------------- packages
async def a_package(stack) -> dict[str, Any]:
    """A package from the customer's saved address, booked in the chat."""
    await saved(stack)
    [quote] = await use(
        stack,
        (
            "get_parcel_quote",
            {
                "dropoff_address": "4 Herbert Macaulay Way, Yaba",
                "recipient_name": "Ngozi",
                "recipient_phone": "+2348055555555",
            },
        ),
    )
    body, seen = await ask(stack, "book_parcel", {"quote_id": quote["data"]["quote_id"]})
    await approve(stack, body)
    return await get(stack, seen[0]["data"]["order_id"])


async def test_the_rider_finds_the_house_where_a_package_is_collected(stack):
    package = await a_package(stack)
    pickup = package["parcel"]["pickup"]
    assert pickup["line1"] == LEKKI_ADDRESS["line1"] and pickup["area"] == "Lekki Phase 1"
    assert pickup["instructions"] == (
        "Block C, flat 4, Friends Colony Estate. Gate: Second gate, code 4411. Call me first"
    )


async def test_the_house_of_a_package_goes_into_its_instructions(stack):
    """The server keeps no estate, house or gate for the stop of a package."""
    package = await a_package(stack)
    message = why_not(*await ask(stack, CHANGE, {"order_id": package["id"], "gate": "Main gate"}))
    assert "put the estate, the house and the gate into the instructions" in message
    body, _ = await ask(stack, CHANGE, {"order_id": package["id"], "instructions": "Main gate, flat 2"})
    assert preview(body)["message"] == "For the rider: “Main gate, flat 2”."
    await approve(stack, body)
    assert (await get(stack, package["id"]))["parcel"]["dropoff"]["instructions"] == "Main gate, flat 2"


def test_the_way_to_the_door_fits_into_the_instructions_of_a_stop():
    assert way_to_the_door({"line1": "5 Bisola Drive"}) is None
    assert way_to_the_door({"building": "4B"}) == "4B"
    assert way_to_the_door({"gate": "Main gate", "instructions": " Call me "}) == "Gate: Main gate. Call me"
    assert len(way_to_the_door({**DOOR, "instructions": "x" * 300})) == 300
