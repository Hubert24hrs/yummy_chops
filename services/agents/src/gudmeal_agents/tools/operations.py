"""Support, payment, restaurant, delivery, growth, admin and analytics tools."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Sequence
from typing import Any, Literal

from pydantic import Field

from ..api_client import ApiError
from .customer import (
    EVERYONE,
    chat_channel,
    kind_of,
    lagos_time,
    money_back,
    naira,
    name_of,
    order_line,
    order_news,
    order_summary,
)
from .registry import ToolArgs, ToolContext, ToolError, ToolId, ToolOutput, ToolRegistry, ToolSpec
from .services import SCREEN_LABELS, group_row

RESTAURANT_ROLES = frozenset({"restaurant_owner", "restaurant_manager", "restaurant_staff"})
RESTAURANT_MANAGERS = frozenset({"restaurant_owner", "restaurant_manager"})
SUPPORT = frozenset({"support_agent", "operations_manager", "super_admin"})
OPS = frozenset({"operations_manager", "super_admin"})
TEAM = SUPPORT | {"finance_manager"}  # who sees all orders, their refunds and their alerts on the API
MARKETING = frozenset({"marketing_manager", "super_admin"})
ANALYTICS = frozenset({"operations_manager", "finance_manager", "marketing_manager", "super_admin"})

SHOWN = 20  # orders or alerts in one answer, since what a model is given has a limit; the count says how many there are

HELP_ARTICLES: list[dict[str, str]] = [
    {
        "id": "fees",
        "title": "How delivery and service fees work",
        # The rates come from the settings (`fees_text` of /v1/config/public); this is for when those can't be read.
        "body": "Delivery fees depend on distance and are shown before you pay. A service fee applies, plus a small-order "
        "fee on small delivery orders, and VAT on these fees. The total you approve is exactly what you pay.",
    },
    {
        "id": "refunds",
        "title": "Refunds and missing items",
        "body": "If a restaurant or shop turns a paid order down or doesn't confirm it in time, everything you paid goes "
        "back to you automatically. For missing or wrong items, report the issue within 48 hours; our team reviews it. "
        "Approved refunds go back the way you paid. How fast depends on your bank: it can take up to 10 working days. If "
        "the bank can't tell which account you paid from, you add your bank details on the page of the order. We never ask "
        "for them in chat.",
    },
    {
        "id": "payment",
        "title": "Paying for an order",
        "body": "You pay by card, bank transfer or USSD on a secure payment page of our payment partners. Yummy Chops "
        "never asks for your card PIN or OTP in chat. Your order is confirmed once the payment is verified.",
    },
    {
        "id": "delivery-code",
        "title": "Delivery confirmation code",
        "body": "Each order has a 4-digit delivery code on its page. Only share it with the rider when you have your "
        "order. Never share it before delivery. If you collect the order yourself, show the shop your pickup code. For a "
        "package, send the delivery code to the person who receives it: they give it to the rider.",
    },
    {
        "id": "cancel",
        "title": "Cancelling an order",
        "body": "You can cancel for free until the restaurant or shop accepts your order (a package: until a rider takes "
        "it). After that they have started on it, so write to us in the Support tab if something is wrong. If we can't "
        "find a rider for a long time you can cancel as well, and you get all your money back. The page of your order "
        "always shows whether you can still cancel.",
    },
    {
        "id": "schedule",
        "title": "Scheduled and pickup orders",
        "body": "Choose 'Schedule' at checkout to order from 30 minutes to 7 days ahead, for a time the shop is open. The "
        "order arrives around the time you choose. You can also choose pickup and collect with your pickup code at the "
        "counter (no delivery fee).",
    },
]


def _rid(ctx: ToolContext, restaurant_id: str | None) -> str:
    if restaurant_id:
        return restaurant_id
    ids = list(ctx.caller.restaurant_roles)
    if len(ids) == 1:
        return ids[0]
    raise ToolError("invalid_arguments", "Which restaurant? Provide restaurant_id")


# What a request to our team can be about, as in the apps (ADR-0042).
Category = Literal[
    "missing_item",
    "wrong_order",
    "damaged",
    "quality",
    "substitution",
    "late_delivery",
    "not_received",
    "payment",
    "rider",
    "shop",
    "account",
    "other",
]
CATEGORY_HELP = (
    "missing_item (something is missing), wrong_order (they got the wrong thing), damaged (damaged or spilled), quality (bad "
    "or spoiled), substitution (something was replaced), late_delivery (it came late), not_received (it never came), payment "
    "(a payment or refund), rider, shop, account or other"
)


class ThingArg(ToolArgs):
    name: str = Field(min_length=2, max_length=200, description="Its name, as in the items of the order")
    quantity: int = Field(default=1, ge=1, le=100, description="How many of them")


THINGS_HELP = (
    "Which things of the order it is about, when the customer says so: only for missing_item, wrong_order, damaged, quality "
    "and substitution"
)


class TicketArgs(ToolArgs):
    category: Category = Field(description=CATEGORY_HELP)
    description: str = Field(
        min_length=5, max_length=1500, description="What happened, in the customer's own words"
    )
    order_id: ToolId | None = Field(
        default=None,
        description="The order it is about; needed for everything about food, things or a delivery",
    )
    things: list[ThingArg] = Field(default_factory=list, max_length=20, description=THINGS_HELP)


class RefundReviewArgs(ToolArgs):
    order_id: ToolId
    reason: str = Field(
        min_length=5, max_length=1000, description="Why they want it, in the customer's own words"
    )
    category: Category = Field(default="payment", description=f"What went wrong: {CATEGORY_HELP}")
    things: list[ThingArg] = Field(default_factory=list, max_length=20, description=THINGS_HELP)


class MyRequestsArgs(ToolArgs):
    reference: str | None = Field(
        default=None,
        pattern=r"^([Hh][Ee][Ll][Pp]-)?[A-Za-z0-9]{6}$",
        description="The number of one request, such as HELP-7K2M9Q. Omit for the latest ones",
    )


class TeamRequestsArgs(ToolArgs):
    number: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9-]{4,20}$",
        description="Only the request with this number (HELP-7K2M9Q), or those about the order with this code; solved ones "
        "too. Omit for all that still need somebody",
    )


class CustomerFiguresArgs(ToolArgs):
    order_code: str = Field(
        pattern=r"^#?[A-Za-z0-9]{6}$",
        description="The code of one of their orders, such as K7M2QX: never a name, a phone number or an e-mail address",
    )


class HelpArgs(ToolArgs):
    query: str = Field(min_length=2, max_length=200)


class OrderArg(ToolArgs):
    order_id: ToolId


# What is still going on at a shop, as on its orders page.
CURRENT = (
    "submitted_to_restaurant",
    "restaurant_accepted",
    "preparing",
    "ready_for_pickup",
    "rider_assigned",
    "picked_up",
    "in_transit",
)
CALLED_OFF = ("cancelled", "refund_pending", "refunded")


class RestaurantOrdersArgs(ToolArgs):
    restaurant_id: ToolId | None = None
    status: (
        Literal[
            "submitted_to_restaurant",
            "restaurant_accepted",
            "preparing",
            "ready_for_pickup",
            "rider_assigned",
            "picked_up",
            "in_transit",
            "called_off",
        ]
        | None
    ) = Field(
        default=None,
        description="Only the orders at this step (called_off: turned down, cancelled or refunded). "
        "Without it: every current order",
    )


class AcceptArgs(ToolArgs):
    order_id: ToolId
    prep_minutes: int = Field(ge=1, le=180)
    restaurant_id: ToolId | None = None


class MoreTimeArgs(ToolArgs):
    order_id: ToolId
    minutes: int = Field(
        ge=1, le=60, description="How much longer the kitchen needs, such as 5, 10, 15, 20 or 30"
    )
    restaurant_id: ToolId | None = None


class RejectArgs(ToolArgs):
    order_id: ToolId
    reason: str = Field(min_length=3, max_length=300, description="In a few words: the customer reads it")
    sold_out_item_ids: list[ToolId] = Field(
        default_factory=list,
        max_length=50,
        description="item_id of what the shop has no more of, from this order. They are switched off on the menu",
    )
    restaurant_id: ToolId | None = None


class AvailabilityArgs(ToolArgs):
    item_id: ToolId
    available: bool
    restaurant_id: ToolId | None = None


class AnalyticsArgs(ToolArgs):
    days: int = Field(default=14, ge=1, le=90)
    restaurant_id: ToolId | None = None


class ShopRecordArgs(ToolArgs):
    shop: str = Field(
        min_length=2, max_length=80, description="The shop's name, with its area when there are several"
    )
    days: int = Field(default=30, ge=1, le=90)


class AssignArgs(ToolArgs):
    order_id: ToolId
    rider_uid: ToolId
    reason: str = Field(min_length=3, max_length=300)


class NoArgs(ToolArgs):
    pass


# ---------------------------------------------------------------- support & payment -------------
SOLVED = ("resolved", "closed")
NEVER_CAME = (
    "The customer says that on the page of the order, with the button 'I did not receive this order' (a package: 'My package "
    "did not arrive'): it puts the order under review at once. Open it for them with open_screen('order')."
)


def _request(ticket: dict[str, Any]) -> dict[str, Any]:
    """A request to our team as its owner hears of it: the number they can give, how it stands, our team's latest answer and
    when the next one comes, all in the API's words."""
    refund = ticket.get("refund")
    row = {
        "reference": ticket["reference"],
        "about": ticket["category_label"],
        "things": [f"{x['quantity']} × {x['name']}" for x in ticket.get("lines") or []],
        "order_code": ticket.get("order_code"),
        "sent": lagos_time(ticket["created_at"]),
        "status_label": ticket["status_label"],
        "our_last_answer": ticket.get("resolution"),
        "refund": {"amount": naira(refund["amount_kobo"]), "text": refund["text"]} if refund else None,
        "when_we_answer": ticket.get("answer_text"),
    }
    return {k: v for k, v in row.items() if v}


