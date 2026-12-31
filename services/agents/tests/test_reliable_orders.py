"""Yummy and "reliable orders" (ADR-0040): an order in the API's own words, cancelling while that is possible, the delivery
instructions, the kitchen's list, more time, sold-out items and our team's open alerts."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import select

from conftest import LEKKI_ADDRESS, bearer, last_tool_data, tool_call
from gudmeal_agents.agents import AGENTS, RouteDecision, keyword_route
from gudmeal_agents.api_client import ApiError
from gudmeal_agents.identity import Caller
from gudmeal_agents.main import build_registry
from gudmeal_agents.offline import OfflineModels, named_order, render
from gudmeal_agents.store import ToolInvocation
from gudmeal_agents.tools.customer import (
    CancelArgs,
    lagos_time,
    naira,
    order_news,
    order_summary,
    preview_cancel,
    with_allergies,
)
from gudmeal_agents.tools.operations import (
    AssignArgs,
    MoreTimeArgs,
    RestaurantOrdersArgs,
    list_restaurant_orders,
    preview_more_time,
    request_rider_assignment,
)
from gudmeal_agents.tools.registry import ToolError

SHOP = "/v1/partner/restaurants/r-jollof-junction"
JOLLOF = {
    "item_id": "jj-party-jollof",
    "quantity": 2,
    "selections": [{"group_id": "r-jollof-junction-protein", "choice_ids": ["chicken"]}],
    "notes": "Allergies: peanuts · less pepper",
}
OFADA = {"item_id": "jj-ofada", "quantity": 1}
RIDER = {
    "status": "rider_assigned",
    "rider_id": "demo-rider-1",
    "rider_name": "Chidi Okafor",
    "rider_phone": "+2348000000200",
    "rider_vehicle": "motorcycle",
}


# --------------------------------------------------------------------------------------------------- helpers
async def get(stack, order_id: str, who: str = "customer") -> dict[str, Any]:
    r = await stack["api"].get(f"/v1/orders/{order_id}", headers=bearer(who))
    assert r.status_code == 200, r.text
    return r.json()


async def placed(stack, *lines: dict, pay: bool = True, who: str = "customer", **quote: Any) -> dict:
    """An order at Jollof Junction, paid (unless `pay` is off) and so waiting for the shop."""
    api = stack["api"]

    async def post(path: str, body: dict) -> dict:
        r = await api.post(path, json=body, headers={**bearer(who), "Idempotency-Key": uuid.uuid4().hex})
        assert r.status_code < 300, r.text
        return r.json()

    where = {"fulfillment": "delivery", "delivery_address": LEKKI_ADDRESS | {"instructions": "Blue gate"}}
    if quote.get("fulfillment") == "pickup":
        where = {}
    body = {"restaurant_id": "r-jollof-junction", "lines": list(lines) or [JOLLOF], **where, **quote}
    order = await post("/v1/orders", {"quote_id": (await post("/v1/quotes", body))["id"]})
    if pay:
        reference = (await post(f"/v1/orders/{order['id']}/checkout", {}))["reference"]
        await api.post(f"/v1/dev/sandbox-checkout/{reference}/complete?outcome=success")
    return await get(stack, order["id"], who)


async def shop(stack, order_id: str, action: str, **body: Any) -> dict[str, Any]:
    """What the shop does on its own page."""
    r = await stack["api"].post(f"{SHOP}/orders/{order_id}/{action}", json=body, headers=bearer("owner"))
    assert r.status_code == 200, r.text
    return r.json()


async def later(stack, order_id: str, minutes: int) -> None:
    """Time passes for this order: all that happened to it happened this much earlier."""
    orders = stack["container"].repos.orders
    order = (await orders.get(order_id)).model_dump()
    back = timedelta(minutes=minutes)
    await orders.update(order_id, {k: v - back for k, v in order.items() if isinstance(v, datetime)})


async def nobody_found(stack) -> dict[str, Any]:
    """The shop has started on it, no rider takes it, and the customer has heard that they may cancel."""
    c = stack["container"]
    for rider in await c.repos.riders.find():
        await c.repos.riders.update(rider.uid, {"is_online": False})
    order = await placed(stack)
    await shop(stack, order["id"], "accept", prep_minutes=10)
    for minutes in (11, 20, 0):
        await later(stack, order["id"], minutes)
        await c.watch.run()
    return await get(stack, order["id"])


async def chat(stack, text: str, *, who: str = "customer", thread: str | None = None) -> dict[str, Any]:
    body = {"message": text, **({"thread_id": thread} if thread else {})}
    r = await stack["client"].post("/v1/chat", json=body, headers=bearer(who))
    assert r.status_code == 200, r.text
    return r.json()


async def ask(
    stack, tool: str, args: dict, *, who: str = "customer", agent: str = "customer"
) -> tuple[dict, list[dict]]:
    """One turn in which Yummy uses this tool: the answer of the chat, and what the tool said once it has run."""
    said: list[dict] = []

    def done(messages: list[Any]) -> AIMessage:
        said.append(last_tool_data(messages))
        return AIMessage(content="Done.")

    stack["models"].routes = [RouteDecision(agent=agent, intent="test", confidence=1)]
    stack["models"].steps = [tool_call(tool, args, f"call-{tool}"), done]
    return await chat(stack, "hello", who=who), said


async def answer(stack, body: dict, approved: bool = True, who: str = "customer") -> Any:
    return await stack["client"].post(
        f"/v1/chat/{body['thread_id']}/approval",
        json={"approved": approved, "tool_call_id": body["approval"]["tool_call_id"]},
        headers=bearer(who),
    )


async def approve(stack, body: dict, who: str = "customer") -> dict[str, Any]:
    r = await answer(stack, body, who=who)
    assert r.status_code == 200, r.text
    return r.json()


def preview(body: dict) -> dict[str, Any]:
    assert body["status"] == "approval_required", body
    return body["approval"]["preview"]


def why_not(body: dict, said: list[dict]) -> str:
    """The reason the tool gave for not doing it: nobody was asked to approve anything."""
    assert body["status"] == "completed", body
    return said[-1]["error"]["message"]


# --------------------------------------------------------------------------- the customer: how an order is going
async def test_an_order_is_told_in_the_words_of_the_api(stack):
    order = await placed(stack)
    body, [status] = await ask(stack, "get_order_status", {})
    told = status["data"]
    assert told["status_label"] == order["progress"]["label"] == "Sent to restaurant"
    assert told["estimated_arrival"] == lagos_time(order["estimated_delivery_at"])
    assert told["items"] == ["2 × Party Jollof Rice (Choose your protein: Fried chicken)"]
    assert told["can_cancel"] is True and told["cancel_note"] == "Free until the restaurant accepts."
    assert told["can_change_instructions"] is True
    # Nothing is wrong, so nothing is said about it.
    assert not {"late", "promised_arrival", "waiting", "called_off"} & set(told)
    assert body["cards"] == [{"type": "order_status", "order": told}]
    # Where the customer lives stays out of what the model reads.
    assert "Blue gate" not in json.dumps(told) and LEKKI_ADDRESS["line1"] not in json.dumps(told)


async def test_no_rider_a_late_order_and_the_offer_to_cancel(stack):
    order = await nobody_found(stack)
    for tool in ("get_order_status", "get_delivery_tracking"):
        _, [answered] = await ask(stack, tool, {"order_id": order["id"]})
        told = answered["data"]
        assert told["status_label"] == "Finding a rider"
        assert told["waiting"] == order["waiting"]["text"]
        assert "cancel and get all your money back" in told["waiting"]
        assert told["can_cancel"] is True and told["cancel_note"] == "You get all your money back."
        assert told["late"] is True
        assert told["estimated_arrival"] == lagos_time(order["estimated_delivery_at"])
        assert told["promised_arrival"] == lagos_time(order["promised_delivery_at"])
        assert told["rider"] is None


async def test_why_an_order_was_called_off_and_no_arrival_for_it(stack):
    order = await placed(stack)
    await shop(stack, order["id"], "reject", reason="The kitchen is closed")
    _, [status] = await ask(stack, "get_order_status", {"order_id": order["id"]})
    told = status["data"]
    assert told["called_off"] == "Jollof Junction could not take your order: the kitchen is closed."
    assert (await get(stack, order["id"]))["estimated_delivery_at"] is None
    assert told["estimated_arrival"] is None and "cancel_note" not in told
    _, [tracked] = await ask(stack, "get_delivery_tracking", {"order_id": order["id"]})
    assert tracked["data"]["estimated_arrival"] is None
    assert tracked["data"]["called_off"] == told["called_off"]
    _, [mine] = await ask(stack, "list_my_orders", {})
    [row] = mine["data"]["orders"]
    assert row["called_off"] == told["called_off"] and row["status_label"] == told["status_label"]


async def test_the_name_of_the_rider_but_never_their_number(stack):
    order = await placed(stack)
    await stack["container"].repos.orders.update(order["id"], RIDER)
    assert (await get(stack, order["id"]))["rider"]["phone"] == RIDER["rider_phone"]
    for tool in ("get_order_status", "get_delivery_tracking"):
        body, [told] = await ask(stack, tool, {"order_id": order["id"]})
        assert told["data"]["rider"] == "Chidi Okafor"
        assert RIDER["rider_phone"] not in json.dumps([told, body])


async def test_an_unpaid_order_says_where_it_is_paid_and_promises_no_time(stack):
    """What the price check worked out counts from the payment, and nobody knows when that comes."""
    order = await placed(stack, pay=False)
    assert order["estimated_delivery_at"]
    this = {"order_id": order["id"]}
    for tool in ("get_order_status", "get_delivery_tracking"):
        _, [said] = await ask(stack, tool, this)
        told = said["data"]
        assert told["estimated_arrival"] is None and told["pay_on_screen"] == "order"
        assert render(tool, told, "en").endswith(" You can pay on the page of your order.")
        assert render(tool, told, "pcm").endswith(" You fit pay for the page of your order.")
    # Where they decide about it, they see what it would be.
    body, _ = await ask(stack, "confirm_order", this)
    assert preview(body)["order"]["estimated_arrival"] == lagos_time(order["estimated_delivery_at"])
    # Friends who split the bill pay on the page of their group.
    shared = order | {"group_order_id": "g1", "actions": order["actions"] | {"pay": False}}
    assert order_news(shared)["pay_on_screen"] == "group"
    paid = await placed(stack)
    assert "pay_on_screen" not in order_news(paid)


async def test_the_rider_is_outside(stack):
    order = await placed(stack)
    there = RIDER | {"status": "in_transit", "arrived_at_door_at": datetime.now(UTC)}
    await stack["container"].repos.orders.update(order["id"], there)
    for tool in ("get_order_status", "get_delivery_tracking"):
        _, [said] = await ask(stack, tool, {"order_id": order["id"]})
        told = said["data"]
        assert told["rider_is_there"] == "The rider is outside." and told["estimated_arrival"] is None
        assert "The rider is outside. Give them your delivery code when you have your order." in render(
            tool, told, "en"
        )
    # Not any more once they have it.
    await stack["container"].repos.orders.update(order["id"], {"status": "delivered"})
    assert "rider_is_there" not in order_news(await get(stack, order["id"]))


async def test_an_order_to_collect_that_is_ready(stack):
    order = await placed(stack, fulfillment="pickup")
    await stack["container"].repos.orders.update(order["id"], {"status": "preparing"})
    _, [said] = await ask(stack, "get_order_status", {"order_id": order["id"]})
    assert said["data"]["estimated_arrival"]
    await stack["container"].repos.orders.update(order["id"], {"status": "ready_for_pickup"})
    for tool in ("get_order_status", "get_delivery_tracking"):
        _, [said] = await ask(stack, tool, {"order_id": order["id"]})
        assert said["data"]["estimated_arrival"] is None  # it is there, and the time was before


OLD_ANSWER = {
    "id": "o1",
    "short_code": "AB12CD",
    "status": "paid",
    "restaurant_name": "Mama Put",
    "lines": [],
}


def test_an_answer_without_the_new_fields_is_still_understood():
    assert order_news(OLD_ANSWER) == {}
    assert order_summary(OLD_ANSWER)["estimated_arrival"] is None
    empty = {"actions": None, "waiting": None, "cancellation": None, "cancel_note": None, "late": False}
    assert order_news(OLD_ANSWER | empty) == {}


def test_a_late_kitchen_is_not_told_as_a_late_delivery():
    """`late` in the shop's own view is about its kitchen; it has no promised time for the customer's door."""
    order = {"status": "preparing", "late": True, "promised_delivery_at": "2026-12-24T13:05:00Z"}
    assert "late" not in order_news({**order, "audience": "restaurant"})
    assert order_news({**order, "audience": "customer"})["late"] is True
    assert order_news({**order, "audience": "staff"})["late"] is True


# --------------------------------------------------------------------------------------- the customer: cancelling
async def test_cancelling_is_approved_once(stack):
    order = await placed(stack)
    body, said = await ask(stack, "cancel_order", {"order_id": order["id"]})
    asked = preview(body)
    assert asked["title"] == f"Cancel order {order['short_code']} from Jollof Junction?"
    assert asked["message"] == "Free until the restaurant accepts."
    assert asked["order"]["order_id"] == order["id"]
    assert (await get(stack, order["id"]))["status"] == "submitted_to_restaurant"  # nothing has happened yet
    done = await approve(stack, body)
    assert said[-1]["data"]["called_off"] == "You cancelled this order."
    assert [c["type"] for c in done["cards"]] == ["order_status"]
    assert (await get(stack, order["id"]))["cancellation"]["by"] == "customer"
    assert (await answer(stack, body)).status_code == 409  # a second press


async def test_a_declined_cancellation_changes_nothing(stack):
    order = await placed(stack)
    body, said = await ask(stack, "cancel_order", {"order_id": order["id"]})
    assert (await answer(stack, body, approved=False)).status_code == 200
    assert said[-1]["declined"] is True
    assert (await get(stack, order["id"]))["status"] == "submitted_to_restaurant"


async def test_no_approval_is_asked_for_what_can_no_longer_be_cancelled(stack):
    order = await placed(stack)
    await shop(stack, order["id"], "accept", prep_minutes=20)
    await later(stack, order["id"], 10)  # some shops give the customer a few minutes after they accepted
    note = (await get(stack, order["id"]))["cancel_note"]
    assert note == "The restaurant has started on it. Write to us if something is wrong."
    assert why_not(*await ask(stack, "cancel_order", {"order_id": order["id"]})) == note
    await stack["container"].repos.orders.update(order["id"], RIDER | {"status": "picked_up"})
    message = why_not(*await ask(stack, "cancel_order", {"order_id": order["id"]}))
    assert message == "Your rider already has it. Write to us if something is wrong."
    # Delivered: the API has no more to say about cancelling.
    await stack["container"].repos.orders.update(order["id"], {"status": "delivered"})
    assert (await get(stack, order["id"]))["cancel_note"] is None
    message = why_not(*await ask(stack, "cancel_order", {"order_id": order["id"]}))
    assert "can no longer be cancelled here" in message and "Support tab" in message
    assert (await get(stack, order["id"]))["status"] == "delivered"


async def test_what_was_called_off_says_why_instead(stack):
    order = await placed(stack)
    await shop(stack, order["id"], "reject", reason="The kitchen is closed")
    message = why_not(*await ask(stack, "cancel_order", {"order_id": order["id"]}))
    assert message == "Jollof Junction could not take your order: the kitchen is closed."


async def test_the_shop_accepts_before_the_customer_has_approved(stack):
    order = await placed(stack)
    body, said = await ask(stack, "cancel_order", {"order_id": order["id"]})
    preview(body)
    await shop(stack, order["id"], "accept", prep_minutes=20)
    await later(stack, order["id"], 10)
    await approve(stack, body)
    assert said[-1]["error"]["message"].startswith("The restaurant has started on it.")
    assert (await get(stack, order["id"]))["status"] == "restaurant_accepted"


async def test_without_a_rider_the_customer_gets_everything_back(stack):
    order = await nobody_found(stack)
    body, said = await ask(stack, "cancel_order", {"order_id": order["id"]}, agent="support")
    assert preview(body)["message"] == "You get all your money back."
    await approve(stack, body)
    assert said[-1]["data"]["called_off"] == "You cancelled this order."
    assert stack["container"].sandbox.refunds


async def test_an_unpaid_order_is_cancelled_without_a_word_about_money(stack):
    order = await placed(stack, pay=False)
    body, _ = await ask(stack, "cancel_order", {"order_id": order["id"]})
    assert "message" not in preview(body)
    await approve(stack, body)
    assert (await get(stack, order["id"]))["status"] == "cancelled"


async def test_an_answer_without_actions_is_not_cancelled():
    async def order(path: str) -> dict:
        return OLD_ANSWER

    ctx = SimpleNamespace(api=SimpleNamespace(get=order))
    with pytest.raises(ToolError, match="can no longer be cancelled here"):
        await preview_cancel(CancelArgs(order_id="o1"), ctx)


# ------------------------------------------------------------------------- the customer: delivery instructions
async def test_new_delivery_instructions_are_approved_next_to_the_old_ones(stack):
    order = await placed(stack)
    args = {"order_id": order["id"], "instructions": "Call at the gate", "contact_phone": "+234 803 555 0101"}
    body, said = await ask(stack, "change_delivery_instructions", args, agent="delivery")
    asked = preview(body)
    assert asked["title"] == f"Change the delivery instructions of order {order['short_code']}?"
    assert asked["message"] == (
        "For the rider: “Call at the gate”. Until now: “Blue gate”. The rider calls +234 803 555 0101."
    )
    assert (await get(stack, order["id"]))["delivery_address"]["instructions"] == "Blue gate"
    await approve(stack, body)
    assert said[-1]["data"]["short_code"] == order["short_code"]
    address = (await get(stack, order["id"]))["delivery_address"]
    assert address["instructions"] == "Call at the gate"
    assert address["contact_phone"].replace(" ", "") == "+2348035550101"
    # What the audit keeps of it holds neither the way to the customer nor a number.
    async with stack["store"].sessions() as s:
        [saved] = (await s.execute(select(ToolInvocation))).scalars()
    assert saved.tool == "change_delivery_instructions" and saved.args["order_id"] == order["id"]
    assert saved.args["instructions"] == saved.args["contact_phone"] == "[redacted]"
    assert (await answer(stack, body)).status_code == 409


async def test_only_what_is_given_changes_and_an_empty_text_removes(stack):
    order = await placed(stack)
    change = "change_delivery_instructions"
    body, _ = await ask(stack, change, {"order_id": order["id"], "contact_phone": "08035550101"})
    assert preview(body)["message"] == "The rider calls 08035550101."
    await approve(stack, body)
    assert (await get(stack, order["id"]))["delivery_address"]["instructions"] == "Blue gate"
    body, _ = await ask(stack, change, {"order_id": order["id"], "instructions": ""})
    assert preview(body)["message"] == (
        "The instructions for the rider will be removed. Until now: “Blue gate”."
    )
    await approve(stack, body)
    assert not (await get(stack, order["id"]))["delivery_address"]["instructions"]


async def test_instructions_that_cannot_be_changed_are_not_asked_about(stack):
    change = "change_delivery_instructions"
    order = await placed(stack)
    message = why_not(*await ask(stack, change, {"order_id": order["id"]}))
    assert message.startswith("Nothing to change")
    message = why_not(*await ask(stack, change, {"order_id": order["id"], "contact_phone": "0803"}))
    assert "contact_phone" in message
    collected = await placed(stack, OFADA, fulfillment="pickup")
    message = why_not(*await ask(stack, change, {"order_id": collected["id"], "instructions": "Blue gate"}))
    assert message == "The delivery instructions of this order can no longer be changed."


# ----------------------------------------------------------------------------------------------- the kitchen
async def kitchen(stack, **args: Any) -> dict[str, Any]:
    body, [listed] = await ask(stack, "list_restaurant_orders", args, who="owner", agent="restaurant")
    assert body["status"] == "completed"
    return listed["data"]


async def test_the_kitchen_reads_allergies_first_then_options_and_notes(stack):
    order = await placed(stack, JOLLOF, OFADA)
    listed = await kitchen(stack)
    [row] = listed["orders"]
    assert listed["count"] == 1
    assert next(iter(row)) == "ALLERGIES" and row["ALLERGIES"] == ["peanuts"]
    assert row["items"] == [
        {
            "item_id": "jj-party-jollof",
            "item": "2 × Party Jollof Rice (Choose your protein: Fried chicken). "
            "Note: Allergies: peanuts · less pepper",
        },
        {"item_id": "jj-ofada", "item": "1 × Ofada Rice & Ayamase"},
    ]
    assert 0 < row["minutes_left_to_answer"] <= 8
    assert row["possible"] == ["accept_order", "reject_order"]
    assert not {"ready_by", "late", "rider", "called_off"} & set(row)
    # Less than a minute left is still said.
    soon = datetime.now(UTC) + timedelta(seconds=30)
    await stack["container"].repos.orders.update(order["id"], {"accept_by": soon})
    assert (await kitchen(stack))["orders"][0]["minutes_left_to_answer"] == 0


async def test_what_the_kitchen_must_finish_and_by_when(stack):
    cooking = await placed(stack)
    await shop(stack, cooking["id"], "accept", prep_minutes=20)
    new = await placed(stack, OFADA)
    listed = await kitchen(stack)
    assert [o["order_id"] for o in listed["orders"]] == [new["id"], cooking["id"]]  # without an answer first
    row = listed["orders"][1]
    view = (await stack["api"].get(f"{SHOP}/orders", headers=bearer("owner"))).json()
    due = next(o["ready_by"] for o in view if o["id"] == cooking["id"])
    assert row["ready_by"] == lagos_time(due) and "late" not in row and "minutes_left_to_answer" not in row
    assert row["possible"] == ["reject_order", "add_more_time"]
    await later(stack, cooking["id"], 30)
    row = next(o for o in (await kitchen(stack))["orders"] if o["order_id"] == cooking["id"])
    assert row["late"] is True
    await shop(stack, cooking["id"], "ready")
    row = next(o for o in (await kitchen(stack))["orders"] if o["order_id"] == cooking["id"])
    assert row["ready_since"] and not {"ready_by", "late"} & set(row)


async def test_the_kitchens_list_holds_no_codes_numbers_or_customers(stack):
    order = await placed(stack)
    c = stack["container"]
    await c.repos.orders.update(order["id"], RIDER | {"arrived_at_shop_at": datetime.now(UTC)})
    # A shop whose riders have to say a code: it is for the till, not for a chat.
    [view] = (await stack["api"].get(f"{SHOP}/orders", headers=bearer("owner"))).json()
    assert "pickup_code" in view and view["customer_name"]
    listed = await kitchen(stack)
    [row] = listed["orders"]
    assert row["rider"] == "Chidi Okafor" and row["rider_is_here"] is True and "rider_minutes_away" not in row
    said = json.dumps(listed)
    assert "pickup_code" not in said and "+234" not in said and view["customer_name"] not in said
    # Once it is on its way the order still holds the time at which the rider came to the counter.
    await c.repos.orders.update(order["id"], {"status": "in_transit"})
    [row] = (await kitchen(stack))["orders"]
    assert row["rider"] == "Chidi Okafor" and "rider_is_here" not in row


async def test_the_shop_can_ask_why_an_order_is_gone(stack):
    order = await placed(stack)
    await shop(stack, order["id"], "reject", reason="No light")
    assert (await kitchen(stack)) == {"restaurant_id": "r-jollof-junction", "count": 0, "orders": []}
    [row] = (await kitchen(stack, status="called_off"))["orders"]
    assert row["called_off"] == "You could not fulfil this order: no light." and "ready_by" not in row


async def test_a_kitchens_list_without_the_new_fields_is_still_read():
    line = {"item_id": "i1", "name": "Ofada rice", "quantity": 1}
    placed_at = "2026-12-24T13:05:00Z"
    old = {
        "id": "o1",
        "short_code": "AB12CD",
        "status": "preparing",
        "created_at": placed_at,
        "lines": [line],
    }

    async def orders(path: str, **params: Any) -> list[dict]:
        return [old]

    ctx = SimpleNamespace(api=SimpleNamespace(get=orders))
    answered = await list_restaurant_orders(RestaurantOrdersArgs(restaurant_id="r1"), ctx)
    assert answered.data["orders"] == [
        {
            "order_id": "o1",
            "short_code": "AB12CD",
            "status": "preparing",
            "items": [{"item_id": "i1", "item": "1 × Ofada rice"}],
            "placed": lagos_time(placed_at),
        }
    ]
    more = MoreTimeArgs(order_id="o1", minutes=10, restaurant_id="r1")
    with pytest.raises(ToolError, match="can't be done with order AB12CD now"):
        await preview_more_time(more, ctx)


async def test_accepting_shows_the_allergies_before_anything_else(stack):
    order = await placed(stack, JOLLOF, OFADA)
    args = {"order_id": order["id"], "prep_minutes": 20}
    body, said = await ask(stack, "accept_order", args, who="owner", agent="restaurant")
    asked = preview(body)
    assert asked["title"] == f"Accept order {order['short_code']}?"
    assert asked["message"] == (
        "ALLERGIES: peanuts. Preparation time: 20 minutes. "
        "2 × Party Jollof Rice (Choose your protein: Fried chicken). Note: Allergies: peanuts · less pepper; "
        "1 × Ofada Rice & Ayamase"
    )
    await approve(stack, body, who="owner")
    done = said[-1]["data"]
    assert set(done) == {"order_id", "short_code", "status", "ready_by"} and done["ready_by"]
    body, said = await ask(stack, "accept_order", args, who="owner", agent="restaurant")
    assert order["short_code"] in why_not(body, said)  # it has been accepted already


async def test_more_time_is_approved_and_counts_once(stack):
    order = await placed(stack)
    args = {"order_id": order["id"], "minutes": 15}
    ask_for = {"who": "owner", "agent": "restaurant"}
    why_not(*await ask(stack, "add_more_time", args, **ask_for))  # not before it is accepted
    before = await shop(stack, order["id"], "accept", prep_minutes=20)
    body, said = await ask(stack, "add_more_time", args, **ask_for)
    asked = preview(body)
    assert asked["title"] == f"Add 15 minutes to order {order['short_code']}?"
    assert asked["message"] == (
        f"It should be ready by {lagos_time(before['ready_by'])}. We tell the customer that it takes longer."
    )
    assert (await stack["container"].repos.orders.get(order["id"])).prep_minutes == 20
    await approve(stack, body, who="owner")
    until = datetime.fromisoformat(before["ready_by"]) + timedelta(minutes=15)
    assert said[-1]["data"]["ready_by"] == lagos_time(until.isoformat())
    assert (await answer(stack, body, who="owner")).status_code == 409  # a second press
    assert (await stack["container"].repos.orders.get(order["id"])).prep_minutes == 35


async def test_more_time_for_two_orders_in_one_message_is_added_to_each_once(stack):
    orders = [await placed(stack), await placed(stack, OFADA)]
    for order in orders:
        await shop(stack, order["id"], "accept", prep_minutes=20)

    async def minutes() -> list[int]:
        return [(await stack["container"].repos.orders.get(o["id"])).prep_minutes for o in orders]

    calls = [
        {"name": "add_more_time", "args": {"order_id": o["id"], "minutes": 10}, "id": f"call-{o['id']}"}
        for o in orders
    ]
    stack["models"].routes = [RouteDecision(agent="restaurant", intent="test", confidence=1)]
    stack["models"].steps = [AIMessage(content="", tool_calls=calls), AIMessage(content="Done.")]
    body = await chat(stack, "Give both orders 10 more minutes", who="owner")
    for order in orders:  # a question for each of them, and nothing happens before the last answer
        assert preview(body)["title"] == f"Add 10 minutes to order {order['short_code']}?"
        assert await minutes() == [20, 20]
        body = await approve(stack, body, who="owner")
    assert body["status"] == "completed" and await minutes() == [30, 30]


async def test_too_much_more_time_says_what_the_shop_can_do(stack):
    order = await placed(stack)
    await shop(stack, order["id"], "accept", prep_minutes=20)
    said: list[dict] = []
    for _ in range(3):
        args = {"order_id": order["id"], "minutes": 60}
        body, said = await ask(stack, "add_more_time", args, who="owner", agent="restaurant")
        await approve(stack, body, who="owner")
        if "error" in said[-1]:
            break
    assert "You can add at most" in said[-1]["error"]["message"]


async def test_turning_an_order_down_switches_off_what_is_sold_out(stack):
    order = await placed(stack, JOLLOF, OFADA)
    items = stack["container"].repos.items
    args = {"order_id": order["id"], "reason": "The ofada is finished", "sold_out_item_ids": ["jj-dodo"]}
    ask_for = {"who": "owner", "agent": "restaurant"}
    message = why_not(*await ask(stack, "reject_order", args, **ask_for))
    assert message == "Not in this order: jj-dodo"  # the API would pass over it without a word
    args["sold_out_item_ids"] = ["jj-ofada"]
    body, said = await ask(stack, "reject_order", args, **ask_for)
    asked = preview(body)
    assert asked["title"] == f"Reject order {order['short_code']}?"
    assert asked["message"] == (
        "The customer gets all their money back and reads your reason: “The ofada is finished”. "
        "Sold out on your menu from now on: Ofada Rice & Ayamase."
    )
    assert (await items.get("jj-ofada")).is_available  # nothing has happened yet
    await approve(stack, body, who="owner")
    assert said[-1]["data"]["switched_off"] == ["Ofada Rice & Ayamase"]
    assert not (await items.get("jj-ofada")).is_available
    assert (await items.get("jj-party-jollof")).is_available
    assert (await get(stack, order["id"]))["cancellation"]["by"] == "shop"


async def test_a_shop_that_cannot_finish_an_order_tells_the_customer(stack):
    order = await placed(stack)
    await shop(stack, order["id"], "accept", prep_minutes=20)
    args = {"order_id": order["id"], "reason": "No light"}
    body, said = await ask(stack, "reject_order", args, who="owner", agent="restaurant")
    assert preview(body)["title"] == f"Tell the customer you can't fulfil order {order['short_code']}?"
    await approve(stack, body, who="owner")
    assert "switched_off" not in said[-1]["data"] and "ready_by" not in said[-1]["data"]
    assert (await get(stack, order["id"]))["cancellation"]["text"].startswith(
        "Jollof Junction could not finish your order"
    )
    body, said = await ask(stack, "reject_order", args, who="owner", agent="restaurant")
    assert "called off" in why_not(body, said)


async def test_the_kitchen_hears_of_an_allergy_that_was_named_in_the_chat(offline_stack):
    api = offline_stack["api"]
    await api.post("/v1/me/addresses", json=LEKKI_ADDRESS, headers=bearer("customer"))
    plans = await chat(offline_stack, "I'm allergic to peanuts. I have 15k, plan lunch for 2")
    body = await chat(offline_stack, "plan 1", thread=plans["thread_id"])
    assert "The shop is told: Allergies: peanuts. Delivering to " in preview(body)["message"]
    order = await get(offline_stack, preview(body)["order"]["order_id"])
    assert [ln["notes"] for ln in order["lines"]] == [
        "Allergies: peanuts",
        *[None] * (len(order["lines"]) - 1),
    ]


def test_the_note_about_allergies_comes_first_and_fits():
    lines = [{"item_id": "a", "notes": "less pepper " * 20}, {"item_id": "b", "notes": None}]
    first, second = with_allergies(lines, ["peanuts", "shellfish"])
    assert (
        first["notes"].startswith("Allergies: peanuts, shellfish · less pepper")
        and len(first["notes"]) == 200
    )
    assert second == lines[1] and lines[0]["notes"].startswith("less")
    assert with_allergies(lines, []) is lines and with_allergies([], ["peanuts"]) == []


# ------------------------------------------------------------------------------------------ an order by its code
async def named_and_newer(stack) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two orders on their way. The code of the older one is always the same, so that it looks like a code."""
    older, newer = await placed(stack), await placed(stack)
    await stack["container"].repos.orders.update(older["id"], {"short_code": "55ZPQV"})
    return older, newer


