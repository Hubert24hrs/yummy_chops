"""The order watch: which orders need a person now, and how urgent it is (ADR-0040). Pure rules; `services/watch.py`
keeps the alerts, tells people and calls another rider."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from .models import Fulfillment, Order
from .operations import OperationsConfig
from .order_state import OrderStatus
from .times import COOKING, ready_by

S = OrderStatus
#: Looks at one order at the moment that counts; the sweep looks at all of them every few minutes.
TASK_WATCH_ORDER = "/internal/tasks/watch-order"
Rule = Literal[
    "not_accepted",
    "prep_late",
    "no_rider",
    "rider_not_at_shop",
    "rider_silent",
    "delivery_late",
    "rider_report",
    "rider_suspended",
    "shop_rejections",
    "shop_delays",
    "rider_drops",
    "under_review",
    "refund_waiting",
    "payment_check",
    "chargeback",
    "books_differ",
    "manual",
]
Priority = Literal["normal", "high", "urgent"]
#: Seen by those who look after the money; the rest by those who look after orders and people.
MONEY_RULES: frozenset[str] = frozenset({"refund_waiting", "payment_check", "chargeback", "books_differ"})
#: Those that end by themselves, when the refund went out or the payment was decided about.
MONEY_ENDS: frozenset[str] = frozenset({"refund_waiting", "payment_check"})
#: Alerts about one order that end by themselves once their reason is gone.
ORDER_RULES: frozenset[str] = frozenset(
    {"not_accepted", "prep_late", "no_rider", "rider_not_at_shop", "rider_silent", "delivery_late"}
)
#: One alert for all orders of a mixed cart: they wait for, or are with, the same rider.
TRIP_RULES: frozenset[str] = frozenset({"no_rider", "rider_silent", "delivery_late"})
WAITING_FOR_RIDER = frozenset({S.RESTAURANT_ACCEPTED, S.PREPARING, S.READY_FOR_PICKUP})
ON_THE_WAY = frozenset({S.RIDER_ASSIGNED, S.PICKED_UP, S.IN_TRANSIT})
#: Statuses in which something can go wrong while people wait.
WATCHED: tuple[OrderStatus, ...] = (
    S.SUBMITTED_TO_RESTAURANT,
    S.RESTAURANT_ACCEPTED,
    S.PREPARING,
    S.READY_FOR_PICKUP,
    S.RIDER_ASSIGNED,
    S.PICKED_UP,
    S.IN_TRANSIT,
)
#: An order that was stopped to be looked into, and that nobody has touched for this long, is brought up again.
REVIEW_TAKES = timedelta(hours=4)
HIGH_AFTER = timedelta(minutes=10)
URGENT_AFTER = timedelta(minutes=20)


@dataclass(frozen=True, slots=True)
class Finding:
    rule: Rule
    since: datetime  # when it became a problem
    title: str
    text: str


def priority_after(open_for: timedelta) -> Priority:
    if open_for >= URGENT_AFTER:
        return "urgent"
    return "high" if open_for >= HIGH_AFTER else "normal"


def over_because(rule: str, order: Order) -> str:
    """Why an alert about this order is over, for its notes."""
    if order.cancelled_at is not None and order.completed_at is None:
        return "the order was called off"
    if order.status in (S.DELIVERED, S.COMPLETED, S.PARTIALLY_REFUNDED, S.REFUNDED):
        return "it was delivered"
    if order.status == S.DISPUTED:
        return "the team is looking into the order"
    rider = order.rider_name if order.rider_id else None
    return {
        "not_accepted": f"{order.restaurant_name} accepted it",
        "prep_late": "it is ready" if order.ready_at is not None else "the shop got more time",
        "no_rider": f"{rider} took it" if rider else "it is not time to call a rider yet",
        "rider_not_at_shop": f"{rider} is at the pickup" if rider else "another rider is looked for",
        "rider_silent": "we can see the rider again" if rider else "another rider is looked for",
    }.get(rule, "its reason is gone")


def order_findings(
    order: Order, cfg: OperationsConfig, now: datetime, *, seen_at: datetime | None = None
) -> list[Finding]:
    """What is wrong with this order right now. `seen_at`: when its rider's phone last said where it is."""
    code, shop = order.short_code, order.restaurant_name
    found: list[Finding] = []

    def check(rule: Rule, since: datetime, title: str, text: str) -> None:
        if now >= since:
            found.append(Finding(rule, since, title, text))

    if order.status == S.SUBMITTED_TO_RESTAURANT and order.submitted_at is not None:
        answer = timedelta(seconds=cfg.shops.accept_seconds or 0)
        check(
            "not_accepted",
            order.submitted_at + answer * cfg.shops.accept_alert_percent / 100,
            "A shop has not answered",
            f"{shop} has not accepted order {code} yet. Call them: without an answer the order is refunded.",
        )
    due = ready_by(order)
    if due is not None and order.ready_at is None and order.status in COOKING:
        check(
            "prep_late",
            due + timedelta(minutes=cfg.shops.prep_late_minutes),
            "An order is not ready in time",
            f"{shop} should have order {code} ready by now.",
        )
    if (
        order.status in WAITING_FOR_RIDER
        and order.rider_id is None
        and order.fulfillment == Fulfillment.DELIVERY
        and order.search_since is not None
    ):
        check(
            "no_rider",
            order.search_since + timedelta(minutes=cfg.riders.no_rider_minutes),
            "No rider found",
            f"Nobody has taken order {code} from {shop} yet. Choose a rider on the order page.",
        )
    if order.status in ON_THE_WAY and order.rider_id is not None:
        rider = order.rider_name or "The rider"
        since = order.rider_assigned_at or order.updated_at
        if order.status == S.RIDER_ASSIGNED and order.arrived_at_shop_at is None:
            check(
                "rider_not_at_shop",
                since + timedelta(minutes=cfg.riders.to_shop_minutes),
                "A rider is not at the pickup",
                f"{rider} took order {code} but has not reached {shop}.",
            )
        check(
            "rider_silent",
            max(seen_at or since, since) + timedelta(minutes=cfg.riders.silent_minutes),
            "A rider's phone is silent",
            f"We don't know where {rider} is with order {code}. Call them.",
        )
    if (
        order.promised_delivery_at is not None
        and order.fulfillment == Fulfillment.DELIVERY
        and order.status != S.SUBMITTED_TO_RESTAURANT
    ):
        check(
            "delivery_late",
            order.promised_delivery_at + timedelta(minutes=cfg.delivery.late_minutes),
            "A delivery is late",
            f"Order {code} from {shop} should have arrived by now.",
        )
    return found