def _sent(ticket: dict[str, Any], **more: Any) -> ToolOutput:
    card = {"type": "support_ticket", "ticket_id": ticket["id"], "reference": ticket["reference"]}
    return ToolOutput({**_request(ticket), **more}, card=card)


def _called(name: str) -> str:
    return " ".join(name.casefold().split())


def _lines_of(order: dict[str, Any], things: list[ThingArg]) -> list[dict[str, int]]:
    """The places in the order of the things that the customer names. What is not in it, or could be several, is asked about:
    nothing is guessed."""
    in_it = [order_line(ln) for ln in order.get("lines") or []]
    full = [_called(text.split(" × ", 1)[1]) for text in in_it]  # with the chosen options
    names = [_called(ln["name"]) for ln in order.get("lines") or []]
    places = []
    for thing in things:
        wanted = _called(thing.name)
        found = (
            [i for i, name in enumerate(full) if name == wanted]
            or [i for i, name in enumerate(names) if name == wanted]
            or [i for i, name in enumerate(names) if wanted in name or name in wanted]
        )
        if len(found) != 1:
            why = "is more than one thing in" if found else "is not in"
            raise ToolError(
                "invalid_arguments", f"“{thing.name}” {why} order {order['short_code']}: {'; '.join(in_it)}"
            )
        places.append({"line": found[0], "quantity": thing.quantity})
    return places


def _not_as_a_request(order: dict[str, Any], category: str) -> None:
    """What never came is reported on the order's own page, for as long as the API offers that there."""
    if category == "not_received" and (order.get("actions") or {}).get("not_received"):
        raise ToolError("on_the_order_page", NEVER_CAME)


async def _ask_our_team(
    ctx: ToolContext, order_id: str | None, category: str, text: str, things: list[ThingArg]
) -> dict[str, Any]:
    order = None
    if order_id and (things or category == "not_received"):
        order = await ctx.api.get(f"/v1/orders/{order_id}")
        _not_as_a_request(order, category)
    if things and order is None:
        raise ToolError("invalid_arguments", "Which order are these things from? Give its order_id")
    return await ctx.api.post(
        "/v1/support/tickets",
        {
            "category": category,
            "description": text,
            "order_id": order_id,
            "lines": _lines_of(order, things) if order else [],
            "channel": chat_channel(ctx),
        },
    )


async def create_support_ticket(args: TicketArgs, ctx: ToolContext) -> ToolOutput:
    return _sent(await _ask_our_team(ctx, args.order_id, args.category, args.description, args.things))


async def preview_refund(args: RefundReviewArgs, ctx: ToolContext) -> dict[str, Any]:
    order = await ctx.api.get(f"/v1/orders/{args.order_id}")
    # Before they agree to it: nobody approves what can't be sent.
    _not_as_a_request(order, args.category)
    _lines_of(order, args.things)
    about = ", ".join(f"{t.quantity} × {t.name}" for t in args.things)
    return {
        "title": f"Send a refund request for {kind_of(order)} {order['short_code']}?",
        "message": (f"It is about {about}. " if about else "")
        + "Our team will review it. If it is approved, the money goes back the way you paid. "
        + f"They read: “{args.reason}”.",
        "order": order_summary(order),
        "reason": args.reason,
    }