async def test_the_tools_find_an_order_by_its_code(stack):
    """It is what people read on their screens. The agent that says where an order is can't look it up in a list."""
    older, _ = await named_and_newer(stack)
    for tool, agent in (("get_order_status", "support"), ("get_delivery_tracking", "delivery")):
        for named in ("55ZPQV", "55zpqv", older["id"]):
            _, [said] = await ask(stack, tool, {"order_id": named}, agent=agent)
            assert said["data"]["order_id"] == older["id"] and "others_going_on" not in said["data"]
    asked = {"order_id": "55ZPQV"}
    # Somebody else's order is not there for them, whatever its code.
    for who, way_on in (
        ("customer2", "Please check the code: it is on the page of the order"),
        ("owner", "The orders of your shop are in the partner dashboard"),
        ("support", "Our team finds any order by its code on the Customers page of the Command Centre"),
    ):
        message = why_not(*await ask(stack, "get_order_status", asked, who=who, agent="support"))
        assert message == f"I can't find order 55ZPQV among your orders. {way_on}"


async def test_an_order_that_is_named_by_its_code_without_a_model(offline_stack):
    """The newest one is not always the one they mean, above all when they cancel it."""
    stack = offline_stack
    older, newer = await named_and_newer(stack)
    for message in ("where is order 55ZPQV?", "55zpqv", "is my order 55ZPQV ready?", "what about 55ZPQV"):
        said = (await chat(stack, message))["reply"]
        assert "55ZPQV" in said and newer["short_code"] not in said, message
    body = await chat(stack, "please cancel order 55ZPQV")
    assert body["approval"]["tool"] == "cancel_order" and "55ZPQV" in preview(body)["title"]
    assert preview(body)["order"]["order_id"] == older["id"]
    said = (await chat(stack, "cancel order 55ZPQX"))["reply"]
    assert "I can't find order 55ZPQX among your orders." in said


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ("cancel order 55ZPQV", "55ZPQV"),
        ("abeg where is 55zpqv?", "55ZPQV"),
        ("55ZPQV", "55ZPQV"),
        ("Where is order KMNPQR", "KMNPQR"),
        ("what about #kmnpqr", "KMNPQR"),
        ("any news of package no. 7K2M9Q?", "7K2M9Q"),
        ("what is my order status", None),
        ("WHERE IS MY ORDER? THE ORDER NUMBER PLEASE", None),
        ("cancel my order of 2packs garri", None),
        ("my name is SUNDAY, where is my order?", None),
        ("I used FRESH5, where is my order?", None),
        ("where is my order? call me on 0803 555 6677", None),
        ("what about my request HELP-7K2M9Q", None),
    ],
)
def test_which_words_are_the_code_of_an_order(message, code):
    assert named_order(message) == code


