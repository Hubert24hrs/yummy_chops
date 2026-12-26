"""How reliable a shop is (docs/adr/0043-shop-and-rider-records.md): figures from its own orders and one score made of them.

Only what the shop itself did counts. What a customer, a rider or our team called off never does, nor an order that our team
left out after looking into it."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from datetime import datetime, timedelta
from math import ceil
from typing import Any, Literal

from .changes import SOLD_OUT, was_sold_out
from .models import Order
from .operations import ReliabilityRules, ReliabilityWeights
from .order_state import OrderStatus

S = OrderStatus
Counts = Literal["rejected", "unanswered", "called_off", "late", "wrong"]
#: What counts against a shop, in words.
AGAINST: dict[Counts, str] = {
    "rejected": "It did not take the order",
    "unanswered": "It did not answer in time",
    "called_off": "It called the order off after taking it",
    "late": "It needed longer than it said",
    "wrong": "Something was missing or wrong, and the shop paid for it",
}
UNANSWERED = "restaurant_timeout"


def shops_fault(order: Order) -> bool:
    """The shop is why there is no order: it refused it, did not answer, called it off, or had not got what the
    customer wanted."""
    return order.cancelled_by == "restaurant" or order.cancellation_reason in (UNANSWERED, SOLD_OUT)


def why_called_off(order: Order) -> str | None:
    """What the shop said, when it is why there is no order."""
    if order.cancellation_reason == SOLD_OUT:
        return "Something was sold out"
    return " ".join((order.cancellation_reason or "").split()) if order.cancelled_by == "restaurant" else None


def was_late(order: Order, by: timedelta) -> bool:
    """The shop needed longer than it said at first, by more than this."""
    promised = order.prep_promised_minutes or order.prep_minutes
    if order.ready_at is None or order.accepted_at is None or promised is None:
        return False
    return order.ready_at > order.accepted_at + timedelta(minutes=promised) + by


def reached_the_shop(order: Order) -> bool:
    if order.is_parcel or order.is_waybill or order.is_leg:
        return False
    return order.submitted_at is not None or order.accepted_at is not None or shops_fault(order)


def against(order: Order, rules: ReliabilityRules, wrong: Collection[str]) -> list[Counts]:
    """What of this order counts against the shop. `wrong`: the orders it had to pay a refund for."""
    found: list[Counts] = []
    if order.cancellation_reason == UNANSWERED:
        found.append("unanswered")
    elif shops_fault(order):
        found.append("rejected" if order.accepted_at is None else "called_off")
    if was_late(order, timedelta(minutes=rules.late_tolerance_minutes)):
        found.append("late")
    if order.id in wrong:
        found.append("wrong")
    return found


def acceptance_rate(orders: Iterable[Order]) -> float | None:
    """Of the orders that shops decided about, or should have, how many they took."""
    own = [o for o in orders if reached_the_shop(o) and o.not_counted is None]
    accepted = sum(o.accepted_at is not None for o in own)
    refused = sum(o.accepted_at is None and shops_fault(o) for o in own)
    return share(accepted, accepted + refused)


def figures(orders: Iterable[Order], rules: ReliabilityRules, wrong: Collection[str] = ()) -> dict[str, Any]:
    every = [o for o in orders if reached_the_shop(o)]
    own = [o for o in every if o.not_counted is None]
    counts = {o.id: against(o, rules, wrong) for o in own}

    def number(what: Counts) -> int:
        return sum(what in found for found in counts.values())

    accepted = [o for o in own if o.accepted_at is not None]
    timed = [o for o in accepted if o.ready_at is not None]
    completed = [o for o in own if o.completed_at is not None]
    rejected, unanswered = number("rejected"), number("unanswered")
    reasons = Counter(why[:120] for o in own if (why := why_called_off(o)))
    return {
        "orders": {
            "received": len(own),
            "accepted": len(accepted),
            "rejected": rejected,
            "unanswered": unanswered,
            "called_off": number("called_off"),
            "cancelled_by_customers": sum(o.cancelled_by == "customer" and not shops_fault(o) for o in own),
            # After it took them; most were delivered all the same.
            "sold_out": sum(was_sold_out(o) for o in own),
            "late": number("late"),
            "completed": len(completed),
            "wrong": number("wrong"),
            "not_counted": len(every) - len(own),
        },
        "acceptance_rate": acceptance_rate(own),
        "accept_minutes": median_minutes((o.submitted_at, o.accepted_at) for o in accepted),
        "prep_minutes": median_minutes((o.accepted_at, o.ready_at) for o in timed),
        "keeping_rate": share(len(accepted) - number("called_off"), len(accepted)),
        "late_rate": share(number("late"), len(timed)),
        "correct_rate": share(len(completed) - number("wrong"), len(completed)),
        "reasons": [{"text": text, "count": n} for text, n in reasons.most_common(5)],
    }


def measured_prep_minutes(orders: Iterable[Order], rules: ReliabilityRules) -> int | None:
    """What a shop needed lately from taking an order until it was ready, as customers can count on it. Nothing with too few
    orders to say."""
    timed = [
        (o.accepted_at, o.ready_at)
        for o in orders
        if reached_the_shop(o)
        and o.not_counted is None
        and o.accepted_at is not None
        and o.ready_at is not None
    ]
    middle = median_minutes(timed) if len(timed) >= rules.min_orders else None
    return None if middle is None else min(max(ceil(middle), 1), 180)


def score(
    figures: dict[str, Any], rating: float, rating_count: int, rules: ReliabilityRules
) -> dict[str, Any]:
    """0 to 100, or nothing while there are too few orders to say. The weight of a part without data goes to the others."""
    orders = figures["orders"]
    decided = orders["accepted"] + orders["rejected"] + orders["unanswered"]
    late = figures["late_rate"]
    parts: dict[str, float | None] = {
        "accepting": figures["acceptance_rate"],
        "keeping": figures["keeping_rate"],
        "on_time": None if late is None else round(1 - late, 3),
        "correct": figures["correct_rate"],
        "rating": round((rating - 1) / 4, 3) if rating_count else None,
    }
    known = [(value, getattr(rules.weights, part)) for part, value in parts.items() if value is not None]
    weight = sum(w for _, w in known)
    enough = decided >= rules.min_orders and weight > 0
    return {
        "score": round(100 * sum(value * w for value, w in known) / weight) if enough else None,
        "orders": decided,
        "parts": parts,
    }


def share(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def median_minutes(spans: Iterable[tuple[datetime | None, datetime | None]]) -> float | None:
    """The middle one: a single order that was forgotten all night does not spoil the figure."""
    known: Sequence[float] = sorted(
        (b - a).total_seconds() / 60 for a, b in spans if a is not None and b is not None and b >= a
    )
    if not known:
        return None
    half = len(known) // 2
    return round(known[half] if len(known) % 2 else (known[half - 1] + known[half]) / 2, 1)


assert set(ReliabilityWeights.model_fields) == {"accepting", "keeping", "on_time", "correct", "rating"}