async def request_refund_review(args: RefundReviewArgs, ctx: ToolContext) -> ToolOutput:
    text = f"Refund request: {args.reason}"
    ticket = await _ask_our_team(ctx, args.order_id, args.category, text, args.things)
    return _sent(ticket, message="Refunds are decided by the Yummy Chops team, not the assistant.")


#: Somebody who also works in a shop or rides asks our team there; here they are a customer.
SENT_FROM = {"shop": "the partner dashboard", "rider": "the rider app"}


async def get_my_requests(args: MyRequestsArgs, ctx: ToolContext) -> ToolOutput:
    asked = await ctx.api.get("/v1/support/tickets", role="customer")  # the newest first
    if args.reference:
        number = f"HELP-{args.reference.upper().removeprefix('HELP-')}"
        asked = [t for t in asked if t["reference"] == number]
        if not asked:
            for role, place in SENT_FROM.items():
                theirs = await ctx.api.get("/v1/support/tickets", role=role)
                if any(t["reference"] == number for t in theirs):
                    raise ToolError(
                        "sent_elsewhere", f"You sent {number} from {place}. The answer is there, under Help."
                    )
            raise ToolError("not_found", f"There is no request {number} on this account.")
    asked.sort(key=lambda t: t["status"] in SOLVED)  # those that are not solved come first
    support = {"type": "navigate", "screen": "support", "params": {}, "label": SCREEN_LABELS["support"]}
    return ToolOutput(
        {"count": len(asked), "requests": [_request(t) for t in asked[:5]]}, card=support if asked else None
    )


async def search_help_articles(args: HelpArgs, ctx: ToolContext) -> ToolOutput:
    words = set(re.findall(r"[a-z]{3,}", args.query.lower()))
    scored = sorted(
        HELP_ARTICLES,
        key=lambda a: -len(words & set(re.findall(r"[a-z]{3,}", (a["title"] + " " + a["body"]).lower()))),
    )
    return ToolOutput({"articles": [await _with_the_rates(a, ctx) for a in scored[:2]]})


async def _with_the_rates(article: dict[str, str], ctx: ToolContext) -> dict[str, str]:
    if article["id"] != "fees":
        return article
    try:
        text = (await ctx.api.get("/v1/config/public")).get("fees_text")
    except ApiError:
        text = None
    return {**article, "body": text} if text else article


#: So many of an order's payment pages are asked about, the newest first: the customer may have paid on an earlier one.
PAGES_ASKED = 3


def _arrived(payments: Sequence[dict[str, Any]], of_the_order: str | None) -> dict[str, Any] | None:
    """The payment that came in, before one that came but does not match the order. Of two that came, the one that paid
    the order: the other goes back."""
    came = [p for p in payments if p["status"] in ("succeeded", "flagged")]
    return min(came, key=lambda p: (p["status"] == "flagged", p["reference"] != of_the_order), default=None)


async def get_payment_status(args: OrderArg, ctx: ToolContext) -> ToolOutput:
    path = f"/v1/orders/{args.order_id}"
    order = await ctx.api.get(path)
    if order.get("audience", "customer") != "customer":
        raise ToolError(
            "not_yours",
            "I can only look up the payments of your own orders. Our team finds all others on the Payments page of the "
            "Command Centre.",
        )
    payments = await ctx.api.get(f"{path}/payments")
    group = order.get("group_order_id")
    if group and (
        any(p.get("purpose") == "group_share" for p in payments)
        or order_news(order).get("pay_on_screen") == "group"
    ):
        # Everybody pays a share of their own, and the newest payment can be a friend's: the group's page knows who paid.
        shares = group_row(await ctx.api.get(f"/v1/group-orders/{group}"))
        back = await money_back(ctx, order)
        return ToolOutput(
            {"order_id": args.order_id, "status": "paid_in_shares", "group_order": shares, **back}
        )
    # A cart from several shops is paid at once, with a payment that belongs to none of its orders before it came in: only
    # the order says which one it is.
    newest = (order.get("payment") or {}).get("reference")
    pages = [page for page in dict.fromkeys([newest, *(p["reference"] for p in reversed(payments))]) if page]
    payment = _arrived(payments, newest)
    if payment is None and not pages:
        return ToolOutput({"status": "no_payment", "message": "No payment has been started for this order"})
    if payment is None:
        asked = []
        for page in pages[:PAGES_ASKED]:
            asked.append(await ctx.api.post("/v1/payments/verify", {"reference": page}))  # server-side check
            if _arrived(asked, newest):
                break
        payment = _arrived(asked, newest) or asked[0]
        if payment.get("purpose") == "basket" and payment["status"] == "succeeded":
            # This order's part of it has a payment of its own now.
            own = await ctx.api.get(f"{path}/payments")
            payment = _arrived(own, newest) or payment
    whole_cart = payment.get("purpose") == "basket"
    return ToolOutput(
        {
            "order_id": args.order_id,
            "status": payment["status"],
            **(
                {
                    "paid_together": "One payment for all shops of the cart, so this is not the amount of this order."
                }
                if whole_cart
                else {"amount": naira(payment["amount_kobo"])}
            ),
            "refunded": naira(payment.get("refunded_kobo", 0)),
            "reference": payment["reference"],
            **await money_back(ctx, order),
        }
    )


_CONTACTS = re.compile(r"\+?\d[\d\s().-]{6,}\d|[^\s@]+@[^\s@]+\.[^\s@]+")


def without_contacts(text: str | None, most: int = 200) -> str | None:
    """What somebody wrote, for our team's assistant: phone numbers and e-mail addresses stay in the Command Centre."""
    return _CONTACTS.sub("…", text)[:most] if text else None


# How a refund stands, in the words of the Command Centre. Those that need somebody of our team come first.
REFUND_STANDS = {
    "requested": "waits for a decision",
    "needs_attention": "needs the customer's bank details",
    "failed": "did not go through",
    "approved": "is approved",
    "processing": "is on its way",
    "succeeded": "was paid back",
    "rejected": "was not approved",
    "called_off": "was called off",
}
NEEDS_US = ("requested", "needs_attention", "failed")
ON_ITS_WAY = ("approved", "processing")