# -------------------------------------------------------------------------------------------------- our team
async def test_open_alerts_are_read_without_phone_numbers(stack):
    order = await placed(stack)
    r = await stack["api"].post(
        "/v1/admin/incidents",
        json={
            "title": "Flood on Admiralty Way",
            "description": "Riders can't pass",
            "priority": "high",
            "order_id": order["id"],
        },
        headers=bearer("ops"),
    )
    assert r.status_code == 201, r.text
    alerts = (await stack["api"].get("/v1/admin/alerts", headers=bearer("ops"))).json()
    _, [listed] = await ask(stack, "list_open_alerts", {}, who="ops", agent="admin")
    told = listed["data"]
    assert told["counts"] == alerts["counts"] and told["counts"]["high"] == 1
    [alert] = told["alerts"]
    assert (alert["title"], alert["priority"]) == ("Flood on Admiralty Way", "high")
    assert "Riders can't pass" in alert["text"] and alert["order_code"] == order["short_code"]
    assert "phone" not in json.dumps(told) and "+234" not in json.dumps(told)
    _, [overview] = await ask(stack, "get_admin_overview", {}, who="ops", agent="admin")
    assert overview["data"]["open_alerts"] == alerts["counts"]


def test_who_may_use_the_new_tools():
    registry = build_registry()
    everyone = {"customer", "rider", "restaurant_owner", "restaurant_manager", "restaurant_staff"}
    team = {"support_agent", "operations_manager", "finance_manager", "marketing_manager", "super_admin"}

    def roles(tool: str) -> set[str]:
        return {
            r for r in everyone | team if registry.get(tool).permitted(Caller(uid="x", roles=frozenset({r})))
        }

    # As on the API: support:manage or payments:read.
    assert roles("list_open_alerts") == team - {"marketing_manager"}
    assert roles("add_more_time") == {"restaurant_owner", "restaurant_manager", "restaurant_staff"}
    assert "customer" in roles("change_delivery_instructions")
    alerts, more, change = (
        registry.get(n) for n in ("list_open_alerts", "add_more_time", "change_delivery_instructions")
    )
    assert not alerts.mutating and not alerts.requires_approval
    assert all(t.mutating and t.requires_approval and t.preview for t in (more, change))


