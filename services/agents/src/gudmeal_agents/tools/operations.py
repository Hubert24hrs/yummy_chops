"""Support, payment, restaurant, delivery, growth, admin and analytics tools."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any, Literal

from pydantic import Field

from ..api_client import ApiError
from .customer import EVERYONE, chat_channel, lagos_time, naira, order_line, order_summary
from .registry import ToolArgs, ToolContext, ToolError, ToolId, ToolOutput, ToolRegistry, ToolSpec

RESTAURANT_ROLES = frozenset({"restaurant_owner", "restaurant_manager", "restaurant_staff"})
RESTAURANT_MANAGERS = frozenset({"restaurant_owner", "restaurant_manager"})
SUPPORT = frozenset({"support_agent", "operations_manager", "super_admin"})
OPS = frozenset({"operations_manager", "super_admin"})
FINANCE = frozenset({"finance_manager", "super_admin", "support_agent"})
ALERTS = SUPPORT | FINANCE  # the API shows each of them the alerts that are theirs
MARKETING = frozenset({"marketing_manager", "super_admin"})
STAFF = frozenset(
    {"support_agent", "operations_manager", "finance_manager", "marketing_manager", "super_admin"}
)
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
        "body": "If a restaurant rejects or doesn't respond to a paid order, you're refunded in full automatically. "
        "For missing or wrong items, report the issue within 48 hours; our team reviews it. Approved refunds go back "
        "the way you paid. How fast depends on your bank: it can take up to 10 working days.",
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
        "body": "Each order has a 4-digit delivery code in your app. Only share it with the rider when you have "
        "received your food. Never share it before delivery.",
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
        "body": "You can schedule orders from 30 minutes to 7 days ahead, for a time the shop is open. They arrive around "
        "the time you choose. You can also choose pickup and collect with your pickup code at the counter (no "
        "delivery fee).",
    },
]


def _rid(ctx: ToolContext, restaurant_id: str | None) -> str:
    if restaurant_id:
        return restaurant_id
    ids = list(ctx.caller.restaurant_roles)
    if len(ids) == 1:
        return ids[0]
    raise ToolError("invalid_arguments", "Which restaurant? Provide restaurant_id")


class TicketArgs(ToolArgs):
    category: Literal[
        "missing_item", "wrong_order", "late_delivery", "payment", "quality", "rider", "account", "other"
    ]
    description: str = Field(min_length=5, max_length=1500)
    order_id: ToolId | None = None
    missing_item_ids: list[ToolId] = Field(default_factory=list, max_length=20)


class RefundReviewArgs(ToolArgs):
    order_id: ToolId
    reason: str = Field(min_length=5, max_length=1000)
    missing_item_ids: list[ToolId] = Field(default_factory=list, max_length=20)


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


class AssignArgs(ToolArgs):
    order_id: ToolId
    rider_uid: ToolId
    reason: str = Field(min_length=3, max_length=300)


class NoArgs(ToolArgs):
    pass


# ---------------------------------------------------------------- support & payment -------------
async def create_support_ticket(args: TicketArgs, ctx: ToolContext) -> ToolOutput:
    t = await ctx.api.post("/v1/support/tickets", {**args.model_dump(), "channel": chat_channel(ctx)})
    return ToolOutput(
        {
            "ticket_id": t["id"],
            "status": t["status"],
            "priority": t["priority"],
            "message": "A Yummy Chops support specialist will review this.",
        },
        card={"type": "support_ticket", "ticket_id": t["id"]},
    )


async def preview_refund(args: RefundReviewArgs, ctx: ToolContext) -> dict[str, Any]:
    order = await ctx.api.get(f"/v1/orders/{args.order_id}")
    return {
        "title": f"Send a refund request for order {order['short_code']}?",
        "message": "Our team will review it. If it is approved, the money goes back the way you paid.",
        "order": order_summary(order),
        "reason": args.reason,
    }


async def request_refund_review(args: RefundReviewArgs, ctx: ToolContext) -> ToolOutput:
    category = "missing_item" if args.missing_item_ids else "payment"
    t = await ctx.api.post(
        "/v1/support/tickets",
        {
            "order_id": args.order_id,
            "category": category,
            "description": f"Refund request: {args.reason}",
            "missing_item_ids": args.missing_item_ids,
            "channel": chat_channel(ctx),
        },
    )
    return ToolOutput(
        {
            "ticket_id": t["id"],
            "status": "submitted_for_review",
            "message": "Refunds are decided by the Yummy Chops team, not the assistant.",
        }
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


async def get_payment_status(args: OrderArg, ctx: ToolContext) -> ToolOutput:
    payments = await ctx.api.get(f"/v1/orders/{args.order_id}/payments")
    if not payments:
        return ToolOutput({"status": "no_payment", "message": "No payment has been started for this order"})
    latest = payments[-1]
    if latest["status"] in ("initialized", "pending"):
        latest = await ctx.api.post(
            "/v1/payments/verify", {"reference": latest["reference"]}
        )  # server-side check
    return ToolOutput(
        {
            "status": latest["status"],
            "amount": naira(latest["amount_kobo"]),
            "refunded": naira(latest.get("refunded_kobo", 0)),
            "reference": latest["reference"],
        }
    )


async def list_pending_refunds(args: NoArgs, ctx: ToolContext) -> ToolOutput:
    refunds = await ctx.api.get("/v1/admin/refunds", status="requested")
    return ToolOutput(
        {
            "pending": [
                {
                    "refund_id": r["id"],
                    "order_id": r["order_id"],
                    "amount": naira(r["amount_kobo"]),
                    "reason": r["reason"][:200],
                }
                for r in refunds[:20]
            ],
            "count": len(refunds),
        }
    )


async def list_open_tickets(args: NoArgs, ctx: ToolContext) -> ToolOutput:
    tickets = await ctx.api.get("/v1/admin/support/tickets", status="open")
    return ToolOutput(
        {
            "open": [
                {
                    "ticket_id": t["id"],
                    "category": t["category"],
                    "priority": t["priority"],
                    "order_id": t.get("order_id"),
                }
                for t in tickets[:20]
            ],
            "count": len(tickets),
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


def _kitchen_order(order: dict[str, Any]) -> dict[str, Any]:
    """What the kitchen must not miss comes first. The pickup code, phone numbers and the customer's name stay out."""
    seconds, earning = order.get("accept_seconds_left"), order.get("restaurant_earning_kobo")
    rider = order.get("rider") or {}
    here = order["status"] == "rider_assigned" and bool(order.get("arrived_at_shop_at"))
    unfinished = (order.get("actions") or {}).get("ready")  # also when a rider is already on the way
    row = {
        "ALLERGIES": order.get("allergy_notes") or None,
        "order_id": order["id"],
        "short_code": order["short_code"],
        "status": order["status"],
        "minutes_left_to_answer": None if seconds is None else seconds // 60,
        "ready_by": lagos_time(order.get("ready_by")) if unfinished else None,
        "ready_since": lagos_time(order.get("ready_at")),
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
    actions = order.get("actions") or {}
    return not actions.get("accept"), not actions.get("ready"), order.get("ready_by") or order["created_at"]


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
    return {"title": f"Mark item {'available' if args.available else 'sold out'}?", "item_id": args.item_id}


async def set_item_availability(args: AvailabilityArgs, ctx: ToolContext) -> ToolOutput:
    rid = _rid(ctx, args.restaurant_id)
    item = await ctx.api.patch(
        f"/v1/partner/restaurants/{rid}/items/{args.item_id}/availability", {"available": args.available}
    )
    return ToolOutput({"item": item["name"], "available": item["is_available"]})


async def get_restaurant_analytics(args: AnalyticsArgs, ctx: ToolContext) -> ToolOutput:
    rid = _rid(ctx, args.restaurant_id)
    a = await ctx.api.get(f"/v1/partner/restaurants/{rid}/analytics", days=args.days)
    return ToolOutput(
        {
            "period_days": a["period_days"],
            "orders_completed": a["orders_completed"],
            "gross_sales": naira(a["gross_sales_kobo"]),
            "net_earnings": naira(a["net_earnings_kobo"]),
            "average_order": naira(a["average_order_kobo"]),
            "acceptance_rate": a["acceptance_rate"],
            "avg_prep_minutes": a["avg_prep_minutes"],
            "top_items": a["top_items"],
            "forecast_next_7_days_orders": a["forecast_next_7_days_orders"],
        },
        card={"type": "analytics", "series": a["series"]},
    )


# ---------------------------------------------------------------- delivery & admin -------------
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
    return {"title": f"Assign rider {args.rider_uid} to order {args.order_id}?", "reason": args.reason}


async def request_rider_assignment(args: AssignArgs, ctx: ToolContext) -> ToolOutput:
    try:
        o = await ctx.api.post(
            f"/v1/admin/orders/{args.order_id}/assign-rider",
            {"rider_uid": args.rider_uid, "reason": args.reason},
        )
    except ApiError as exc:
        if exc.code != "rider_not_suitable" or not exc.details.get("problems"):
            raise
        why = ". ".join(exc.details["problems"])
        raise ToolError(
            exc.code,
            f"{exc.message}. {why}. Choose another rider; only the order's page can assign this one anyway",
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
                    "text": a["text"],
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
    return ToolOutput(
        {
            "orders_today": o["orders_today"],
            "active_orders": o["active_orders"],
            "gmv_today": naira(o["gmv_today_kobo"]),
            "platform_revenue_today": naira(o["platform_revenue_today_kobo"]),
            "riders_online": o["riders_online"],
            "riders_busy": o["riders_busy"],
            "open_alerts": o.get("alert_counts"),
            "pending_applications": o["pending_applications"],
            "open_tickets": o["open_tickets"],
            "pending_refunds": o["pending_refunds"],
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
            "Open a support ticket for an order problem (missing/wrong items, late "
            "delivery, quality, rider, account).",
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
            "Ask the Yummy Chops team to review a refund. The assistant cannot issue "
            "refunds. Requires the customer's approval.",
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
            "Check an order's payment status (verified server-side with the provider).",
            OrderArg,
            get_payment_status,
            EVERYONE,
            rate_per_minute=10,
        )
    )
    add(
        ToolSpec(
            "list_pending_refunds",
            "List refund requests awaiting a finance decision.",
            NoArgs,
            list_pending_refunds,
            FINANCE,
        )
    )
    add(ToolSpec("list_open_tickets", "List open support tickets.", NoArgs, list_open_tickets, SUPPORT))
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
            "Sales, prep time, top items and a 7-day order forecast for a restaurant.",
            AnalyticsArgs,
            get_restaurant_analytics,
            RESTAURANT_MANAGERS,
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
            "Real-time platform overview: orders, GMV, riders, open alerts by priority.",
            NoArgs,
            get_admin_overview,
            STAFF,
        )
    )
    add(
        ToolSpec(
            "list_open_alerts",
            "What needs somebody of our team now, the most urgent first: orders without an answer, a late kitchen or "
            "delivery, no rider found, what riders report. `minutes` is how long it has been going on. Read only.",
            NoArgs,
            list_open_alerts,
            ALERTS,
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