def _how_many(rows: Sequence[Any], most: int) -> int | str:
    """The API gives no more than `most` of them."""
    return len(rows) if len(rows) < most else f"{most} or more"


def _team_refund(refund: dict[str, Any], order_code: str | None) -> dict[str, Any]:
    """Whose it is and which account it goes to are on the Refunds page."""
    stands = refund["status"]
    row = {
        "amount": naira(refund["amount_kobo"]),
        "stands": REFUND_STANDS.get(stands, stands),
        "why": refund.get("reason_label") or without_contacts(refund["reason"]),
        "asked_for": lagos_time(refund["created_at"]),
        "asked_for_by": refund.get("requested_by_name"),
        "order_code": order_code,
        "order_id": refund["order_id"],
        "what_went_wrong": without_contacts(refund.get("provider_note")) if stands == "failed" else None,
    }
    return {k: v for k, v in row.items() if v}


async def _order_codes(ctx: ToolContext, refunds: list[dict[str, Any]]) -> dict[str, str]:
    """What our team calls these orders. The list of refunds has only their ids."""
    ids = list(dict.fromkeys(r["order_id"] for r in refunds if r["order_id"]))
    orders = await asyncio.gather(*(ctx.api.get(f"/v1/orders/{i}") for i in ids), return_exceptions=True)
    return {i: o["short_code"] for i, o in zip(ids, orders, strict=True) if isinstance(o, dict)}


async def list_pending_refunds(args: NoArgs, ctx: ToolContext) -> ToolOutput:
    states = (*NEEDS_US, *ON_ITS_WAY)
    answers = await asyncio.gather(*(ctx.api.get("/v1/admin/refunds", status=s) for s in states))
    found = dict(zip(states, answers, strict=True))
    waiting = sorted((r for s in NEEDS_US for r in found[s]), key=lambda r: r["created_at"])[:SHOWN]
    codes = await _order_codes(ctx, waiting)
    return ToolOutput(
        {
            "to_decide": _how_many(found["requested"], 100),
            "need_bank_details": _how_many(found["needs_attention"], 100),
            "did_not_go_through": _how_many(found["failed"], 100),
            "on_their_way": _how_many([r for s in ON_ITS_WAY for r in found[s]], 100),
            "refunds": [_team_refund(r, codes.get(r["order_id"])) for r in waiting],
        }
    )


async def get_customer_figures(args: CustomerFiguresArgs, ctx: ToolContext) -> ToolOutput:
    """Found by the code of an order, and without their name, number or address: those stay on the Customers page."""
    code = args.order_code.removeprefix("#").upper()
    found = await ctx.api.post("/v1/admin/customers/search", {"q": code})  # whose order it is comes first
    page = await ctx.api.get(f"/v1/admin/customers/{found[0]['uid']}") if found else {}
    # Six letters can also be the beginning of somebody's name.
    if code not in {o["code"] for o in page.get("orders") or []}:
        raise ToolError(
            "not_found",
            f"No customer has {code} among their latest orders. The Customers page also finds older orders, and people by "
            "their name, number or e-mail address",
        )
    counts, block = page["counts"], page.get("blocked")
    requests, refunds = page.get("tickets") or [], page.get("refunds") or []
    return ToolOutput(
        {
            "order_code": code,
            "orders": counts["orders"],
            "completed": counts["completed"],
            "called_off_by_the_customer": counts["called_off_by_customer"],
            "blocked": {"since": lagos_time(block["at"]), "why": without_contacts(block["reason"])}
            if block
            else False,
            "requests": _how_many(requests, 20),
            "latest_requests": [
                {
                    "reference": t["reference"],
                    "about": t["category_label"],
                    "status": t["status"],
                    "sent": lagos_time(t["created_at"]),
                }
                for t in requests[:5]
            ],
            "refunds": _how_many(refunds, 20),
            "latest_refunds": [_team_refund(r, r.get("order_code")) for r in refunds[:5]],
        }
    )


def _team_request(ticket: dict[str, Any]) -> dict[str, Any]:
    """Whose it is and what they wrote are on the request's own page, which the number leads to."""
    refund = ticket.get("refund")
    row = {
        "reference": ticket["reference"],
        "about": ticket["category_label"],
        "from": ticket.get("opened_by_role"),
        "order_code": ticket.get("order_code"),
        "shop": ticket.get("restaurant_name"),
        "emergency": ticket.get("emergency"),
        "priority": ticket["priority"],
        "status": ticket["status"],
        "passed_on": lagos_time(ticket.get("escalated_at")),
        "passed_on_because": without_contacts(ticket.get("escalation_reason")),
        "overdue": ticket.get("overdue"),
        "waiting_since": lagos_time(ticket.get("waiting_since")),
        "not_solved_after_all": ticket.get("reopened"),
        "with": ticket.get("assigned_name") or (None if ticket["status"] in SOLVED else "nobody"),
        "refund": f"{naira(refund['amount_kobo'])}, {refund['status']}" if refund else None,
    }
    return {k: v for k, v in row.items() if v}


async def list_open_tickets(args: TeamRequestsArgs, ctx: ToolContext) -> ToolOutput:
    if args.number:
        found = await ctx.api.get("/v1/admin/support/tickets", q=args.number)
        return ToolOutput({"count": len(found), "requests": [_team_request(t) for t in found[:SHOWN]]})
    # Also those that somebody has taken on or that were passed on, and the most urgent first.
    tickets = await ctx.api.get("/v1/admin/support/tickets", status="active")
    return ToolOutput(
        {
            "count": len(tickets),
            "overdue": sum(bool(t.get("overdue")) for t in tickets),
            "passed_on": sum(t["status"] == "escalated" for t in tickets),
            "with_nobody": sum(not t.get("assigned_to") for t in tickets),
            "requests": [_team_request(t) for t in tickets[:SHOWN]],
        }
    )


# ---------------------------------------------------------------- restaurant ------------------
# The shop's `actions` of an order, and the tool that does each of them.
SHOP_TOOLS = {
    "accept": "accept_order",
    "reject": "reject_order",
    "cannot_fulfil": "reject_order",
    "more_time": "add_more_time",
}


def _possible(order: dict[str, Any]) -> list[str]:
    actions = order.get("actions") or {}
    return list(dict.fromkeys(tool for action, tool in SHOP_TOOLS.items() if actions.get(action)))


def _for_the_kitchen(line: dict[str, Any]) -> str:
    return order_line(line) + (f". Note: {line['notes']}" if line.get("notes") else "")