def test_every_agent_that_tells_about_an_order_can_also_cancel_it():
    """The payment agent as well: "cancel it, I want my money back" goes there."""
    tell = {name for name, agent in AGENTS.items() if "get_order_status" in agent.tools}
    assert tell == {"customer", "support", "payment", "delivery"}
    for name in tell:
        assert "cancel_order" in AGENTS[name].tools and "can_cancel" in AGENTS[name].instructions
    assert all("change_delivery_instructions" in AGENTS[name].tools for name in tell - {"payment"})
    assert "ALLERGIES" in AGENTS["restaurant"].instructions


async def test_a_rider_who_does_not_suit_is_explained():
    """The assistant never assigns them anyway: that is for a person, on the page of the order."""

    async def refuse(path: str, body: dict) -> dict:
        assert "override" not in body
        problems = {"problems": ["They are offline", "They carry two orders already"]}
        raise ApiError(409, code, text, problems)

    ctx = SimpleNamespace(api=SimpleNamespace(post=refuse))
    args = AssignArgs(order_id="o1", rider_uid="demo-rider-1", reason="nearest")
    code, text = "rider_not_suitable", "Chidi Okafor may not be right for this delivery"
    with pytest.raises(ToolError) as e:
        await request_rider_assignment(args, ctx)
    assert "this delivery. They are offline. They carry two orders already. Choose" in e.value.message
    text += ". They are offline. They carry two orders already."  # as the server says it now
    with pytest.raises(ToolError) as e:
        await request_rider_assignment(args, ctx)
    assert "this delivery. They are offline. They carry two orders already. Choose" in e.value.message
    code = "order_taken"
    with pytest.raises(ApiError):
        await request_rider_assignment(args, ctx)


