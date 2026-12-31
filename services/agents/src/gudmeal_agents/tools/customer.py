"""Customer-facing tools: discovery (restaurants and every kind of shop), budget meal planning, order drafting, checkout (with
approval), tracking."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import Field

from ..api_client import ApiError
from .registry import ToolArgs, ToolContext, ToolError, ToolId, ToolOutput, ToolRegistry, ToolSpec

LAGOS = ZoneInfo("Africa/Lagos")
EVERYONE = frozenset({"customer"})


def naira(kobo: int | None) -> str:
    if kobo is None:
        return "—"
    whole, frac = divmod(int(kobo), 100)
    return f"₦{whole:,}" + (f".{frac:02d}" if frac else "")


def lagos_time(iso: str | None, now: datetime | None = None) -> str | None:
    """'2026-11-16T18:35:00Z' → '7:35 PM' (Lagos time), and with the day when that is not today: 'Fri 25 Dec, 12:10 AM'."""
    if not iso:
        return None
    local = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(LAGOS)
    today = (now or datetime.now(UTC)).astimezone(LAGOS)
    clock = local.strftime("%I:%M %p").lstrip("0")
    if local.date() == today.date():
        return clock
    year = "" if local.year == today.year else f" {local.year}"
    return f"{local:%a} {local.day} {local:%b}{year}, {clock}"


def chat_channel(ctx: ToolContext) -> str:
    """Orders and tickets record where the customer was talking to Yummy: WhatsApp, or the app/website."""
    return "whatsapp" if ctx.artifacts.get("channel") == "whatsapp" else "ai_agent"


#: What helps the rider from the street to the door; everything the customer can leave out of an address.
_DOOR_KEYS = ("estate", "building", "gate")
_ADDRESS_KEYS = (
    *("label", "line1", "area", "city", "state", "location"),
    *(*_DOOR_KEYS, "instructions", "contact_phone", "place_id"),
)


async def saved_addresses(ctx: ToolContext) -> list[dict[str, Any]]:
    return [{k: a.get(k) for k in _ADDRESS_KEYS} for a in await ctx.api.get("/v1/me/addresses")]


def way_to_the_door(addr: dict[str, Any]) -> str | None:
    """The house, the estate, the gate and the instructions in one text, for the stop of a package: it has only that."""
    door = ", ".join(addr[k] for k in ("building", "estate") if addr.get(k))
    said = (door, f"Gate: {addr['gate']}" if addr.get("gate") else None, addr.get("instructions"))
    return ". ".join(text.strip() for text in said if text)[:300] or None


async def delivery_address(ctx: ToolContext) -> dict[str, Any]:
    """The address used for planning/quotes: request context first, then the first saved address."""
    if ctx.artifacts.get("delivery_address"):
        return ctx.artifacts["delivery_address"]
    saved = await saved_addresses(ctx)
    if not saved:
        raise ToolError(
            "no_address",
            "No delivery address found. Add it under Profile → Home address (on WhatsApp, share your location), then "
            "ask me again.",
        )
    return saved[0]


async def known_address(ctx: ToolContext) -> dict[str, Any]:
    """The same address, or an empty one: for what also works without (a search)."""
    try:
        return await delivery_address(ctx)
    except (ToolError, ApiError):
        return {}


def _only_an_area(addr: dict[str, Any], ctx: ToolContext) -> bool:
    """The website and the app send the area chosen on Home ("Lekki Phase 1, Lagos") until the customer saves an address.
    A place shared on WhatsApp may be named after its area too, but that is the exact spot."""
    if ctx.artifacts.get("channel") == "whatsapp":
        return False
    line1, area, city = (" ".join(str(addr.get(k) or "").lower().split()) for k in ("line1", "area", "city"))
    return line1 in (area, city, f"{area}, {city}")


async def order_address(ctx: ToolContext) -> dict[str, Any]:
    """Where an order really goes: a place the rider can find, with a number to call when one is on file (the API also
    tries the customer's account, and refuses a delivery without any)."""
    addr = dict(await delivery_address(ctx))
    vague = _only_an_area(addr, ctx)
    if vague or not addr.get("contact_phone"):
        saved = await saved_addresses(ctx)
        if vague:
            if not saved:
                raise ToolError(
                    "no_exact_address",
                    f"I only know the area ({addr.get('area') or addr.get('line1')}). Add your exact address and a phone "
                    "number for the rider under Profile → Home address, then ask me again.",
                )
            addr = saved[0]
        if not addr.get("contact_phone"):
            addr["contact_phone"] = next((a["contact_phone"] for a in saved if a["contact_phone"]), None)
    return addr


async def order_from_quote(ctx: ToolContext, quote: dict[str, Any], purpose: str) -> ToolOutput:
    """The draft for a quote, as every draft is shown: exact prices, and a warning about the customer's allergies."""
    body = {"quote_id": quote["id"], "channel": chat_channel(ctx)}
    if quote.get("fulfillment") == "pickup" and not (await ctx.api.get("/v1/me")).get("phone"):
        # A delivery has its number with the address. This order has none, and most vouchers need one. The API knows the
        # account's own and those of the saved addresses, but not the one that came with the message.
        body["contact_phone"] = (ctx.artifacts.get("delivery_address") or {}).get("contact_phone")
    try:
        order = await ctx.api.post("/v1/orders", body, idempotency_key=ctx.idempotency_key(purpose))
    except ApiError as exc:
        if exc.details.get("field") == "contact_phone":
            raise ToolError(
                "phone_needed",
                "The rider needs a phone number to reach you. Add it under Profile → Home address, then ask me again.",
            ) from exc
        raise
    summary = order_summary(order)
    summary["next_step"] = "Show this summary and ask the customer to confirm before calling confirm_order."
    artifacts: dict[str, Any] = {"last_order_id": order["id"]}
    warning = allergy_warning(quote)
    if warning:
        summary["allergy_warning"] = warning
        summary["next_step"] = f"Say the allergy warning first. {summary['next_step']}"
        artifacts["allergy_warnings"] = {
            **(ctx.artifacts.get("allergy_warnings") or {}),
            order["id"]: warning,
        }
    return ToolOutput(summary, card={"type": "order_draft", "order": summary}, artifacts=artifacts)


def allergy_warning(quote: dict[str, Any]) -> str | None:
    """The API compares every quote with the allergies in the customer's profile."""
    found = [
        f"{w['item']} may contain {' and '.join(w['allergies'])}" for w in quote.get("allergy_warnings") or []
    ]
    return f"Careful: {'; '.join(found)}, and your profile says you are allergic to it." if found else None


# A question about "my order" is about one that is on its way, not a draft or one that is over.
_UNPAID = frozenset({"draft", "pending_payment"})
_OVER = frozenset(
    {"delivered", "completed", "cancelled", "refund_pending", "partially_refunded", "refunded", "disputed"}
)


async def my_order(
    ctx: ToolContext, *, says_paid: bool = False
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """The order a customer means by "my order": one that waits for their answer, else the newest one on its way, else their
    newest paid one, else the newest. Not simply the last one of this chat: they may have ordered in the app since.

    With it, what else they wait for: their other orders (a cart from several shops makes one for each of them) or, without
    one of their own on its way, the group orders that are going on. The order of a group is on its host's list only, and a
    friend who waits for their part of it would hear that they have none."""
    orders = await ctx.api.get("/v1/orders", limit=20)  # newest first
    if says_paid:  # an order that still waits for its payment is the one they ask about
        waiting = next((o for o in orders if o["status"] == "pending_payment"), None)
        if waiting is not None:
            return waiting, {}
    paid = [o for o in orders if o["status"] not in _UNPAID]
    going_on = [o for o in paid if o["status"] not in _OVER]
    mine = (
        next((o for o in paid if open_questions(o)), None)  # only for some minutes: it can't wait
        or next(iter(going_on or paid or orders), None)
    )
    if going_on:
        others = [in_short(o) for o in going_on if o is not mine]
        return mine, {"others_going_on": others} if others else {}
    from .services import group_row  # which needs this module itself

    groups = await ctx.api.get("/v1/group-orders")
    rows = [group_row(g) for g in groups if (g.get("order") or {}).get("status") not in _OVER]
    return mine, {"group_orders": rows} if rows else {}


_ORDER_CODE = re.compile(r"[2-9A-HJKMNP-Z]{6}")


async def the_order(ctx: ToolContext, named: str) -> dict[str, Any]:
    """An order by its id, or by its code ('55ZPQV'): that is how people know it."""
    code = named.upper()
    if not _ORDER_CODE.fullmatch(code):
        return await ctx.api.get(f"/v1/orders/{named}")
    orders = await ctx.api.get("/v1/orders", limit=100)
    if order := next((o for o in orders if o["short_code"] == code), None):
        return order
    if ctx.caller.is_staff:
        way_on = "Our team finds any order by its code on the Customers page of the Command Centre"
    elif ctx.caller.restaurant_roles:
        way_on = "The orders of your shop are in the partner dashboard"
    elif "rider" in ctx.caller.roles:
        way_on = "The orders that you deliver are in the rider app"
    else:
        way_on = "Please check the code: it is on the page of the order"
    raise ToolError("not_found", f"I can't find order {code} among your orders. {way_on}")


def in_short(order: dict[str, Any]) -> dict[str, Any]:
    """An order that is told of next to another one."""
    label, when = order.get("progress", {}).get("label") or order["status"], arrival(order)
    asked = [q["text"] for q in open_questions(order)]
    return {
        "order_id": order["id"],
        "what": name_of(order),
        "stands": " ".join([f"{label}, about {when}." if when else f"{label}.", *asked]),
    }


def parse_deadline(text: str | None, now: datetime) -> datetime | None:
    """Accepts 'HH:MM' (24h, Lagos time) or ISO-8601. Returns an aware UTC datetime."""
    if not text:
        return None
    text = text.strip()
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", text)
    if m:
        local_now = now.astimezone(LAGOS)
        target = local_now.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
        if target <= local_now:
            raise ToolError("deadline_passed", f"{text} has already passed in Lagos today")
        return target
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ToolError(
            "invalid_arguments", "deliver_before must be HH:MM (24h, Lagos time) or ISO-8601"
        ) from exc
    return dt if dt.tzinfo else dt.replace(tzinfo=LAGOS)


def order_line(line: dict[str, Any]) -> str:
    """'2 × Jollof rice (Choose your protein: Fried chicken)'."""
    options = f" ({', '.join(line['selection_labels'])})" if line.get("selection_labels") else ""
    return f"{line['quantity']} × {line['name']}{options}"


def order_name(code: str, place: str | None, service: str | None) -> str:
    """'order K7M2QX from Jollof Junction'. A package's place is called 'Package from Ada' on the API, a waybill's 'Waybill to
    Abuja': 'package K7M2QX from Ada', 'waybill K7M2QX to Abuja'."""
    if service in ("parcel", "waybill") and place:
        what, _, whose = place.partition(" ")
        return f"{what.lower()} {code} {whose}".strip()
    return f"order {code} from {place or 'Yummy Chops'}"


def name_of(order: dict[str, Any]) -> str:
    return order_name(order["short_code"], order.get("restaurant_name"), order.get("vertical"))


def kind_of(order: dict[str, Any]) -> str:
    """'order', 'package' or 'waybill'."""
    return name_of(order).split(" ")[0]


def arrival(order: dict[str, Any]) -> str | None:
    """When it should arrive (an order to collect: when it is ready), as long as that is still to come: the API keeps the
    last time it worked out on an order that is over. As on the order's page there is none either once it is ready to
    collect or the rider is outside, and a waybill takes days (track_waybill has them)."""
    there = order.get("arrived_at_door_at") or (
        order.get("fulfillment") == "pickup" and order["status"] == "ready_for_pickup"
    )
    if order["status"] in _OVER or there or order.get("vertical") == "waybill":
        return None
    return lagos_time(order.get("estimated_delivery_at"))


# What a customer can answer when something of their order is sold out (`choices` of the question), as on the order's page.
ANSWERS = {"accept": "Take the {offered}", "remove": "Leave it out", "cancel_order": "Cancel the order"}


def some(quantity: int, name: str) -> str:
    """'Moi Moi', '2 × Moi Moi': as the API writes it."""
    return name if quantity == 1 else f"{quantity} × {name}"


def open_questions(order: dict[str, Any]) -> list[dict[str, Any]]:
    """What the shop ran out of after it took the order, and what the customer can choose now: in the API's words, with what
    each answer gives back. Only the customer's own view has `choices`, so nobody else is told to choose for them."""
    asked = []
    for change in order.get("changes") or []:
        choices = [c for c in change.get("choices") or [] if c["answer"] in ANSWERS]
        if change["state"] != "waiting" or not choices:
            continue
        offer = change.get("replacement") or {}
        only_thing = all(c["answer"] != "remove" for c in choices)
        question = {
            "change_id": change["id"],
            "text": change["text"],
            "shop_says": change.get("note"),
            "contains_or_may_contain": change.get("allergies"),
            "sold_out": some(change["quantity"], change["name"]),
            "offered_instead": some(offer["quantity"], offer["name"]) if offer else None,
            "choices": [
                {
                    "answer": c["answer"],
                    "means": ANSWERS[c["answer"]].format(offered=offer.get("name")),
                    **({"money_back": naira(c["refund_kobo"])} if c.get("refund_kobo") else {}),
                }
                for c in choices
            ],
            "answer_by": lagos_time(change.get("answer_by")),
            "without_an_answer": "the whole order is cancelled and refunded"
            if only_thing
            else "it comes off the order and is refunded",
        }
        asked.append({k: v for k, v in question.items() if v})
    return asked


def please_choose(order: dict[str, Any]) -> dict[str, Any]:
    """An open question comes before everything else that is said about an order."""
    asked = open_questions(order)
    return {"please_choose": asked} if asked else {}


def order_news(order: dict[str, Any]) -> dict[str, Any]:
    """What else the API says about an order, in its own words and only what there is, so that Yummy has no need to make up
    a reason, a time or a rule."""
    actions = order.get("actions") or {}
    news: dict[str, Any] = {
        # What became of things that were sold out. (To our team also what the customer has not decided yet.)
        "changes": [c["text"] for c in order.get("changes") or [] if c.get("text") and not c.get("choices")]
        or None,
        "waiting": (order.get("waiting") or {}).get("text"),
        "called_off": (order.get("cancellation") or {}).get("text"),
        "can_cancel": actions.get("cancel"),
        "cancel_note": order.get("cancel_note"),
        "can_change_instructions": actions.get("edit_instructions"),
        "can_report_not_received": actions.get("not_received") or None,
    }
    status = order.get("status")
    if status in _UNPAID and order.get("audience", "customer") == "customer":
        # Friends who split a bill pay on the page of their group, not on that of the order.
        in_shares = order.get("group_order_id") and actions.get("pay") is False
        news["pay_on_screen"] = "group" if in_shares else "order"
    if order.get("arrived_at_door_at") and status not in _OVER:
        news["rider_is_there"] = f"The rider is {'at the drop-off' if order.get('parcel') else 'outside'}."
    # In the shop's own view `late` is about its kitchen, not about the customer's door.
    if order.get("late") and order.get("audience") != "restaurant":
        news |= {"late": True, "promised_arrival": lagos_time(order.get("promised_delivery_at"))}
    return {k: v for k, v in news.items() if v is not None}


async def money_back(ctx: ToolContext, order: dict[str, Any]) -> dict[str, Any]:
    """How the refunds of an order are getting on. The API's `text` says what comes next, and when: Yummy repeats it word for
    word and promises nothing itself."""
    if order.get("audience", "customer") != "customer":
        return {}  # only whoever paid is told
    try:
        rows = await ctx.api.get(f"/v1/orders/{order['id']}/refunds")
    except ApiError as exc:
        if exc.status == 404:  # somebody in a group who paid nothing
            return {}
        return {"refunds_unread": "Whether money goes back can't be read right now: say so, and don't guess."}
    refunds = [
        {
            "amount": naira(r["amount_kobo"]),
            "text": r["text"],
            **({"bank_details_missing": BANK_DETAILS_GO} if r["status"] == "needs_details" else {}),
        }
        for r in rows
    ]
    return {"refunds": refunds} if refunds else {}


BANK_DETAILS_GO = (
    "The customer adds their bank account on the order's page, with the button 'Add bank details': open_screen('order'). "
    "Never ask for an account number in the chat."
)
# Somebody who paid a share has no order of their own, and a group that was called off is not in the list of their groups.
NO_REFUND = (
    "None of the customer's latest orders has a refund. If they paid a share of somebody's group order, its refund is on "
    "the page of that group order, which our message under Notices opens."
)
#: So many of the newest orders are asked for a refund.
REFUNDS_LOOKED_FOR = 8


async def order_with_a_refund(ctx: ToolContext) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """The newest order that money goes back for, with its refunds. The order does not always say so itself: one that was paid
    twice is simply on its way."""
    unread: dict[str, Any] = {}
    for order in await ctx.api.get("/v1/orders", limit=REFUNDS_LOOKED_FOR):
        money = await money_back(ctx, order)
        if money.get("refunds"):
            return order, money
        unread = unread or money
    return None, unread or {"no_refund": NO_REFUND}


def order_summary(order: dict[str, Any]) -> dict[str, Any]:
    # The API shows each audience its own view: a rider's has the items but no prices (`breakdown`) and no
    # `lines`. The summary says what is there and leaves the amounts empty.
    b = order.get("breakdown") or None
    lines = order.get("lines") or order.get("items") or []

    def money(key: str) -> str | None:
        return naira(b[key]) if b else None

    small = b["small_order_fee_kobo"] if b else 0
    return {
        "order_id": order["id"],
        "short_code": order["short_code"],
        "service": order.get("vertical"),
        "status": order["status"],
        "status_label": order.get("progress", {}).get("label"),
        "restaurant": order.get("restaurant_name"),
        "items": [order_line(ln) for ln in lines],
        "subtotal": money("subtotal_kobo"),
        "delivery_fee": money("delivery_fee_kobo"),
        # One row on the cards, which add up.
        "service_fee": naira(b["service_fee_kobo"] + small) if b else None,
        "service_fee_includes": f"a small order fee of {naira(small)}" if small else None,
        "vat": money("vat_kobo"),
        "discount": naira(b["discount_kobo"]) if b and b["discount_kobo"] else None,
        "total": money("total_kobo"),
        "total_kobo": b["total_kobo"] if b else None,
        "fulfillment": order.get("fulfillment"),
        "estimated_arrival": arrival(order),
        "rider": order.get("rider_name"),
    }


# ------------------------------------------------------------------------------------------------
# Argument models (no identity or amount fields — the API derives those)
# ------------------------------------------------------------------------------------------------


# The merchant services (ADR-0018): restaurants, supermarkets, pharmacies, market shoppers, beauty shops.
Service = Literal["food", "grocery", "pharmacy", "market", "beauty"]
SERVICES_HELP = (
    "'food' restaurants, 'grocery' supermarkets and convenience stores, 'pharmacy' over-the-counter "
    "pharmacy products, 'market' fresh foodstuff bought by a shopper at the market, 'beauty' beauty & "
    "skin care shops"
)


class SearchRestaurantsArgs(ToolArgs):
    service: Literal["food", "grocery", "pharmacy", "market", "beauty", "all"] = Field(
        default="food", description=f"{SERVICES_HELP}, 'all' when the customer names a shop"
    )
    query: str | None = Field(
        default=None, max_length=60, description="Dish, cuisine, product type or shop name"
    )
    category: str | None = Field(
        default=None,
        max_length=30,
        description="Browse category id: food: promotions, local, international, snacks, grills, healthy, "
        "drinks; grocery: promotions, supermarkets, convenience, drinks, fresh, baby, household; pharmacy: "
        "promotions, pain, cold, vitamins, firstaid, baby, personal; market: promotions, foodstuff, "
        "vegetables, protein, tubers, fruits, combos; beauty: promotions, skincare, bodycare, haircare, "
        "makeup, fragrance, men",
    )
    cuisine: str | None = Field(default=None, max_length=40)
    open_now: bool = Field(
        default=True, description="false also finds those that are closed or paused, e.g. for 'is … open?'"
    )
    only_favourites: bool = Field(
        default=False, description="Only the shops that the customer saved as favourites, open or not"
    )
    limit: int = Field(default=5, ge=1, le=10)


class SearchFoodArgs(ToolArgs):
    query: str = Field(
        min_length=2,
        max_length=60,
        description="What the customer wants, e.g. 'jollof', 'suya', 'sunscreen', 'bottled water', "
        "'paracetamol', 'garri'",
    )
    service: Service | None = Field(
        default=None, description=f"Limit to one service ({SERVICES_HELP}); omit to search all"
    )
    limit: int = Field(default=8, ge=1, le=15)


class MenuArgs(ToolArgs):
    restaurant_id: ToolId


class MealPlanArgs(ToolArgs):
    budget_naira: int = Field(gt=0, le=1_000_000, description="Total budget in naira including all fees")
    party_size: int = Field(default=1, ge=1, le=10)
    deliver_before: str | None = Field(
        default=None, description="Deadline as HH:MM 24h Lagos time, e.g. '20:00'"
    )
    dietary: list[str] = Field(
        default_factory=list, max_length=5, description="e.g. vegetarian, vegan, halal"
    )
    exclude_allergens: list[str] = Field(default_factory=list, max_length=10)
    cuisines: list[str] = Field(default_factory=list, max_length=5)
    include_drinks: bool = True


class ChoiceArg(ToolArgs):
    group_id: ToolId
    choice_ids: list[ToolId] = Field(default_factory=list, max_length=10)


class ItemArg(ToolArgs):
    item_id: ToolId
    quantity: int = Field(default=1, ge=1, le=20)
    choices: list[ChoiceArg] = Field(default_factory=list, max_length=10)
    notes: str | None = Field(
        default=None,
        max_length=200,
        description="For the kitchen. An allergy the customer names comes first, written as 'Allergies: peanuts'",
    )


class DraftArgs(ToolArgs):
    plan_ref: str | None = Field(
        default=None, description="A plan reference such as 'plan-1' from plan_meal_within_budget"
    )
    restaurant_id: ToolId | None = None
    items: list[ItemArg] = Field(default_factory=list, max_length=30)
    fulfillment: Literal["delivery", "pickup"] = "delivery"
    voucher_code: str | None = Field(default=None, max_length=40)


class OrderIdArgs(ToolArgs):
    order_id: ToolId


class OptionalOrderArgs(ToolArgs):
    order_id: ToolId | None = Field(
        default=None,
        description="Its order_id, or the code that the customer names (such as 55ZPQV). Omit for the order that is on its "
        "way (else the most recent one)",
    )


class OrderStatusArgs(OptionalOrderArgs):
    says_paid: bool = Field(
        default=False,
        description="True when the customer says they paid: then the order still waiting for its payment comes first",
    )
    about_refund: bool = Field(
        default=False,
        description="True when the customer asks about money that goes back to them: then the newest order with a refund "
        "comes first",
    )


class CancelArgs(ToolArgs):
    order_id: ToolId
    reason: str = Field(default="Cancelled via Yummy Chops assistant", max_length=300)


class SoldOutAnswerArgs(ToolArgs):
    order_id: ToolId
    change_id: ToolId = Field(description="The change_id of the question in please_choose")
    answer: Literal["accept", "remove", "cancel_order"] = Field(
        description="What the customer chose, one of the question's choices: accept (take what the shop offers instead), "
        "remove (leave it out) or cancel_order (cancel the whole order)"
    )


class InstructionsArgs(ToolArgs):
    order_id: ToolId
    instructions: str | None = Field(
        default=None,
        max_length=300,
        description="How the rider finds the customer: a landmark, what to do at the door. It replaces what the order "
        "says now; an empty text removes it. For a package also its estate, house and gate",
    )
    estate: str | None = Field(
        default=None, max_length=80, description="The estate, close or compound; an empty text removes it"
    )
    building: str | None = Field(
        default=None, max_length=80, description="House, block, floor or flat; an empty text removes it"
    )
    gate: str | None = Field(
        default=None, max_length=120, description="Gate or entrance to use; an empty text removes it"
    )
    contact_phone: str | None = Field(
        default=None,
        pattern=r"^\+?[0-9 ]{10,19}$",
        description="Another number for the rider to call, only when the customer gives one",
    )


class ListOrdersArgs(ToolArgs):
    limit: int = Field(default=5, ge=1, le=20)


class NoArgs(ToolArgs):
    pass


class PreferencesArgs(ToolArgs):
    dietary: list[str] | None = Field(default=None, max_length=10)
    allergens: list[str] | None = Field(default=None, max_length=15)
    favourite_cuisines: list[str] | None = Field(default=None, max_length=15)


class NearbyArgs(ToolArgs):
    service: Service = Field(default="food", description=SERVICES_HELP)
    cuisine: str | None = Field(default=None, max_length=40, description="e.g. 'Nigerian', 'Pizza', 'Grills'")
    query: str | None = Field(
        default=None,
        max_length=60,
        description="Keyword matched against names, cuisines and tags, e.g. 'suya'",
    )
    max_minutes: int | None = Field(
        default=None, ge=10, le=180, description="Only places that can arrive this fast"
    )
    min_rating: float | None = Field(default=None, ge=0, le=5, description="Minimum rating out of 5")
    max_price_level: int | None = Field(default=None, ge=1, le=4, description="1 budget ... 4 premium")
    sort_by: Literal["fastest", "closest", "best_rated", "cheapest_delivery"] = "fastest"
    open_now: bool = True
    limit: int = Field(default=5, ge=1, le=8)


class CompareDeliveryArgs(ToolArgs):
    restaurants: list[str] = Field(
        min_length=2,
        max_length=6,
        description="Restaurant or shop names (or ids) the customer wants compared",
    )


# ------------------------------------------------------------------------------------------------
# Handlers
# ------------------------------------------------------------------------------------------------


_CATALOG_SORT = {
    "fastest": "distance",
    "closest": "distance",
    "best_rated": "rating",
    "cheapest_delivery": "delivery_fee",
}
_SLUG = re.compile(r"[a-z0-9][a-z0-9-]{2,59}")


def _estimate_label(source: str | None) -> str:
    return "measured road route (Google Maps)" if source == "google" else "estimate from distance"


def _rating(value: float) -> float | str:
    """A shop's rating as Yummy may repeat it. Nobody can give less than 1 star, so 0 means no ratings yet."""
    return value or "new, no ratings yet"


def not_now(card: dict[str, Any]) -> str | None:
    """Why a shop takes no orders at this moment, in the words of the apps, or None. One that paused is not closed."""
    if card.get("is_open") is False:
        opens = lagos_time(card.get("next_opening_at"))
        return f"Closed, opens {opens}" if opens else "Closed now"
    if card.get("is_accepting_orders") is False:
        back = lagos_time(card.get("paused_until"))  # without one, until the shop itself goes on
        at = "" if back is None or "," in back else "at "
        return "Not taking orders right now" + (f", back {at}{back}" if back else "")
    return None


def _state(card: dict[str, Any]) -> dict[str, str]:
    """For the row of a shop: `no_orders_now`, only when there is something to say."""
    why = not_now(card)
    return {"no_orders_now": why} if why else {}


async def _shops_now(ctx: ToolContext, ids: list[str]) -> dict[str, dict[str, str]]:
    """The same for the shops of things that were found: a search does not say it."""
    wanted = list(dict.fromkeys(ids))
    if not wanted:
        return {}
    try:
        cards = await ctx.api.get("/v1/restaurants", vertical="all", ids=",".join(wanted), limit=len(wanted))
    except ApiError:
        return {}  # an order that the shop can't take is refused with the reason
    return {c["id"]: _state(c) for c in cards}


def _shop_list(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The list of shops under Yummy's answer. It names no minutes for a shop that takes no orders."""
    items = [{**r, "eta_minutes": None} if "no_orders_now" in r else r for r in rows]
    return {"type": "restaurants", "items": items}


async def not_open_yet(ctx: ToolContext, service: str | None) -> dict[str, Any]:
    """Pharmacies wait for a licence (ADR-0036). Who asks for a medicine hears that they come soon, and not that there is no
    such thing."""
    if service != "pharmacy":
        return {}
    try:
        services = await ctx.api.get("/v1/services")
    except ApiError:
        return {}  # nothing of a closed service is listed or sold in any case
    if not any(service in (s.get("coming_soon") or []) for s in services):
        return {}
    return {"coming_soon": "Pharmacies are coming soon on Yummy Chops: nothing can be ordered from one yet."}


async def _shops(ctx: ToolContext, open_now: bool, **wanted: Any) -> list[dict[str, Any]]:
    """Those that take orders now. When none of them has the name that somebody looks for, the others too: that a shop has
    paused or opens later is what they should hear, and not that there is no such shop."""
    found = await ctx.api.get("/v1/restaurants", **wanted, open_now=open_now)
    if not found and open_now and wanted.get("q"):
        found = await ctx.api.get("/v1/restaurants", **wanted, open_now=False)
    return found


async def find_nearby_restaurants(args: NearbyArgs, ctx: ToolContext) -> ToolOutput:
    """Location-aware recommendations: delivers to the customer, then time/rating/price filters and a sort."""
    if soon := await not_open_yet(ctx, args.service):
        return ToolOutput({"restaurants": [], **soon})
    addr = await delivery_address(ctx)
    loc = addr.get("location") or {}
    if loc.get("lat") is None:
        raise ToolError(
            "no_location", "Ask the customer for their delivery address or to share their location."
        )
    cards = await _shops(
        ctx,
        args.open_now,
        vertical=args.service,
        cuisine=args.cuisine,
        q=args.query,
        lat=loc["lat"],
        lng=loc["lng"],
        sort=_CATALOG_SORT[args.sort_by],
        limit=30,
    )
    candidates = [
        c
        for c in cards
        if c.get("delivers_to_location")
        and (args.min_rating is None or c["rating"] >= args.min_rating)
        and (args.max_price_level is None or c.get("price_level", 2) <= args.max_price_level)
        and (args.max_minutes is None or not not_now(c))  # nobody knows how long that takes
    ]
    candidates = sorted(candidates, key=lambda c: not_now(c) is not None)[:10]
    estimates: dict[str, dict[str, Any]] = {}
    if candidates:
        data = await ctx.api.get(
            "/v1/delivery/estimates",
            restaurant_ids=",".join(c["id"] for c in candidates),
            lat=loc["lat"],
            lng=loc["lng"],
        )
        estimates = {e["restaurant_id"]: e for e in data["estimates"]}
    rows: list[dict[str, Any]] = []
    for c in candidates:
        e = estimates.get(c["id"], {})
        eta = e.get("eta_minutes", c.get("eta_minutes"))
        if args.max_minutes is not None and (eta is None or eta > args.max_minutes):
            continue
        fee = e.get("delivery_fee_kobo", c.get("delivery_fee_kobo"))
        rows.append(
            {
                "restaurant_id": c["id"],
                "name": c["name"],
                "area": c["area"],
                "cuisines": c["cuisines"],
                "rating": _rating(c["rating"]),
                "price_level": c.get("price_level"),
                **_state(c),
                "road_distance_km": e.get("road_distance_km"),
                "eta_minutes": eta,
                "delivery_fee": naira(fee) if fee is not None else None,
                "_fee_kobo": fee if fee is not None else 10**9,
                "_rating": c["rating"],
                "times_are": _estimate_label(e.get("source")),
            }
        )
    order = {
        "fastest": lambda r: (r["eta_minutes"] or 999, -r["_rating"]),
        "closest": lambda r: (r["road_distance_km"] or 999, r["eta_minutes"] or 999),
        "best_rated": lambda r: (-r["_rating"], r["eta_minutes"] or 999),
        "cheapest_delivery": lambda r: (r["_fee_kobo"], r["eta_minutes"] or 999),
    }[args.sort_by]
    rows.sort(key=lambda r: ("no_orders_now" in r, order(r)))
    picked = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows[: args.limit]]
    return ToolOutput(
        {
            "restaurants": picked,
            "near": addr.get("area") or addr.get("line1"),
            "sorted_by": args.sort_by,
            "note": "Times and delivery fees are for comparison; checkout confirms the exact price.",
        },
        card=_shop_list(picked),
    )


async def compare_delivery_times(args: CompareDeliveryArgs, ctx: ToolContext) -> ToolOutput:
    """Which of these kitchens gets food to the customer fastest (and at what delivery fee)."""
    addr = await delivery_address(ctx)
    loc = addr.get("location") or {}
    if loc.get("lat") is None:
        raise ToolError(
            "no_location", "Ask the customer for their delivery address or to share their location."
        )
    shops: dict[str, dict[str, Any]] = {}
    unknown: list[str] = []
    for name in args.restaurants:
        text = name.strip()[:60]
        found = await ctx.api.get(
            "/v1/restaurants", vertical="all", q=text, lat=loc["lat"], lng=loc["lng"], limit=1
        )
        if found:
            shops[found[0]["id"]] = found[0]
            continue
        if _SLUG.fullmatch(text):  # the model may pass an id from an earlier result
            try:
                shop = (await ctx.api.get(f"/v1/restaurants/{text}"))["restaurant"]
                shops[shop["id"]] = shop
                continue
            except ApiError as exc:
                if exc.status != 404:
                    raise
        unknown.append(name)
    if not shops:
        raise ToolError(
            "not_found", "None of those places are on Yummy Chops near this address. Ask for the names again."
        )
    data = await ctx.api.get(
        "/v1/delivery/estimates", restaurant_ids=",".join(shops), lat=loc["lat"], lng=loc["lng"]
    )
    rows = sorted(
        (
            {
                "restaurant_id": e["restaurant_id"],
                "name": e["name"],
                "area": e["area"],
                "eta_minutes": e["eta_minutes"],
                "road_distance_km": e["road_distance_km"],
                "delivery_fee": naira(e["delivery_fee_kobo"]) if e["delivery_fee_kobo"] is not None else None,
                "delivers_here": e["delivers"],
                **_state(shops.get(e["restaurant_id"], {})),
                "times_are": _estimate_label(e["source"]),
            }
            for e in data["estimates"]
        ),
        key=lambda r: (not r["delivers_here"], "no_orders_now" in r, r["eta_minutes"]),
    )
    fastest = next((r["name"] for r in rows if r["delivers_here"] and "no_orders_now" not in r), None)
    return ToolOutput(
        {
            "comparison": rows,
            "fastest": fastest,
            "not_found_nearby": unknown,
            "near": addr.get("area") or addr.get("line1"),
            "note": "Times and delivery fees are for comparison; checkout confirms the exact price.",
        },
        card=_shop_list(rows),
    )


async def search_restaurants(args: SearchRestaurantsArgs, ctx: ToolContext) -> ToolOutput:
    if soon := await not_open_yet(ctx, args.service):
        return ToolOutput({"restaurants": [], **soon})
    loc = (await known_address(ctx)).get("location") or {}
    service, favourites = args.service, None
    if args.only_favourites:
        favourites = (await ctx.api.get("/v1/me/profile")).get("favourite_restaurant_ids") or []
        if "service" not in args.model_fields_set:
            service = "all"
    cards = []
    if favourites is None or favourites:
        cards = await _shops(
            ctx,
            args.open_now and favourites is None,
            vertical=service,
            category=args.category,
            q=args.query,
            cuisine=args.cuisine,
            ids=",".join(favourites) if favourites else None,
            lat=loc.get("lat"),
            lng=loc.get("lng"),
            limit=args.limit,
        )
    results = [
        {
            "restaurant_id": c["id"],
            "service": c.get("vertical", "food"),
            "name": c["name"],
            "cuisines": c["cuisines"],
            "promotions": [f"{p['label']} (code {p['code']})" for p in c.get("promotions", [])],
            "rating": _rating(c["rating"]),
            **_state(c),
            "area": c["area"],
            "eta_minutes": c.get("eta_minutes"),
            "delivery_fee": naira(c.get("delivery_fee_kobo"))
            if c.get("delivery_fee_kobo") is not None
            else None,
            "delivers_here": c.get("delivers_to_location"),
        }
        for c in cards
    ]
    data: dict[str, Any] = {"restaurants": results}
    if favourites is not None:
        data["favourites"] = len(favourites)
        if not favourites:
            data["note"] = "No favourites yet: the heart on a shop's page saves it."
        elif not results:
            data["note"] = "None of the customer's favourites is one of these near their address."
    return ToolOutput(data, card=_shop_list(results) if results else None)


def _who_can_eat_it(item: dict[str, Any]) -> dict[str, Any]:
    """What the shop says is in an item and whom it suits. Nothing listed means nothing is known, not that it is safe."""
    said = {
        "contains": item.get("allergens"),
        "suitable_for": [d.replace("_", " ") for d in item.get("dietary") or []],
    }
    return {k: v for k, v in said.items() if v}


#: From here down the apps say how many are left of something that the shop counts.
FEW = 10


def _few(item: dict[str, Any]) -> dict[str, str]:
    left = item.get("stock_left")
    return {"stock": f"Only {left} left"} if left and left <= FEW else {}


def _is_sold(item: dict[str, Any], groups: dict[str, dict[str, Any]]) -> bool:
    """Whether it can be ordered now: it is there, and enough of what has to be chosen with it."""
    if not item["is_available"]:
        return False
    needed = [groups[g] for g in item["option_group_ids"] if g in groups]
    return all(sum(ch["is_available"] for ch in g["choices"]) >= g["min_select"] for g in needed)


async def search_food_items(args: SearchFoodArgs, ctx: ToolContext) -> ToolOutput:
    if soon := await not_open_yet(ctx, args.service):
        return ToolOutput({"items": [], **soon})
    # The nearest shops of the customer's own city: a dish from Lagos is no use to somebody in Enugu.
    addr = await known_address(ctx)
    loc, city = addr.get("location") or {}, str(addr.get("city") or "").strip().lower()
    found = await ctx.api.get(
        "/v1/search",
        q=args.query,
        vertical=args.service,
        lat=loc.get("lat"),
        lng=loc.get("lng"),
        city=city if city in ("lagos", "enugu") else None,
    )
    there = [r for r in found["items"] if r["item"]["is_available"]][: args.limit]
    gone = [r for r in found["items"] if not r["item"]["is_available"]][: args.limit]
    shops = await _shops_now(ctx, [r["restaurant_id"] for r in there])
    items = [
        {
            "item_id": r["item"]["id"],
            "name": r["item"]["name"]
            + (f" ({r['item']['unit_label']})" if r["item"].get("unit_label") else ""),
            "price": naira(r["item"]["price_kobo"]),
            "service": r.get("vertical", "food"),
            "restaurant_id": r["restaurant_id"],
            "restaurant": r["restaurant_name"],
            **shops.get(r["restaurant_id"], {}),
            **_few(r["item"]),
            "needs_choices": bool(r["item"]["option_group_ids"]),
            **_who_can_eat_it(r["item"]),
        }
        for r in there
    ]
    items.sort(key=lambda row: "no_orders_now" in row)
    data: dict[str, Any] = {"items": items}
    if gone:
        data["sold_out"] = [f"{r['item']['name']} at {r['restaurant_name']}" for r in gone]
    if not found["items"] and args.service is None:
        if soon := await not_open_yet(ctx, "pharmacy"):
            data["if_it_is_a_medicine"] = soon["coming_soon"]
    return ToolOutput(data)


async def get_restaurant_menu(args: MenuArgs, ctx: ToolContext) -> ToolOutput:
    d = await ctx.api.get(f"/v1/restaurants/{args.restaurant_id}")
    groups = d["option_groups"]
    sections, gone = [], []
    for s in d["sections"]:
        items = []
        for it in s["items"]:
            if not _is_sold(it, groups):
                again = lagos_time(it.get("sold_out_until"))
                gone.append(
                    {"item_id": it["id"], "name": it["name"], **({"there_again": again} if again else {})}
                )
                continue
            entry: dict[str, Any] = {
                "item_id": it["id"],
                "name": it["name"],
                "price": naira(it["price_kobo"]),
                **_few(it),
                "serves": it["serves"],
                **_who_can_eat_it(it),
            }
            if it["option_group_ids"]:
                entry["choices"] = [
                    {
                        "group_id": gid,
                        "name": groups[gid]["name"],
                        "min": groups[gid]["min_select"],
                        "max": groups[gid]["max_select"],
                        "options": [
                            {
                                "choice_id": ch["id"],
                                "name": ch["name"],
                                "extra": naira(ch["price_delta_kobo"]),
                            }
                            for ch in groups[gid]["choices"]
                            if ch["is_available"]
                        ],
                    }
                    for gid in it["option_group_ids"]
                    if gid in groups
                ]
            items.append(entry)
        if items:
            sections.append({"category": s["category"]["name"], "items": items})
    r = d["restaurant"]
    data = {"restaurant_id": r["id"], "name": r["name"], **_state(r)}
    if gone:
        data["sold_out"] = gone  # before the menu: the end of a long one is cut off
    return ToolOutput({**data, "menu": sections})


def with_allergies(lines: list[dict[str, Any]], named: list[str]) -> list[dict[str, Any]]:
    """The shop reads them in front of the first item's note, as from the checkout of the apps."""
    if not named or not lines:
        return lines
    first, *rest = lines
    note = " · ".join(n for n in (f"Allergies: {', '.join(named)}", first.get("notes")) if n)
    return [{**first, "notes": note[:200]}, *rest]


async def plan_meal_within_budget(args: MealPlanArgs, ctx: ToolContext) -> ToolOutput:
    addr = await delivery_address(ctx)
    deadline = parse_deadline(args.deliver_before, ctx.now)
    body = {
        "budget_kobo": args.budget_naira * 100,
        "party_size": args.party_size,
        "location": addr["location"],
        "deliver_by": deadline.isoformat() if deadline else None,
        "dietary": args.dietary,
        "exclude_allergens": args.exclude_allergens,
        "cuisines": args.cuisines,
        "include_drinks": args.include_drinks,
        "max_options": 3,
    }
    result = await ctx.api.post("/v1/meal-plans", body)
    plans, stored = [], {}
    for i, p in enumerate(result["plans"], start=1):
        ref = f"plan-{i}"
        stored[ref] = {
            "restaurant_id": p["restaurant_id"],
            "cart_lines": with_allergies(p["cart_lines"], args.exclude_allergens),
            "total_kobo": p["breakdown"]["total_kobo"],
        }
        plans.append(
            {
                "plan_ref": ref,
                "restaurant": p["restaurant_name"],
                "rating": _rating(p["restaurant_rating"]),
                "items": [f"{ln['quantity']} × {ln['name']}" for ln in p["items"]],
                "total": naira(p["breakdown"]["total_kobo"]),
                "delivery_fee": naira(p["breakdown"]["delivery_fee_kobo"]),
                "left_from_budget": naira(p["budget_remaining_kobo"]),
                "arrives_around": lagos_time(p["estimated_delivery_at"]),
                "why": p["rationale"],
            }
        )
    data: dict[str, Any] = {"plans": plans, "delivery_to": addr.get("label") or addr.get("line1")}
    if not plans:
        data["notes"] = result.get("notes", [])
        if result.get("cheapest_total_kobo"):
            data["cheapest_possible_total"] = naira(result["cheapest_total_kobo"])
    return ToolOutput(
        data,
        card={"type": "meal_plans", "plans": plans},
        artifacts={"plans": stored, "delivery_address": addr},
    )


async def create_order_draft(args: DraftArgs, ctx: ToolContext) -> ToolOutput:
    if args.plan_ref:
        plan = (ctx.artifacts.get("plans") or {}).get(args.plan_ref)
        if plan is None:
            raise ToolError(
                "unknown_plan", f"{args.plan_ref} is not one of the plans shown in this conversation"
            )
        restaurant_id, lines = plan["restaurant_id"], plan["cart_lines"]
    else:
        if not args.restaurant_id or not args.items:
            raise ToolError("invalid_arguments", "Provide plan_ref, or restaurant_id with items")
        restaurant_id = args.restaurant_id
        lines = [
            {
                "item_id": it.item_id,
                "quantity": it.quantity,
                "notes": it.notes,
                "selections": [{"group_id": c.group_id, "choice_ids": c.choice_ids} for c in it.choices],
            }
            for it in args.items
        ]
    body: dict[str, Any] = {
        "restaurant_id": restaurant_id,
        "lines": lines,
        "fulfillment": args.fulfillment,
        "voucher_code": args.voucher_code,
    }
    if args.fulfillment == "delivery":
        body["delivery_address"] = await order_address(ctx)
    out = await order_from_quote(ctx, await ctx.api.post("/v1/quotes", body), "order")
    if args.fulfillment == "delivery" and out.artifacts is not None:
        out.artifacts["delivery_address"] = body["delivery_address"]
    return out


def deliver_to(order: dict[str, Any]) -> str | None:
    """Where a delivery goes, in words. It is shown on the approval (WhatsApp has no order screen) but is kept
    out of the order summaries the model reads."""
    a = order.get("delivery_address")
    if order.get("fulfillment") != "delivery" or not a:
        return None
    said: list[str] = []
    for key in ("building", "line1", "estate", "area", "city"):
        part = str(a.get(key) or "").strip()
        # An address from the search has its area in the street already.
        written = {w.strip().lower() for text in said for w in text.split(",")}
        if part and part.lower() not in written:
            said.append(part)
    return ", ".join(said) or None


async def preview_confirm(args: OrderIdArgs, ctx: ToolContext) -> dict[str, Any]:
    order = await ctx.api.get(f"/v1/orders/{args.order_id}")
    s, kind = order_summary(order), kind_of(order)
    where = deliver_to(order)
    warning = (ctx.artifacts.get("allergy_warnings") or {}).get(args.order_id)
    notes = [ln.get("notes") or "" for ln in order["lines"]]
    allergies = next((n for n in notes if n.startswith("Allergies:")), None)
    said = [warning, f"The shop is told: {allergies}." if allergies else None]
    if where:
        said.append(f"Delivering to {where}.")
    elif order.get("fulfillment") == "pickup" and kind == "order":
        # A waybill is collected by who receives it.
        shop = ", ".join(p for p in (s["restaurant"], order.get("restaurant_address")) if p)
        said.append(f"You collect it yourself at {shop}.")
    said.append(f"You'll pay {s['total']} securely on the payment page.")
    if s["service_fee_includes"]:
        said.append(f"The service fee includes {s['service_fee_includes']}.")
    said.append("Card details are never shared with the assistant.")
    # WhatsApp shows no order next to the question. It comes last, as a long message is cut there.
    if chat_channel(ctx) == "whatsapp" and s["items"]:
        said.append(f"The order: {', '.join(s['items'])}.")
    return {
        "title": f"{'Place' if kind == 'order' else 'Pay for'} {name_of(order)}?",
        "order": s,
        "deliver_to": where,
        "message": " ".join(w for w in said if w),
    }


async def confirm_order(args: OrderIdArgs, ctx: ToolContext) -> ToolOutput:
    res = await ctx.api.post(
        f"/v1/orders/{args.order_id}/checkout", {}, idempotency_key=ctx.idempotency_key("checkout")
    )
    data = {
        "order_id": args.order_id,
        "status": res["status"],
        "amount": naira(res["amount_kobo"]),
        "payment_url": res["authorization_url"],
        "provider": res["provider"],
        "instruction": "Share the payment link. The order goes out automatically once the payment is verified by Yummy "
        "Chops.",
    }
    return ToolOutput(
        data,
        card={
            "type": "payment_link",
            "url": res["authorization_url"],
            "amount": naira(res["amount_kobo"]),
            "order_id": args.order_id,
        },
    )


async def get_order_status(args: OrderStatusArgs, ctx: ToolContext) -> ToolOutput:
    order, money, more = None, None, {}
    if args.order_id:
        order = await the_order(ctx, args.order_id)
    elif args.about_refund:
        order, money = await order_with_a_refund(ctx)
        order = order or (await my_order(ctx))[0]
    else:
        order, more = await my_order(ctx, says_paid=args.says_paid)
    if order is None:
        return no_order(money or more)
    said = await order_answer(ctx, order, money=money)
    return ToolOutput({**said.data, **more}, card=said.card)


def no_order(more: dict[str, Any]) -> ToolOutput:
    groups = more.get("group_orders")
    card = {"type": "group_orders", "groups": groups} if groups else None
    return ToolOutput({"message": "No orders yet", **more}, card=card)


async def order_answer(
    ctx: ToolContext,
    order: dict[str, Any],
    *,
    money: dict[str, Any] | None = None,
    decided: str | None = None,
) -> ToolOutput:
    """How an order is going. `money`: its refunds, when they were read already. `decided`: what was settled just now about
    something sold out; it is said once, and first."""
    news = order_news(order)
    if decided:
        others = [text for text in news.pop("changes", []) if text != decided]
        news |= {"changes": others} if others else {}
    first = {"decided": decided} if decided else {}
    money = money or await money_back(ctx, order)
    s = {**first, **please_choose(order), **order_summary(order), **news, **money}
    if order["status"] in _UNPAID:
        s["estimated_arrival"] = None  # so far only from the price check: it counts from when it is paid
    return ToolOutput(s, card={"type": "order_status", "order": s})


async def list_my_orders(args: ListOrdersArgs, ctx: ToolContext) -> ToolOutput:
    orders = await ctx.api.get("/v1/orders", limit=args.limit)
    return ToolOutput(
        {
            "orders": [
                {
                    "order_id": o["id"],
                    "short_code": o["short_code"],
                    "service": o.get("vertical", "food"),
                    "restaurant": o["restaurant_name"],
                    "status": o["status"],
                    "status_label": o.get("progress", {}).get("label"),
                    "total": naira(o["breakdown"]["total_kobo"]),
                    "placed": lagos_time(o["created_at"]),
                    **({"called_off": o["cancellation"]["text"]} if o.get("cancellation") else {}),
                    **({"please_choose": [q["text"] for q in asked]} if (asked := open_questions(o)) else {}),
                }
                for o in orders
            ]
        }
    )


async def reorder(args: OrderIdArgs, ctx: ToolContext) -> ToolOutput:
    before = await ctx.api.get(f"/v1/orders/{args.order_id}")
    addr = None  # the API then uses the address of the order before
    if before.get("fulfillment") == "delivery":
        try:
            addr = await order_address(ctx)
        except ToolError:
            if not before.get("delivery_address"):
                raise
    quote = await ctx.api.post(f"/v1/orders/{args.order_id}/reorder", {"delivery_address": addr})
    out = await order_from_quote(ctx, quote, "reorder")
    if quote.get("missing"):
        out.data["not_sold_any_more"] = quote["missing"]
        out.data["next_step"] = (
            f"Say first that what is under not_sold_any_more is not in it. {out.data['next_step']}"
        )
    return out


async def preview_cancel(args: CancelArgs, ctx: ToolContext) -> dict[str, Any]:
    order = await ctx.api.get(f"/v1/orders/{args.order_id}")
    said = order_news(order)
    note = said.get("cancel_note")  # until when it is free, or why it is too late
    if not said.get("can_cancel"):
        raise ToolError(
            "cannot_cancel",
            said.get("called_off")
            or note
            or "This order can no longer be cancelled here. Write to us in the Support tab if something is wrong with it.",
        )
    return {
        "title": f"Cancel {name_of(order)}?",
        "order": order_summary(order),
        **({"message": note} if note else {}),
    }


async def cancel_order(args: CancelArgs, ctx: ToolContext) -> ToolOutput:
    order = await ctx.api.post(f"/v1/orders/{args.order_id}/cancel", {"reason": args.reason})
    return await order_answer(ctx, order)


def _change_of(order: dict[str, Any], change_id: str) -> dict[str, Any]:
    change = next((c for c in order.get("changes") or [] if c["id"] == change_id), None)
    if change is None:
        raise ToolError("not_found", "I can't find that question on this order.")
    return change


def _settled(change: dict[str, Any]) -> ToolError:
    """The time to answer was over, the shop found it after all, or they answered on the order's page."""
    return ToolError("already_decided", f"That is settled already. {change['text']}")


async def preview_sold_out_answer(args: SoldOutAnswerArgs, ctx: ToolContext) -> dict[str, Any]:
    """What will happen and what comes back, from the order as it is now. It is read once more when the customer says yes:
    by then the question can be settled, and nothing is done about it any more."""
    order = await ctx.api.get(f"/v1/orders/{args.order_id}")
    change = _change_of(order, args.change_id)
    if change["state"] != "waiting":
        raise _settled(change)
    asked = next((q for q in open_questions(order) if q["change_id"] == args.change_id), None)
    if asked is None:
        raise ToolError("not_possible", "Only the customer who placed this order can choose.")
    choice = next((c for c in asked["choices"] if c["answer"] == args.answer), None)
    if choice is None:
        can = " or ".join(f"“{c['means']}”" for c in asked["choices"])
        raise ToolError("not_possible", f"{asked['text']} You can choose {can}.")
    back = choice.get("money_back")
    said = [asked["text"]]
    if asked.get("shop_says"):
        said.append(f"The shop says: “{asked['shop_says']}”.")
    if args.answer == "accept":
        title = f"Take {asked['offered_instead']} instead of {asked['sold_out']}?"
        if asked.get("contains_or_may_contain"):
            said.append(f"Contains or may contain: {', '.join(asked['contains_or_may_contain'])}.")
        if not back:
            said.append("The price stays the same.")
    elif args.answer == "remove":
        title = f"Leave out {asked['sold_out']}?"
        said.append("The rest of the order stays as it is.")
    else:
        title = f"Cancel {name_of(order)}?"
        said.append("The whole order is cancelled.")
    if back:  # in a group order a friend may have paid for it
        said.append(f"{back} goes back the way it was paid.")
    return {
        "title": title,
        "message": " ".join(said),
        **({"order": order_summary(order)} if args.answer == "cancel_order" else {}),
    }


async def answer_sold_out_question(args: SoldOutAnswerArgs, ctx: ToolContext) -> ToolOutput:
    try:
        order = await ctx.api.post(
            f"/v1/orders/{args.order_id}/changes/{args.change_id}", {"answer": args.answer}
        )
    except ApiError as exc:
        if exc.code != "already_decided":
            raise
        order = await ctx.api.get(f"/v1/orders/{args.order_id}")
        raise _settled(_change_of(order, args.change_id)) from exc
    return await order_answer(ctx, order, decided=_change_of(order, args.change_id)["text"])


#: The parts of an address that the customer can still change, as the approval says them: with a new text, and removed.
CHANGES_AT_THE_DOOR = {
    "building": ("House or flat", "The house or flat"),
    "estate": ("Estate", "The estate"),
    "gate": ("Gate", "The gate"),
    "instructions": ("For the rider", "The instructions for the rider"),
}


async def preview_instructions(args: InstructionsArgs, ctx: ToolContext) -> dict[str, Any]:
    """Each new text and the one it replaces, since the order keeps only the new one. The model does not read the old one:
    like the street, it stays out of the order summaries."""
    given = args.model_dump(exclude={"order_id"}, exclude_none=True)
    if not given:
        raise ToolError(
            "invalid_arguments",
            "Nothing to change: give the instructions, the estate, the house, the gate or the number to call",
        )
    order = await ctx.api.get(f"/v1/orders/{args.order_id}")
    if not order_news(order).get("can_change_instructions"):
        raise ToolError("cannot_change", "The delivery instructions of this order can no longer be changed.")
    if order.get("parcel") and any(k in given for k in _DOOR_KEYS):
        raise ToolError(
            "put_it_in_the_instructions",
            "A package has only its street and the instructions for the rider: put the estate, the house and the gate "
            "into the instructions.",
        )
    address = order.get("delivery_address") or {}
    said = []
    for key, (named, removed) in CHANGES_AT_THE_DOOR.items():
        if key not in given:
            continue
        new, before = given[key].strip(), address.get(key)
        said.append(f"{named}: “{new}”." if new else f"{removed} will be removed.")
        if before:
            said.append(f"Until now: “{before}”.")
    if args.contact_phone:
        said.append(f"The rider calls {args.contact_phone}.")
    return {
        "title": f"Change the delivery instructions of {kind_of(order)} {order['short_code']}?",
        "message": " ".join(said),
    }


async def change_delivery_instructions(args: InstructionsArgs, ctx: ToolContext) -> ToolOutput:
    order = await ctx.api.patch(
        f"/v1/orders/{args.order_id}/instructions",
        args.model_dump(exclude={"order_id"}, exclude_none=True),
    )
    return ToolOutput(
        {
            "order_id": order["id"],
            "short_code": order["short_code"],
            "message": "Saved. The rider sees it with the order.",
        }
    )


async def get_my_preferences(args: NoArgs, ctx: ToolContext) -> ToolOutput:
    p = await ctx.api.get("/v1/me/profile")
    data = {"dietary": p["dietary"], "allergens": p["allergens"]}
    if p["personalisation_consent"]:
        data |= {"personal_suggestions": "on", "favourite_cuisines": p["favourite_cuisines"]}
    else:
        data |= {
            "personal_suggestions": "off",
            "note": "The customer switched personal suggestions off in their profile. Suggest nothing from their past orders, "
            "favourites or tastes unless they ask for just that. Allergies and diets always count.",
        }
    return ToolOutput(data)


_PREFERENCE_LABELS = {
    "dietary": "Dietary needs",
    "allergens": "Allergies",
    "favourite_cuisines": "Favourite cuisines",
}


async def preview_preferences(args: PreferencesArgs, ctx: ToolContext) -> dict[str, Any]:
    """What will be saved, list by list; an emptied list reads 'none', so clearing allergies is never silent."""
    body = args.model_dump(exclude_none=True)
    if not body:
        raise ToolError("invalid_arguments", "Nothing to update")
    changes = [f"{_PREFERENCE_LABELS[k]}: {', '.join(v) if v else 'none'}" for k, v in body.items()]
    return {
        "title": "Save these preferences to your profile?",
        "message": ". ".join(changes) + ". Yummy uses them when it suggests meals.",
        "preferences": body,
    }


async def update_my_preferences(args: PreferencesArgs, ctx: ToolContext) -> ToolOutput:
    body = args.model_dump(exclude_none=True)
    if not body:
        raise ToolError("invalid_arguments", "Nothing to update")
    p = await ctx.api.patch("/v1/me/profile", body)
    return ToolOutput(
        {
            "saved": True,
            "dietary": p["dietary"],
            "allergens": p["allergens"],
            "favourite_cuisines": p["favourite_cuisines"],
        }
    )


async def list_saved_addresses(args: NoArgs, ctx: ToolContext) -> ToolOutput:
    addresses = await ctx.api.get("/v1/me/addresses")
    return ToolOutput(
        {
            "addresses": [
                {"label": a.get("label"), "line1": a["line1"], "area": a.get("area")} for a in addresses
            ]
        }
    )


async def get_delivery_tracking(args: OptionalOrderArgs, ctx: ToolContext) -> ToolOutput:
    if args.order_id:
        order, more = await the_order(ctx, args.order_id), {}
    else:
        order, more = await my_order(ctx)
    if order is None:
        return no_order(more)
    order_id = order["id"]
    t = await ctx.api.get(f"/v1/orders/{order_id}/tracking")
    return ToolOutput(
        {
            **please_choose(order),
            "order_id": order_id,
            "short_code": order["short_code"],
            "service": order.get("vertical"),
            "restaurant": order["restaurant_name"],
            "status_label": order.get("progress", {}).get("label"),
            "status": t["status"],
            "fulfillment": order.get("fulfillment"),
            "rider": t.get("rider_name"),
            "eta_minutes": t.get("eta_minutes"),
            "estimated_arrival": None if t["status"] in _UNPAID else arrival({**order, **t}),
            "has_live_location": bool(t.get("rider_location")),
            **order_news(order),
            **more,
        }
    )


def register(reg: ToolRegistry) -> None:
    add = reg.register
    add(
        ToolSpec(
            "search_restaurants",
            "Find restaurants (service='food'), supermarkets ('grocery'), pharmacies ('pharmacy'), market "
            "shoppers ('market') or beauty & skin care shops ('beauty'), open now by default, near the "
            "customer's delivery address. Optional browse category such as 'local', 'drinks' or 'skincare'. Also "
            "whether a shop that the customer names is open (service='all', open_now=false), and their favourite "
            "shops (only_favourites). no_orders_now: why a shop takes no orders at the moment.",
            SearchRestaurantsArgs,
            search_restaurants,
            EVERYONE,
        )
    )
    add(
        ToolSpec(
            "search_food_items",
            "Search dishes, groceries, over-the-counter pharmacy products, market foodstuff and beauty "
            "products by name or keyword across all partner restaurants and shops. items can be ordered (unless "
            "their shop has no_orders_now); sold_out cannot.",
            SearchFoodArgs,
            search_food_items,
            EVERYONE,
        )
    )
    add(
        ToolSpec(
            "get_restaurant_menu",
            "Get a restaurant's menu or a shop's product list (supermarket, pharmacy, market, beauty), with "
            "item ids, prices, sizes and required choices (e.g. protein, shade, weight or pack size). What is sold "
            "out is not in the menu but under sold_out.",
            MenuArgs,
            get_restaurant_menu,
            EVERYONE,
        )
    )
    add(
        ToolSpec(
            "plan_meal_within_budget",
            "Build complete meal plans that fit a total budget (including all fees) for a party size and an "
            "optional delivery deadline. Totals are computed by Yummy Chops' pricing engine.",
            MealPlanArgs,
            plan_meal_within_budget,
            EVERYONE,
            rate_per_minute=10,
            timeout_s=25,
        )
    )
    add(
        ToolSpec(
            "create_order_draft",
            "Create an order draft from a plan_ref or explicit items. Returns the exact price breakdown. "
            "Does not charge the customer.",
            DraftArgs,
            create_order_draft,
            EVERYONE,
            mutating=True,
            rate_per_minute=10,
        )
    )
    add(
        ToolSpec(
            "confirm_order",
            "Confirm a drafted order and create a secure payment link. Requires the "
            "customer's explicit approval.",
            OrderIdArgs,
            confirm_order,
            EVERYONE,
            requires_approval=True,
            preview=preview_confirm,
            if_declined="Nothing was charged. The unpaid order stays under Orders: they can still pay for it there, and it "
            "ends by itself if they don't.",
            mutating=True,
            rate_per_minute=6,
        )
    )
    add(
        ToolSpec(
            "get_order_status",
            "How an order is going (without order_id: the one on its way, else the latest, with what else they wait for in "
            "others_going_on, or in group_orders, whose order is their host's): first please_choose, when "
            "something is sold out and the customer has to choose; then its step, when it should arrive, whether it is late "
            "or still waits for a rider, why it was called off, how its refunds are getting on, and whether the customer can "
            "still cancel it or change its delivery instructions.",
            OrderStatusArgs,
            get_order_status,
            EVERYONE,
        )
    )
    add(
        ToolSpec(
            "list_my_orders", "List the customer's recent orders.", ListOrdersArgs, list_my_orders, EVERYONE
        )
    )
    add(
        ToolSpec(
            "reorder",
            "Create a new order draft with the same items as a previous order.",
            OrderIdArgs,
            reorder,
            EVERYONE,
            mutating=True,
            rate_per_minute=6,
        )
    )
    add(
        ToolSpec(
            "cancel_order",
            "Cancel an order. Only while get_order_status says can_cancel: usually until the restaurant or shop "
            "accepts it, and later on when we can't find a rider. Requires approval.",
            CancelArgs,
            cancel_order,
            EVERYONE,
            requires_approval=True,
            preview=preview_cancel,
            mutating=True,
            rate_per_minute=5,
        )
    )
    add(
        ToolSpec(
            "answer_sold_out_question",
            "Give the shop the customer's answer when something of their order is sold out (please_choose in "
            "get_order_status): take what is offered instead, leave it out, or cancel the order. Only with the choice that "
            "the customer made. Requires approval, which shows what happens and what is paid back.",
            SoldOutAnswerArgs,
            answer_sold_out_question,
            EVERYONE,
            requires_approval=True,
            preview=preview_sold_out_answer,
            mutating=True,
            rate_per_minute=10,
        )
    )
    add(
        ToolSpec(
            "change_delivery_instructions",
            "Change how the rider finds the customer, until the order is delivered: the estate, the house or flat, the "
            "gate, the delivery instructions, the number to call. Only what is given changes. Requires approval.",
            InstructionsArgs,
            change_delivery_instructions,
            EVERYONE,
            requires_approval=True,
            preview=preview_instructions,
            mutating=True,
            rate_per_minute=5,
        )
    )
    add(
        ToolSpec(
            "get_my_preferences",
            "Read the customer's dietary preferences and allergies.",
            NoArgs,
            get_my_preferences,
            EVERYONE,
        )
    )
    add(
        ToolSpec(
            "update_my_preferences",
            "Save dietary preferences, allergies or favourite cuisines the customer "
            "explicitly asked to save. Requires the customer's approval.",
            PreferencesArgs,
            update_my_preferences,
            EVERYONE,
            requires_approval=True,
            preview=preview_preferences,
            mutating=True,
            rate_per_minute=5,
        )
    )
    add(
        ToolSpec(
            "list_saved_addresses",
            "List the customer's saved delivery addresses.",
            NoArgs,
            list_saved_addresses,
            EVERYONE,
        )
    )
    add(
        ToolSpec(
            "get_delivery_tracking",
            "Live delivery tracking for an order (without order_id: as get_order_status): the rider, the minutes left, "
            "when it should arrive, and what get_order_status says about choosing, waiting and cancelling.",
            OptionalOrderArgs,
            get_delivery_tracking,
            EVERYONE,
        )
    )
    add(
        ToolSpec(
            "find_nearby_restaurants",
            "Recommend restaurants or shops that deliver to the customer's address, using road travel times: filter "
            "by cuisine, how fast it must arrive (max_minutes), rating and price level; sort by fastest, closest, "
            "best_rated or cheapest_delivery. Use for 'near me', 'fastest', 'closest' and similar questions.",
            NearbyArgs,
            find_nearby_restaurants,
            EVERYONE,
        )
    )
    add(
        ToolSpec(
            "compare_delivery_times",
            "Compare how fast (and at what delivery fee) named restaurants or shops can deliver to the customer.",
            CompareDeliveryArgs,
            compare_delivery_times,
            EVERYONE,
        )
    )


__all__ = [
    "delivery_address",
    "lagos_time",
    "naira",
    "order_line",
    "order_summary",
    "parse_deadline",
    "register",
]