def _in_the_kitchen(order: dict[str, Any]) -> bool:
    """Taken and not ready yet: also when a rider is already on the way, or while the customer chooses something else. (Then it
    can't be marked ready, but there can be more time for it.)"""
    actions = order.get("actions") or {}
    return bool(actions.get("ready") or actions.get("more_time"))


def _kitchen_order(order: dict[str, Any]) -> dict[str, Any]:
    """What the kitchen must not miss comes first. The pickup code, phone numbers and the customer's name stay out."""
    seconds, earning = order.get("accept_seconds_left"), order.get("restaurant_earning_kobo")
    rider = order.get("rider") or {}
    here = order["status"] == "rider_assigned" and bool(order.get("arrived_at_shop_at"))
    row = {
        "ALLERGIES": order.get("allergy_notes") or None,
        "order_id": order["id"],
        "short_code": order["short_code"],
        "status": order["status"],
        "minutes_left_to_answer": None if seconds is None else seconds // 60,
        "ready_by": lagos_time(order.get("ready_by")) if _in_the_kitchen(order) else None,
        "ready_since": lagos_time(order.get("ready_at")),
        # It can't be ready before they have answered, or before the time to answer is over.
        "customer_is_choosing": [c["text"] for c in order.get("changes") or [] if c["state"] == "waiting"]
        or None,
        "can_report_sold_out": (order.get("actions") or {}).get("change_items") or None,
        "late": order.get("late") or None,
        "items": [{"item_id": ln["item_id"], "item": _for_the_kitchen(ln)} for ln in order["lines"]],
        "rider": rider.get("name"),
        "rider_is_here": here or None,
        "rider_minutes_away": None if here else rider.get("eta_minutes"),
        "called_off": (order.get("cancellation") or {}).get("text"),
        "possible": _possible(order) or None,
        "placed": lagos_time(order["created_at"]),
        "your_earning": None if earning is None else naira(earning),
    }
    return {k: v for k, v in row.items() if v is not None}


def _urgency(order: dict[str, Any]) -> tuple[bool, bool, str]:
    """Orders without an answer, then what the kitchen has to finish, then the rest; what is due first comes first."""
    new = (order.get("actions") or {}).get("accept")
    return not new, not _in_the_kitchen(order), order.get("ready_by") or order["created_at"]


async def _shop_orders(ctx: ToolContext, rid: str, status: Sequence[str]) -> list[dict[str, Any]]:
    return await ctx.api.get(f"/v1/partner/restaurants/{rid}/orders", status=list(status), limit=200)


async def list_restaurant_orders(args: RestaurantOrdersArgs, ctx: ToolContext) -> ToolOutput:
    rid = _rid(ctx, args.restaurant_id)
    if args.status == "called_off":
        orders = await _shop_orders(ctx, rid, CALLED_OFF)  # the newest first, as the API gives them
    else:
        orders = sorted(await _shop_orders(ctx, rid, [args.status] if args.status else CURRENT), key=_urgency)
    return ToolOutput(
        {"restaurant_id": rid, "count": len(orders), "orders": [_kitchen_order(o) for o in orders[:SHOWN]]}
    )


async def _shop_order(ctx: ToolContext, args: Any, tool: str) -> dict[str, Any]:
    """The order that `tool` is asked for, as the shop sees it; refused when the shop can't do that with it now."""
    orders = await _shop_orders(ctx, _rid(ctx, args.restaurant_id), CURRENT)
    order = next((o for o in orders if o["id"] == args.order_id), None)
    if order is None:
        raise ToolError("not_found", "Not one of the shop's current orders: it may be finished or called off")
    if tool not in _possible(order):
        raise ToolError(
            "not_possible",
            f"That can't be done with order {order['short_code']} now (its status is {order['status']})",
        )
    return order


def _shop_answer(order: dict[str, Any], **more: Any) -> ToolOutput:
    """Only what is needed: the API's answer also holds the pickup code and the customer's name."""
    return ToolOutput(
        {"order_id": order["id"], "short_code": order["short_code"], "status": order["status"], **more}
    )


async def preview_accept(args: AcceptArgs, ctx: ToolContext) -> dict[str, Any]:
    order = await _shop_order(ctx, args, "accept_order")
    items = [_for_the_kitchen(ln) for ln in order["lines"]]
    allergies = f"ALLERGIES: {', '.join(order['allergy_notes'])}. " if order.get("allergy_notes") else ""
    return {
        "title": f"Accept order {order['short_code']}?",
        "items": items,
        "message": f"{allergies}Preparation time: {args.prep_minutes} minutes. {'; '.join(items)}",
    }


async def accept_order(args: AcceptArgs, ctx: ToolContext) -> ToolOutput:
    rid = _rid(ctx, args.restaurant_id)
    o = await ctx.api.post(
        f"/v1/partner/restaurants/{rid}/orders/{args.order_id}/accept", {"prep_minutes": args.prep_minutes}
    )
    return _shop_answer(o, ready_by=lagos_time(o.get("ready_by")))


async def preview_more_time(args: MoreTimeArgs, ctx: ToolContext) -> dict[str, Any]:
    order = await _shop_order(ctx, args, "add_more_time")
    due = lagos_time(order.get("ready_by"))
    said = f"It {'should have been' if order.get('late') else 'should be'} ready by {due}. " if due else ""
    return {
        "title": f"Add {args.minutes} minute{'' if args.minutes == 1 else 's'} to order {order['short_code']}?",
        "message": f"{said}We tell the customer that it takes longer.",
    }


async def add_more_time(args: MoreTimeArgs, ctx: ToolContext) -> ToolOutput:
    rid = _rid(ctx, args.restaurant_id)
    o = await ctx.api.post(
        f"/v1/partner/restaurants/{rid}/orders/{args.order_id}/more-time", {"minutes": args.minutes}
    )
    return _shop_answer(o, ready_by=lagos_time(o.get("ready_by")))


def _names(order: dict[str, Any], item_ids: list[str]) -> list[str]:
    return list(dict.fromkeys(ln["name"] for ln in order["lines"] if ln["item_id"] in item_ids))