@pytest.mark.parametrize(
    ("text", "roles", "agent"),
    [
        ("we need more time for order AB12CD", {"customer", "restaurant_owner"}, "restaurant"),
        ("give that one 10 more minutes", {"customer", "restaurant_staff"}, "restaurant"),
        ("any open alerts about riders?", {"customer", "operations_manager"}, "admin"),
        ("can I get more time to pay?", {"customer"}, "payment"),
        ("tell the rider to call at the gate", {"customer"}, "delivery"),
        ("cancel my order", {"customer"}, "customer"),
    ],
)
def test_new_requests_reach_the_right_agent(text, roles, agent):
    assert keyword_route(text, Caller(uid="x", roles=frozenset(roles))).agent == agent


# ------------------------------------------------------------------------------------------ the rule-based mode
LATE = {
    "order_id": "o1",
    "short_code": "MX8DDT",
    "restaurant": "Jollof Junction",
    "status": "restaurant_accepted",
    "status_label": "Finding a rider",
    "fulfillment": "delivery",
    "estimated_arrival": "2:20 PM",
    "late": True,
    "promised_arrival": "2:05 PM",
}
WAITING = "We are still looking for a rider. You can keep waiting, or cancel and get all your money back."


def test_the_rule_based_mode_says_what_the_api_says():
    assert render("get_order_status", LATE, "en") == (
        "Order MX8DDT from Jollof Junction: Finding a rider. It should arrive about 2:20 PM. "
        "Sorry, that is later than the 2:05 PM we promised."
    )
    assert "e don pass the 2:05 PM wey we promise" in render("get_delivery_tracking", LATE, "pcm")
    offered = render("get_order_status", LATE | {"waiting": WAITING, "can_cancel": True}, "en")
    assert WAITING + " To cancel, say 'cancel it'." in offered
    assert "To cancel" not in render("get_order_status", LATE | {"can_cancel": True}, "en")
    riding = LATE | {
        "status": "in_transit",
        "status_label": "On the way",
        "late": None,
        "rider": "Chidi Okafor",
    }
    assert render("get_order_status", riding, "en").endswith("about 2:20 PM. Your rider is Chidi Okafor.")
    done = riding | {"status": "completed", "status_label": "Completed", "estimated_arrival": None}
    assert render("get_order_status", done, "en") == "Order MX8DDT from Jollof Junction: Completed."
    mine = riding | {"fulfillment": "pickup", "rider": None}
    assert "It should be ready about 2:20 PM." in render("get_order_status", mine, "en")
    why = "Jollof Junction could not take your order: no light."
    off = done | {"status": "refunded", "status_label": "Refunded", "called_off": why}
    assert render("cancel_order", off, "en") == f"Order MX8DDT from Jollof Junction: Refunded. {why}"


async def test_the_rule_based_mode_cancels_after_approval(offline_stack):
    order = await placed(offline_stack)
    where = await chat(offline_stack, "where is my order?")
    assert "It should arrive about " in where["reply"] and "cancel" not in where["reply"]
    assert "cancel" not in (await chat(offline_stack, "don't cancel my order"))["reply"]
    body = await chat(offline_stack, "abeg cancel it", thread=where["thread_id"])
    assert body["approval"]["tool"] == "cancel_order"
    assert preview(body)["message"] == "Free until the restaurant accepts."
    done = await approve(offline_stack, body)
    [refund] = (
        await offline_stack["api"].get(f"/v1/orders/{order['id']}/refunds", headers=bearer("customer"))
    ).json()
    assert f"You cancelled this order. Refund of {naira(refund['amount_kobo'])}: " in done["reply"]
    assert done["reply"].endswith(refund["text"])
    assert (await get(offline_stack, order["id"]))["cancellation"]["by"] == "customer"


async def test_the_rule_based_mode_understands_the_offer_in_the_words_of_the_app(offline_stack):
    order = await nobody_found(offline_stack)
    assert "cancel and get all your money back" in order["waiting"]["text"]
    body = await chat(offline_stack, "I want to cancel and get all my money back")
    assert preview(body)["order"]["order_id"] == order["id"]
    done = await approve(offline_stack, body)
    assert "You cancelled this order." in done["reply"]