async def preview_reject(args: RejectArgs, ctx: ToolContext) -> dict[str, Any]:
    order = await _shop_order(ctx, args, "reject_order")
    # The API passes over an item that is not in the order without a word.
    if unknown := set(args.sold_out_item_ids) - {ln["item_id"] for ln in order["lines"]}:
        raise ToolError("invalid_arguments", f"Not in this order: {', '.join(sorted(unknown))}")
    sold_out, code = _names(order, args.sold_out_item_ids), order["short_code"]
    return {
        "title": f"Reject order {code}?"
        if order["actions"].get("reject")
        else f"Tell the customer you can't fulfil order {code}?",
        "items": [_for_the_kitchen(ln) for ln in order["lines"]],
        "message": f"The customer gets all their money back and reads your reason: “{args.reason}”."
        + (f" Sold out on your menu from now on: {', '.join(sold_out)}." if sold_out else ""),
    }


async def reject_order(args: RejectArgs, ctx: ToolContext) -> ToolOutput:
    rid = _rid(ctx, args.restaurant_id)
    o = await ctx.api.post(
        f"/v1/partner/restaurants/{rid}/orders/{args.order_id}/reject",
        {"reason": args.reason, "sold_out_item_ids": args.sold_out_item_ids},
    )
    sold_out = _names(o, args.sold_out_item_ids)
    return _shop_answer(o, **({"switched_off": sold_out} if sold_out else {}))


async def preview_availability(args: AvailabilityArgs, ctx: ToolContext) -> dict[str, Any]:
    rid = _rid(ctx, args.restaurant_id)
    menu = await ctx.api.get(f"/v1/partner/restaurants/{rid}/menu")
    name = next((i["name"] for i in menu["items"] if i["id"] == args.item_id), None)
    if name is None:
        raise ToolError("not_found", "This is not on the menu of the shop.")
    said = (
        "Customers can order it again."
        if args.available
        else "Nobody can order it until somebody marks it available again."
    )
    shops = [s["restaurant"] for s in await ctx.api.get("/v1/partner/restaurants")]
    if any(s.get("menu_restaurant_id") for s in shops if rid in (s["id"], s.get("menu_restaurant_id"))):
        said += " That counts for every branch with this menu."
    return {"title": f"Mark {name} {'available' if args.available else 'sold out'}?", "message": said}


async def set_item_availability(args: AvailabilityArgs, ctx: ToolContext) -> ToolOutput:
    rid = _rid(ctx, args.restaurant_id)
    item = await ctx.api.patch(
        f"/v1/partner/restaurants/{rid}/items/{args.item_id}/availability", {"available": args.available}
    )
    return ToolOutput({"item": item["name"], "available": item["is_available"]})


def _percent(rate: float | None) -> str | None:
    return None if rate is None else f"{round(rate * 100)}%"


def _how_it_does(figures: dict[str, Any]) -> dict[str, Any]:
    """How a shop treats its orders (ADR-0043). What nobody knows yet, or an older answer does not say, is left out."""
    row = {
        "orders": figures.get("orders"),
        "acceptance_rate": _percent(figures.get("acceptance_rate")),
        "keeping_rate": _percent(figures.get("keeping_rate")),
        "late_rate": _percent(figures.get("late_rate")),
        "correct_rate": _percent(figures.get("correct_rate")),
        "minutes_to_accept": figures.get("accept_minutes"),
        "minutes_to_prepare": figures.get("prep_minutes", figures.get("avg_prep_minutes")),
        "why_orders_were_called_off": figures.get("reasons") or None,
    }
    return {k: v for k, v in row.items() if v is not None}


def _what_people_say(record: dict[str, Any]) -> dict[str, Any]:
    complaints = {kind.replace("_", " "): n for kind, n in (record.get("complaints") or {}).items()}
    ratings = record.get("rating_count")
    return {
        **({"complaints": complaints} if complaints else {}),
        **({"rating": record["rating"], "ratings": ratings} if ratings else {}),
    }


async def get_restaurant_analytics(args: AnalyticsArgs, ctx: ToolContext) -> ToolOutput:
    rid = _rid(ctx, args.restaurant_id)
    a = await ctx.api.get(f"/v1/partner/restaurants/{rid}/analytics", days=args.days)
    reviews = [
        {"stars": r["stars"], "comment": without_contacts(r["comment"])}
        for r in a.get("reviews") or []
        if r["comment"]
    ]
    return ToolOutput(
        {
            "period_days": a["period_days"],
            "orders_completed": a["orders_completed"],
            "gross_sales": naira(a["gross_sales_kobo"]),
            "net_earnings": naira(a["net_earnings_kobo"]),
            "average_order": naira(a["average_order_kobo"]),
            **_how_it_does(a),
            **_what_people_say(a),
            **({"latest_reviews": reviews[:3]} if reviews else {}),
            "top_items": a["top_items"],
            "forecast_next_7_days_orders": a["forecast_next_7_days_orders"],
        },
        card={"type": "analytics", "series": a["series"]},
    )


# ---------------------------------------------------------------- delivery & admin -------------
async def _our_shop(ctx: ToolContext, name: str) -> dict[str, Any]:
    """The one shop that is meant: our team knows its name, not its id. Those that customers can't see count too."""
    asked = set(re.findall(r"\w+", name.casefold()))
    shops = await ctx.api.get("/v1/admin/restaurants")
    fits = [
        s for s in shops if asked and asked <= set(re.findall(r"\w+", f"{s['name']} {s['area']}".casefold()))
    ]
    fits = [s for s in fits if s["name"].casefold() == name.strip().casefold()] or fits
    if not fits:
        raise ToolError("not_found", f"There is no shop called “{name}”. Check its name")
    if len(fits) > 1:
        which = ", ".join(f"{s['name']} ({s['area']})" for s in fits[:6])
        raise ToolError("which_one", f"“{name}” can be more than one shop: {which}. Which one?")
    return fits[0]


async def get_shop_record(args: ShopRecordArgs, ctx: ToolContext) -> ToolOutput:
    shop = await _our_shop(ctx, args.shop)
    record = await ctx.api.get(f"/v1/admin/restaurants/{shop['id']}/record", days=args.days)
    score, least = record["reliability"]["score"], record["rules"]["min_orders"]
    return ToolOutput(
        {
            "shop": record["restaurant"]["name"],
            "area": shop["area"],
            "status": record["restaurant"]["status"],
            "days": record["days"],
            "score_out_of_100": f"None yet: that takes {least} orders" if score is None else score,
            **_how_it_does(record["figures"]),
            **_what_people_say(record),
            "orders_that_count_against_it": [
                {
                    "order_code": o["code"],
                    "why": without_contacts(". ".join([*o["text"], *([o["reason"]] if o["reason"] else [])])),
                    **({"left_out": True} if o.get("not_counted") else {}),
                }
                for o in record["counted"][:5]
            ],
        }
    )