@pytest.mark.parametrize(
    ("text", "tool", "args"),
    [
        ("when will my food arrive?", "get_order_status", {}),
        ("why is it late?", "get_order_status", {}),
        ("Where’s my food?", "get_order_status", {}),
        ("where is my package?", "get_delivery_tracking", {}),
        ("tell the rider to call me", "open_screen", {"screen": "orders"}),
        # Something else comes first in these.
        ("why did my food come late, I want a refund", "get_support_contacts", {}),
        ("I want to send a package, tell the rider to call me", "open_screen", {"screen": "parcel"}),
        (
            "I have 10k, when will it come?",
            "plan_meal_within_budget",
            {"budget_naira": 10_000, "party_size": 1},
        ),
        ("late night food near me", "find_nearby_restaurants", {"service": "food", "sort_by": "closest"}),
    ],
)
async def test_the_rule_based_mode_knows_a_question_about_an_order(text, tool, args):
    tools = [{"function": {"name": name}} for name in AGENTS["customer"].tools]
    first = await OfflineModels().for_tools(tools).ainvoke([HumanMessage(text)])
    assert [(call["name"], call["args"]) for call in first.tool_calls] == [(tool, args)]


async def test_the_rule_based_mode_goes_on_talking_about_the_order(offline_stack):
    order = await nobody_found(offline_stack)
    when = await chat(offline_stack, "abeg when my food go reach?")
    assert order["waiting"]["text"] in when["reply"]
    assert f"E go reach about {lagos_time(order['estimated_delivery_at'])}." in when["reply"]
    thread = when["thread_id"]
    for text in ("ok, I’ll wait", "I don’t want to cancel"):
        waits = await chat(offline_stack, text, thread=thread)
        assert waits["reply"] == "We keep looking for a rider and will tell you."
    gate = await chat(offline_stack, "tell the rider to call me at the gate", thread=thread)
    assert "on your order's page" in gate["reply"]
    button = next(c for c in gate["cards"] if c["type"] == "navigate")
    assert button["screen"] == "order" and button["params"] == {"order_id": order["id"]}


async def test_the_rule_based_mode_says_why_it_cannot_cancel(offline_stack):
    assert "don't have any orders" in (await chat(offline_stack, "cancel my order"))["reply"]
    order = await placed(offline_stack)
    await shop(offline_stack, order["id"], "accept", prep_minutes=20)
    await later(offline_stack, order["id"], 10)
    body = await chat(offline_stack, "cancel my order")
    assert body["status"] == "completed"
    assert body["reply"].endswith("The restaurant has started on it. Write to us if something is wrong.")
    await offline_stack["container"].repos.orders.update(order["id"], RIDER | {"status": "picked_up"})
    body = await chat(offline_stack, "cancel my order")
    assert body["reply"].endswith("Your rider already has it. Write to us if something is wrong.")
    assert (await get(offline_stack, order["id"]))["status"] == "picked_up"


async def test_cancel_it_is_about_the_order_last_spoken_of(offline_stack):
    """Not about the plan or the draft from before; right after a plan it only means "no"."""
    order = await placed(offline_stack)
    await offline_stack["api"].post("/v1/me/addresses", json=LEKKI_ADDRESS, headers=bearer("customer"))
    plans = await chat(offline_stack, "I have 15k, plan lunch for 3")
    assert "plan 1" in plans["reply"]
    thread = plans["thread_id"]
    declined = await chat(offline_stack, "biko cancel it", thread=thread)
    assert declined["status"] == "completed" and "haven't done it" in declined["reply"]
    await chat(offline_stack, "I have 15k, plan lunch for 3", thread=thread)
    await chat(offline_stack, "where is my order?", thread=thread)
    body = await chat(offline_stack, "cancel it", thread=thread)
    assert preview(body)["order"]["order_id"] == order["id"]