async def get_available_riders(args: NoArgs, ctx: ToolContext) -> ToolOutput:
    riders = await ctx.api.get("/v1/admin/riders")
    online = [r for r in riders if r["is_online"] and r["status"] == "active"]
    return ToolOutput(
        {
            "online": len(online),
            "riders": [
                {
                    "rider_uid": r["uid"],
                    "name": r["name"],
                    "vehicle": r["vehicle"],
                    "active_deliveries": len(r["active_order_ids"]),
                    "rating": r["rating"],
                }
                for r in online[:20]
            ],
        }
    )


async def preview_assign(args: AssignArgs, ctx: ToolContext) -> dict[str, Any]:
    order, riders = await ctx.api.get(f"/v1/orders/{args.order_id}"), await ctx.api.get("/v1/admin/riders")
    rider = next((r["name"] for r in riders if r["uid"] == args.rider_uid), None)
    if rider is None:
        raise ToolError("not_found", "There is no such rider.")
    if order.get("rider_id") == args.rider_uid:
        raise ToolError("theirs_already", f"{rider} has this {kind_of(order)} already.")
    said = [f"It is taken off {order.get('rider_name') or 'its rider'}."] if order.get("rider_id") else []
    if order.get("trip_id"):
        said.append("The other orders of this trip that are still at their shops go to the same rider.")
    said.append(f"Reason: “{args.reason}”.")
    return {"title": f"Assign {rider} to {name_of(order)}?", "message": " ".join(said)}


async def request_rider_assignment(args: AssignArgs, ctx: ToolContext) -> ToolOutput:
    try:
        o = await ctx.api.post(
            f"/v1/admin/orders/{args.order_id}/assign-rider",
            {"rider_uid": args.rider_uid, "reason": args.reason},
        )
    except ApiError as exc:
        if exc.code != "rider_not_suitable" or not exc.details.get("problems"):
            raise
        said = exc.message.rstrip(".")
        why = "".join(f". {problem}" for problem in exc.details["problems"] if problem not in said)
        raise ToolError(
            exc.code, f"{said}{why}. Choose another rider; only the order's page can assign this one anyway"
        ) from exc
    return ToolOutput({"order_id": o["id"], "status": o["status"], "rider": o.get("rider_name")})


async def list_open_alerts(args: NoArgs, ctx: ToolContext) -> ToolOutput:
    """No phone numbers: they are on the alerts of the Command Centre, where somebody takes one on or closes it."""
    alerts = await ctx.api.get("/v1/admin/alerts")
    return ToolOutput(
        {
            "counts": alerts["counts"],
            "alerts": [
                {
                    "title": a["title"],
                    "text": without_contacts(a["text"], 400),  # a rider's own words can be in it
                    "priority": a["priority"],
                    "minutes": a["minutes"],
                    "order_id": a.get("order_id"),
                    "order_code": a.get("order_code"),
                    "shop": (a.get("shop") or {}).get("name"),
                    "rider": (a.get("rider") or {}).get("name"),
                    "status": a["status"],
                    "assigned_to": a.get("assigned_name"),
                }
                for a in alerts["items"][:SHOWN]
            ],
        }
    )


async def get_admin_overview(args: NoArgs, ctx: ToolContext) -> ToolOutput:
    o = await ctx.api.get("/v1/admin/overview")
    minutes = {
        k.removesuffix("_minutes"): v for k, v in (o.get("averages_today") or {}).items() if v is not None
    }
    return ToolOutput(
        {
            "orders_today": o["orders_today"],
            "active_orders": o["active_orders"],
            "waiting_for_a_rider": [
                {"order_code": w["code"], "shop": w["shop"], "since": lagos_time(w["since"])}
                for w in o.get("waiting_for_rider") or []
            ],
            **({"average_minutes_today": minutes} if minutes else {}),
            "gmv_today": naira(o["gmv_today_kobo"]),
            "platform_revenue_today": naira(o["platform_revenue_today_kobo"]),
            "riders_online": o["riders_online"],
            "riders_busy": o["riders_busy"],
            "open_alerts": o.get("alert_counts"),
            "pending_applications": o["pending_applications"],
            "open_tickets": o["open_tickets"],
            "overdue_tickets": o.get("overdue_tickets"),
            "pending_refunds": o["pending_refunds"],
            "stopped_refunds": o.get("failed_refunds"),
            "flagged_payments": o["flagged_payments"],
            "orders_by_status": o["orders_by_status"],
        }
    )


async def get_admin_analytics(args: AnalyticsArgs, ctx: ToolContext) -> ToolOutput:
    a = await ctx.api.get("/v1/admin/analytics", days=args.days)
    return ToolOutput(
        {
            "period_days": a["period_days"],
            "orders_completed": a["orders_completed"],
            "gross_sales": naira(a["gross_sales_kobo"]),
            "commission": naira(a["commission_kobo"]),
            "average_order": naira(a["average_order_kobo"]),
            "top_restaurants": a["top_restaurants"],
            "top_items": a["top_items"],
            "forecast_next_7_days_orders": a["forecast_next_7_days_orders"],
        },
        card={"type": "analytics", "series": a["series"]},
    )


async def list_vouchers(args: NoArgs, ctx: ToolContext) -> ToolOutput:
    vouchers = await ctx.api.get("/v1/admin/vouchers")
    return ToolOutput(
        {
            "vouchers": [
                {
                    "code": v["code"],
                    "description": v["description"],
                    "active": v["is_active"],
                    "used": v["used_count"],
                    "funded_by": v["funded_by"],
                }
                for v in vouchers
            ]
        }
    )


def register(reg: ToolRegistry) -> None:
    add = reg.register
    add(
        ToolSpec(
            "create_support_ticket",
            "Send a request to our team (a support ticket) about something that went wrong. Gives its number (HELP-...) and "
            "when we usually answer: tell the customer both.",
            TicketArgs,
            create_support_ticket,
            EVERYONE,
            mutating=True,
            rate_per_minute=5,
        )
    )
    add(
        ToolSpec(
            "request_refund_review",
            "Ask the Yummy Chops team to review a refund. The assistant cannot issue refunds. Gives the number of the "
            "request (HELP-...) and when we usually answer. Requires the customer's approval.",
            RefundReviewArgs,
            request_refund_review,
            EVERYONE,
            requires_approval=True,
            preview=preview_refund,
            mutating=True,
            rate_per_minute=3,
        )
    )
    add(
        ToolSpec(
            "get_my_requests",
            "What became of the customer's requests to our team: how each stands, our team's last answer, its refund and when "
            "we answer. For 'what about my request' or a number like HELP-7K2M9Q.",
            MyRequestsArgs,
            get_my_requests,
            EVERYONE,
        )
    )
    add(
        ToolSpec(
            "search_help_articles",
            "Search Yummy Chops help articles (fees, refunds, payments, cancellation, "
            "delivery codes, scheduling).",
            HelpArgs,
            search_help_articles,
            EVERYONE,
        )
    )
    add(
        ToolSpec(
            "get_payment_status",
            "Check an order's payment status (verified server-side with the provider), and how its refunds are getting on. "
            "'flagged': the money came, but it does not match the order, and our team looks at it. 'paid_in_shares': friends "
            "each pay a share of a group order; group_order says whether the customer's is paid, who is missing and until when.",
            OrderArg,
            get_payment_status,
            EVERYONE,
            rate_per_minute=10,
        )
    )
    add(
        ToolSpec(
            "list_pending_refunds",
            "The refunds that need our team, the longest waiting first: nobody has decided about them (to_decide), the bank "
            "needs the customer's account (need_bank_details), or they did not go through. on_their_way: how many are being "
            "paid. Read only: they are decided, sent again and given an account on the Refunds page. There finance also puts a "
            "refund that was made on the payment provider's own pages on the books, by its number.",
            NoArgs,
            list_pending_refunds,
            TEAM,
        )
    )
    add(
        ToolSpec(
            "get_customer_figures",
            "For our team: how often the customer of an order has ordered and called off, whether they are blocked, and their "
            "latest requests and refunds. Who they are is only on the Customers page.",
            CustomerFiguresArgs,
            get_customer_figures,
            SUPPORT,
        )
    )
    add(
        ToolSpec(
            "list_open_tickets",
            "The requests of customers, shops and riders that still need our team, the most urgent first: also those that are "
            "overdue or were passed on to a senior member. With a number: that request, or those about that order.",
            TeamRequestsArgs,
            list_open_tickets,
            SUPPORT,
        )
    )
    add(
        ToolSpec(
            "list_restaurant_orders",
            "The shop's current orders, the most urgent first. Each says its ALLERGIES first, then the items with their "
            "options and notes, minutes_left_to_answer for a new one, ready_by (when the kitchen must be done), late "
            "(past that time), the rider, and which tools are possible with it now.",
            RestaurantOrdersArgs,
            list_restaurant_orders,
            RESTAURANT_ROLES,
        )
    )
    add(
        ToolSpec(
            "accept_order",
            "Accept an incoming order with a preparation time. Requires approval.",
            AcceptArgs,
            accept_order,
            RESTAURANT_ROLES,
            requires_approval=True,
            preview=preview_accept,
            mutating=True,
        )
    )
    add(
        ToolSpec(
            "reject_order",
            "Turn an order down, or say later on that the shop can't fulfil it (until a rider has collected it). The "
            "customer gets all their money back and reads the reason; what is sold out is switched off on the menu. "
            "Requires approval.",
            RejectArgs,
            reject_order,
            RESTAURANT_ROLES,
            requires_approval=True,
            preview=preview_reject,
            mutating=True,
        )
    )
    add(
        ToolSpec(
            "add_more_time",
            "The kitchen needs longer for an order it is preparing: moves the time it is ready by and tells the "
            "customer. Requires approval.",
            MoreTimeArgs,
            add_more_time,
            RESTAURANT_ROLES,
            requires_approval=True,
            preview=preview_more_time,
            mutating=True,
        )
    )
    add(
        ToolSpec(
            "set_item_availability",
            "Mark a menu item available or sold out. Requires approval.",
            AvailabilityArgs,
            set_item_availability,
            RESTAURANT_ROLES,
            requires_approval=True,
            preview=preview_availability,
            mutating=True,
        )
    )
    add(
        ToolSpec(
            "get_restaurant_analytics",
            "How a shop is doing: sales, top items, a 7-day order forecast, what became of its orders, complaints and reviews. "
            "acceptance_rate: orders it took; keeping_rate: finished of those it took; late_rate: ready later than it said "
            "first; correct_rate: with nothing missing or wrong. net_earnings: what our books say the shop earned, with the "
            "refunds that it bears already taken off.",
            AnalyticsArgs,
            get_restaurant_analytics,
            RESTAURANT_MANAGERS,
        )
    )
    add(
        ToolSpec(
            "get_shop_record",
            "For our team: how reliable a shop is. Its score, the figures behind it (acceptance_rate, keeping_rate: finished of "
            "those it took, late_rate, correct_rate), why orders were called off, complaints, and the latest orders that count "
            "against it (left_out: our team decided that this one does not). Never tell a shop its score.",
            ShopRecordArgs,
            get_shop_record,
            OPS,
        )
    )
    add(
        ToolSpec(
            "get_available_riders",
            "List online riders and their workload.",
            NoArgs,
            get_available_riders,
            OPS,
        )
    )
    add(
        ToolSpec(
            "request_rider_assignment",
            "Manually assign a rider to an order. Requires approval.",
            AssignArgs,
            request_rider_assignment,
            OPS,
            requires_approval=True,
            preview=preview_assign,
            mutating=True,
        )
    )
    add(
        ToolSpec(
            "get_admin_overview",
            "How the platform is doing now: today's orders, riders, which orders wait for a rider, open alerts by priority, and "
            "what waits for our team. overdue_tickets: requests that nobody answered in time; stopped_refunds: they need bank "
            "details or did not go through.",
            NoArgs,
            get_admin_overview,
            TEAM,
        )
    )
    add(
        ToolSpec(
            "list_open_alerts",
            "What needs somebody of our team now, the most urgent first: orders without an answer, a late kitchen or "
            "delivery, no rider found, what riders report, and requests that wait for somebody senior (which ones: "
            "list_open_tickets). `minutes` is how long it has been going on. Read only.",
            NoArgs,
            list_open_alerts,
            TEAM,
        )
    )
    add(
        ToolSpec(
            "get_admin_analytics",
            "Platform analytics and demand forecast.",
            AnalyticsArgs,
            get_admin_analytics,
            ANALYTICS,
        )
    )
    add(ToolSpec("list_vouchers", "List vouchers and their usage.", NoArgs, list_vouchers, MARKETING))
